from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from sqlalchemy.orm import Session

from app.models import (
    EklaimClaim,
    MedicalRecordCheck,
    UploadBatch,
    ValidationResult,
    VclaimDeathRecord,
    VclaimVisit,
)
from app.security import decrypt_file
from app.services.parsers import (
    extract_pdf_text_and_analyze,
    is_gabungan_excel,
    is_vclaim_meninggal_excel,
    parse_eklaim_txt,
    parse_gabungan_excel,
    parse_vclaim_excel,
    parse_vclaim_meninggal_excel,
)
from app.services.validator import rebuild_document_matches, run_all_validations


def _deduplicate_by_sep(rows: List[dict]) -> Tuple[List[dict], int]:
    """Pertahankan satu baris per no_sep unik (baris terbaru menimpa duplikat dalam file)."""
    seen: Dict[str, int] = {}
    deduped: List[dict] = []
    duplicates = 0
    for row in rows:
        sep = (row.get("no_sep") or "").strip()
        row["no_sep"] = sep
        if sep and sep in seen:
            deduped[seen[sep]] = row
            duplicates += 1
        else:
            if sep:
                seen[sep] = len(deduped)
            deduped.append(row)
    return deduped, duplicates


def _delete_rows_safely(db: Session, model, query) -> int:
    """Hapus baris model target setelah melepas FK di ValidationResult."""
    ids = [r[0] for r in query.with_entities(model.id).all()]
    if not ids:
        return 0
    fk_col = None
    if model is EklaimClaim:
        fk_col = ValidationResult.claim_id
    elif model is VclaimVisit:
        fk_col = ValidationResult.visit_id

    for i in range(0, len(ids), 500):
        chunk = ids[i : i + 500]
        if fk_col is not None:
            db.query(ValidationResult).filter(fk_col.in_(chunk)).update(
                {fk_col: None}, synchronize_session=False
            )
        db.query(model).filter(model.id.in_(chunk)).delete(
            synchronize_session=False
        )
    return len(ids)


def _delete_existing_by_seps(
    db: Session, model, facility_id: int, seps: List[str]
) -> int:
    """Hapus data eksisting dengan no_sep yang sama pada fasilitas agar SEP tetap unik."""
    clean_seps = [s for s in dict.fromkeys(seps) if s]
    deleted = 0
    for i in range(0, len(clean_seps), 500):
        chunk = clean_seps[i : i + 500]
        q = db.query(model).filter(
            model.facility_id == facility_id,
            model.no_sep.in_(chunk),
        )
        deleted += _delete_rows_safely(db, model, q)
    return deleted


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
            claims, dup_in_file = _deduplicate_by_sep(claims)
            batch.progress = 70
            db.commit()

            # Replace previous rows from this batch or overlapping SEP (SEP is unique per facility)
            if claims:
                _delete_rows_safely(
                    db,
                    EklaimClaim,
                    db.query(EklaimClaim).filter(EklaimClaim.upload_batch_id == batch.id),
                )
                _delete_existing_by_seps(
                    db,
                    EklaimClaim,
                    batch.facility_id,
                    [c["no_sep"] for c in claims],
                )
                for c in claims:
                    db.add(
                        EklaimClaim(
                            facility_id=batch.facility_id,
                            upload_batch_id=batch.id,
                            periode=batch.periode,
                            **c,
                        )
                    )
            batch.total_rows = len(claims) + dup_in_file + len(errors)
            batch.success_rows = len(claims)
            batch.error_rows = len(errors)
            batch.error_report = errors

        elif batch.source_system in {"rekam_medis", "gabungan"} or (
            batch.file_type == "excel" and is_gabungan_excel(raw_bytes, batch.filename)
        ):
            batch.source_system = "rekam_medis"
            records, errors = parse_gabungan_excel(raw_bytes, batch.filename)
            batch.progress = 75
            db.commit()

            if records:
                db.query(MedicalRecordCheck).filter(
                    MedicalRecordCheck.upload_batch_id == batch.id
                ).delete()
                _delete_existing_by_seps(
                    db,
                    MedicalRecordCheck,
                    batch.facility_id,
                    [r["no_sep"] for r in records],
                )
                for r in records:
                    db.add(
                        MedicalRecordCheck(
                            facility_id=batch.facility_id,
                            upload_batch_id=batch.id,
                            periode=batch.periode,
                            **r,
                        )
                    )
            batch.total_rows = len(records) + len(errors)
            batch.success_rows = len(records)
            batch.error_rows = len(errors)
            batch.error_report = errors

        elif batch.source_system == "vclaim_meninggal" or (
            batch.file_type in {"excel", "csv"}
            and batch.source_system != "vclaim"
            and is_vclaim_meninggal_excel(raw_bytes, batch.filename)
        ):
            batch.source_system = "vclaim_meninggal"
            death_rows, errors, active_mapping = parse_vclaim_meninggal_excel(
                raw_bytes,
                batch.filename,
                password=excel_password,
            )
            seen_death: Dict[tuple, int] = {}
            deduped_death: List[dict] = []
            dup_in_file = 0
            for dr in death_rows:
                key = (
                    (dr.get("no_sep") or "").strip().upper(),
                    (dr.get("no_kartu") or "").strip(),
                    (dr.get("nik") or "").strip(),
                    (dr.get("no_rm") or "").strip().upper(),
                    (dr.get("tgl_meninggal") or "").strip(),
                )
                if any(key) and key in seen_death:
                    deduped_death[seen_death[key]] = dr
                    dup_in_file += 1
                else:
                    if any(key):
                        seen_death[key] = len(deduped_death)
                    deduped_death.append(dr)

            batch.progress = 70
            batch.column_mapping = active_mapping
            db.commit()

            if deduped_death:
                db.query(VclaimDeathRecord).filter(
                    VclaimDeathRecord.upload_batch_id == batch.id
                ).delete(synchronize_session=False)
                seps = [d["no_sep"] for d in deduped_death if d.get("no_sep")]
                if seps:
                    _delete_existing_by_seps(
                        db, VclaimDeathRecord, batch.facility_id, seps
                    )
                nokas = [
                    d["no_kartu"]
                    for d in deduped_death
                    if not d.get("no_sep") and d.get("no_kartu") and "*" not in d["no_kartu"]
                ]
                for i in range(0, len(nokas), 500):
                    db.query(VclaimDeathRecord).filter(
                        VclaimDeathRecord.facility_id == batch.facility_id,
                        VclaimDeathRecord.no_sep == "",
                        VclaimDeathRecord.no_kartu.in_(nokas[i : i + 500]),
                    ).delete(synchronize_session=False)

                for dr in deduped_death:
                    db.add(
                        VclaimDeathRecord(
                            facility_id=batch.facility_id,
                            upload_batch_id=batch.id,
                            periode=batch.periode,
                            **dr,
                        )
                    )
            batch.total_rows = len(deduped_death) + dup_in_file + len(errors)
            batch.success_rows = len(deduped_death)
            batch.error_rows = len(errors)
            batch.error_report = errors

        elif batch.file_type in {"excel", "csv"} or batch.source_system == "vclaim":
            visits, errors, active_mapping, _columns = parse_vclaim_excel(
                raw_bytes,
                batch.filename,
                custom_mapping=custom_mapping,
                password=excel_password,
            )
            visits, dup_in_file = _deduplicate_by_sep(visits)
            batch.progress = 70
            batch.column_mapping = active_mapping
            db.commit()

            if visits:
                _delete_rows_safely(
                    db,
                    VclaimVisit,
                    db.query(VclaimVisit).filter(VclaimVisit.upload_batch_id == batch.id),
                )
                _delete_existing_by_seps(
                    db,
                    VclaimVisit,
                    batch.facility_id,
                    [v["no_sep"] for v in visits],
                )
                for v in visits:
                    db.add(
                        VclaimVisit(
                            facility_id=batch.facility_id,
                            upload_batch_id=batch.id,
                            periode=batch.periode,
                            **v,
                        )
                    )
            batch.total_rows = len(visits) + dup_in_file + len(errors)
            batch.success_rows = len(visits)
            batch.error_rows = len(errors)
            batch.error_report = errors

        elif batch.file_type == "pdf":
            pdf_res = extract_pdf_text_and_analyze(raw_bytes, batch.filename)
            batch.progress = 75
            db.commit()

            extracted_sep = (pdf_res.get("no_sep") or "").strip()
            no_sep = extracted_sep or f"PDF-{batch.id}"
            db.query(MedicalRecordCheck).filter(
                MedicalRecordCheck.upload_batch_id == batch.id
            ).delete()
            if extracted_sep:
                _delete_existing_by_seps(
                    db, MedicalRecordCheck, batch.facility_id, [extracted_sep]
                )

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
            if batch.source_system == "vclaim_meninggal":
                death_months = {
                    r.tgl_meninggal[:7]
                    for r in db.query(VclaimDeathRecord.tgl_meninggal)
                    .filter(
                        VclaimDeathRecord.upload_batch_id == batch.id,
                        VclaimDeathRecord.tgl_meninggal != "",
                    )
                    .all()
                    if len(r.tgl_meninggal or "") >= 7
                }
                for per in sorted(death_months | {batch.periode}):
                    run_all_validations(db, batch.facility_id, periode=per)
            else:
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
