from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Optional
from sqlalchemy.orm import Session

from app.models import EklaimClaim, MedicalRecordCheck, UploadBatch, VclaimVisit
from app.security import decrypt_file
from app.services.parsers import (
    extract_pdf_text_and_analyze,
    parse_eklaim_txt,
    parse_vclaim_excel,
)
from app.services.validator import rebuild_document_matches, run_all_validations


def process_upload_batch(
    db: Session,
    batch_id: int,
    custom_mapping: Optional[Dict[str, str]] = None,
    auto_validate: bool = True,
    excel_password: str = "",
) -> dict:
    batch = db.query(UploadBatch).filter(UploadBatch.id == batch_id).first()
    if not batch:
        return {"error": "Batch tidak ditemukan"}

    try:
        batch.status = "diproses"
        batch.progress = 15
        db.commit()

        raw_bytes = decrypt_file(Path(batch.encrypted_path))
        batch.progress = 35
        db.commit()

        if batch.file_type == "txt" or batch.source_system == "eklaim":
            claims, errors = parse_eklaim_txt(raw_bytes)
            batch.progress = 70
            db.commit()

            # Replace previous rows from this batch if re-processed (reliability: fail-safe)
            if claims:
                db.query(EklaimClaim).filter(EklaimClaim.upload_batch_id == batch.id).delete()
                for c in claims:
                    db.add(
                        EklaimClaim(
                            facility_id=batch.facility_id,
                            upload_batch_id=batch.id,
                            periode=batch.periode,
                            **c,
                        )
                    )
            batch.total_rows = len(claims) + len(errors)
            batch.success_rows = len(claims)
            batch.error_rows = len(errors)
            batch.error_report = errors

        elif batch.file_type in {"excel", "csv"} or batch.source_system == "vclaim":
            visits, errors, active_mapping, _columns = parse_vclaim_excel(
                raw_bytes,
                batch.filename,
                custom_mapping=custom_mapping,
                password=excel_password,
            )
            batch.progress = 70
            batch.column_mapping = active_mapping
            db.commit()

            if visits:
                db.query(VclaimVisit).filter(VclaimVisit.upload_batch_id == batch.id).delete()
                for v in visits:
                    db.add(
                        VclaimVisit(
                            facility_id=batch.facility_id,
                            upload_batch_id=batch.id,
                            periode=batch.periode,
                            **v,
                        )
                    )
            batch.total_rows = len(visits) + len(errors)
            batch.success_rows = len(visits)
            batch.error_rows = len(errors)
            batch.error_report = errors

        elif batch.file_type == "pdf":
            pdf_res = extract_pdf_text_and_analyze(raw_bytes, batch.filename)
            batch.progress = 75
            db.commit()

            no_sep = pdf_res.get("no_sep") or f"PDF-{batch.id}"
            db.query(MedicalRecordCheck).filter(
                MedicalRecordCheck.upload_batch_id == batch.id
            ).delete()

            db.add(
                MedicalRecordCheck(
                    facility_id=batch.facility_id,
                    upload_batch_id=batch.id,
                    periode=batch.periode,
                    no_sep=no_sep,
                    no_rm=pdf_res.get("no_rm", ""),
                    nama_pasien=pdf_res.get("nama_pasien", ""),
                    status=pdf_res.get("status_rm", "Tidak Terbaca"),
                    anamnesis_ok=pdf_res.get("anamnesis_ok", False),
                    pemeriksaan_fisik_ok=pdf_res.get("pemeriksaan_fisik_ok", False),
                    diagnosis_ok=pdf_res.get("diagnosis_ok", False),
                    rencana_terapi_ok=pdf_res.get("rencana_terapi_ok", False),
                    komponen_kurang=pdf_res.get("komponen_kurang", []),
                    sheet_checks=pdf_res.get("sheet_checks", {}),
                    extracted_metadata=pdf_res.get("extracted_metadata", {}),
                    confidence_score=0.95 if pdf_res.get("readable") else 0.2,
                    ocr_used=pdf_res.get("ocr_used", False),
                    extracted_text_preview=pdf_res.get("text_preview", ""),
                    catatan=pdf_res.get("ocr_error") or (
                        "Dokumen PDF berhasil diekstrak"
                        if pdf_res.get("readable")
                        else "Dokumen tidak terbaca atau hasil scan buram"
                    ),
                )
            )
            batch.total_rows = 1
            batch.success_rows = 1 if pdf_res.get("readable") else 0
            batch.error_rows = 0 if pdf_res.get("readable") else 1
            batch.error_report = [] if pdf_res.get("readable") else [
                {"row": 1, "raw": batch.filename, "reason": "Teks PDF tidak terbaca"}
            ]

        batch.progress = 90
        db.commit()

        if auto_validate:
            run_all_validations(db, batch.facility_id, periode=batch.periode)
        else:
            rebuild_document_matches(db, batch.facility_id, periode=batch.periode)

        batch.status = "selesai"
        batch.progress = 100
        batch.completed_at = datetime.now(timezone.utc)
        db.commit()
        return {"status": "selesai", "batch_id": batch.id, "success_rows": batch.success_rows}

    except Exception as exc:
        db.rollback()
        batch = db.query(UploadBatch).filter(UploadBatch.id == batch_id).first()
        if batch:
            batch.status = "gagal"
            batch.progress = 100
            batch.error_report = [{"row": 0, "raw": batch.filename, "reason": str(exc)}]
            db.commit()
        return {"status": "gagal", "error": str(exc)}
