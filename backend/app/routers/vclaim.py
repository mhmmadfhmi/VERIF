from pathlib import Path
from typing import Optional
import pandas as pd
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import and_, or_
from sqlalchemy.orm import Session, defer

from app.database import get_db
from app.models import UploadBatch, User, VclaimVisit
from app.schemas import VclaimImportRequest, VclaimPreviewRequest
from app.security import decrypt_file, require_roles
from app.services.audit_service import log_audit
from app.services.batch_processor import process_upload_batch
from app.services.parsers import (
    VCLAIM_CANONICAL_FIELDS,
    detect_vclaim_column_mapping,
    read_excel_dataframe,
)

router = APIRouter(prefix="/vclaim", tags=["V-Claim"])


def _build_vclaim_preview(
    batch_id: int,
    password: str,
    current_user: User,
    db: Session,
) -> dict:
    batch = db.query(UploadBatch).filter(
        UploadBatch.id == batch_id,
        UploadBatch.facility_id == current_user.facility_id,
    ).first()
    if not batch or batch.file_type not in {"excel", "csv"}:
        raise HTTPException(status_code=404, detail="File Excel/CSV V-Claim tidak ditemukan.")

    raw = decrypt_file(Path(batch.encrypted_path))
    try:
        df = read_excel_dataframe(raw, batch.filename, password=password)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=400,
            detail=f"Gagal membaca file Excel: {exc}",
        ) from exc

    columns = list(df.columns)
    detected = batch.column_mapping or detect_vclaim_column_mapping(columns)
    preview_rows = [
        {str(k): ("" if pd.isna(v) else str(v)) for k, v in row.items()}
        for _, row in df.head(5).iterrows()
    ]
    return {
        "batch_id": batch.id,
        "filename": batch.filename,
        "columns": columns,
        "canonical_fields": list(VCLAIM_CANONICAL_FIELDS.keys()),
        "detected_mapping": detected,
        "preview_rows": preview_rows,
        "total_rows": len(df),
    }


@router.get("/preview-mapping/{batch_id}")
def preview_vclaim_mapping(
    batch_id: int,
    current_user: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
):
    return _build_vclaim_preview(batch_id, "", current_user, db)


@router.post("/preview-mapping/{batch_id}")
def preview_vclaim_mapping_with_password(
    batch_id: int,
    payload: VclaimPreviewRequest,
    current_user: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
):
    return _build_vclaim_preview(
        batch_id, payload.password or "", current_user, db
    )


@router.post("/import")
def import_vclaim(
    payload: VclaimImportRequest,
    request: Request,
    current_user: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
):
    batch = db.query(UploadBatch).filter(
        UploadBatch.id == payload.batch_id,
        UploadBatch.facility_id == current_user.facility_id,
    ).first()
    if not batch or batch.file_type not in {"excel", "csv"}:
        raise HTTPException(status_code=404, detail="Batch Excel/CSV V-Claim tidak ditemukan.")

    res = process_upload_batch(
        db,
        batch.id,
        custom_mapping=payload.column_mapping,
        auto_validate=True,
        excel_password=payload.excel_password or "",
    )
    if res.get("status") == "gagal":
        raise HTTPException(
            status_code=400,
            detail=res.get("error") or "Gagal mengimpor Excel V-Claim.",
        )
    log_audit(
        db,
        facility_id=current_user.facility_id,
        action="IMPORT_VCLAIM",
        resource_type="upload_batch",
        resource_id=str(batch.id),
        detail=f"Impor V-Claim dari {batch.filename} dengan pemetaan kolom: {res}",
        user_id=current_user.id,
        username=current_user.username,
        ip_address=request.client.host if request.client else "",
    )
    db.refresh(batch)
    return {
        "batch_id": batch.id,
        "status": batch.status,
        "total_rows": batch.total_rows,
        "success_rows": batch.success_rows,
        "error_rows": batch.error_rows,
        "error_report": batch.error_report or [],
        "column_mapping": batch.column_mapping or {},
    }


@router.get("/visits")
def list_vclaim_visits(
    periode: Optional[str] = None,
    bulan: Optional[str] = None,
    tanggal: Optional[str] = None,
    tanggal_awal: Optional[str] = None,
    tanggal_akhir: Optional[str] = None,
    jenis_pelayanan: Optional[str] = None,
    search: Optional[str] = None,
    sort_by: str = "id",
    sort_dir: str = "desc",
    limit: int = Query(500, le=5000),
    offset: int = 0,
    current_user: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
):
    q = db.query(VclaimVisit).filter(VclaimVisit.facility_id == current_user.facility_id)
    if periode:
        q = q.filter(VclaimVisit.periode == periode)
    if bulan:
        q = q.filter(
            or_(
                VclaimVisit.tgl_sep.like(f"{bulan.strip()}-%"),
                and_(VclaimVisit.tgl_sep == "", VclaimVisit.periode == bulan.strip()),
            )
        )
    if tanggal:
        q = q.filter(VclaimVisit.tgl_sep == tanggal.strip())
    if tanggal_awal:
        q = q.filter(VclaimVisit.tgl_sep != "", VclaimVisit.tgl_sep >= tanggal_awal.strip())
    if tanggal_akhir:
        q = q.filter(VclaimVisit.tgl_sep != "", VclaimVisit.tgl_sep <= tanggal_akhir.strip())
    if jenis_pelayanan and jenis_pelayanan != "all":
        jp = jenis_pelayanan.strip()
        if jp.upper() in {"RI", "RAWAT INAP"}:
            q = q.filter(VclaimVisit.jenis_pelayanan.in_(["RI", "Rawat Inap"]))
        elif jp.upper() in {"RJ", "RAWAT JALAN"}:
            q = q.filter(VclaimVisit.jenis_pelayanan.in_(["RJ", "Rawat Jalan"]))
        else:
            q = q.filter(VclaimVisit.jenis_pelayanan == jp)
    if search:
        like = f"%{search.strip()}%"
        q = q.filter(
            or_(
                VclaimVisit.no_sep.ilike(like),
                VclaimVisit.nama_pasien.ilike(like),
                VclaimVisit.no_kartu.ilike(like),
                VclaimVisit.diagnosa_awal.ilike(like),
                VclaimVisit.poli_tujuan.ilike(like),
            )
        )

    total = q.count()
    allowed_sort = {
        "id": VclaimVisit.id,
        "no_sep": VclaimVisit.no_sep,
        "no_kartu": VclaimVisit.no_kartu,
        "nama_pasien": VclaimVisit.nama_pasien,
        "jenis_pelayanan": VclaimVisit.jenis_pelayanan,
        "tgl_sep": VclaimVisit.tgl_sep,
        "biaya_diajukan": VclaimVisit.biaya_diajukan,
    }
    sort_col = allowed_sort.get(sort_by, VclaimVisit.id)
    q = q.order_by(sort_col.asc() if sort_dir == "asc" else sort_col.desc())
    items = q.options(defer(VclaimVisit.raw_data)).offset(offset).limit(limit).all()

    return {
        "total": total,
        "items": [
            {
                "id": v.id,
                "periode": v.periode,
                "no_sep": v.no_sep,
                "no_kartu": v.no_kartu,
                "no_rm": v.no_rm,
                "nama_pasien": v.nama_pasien,
                "tgl_sep": v.tgl_sep,
                "tgl_pulang": v.tgl_pulang,
                "poli_tujuan": v.poli_tujuan,
                "jenis_pelayanan": v.jenis_pelayanan,
                "kelas_rawat": v.kelas_rawat,
                "diagnosa_awal": v.diagnosa_awal,
                "faskes_perujuk": v.faskes_perujuk,
                "dpjp": v.dpjp,
                "status_klaim": v.status_klaim,
                "status_pulang": v.status_pulang,
                "tgl_meninggal": v.tgl_meninggal,
                "biaya_diajukan": v.biaya_diajukan,
                "biaya_disetujui": v.biaya_disetujui,
                "pcare_kode_faskes": v.pcare_kode_faskes,
                "pcare_diagnosa": v.pcare_diagnosa,
            }
            for v in items
        ],
    }
