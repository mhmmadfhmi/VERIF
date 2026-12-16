"""PyMuPDF parsers for WHO 2010 ICD-10 Volume 1 (Tabular) and Volume 3 (Index)."""

from pathlib import Path
import re
import sqlite3
from typing import Iterable, List, Optional, Tuple

try:
    import pymupdf as fitz
except ImportError:  # pragma: no cover
    fitz = None

CHAPTER_RE = re.compile(r"^Chapter\s+([IVXLC]+)\b", re.IGNORECASE)
BLOCK_RE = re.compile(r"^(.+?)\s*\(([A-Z]\d{2}-[A-Z]\d{2})\)$")
BLOCK_RANGE_ONLY_RE = re.compile(r"^\(\s*([A-Z]\d{2}-[A-Z]\d{2})\s*\)$")
TOC_RANGE_RE = re.compile(r"^(.+?)\s*\(\s*([A-Z]\d{2}-[A-Z]\d{2})\s*\)\s*$")
CAT3_RE = re.compile(r"^([A-Z]\d{2})([†*]?)\s+(.+)$")
CAT3_ONLY_RE = re.compile(r"^([A-Z]\d{2})([†*]?)$")
SUB4_RE = re.compile(r"^([A-Z]\d{2}\.\d)([†*]?)\s+(.+)$")
SUB4_ONLY_RE = re.compile(r"^([A-Z]\d{2}\.\d)([†*]?)$")
SUBDIV_HEADER_RE = re.compile(r"following\s+fourth-character\s+subdivisions", re.IGNORECASE)
SUBDIV_RANGE_RE = re.compile(r"\b([A-Z]\d{2})\s*-\s*([A-Z]\d{2})\b")
SUBDIV_ITEM_RE = re.compile(r"^\.(\d)([†*]?)\s+(.+)$")
SUBDIV_ONLY_RE = re.compile(r"^\.(\d)([†*]?)$")
EXCLUDE_TOKEN_RE = re.compile(r"([A-Z]\d{2}(?:\.\d|\.-)?(?:\s*-\s*[A-Z]\d{2}(?:\.\d|\.-)?)?)")

VOL3_DASH_RE = re.compile(r"^((?:[-\u2013]\s*)+)(.+)$")
VOL3_CODE_RE = re.compile(
    r"\b([A-Z]\d{2}(?:\s*\.\s*(?:\d|-))?[†*]?)"
    r"(?:\s*(?:\(\s*([A-Z]\d{2}(?:\s*\.\s*(?:\d|-))?[†*]?)\s*\)|([A-Z]\d{2}(?:\s*\.\s*(?:\d|-))?[†*]?)))?\s*$"
)
VOL3_SEE_RE = re.compile(r"(?:\(\s*|[\u2014\u2013-]+\s*)?\bsee\s+(also\s+)?(.+)$", re.IGNORECASE)
RUNNING_HEADER_RE = re.compile(
    r"^(?:Version for 2010|WHO.?s ICD-10(?:\s+version for 2010)?|Alphabetical Index Of Diseases And Nature Of Injury)\b",
    re.IGNORECASE,
)
NOTE_START_RE = re.compile(r"^Note\s*(?:[:\u2013\u2014-]|$)", re.IGNORECASE)
NEOPLASM_COLS = [
    (205, 242, "malignant primary"),
    (242, 278, "malignant secondary"),
    (278, 306, "in situ"),
    (306, 338, "benign"),
    (338, 999, "uncertain behaviour"),
]


def extract_exclude_targets(excludes_text: str) -> List[str]:
    """Extract normalized ICD-10 code or range tokens from an Excludes note."""
    if not excludes_text:
        return []
    seen = []
    cleaned = excludes_text.replace("\u2013", "-").replace("\u2014", "-")
    for match in EXCLUDE_TOKEN_RE.findall(cleaned):
        token = re.sub(r"\s+", "", match).replace(".-", "")
        if token not in seen:
            seen.append(token)
    return seen


def _is_running_chrome(line: str) -> bool:
    if not line:
        return True
    if RUNNING_HEADER_RE.match(line):
        return True
    if line.isdigit() and len(line) <= 4:
        return True
    return False


def _seed_vol1_from_toc(doc, conn: sqlite3.Connection, start_page: int, end_page: int) -> dict:
    """Populate Vol 1 hierarchy from PDF bookmarks when present."""
    toc = [t for t in doc.get_toc() if start_page <= t[2] <= end_page]
    if not toc:
        return {"chapters": 0, "blocks": 0, "categories": 0, "codes": 0}

    counts = {"chapters": 0, "blocks": 0, "categories": 0, "codes": 0}
    chap_idx = 0
    current_chapter_id = None
    current_block_id = None
    current_cat3 = None

    for level, raw_title, page_no in toc:
        title = " ".join(raw_title.split())
        if not title:
            continue

        range_m = TOC_RANGE_RE.match(title)
        if level == 1 and range_m:
            chap_idx += 1
            chap_label = f"CH{chap_idx}"
            chap_title, rentang = range_m.group(1).strip(), range_m.group(2)
            conn.execute(
                "INSERT OR IGNORE INTO chapter(nomor, judul, rentang_kode) VALUES (?, ?, ?)",
                (chap_label, chap_title, rentang),
            )
            current_chapter_id = conn.execute(
                "SELECT id FROM chapter WHERE nomor = ?", (chap_label,)
            ).fetchone()[0]
            conn.execute(
                "INSERT OR IGNORE INTO block(chapter_id, rentang, judul) VALUES (?, ?, ?)",
                (current_chapter_id, rentang, chap_title),
            )
            current_block_id = conn.execute(
                "SELECT id FROM block WHERE rentang = ?", (rentang,)
            ).fetchone()[0]
            counts["chapters"] += 1
            continue

        if range_m and current_chapter_id is not None:
            blk_title, rentang = range_m.group(1).strip(), range_m.group(2)
            conn.execute(
                "INSERT OR IGNORE INTO block(chapter_id, rentang, judul) VALUES (?, ?, ?)",
                (current_chapter_id, rentang, blk_title),
            )
            current_block_id = conn.execute(
                "SELECT id FROM block WHERE rentang = ?", (rentang,)
            ).fetchone()[0]
            counts["blocks"] += 1
            continue

        sub_m = SUB4_RE.match(title)
        if sub_m and current_cat3 is not None:
            kode, marker, judul = sub_m.group(1), sub_m.group(2), sub_m.group(3).strip()
            conn.execute(
                """
                INSERT OR IGNORE INTO code(
                    kode, kategori_3, judul, parent, dagger, asterisk, halaman_pdf
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (kode, current_cat3, judul, current_cat3, int(marker == "†"), int(marker == "*"), page_no),
            )
            counts["codes"] += 1
            continue

        cat_m = CAT3_RE.match(title)
        if cat_m and current_block_id is not None:
            kode3, marker, judul = cat_m.group(1), cat_m.group(2), cat_m.group(3).strip()
            conn.execute(
                "INSERT OR IGNORE INTO category(kode_3, judul, block_id, halaman_pdf) VALUES (?, ?, ?, ?)",
                (kode3, judul, current_block_id, page_no),
            )
            conn.execute(
                """
                INSERT OR IGNORE INTO code(
                    kode, kategori_3, judul, parent, dagger, asterisk, halaman_pdf
                ) VALUES (?, ?, ?, NULL, ?, ?, ?)
                """,
                (kode3, kode3, judul, int(marker == "†"), int(marker == "*"), page_no),
            )
            current_cat3 = kode3
            counts["categories"] += 1
            counts["codes"] += 1

    conn.commit()
    return counts


def parse_vol1_lines(lines_by_page: Iterable[Tuple[int, List[str]]], conn: sqlite3.Connection) -> dict:
    """Parse Volume 1 lines into chapter, block, category, code, and code_excludes tables."""
    # shortcut: line-state machine assumes standard WHO 2010 Vol 1 layout; verify sample pages on new editions.
    current_chapter_id = None
    current_block_id = None
    current_cat3 = None
    current_code = None
    active_section = None
    pending_chapter_no = None
    pending_chapter_title = None
    pending_code_header = None  # (kind, kode, marker)
    pending_subdiv_range = False
    pending_subdiv_item = None  # (digit, marker)
    prev_plain_line = ""
    subdiv_range: Optional[Tuple[str, str]] = None
    subdiv_items: List[Dict[str, Any]] = []  # {"digit", "dagger", "asterisk", "judul", "paired", "includes", "excludes", "notes"}

    counts = {"chapters": 0, "blocks": 0, "categories": 0, "codes": 0, "excludes": 0}
    section_buf: List[str] = []

    def flush_section(code_key: Optional[str], field: Optional[str], buf: List[str]) -> None:
        if not code_key or not field or not buf:
            return
        text = "\n".join(s.strip() for s in buf if s.strip()).strip()
        if not text:
            return
        col = {"includes": "includes_text", "excludes": "excludes_text", "note": "catatan"}[field]
        row = conn.execute(f"SELECT {col} FROM code WHERE kode = ?", (code_key,)).fetchone()
        if not row:
            return
        existing = row[0] or ""
        if text in existing:
            return
        merged = f"{existing}\n{text}" if existing else text
        conn.execute(f"UPDATE code SET {col} = ? WHERE kode = ?", (merged, code_key))
        if field == "excludes":
            for target in extract_exclude_targets(text):
                conn.execute(
                    "INSERT INTO code_excludes(kode_sumber, kode_atau_rentang_dikecualikan, teks_asli) VALUES (?, ?, ?)",
                    (code_key, target, text),
                )
                counts["excludes"] += 1

    def flush_subdiv_group() -> None:
        nonlocal subdiv_range, subdiv_items
        if not subdiv_range or not subdiv_items:
            subdiv_range = None
            subdiv_items = []
            return
        start_c, end_c = subdiv_range
        rows = conn.execute(
            "SELECT kode_3, halaman_pdf FROM category WHERE kode_3 >= ? AND kode_3 <= ?",
            (start_c, end_c),
        ).fetchall()
        for cat_row in rows:
            cat3 = cat_row["kode_3"]
            cat_page = cat_row["halaman_pdf"]
            for it in subdiv_items:
                sub_code = f"{cat3}.{it['digit']}"
                inc_str = "\n".join(it["includes"]).strip()
                exc_str = "\n".join(it["excludes"]).strip()
                note_str = "\n".join(it["notes"]).strip()
                conn.execute(
                    """
                    INSERT OR IGNORE INTO code(
                        kode, kategori_3, judul, parent, includes_text, excludes_text, catatan, dagger, asterisk, paired_code, halaman_pdf
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        sub_code,
                        cat3,
                        it["judul"],
                        cat3,
                        inc_str,
                        exc_str,
                        note_str,
                        it["dagger"],
                        it["asterisk"],
                        it["paired"],
                        cat_page,
                    ),
                )
                conn.execute(
                    """
                    UPDATE code
                    SET includes_text = CASE WHEN COALESCE(includes_text, '') = '' THEN ? ELSE includes_text END,
                        excludes_text = CASE WHEN COALESCE(excludes_text, '') = '' THEN ? ELSE excludes_text END,
                        catatan = CASE WHEN COALESCE(catatan, '') = '' THEN ? ELSE catatan END,
                        paired_code = CASE WHEN COALESCE(paired_code, '') = '' THEN ? ELSE paired_code END
                    WHERE kode = ?
                    """,
                    (inc_str, exc_str, note_str, it["paired"], sub_code),
                )
                counts["codes"] += 1
        subdiv_range = None
        subdiv_items = []

    def upsert_code_entry(kind: str, kode: str, marker: str, judul: str, page_no: int) -> None:
        nonlocal current_cat3, current_code
        dagger = 1 if marker == "†" else 0
        asterisk = 1 if marker == "*" else 0
        if kind == "cat3":
            if current_block_id is not None:
                conn.execute(
                    "INSERT OR IGNORE INTO category(kode_3, judul, block_id, halaman_pdf) VALUES (?, ?, ?, ?)",
                    (kode, judul, current_block_id, page_no),
                )
            cat_exists = conn.execute("SELECT kode_3 FROM category WHERE kode_3 = ?", (kode,)).fetchone()
            if cat_exists:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO code(
                        kode, kategori_3, judul, parent, dagger, asterisk, halaman_pdf
                    ) VALUES (?, ?, ?, NULL, ?, ?, ?)
                    """,
                    (kode, kode, judul, dagger, asterisk, page_no),
                )
                if dagger or asterisk:
                    conn.execute(
                        "UPDATE code SET dagger = MAX(dagger, ?), asterisk = MAX(asterisk, ?) WHERE kode = ?",
                        (dagger, asterisk, kode),
                    )
                current_cat3 = kode
                current_code = kode
                counts["codes"] += 1
        else:
            cat3 = kode.split(".")[0]
            cat_exists = conn.execute("SELECT kode_3 FROM category WHERE kode_3 = ?", (cat3,)).fetchone()
            if cat_exists:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO code(
                        kode, kategori_3, judul, parent, dagger, asterisk, halaman_pdf
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (kode, cat3, judul, cat3, dagger, asterisk, page_no),
                )
                if dagger or asterisk:
                    conn.execute(
                        "UPDATE code SET dagger = MAX(dagger, ?), asterisk = MAX(asterisk, ?) WHERE kode = ?",
                        (dagger, asterisk, kode),
                    )
                current_cat3 = cat3
                current_code = kode
                counts["codes"] += 1

    for page_no, lines in lines_by_page:
        for raw_line in lines:
            line = " ".join(raw_line.split())
            if _is_running_chrome(line):
                continue

            if pending_code_header:
                kind, kode, marker = pending_code_header
                pending_code_header = None
                upsert_code_entry(kind, kode, marker, line, page_no)
                continue

            if pending_subdiv_range:
                range_m = SUBDIV_RANGE_RE.search(line)
                if range_m:
                    pending_subdiv_range = False
                    subdiv_range = (range_m.group(1), range_m.group(2))
                    continue
                if re.match(r"^\.\d", line):
                    pending_subdiv_range = False

            if SUBDIV_HEADER_RE.search(line):
                flush_subdiv_group()
                range_m = SUBDIV_RANGE_RE.search(line)
                if range_m:
                    subdiv_range = (range_m.group(1), range_m.group(2))
                else:
                    pending_subdiv_range = True
                continue

            if pending_subdiv_item:
                d, marker = pending_subdiv_item
                pending_subdiv_item = None
                subdiv_items.append({
                    "digit": d,
                    "dagger": int(marker == "†"),
                    "asterisk": int(marker == "*"),
                    "judul": line,
                    "paired": "",
                    "includes": [],
                    "excludes": [],
                    "notes": [],
                })
                continue

            if subdiv_range:
                if CAT3_RE.match(line) or CAT3_ONLY_RE.match(line) or CHAPTER_RE.match(line):
                    pass
                else:
                    s_only = SUBDIV_ONLY_RE.match(line)
                    if s_only:
                        pending_subdiv_item = (s_only.group(1), s_only.group(2))
                        continue
                    sitem_m = SUBDIV_ITEM_RE.match(line)
                    if sitem_m:
                        subdiv_items.append({
                            "digit": sitem_m.group(1),
                            "dagger": int(sitem_m.group(2) == "†"),
                            "asterisk": int(sitem_m.group(2) == "*"),
                            "judul": sitem_m.group(3).strip(),
                            "paired": "",
                            "includes": [],
                            "excludes": [],
                            "notes": [],
                        })
                        continue
                    if subdiv_items:
                        pair_m = re.search(r"\(\s*([A-Z]\d{2}\.\d)\*\s*\)", line)
                        if pair_m and not subdiv_items[-1]["paired"]:
                            subdiv_items[-1]["paired"] = pair_m.group(1)
                        low_sub = line.lower()
                        if low_sub.startswith("excludes:"):
                            subdiv_items[-1]["excludes"].append(line.split(":", 1)[1].strip())
                        elif low_sub.startswith(("note:", "use additional ", "[see")):
                            subdiv_items[-1]["notes"].append(line)
                        elif not low_sub.startswith("includes:"):
                            subdiv_items[-1]["includes"].append(line)
                        continue

            chap_m = CHAPTER_RE.match(line)
            if chap_m:
                flush_subdiv_group()
                flush_section(current_code, active_section, section_buf)
                section_buf.clear()
                active_section = None
                current_code = None
                pending_chapter_no = chap_m.group(1).upper()
                pending_chapter_title = None
                continue

            if pending_chapter_no:
                range_m = re.search(r"\(\s*([A-Z]\d{2}-[A-Z]\d{2})\s*\)", line)
                if range_m:
                    rentang = range_m.group(1)
                    title = pending_chapter_title or line.replace(range_m.group(0), "").strip()
                    conn.execute(
                        "INSERT OR IGNORE INTO chapter(nomor, judul, rentang_kode) VALUES (?, ?, ?)",
                        (pending_chapter_no, title, rentang),
                    )
                    current_chapter_id = conn.execute(
                        "SELECT id FROM chapter WHERE rentang_kode = ? OR nomor = ?",
                        (rentang, pending_chapter_no),
                    ).fetchone()[0]
                    counts["chapters"] += 1
                    pending_chapter_no = None
                    pending_chapter_title = None
                else:
                    pending_chapter_title = f"{pending_chapter_title} {line}".strip() if pending_chapter_title else line
                continue

            block_range_only = BLOCK_RANGE_ONLY_RE.match(line)
            if block_range_only and current_chapter_id is not None and not line.lower().startswith(("includes:", "excludes:")):
                # Only treat as a block header when not inside a continuation like "( O00-O99 )".
                if not active_section or (prev_plain_line and not prev_plain_line.endswith((":", "·", ")")) and not prev_plain_line.startswith("·") and len(prev_plain_line) < 60):
                    if prev_plain_line and section_buf and section_buf[-1] == prev_plain_line:
                        section_buf.pop()
                    flush_subdiv_group()
                    flush_section(current_code, active_section, section_buf)
                    section_buf.clear()
                    active_section = None
                    current_code = None
                    rentang_blk = block_range_only.group(1)
                    judul_blk = prev_plain_line or rentang_blk
                    conn.execute(
                        "INSERT OR IGNORE INTO block(chapter_id, rentang, judul) VALUES (?, ?, ?)",
                        (current_chapter_id, rentang_blk, judul_blk),
                    )
                    current_block_id = conn.execute(
                        "SELECT id FROM block WHERE rentang = ?", (rentang_blk,)
                    ).fetchone()[0]
                    counts["blocks"] += 1
                    prev_plain_line = ""
                    continue

            block_m = BLOCK_RE.match(line)
            if block_m and current_chapter_id is not None and not line.lower().startswith(("includes:", "excludes:")):
                flush_subdiv_group()
                flush_section(current_code, active_section, section_buf)
                section_buf.clear()
                active_section = None
                current_code = None
                judul_blk, rentang_blk = block_m.group(1).strip(), block_m.group(2)
                conn.execute(
                    "INSERT OR IGNORE INTO block(chapter_id, rentang, judul) VALUES (?, ?, ?)",
                    (current_chapter_id, rentang_blk, judul_blk),
                )
                current_block_id = conn.execute(
                    "SELECT id FROM block WHERE rentang = ?", (rentang_blk,)
                ).fetchone()[0]
                counts["blocks"] += 1
                prev_plain_line = ""
                continue
                continue

            sub_only = SUB4_ONLY_RE.match(line)
            if sub_only:
                flush_subdiv_group()
                flush_section(current_code, active_section, section_buf)
                section_buf.clear()
                active_section = None
                pending_code_header = ("sub4", sub_only.group(1), sub_only.group(2))
                continue

            sub_m = SUB4_RE.match(line)
            if sub_m:
                flush_subdiv_group()
                flush_section(current_code, active_section, section_buf)
                section_buf.clear()
                active_section = None
                upsert_code_entry("sub4", sub_m.group(1), sub_m.group(2), sub_m.group(3).strip(), page_no)
                continue

            cat_only = CAT3_ONLY_RE.match(line)
            if cat_only:
                flush_subdiv_group()
                flush_section(current_code, active_section, section_buf)
                section_buf.clear()
                active_section = None
                pending_code_header = ("cat3", cat_only.group(1), cat_only.group(2))
                continue

            cat_m = CAT3_RE.match(line)
            if cat_m and not line.lower().startswith(("includes:", "excludes:", "note:")):
                flush_subdiv_group()
                flush_section(current_code, active_section, section_buf)
                section_buf.clear()
                active_section = None
                upsert_code_entry("cat3", cat_m.group(1), cat_m.group(2), cat_m.group(3).strip(), page_no)
                continue

            lower = line.lower()
            if lower.startswith("includes:"):
                flush_section(current_code, active_section, section_buf)
                section_buf = [line.split(":", 1)[1].strip()]
                active_section = "includes"
            elif lower.startswith("excludes:"):
                flush_section(current_code, active_section, section_buf)
                section_buf = [line.split(":", 1)[1].strip()]
                active_section = "excludes"
            elif lower.startswith(("note:", "use additional ", "[see ", "see site code")):
                flush_section(current_code, active_section, section_buf)
                section_buf = [line.split(":", 1)[1].strip() if lower.startswith("note:") else line]
                active_section = "note"
            elif active_section:
                section_buf.append(line)
            elif current_code:
                section_buf = [line]
                active_section = "includes"
            prev_plain_line = line

    flush_subdiv_group()
    flush_section(current_code, active_section, section_buf)
    conn.commit()
    return counts


def parse_vol3_lines(lines_by_page: Iterable[Tuple[int, List[str]]], conn: sqlite3.Connection) -> dict:
    """Parse Volume 3 Alphabetical Index lines into hierarchical index_term rows."""
    stack: List[Tuple[int, int]] = []
    main_term_id: Optional[int] = None
    inserted = 0

    for page_no, lines in lines_by_page:
        for raw_line in lines:
            line = " ".join(raw_line.split())
            if _is_running_chrome(line):
                continue

            dash_m = VOL3_DASH_RE.match(line)
            if dash_m:
                level = dash_m.group(1).count("-") + dash_m.group(1).count("\u2013")
                body = dash_m.group(2).strip()
            else:
                level = 0
                body = line

            kode_ref = ""
            kode_alt = ""
            code_m = VOL3_CODE_RE.search(body)
            if code_m:
                c1 = re.sub(r"\s+", "", code_m.group(1)).replace(".-", "")
                c2_raw = code_m.group(2) or code_m.group(3)
                if c2_raw:
                    c2 = re.sub(r"\s+", "", c2_raw).replace(".-", "")
                    if "†" in c1 and "†" not in c2:
                        kode_alt = re.sub(r"[†*]", "", c1)
                        kode_ref = re.sub(r"[†*]", "", c2)
                    else:
                        kode_ref = re.sub(r"[†*]", "", c1)
                        kode_alt = re.sub(r"[†*]", "", c2)
                else:
                    kode_ref = re.sub(r"[†*]", "", c1)
                body = body[: code_m.start()].strip().rstrip(",")

            see = ""
            see_also = ""
            see_m = VOL3_SEE_RE.search(body)
            if see_m:
                if see_m.group(1):
                    see_also = see_m.group(2).strip().rstrip(")")
                else:
                    see = see_m.group(2).strip().rstrip(")")
                body = body[: see_m.start()].strip().rstrip(",")

            if not body and not see and not see_also:
                continue
            if body.strip("- \u2013\u2014") == "" and not see and not see_also:
                continue

            while stack and stack[-1][0] >= level:
                stack.pop()
            parent_id = stack[-1][1] if stack else None

            cur = conn.execute(
                """
                INSERT INTO index_term(
                    main_term_id, parent_id, level, teks, kode_ref, kode_alt_dagger,
                    see, see_also, halaman_pdf
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    main_term_id if level > 0 else None,
                    parent_id,
                    level,
                    body or see or see_also,
                    kode_ref,
                    kode_alt,
                    see,
                    see_also,
                    page_no,
                ),
            )
            row_id = cur.lastrowid
            if level == 0:
                main_term_id = row_id
                conn.execute("UPDATE index_term SET main_term_id = ? WHERE id = ?", (row_id, row_id))
            stack.append((level, row_id))
            inserted += 1

    conn.commit()
    return {"index_terms": inserted}


def _iter_vol1_pages(pdf_path: Path, start_page: int = 1, end_page: Optional[int] = None):
    if fitz is None:
        raise RuntimeError("PyMuPDF is required to parse PDF files.")
    with fitz.open(str(pdf_path)) as doc:
        last = min(end_page or len(doc), len(doc))
        for page_idx in range(max(0, start_page - 1), last):
            yield page_idx + 1, doc[page_idx].get_text("text").splitlines()


def _extract_neoplasm_table_entries(page) -> List[str]:
    """Parse a 5-column WHO 2010 Table of Neoplasms page into hierarchical Vol 3 entries."""
    entries: List[str] = []
    rows_by_y = {}
    for block in page.get_text("dict").get("blocks", []):
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            y0 = line["bbox"][1]
            if y0 < 48 or y0 > page.rect.height - 45:
                continue
            for span in line.get("spans", []):
                txt = " ".join(span["text"].split())
                if not txt:
                    continue
                bucket = next((yk for yk in rows_by_y if abs(yk - y0) <= 2.5), None)
                if bucket is None:
                    bucket = y0
                    rows_by_y[bucket] = []
                rows_by_y[bucket].append((span["bbox"][0], txt))

    in_note = False
    for yk in sorted(rows_by_y):
        spans = sorted(rows_by_y[yk])
        full_line = " ".join(t for _, t in spans)
        if _is_running_chrome(full_line) or "____Malignant" in full_line or "Primary Secondary" in full_line or "or unknown" in full_line or "behaviour" == full_line.strip().lower():
            continue
        if NOTE_START_RE.match(full_line):
            in_note = True
            continue
        if full_line.startswith("Neoplasm, neoplastic"):
            in_note = False
            entries.append("Neoplasm, neoplastic")
            continue
        if in_note:
            if VOL3_DASH_RE.match(full_line):
                in_note = False
            else:
                continue

        site_parts = [t for x0, t in spans if x0 < 205]
        site_text = " ".join(site_parts).replace("<>", "").rstrip(".… ").strip()
        if not site_text:
            continue

        dash_m = VOL3_DASH_RE.match(site_text)
        if dash_m:
            sub_level = dash_m.group(1).count("-") + dash_m.group(1).count("\u2013")
            site_clean = dash_m.group(2).strip()
            site_prefix = "- " * sub_level
        else:
            sub_level = 1
            site_clean = site_text
            site_prefix = "- "

        entries.append(f"{site_prefix}{site_clean}".strip())
        child_prefix = "- " * (sub_level + 1)
        for x0, txt in spans:
            if x0 < 205:
                continue
            code_m = re.search(r"\b([A-Z]\d{2}(?:\.\d)?)\b", txt)
            if not code_m:
                continue
            code_val = code_m.group(1)
            for lo, hi, label in NEOPLASM_COLS:
                if lo <= x0 < hi:
                    entries.append(f"{child_prefix}{label} {code_val}")
                    break

    return entries


def _iter_vol3_merged_entries(pdf_path: Path, start_page: int = 1, end_page: Optional[int] = None):
    """Extract logical Vol 3 entries per page by merging wrapped continuation lines using x0 & bold font."""
    if fitz is None:
        raise RuntimeError("PyMuPDF is required to parse PDF files.")
    with fitz.open(str(pdf_path)) as doc:
        last = min(end_page or len(doc), len(doc))
        for page_idx in range(max(0, start_page - 1), last):
            page = doc[page_idx]
            page_text = page.get_text("text")
            if "Primary" in page_text and "Secondary" in page_text and "In situ" in page_text and "Benign" in page_text:
                yield page_idx + 1, _extract_neoplasm_table_entries(page)
                continue

            mid_x = page.rect.width / 2.0
            left_lines = []
            right_lines = []
            for block in page.get_text("dict").get("blocks", []):
                if block.get("type") != 0:
                    continue
                for line in block.get("lines", []):
                    y0 = line["bbox"][1]
                    if y0 < 48 or y0 > page.rect.height - 45:
                        continue
                    spans = [s for s in line.get("spans", []) if s["text"].strip()]
                    if not spans:
                        continue
                    text = " ".join(" ".join(s["text"].split()) for s in spans).strip()
                    if _is_running_chrome(text):
                        continue
                    x0 = spans[0]["bbox"][0]
                    is_bold = "Bold" in spans[0].get("font", "")
                    target = left_lines if x0 < mid_x else right_lines
                    target.append((y0, x0, is_bold, text))

            merged_entries: List[str] = []
            for col_lines in (left_lines, right_lines):
                if not col_lines:
                    continue
                col_lines.sort(key=lambda item: (item[0], item[1]))
                anchor_xs = [x for _, x, b, t in col_lines if b or t.startswith("-")]
                col_base_x = min(anchor_xs) if anchor_xs else min(x for _, x, _, _ in col_lines)
                has_bold = any(b for _, _, b, _ in col_lines)

                in_note = False
                for _, x0, is_bold, text in col_lines:
                    if NOTE_START_RE.match(text):
                        in_note = True
                        continue
                    is_dash = bool(VOL3_DASH_RE.match(text))
                    is_new_main = (
                        (is_bold and x0 <= col_base_x + 5.0)
                        if has_bold
                        else (x0 <= col_base_x + 2.0)
                    ) and not is_dash
                    if in_note:
                        if is_new_main or is_dash:
                            in_note = False
                        else:
                            continue

                    parts = re.split(r"(?<=[^\s-])\s+(?=(?:-\s+)+[A-Za-z(])", text)
                    for p_idx, part in enumerate(parts):
                        p_dash = bool(VOL3_DASH_RE.match(part))
                        if p_idx > 0 or p_dash or is_new_main or not merged_entries:
                            merged_entries.append(part)
                        else:
                            merged_entries[-1] = f"{merged_entries[-1]} {part}"

            yield page_idx + 1, merged_entries


def parse_vol1_pdf(pdf_path: Path, conn: sqlite3.Connection, start_page: int = 1, end_page: Optional[int] = None) -> dict:
    """Parse a WHO 2010 Volume 1 Tabular PDF into SQLite (TOC hierarchy + page text)."""
    if fitz is None:
        raise RuntimeError("PyMuPDF is required to parse PDF files.")
    with fitz.open(str(pdf_path)) as doc:
        last = min(end_page or len(doc), len(doc))
        toc_counts = _seed_vol1_from_toc(doc, conn, start_page, last)

    text_counts = parse_vol1_lines(_iter_vol1_pages(Path(pdf_path), start_page, end_page), conn)
    merged = {
        "chapters": max(toc_counts["chapters"], text_counts["chapters"]),
        "blocks": max(toc_counts["blocks"], text_counts["blocks"]),
        "categories": conn.execute("SELECT COUNT(*) FROM category").fetchone()[0],
        "codes": conn.execute("SELECT COUNT(*) FROM code").fetchone()[0],
        "excludes": conn.execute("SELECT COUNT(*) FROM code_excludes").fetchone()[0],
    }
    conn.execute("INSERT OR REPLACE INTO dictionary_meta(key, value) VALUES ('source_mode', 'pdf_who_2010')")
    conn.execute(
        "INSERT OR REPLACE INTO dictionary_meta(key, value) VALUES ('source_note', ?)",
        (f"Diimpor dari PDF Vol 1: {Path(pdf_path).name} ({merged['codes']} kode)",),
    )
    conn.commit()
    return merged


def parse_vol3_pdf(pdf_path: Path, conn: sqlite3.Connection, start_page: int = 1, end_page: Optional[int] = None) -> dict:
    """Parse a WHO 2010 Volume 3 Alphabetical Index two-column PDF into SQLite."""
    return parse_vol3_lines(_iter_vol3_merged_entries(Path(pdf_path), start_page, end_page), conn)
