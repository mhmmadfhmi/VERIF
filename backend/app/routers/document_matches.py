from typing import Optional
from fastapi import APIRouter, Depends, Query
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import DocumentMatch, User
from app.security import get_current_user, require_roles
from app.services.validator import rebuild_document_matches

router = APIRouter(prefix="/document-matches", tags=["Kesesuaian Dokumen"])


@router.get("")
def list_document_matches(
    periode: Optional[str] = None,
    status_kesesuaian: Optional[str] = None,
    search: Optional[str] = None,
    limit: int = Query(500, le=5000),
    offset: int = 0,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    q = db.query(DocumentMatch).filter(DocumentMatch.facility_id == current_user.facility_id)
    if periode:
        import re
        p = periode.strip()
        if re.fullmatch(r"\d{2}-\d{2}-\d{4}", p):
            dd, mm, yyyy = p.split("-")
            q = q.filter(DocumentMatch.periode == f"{yyyy}-{mm}")
        elif re.fullmatch(r"\d{4}-\d{2}-\d{2}", p):
            q = q.filter(DocumentMatch.periode == p[:7])
        else:
            q = q.filter(DocumentMatch.periode == p)
    if status_kesesuaian and status_kesesuaian != "all":
        q = q.filter(DocumentMatch.status_kesesuaian == status_kesesuaian)
    if search:
        like = f"%{search.strip()}%"
        q = q.filter(
            or_(
                DocumentMatch.no_sep.ilike(like),
                DocumentMatch.nama_pasien.ilike(like),
            )
        )

    total = q.count()
    items = q.order_by(DocumentMatch.id.desc()).offset(offset).limit(limit).all()
    return {
        "total": total,
        "items": [
            {
                "id": d.id,
                "periode": d.periode,
                "no_sep": d.no_sep,
                "nama_pasien": d.nama_pasien,
                "status_kesesuaian": d.status_kesesuaian,
                "sep_data": d.sep_data or {},
                "resume_medis_data": d.resume_medis_data or {},
                "bukti_pelayanan_data": d.bukti_pelayanan_data or {},
                "pcare_data": d.pcare_data or {},
                "discrepancies": d.discrepancies or [],
                "source_pdf_batch_id": d.source_pdf_batch_id,
            }
            for d in items
        ],
    }


@router.post("/rebuild")
def trigger_rebuild_matches(
    periode: Optional[str] = None,
    current_user: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
):
    count = rebuild_document_matches(db, current_user.facility_id, periode=periode)
    return {"rebuilt": count}
