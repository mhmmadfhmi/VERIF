import re
import uuid
from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.config import settings
from app.database import SessionLocal, get_db
from app.models import (
    DocumentMatch,
    EklaimClaim,
    LaporanTindakan,
    MedicalRecordCheck,
    UploadBatch,
    User,
    VclaimDeathRecord,
    VclaimVisit,
)
from app.security import decrypt_file, encrypt_and_save_file, get_current_user, require_roles, sanitize_filename
from app.services.audit_service import log_audit
from app.services.batch_processor import process_upload_batch
from app.services.parsers import is_gabungan_excel, is_laporan_tindakan_excel, is_sitb_excel, is_vclaim_meninggal_excel
from app.services.seed_service import build_sample_eklaim_txt, build_sample_vclaim_xlsx

router = APIRouter(prefix="/uploads", tags=["Upload File"])

ALLOWED_EXTENSIONS = {
    ".txt": "txt",
    ".xls": "excel",
    ".xlsx": "excel",
    ".csv": "csv",
    ".pdf": "pdf",
}


def _bg_process(batch_id: int, auto_validate: bool = True, excel_password: str = ""):
    db = SessionLocal()
    try:
        process_upload_batch(
            db, batch_id, auto_validate=auto_validate, excel_password=excel_password
        )
    finally:
        db.close()


def _serialize_batch(b: UploadBatch) -> dict:
    return {
        "id": b.id,
        "filename": b.filename,
        "file_type": b.file_type,
        "source_system": b.source_system,
        "periode": b.periode,
        "file_size": b.file_size,
        "status": b.status,
        "progress": b.progress,
        "total_rows": b.total_rows,
        "success_rows": b.success_rows,
        "error_rows": b.error_rows,
        "error_report": b.error_report or [],
        "column_mapping": b.column_mapping or {},
        "created_at": b.created_at.isoformat() if b.created_at else None,
        "completed_at": b.completed_at.isoformat() if b.completed_at else None,
    }


@router.post("")
async def upload_files(
    request: Request,
    background_tasks: BackgroundTasks,
    files: List[UploadFile] = File(...),
    periode: str = Form("2026-12"),
    source_system: str = Form("auto"),
    auto_process: bool = Form(True),
    excel_password: str = Form(""),
    current_user: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
):
    if not files:
        raise HTTPException(status_code=400, detail="Pilih minimal satu file untuk diunggah.")

    max_bytes = settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024
    created_batches = []

    for f in files:
        filename = f.filename or "file"
        ext = Path(filename).suffix.lower()
        if ext not in ALLOWED_EXTENSIONS:
            raise HTTPException(
                status_code=400,
                detail=f"Format file '{filename}' tidak didukung. Gunakan file .txt, .xls, .xlsx, .csv, atau .pdf.",
            )

        raw_bytes = await f.read()
        if len(raw_bytes) == 0:
            raise HTTPException(status_code=400, detail=f"File '{filename}' kosong (0 byte).")
        if len(raw_bytes) > max_bytes:
            raise HTTPException(
                status_code=400,
                detail=f"Ukuran file '{filename}' melebihi batas maksimal {settings.MAX_UPLOAD_SIZE_MB} MB.",
            )

        file_type = ALLOWED_EXTENSIONS[ext]
        eff_source = source_system
        if eff_source == "auto":
            if file_type == "txt":
                eff_source = "eklaim"
            elif file_type == "excel":
                if is_gabungan_excel(raw_bytes, filename):
                    eff_source = "rekam_medis"
                elif is_laporan_tindakan_excel(raw_bytes, filename, password=excel_password):
                    eff_source = "laporan_tindakan"
                elif is_vclaim_meninggal_excel(raw_bytes, filename):
                    eff_source = "vclaim_meninggal"
                elif is_sitb_excel(raw_bytes, filename, password=excel_password):
                    eff_source = "sitb"
                else:
                    eff_source = "vclaim"
            elif file_type == "csv":
                if is_laporan_tindakan_excel(raw_bytes, filename, password=excel_password):
                    eff_source = "laporan_tindakan"
                elif is_vclaim_meninggal_excel(raw_bytes, filename):
                    eff_source = "vclaim_meninggal"
                elif is_sitb_excel(raw_bytes, filename, password=excel_password):
                    eff_source = "sitb"
                else:
                    eff_source = "vclaim"
            else:
                eff_source = "dokumen"

        safe_name = sanitize_filename(filename, fallback=f"upload{ext}")
        safe_periode = re.sub(r"[^0-9A-Za-z_-]", "_", periode or "")[:20] or "periode"
        enc_name = f"{safe_periode}_{uuid.uuid4().hex}{ext}.enc"
        facility_dir = (Path(settings.UPLOAD_DIR) / str(current_user.facility_id)).resolve()
        dest_path = (facility_dir / enc_name).resolve()
        if not dest_path.is_relative_to(facility_dir):
            raise HTTPException(status_code=400, detail="Path tujuan upload tidak valid.")
        encrypt_and_save_file(raw_bytes, dest_path)

        batch = UploadBatch(
            facility_id=current_user.facility_id,
            user_id=current_user.id,
            filename=safe_name,
            file_type=file_type,
            source_system=eff_source,
            periode=periode,
            file_size=len(raw_bytes),
            encrypted_path=str(dest_path),
            status="antrean" if auto_process else "siap_impor",
            progress=10 if auto_process else 0,
        )
        db.add(batch)
        db.commit()
        db.refresh(batch)

        if auto_process:
            if settings.USE_CELERY:
                from app.celery_app import process_upload_batch_task
                process_upload_batch_task.delay(
                    batch.id,
                    None,
                    True,
                    excel_password,
                )
            else:
                background_tasks.add_task(
                    _bg_process, batch.id, True, excel_password
                )

        log_audit(
            db,
            facility_id=current_user.facility_id,
            action="UPLOAD_FILE",
            resource_type="upload_batch",
            resource_id=str(batch.id),
            detail=f"Unggah file {filename} ({file_type}, {len(raw_bytes)} byte) periode {periode}",
            user_id=current_user.id,
            username=current_user.username,
            ip_address=request.client.host if request.client else "",
        )
        created_batches.append(_serialize_batch(batch))

    return {"uploaded": created_batches, "count": len(created_batches)}


@router.get("")
def list_uploads(
    periode: Optional[str] = None,
    source_system: Optional[str] = None,
    current_user: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
):
    q = db.query(UploadBatch).filter(UploadBatch.facility_id == current_user.facility_id)
    if periode:
        q = q.filter(UploadBatch.periode == periode)
    if source_system:
        q = q.filter(UploadBatch.source_system == source_system)
    batches = q.order_by(UploadBatch.created_at.desc()).limit(100).all()
    return {"items": [_serialize_batch(b) for b in batches]}


@router.delete("/history")
def clear_upload_history(
    request: Request,
    current_user: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
):
    fid = current_user.facility_id
    batches = db.query(UploadBatch).filter(UploadBatch.facility_id == fid).all()
    batch_ids = [b.id for b in batches]
    if not batch_ids:
        return {"deleted": 0}

    # Nullify foreign-key references on derived tables before clearing upload history
    db.query(EklaimClaim).filter(EklaimClaim.upload_batch_id.in_(batch_ids)).update(
        {EklaimClaim.upload_batch_id: None}, synchronize_session=False
    )
    db.query(VclaimVisit).filter(VclaimVisit.upload_batch_id.in_(batch_ids)).update(
        {VclaimVisit.upload_batch_id: None}, synchronize_session=False
    )
    db.query(VclaimDeathRecord).filter(VclaimDeathRecord.upload_batch_id.in_(batch_ids)).update(
        {VclaimDeathRecord.upload_batch_id: None}, synchronize_session=False
    )
    db.query(MedicalRecordCheck).filter(MedicalRecordCheck.upload_batch_id.in_(batch_ids)).update(
        {MedicalRecordCheck.upload_batch_id: None}, synchronize_session=False
    )
    db.query(LaporanTindakan).filter(LaporanTindakan.upload_batch_id.in_(batch_ids)).update(
        {LaporanTindakan.upload_batch_id: None}, synchronize_session=False
    )
    db.query(DocumentMatch).filter(DocumentMatch.source_pdf_batch_id.in_(batch_ids)).update(
        {DocumentMatch.source_pdf_batch_id: None}, synchronize_session=False
    )

    for b in batches:
        try:
            p = Path(b.encrypted_path)
            if p.exists():
                p.unlink()
        except Exception:
            pass
        db.delete(b)

    db.commit()
    log_audit(
        db,
        facility_id=fid,
        action="CLEAR_UPLOAD_HISTORY",
        resource_type="upload_batch",
        resource_id="all",
        detail=f"Membersihkan {len(batch_ids)} riwayat unggahan file",
        user_id=current_user.id,
        username=current_user.username,
        ip_address=request.client.host if request.client else "",
    )
    return {"deleted": len(batch_ids)}


@router.get("/samples/download")
def download_sample_file(
    kind: str = "eklaim",
    periode: str = "2026-12",
    current_user: User = Depends(require_roles("admin")),
):
    if kind == "eklaim":
        data = build_sample_eklaim_txt(periode)
        return Response(
            content=data,
            media_type="text/plain; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="contoh_eklaim_{periode}.txt"'},
        )
    elif kind == "vclaim":
        data = build_sample_vclaim_xlsx(periode)
        safe_p = sanitize_filename(periode, "2026-12")
        return Response(
            content=data,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="contoh_vclaim_{safe_p}.xlsx"'},
        )
    raise HTTPException(status_code=400, detail="Jenis file contoh tidak dikenal. Pilih 'eklaim' atau 'vclaim'.")


@router.get("/{batch_id}")
def get_upload_detail(
    batch_id: int,
    current_user: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
):
    batch = db.query(UploadBatch).filter(
        UploadBatch.id == batch_id, UploadBatch.facility_id == current_user.facility_id
    ).first()
    if not batch:
        raise HTTPException(status_code=404, detail="Riwayat upload tidak ditemukan.")
    return _serialize_batch(batch)


@router.get("/{batch_id}/file")
def download_decrypted_file(
    batch_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    batch = db.query(UploadBatch).filter(
        UploadBatch.id == batch_id, UploadBatch.facility_id == current_user.facility_id
    ).first()
    if not batch:
        raise HTTPException(status_code=404, detail="File tidak ditemukan.")
    if current_user.role != "admin" and batch.file_type != "pdf":
        raise HTTPException(status_code=403, detail="Akses file non-PDF hanya tersedia untuk Admin.")
    upload_root = Path(settings.UPLOAD_DIR).resolve()
    src_path = Path(batch.encrypted_path).resolve()
    if not src_path.is_relative_to(upload_root) or not src_path.exists():
        raise HTTPException(status_code=404, detail="Berkas terenkripsi tidak ditemukan di server.")
    raw = decrypt_file(src_path)
    media_map = {
        "pdf": "application/pdf",
        "txt": "text/plain; charset=utf-8",
        "csv": "text/csv; charset=utf-8",
        "excel": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    }
    safe_fname = sanitize_filename(batch.filename, f"file.{batch.file_type}")
    disposition = "inline" if batch.file_type == "pdf" else "attachment"
    return Response(
        content=raw,
        media_type=media_map.get(batch.file_type, "application/octet-stream"),
        headers={
            "Content-Disposition": f'{disposition}; filename="{safe_fname}"',
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "sandbox",
        },
    )
