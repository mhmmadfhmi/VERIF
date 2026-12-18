import csv
import io
import json
import re
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd
import pdfplumber
from sqlalchemy.orm import Session

from app.models import IcdReference

_ICD_CACHE: Dict[Tuple[int, str], List[Dict[str, Any]]] = {}

ICD10_RE = re.compile(r"^[A-TV-Z][0-9]{2}(?:\.[0-9A-Z]{1,4})?(?:[†+*])?$")
ICD9_RE = re.compile(r"^[0-9]{2}(?:\.[0-9A-Z]{1,4})?$")


def invalidate_icd_cache(facility_id: Optional[int] = None) -> None:
    if facility_id is None:
        _ICD_CACHE.clear()
        return
    keys = [k for k in _ICD_CACHE if k[0] == facility_id]
    for k in keys:
        _ICD_CACHE.pop(k, None)


def get_cached_icd_refs(
    db: Session, facility_id: int, sistem: str
) -> List[Dict[str, Any]]:
    sys_u = (sistem or "ICD10").strip().upper()
    key = (facility_id, sys_u)
    if key in _ICD_CACHE:
        return _ICD_CACHE[key]
    rows = (
        db.query(IcdReference)
        .filter(
            IcdReference.facility_id == facility_id,
            IcdReference.sistem == sys_u,
        )
        .all()
    )
    data = [
        {
            "kode": r.kode,
            "deskripsi": r.deskripsi,
            "is_im": bool(r.is_im),
        }
        for r in rows
    ]
    _ICD_CACHE[key] = data
    return data


def _infer_sistem(kode: str, raw_sistem: str = "", forced_sistem: str = "AUTO") -> str:
    fs = (forced_sistem or "AUTO").strip().upper()
    if fs in {"ICD10", "ICD9"}:
        return fs
    rs = (raw_sistem or "").strip().upper().replace("-", "").replace("_", "")
    if "ICD9" in rs or rs == "9":
        return "ICD9"
    if "ICD10" in rs or rs == "10":
        return "ICD10"
    k = kode.strip().upper()
    if ICD9_RE.match(k):
        return "ICD9"
    return "ICD10"


def _is_im_entry(kode: str, deskripsi: str, explicit: Any = None) -> bool:
    if isinstance(explicit, bool):
        return explicit
    desc_low = (deskripsi or "").lower()
    if any(
        tag in desc_low
        for tag in (
            "(im)",
            "[im]",
            "indonesia modification",
            "indonesian modification",
            "icd-10-im",
            "icd-9-im",
            "icd-9-cm-im",
            "icd9-im",
            "idrg",
        )
    ):
        return True
    k_up = (kode or "").strip().upper()
    # Indonesian Modification codes (e.g. dental KG18 or 3+ subdigit/alphanumeric IM extensions)
    if re.match(r"^[A-Z]{2}[0-9]{2}", k_up):
        return True
    if re.match(r"^[0-9]{2}\.[0-9]{3,}[0-9A-Z]*$", k_up):
        return True
    return False


def _normalize_entry(
    kode: Any,
    deskripsi: Any,
    raw_sistem: Any = "",
    forced_sistem: str = "AUTO",
    is_im: Any = None,
) -> Optional[Dict[str, Any]]:
    k = str(kode or "").strip().upper()
    d = str(deskripsi or "").strip()
    if not k or not d or len(k) > 32:
        return None
    sys_val = _infer_sistem(k, str(raw_sistem or ""), forced_sistem)
    return {
        "sistem": sys_val,
        "kode": k,
        "deskripsi": d,
        "is_im": _is_im_entry(k, d, is_im),
    }


def parse_icd_dictionary_file(
    raw_bytes: bytes, filename: str, sistem: str = "AUTO"
) -> List[Dict[str, Any]]:
    ext = filename.lower().split(".")[-1] if "." in filename else ""
    entries: List[Dict[str, Any]] = []

    if ext == "json":
        try:
            text = raw_bytes.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw_bytes.decode("latin-1", errors="replace")
        payload = json.loads(text)
        if isinstance(payload, dict):
            for key in ("items", "data", "codes", "entries"):
                if isinstance(payload.get(key), list):
                    payload = payload[key]
                    break
            else:
                payload = [
                    {"kode": k, "deskripsi": v}
                    for k, v in payload.items()
                    if isinstance(v, (str, dict))
                ]
        if isinstance(payload, list):
            for item in payload:
                if not isinstance(item, dict):
                    continue
                kode = item.get("kode") or item.get("code") or item.get("icd") or item.get("Kode")
                desc = (
                    item.get("deskripsi")
                    or item.get("description")
                    or item.get("desc")
                    or item.get("nama")
                    or item.get("name")
                )
                sys_raw = item.get("sistem") or item.get("system") or item.get("type") or ""
                norm = _normalize_entry(kode, desc, sys_raw, sistem, item.get("is_im"))
                if norm:
                    entries.append(norm)

    elif ext in {"csv", "txt"}:
        try:
            text = raw_bytes.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw_bytes.decode("latin-1", errors="replace")
        try:
            df = pd.read_csv(io.StringIO(text), sep=None, engine="python", dtype=str)
        except Exception:
            df = pd.read_csv(io.StringIO(text), dtype=str)
        entries.extend(_extract_from_dataframe(df, sistem))

    elif ext in {"xls", "xlsx"}:
        engine = "xlrd" if ext == "xls" else "openpyxl"
        try:
            df = pd.read_excel(io.BytesIO(raw_bytes), engine=engine, dtype=str)
        except Exception:
            df = pd.read_excel(io.BytesIO(raw_bytes), dtype=str)
        entries.extend(_extract_from_dataframe(df, sistem))

    elif ext == "pdf":
        # Check if PDF is Kemenkes ICD-10 IM format (multi-line titles tagged with "(IM)")
        im_parsed = None
        try:
            with pdfplumber.open(io.BytesIO(raw_bytes)) as pdf_chk:
                first_txt = "\n".join((p.extract_text() or "") for p in pdf_chk.pages[:3])
            if "(IM)" in first_txt or "Indonesian Modification" in first_txt:
                from app.services.icd10.im_parser import parse_icd10_im_pdf

                im_parsed = parse_icd10_im_pdf(io.BytesIO(raw_bytes))
        except Exception:
            im_parsed = None

        if im_parsed and im_parsed.get("im_codes"):
            for item in im_parsed["im_codes"]:
                norm = _normalize_entry(
                    item["kode"],
                    item["judul"],
                    "ICD10",
                    sistem if sistem != "AUTO" else "ICD10",
                    True,
                )
                if norm:
                    entries.append(norm)
        else:
            with pdfplumber.open(io.BytesIO(raw_bytes)) as pdf:
                for page in pdf.pages:
                    txt = page.extract_text() or ""
                    for line in txt.splitlines():
                        ln = line.strip()
                        m = re.match(
                            r"^([A-TV-Z][0-9]{2}(?:\.[0-9A-Z]{1,4})?|[A-Z]{2}[0-9]{2}|[0-9]{2}\.[0-9]{1,2})\s+[-:]?\s*(.{3,250})$",
                            ln,
                        )
                        if m:
                            norm = _normalize_entry(m.group(1), m.group(2), "", sistem)
                            if norm:
                                entries.append(norm)
    else:
        raise ValueError(
            f"Format file kamus '{filename}' tidak didukung. Gunakan JSON, CSV, Excel, atau PDF."
        )

    # Deduplicate preserving order
    seen = set()
    unique: List[Dict[str, Any]] = []
    for e in entries:
        key = (e["sistem"], e["kode"])
        if key not in seen:
            seen.add(key)
            unique.append(e)
    return unique


def _extract_from_dataframe(df: pd.DataFrame, forced_sistem: str) -> List[Dict[str, Any]]:
    if df.empty:
        return []
    cols = {str(c).strip().lower(): str(c) for c in df.columns}
    kode_col = next(
        (cols[k] for k in ("kode", "code", "icd", "icd10", "icd9", "kode_icd") if k in cols),
        str(df.columns[0]),
    )
    desc_col = next(
        (
            cols[k]
            for k in ("deskripsi", "description", "desc", "nama", "uraian", "keterangan")
            if k in cols
        ),
        str(df.columns[1]) if len(df.columns) > 1 else str(df.columns[0]),
    )
    sys_col = next(
        (cols[k] for k in ("sistem", "system", "jenis", "type") if k in cols),
        None,
    )
    im_col = next((cols[k] for k in ("is_im", "im") if k in cols), None)

    out: List[Dict[str, Any]] = []
    for _, row in df.iterrows():
        kode = "" if pd.isna(row.get(kode_col)) else str(row.get(kode_col))
        desc = "" if pd.isna(row.get(desc_col)) else str(row.get(desc_col))
        sys_raw = ""
        if sys_col and not pd.isna(row.get(sys_col)):
            sys_raw = str(row.get(sys_col))
        im_raw = None
        if im_col and not pd.isna(row.get(im_col)):
            im_raw = str(row.get(im_col)).strip().lower() in {"1", "true", "ya", "yes"}
        norm = _normalize_entry(kode, desc, sys_raw, forced_sistem, im_raw)
        if norm:
            out.append(norm)
    return out


def save_icd_references(
    db: Session,
    facility_id: int,
    entries: List[Dict[str, Any]],
    filename: str,
    replace_existing: bool = False,
    forced_sistem: str = "AUTO",
) -> Dict[str, Any]:
    fs = (forced_sistem or "AUTO").strip().upper()
    if replace_existing:
        del_q = db.query(IcdReference).filter(IcdReference.facility_id == facility_id)
        if fs in {"ICD10", "ICD9"}:
            del_q = del_q.filter(IcdReference.sistem == fs)
        del_q.delete(synchronize_session=False)
        db.commit()

    existing_rows = (
        db.query(IcdReference)
        .filter(IcdReference.facility_id == facility_id)
        .all()
    )
    existing_map = {(r.sistem, r.kode): r for r in existing_rows}

    imported = 0
    icd10_count = 0
    icd9_count = 0

    for e in entries:
        sys_val = e["sistem"]
        kode = e["kode"]
        key = (sys_val, kode)
        if key in existing_map:
            row = existing_map[key]
            row.deskripsi = e["deskripsi"]
            row.is_im = bool(e.get("is_im", False))
            row.sumber_file = filename[:255]
        else:
            row = IcdReference(
                facility_id=facility_id,
                sistem=sys_val,
                kode=kode,
                deskripsi=e["deskripsi"],
                is_im=bool(e.get("is_im", False)),
                sumber_file=filename[:255],
            )
            db.add(row)
            existing_map[key] = row
        imported += 1
        if sys_val == "ICD10":
            icd10_count += 1
        elif sys_val == "ICD9":
            icd9_count += 1

    db.commit()
    invalidate_icd_cache(facility_id)
    return {
        "imported": imported,
        "icd10": icd10_count,
        "icd9": icd9_count,
    }


_SHORT_CLINICAL_TOKENS = {
    "tm", "oa", "ar", "tb", "dm", "ht", "be", "ph", "hf", "id", "ds",
    "ca", "gi", "gu", "iv", "mi", "pe", "ra", "ms", "cp", "hd", "ok",
}

_REF_STOPWORDS = {
    "and", "the", "with", "without", "unspecified", "other", "not",
    "elsewhere", "classified", "nec", "nos", "dan", "dengan", "tanpa",
    "of", "in", "to", "for", "due", "on", "at", "by", "or",
}

_GENERIC_SINGLE_REF_TOKENS = {
    "syndrome", "disorder", "disorders", "dysfunction", "disease", "diseases",
    "pain", "fracture", "stiffness", "spasm", "infection", "inflammation",
    "impairment", "delay", "tooth", "teeth", "injury", "lesion", "mass",
    "tumor", "tumour", "weakness", "atrophy", "deficiency", "abnormal",
    "abnormality", "condition", "chronic", "acute", "mild", "moderate",
    "severe", "left", "right", "bilateral", "shoulder", "knee", "hip",
    "spine", "lumbar", "cervical", "thoracic", "joint", "muscle", "gland",
    "syndrome", "finding", "findings", "symptom", "symptoms",
}

_QUALIFIER_MISMATCH_TOKENS = {
    "tm", "temporomandibular", "congenital", "epidemic", "anal", "ejaculatory",
    "hypoxemia", "hypoxaemia", "robin", "turner", "moebius", "alagille",
    "neonatal", "newborn", "maternal", "pregnancy", "puerperium", "ramus",
    "mandible", "mandibular", "traumatic", "hearing", "deafness", "prepuce",
    "gingival", "scrotal", "penile", "vulva", "vaginal", "sexual", "erectile",
    "male", "female", "syphilitic", "tuberculous", "psychogenic", "hysterical",
    "hereditary", "familial", "bornholm", "costen", "nonorganic",
}


def _tokenize(text: str) -> List[str]:
    return [
        t
        for t in re.findall(r"[a-z0-9]+", (text or "").lower())
        if (len(t) >= 3 or t in _SHORT_CLINICAL_TOKENS) and t not in _REF_STOPWORDS
    ]


def suggest_from_icd_refs(
    text: str,
    extra_refs: List[Dict[str, Any]],
    limit: int = 1,
) -> List[Dict[str, str]]:
    if not text or not extra_refs:
        return []
    q_clean = re.sub(r"\s+", " ", text.strip().lower())
    q_tokens = set(_tokenize(q_clean))
    if not q_tokens:
        return []
    # Never let a single generic clinical word match an arbitrary dictionary title
    if len(q_tokens) == 1 and next(iter(q_tokens)) in _GENERIC_SINGLE_REF_TOKENS:
        return []

    raw_q_words = {w for w in re.findall(r"[a-z0-9]+", q_clean) if w not in _REF_STOPWORDS}

    scored: List[Tuple[float, Dict[str, Any]]] = []
    for ref in extra_refs:
        desc = (ref.get("deskripsi") or "").strip()
        desc_low = desc.lower()
        if not desc_low:
            continue
        if q_clean == desc_low:
            score = 100.0 + (0.0 if ref.get("is_im") else 0.5)
            scored.append((score, ref))
            continue
        ref_tokens = set(_tokenize(desc_low))
        if not ref_tokens:
            continue
        # Block matches where target title specifies a major clinical qualifier not present in query
        # (e.g. "Joint stiffness Knee" must NEVER match "Stiffness of TM joint",
        #  "Myalgia" must NEVER match "Epidemic myalgia", "OA shoulder" must NEVER match "Congenital dislocation of shoulder")
        extra_ref_tokens = ref_tokens - q_tokens
        mismatched_quals = extra_ref_tokens & _QUALIFIER_MISMATCH_TOKENS
        if mismatched_quals:
            # Allow "maternal"/"pregnancy" when query already names obstetric/uterine anatomy (e.g. "uterine scar post surgery")
            if mismatched_quals <= {"maternal", "pregnancy", "puerperium"} and (
                q_tokens & {"uterine", "uterus", "obstetric", "postpartum", "gravida", "gestational", "placenta", "fetal", "fetus", "caesarean", "cesarean", "sectio", "sc"}
            ):
                pass
            else:
                continue

        # Single-word clinical query (e.g. "Syncope", "Fever", "Eczema", "Keloid", "Ulcer", "Abscess", "Insomnia"):
        # NEVER match a multi-word title that injects an unstated anatomical site, etiology, or qualifier
        # (like "Heat syncope", "Q fever", "Eczema herpeticum", "Acne keloid", "Corneal ulcer", "Buccal abscess").
        # Only allow exact clinical titles once generic stopwords ("unspecified", "other", "nos") are ignored.
        if len(raw_q_words) == 1:
            raw_ref_words = {
                w for w in re.findall(r"[a-z0-9]+", desc_low) if w not in _REF_STOPWORDS
            }
            if raw_ref_words != raw_q_words:
                continue

        if len(q_clean) >= 5 and q_clean in desc_low:
            precision_sub = len(q_tokens & ref_tokens) / max(len(ref_tokens), 1)
            if precision_sub >= 0.40:
                score = 50.0 + 10.0 * precision_sub + len(q_clean) / max(len(desc_low), 1) + (0.0 if ref.get("is_im") else 0.25)
                scored.append((score, ref))
            continue

        overlap = q_tokens & ref_tokens
        if not overlap:
            continue
        recall = len(overlap) / len(q_tokens)
        precision = len(overlap) / len(ref_tokens)
        f1 = (2.0 * recall * precision) / max(recall + precision, 1e-9)
        min_prec = 0.40 if len(overlap) >= 3 else 0.45
        if (
            recall >= 0.5
            and precision >= min_prec
            and f1 >= 0.52
            and (len(overlap) >= 2 or (len(q_tokens) == 1 and precision >= 0.65))
        ):
            score = f1 * 12.0 + recall * 3.0 + len(overlap) * 0.5 + (0.0 if ref.get("is_im") else 0.15)
            scored.append((score, ref))

    scored.sort(key=lambda x: x[0], reverse=True)
    return [
        {
            "kode": r["kode"],
            "deskripsi": r["deskripsi"],
            "is_im": bool(r.get("is_im")),
            "sumber": "kamus_icd",
        }
        for _, r in scored[:limit]
    ]
