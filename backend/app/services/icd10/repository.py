"""SQLite repository layer for ICD-10 lookup, index search, and AI cache."""

import json
import re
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

        parent_row = None
        if row["parent"]:
            parent_row = self.conn.execute(
                "SELECT kode, includes_text, excludes_text, catatan FROM code WHERE kode = ?",
                (row["parent"],),
            ).fetchone()

        def _combine_notes(own: Optional[str], parent_val: Optional[str], parent_code: str) -> str:
            own_s = (own or "").strip()
            par_s = (parent_val or "").strip()
            if own_s and par_s and par_s not in own_s:
                return f"{own_s}\n\n[Kategori {parent_code}]\n{par_s}"
            return own_s or (f"[Kategori {parent_code}]\n{par_s}" if par_s else "")

        children = self.conn.execute(
            """
            SELECT kode, judul, dagger, asterisk, halaman_pdf,
                   CASE WHEN catatan LIKE '%Indonesian Modification (IM)%' THEN 1 ELSE 0 END AS is_im
            FROM code
            WHERE parent = ?
            ORDER BY kode
            """,
            (row["kode"],),
        ).fetchall()

        parent_code = row["parent"] or ""
        excludes = self.conn.execute(
            "SELECT kode_atau_rentang_dikecualikan, teks_asli FROM code_excludes WHERE kode_sumber IN (?, ?)",
            (row["kode"], parent_code),
        ).fetchall()

        return {
            "kode": row["kode"],
            "kategori_3": row["kategori_3"],
            "judul": row["judul"],
            "parent": row["parent"],
            "includes_text": _combine_notes(
                row["includes_text"],
                parent_row["includes_text"] if parent_row else "",
                parent_code,
            ),
            "excludes_text": _combine_notes(
                row["excludes_text"],
                parent_row["excludes_text"] if parent_row else "",
                parent_code,
            ),
            "catatan": _combine_notes(
                row["catatan"],
                parent_row["catatan"] if parent_row else "",
                parent_code,
            ),
            "dagger": bool(row["dagger"]),
            "asterisk": bool(row["asterisk"]),
            "paired_code": row["paired_code"],
            "is_im": "Indonesian Modification (IM)" in (row["catatan"] or ""),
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

    def search_vol1(self, query: str, limit: int = 25) -> List[dict]:
        """Search Vol 1 codes by code prefix, title, or includes text."""
        q = query.strip()
        if not q:
            return []
        like = f"%{q}%"
        like_low = f"%{q.lower()}%"
        prefix = f"{q.upper()}%"
        rows = self.conn.execute(
            """
            SELECT kode, kategori_3, judul, includes_text, dagger, asterisk, halaman_pdf,
                   CASE WHEN catatan LIKE '%Indonesian Modification (IM)%' THEN 1 ELSE 0 END AS is_im
            FROM code
            WHERE UPPER(kode) LIKE ? OR judul LIKE ? OR includes_text LIKE ?
            ORDER BY
                CASE WHEN UPPER(kode) = UPPER(?) THEN 0
                     WHEN UPPER(kode) LIKE ? THEN 1
                     WHEN LOWER(judul) LIKE ? THEN 2
                     ELSE 3 END,
                is_im ASC,
                LENGTH(judul) ASC,
                kode
            LIMIT ?
            """,
            (prefix, like, like, q, prefix, like_low, limit),
        ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["is_im"] = bool(d.get("is_im"))
            out.append(d)
        return out

    def get_im_unspecified_map(self) -> Dict[str, dict]:
        """Return {parent_code: {kode, judul, is_im: True}} for ICD-10 IM unspecified expansions."""
        rows = self.conn.execute(
            """
            SELECT kode, judul, parent, kategori_3, catatan, halaman_pdf
            FROM code
            WHERE catatan LIKE '%Indonesian Modification (IM)%'
              AND LOWER(judul) LIKE '%unspecified%'
            ORDER BY kode
            """
        ).fetchall()
        out: Dict[str, dict] = {}
        for r in rows:
            kode = str(r["kode"] or "").strip().upper()
            if not kode:
                continue
            item = {
                "kode": kode,
                "judul": str(r["judul"] or "").strip(),
                "is_im": True,
                "catatan": str(r["catatan"] or "").strip(),
                "halaman_pdf": r["halaman_pdf"],
            }
            parent = str(r["parent"] or "").strip().upper()
            cat3 = str(r["kategori_3"] or "").strip().upper()
            if parent and parent != kode and parent not in out:
                out[parent] = item
            # For 4-char IM unspecified expansion on 3-char category (e.g. A91.9, B86.9, C64.9)
            if len(kode) == 5 and kode.endswith(".9") and cat3 and cat3 not in out:
                out[cat3] = item
        return out

    def search_index_fts(self, terms: List[str], limit: int = 30) -> List[dict]:
        """Search Vol 3 index terms via FTS5 and fallback LIKE when tokens are partial."""
        raw_words = []
        for term in terms:
            raw_words.extend(term.split())
        clean_tokens = ["".join(ch for ch in w if ch.isalnum()) for w in raw_words if w.strip()]
        clean_tokens = [t for t in clean_tokens if len(t) >= 2]
        if not clean_tokens:
            return []

        code_ref_rows = []
        for raw_w in raw_words:
            cw = raw_w.strip().upper().rstrip("†*")
            if re.match(r"^[A-TV-Z]\d{2}(?:\.?\d{0,2})$", cw):
                cw_nodot = cw.replace(".", "")
                code_ref_rows.extend(
                    self.conn.execute(
                        """
                        SELECT it.*, main.teks AS main_term_text
                        FROM index_term it
                        LEFT JOIN index_term main ON main.id = it.main_term_id
                        WHERE UPPER(REPLACE(COALESCE(it.kode_ref, ''), '.', '')) LIKE ?
                           OR UPPER(REPLACE(COALESCE(it.kode_alt_dagger, ''), '.', '')) LIKE ?
                        ORDER BY it.level ASC, it.id ASC
                        LIMIT ?
                        """,
                        (f"{cw_nodot}%", f"{cw_nodot}%", limit),
                    ).fetchall()
                )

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
        for r in list(code_ref_rows) + list(mod_and_rows) + list(main_rows) + list(sub_rows):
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
