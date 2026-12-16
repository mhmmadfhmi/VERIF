"""Parser and non-destructive merger for Kemenkes ICD-10 2010 Indonesian Modification (IM) PDF."""

from pathlib import Path
import re
import sqlite3
from typing import Any, Dict, List, Optional

import pdfplumber

from app.services.icd10.parser import extract_exclude_targets

DEFAULT_IM_PDF_PATH = Path(__file__).resolve().parents[4] / "ICD 10 2010 IM.pdf"

_CODE_LINE_RE = re.compile(r"^([A-TV-Z][0-9]{2}(?:\.[0-9A-Z]{1,3})?)\s+(.+)$")
_ASTERISK_DAGGER_LINE_RE = re.compile(r"^[A-TV-Z][0-9]{2}(?:\.[0-9A-Z]{1,3})?[†*]\s+.+$")
_CHROME_PREFIXES = (
    "List Code ICD",
    "Daftar Kode Diagnosa",
    "MERAH :",
    "BIRU :",
    "HIJAU :",
    "Indonesian Modification Version",
    "Copyright",
)
_SECTION_BREAK_PREFIXES = (
    "No Additional Code Of Indonesian Modification",
    "Use Additional Code",
    "Use additional code",
    "For Code ",
    "For Permanent Teeth",
    "For Deciduous Teeth",
    "Diseases of ",
    "Certain ",
    "Neoplasms",
    "Endocrine, ",
    "Mental and ",
    "Pregnancy, ",
    "Congenital malformations",
    "Symptoms, signs",
    "Injury, poisoning",
    "External causes",
    "Factors influencing",
    "Codes for special purposes",
)


def parse_icd10_im_pdf(pdf_source: Any) -> Dict[str, Any]:
    """Extract IM diagnosis codes (is_im=True) and Incl/Note additions from ICD 10 2010 IM.pdf."""
    entries: List[Dict[str, Any]] = []
    cur: Optional[Dict[str, Any]] = None
    active_section: Optional[str] = None

    def _flush() -> None:
        nonlocal cur, active_section
        if not cur:
            return
        raw_title = " ".join(cur["judul"].split()).strip()
        is_im = "(IM)" in raw_title
        clean_title = re.sub(r"\s*\(IM\)\s*$", "", raw_title).strip()
        cur["judul"] = clean_title
        cur["is_im"] = is_im
        cur["includes_text"] = "\n".join(cur["includes"]).strip()
        cur["excludes_text"] = "\n".join(cur["excludes"]).strip()
        cur["catatan"] = "\n".join(cur["notes"]).strip()
        entries.append(cur)
        cur = None
        active_section = None

    with pdfplumber.open(pdf_source) as pdf:
        for pno, page in enumerate(pdf.pages, start=1):
            if pno == 1:
                continue
            for raw in (page.extract_text() or "").splitlines():
                ln = " ".join(raw.split())
                if not ln or ln.startswith(_CHROME_PREFIXES):
                    continue
                if re.fullmatch(r"\d{1,3}", ln):
                    continue
                if (
                    ln.startswith("Chapter ")
                    or ln.startswith(_SECTION_BREAK_PREFIXES)
                    or re.match(r"^\"?Use additional code\b", ln, re.I)
                    or re.match(r"^KG[1-8][1-8]\b", ln)
                    or re.fullmatch(r"\([A-Z]\d{2}-[A-Z]\d{2}\).*", ln)
                ):
                    _flush()
                    continue

                if _ASTERISK_DAGGER_LINE_RE.match(ln):
                    _flush()
                    continue

                m = _CODE_LINE_RE.match(ln)
                if m:
                    _flush()
                    cur = {
                        "kode": m.group(1).strip().upper(),
                        "judul": m.group(2).strip(),
                        "page": pno,
                        "includes": [],
                        "excludes": [],
                        "notes": [],
                    }
                    active_section = None
                    continue

                if not cur:
                    continue

                low = ln.lower()
                if low.startswith("incl.:") or low.startswith("includes:"):
                    active_section = "includes"
                    body = ln.split(":", 1)[1].strip()
                    if body:
                        cur["includes"].append(body)
                elif low.startswith("excl.:") or low.startswith("excludes:"):
                    active_section = "excludes"
                    body = ln.split(":", 1)[1].strip()
                    if body:
                        cur["excludes"].append(body)
                elif low.startswith("note:") or low.startswith("catatan"):
                    active_section = "notes"
                    body = ln.split(":", 1)[1].strip() if ":" in ln else ln
                    if body:
                        cur["notes"].append(body)
                elif active_section == "includes":
                    cur["includes"].append(ln)
                elif active_section == "excludes":
                    cur["excludes"].append(ln)
                elif active_section == "notes":
                    cur["notes"].append(ln)
                elif (
                    "(IM)" not in cur["judul"]
                    and len(cur["judul"]) < 160
                    and ("(IM)" in ln or not ln.startswith("•"))
                ):
                    cur["judul"] = f"{cur['judul']} {ln}".strip()
                elif ln.startswith("•"):
                    cur["includes"].append(ln)

        _flush()

    im_codes: List[Dict[str, Any]] = []
    seen_im = set()
    revisions: List[Dict[str, Any]] = []

    for e in entries:
        if e["is_im"]:
            if e["kode"] not in seen_im:
                seen_im.add(e["kode"])
                im_codes.append(e)
        elif e["includes_text"] or e["excludes_text"] or e["catatan"]:
            revisions.append(e)

    return {
        "im_codes": im_codes,
        "revisions": revisions,
        "total_headers": len(entries),
    }


def _merge_code_excludes(conn: sqlite3.Connection, kode: str, excludes_text: str) -> int:
    """Insert IM exclude targets for a code only if not already present in code_excludes."""
    clean_excl = (excludes_text or "").strip()
    if not clean_excl:
        return 0
    existing_targets = {
        str(r[0] or "").strip().upper()
        for r in conn.execute(
            "SELECT kode_atau_rentang_dikecualikan FROM code_excludes WHERE kode_sumber = ?",
            (kode,),
        ).fetchall()
    }
    added = 0
    for target in extract_exclude_targets(clean_excl):
        t_upper = target.strip().upper()
        if not t_upper or t_upper in existing_targets:
            continue
        conn.execute(
            "INSERT INTO code_excludes(kode_sumber, kode_atau_rentang_dikecualikan, teks_asli) VALUES (?, ?, ?)",
            (kode, target, clean_excl),
        )
        existing_targets.add(t_upper)
        added += 1
    return added


def merge_icd10_im_into_sqlite(
    conn: sqlite3.Connection,
    pdf_path: Path = DEFAULT_IM_PDF_PATH,
) -> Dict[str, int]:
    """Add ICD-10 IM codes into icd10.db without deleting or overwriting existing WHO codes."""
    if not Path(pdf_path).exists():
        return {"im_added": 0, "im_updated": 0, "revisions_applied": 0, "excludes_added": 0}

    parsed = parse_icd10_im_pdf(str(pdf_path))
    im_added = 0
    im_updated = 0
    revisions_applied = 0
    excludes_added = 0

    for item in parsed["im_codes"]:
        kode = item["kode"]
        cat3 = kode.split(".")[0]
        parent = kode[:5] if len(kode) > 5 and "." in kode else cat3
        parent_row = conn.execute("SELECT kode FROM code WHERE kode = ?", (parent,)).fetchone()
        if not parent_row:
            parent = cat3
        cat_exists = conn.execute("SELECT kode_3 FROM category WHERE kode_3 = ?", (cat3,)).fetchone()
        if not cat_exists:
            continue

        note_parts = ["Indonesian Modification (IM)"]
        if item.get("catatan"):
            note_parts.append(item["catatan"])
        note_str = " | ".join(note_parts)

        existing = conn.execute(
            "SELECT kode, catatan, includes_text FROM code WHERE kode = ?",
            (kode,),
        ).fetchone()
        if not existing:
            conn.execute(
                """
                INSERT INTO code(
                    kode, kategori_3, judul, parent, includes_text, excludes_text, catatan,
                    dagger, asterisk, paired_code, halaman_pdf
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 0, 0, '', ?)
                """,
                (
                    kode,
                    cat3,
                    item["judul"],
                    parent,
                    item.get("includes_text", ""),
                    item.get("excludes_text", ""),
                    note_str,
                    item.get("page"),
                ),
            )
            im_added += 1
        else:
            cur_note = existing["catatan"] or ""
            new_inc = item.get("includes_text", "")
            if "Indonesian Modification (IM)" not in cur_note:
                new_note = f"{cur_note}\n{note_str}".strip() if cur_note else note_str
                conn.execute(
                    "UPDATE code SET judul = ?, catatan = ? WHERE kode = ?",
                    (item["judul"], new_note, kode),
                )
                im_updated += 1
            elif cur_note.startswith("Indonesian Modification (IM)") and (existing["includes_text"] or "") != new_inc:
                conn.execute(
                    "UPDATE code SET includes_text = ? WHERE kode = ?",
                    (new_inc, kode),
                )
                im_updated += 1

        excludes_added += _merge_code_excludes(conn, kode, item.get("excludes_text", ""))

    for rev in parsed["revisions"]:
        kode = rev["kode"]
        existing = conn.execute(
            "SELECT includes_text, excludes_text, catatan FROM code WHERE kode = ?",
            (kode,),
        ).fetchone()
        if not existing:
            continue
        changed = False
        inc = (rev.get("includes_text") or "").strip()
        if inc and inc not in (existing["includes_text"] or ""):
            merged_inc = (
                f"{existing['includes_text']}\n\n[IM Revisi]\n{inc}".strip()
                if (existing["includes_text"] or "").strip()
                else f"[IM Revisi]\n{inc}"
            )
            conn.execute("UPDATE code SET includes_text = ? WHERE kode = ?", (merged_inc, kode))
            changed = True
        excl = (rev.get("excludes_text") or "").strip()
        if excl:
            new_excl_count = _merge_code_excludes(conn, kode, excl)
            excludes_added += new_excl_count
            cur_excl_txt = (existing["excludes_text"] or "").strip()
            if (new_excl_count > 0 or not cur_excl_txt) and excl not in cur_excl_txt:
                merged_excl = f"{cur_excl_txt}\n\n[IM Revisi]\n{excl}".strip() if cur_excl_txt else f"[IM Revisi]\n{excl}"
                conn.execute("UPDATE code SET excludes_text = ? WHERE kode = ?", (merged_excl, kode))
                changed = True
        note = (rev.get("catatan") or "").strip()
        if note and note not in (existing["catatan"] or ""):
            merged_note = (
                f"{existing['catatan']}\n[IM Catatan] {note}".strip()
                if (existing["catatan"] or "").strip()
                else f"[IM Catatan] {note}"
            )
            conn.execute("UPDATE code SET catatan = ? WHERE kode = ?", (merged_note, kode))
            changed = True
        if changed:
            revisions_applied += 1

    conn.execute(
        "INSERT OR REPLACE INTO dictionary_meta(key, value) VALUES ('im_source_note', ?)",
        (f"Digabung dengan {Path(pdf_path).name} ({im_added + im_updated} kode IM)",),
    )
    conn.commit()
    return {
        "im_added": im_added,
        "im_updated": im_updated,
        "revisions_applied": revisions_applied,
        "excludes_added": excludes_added,
    }
