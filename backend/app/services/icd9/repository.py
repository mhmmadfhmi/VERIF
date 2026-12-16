"""SQLite repository layer for ICD-9-CM lookup, index search, and lead-term cache."""

import json
import re
import sqlite3
import threading
from typing import Dict, List, Optional

_CACHE_WRITE_LOCK = threading.Lock()


class ICD9Repository:
    """Read and cache access over the ICD-9-CM SQLite database."""

    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    def get_meta(self) -> Dict[str, str]:
        meta = {
            row["key"]: row["value"]
            for row in self.conn.execute("SELECT key, value FROM dictionary_meta").fetchall()
        }
        counts = self.conn.execute(
            """
            SELECT
                (SELECT COUNT(*) FROM chapter) AS chapters,
                (SELECT COUNT(*) FROM category) AS categories,
                (SELECT COUNT(*) FROM code) AS codes,
                (SELECT COUNT(*) FROM index_term) AS index_terms
            """
        ).fetchone()
        meta.update({k: str(counts[k]) for k in counts.keys()})
        return meta

    def lookup_code(self, kode: str) -> Optional[dict]:
        """Fetch full Tabular details for an exact ICD-9-CM procedure code."""
        norm = kode.strip().upper()
        row = self.conn.execute(
            """
            SELECT c.*, cat.judul AS category_title,
                   cat.includes_text AS category_includes_text,
                   cat.excludes_text AS category_excludes_text,
                   ch.nomor AS chapter_no, ch.judul AS chapter_title, ch.rentang_kode AS chapter_range
            FROM code c
            JOIN category cat ON cat.kode_2 = c.kategori_2
            JOIN chapter ch ON ch.id = cat.chapter_id
            WHERE UPPER(c.kode) = ?
            """,
            (norm,),
        ).fetchone()
        if not row:
            return None

        parent_row = None
        if row["parent"]:
            parent_row = self.conn.execute(
                "SELECT includes_text, excludes_text, catatan FROM code WHERE kode = ?",
                (row["parent"],),
            ).fetchone()

        def _join_notes(*parts: Optional[str]) -> str:
            seen: List[str] = []
            for p in parts:
                txt = (p or "").strip()
                if txt and txt not in seen:
                    seen.append(txt)
            return " | ".join(seen)

        children = self.conn.execute(
            "SELECT kode, judul, halaman_pdf FROM code WHERE parent = ? ORDER BY kode",
            (row["kode"],),
        ).fetchall()

        parent_code = row["parent"] or ""
        excludes = self.conn.execute(
            "SELECT kode_atau_rentang_dikecualikan, teks_asli FROM code_excludes WHERE kode_sumber IN (?, ?, ?)",
            (row["kode"], parent_code, row["kategori_2"]),
        ).fetchall()

        return {
            "kode": row["kode"],
            "kategori_2": row["kategori_2"],
            "judul": row["judul"],
            "parent": row["parent"],
            "includes_text": _join_notes(
                row["includes_text"],
                parent_row["includes_text"] if parent_row else "",
                row["category_includes_text"],
            ),
            "excludes_text": _join_notes(
                row["excludes_text"],
                parent_row["excludes_text"] if parent_row else "",
                row["category_excludes_text"],
            ),
            "catatan": _join_notes(
                row["catatan"],
                parent_row["catatan"] if parent_row else "",
            ),
            "halaman_pdf": row["halaman_pdf"],
            "chapter": {
                "nomor": row["chapter_no"],
                "judul": row["chapter_title"],
                "rentang": row["chapter_range"],
            },
            "category_title": row["category_title"],
            "children": [dict(ch) for ch in children],
            "excludes_rules": [dict(ex) for ex in excludes],
        }

    def get_excludes_for(self, kode: str) -> List[dict]:
        norm = kode.strip().upper()
        cat2 = norm.split(".")[0]
        parent3 = norm[:4] if len(norm) > 4 else ""
        rows = self.conn.execute(
            """
            SELECT kode_sumber, kode_atau_rentang_dikecualikan, teks_asli
            FROM code_excludes
            WHERE kode_sumber IN (?, ?, ?)
            """,
            (norm, parent3, cat2),
        ).fetchall()
        return [dict(r) for r in rows]

    def search_tabular(self, query: str, limit: int = 25) -> List[dict]:
        """Search Tabular procedure codes by code prefix, title, or includes text."""
        q = query.strip()
        if not q:
            return []
        like = f"%{q}%"
        prefix = f"{q.upper()}%"
        rows = self.conn.execute(
            """
            SELECT kode, kategori_2, judul, includes_text, halaman_pdf
            FROM code
            WHERE UPPER(kode) LIKE ? OR judul LIKE ? OR includes_text LIKE ?
            ORDER BY
                CASE WHEN UPPER(kode) = UPPER(?) THEN 0
                     WHEN UPPER(kode) LIKE ? THEN 1
                     WHEN LOWER(judul) LIKE ? THEN 2
                     ELSE 3 END,
                kode
            LIMIT ?
            """,
            (prefix, like, like, q, prefix, f"%{q.lower()}%", limit),
        ).fetchall()
        return [dict(r) for r in rows]

    def has_main_term(self, term: str) -> bool:
        clean = term.strip().lower()
        if not clean:
            return False
        row = self.conn.execute(
            "SELECT 1 FROM index_term WHERE level = 0 AND (LOWER(teks) = ? OR LOWER(teks) LIKE ? OR LOWER(teks) LIKE ?) LIMIT 1",
            (clean, f"{clean},%", f"{clean} (%"),
        ).fetchone()
        return row is not None

    def get_index_children(self, parent_id: int) -> List[dict]:
        rows = self.conn.execute(
            "SELECT * FROM index_term WHERE parent_id = ? ORDER BY id",
            (parent_id,),
        ).fetchall()
        return [dict(r) for r in rows]

    def find_main_term(self, term: str) -> Optional[dict]:
        clean = term.strip().lower()
        if not clean:
            return None
        row = self.conn.execute(
            """
            SELECT * FROM index_term
            WHERE level = 0 AND (LOWER(teks) = ? OR LOWER(teks) LIKE ? OR LOWER(teks) LIKE ?)
            ORDER BY CASE WHEN LOWER(teks) = ? THEN 0 ELSE 1 END, LENGTH(teks) ASC, id ASC
            LIMIT 1
            """,
            (clean, f"{clean},%", f"{clean} (%", clean),
        ).fetchone()
        return dict(row) if row else None

    def get_index_subtree(self, main_term_id: int, limit: int = 1000) -> List[dict]:
        rows = self.conn.execute(
            "SELECT * FROM index_term WHERE main_term_id = ? ORDER BY id LIMIT ?",
            (main_term_id, limit),
        ).fetchall()
        return [dict(r) for r in rows]

    def search_index_fts(self, terms: List[str], limit: int = 30) -> List[dict]:
        """Search Index to Procedures via FTS5 with main-term prefix boost."""
        raw_words = []
        for term in terms:
            raw_words.extend(term.split())
        clean_tokens = ["".join(ch for ch in w if ch.isalnum()) for w in raw_words if w.strip()]
        clean_tokens = [t for t in clean_tokens if len(t) >= 2]
        if not clean_tokens:
            return []

        code_ref_rows = []
        for raw_w in raw_words:
            cw = raw_w.strip()
            if re.match(r"^\d{2}(?:\.\d{0,2})?$", cw):
                code_ref_rows.extend(
                    self.conn.execute(
                        """
                        SELECT it.*, main.teks AS main_term_text
                        FROM index_term it
                        LEFT JOIN index_term main ON main.id = it.main_term_id
                        WHERE it.kode_ref LIKE ?
                        ORDER BY it.level ASC, it.id ASC
                        LIMIT ?
                        """,
                        (f"{cw}%", limit),
                    ).fetchall()
                )

        head_prefix = f"{clean_tokens[0].lower()}%"
        main_rows = self.conn.execute(
            """
            SELECT it.*, it.teks AS main_term_text
            FROM index_term it
            WHERE it.level = 0 AND LOWER(it.teks) LIKE ?
            ORDER BY LENGTH(it.teks) ASC, it.id ASC
            LIMIT 80
            """,
            (head_prefix,),
        ).fetchall()
        mod_and_rows = []
        if len(clean_tokens) > 1:
            fts_and = " AND ".join(f"{tok}*" for tok in clean_tokens[1:])
            mod_and_rows = self.conn.execute(
                """
                SELECT it.*, main.teks AS main_term_text
                FROM index_term_fts fts
                JOIN index_term it ON it.id = fts.rowid
                LEFT JOIN index_term main ON main.id = it.main_term_id
                WHERE index_term_fts MATCH ?
                LIMIT ?
                """,
                (fts_and, limit),
            ).fetchall()
        fts_or = " OR ".join(f"{tok}*" for tok in clean_tokens)
        fts_rows = self.conn.execute(
            """
            SELECT it.*, main.teks AS main_term_text
            FROM index_term_fts fts
            JOIN index_term it ON it.id = fts.rowid
            LEFT JOIN index_term main ON main.id = it.main_term_id
            WHERE index_term_fts MATCH ?
            LIMIT ?
            """,
            (fts_or, limit),
        ).fetchall()

        seen_ids = set()
        merged: List[dict] = []
        for row in [*code_ref_rows, *main_rows, *mod_and_rows, *fts_rows]:
            if row["id"] in seen_ids:
                continue
            seen_ids.add(row["id"])
            merged.append(dict(row))
            if len(merged) >= limit:
                break
        return merged

    def get_cache(self, text_hash: str) -> Optional[dict]:
        row = self.conn.execute(
            "SELECT * FROM ai_cache WHERE text_hash = ?",
            (text_hash,),
        ).fetchone()
        if not row:
            return None
        return {
            "lead_term": row["lead_term"],
            "modifiers": json.loads(row["modifiers_json"]),
            "normalized_text": row["normalized_text"],
            "confidence": float(row["confidence"]),
            "provider": row["provider"],
            "cached": True,
        }

    def set_cache(self, text_hash: str, raw_text: str, payload: dict) -> None:
        with _CACHE_WRITE_LOCK:
            self.conn.execute(
                """
                INSERT OR REPLACE INTO ai_cache
                (text_hash, raw_text, lead_term, modifiers_json, normalized_text, confidence, provider)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    text_hash,
                    raw_text,
                    payload.get("lead_term", ""),
                    json.dumps(payload.get("modifiers", []), ensure_ascii=False),
                    payload.get("normalized_text", raw_text),
                    float(payload.get("confidence", 0.5)),
                    payload.get("provider", "local_normalizer"),
                ),
            )
            self.conn.commit()
