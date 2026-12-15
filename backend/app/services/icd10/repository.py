"""SQLite repository layer for ICD-10 lookup, index search, and AI cache."""

import json
import sqlite3
import threading
from typing import Dict, List, Optional

_CACHE_WRITE_LOCK = threading.Lock()


class ICD10Repository:
    """Read and cache access over the ICD-10 SQLite database."""

    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    def get_meta(self) -> Dict[str, str]:
        """Return dictionary metadata and live entity counts."""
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
        """Fetch full Vol 1 details for an exact ICD-10 code."""
        norm = kode.strip().upper().rstrip("†*")
        row = self.conn.execute(
            """
            SELECT c.*, cat.judul AS category_title, b.rentang AS block_range, b.judul AS block_title,
                   ch.nomor AS chapter_no, ch.judul AS chapter_title, ch.rentang_kode AS chapter_range
            FROM code c
            JOIN category cat ON cat.kode_3 = c.kategori_3
            JOIN block b ON b.id = cat.block_id
            JOIN chapter ch ON ch.id = b.chapter_id
            WHERE UPPER(c.kode) = ?
            """,
            (norm,),
        ).fetchone()
        if not row:
            return None

        children = self.conn.execute(
            "SELECT kode, judul, dagger, asterisk, halaman_pdf FROM code WHERE parent = ? ORDER BY kode",
            (row["kode"],),
        ).fetchall()

        excludes = self.conn.execute(
            "SELECT kode_atau_rentang_dikecualikan, teks_asli FROM code_excludes WHERE kode_sumber = ?",
            (row["kode"],),
        ).fetchall()

        return {
            "kode": row["kode"],
            "kategori_3": row["kategori_3"],
            "judul": row["judul"],
            "parent": row["parent"],
            "includes_text": row["includes_text"],
            "excludes_text": row["excludes_text"],
            "catatan": row["catatan"],
            "dagger": bool(row["dagger"]),
            "asterisk": bool(row["asterisk"]),
            "paired_code": row["paired_code"],
            "halaman_pdf": row["halaman_pdf"],
            "chapter": {
                "nomor": row["chapter_no"],
                "judul": row["chapter_title"],
                "rentang": row["chapter_range"],
            },
            "block": {
                "rentang": row["block_range"],
                "judul": row["block_title"],
            },
            "children": [dict(ch) for ch in children],
            "excludes_rules": [dict(ex) for ex in excludes],
        }

    def get_excludes_for(self, kode: str) -> List[dict]:
        """Return structured Excludes rules attached to a code or its 3-char parent."""
        norm = kode.strip().upper().rstrip("†*")
        cat3 = norm.split(".")[0]
        rows = self.conn.execute(
            """
            SELECT kode_sumber, kode_atau_rentang_dikecualikan, teks_asli
            FROM code_excludes
            WHERE kode_sumber IN (?, ?)
            """,
            (norm, cat3),
        ).fetchall()
        return [dict(r) for r in rows]

    def search_vol1(self, query: str, limit: int = 20) -> List[dict]:
        """Search Vol 1 codes by code prefix, title, or includes text."""
        q = query.strip()
        if not q:
            return []
        like = f"%{q}%"
        prefix = f"{q.upper()}%"
        rows = self.conn.execute(
            """
            SELECT kode, kategori_3, judul, includes_text, dagger, asterisk, halaman_pdf
            FROM code
            WHERE UPPER(kode) LIKE ? OR judul LIKE ? OR includes_text LIKE ?
            ORDER BY
                CASE WHEN UPPER(kode) = UPPER(?) THEN 0
                     WHEN UPPER(kode) LIKE ? THEN 1
                     ELSE 2 END,
                kode
            LIMIT ?
            """,
            (prefix, like, like, q, prefix, limit),
        ).fetchall()
        return [dict(r) for r in rows]

    def search_index_fts(self, terms: List[str], limit: int = 30) -> List[dict]:
        """Search Vol 3 index terms via FTS5 and fallback LIKE when tokens are partial."""
        raw_words = []
        for term in terms:
            raw_words.extend(term.split())
        clean_tokens = ["".join(ch for ch in w if ch.isalnum()) for w in raw_words if w.strip()]
        clean_tokens = [t for t in clean_tokens if len(t) >= 2]
        if not clean_tokens:
            return []

        fts_or = " OR ".join(f"{tok}*" for tok in clean_tokens)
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
        sub_rows = self.conn.execute(
            """
            SELECT it.*, main.teks AS main_term_text
            FROM index_term_fts fts
            JOIN index_term it ON it.id = fts.rowid
            LEFT JOIN index_term main ON main.id = it.main_term_id
            WHERE index_term_fts MATCH ?
            ORDER BY
                CASE WHEN LOWER(COALESCE(main.teks, it.teks)) LIKE ? THEN 0
                     WHEN LOWER(it.teks) LIKE ? THEN 1
                     ELSE 2 END,
                it.level ASC,
                it.id ASC
            LIMIT ?
            """,
            (fts_or, head_prefix, head_prefix, limit),
        ).fetchall()
        seen_ids = set()
        rows = []
        for r in list(mod_and_rows) + list(main_rows) + list(sub_rows):
            if r["id"] not in seen_ids:
                seen_ids.add(r["id"])
                rows.append(r)

        if not rows:
            like = f"%{clean_tokens[0]}%"
            rows = self.conn.execute(
                """
                SELECT it.*, main.teks AS main_term_text
                FROM index_term it
                LEFT JOIN index_term main ON main.id = it.main_term_id
                WHERE it.teks LIKE ?
                LIMIT ?
                """,
                (like, limit),
            ).fetchall()

        return [dict(r) for r in rows]

    def has_main_term(self, token: str) -> bool:
        """Check whether a token matches a level-0 main term in Volume 3."""
        t = token.strip().lower()
        if len(t) < 2:
            return False
        row = self.conn.execute(
            "SELECT 1 FROM index_term WHERE level = 0 AND LOWER(teks) LIKE ? LIMIT 1",
            (f"{t}%",),
        ).fetchone()
        return row is not None

    def get_index_branch(self, main_term_id: int) -> List[dict]:
        """Return all index terms belonging to the same main term tree."""
        rows = self.conn.execute(
            "SELECT * FROM index_term WHERE main_term_id = ? ORDER BY level, id",
            (main_term_id,),
        ).fetchall()
        return [dict(r) for r in rows]

    def get_cache(self, text_hash: str) -> Optional[dict]:
        """Retrieve cached lead-term extraction by normalized input hash."""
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
            "confidence": row["confidence"],
            "provider": row["provider"],
            "cached": True,
        }

    def set_cache(self, text_hash: str, raw_text: str, result: dict) -> None:
        """Persist lead-term extraction result for deterministic reuse."""
        with _CACHE_WRITE_LOCK:
            self.conn.execute(
                """
                INSERT OR REPLACE INTO ai_cache(
                    text_hash, raw_text, lead_term, modifiers_json,
                    normalized_text, confidence, provider
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    text_hash,
                    raw_text,
                    result["lead_term"],
                    json.dumps(result["modifiers"]),
                    result["normalized_text"],
                    float(result["confidence"]),
                    result["provider"],
                ),
            )
            self.conn.commit()
