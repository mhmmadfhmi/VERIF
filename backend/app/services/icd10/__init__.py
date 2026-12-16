"""Bundled WHO 2010 ICD-10 (Vol. 1 + Vol. 3) dictionary and coding engine."""

from pathlib import Path
import threading
from typing import Any, Dict

from sqlalchemy.orm import Session

from .db import DEFAULT_DB_PATH, get_thread_connection
from .repository import ICD10Repository
from .seed import seed_sample_db
from .service import ICD10Service

_SEED_LOCK = threading.Lock()
_SEEDED_PATHS = set()


def get_icd10_service(db_path: Path = DEFAULT_DB_PATH) -> ICD10Service:
    """Return a thread-local ICD10Service bound to the bundled WHO 2010 SQLite database."""
    conn = get_thread_connection(db_path)
    repo = ICD10Repository(conn)
    key = str(Path(db_path).resolve())
    if key not in _SEEDED_PATHS:
        with _SEED_LOCK:
            if key not in _SEEDED_PATHS:
                count = conn.execute("SELECT COUNT(*) FROM code").fetchone()[0]
                if int(count or 0) == 0:
                    seed_sample_db(conn)
                _SEEDED_PATHS.add(key)
    return ICD10Service(repo)


def get_who_icd10_summary(db_path: Path = DEFAULT_DB_PATH) -> Dict[str, Any]:
    """Return rich counts and metadata for the active WHO 2010 ICD-10 SQLite database."""
    conn = get_thread_connection(db_path)
    svc = get_icd10_service(db_path)
    meta = svc.get_meta()
    excludes_count = conn.execute("SELECT COUNT(*) FROM code_excludes").fetchone()[0]
    im_count = conn.execute(
        "SELECT COUNT(*) FROM code WHERE catatan LIKE '%Indonesian Modification (IM)%'"
    ).fetchone()[0]
    return {
        "chapters": int(meta.get("chapters", "0") or 0),
        "categories": int(meta.get("categories", "0") or 0),
        "codes": int(meta.get("codes", "0") or 0),
        "im_codes": int(im_count or 0),
        "excludes_rules": int(excludes_count or 0),
        "index_terms": int(meta.get("index_terms", "0") or 0),
        "source_mode": meta.get("source_mode", "sample_who_2010"),
        "source_note": meta.get("source_note", ""),
        "im_source_note": meta.get("im_source_note", ""),
    }


def sync_who_icd10_to_reference(
    db: Session,
    facility_id: int,
    replace_existing: bool = False,
    db_path: Path = DEFAULT_DB_PATH,
) -> Dict[str, Any]:
    """Sync all WHO 2010 + IM Vol. 1 codes from icd10.db into IcdReference for the given facility."""
    from app.services.icd_dictionary import save_icd_references

    conn = get_thread_connection(db_path)
    get_icd10_service(db_path)
    rows = conn.execute("SELECT kode, judul, catatan FROM code ORDER BY kode ASC").fetchall()
    entries = [
        {
            "sistem": "ICD10",
            "kode": str(r["kode"]).strip().upper(),
            "deskripsi": str(r["judul"]).strip(),
            "is_im": "Indonesian Modification (IM)" in (r["catatan"] or ""),
        }
        for r in rows
        if r["kode"] and r["judul"]
    ]
    res = save_icd_references(
        db,
        facility_id=facility_id,
        entries=entries,
        filename="ICD-10 2010 (WHO Vol.1 + IM)",
        replace_existing=replace_existing,
        forced_sistem="ICD10",
    )
    return {
        **res,
        "who_total": len(entries),
        "im_total": sum(1 for e in entries if e["is_im"]),
    }


__all__ = [
    "ICD10Service",
    "get_icd10_service",
    "get_who_icd10_summary",
    "sync_who_icd10_to_reference",
]
