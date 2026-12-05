import re
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel
from sqlalchemy import or_
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from app.database import get_db
from app.models import MedicalRecordCheck, User
from app.security import get_current_user, require_roles
from app.services.audit_service import log_audit
from app.services.coding_helper import build_koding_entry

router = APIRouter(prefix="/koding", tags=["Fitur Koding"])


class KodingUpdateIn(BaseModel):
    diagnosa_rows: List[Dict[str, Any]] = []
    tindakan_rows: List[Dict[str, Any]] = []


@router.get("")
def list_koding_from_rekam_medis(
    periode: Optional[str] = None,
    search: Optional[str] = None,
    limit: int = Query(500, le=5000),
    offset: int = 0,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    q = db.query(MedicalRecordCheck).filter(
        MedicalRecordCheck.facility_id == current_user.facility_id
    )
    if search and search.strip():
        like = f"%{search.strip()}%"
        q = q.filter(
            or_(
                MedicalRecordCheck.no_sep.ilike(like),
                MedicalRecordCheck.nama_pasien.ilike(like),
                MedicalRecordCheck.no_rm.ilike(like),
            )
        )
    elif periode:
        p = periode.strip()
        if re.fullmatch(r"\d{2}-\d{2}-\d{4}", p):
            dd, mm, yyyy = p.split("-")
            q = q.filter(MedicalRecordCheck.periode == f"{yyyy}-{mm}")
        elif re.fullmatch(r"\d{4}-\d{2}-\d{2}", p):
            q = q.filter(MedicalRecordCheck.periode == p[:7])
        else:
            q = q.filter(MedicalRecordCheck.periode == p)

    total = q.count()
    items = q.order_by(MedicalRecordCheck.id.desc()).offset(offset).limit(limit).all()
    return {
        "total": total,
        "items": [build_koding_entry(m) for m in items],
    }


@router.patch("/{check_id}")
def update_koding_codes(
    check_id: int,
    payload: KodingUpdateIn,
    request: Request,
    current_user: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
):
    mr = db.query(MedicalRecordCheck).filter(
        MedicalRecordCheck.id == check_id,
        MedicalRecordCheck.facility_id == current_user.facility_id,
    ).first()
    if not mr:
        raise HTTPException(status_code=404, detail="Data Rekam Medis tidak ditemukan.")

    meta = dict(mr.extracted_metadata or {})
    meta["koding_override"] = {
        "diagnosa_rows": payload.diagnosa_rows,
        "tindakan_rows": payload.tindakan_rows,
    }
    mr.extracted_metadata = meta
    flag_modified(mr, "extracted_metadata")
    db.commit()
    db.refresh(mr)

    log_audit(
        db,
        facility_id=current_user.facility_id,
        action="UPDATE_KODING",
        resource_type="medical_record_check",
        resource_id=str(mr.id),
        detail=f"Memperbarui kode ICD-10/ICD-9 pada SEP {mr.no_sep}",
        user_id=current_user.id,
        username=current_user.username,
        ip_address=request.client.host if request.client else "",
    )
    return build_koding_entry(mr)
