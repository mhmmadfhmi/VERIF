from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import and_, or_
from sqlalchemy.orm import Session, defer

from app.database import get_db
from app.models import EklaimClaim, UploadBatch, User
from app.schemas import EklaimImportRequest
from app.security import require_roles
from app.services.audit_service import log_audit
from app.services.batch_processor import process_upload_batch

router = APIRouter(prefix="/eklaim", tags=["E-Klaim"])


@router.post("/import")
def import_eklaim(
    payload: EklaimImportRequest,
    request: Request,
    current_user: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
):
    batch = db.query(UploadBatch).filter(
        UploadBatch.id == payload.batch_id,
        UploadBatch.facility_id == current_user.facility_id,
    ).first()
    if not batch:
        raise HTTPException(status_code=404, detail="Batch upload TXT tidak ditemukan.")
    if batch.file_type != "txt":
        raise HTTPException(status_code=400, detail="Batch yang dipilih bukan file TXT E-Klaim.")

    res = process_upload_batch(db, batch.id, auto_validate=True)
    log_audit(
        db,
        facility_id=current_user.facility_id,
        action="IMPORT_EKLAIM",
        resource_type="upload_batch",
        resource_id=str(batch.id),
        detail=f"Impor E-Klaim dari {batch.filename}: {res}",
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
    }


@router.get("/claims")
def list_eklaim_claims(
    periode: Optional[str] = None,
    bulan: Optional[str] = None,
    tanggal: Optional[str] = None,
    tanggal_awal: Optional[str] = None,
    tanggal_akhir: Optional[str] = None,
    jenis_rawat: Optional[str] = None,
    only_invalid: bool = False,
    search: Optional[str] = None,
    sort_by: str = "id",
    sort_dir: str = "desc",
    limit: int = Query(500, le=5000),
    offset: int = 0,
    current_user: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
):
    q = db.query(EklaimClaim).filter(EklaimClaim.facility_id == current_user.facility_id)
    if periode:
        q = q.filter(EklaimClaim.periode == periode)
    if bulan:
        q = q.filter(
            or_(
                EklaimClaim.tgl_masuk.like(f"{bulan.strip()}-%"),
                and_(EklaimClaim.tgl_masuk == "", EklaimClaim.periode == bulan.strip()),
            )
        )
    if tanggal:
        q = q.filter(EklaimClaim.tgl_masuk == tanggal.strip())
    if tanggal_awal:
        q = q.filter(EklaimClaim.tgl_masuk != "", EklaimClaim.tgl_masuk >= tanggal_awal.strip())
    if tanggal_akhir:
        q = q.filter(EklaimClaim.tgl_masuk != "", EklaimClaim.tgl_masuk <= tanggal_akhir.strip())
    if jenis_rawat and jenis_rawat != "all":
        q = q.filter(EklaimClaim.jenis_rawat == jenis_rawat)
    if only_invalid:
        q = q.filter(EklaimClaim.is_valid == False)
    if search:
        like = f"%{search.strip()}%"
        q = q.filter(
            or_(
                EklaimClaim.no_sep.ilike(like),
                EklaimClaim.nama_pasien.ilike(like),
                EklaimClaim.no_rm.ilike(like),
                EklaimClaim.icd10_utama.ilike(like),
                EklaimClaim.kode_inacbg.ilike(like),
            )
        )

    total = q.count()
    allowed_sort = {
        "id": EklaimClaim.id,
        "no_sep": EklaimClaim.no_sep,
        "nama_pasien": EklaimClaim.nama_pasien,
        "tgl_masuk": EklaimClaim.tgl_masuk,
        "tarif_inacbg": EklaimClaim.tarif_inacbg,
        "tarif_rs": EklaimClaim.tarif_rs,
        "los_hari": EklaimClaim.los_hari,
    }
    sort_col = allowed_sort.get(sort_by, EklaimClaim.id)
    q = q.order_by(sort_col.asc() if sort_dir == "asc" else sort_col.desc())
    items = q.options(defer(EklaimClaim.raw_data)).offset(offset).limit(limit).all()

    return {
        "total": total,
        "items": [
            {
                "id": c.id,
                "periode": c.periode,
                "no_sep": c.no_sep,
                "no_kartu": c.no_kartu,
                "no_rm": c.no_rm,
                "nama_pasien": c.nama_pasien,
                "jenis_kelamin": c.jenis_kelamin,
                "tgl_masuk": c.tgl_masuk,
                "tgl_pulang": c.tgl_pulang,
                "los_hari": c.los_hari,
                "jenis_rawat": c.jenis_rawat,
                "kelas_rawat": c.kelas_rawat,
                "cara_pulang": c.cara_pulang,
                "dpjp": c.dpjp,
                "icd10_utama": c.icd10_utama,
                "icd10_sekunder": c.icd10_sekunder or [],
                "icd9_prosedur": c.icd9_prosedur or [],
                "kode_inacbg": c.kode_inacbg,
                "deskripsi_inacbg": c.deskripsi_inacbg,
                "severity_level": c.severity_level,
                "tarif_inacbg": c.tarif_inacbg,
                "tarif_rs": c.tarif_rs,
                "is_valid": c.is_valid,
                "parse_errors": c.parse_errors or [],
                "kode_rs": c.kode_rs or "",
                "kelas_rs": c.kelas_rs or "",
                "kode_tarif": c.kode_tarif or "",
                "diaglist_raw": c.diaglist_raw or "",
                "proclist_raw": c.proclist_raw or "",
                "coder_id": c.coder_id or "",
                "versi_inacbg": c.versi_inacbg or "",
                "prosedur_non_bedah": c.prosedur_non_bedah or 0.0,
                "prosedur_bedah": c.prosedur_bedah or 0.0,
                "konsultasi": c.konsultasi or 0.0,
                "keperawatan": c.keperawatan or 0.0,
                "radiologi": c.radiologi or 0.0,
                "laboratorium": c.laboratorium or 0.0,
                "kamar_akomodasi": c.kamar_akomodasi or 0.0,
                "obat": c.obat or 0.0,
                "bmhp": c.bmhp or 0.0,
            }
            for c in items
        ],
    }
