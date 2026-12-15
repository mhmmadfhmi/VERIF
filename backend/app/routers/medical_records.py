from typing import Optional
from fastapi import APIRouter, Depends, Query
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import MedicalRecordCheck, User
from app.security import get_current_user
from app.services.coding_helper import (
    filter_mr_by_date_range,
    resolve_mr_dates,
    split_merged_diagnosa,
)

router = APIRouter(prefix="/medical-records", tags=["Kelengkapan Rekam Medis"])


def _normalize_mr_metadata(meta: dict) -> dict:
    if not meta:
        return {}
    out = dict(meta)
    if out.get("diagnosa_pengkajian_pdf"):
        out["diagnosa_pengkajian_pdf"] = split_merged_diagnosa(out["diagnosa_pengkajian_pdf"])
    if isinstance(out.get("pengkajian_medis"), dict) and out["pengkajian_medis"].get("diagnosis_a"):
        pm = dict(out["pengkajian_medis"])
        pm["diagnosis_a"] = split_merged_diagnosa(pm["diagnosis_a"])
        out["pengkajian_medis"] = pm
    if isinstance(out.get("pengkajian_medis_list"), list):
        out["pengkajian_medis_list"] = [
            {**s, "diagnosis_a": split_merged_diagnosa(s["diagnosis_a"])}
            if isinstance(s, dict) and s.get("diagnosis_a")
            else s
            for s in out["pengkajian_medis_list"]
        ]
    return out


@router.get("/checks")
def list_medical_record_checks(
    periode: Optional[str] = None,
    tanggal_awal: Optional[str] = None,
    tanggal_akhir: Optional[str] = None,
    status: Optional[str] = None,
    search: Optional[str] = None,
    limit: int = Query(20, ge=1, le=20),
    offset: int = 0,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    q = db.query(MedicalRecordCheck).filter(
        MedicalRecordCheck.facility_id == current_user.facility_id
    )
    if periode and not (tanggal_awal or tanggal_akhir):
        import re
        p = periode.strip()
        if re.fullmatch(r"\d{2}-\d{2}-\d{4}", p):
            dd, mm, yyyy = p.split("-")
            q = q.filter(MedicalRecordCheck.periode == f"{yyyy}-{mm}")
        elif re.fullmatch(r"\d{4}-\d{2}-\d{2}", p):
            q = q.filter(MedicalRecordCheck.periode == p[:7])
        else:
            q = q.filter(MedicalRecordCheck.periode == p)
    if status and status != "all":
        q = q.filter(MedicalRecordCheck.status == status)
    if search:
        like = f"%{search.strip()}%"
        q = q.filter(
            or_(
                MedicalRecordCheck.no_sep.ilike(like),
                MedicalRecordCheck.nama_pasien.ilike(like),
                MedicalRecordCheck.no_rm.ilike(like),
            )
        )

    if tanggal_awal or tanggal_akhir:
        all_rows = q.order_by(MedicalRecordCheck.id.desc()).limit(5000).all()
        date_map = resolve_mr_dates(db, current_user.facility_id, all_rows)
        filtered = filter_mr_by_date_range(all_rows, date_map, tanggal_awal, tanggal_akhir)
        total = len(filtered)
        items = filtered[offset : offset + limit]
    else:
        total = q.count()
        items = q.order_by(MedicalRecordCheck.id.desc()).offset(offset).limit(limit).all()

    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "items": [
            {
                "id": m.id,
                "upload_batch_id": m.upload_batch_id,
                "periode": m.periode,
                "no_sep": m.no_sep,
                "no_rm": m.no_rm,
                "nama_pasien": m.nama_pasien,
                "status": m.status,
                "anamnesis_ok": m.anamnesis_ok,
                "pemeriksaan_fisik_ok": m.pemeriksaan_fisik_ok,
                "diagnosis_ok": m.diagnosis_ok,
                "rencana_terapi_ok": m.rencana_terapi_ok,
                "komponen_kurang": m.komponen_kurang or [],
                "sheet_checks": m.sheet_checks or {},
                "extracted_metadata": _normalize_mr_metadata(m.extracted_metadata or {}),
                "confidence_score": m.confidence_score,
                "ocr_used": m.ocr_used,
                "extracted_text_preview": m.extracted_text_preview,
                "catatan": m.catatan,
            }
            for m in items
        ],
    }
