"""Bundled official ICD-9-CM (Tabular List + Alphabetic Index) dictionary and coding engine."""

from pathlib import Path
from typing import Any, Dict

from sqlalchemy.orm import Session

from .db import DEFAULT_DB_PATH, get_thread_connection
from .parser import import_icd9_pdf_to_db
from .repository import ICD9Repository
from .service import ICD9Service


def get_icd9_service(db_path: Path = DEFAULT_DB_PATH) -> ICD9Service:
    """Return a thread-local ICD9Service bound to the bundled ICD-9-CM SQLite database."""
    conn = get_thread_connection(db_path)
    repo = ICD9Repository(conn)
    return ICD9Service(repo)


def get_icd9_db_summary(db_path: Path = DEFAULT_DB_PATH) -> Dict[str, Any]:
    """Return counts and metadata for the active ICD-9-CM SQLite database."""
    conn = get_thread_connection(db_path)
    svc = get_icd9_service(db_path)
    meta = svc.get_meta()
    excludes_count = conn.execute("SELECT COUNT(*) FROM code_excludes").fetchone()[0]
    return {
        "chapters": int(meta.get("chapters", "0") or 0),
        "categories": int(meta.get("categories", "0") or 0),
        "codes": int(meta.get("codes", "0") or 0),
        "excludes_rules": int(excludes_count or 0),
        "index_terms": int(meta.get("index_terms", "0") or 0),
        "source_mode": meta.get("source_mode", "unseeded"),
        "source_note": meta.get("source_note", ""),
    }


def sync_icd9_to_reference(
    db: Session,
    facility_id: int,
    replace_existing: bool = False,
    db_path: Path = DEFAULT_DB_PATH,
) -> Dict[str, Any]:
    """Sync all ICD-9-CM Tabular procedure codes from icd9.db into IcdReference for the facility."""
    from app.services.icd_dictionary import save_icd_references

    conn = get_thread_connection(db_path)
    get_icd9_service(db_path)
    rows = conn.execute("SELECT kode, judul FROM code ORDER BY kode ASC").fetchall()
    entries = [
        {
            "sistem": "ICD9",
            "kode": str(r["kode"]).strip().upper(),
            "deskripsi": str(r["judul"]).strip(),
            "is_im": False,
        }
        for r in rows
        if r["kode"] and r["judul"]
    ]
    res = save_icd_references(
        db,
        facility_id=facility_id,
        entries=entries,
        filename="ICD-9-CM (Tabular & Index PDF)",
        replace_existing=replace_existing,
        forced_sistem="ICD9",
    )
    return {
        **res,
        "icd9_db_total": len(entries),
    }


__all__ = [
    "ICD9Service",
    "get_icd9_service",
    "get_icd9_db_summary",
    "import_icd9_pdf_to_db",
    "sync_icd9_to_reference",
]
