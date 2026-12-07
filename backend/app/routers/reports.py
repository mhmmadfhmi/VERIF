import io
from typing import Optional
import pandas as pd
from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import (
    AuditLog,
    DocumentMatch,
    EklaimClaim,
    MedicalRecordCheck,
    User,
    ValidationResult,
)
from app.security import get_current_user, require_roles, sanitize_excel_rows, sanitize_filename
from app.services.audit_service import log_audit
from app.services.seed_service import load_sample_dataset

router = APIRouter(tags=["Laporan & Audit"])


@router.get("/reports/export")
def export_audit_report(
    request: Request,
    periode: Optional[str] = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    fid = current_user.facility_id

    q_val = db.query(ValidationResult).filter(ValidationResult.facility_id == fid)
    q_mr = db.query(MedicalRecordCheck).filter(MedicalRecordCheck.facility_id == fid)
    q_dm = db.query(DocumentMatch).filter(DocumentMatch.facility_id == fid)
    q_cl = db.query(EklaimClaim).filter(EklaimClaim.facility_id == fid)
    if periode:
        q_val = q_val.filter(ValidationResult.periode == periode)
        q_mr = q_mr.filter(MedicalRecordCheck.periode == periode)
        q_dm = q_dm.filter(DocumentMatch.periode == periode)
        q_cl = q_cl.filter(EklaimClaim.periode == periode)

    val_rows = [
        {
            "Periode": f.periode,
            "No. SEP": f.no_sep,
            "Nama Pasien": f.nama_pasien,
            "Kategori": f.kategori,
            "Keparahan": f.tingkat_keparahan,
            "Kode Aturan": f.kode_aturan,
            "Judul Temuan": f.judul,
            "Penjelasan": f.pesan,
            "Saran Perbaikan": f.saran_perbaikan,
            "Status Tindak Lanjut": f.status_tindak_lanjut,
        }
        for f in q_val.all()
    ]

    mr_rows = [
        {
            "Periode": m.periode,
            "No. SEP": m.no_sep,
            "No. RM": m.no_rm,
            "Nama Pasien": m.nama_pasien,
            "Status": m.status,
            "Anamnesis": "Ada" if m.anamnesis_ok else "Kurang",
            "Pemeriksaan Fisik": "Ada" if m.pemeriksaan_fisik_ok else "Kurang",
            "Diagnosis": "Ada" if m.diagnosis_ok else "Kurang",
            "Rencana Terapi": "Ada" if m.rencana_terapi_ok else "Kurang",
            "Komponen Kurang": ", ".join(m.komponen_kurang or []),
        }
        for m in q_mr.all()
    ]

    dm_rows = [
        {
            "Periode": d.periode,
            "No. SEP": d.no_sep,
            "Nama Pasien": d.nama_pasien,
            "Status Kesesuaian": d.status_kesesuaian,
            "Jumlah Ketidaksesuaian": len(d.discrepancies or []),
            "Detail Ketidaksesuaian": " | ".join(x.get("penjelasan", "") for x in (d.discrepancies or [])),
        }
        for d in q_dm.all()
    ]

    claim_rows = [
        {
            "Periode": c.periode,
            "No. SEP": c.no_sep,
            "No. Kartu": c.no_kartu,
            "Nama Pasien": c.nama_pasien,
            "Jenis Rawat": c.jenis_rawat,
            "LOS (Hari)": c.los_hari,
            "ICD-10 Utama": c.icd10_utama,
            "ICD-10 Sekunder": ", ".join(c.icd10_sekunder or []),
            "ICD-9 Prosedur": ", ".join(c.icd9_prosedur or []),
            "Kode INA-CBG": c.kode_inacbg,
            "Tarif INA-CBG": c.tarif_inacbg,
            "Tarif RS": c.tarif_rs,
        }
        for c in q_cl.all()
    ]

    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        pd.DataFrame(sanitize_excel_rows(val_rows) or [{"Info": "Tidak ada temuan validasi"}]).to_excel(
            writer, sheet_name="Temuan Validasi", index=False
        )
        pd.DataFrame(sanitize_excel_rows(mr_rows) or [{"Info": "Tidak ada data rekam medis"}]).to_excel(
            writer, sheet_name="Kelengkapan RM", index=False
        )
        pd.DataFrame(sanitize_excel_rows(dm_rows) or [{"Info": "Tidak ada data pencocokan"}]).to_excel(
            writer, sheet_name="Kesesuaian Dokumen", index=False
        )
        pd.DataFrame(sanitize_excel_rows(claim_rows) or [{"Info": "Tidak ada data klaim"}]).to_excel(
            writer, sheet_name="Data E-Klaim", index=False
        )

    log_audit(
        db,
        facility_id=fid,
        action="EXPORT_REPORT",
        resource_type="report",
        resource_id=periode or "semua",
        detail=f"Ekspor laporan audit klaim Excel ({len(val_rows)} temuan)",
        user_id=current_user.id,
        username=current_user.username,
        ip_address=request.client.host if request.client else "",
    )
    fname = sanitize_filename(f"laporan_audit_bpjs_{periode or 'semua'}.xlsx")
    return Response(
        content=buf.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@router.get("/audit-logs")
def list_audit_logs(
    limit: int = Query(100, ge=1, le=1000),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    logs = (
        db.query(AuditLog)
        .filter(AuditLog.facility_id == current_user.facility_id)
        .order_by(AuditLog.id.desc())
        .limit(limit)
        .all()
    )
    return {
        "items": [
            {
                "id": l.id,
                "username": l.username,
                "action": l.action,
                "resource_type": l.resource_type,
                "resource_id": l.resource_id,
                "detail": l.detail,
                "ip_address": l.ip_address,
                "created_at": l.created_at.isoformat() if l.created_at else None,
            }
            for l in logs
        ]
    }


@router.post("/demo/load-sample")
def trigger_load_sample(
    request: Request,
    periode: str = "2026-12",
    current_user: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
):
    res = load_sample_dataset(db, current_user.facility_id, periode=periode)
    log_audit(
        db,
        facility_id=current_user.facility_id,
        action="LOAD_SAMPLE_DATA",
        resource_type="dataset",
        resource_id=periode,
        detail=f"Memuat dataset simulasi klaim BPJS periode {periode}",
        user_id=current_user.id,
        username=current_user.username,
        ip_address=request.client.host if request.client else "",
    )
    return res
