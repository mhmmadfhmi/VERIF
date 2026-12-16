"""PDF parser for official ICD-9-CM Tabular List and Alphabetic Index to Procedures."""

from pathlib import Path
import re
import sqlite3
from typing import Dict, List, Optional, Tuple

import pdfplumber
import pypdf

from .db import init_db, reset_dictionary_tables

CHAPTER_OUTLINE_RE = re.compile(r"^(\d+[A-Z]?)\.\s*(.+?)\s*(?:\((\d{2}(?:-\d{2})?)\))?\s*$")
CAT2_RE = re.compile(r"^(\d{2})\s+(.+)$")
CODE3_RE = re.compile(r"^(\d{2}\.\d)\s+(.+)$")
CODE4_RE = re.compile(r"^(\d{2}\.\d{2})\s+(.+)$")
EXCLUDE_TOKEN_RE = re.compile(r"\b(\d{2}(?:\.\d{1,2})?(?:\s*-\s*\d{2}(?:\.\d{1,2})?)?)\b")

INDEX_CODE_RE = re.compile(r"\b(\d{2}\s*\.\s*\d(?:\s*\d)?)\s*$")
INDEX_SEE_RE = re.compile(r"(?:\(\s*|[-–—]+\s*)?\bsee\s+(also\s+)?(.+)$", re.IGNORECASE)


def _clean_tabular_title(text: str) -> str:
    s = re.sub(r"[\uf000-\uf8ff®]+", " ", text or "")
    s = re.sub(r"\b4th\s+digit\s+required\b", "", s, flags=re.IGNORECASE)
    return " ".join(s.split()).strip(" -–—")


def _is_tabular_chrome(line: str) -> bool:
    if not line:
        return True
    low = line.lower()
    if low.startswith("icd-9-cm tabular list"):
        return True
    if "non or procedure but affects thaidrg" in low or ".1 or procedure" in low:
        return True
    if "new code" in low and "revised code" in low:
        return True
    if line.isdigit() and len(line) <= 4:
        return True
    if re.fullmatch(r"[A-Z0-9 ,.&/-]+\(\d{2}(?:-\d{2})?\)", line):
        return True
    return False


def _extract_exclude_targets(excludes_text: str) -> List[str]:
    if not excludes_text:
        return []
    cleaned = excludes_text.replace("\u2013", "-").replace("\u2014", "-")
    seen: List[str] = []
    for m in EXCLUDE_TOKEN_RE.findall(cleaned):
        tok = re.sub(r"\s+", "", m)
        if tok not in seen:
            seen.append(tok)
    return seen


def _find_index_start_page(reader: pypdf.PdfReader) -> int:
    for i, page in enumerate(reader.pages):
        if i < 200:
            continue
        lines = [ln.strip() for ln in (page.extract_text() or "").splitlines() if ln.strip()]
        if any(ln.lower() == "index to procedures" for ln in lines[:6]):
            return i + 2  # Title page + blank verso -> "A" starts 2 pages later
    return 274


def _load_chapters_from_outline(reader: pypdf.PdfReader, conn: sqlite3.Connection) -> List[Tuple[int, int, int]]:
    """Populate chapters from PDF outline and return [(start_cat, end_cat, chapter_id)]."""
    ranges: List[Tuple[int, int, int]] = []
    for item in reader.outline:
        if isinstance(item, list):
            continue
        title = " ".join(str(getattr(item, "title", "") or "").split())
        m = CHAPTER_OUTLINE_RE.match(title)
        if not m:
            continue
        chap_no = m.group(1)
        chap_title = m.group(2).strip()
        rng = m.group(3) or ""
        if not rng:
            continue
        if "-" in rng:
            a_s, b_s = rng.split("-", 1)
            a_i, b_i = int(a_s), int(b_s)
        else:
            a_i = b_i = int(rng)
        conn.execute(
            "INSERT OR IGNORE INTO chapter(nomor, judul, rentang_kode) VALUES (?, ?, ?)",
            (chap_no, chap_title, rng),
        )
        cid = conn.execute("SELECT id FROM chapter WHERE nomor = ?", (chap_no,)).fetchone()[0]
        ranges.append((a_i, b_i, cid))

    if not ranges:
        conn.execute(
            "INSERT OR IGNORE INTO chapter(nomor, judul, rentang_kode) VALUES ('0-16', 'ICD-9-CM Procedures', '00-99')"
        )
        cid = conn.execute("SELECT id FROM chapter WHERE nomor = '0-16'").fetchone()[0]
        ranges.append((0, 99, cid))
    return ranges


def _chapter_id_for_cat(cat2: str, ranges: List[Tuple[int, int, int]]) -> int:
    num = int(cat2)
    for lo, hi, cid in ranges:
        if lo <= num <= hi:
            return cid
    return ranges[-1][2]


def _parse_tabular_pages(
    reader: pypdf.PdfReader,
    pdf_path: Path,
    conn: sqlite3.Connection,
    start_idx: int,
    end_idx: int,
    chap_ranges: List[Tuple[int, int, int]],
) -> dict:
    counts = {"categories": 0, "codes": 0, "excludes": 0}
    cur_cat: Optional[str] = None
    cur_code: Optional[str] = None
    cur_3: Optional[str] = None
    cur_section: str = "terms"  # terms | includes | excludes | note

    pending_excludes: Dict[str, List[str]] = {}
    pending_includes: Dict[str, List[str]] = {}
    pending_notes: Dict[str, List[str]] = {}
    cat_includes: Dict[str, List[str]] = {}
    cat_excludes: Dict[str, List[str]] = {}

    def _ensure_category(cat2: str, title: str, page_no: int) -> None:
        nonlocal cur_cat, counts
        clean_t = _clean_tabular_title(title) or f"Procedures {cat2}"
        cid = _chapter_id_for_cat(cat2, chap_ranges)
        res = conn.execute(
            "INSERT OR IGNORE INTO category(kode_2, judul, chapter_id, halaman_pdf) VALUES (?, ?, ?, ?)",
            (cat2, clean_t, cid, page_no),
        )
        if res.rowcount:
            counts["categories"] += 1
        cur_cat = cat2

    def _ensure_code(kode: str, cat2: str, title: str, parent: Optional[str], page_no: int) -> None:
        nonlocal counts
        clean_t = _clean_tabular_title(title) or kode
        res = conn.execute(
            "INSERT OR IGNORE INTO code(kode, kategori_2, judul, parent, halaman_pdf) VALUES (?, ?, ?, ?, ?)",
            (kode, cat2, clean_t, parent, page_no),
        )
        if res.rowcount:
            counts["codes"] += 1

    plumber_pdf = None
    try:
        for p_idx in range(start_idx, end_idx):
            page_no = p_idx + 1
            try:
                raw_txt = reader.pages[p_idx].extract_text() or ""
            except Exception:
                if plumber_pdf is None:
                    plumber_pdf = pdfplumber.open(str(pdf_path))
                raw_txt = plumber_pdf.pages[p_idx].extract_text() or ""
            for raw_ln in raw_txt.splitlines():
                line = re.sub(r"[\uf000-\uf8ff]+", " ", raw_ln).strip()
                line = re.sub(r"\s+", " ", line).strip()
                if _is_tabular_chrome(line):
                    continue

                m4 = CODE4_RE.match(line)
                if m4:
                    kode = m4.group(1)
                    cat2 = kode[:2]
                    if cur_cat != cat2:
                        _ensure_category(cat2, f"Procedures {cat2}", page_no)
                    parent3 = kode[:4]  # e.g. 93.3
                    if cur_3 != parent3:
                        _ensure_code(parent3, cat2, _clean_tabular_title(m4.group(2)), None, page_no)
                        cur_3 = parent3
                    _ensure_code(kode, cat2, m4.group(2), parent3, page_no)
                    cur_code = kode
                    cur_section = "terms"
                    continue

                m3 = CODE3_RE.match(line)
                if m3:
                    kode = m3.group(1)
                    cat2 = kode[:2]
                    if cur_cat != cat2:
                        _ensure_category(cat2, f"Procedures {cat2}", page_no)
                    _ensure_code(kode, cat2, m3.group(2), None, page_no)
                    cur_3 = kode
                    cur_code = kode
                    cur_section = "terms"
                    continue

                m2 = CAT2_RE.match(line)
                if m2 and "." not in line[:6] and len(m2.group(2)) >= 4 and not m2.group(2)[0].isdigit():
                    cat2 = m2.group(1)
                    _ensure_category(cat2, m2.group(2), page_no)
                    cur_3 = None
                    cur_code = None
                    cur_section = "terms"
                    continue

                low = line.lower()
                if low.startswith("excludes:"):
                    cur_section = "excludes"
                    body = line.split(":", 1)[1].strip()
                    if body:
                        if cur_code:
                            pending_excludes.setdefault(cur_code, []).append(body)
                        elif cur_cat:
                            cat_excludes.setdefault(cur_cat, []).append(body)
                    continue
                if low.startswith("includes:"):
                    cur_section = "includes"
                    body = line.split(":", 1)[1].strip()
                    if body:
                        if cur_code:
                            pending_includes.setdefault(cur_code, []).append(body)
                        elif cur_cat:
                            cat_includes.setdefault(cur_cat, []).append(body)
                    continue
                if low.startswith(("code also", "note:", "omit code", "code first")):
                    cur_section = "note"
                    if cur_code:
                        pending_notes.setdefault(cur_code, []).append(line)
                    continue

                if cur_code:
                    clean_line = _clean_tabular_title(line)
                    if not clean_line:
                        continue
                    if cur_section == "excludes":
                        pending_excludes.setdefault(cur_code, []).append(clean_line)
                    elif cur_section == "note":
                        pending_notes.setdefault(cur_code, []).append(clean_line)
                    else:
                        pending_includes.setdefault(cur_code, []).append(clean_line)
                elif cur_cat:
                    clean_line = _clean_tabular_title(line)
                    if clean_line:
                        if cur_section == "excludes":
                            cat_excludes.setdefault(cur_cat, []).append(clean_line)
                        else:
                            cat_includes.setdefault(cur_cat, []).append(clean_line)

    finally:
        if plumber_pdf is not None:
            plumber_pdf.close()

    for cat2, lines in cat_includes.items():
        conn.execute(
            "UPDATE category SET includes_text = ? WHERE kode_2 = ?",
            (" | ".join(lines)[:2000], cat2),
        )
    for cat2, lines in cat_excludes.items():
        conn.execute(
            "UPDATE category SET excludes_text = ? WHERE kode_2 = ?",
            (" | ".join(lines)[:2000], cat2),
        )

    for kode, lines in pending_includes.items():
        conn.execute(
            "UPDATE code SET includes_text = ? WHERE kode = ?",
            (" | ".join(lines)[:2000], kode),
        )
    for kode, lines in pending_notes.items():
        conn.execute(
            "UPDATE code SET catatan = ? WHERE kode = ?",
            (" ".join(lines)[:1500], kode),
        )
    for kode, lines in pending_excludes.items():
        joined = "; ".join(lines)[:2000]
        conn.execute("UPDATE code SET excludes_text = ? WHERE kode = ?", (joined, kode))
        for target in _extract_exclude_targets(joined):
            conn.execute(
                "INSERT INTO code_excludes(kode_sumber, kode_atau_rentang_dikecualikan, teks_asli) VALUES (?, ?, ?)",
                (kode, target, joined[:500]),
            )
            counts["excludes"] += 1

    conn.commit()
    return counts


def _extract_index_column_lines(page, plumber_page=None) -> List[Tuple[int, float, str]]:
    """Extract ordered (col_idx, x_min, line_text) from a 2-column ICD-9 Index page."""
    mid_x = float(page.mediabox.width) * 0.49
    frags: List[Tuple[int, float, float, str]] = []

    def _visitor(text: str, cm, tm, fontDict, fontSize) -> None:
        if not text:
            return
        x = float(tm[4])
        y = float(tm[5])
        if y >= 538.0 or y <= 40.0:
            return
        clean = text.replace("\n", " ")
        if not clean.strip():
            return
        col = 0 if x < mid_x else 1
        frags.append((col, round(y, 1), x, clean))

    try:
        page.extract_text(visitor_text=_visitor)
    except Exception:
        frags.clear()
        if plumber_page is not None:
            h = float(plumber_page.height)
            w = float(plumber_page.width)
            mid_p = w * 0.49
            for wd in plumber_page.extract_words(keep_blank_chars=False) or []:
                y_bottom = h - float(wd["top"])
                if y_bottom >= 538.0 or y_bottom <= 40.0:
                    continue
                x0 = float(wd["x0"])
                col = 0 if x0 < mid_p else 1
                frags.append((col, round(y_bottom, 1), x0, wd["text"] + " "))

    out: List[Tuple[int, float, str]] = []
    for col in (0, 1):
        col_frags = [f for f in frags if f[0] == col]
        by_y: Dict[float, List[Tuple[float, str]]] = {}
        for _, y, x, txt in col_frags:
            by_y.setdefault(y, []).append((x, txt))
        for y in sorted(by_y.keys(), reverse=True):
            row_frags = sorted(by_y[y], key=lambda t: t[0])
            x_min = row_frags[0][0]
            joined = "".join(t[1] for t in row_frags)
            joined = re.sub(r"\s+", " ", joined).strip()
            joined = re.sub(r"(\d{2})\s*\.\s*(\d)(?:\s+(\d))?\b", lambda m: f"{m.group(1)}.{m.group(2)}{m.group(3) or ''}", joined)
            if not joined or joined.isdigit() or re.fullmatch(r"[A-Z]\.?", joined):
                continue
            if "icd-9-cm index to procedures" in joined.lower():
                continue
            out.append((col, x_min, joined))
    return out


def _parse_index_pages(
    reader: pypdf.PdfReader,
    pdf_path: Path,
    conn: sqlite3.Connection,
    start_idx: int,
    end_idx: int,
) -> int:
    total_terms = 0
    stack: Dict[int, int] = {}
    main_ids_by_name: Dict[str, int] = {}
    current_main_id: Optional[int] = None

    plumber_pdf = None
    try:
        for p_idx in range(start_idx, end_idx):
            page_no = p_idx + 1
            try:
                raw_lines = _extract_index_column_lines(reader.pages[p_idx])
            except Exception:
                raw_lines = []
            if not raw_lines:
                if plumber_pdf is None:
                    plumber_pdf = pdfplumber.open(str(pdf_path))
                raw_lines = _extract_index_column_lines(reader.pages[p_idx], plumber_page=plumber_pdf.pages[p_idx])

            for col in (0, 1):
                col_lines = [(x, txt) for c, x, txt in raw_lines if c == col]
                if not col_lines:
                    continue
                base_x = min(x for x, _ in col_lines)

                merged_lines: List[Tuple[float, str]] = []
                for x, txt in col_lines:
                    is_cont_wrap = False
                    if merged_lines:
                        prev_x, prev_txt = merged_lines[-1]
                        prev_has_code = bool(INDEX_CODE_RE.search(prev_txt) or INDEX_SEE_RE.search(prev_txt) or prev_txt.endswith("---Cont."))
                        if (
                            re.match(r"^\d{2}\.\d{1,2}\b", txt)
                            or txt.startswith("(")
                            or (not prev_has_code and x - prev_x >= 10.0)
                        ):
                            is_cont_wrap = True
                    if is_cont_wrap:
                        prev_x, prev_txt = merged_lines[-1]
                        merged_lines[-1] = (prev_x, f"{prev_txt} {txt}".strip())
                    else:
                        merged_lines.append((x, txt))

                for x, line in merged_lines:
                    rel_x = max(0.0, x - base_x)
                    level = max(0, min(5, round(rel_x / 8.0)))

                    is_cont = False
                    if line.endswith("---Cont.") or "---Cont." in line:
                        is_cont = True
                        line = line.replace("---Cont.", "").strip()

                    see = ""
                    see_also = ""
                    m_see = INDEX_SEE_RE.search(line)
                    if m_see:
                        target = re.sub(r"[\s()]+$", "", m_see.group(2)).strip()
                        if m_see.group(1):
                            see_also = target
                        else:
                            see = target
                        line_clean = line[: m_see.start()].strip(" -–—,")
                    else:
                        line_clean = line

                    kode_ref = ""
                    m_code = INDEX_CODE_RE.search(line_clean)
                    if m_code:
                        kode_ref = re.sub(r"\s+", "", m_code.group(1))
                        teks = line_clean[: m_code.start()].strip(" -–—,")
                    else:
                        teks = line_clean.strip(" -–—,")

                    if not teks:
                        continue

                    if level == 0:
                        key_main = teks.lower()
                        if is_cont and key_main in main_ids_by_name:
                            current_main_id = main_ids_by_name[key_main]
                            stack = {0: current_main_id}
                            continue
                        cur = conn.execute(
                            """
                            INSERT INTO index_term(main_term_id, parent_id, level, teks, kode_ref, see, see_also, halaman_pdf)
                            VALUES (NULL, NULL, 0, ?, ?, ?, ?, ?)
                            """,
                            (teks, kode_ref, see, see_also, page_no),
                        )
                        new_id = cur.lastrowid
                        conn.execute("UPDATE index_term SET main_term_id = ? WHERE id = ?", (new_id, new_id))
                        current_main_id = new_id
                        main_ids_by_name[key_main] = new_id
                        stack = {0: new_id}
                        total_terms += 1
                    else:
                        parent_id = None
                        for lvl in range(level - 1, -1, -1):
                            if lvl in stack:
                                parent_id = stack[lvl]
                                break
                        cur = conn.execute(
                            """
                            INSERT INTO index_term(main_term_id, parent_id, level, teks, kode_ref, see, see_also, halaman_pdf)
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            (current_main_id, parent_id, level, teks, kode_ref, see, see_also, page_no),
                        )
                        new_id = cur.lastrowid
                        stack[level] = new_id
                        for lvl in list(stack.keys()):
                            if lvl > level:
                                del stack[lvl]
                        total_terms += 1
    finally:
        if plumber_pdf is not None:
            plumber_pdf.close()

    conn.commit()
    return total_terms


def import_icd9_pdf_to_db(pdf_path: Path, db_path: Optional[Path] = None) -> dict:
    """Parse an official ICD-9-CM PDF (Tabular List + Index to Procedures) into SQLite."""
    from .db import DEFAULT_DB_PATH

    target_db = Path(db_path or DEFAULT_DB_PATH)
    conn = init_db(target_db)
    reset_dictionary_tables(conn)

    reader = pypdf.PdfReader(str(pdf_path))
    total_pages = len(reader.pages)
    chap_ranges = _load_chapters_from_outline(reader, conn)

    # First chapter page (00. Procedures) starts at page 11 (index 10)
    tabular_start = 10
    index_start = _find_index_start_page(reader)
    tabular_end = max(tabular_start + 1, index_start - 2)

    tab_counts = _parse_tabular_pages(reader, Path(pdf_path), conn, tabular_start, tabular_end, chap_ranges)
    idx_count = _parse_index_pages(reader, Path(pdf_path), conn, index_start, total_pages)

    meta_pairs = {
        "source_mode": "official_icd9cm_pdf",
        "source_note": f"ICD-9-CM Official PDF ({Path(pdf_path).name}, {total_pages} halaman)",
    }
    for k, v in meta_pairs.items():
        conn.execute("INSERT OR REPLACE INTO dictionary_meta(key, value) VALUES (?, ?)", (k, v))
    conn.commit()

    return {
        "chapters": len(chap_ranges),
        "categories": tab_counts["categories"],
        "codes": tab_counts["codes"],
        "excludes": tab_counts["excludes"],
        "index_terms": idx_count,
        "db_path": str(target_db),
    }
