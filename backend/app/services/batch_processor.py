from datetime import datetime, timedelta, timezone
from pathlib import Path
import threading
import time
from types import SimpleNamespace
from typing import Any, Dict, List, Optional, Tuple
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from app.config import settings
from app.models import (
    EklaimClaim,
    LaporanTindakan,
    MedicalRecordCheck,
    SitbRecord,
    UploadBatch,
    ValidationResult,
    VclaimDeathRecord,
    VclaimVisit,
)
from app.security import decrypt_file
from app.services.coding_helper import build_koding_entry
from app.services.icd_dictionary import get_cached_icd_refs
from app.services.parsers import (
    extract_pdf_text_and_analyze,
    is_gabungan_excel,
    is_laporan_tindakan_excel,
    is_sitb_excel,
    is_vclaim_meninggal_excel,
    parse_eklaim_txt,
    parse_gabungan_excel,
    parse_laporan_tindakan_excel,
    parse_sitb_excel,
    parse_vclaim_excel,
    parse_vclaim_meninggal_excel,
)
from app.services.validator import rebuild_document_matches, run_all_validations


_LIVE_PROGRESS_LOCK = threading.Lock()
_LIVE_BATCH_PROGRESS: Dict[int, Dict[str, Any]] = {}


def set_live_batch_progress(
    batch_id: int,
    *,
    stage: str,
    stage_label: str,
    progress: int,
    ai_chunks_done: Optional[int] = None,
    ai_chunks_total: Optional[int] = None,
    ai_terms_total: Optional[int] = None,
) -> None:
    """Track live in-memory stage & AI chunk progress without SQLite lock contention."""
    now_ts = time.monotonic()
    now_iso = datetime.now(timezone.utc).isoformat()
    with _LIVE_PROGRESS_LOCK:
        cur = _LIVE_BATCH_PROGRESS.get(batch_id) or {
            "started_monotonic": now_ts,
            "started_at": now_iso,
        }
        cur["stage"] = stage
        cur["stage_label"] = stage_label
        cur["progress"] = max(int(cur.get("progress") or 0), int(progress))
        if ai_chunks_done is not None:
            cur["ai_chunks_done"] = int(ai_chunks_done)
        if ai_chunks_total is not None:
            cur["ai_chunks_total"] = int(ai_chunks_total)
        if ai_terms_total is not None:
            cur["ai_terms_total"] = int(ai_terms_total)
        cur["updated_at"] = now_iso
        _LIVE_BATCH_PROGRESS[batch_id] = cur


def get_live_batch_progress(batch_id: int) -> Optional[Dict[str, Any]]:
    with _LIVE_PROGRESS_LOCK:
        cur = _LIVE_BATCH_PROGRESS.get(batch_id)
        if not cur:
            return None
        elapsed = max(0, int(round(time.monotonic() - float(cur.get("started_monotonic") or time.monotonic()))))
        return {
            "stage": cur.get("stage") or "",
            "stage_label": cur.get("stage_label") or "",
            "progress": int(cur.get("progress") or 0),
            "ai_chunks_done": cur.get("ai_chunks_done"),
            "ai_chunks_total": cur.get("ai_chunks_total"),
            "ai_terms_total": cur.get("ai_terms_total"),
            "elapsed_seconds": elapsed,
            "started_at": cur.get("started_at"),
            "updated_at": cur.get("updated_at"),
        }


def clear_live_batch_progress(batch_id: int) -> Optional[int]:
    """Remove live progress entry and return total elapsed seconds if tracked."""
    with _LIVE_PROGRESS_LOCK:
        cur = _LIVE_BATCH_PROGRESS.pop(batch_id, None)
        if not cur:
            return None
        return max(0, int(round(time.monotonic() - float(cur.get("started_monotonic") or time.monotonic()))))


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


def _sync_koding_from_eklaim(
    db: Session, facility_id: int, claims: List[dict]
) -> int:
    """Timpa koding pada MedicalRecordCheck yang cocok no_sep dengan kode ICD terbaru dari E-Klaim."""
    claims_by_sep: Dict[str, dict] = {}
    raw_seps: List[str] = []
    for c in claims:
        sep = (c.get("no_sep") or "").strip()
        if sep:
            claims_by_sep[sep.upper()] = c
            raw_seps.append(sep)
    if not claims_by_sep:
        return 0

    matched_mrs: List[MedicalRecordCheck] = []
    seen_ids = set()
    for i in range(0, len(raw_seps), 500):
        chunk = raw_seps[i : i + 500]
        for mr in (
            db.query(MedicalRecordCheck)
            .filter(
                MedicalRecordCheck.facility_id == facility_id,
                MedicalRecordCheck.no_sep.in_(chunk),
            )
            .all()
        ):
            if mr.id not in seen_ids:
                seen_ids.add(mr.id)
                matched_mrs.append(mr)

    if not matched_mrs:
        return 0

    icd10_refs = get_cached_icd_refs(db, facility_id, "ICD10")
    icd9_refs = get_cached_icd_refs(db, facility_id, "ICD9")
    icd10_desc = {
        (r.get("kode") or "").strip().upper(): (r.get("deskripsi") or "")
        for r in icd10_refs
        if r.get("kode")
    }
    icd9_desc = {
        (r.get("kode") or "").strip().upper(): (r.get("deskripsi") or "")
        for r in icd9_refs
        if r.get("kode")
    }

    updated = 0
    for mr in matched_mrs:
        claim_row = claims_by_sep.get((mr.no_sep or "").strip().upper())
        if not claim_row:
            continue

        raw_meta = dict(mr.extracted_metadata or {})
        base_meta = {
            k: v
            for k, v in raw_meta.items()
            if k not in {"koding_override", "koding_manual"}
        }
        mr_stub = SimpleNamespace(
            id=mr.id,
            periode=mr.periode,
            no_sep=mr.no_sep,
            no_rm=mr.no_rm,
            nama_pasien=mr.nama_pasien,
            extracted_metadata=base_meta,
        )
        base_entry = build_koding_entry(
            mr_stub,
            icd10_refs=icd10_refs,
            icd9_refs=icd9_refs,
            include_db_saran=False,
        )

        eklaim_icd10 = list(
            dict.fromkeys(
                code.strip()
                for code in [claim_row.get("icd10_utama") or ""]
                + list(claim_row.get("icd10_sekunder") or [])
                if code and code.strip()
            )
        )
        eklaim_icd9 = list(
            dict.fromkeys(
                code.strip()
                for code in list(claim_row.get("icd9_prosedur") or [])
                if code and code.strip()
            )
        )

        base_diags = [dict(r) for r in (base_entry.get("diagnosa_rows") or [])]
        default_poli = base_diags[0].get("poli", "-") if base_diags else "-"
        new_diag_rows: List[Dict[str, str]] = []
        for idx, row in enumerate(base_diags):
            if idx < len(eklaim_icd10):
                code = eklaim_icd10[idx]
                row["icd10"] = code
                row["deskripsi_icd10"] = icd10_desc.get(
                    code.upper(), row.get("deskripsi_icd10", "")
                )
            else:
                row["icd10"] = ""
                row["deskripsi_icd10"] = ""
            new_diag_rows.append(row)
        for code in eklaim_icd10[len(base_diags) :]:
            new_diag_rows.append(
                {
                    "poli": default_poli,
                    "diagnosa": "Diagnosa Sekunder (E-Klaim)",
                    "icd10": code,
                    "deskripsi_icd10": icd10_desc.get(code.upper(), ""),
                }
            )

        base_tinds = [dict(r) for r in (base_entry.get("tindakan_rows") or [])]
        new_tind_rows: List[Dict[str, str]] = []
        for idx, row in enumerate(base_tinds):
            if idx < len(eklaim_icd9):
                code = eklaim_icd9[idx]
                row["icd9"] = code
                row["deskripsi_icd9"] = icd9_desc.get(
                    code.upper(), row.get("deskripsi_icd9", "")
                )
            else:
                row["icd9"] = ""
                row["deskripsi_icd9"] = ""
            new_tind_rows.append(row)
        for code in eklaim_icd9[len(base_tinds) :]:
            new_tind_rows.append(
                {
                    "poli": default_poli,
                    "tindakan": f"Prosedur E-Klaim ({code})",
                    "icd9": code,
                    "deskripsi_icd9": icd9_desc.get(code.upper(), ""),
                }
            )

        kaidah10_ek = None
        kaidah9_ek = None
        try:
            from app.services.coding_helper import validate_doctor_icd9_rows
            from app.services.icd10 import get_icd10_service
            from app.services.icd9 import get_icd9_service

            ek_items = [
                {
                    "diagnosis_text": "" if (r.get("diagnosa") or "-") == "-" else str(r.get("diagnosa") or ""),
                    "code": str(r.get("icd10") or "").strip(),
                }
                for r in new_diag_rows
                if str(r.get("icd10") or "").strip()
            ]
            if ek_items:
                res10 = get_icd10_service().suggest_batch(ek_items, enable_ba_rules=True)
                hasil10 = res10.get("hasil") or []
                coded_rows = [r for r in new_diag_rows if str(r.get("icd10") or "").strip()]
                for r, h10 in zip(coded_rows, hasil10):
                    r["icd10_kaidah_status"] = h10.get("status") or ""
                    r["icd10_kaidah_alasan"] = h10.get("alasan") or ""
                kaidah10_ek = {
                    "status_kasus": res10.get("status_kasus") or "",
                    "kode_terkumpul": res10.get("kode_terkumpul") or [],
                    "konflik_excludes": res10.get("konflik_excludes") or [],
                    "isu_dagger_asterisk": res10.get("isu_dagger_asterisk") or [],
                    "saran_kode_gabungan": res10.get("saran_kode_gabungan") or [],
                    "kode_gabungan_diterapkan": [],
                    "no_sitb": str(raw_meta.get("matched_no_sitb") or raw_meta.get("no_sitb") or "").strip(),
                }
            new_tind_rows, _, _ = validate_doctor_icd9_rows(
                new_tind_rows,
                icd9_refs=icd9_refs,
                fill_missing=False,
            )
            if eklaim_icd9:
                kaidah9_ek = get_icd9_service().validate_case(eklaim_icd9)
        except Exception:
            pass

        raw_meta["koding_manual"] = True
        raw_meta["koding_source"] = "eklaim_upload"
        raw_meta["koding_override"] = {
            "diagnosa_rows": new_diag_rows,
            "tindakan_rows": new_tind_rows,
            "kaidah_kasus_icd10": kaidah10_ek,
            "kaidah_kasus_icd9": kaidah9_ek,
        }
        mr.extracted_metadata = raw_meta
        flag_modified(mr, "extracted_metadata")
        updated += 1

    return updated


def _finalize_upload_batch(
    db: Session,
    batch: UploadBatch,
    auto_validate: bool = True,
    run_ai: bool = True,
) -> dict:
    """Run post-import stages: AI coding, WHO validation, and document validation.

    Kept separate so an interrupted batch can resume from its last saved stage
    without re-importing the original file.
    """
    batch.progress = 82
    db.commit()
    set_live_batch_progress(
        batch.id,
        stage="preparing_ai",
        stage_label="Menyiapkan pemecahan diagnosa & Auto-Koding AI...",
        progress=82,
    )

    if run_ai and (batch.source_system == "rekam_medis" or batch.file_type == "pdf"):
        from app.services.ai_coder import (
            classify_ai_error,
            clear_ai_runtime_event,
            record_ai_runtime_event,
            run_ai_batch_coding,
            validate_upload_batch_with_who,
        )

        ai_ran = False
        if not settings.AI_API_KEY:
            alert_unconf = classify_ai_error("AI_API_KEY belum dikonfigurasi")
            mapping_meta = dict(batch.column_mapping or {})
            mapping_meta["ai_warning"] = f"{alert_unconf['title']}: {alert_unconf['message']}"
            mapping_meta["ai_alert"] = {
                **alert_unconf,
                "batch_id": batch.id,
                "filename": batch.filename,
            }
            batch.column_mapping = mapping_meta
            flag_modified(batch, "column_mapping")
            record_ai_runtime_event(
                batch.facility_id,
                status="error",
                alert=mapping_meta["ai_alert"],
                source="upload",
            )
        else:
            batch.progress = 85
            db.commit()
            set_live_batch_progress(
                batch.id,
                stage="ai_coding",
                stage_label="Menjalankan Auto-Koding AI...",
                progress=85,
            )

            def _on_ai_progress(done_c: int, tot_c: int, tot_t: int, label: str) -> None:
                pct = 85
                if tot_c > 0:
                    pct = 85 + min(4, int((done_c / tot_c) * 4))
                set_live_batch_progress(
                    batch.id,
                    stage="ai_coding",
                    stage_label=label,
                    progress=pct,
                    ai_chunks_done=done_c,
                    ai_chunks_total=tot_c,
                    ai_terms_total=tot_t,
                )

            ai_res = None
            last_ai_exc = None
            for ai_attempt in range(2):
                try:
                    ai_res = run_ai_batch_coding(
                        db,
                        facility_id=batch.facility_id,
                        upload_batch_id=batch.id,
                        overwrite_existing=True,
                        progress_callback=_on_ai_progress,
                    )
                    ai_ran = True
                    break
                except Exception as ai_exc:
                    last_ai_exc = ai_exc
                    db.rollback()
                    batch = db.query(UploadBatch).filter(UploadBatch.id == batch.id).first() or batch
                    if classify_ai_error(ai_exc).get("code") in {"quota_exceeded", "auth_invalid", "unconfigured"}:
                        break
                    set_live_batch_progress(
                        batch.id,
                        stage="ai_recovery",
                        stage_label="Mengulang koneksi Auto-Koding AI...",
                        progress=85,
                    )
            if ai_ran and ai_res is not None:
                # Verify if any non-konsul SEP in this upload batch still has uncoded/unsplit
                # diagnoses or uncoded non-rehab procedures (e.g. partial API glitch) and run
                # one targeted recovery pass — unless AI already failed with a hard quota/auth error.
                from app.services.ai_coder import _is_merged_or_unsplit_text
                from app.services.coding_helper import (
                    build_koding_entry,
                    is_numbering_noise_text,
                    is_rehab_context_text,
                    is_vital_signs_tindakan_text,
                )

                first_alert_code = str((ai_res.get("ai_alert") or {}).get("code") or "")
                is_fatal_ai_err = first_alert_code in {"quota_exceeded", "auth_invalid", "unconfigured"}

                def _find_missed_mr_ids() -> List[int]:
                    out_missed: List[int] = []
                    batch_mrs_check = (
                        db.query(MedicalRecordCheck)
                        .filter(
                            MedicalRecordCheck.facility_id == batch.facility_id,
                            MedicalRecordCheck.upload_batch_id == batch.id,
                        )
                        .all()
                    )
                    for mr_c in batch_mrs_check:
                        mr_meta_c = mr_c.extracted_metadata or {}
                        ko_c = mr_meta_c.get("koding_override") or {}
                        if ko_c.get("diagnosa_rows"):
                            drows_c = ko_c.get("diagnosa_rows") or []
                            trows_c = ko_c.get("tindakan_rows") or []
                            is_konsul_c = len(
                                {
                                    str(d.get("poli") or "").strip().lower()
                                    for d in drows_c
                                    if isinstance(d, dict) and str(d.get("poli") or "").strip() not in {"", "-"}
                                }
                            ) > 1 or bool((mr_meta_c.get("konsultasi_info") or {}).get("ada"))
                        else:
                            ent_c = build_koding_entry(mr_c, include_db_saran=False)
                            drows_c = ent_c.get("diagnosa_rows") or []
                            trows_c = ent_c.get("tindakan_rows") or []
                            is_konsul_c = bool(ent_c.get("is_konsul"))
                        has_missed_diag = any(
                            isinstance(d, dict)
                            and not is_numbering_noise_text(d.get("diagnosa"))
                            and (
                                not str(d.get("icd10") or "").strip()
                                or (
                                    d.get("sumber") != "ai"
                                    and _is_merged_or_unsplit_text(str(d.get("diagnosa") or ""), sistem="ICD10")
                                )
                            )
                            for d in drows_c
                        )
                        if has_missed_diag:
                            out_missed.append(mr_c.id)
                            continue
                        if is_konsul_c:
                            continue
                        is_rehab_c = is_rehab_context_text(
                            mr_meta_c.get("poli_pdf"),
                            *[d.get("poli") for d in drows_c if isinstance(d, dict)],
                        )
                        if not is_rehab_c:
                            has_missed_tind = any(
                                isinstance(t, dict)
                                and str(t.get("tindakan") or "").strip() not in {"", "-"}
                                and not str(t.get("icd9") or "").strip()
                                and not is_vital_signs_tindakan_text(str(t.get("tindakan") or ""))
                                and not is_rehab_context_text(t.get("poli"))
                                and "(rehab medik)" not in str(t.get("tindakan") or "").lower()
                                for t in trows_c
                            )
                            if has_missed_tind:
                                out_missed.append(mr_c.id)
                    return out_missed

                missed_ids = [] if is_fatal_ai_err else _find_missed_mr_ids()
                if missed_ids:
                    set_live_batch_progress(
                        batch.id,
                        stage="ai_recovery",
                        stage_label=f"Memulihkan {len(missed_ids)} SEP yang belum terkoding AI...",
                        progress=88,
                    )
                    try:
                        rec_res = run_ai_batch_coding(
                            db,
                            facility_id=batch.facility_id,
                            check_ids=missed_ids,
                            overwrite_existing=False,
                        )
                        ai_res["patients_updated"] = ai_res.get("patients_updated", 0) + rec_res.get("patients_updated", 0)
                        ai_res["icd10_filled"] = ai_res.get("icd10_filled", 0) + rec_res.get("icd10_filled", 0)
                        ai_res["icd9_filled"] = ai_res.get("icd9_filled", 0) + rec_res.get("icd9_filled", 0)
                        ai_res["tokens_used"] = ai_res.get("tokens_used", 0) + rec_res.get("tokens_used", 0)
                        still_missed = _find_missed_mr_ids()
                        rec_failed = max(int(rec_res.get("ai_failed_terms", 0) or 0), len(still_missed))
                        ai_res["ai_failed_terms"] = rec_failed
                        missed_seps = [
                            str(r.no_sep).strip()
                            for r in db.query(MedicalRecordCheck).filter(MedicalRecordCheck.id.in_(still_missed)).all()
                            if r.no_sep
                        ] if still_missed else []
                        rec_failed_seps = list(dict.fromkeys([*(rec_res.get("failed_seps") or []), *missed_seps]))
                        if rec_failed_seps:
                            ai_res["failed_seps"] = rec_failed_seps[:20]
                        if rec_res.get("ai_alert"):
                            ai_res["ai_alert"] = rec_res["ai_alert"]
                            if rec_failed_seps and not ai_res["ai_alert"].get("failed_seps"):
                                ai_res["ai_alert"]["failed_seps"] = rec_failed_seps[:20]
                        elif rec_failed == 0:
                            ai_res["ai_alert"] = None
                        elif not ai_res.get("ai_alert"):
                            ai_res["ai_alert"] = classify_ai_error(
                                f"{rec_failed} SEP masih belum mendapat kode AI lengkap",
                                failed_terms=rec_failed,
                            )
                            if rec_failed_seps:
                                ai_res["ai_alert"]["failed_seps"] = rec_failed_seps[:20]
                                sep_prev = ", ".join(rec_failed_seps[:8]) + (f" (+{len(rec_failed_seps) - 8} lainnya)" if len(rec_failed_seps) > 8 else "")
                                ai_res["ai_alert"]["message"] = f"{ai_res['ai_alert']['message']} No. SEP: {sep_prev}"
                    except Exception as rec_exc:
                        ai_res["ai_alert"] = classify_ai_error(rec_exc, failed_terms=len(missed_ids))
                        ai_res["ai_failed_terms"] = len(missed_ids)
                mapping_meta = dict(batch.column_mapping or {})
                mapping_meta["ai_koding_stats"] = {
                    "patients_updated": ai_res.get("patients_updated", 0),
                    "icd10_filled": ai_res.get("icd10_filled", 0),
                    "icd9_filled": ai_res.get("icd9_filled", 0),
                    "tokens_used": ai_res.get("tokens_used", 0),
                    "ai_failed_terms": ai_res.get("ai_failed_terms", 0),
                    "failed_seps": ai_res.get("failed_seps") or [],
                }
                if ai_res.get("ai_failed_terms", 0) > 0:
                    alert_part = ai_res.get("ai_alert") or classify_ai_error(
                        (ai_res.get("ai_warnings") or [""])[0],
                        failed_terms=ai_res.get("ai_failed_terms", 0),
                    )
                    if ai_res.get("failed_seps") and not alert_part.get("failed_seps"):
                        alert_part["failed_seps"] = ai_res["failed_seps"]
                    mapping_meta["ai_alert"] = {
                        **alert_part,
                        "batch_id": batch.id,
                        "filename": batch.filename,
                    }
                    mapping_meta["ai_warning"] = f"{alert_part['title']}: {alert_part['message']}"
                    record_ai_runtime_event(
                        batch.facility_id,
                        status=alert_part.get("severity", "warning"),
                        alert=mapping_meta["ai_alert"],
                        tokens_used=ai_res.get("tokens_used", 0),
                        source="upload",
                    )
                else:
                    mapping_meta.pop("ai_warning", None)
                    mapping_meta.pop("ai_alert", None)
                    clear_ai_runtime_event(batch.facility_id)
                batch.column_mapping = mapping_meta
                flag_modified(batch, "column_mapping")
            elif last_ai_exc is not None:
                alert_err = classify_ai_error(last_ai_exc)
                mapping_meta = dict(batch.column_mapping or {})
                mapping_meta["ai_warning"] = f"{alert_err['title']}: {alert_err['message']}"
                mapping_meta["ai_alert"] = {
                    **alert_err,
                    "batch_id": batch.id,
                    "filename": batch.filename,
                }
                batch.column_mapping = mapping_meta
                flag_modified(batch, "column_mapping")
                record_ai_runtime_event(
                    batch.facility_id,
                    status="error",
                    alert=mapping_meta["ai_alert"],
                    source="upload",
                )
        if not ai_ran:
            set_live_batch_progress(
                batch.id,
                stage="uji_kaidah",
                stage_label="Menjalankan pemecahan lokal & Uji Kaidah WHO...",
                progress=89,
            )
            validate_upload_batch_with_who(
                db,
                facility_id=batch.facility_id,
                upload_batch_id=batch.id,
            )
        else:
            # Ensure records skipped by AI (e.g., Konsul 2-poli SEPs, Rehab/already-coded SEPs)
            # still get full Uji Kaidah Kasus ICD-10+IM and ICD-9-CM validation immediately on upload.
            batch_records = (
                db.query(MedicalRecordCheck)
                .filter(
                    MedicalRecordCheck.facility_id == batch.facility_id,
                    MedicalRecordCheck.upload_batch_id == batch.id,
                )
                .all()
            )
            need_kaidah = []
            for mr_b in batch_records:
                ovr_b = (mr_b.extracted_metadata or {}).get("koding_override") or {}
                k10_ok = bool((ovr_b.get("kaidah_kasus_icd10") or {}).get("status_kasus"))
                drows_b = ovr_b.get("diagnosa_rows") or []
                d10_ok = bool(drows_b) and not any(
                    isinstance(d, dict)
                    and d.get("sumber") != "manual"
                    and str(d.get("diagnosa") or "").strip() not in {"", "-"}
                    and not str(d.get("icd10") or "").strip()
                    for d in drows_b
                )
                trows_b = ovr_b.get("tindakan_rows") or []
                has_t9 = any(
                    str(t.get("icd9") or "").strip()
                    for t in trows_b
                    if isinstance(t, dict)
                )
                k9_ok = (not has_t9) or bool(
                    (ovr_b.get("kaidah_kasus_icd9") or {}).get("status_kasus")
                )
                t9_val_ok = all(
                    t.get("icd9_valid_db") is not None
                    for t in trows_b
                    if isinstance(t, dict) and str(t.get("icd9") or "").strip()
                )
                if not (k10_ok and d10_ok and k9_ok and t9_val_ok):
                    need_kaidah.append(mr_b)
            if need_kaidah:
                set_live_batch_progress(
                    batch.id,
                    stage="uji_kaidah",
                    stage_label=f"Menjalankan Uji Kaidah WHO ({len(need_kaidah)} SEP)...",
                    progress=89,
                )
                validate_upload_batch_with_who(
                    db,
                    facility_id=batch.facility_id,
                    upload_batch_id=batch.id,
                    records_override=need_kaidah,
                )

    elif run_ai and batch.source_system == "laporan_tindakan":
        from app.services.ai_coder import (
            classify_ai_error,
            record_ai_runtime_event,
            run_ai_laporan_tindakan_icd9,
        )

        batch.progress = 85
        db.commit()
        set_live_batch_progress(
            batch.id,
            stage="ai_coding",
            stage_label="Menjalankan AI Lead Term → Kamus ICD-9 Laporan Tindakan...",
            progress=85,
        )

        def _on_lt_ai_progress(done_c: int, tot_c: int, tot_t: int, label: str) -> None:
            pct = 85 + min(4, int((done_c / max(tot_c, 1)) * 4))
            set_live_batch_progress(
                batch.id,
                stage="ai_coding",
                stage_label=label,
                progress=pct,
                ai_chunks_done=done_c,
                ai_chunks_total=tot_c,
                ai_terms_total=tot_t,
            )

        try:
            ai_lt_res = run_ai_laporan_tindakan_icd9(
                db,
                facility_id=batch.facility_id,
                upload_batch_id=batch.id,
                overwrite_existing=False,
                progress_callback=_on_lt_ai_progress,
            )
            cm_lt = dict(batch.column_mapping or {})
            cm_lt["ai_tindakan_stats"] = {
                "records_updated": ai_lt_res.get("records_updated", 0),
                "items_resolved": ai_lt_res.get("items_resolved", 0),
                "unique_terms_sent": ai_lt_res.get("unique_terms_sent", 0),
                "cache_hits": ai_lt_res.get("cache_hits", 0),
                "tokens_used": ai_lt_res.get("tokens_used", 0),
                "ai_failed_terms": ai_lt_res.get("ai_failed_terms", 0),
            }
            if ai_lt_res.get("ai_alert"):
                cm_lt["ai_alert"] = {
                    **ai_lt_res["ai_alert"],
                    "batch_id": batch.id,
                    "filename": batch.filename,
                }
                cm_lt["ai_warning"] = (
                    f"{ai_lt_res['ai_alert']['title']}: {ai_lt_res['ai_alert']['message']}"
                )
            batch.column_mapping = cm_lt
            flag_modified(batch, "column_mapping")
        except Exception as lt_ai_exc:
            db.rollback()
            batch = db.query(UploadBatch).filter(UploadBatch.id == batch.id).first() or batch
            alert_lt = classify_ai_error(lt_ai_exc)
            cm_lt = dict(batch.column_mapping or {})
            cm_lt["ai_warning"] = f"{alert_lt['title']}: {alert_lt['message']}"
            cm_lt["ai_alert"] = {
                **alert_lt,
                "batch_id": batch.id,
                "filename": batch.filename,
            }
            batch.column_mapping = cm_lt
            flag_modified(batch, "column_mapping")
            record_ai_runtime_event(
                batch.facility_id,
                status="error",
                alert=cm_lt["ai_alert"],
                source="laporan_tindakan",
            )

    batch.progress = 90
    db.commit()
    set_live_batch_progress(
        batch.id,
        stage="validating",
        stage_label="Menjalankan validasi klaim & kesesuaian dokumen...",
        progress=92,
    )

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
        elif batch.source_system == "laporan_tindakan":
            lt_months = {
                r.periode
                for r in db.query(LaporanTindakan.periode)
                .filter(LaporanTindakan.upload_batch_id == batch.id)
                .all()
                if (r.periode or "").strip()
            }
            for per in sorted(lt_months | {batch.periode}):
                run_all_validations(db, batch.facility_id, periode=per)
        else:
            run_all_validations(db, batch.facility_id, periode=batch.periode)
    else:
        rebuild_document_matches(db, batch.facility_id, periode=batch.periode)

    elapsed_sec = clear_live_batch_progress(batch.id)
    now_done = datetime.now(timezone.utc)
    if elapsed_sec is None and batch.created_at is not None:
        created_dt = (
            batch.created_at.replace(tzinfo=timezone.utc)
            if batch.created_at.tzinfo is None
            else batch.created_at
        )
        elapsed_sec = max(0, int(round((now_done - created_dt).total_seconds())))
    if elapsed_sec is not None:
        cm_final = dict(batch.column_mapping or {})
        cm_final["processing_duration_seconds"] = elapsed_sec
        batch.column_mapping = cm_final
        flag_modified(batch, "column_mapping")

    batch.status = "selesai"
    batch.progress = 100
    batch.completed_at = now_done
    db.commit()
    return {"status": "selesai", "batch_id": batch.id, "success_rows": batch.success_rows}


def _resume_upload_batch(batch_id: int, auto_validate: bool = True) -> None:
    """Resume one stale upload batch after a backend restart/crash."""
    from app.database import SessionLocal

    db = SessionLocal()
    try:
        batch = db.query(UploadBatch).filter(UploadBatch.id == batch_id).first()
        if not batch or batch.status not in {"antrean", "diproses"}:
            return
        progress = int(batch.progress or 0)
        try:
            if progress >= 82:
                # Imported rows are already committed at 82. Continue post-import
                # stages; AI cache hits make this cheap when AI had partly run.
                _finalize_upload_batch(
                    db,
                    batch,
                    auto_validate=auto_validate,
                    run_ai=progress < 90,
                )
            else:
                process_upload_batch(db, batch_id, auto_validate=auto_validate)
        except Exception as exc:
            db.rollback()
            batch = db.query(UploadBatch).filter(UploadBatch.id == batch_id).first()
            if batch:
                batch.status = "gagal"
                batch.progress = 100
                batch.error_report = [
                    {"row": 0, "raw": batch.filename, "reason": f"Resume gagal: {exc}"}
                ]
                db.commit()
    finally:
        db.close()


def resume_incomplete_upload_batches(older_than_seconds: int = 60) -> List[int]:
    """Restart batches left in antrean/diproses by a previous backend process."""
    import threading

    from app.database import SessionLocal

    cutoff = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(
        seconds=max(0, int(older_than_seconds or 0))
    )
    db = SessionLocal()
    try:
        rows = (
            db.query(UploadBatch.id)
            .filter(
                UploadBatch.status.in_(["antrean", "diproses"]),
                UploadBatch.created_at <= cutoff,
            )
            .all()
        )
        batch_ids = [r[0] for r in rows]
    finally:
        db.close()

    for batch_id in batch_ids:
        thread = threading.Thread(
            target=_resume_upload_batch,
            args=(batch_id, True),
            daemon=True,
            name=f"resume-upload-{batch_id}",
        )
        thread.start()
    return batch_ids


def process_upload_batch(
    db: Session,
    batch_id: int,
    custom_mapping: Optional[Dict[str, str]] = None,
    auto_validate: bool = True,
    excel_password: str = "",
    duplicate_action: str = "overwrite",
) -> dict:
    batch = db.query(UploadBatch).filter(UploadBatch.id == batch_id).first()
    if not batch:
        return {"error": "Batch tidak ditemukan"}

    try:
        batch.status = "diproses"
        batch.progress = 15
        db.commit()
        set_live_batch_progress(
            batch.id,
            stage="reading",
            stage_label="Membaca file unggahan...",
            progress=15,
        )

        raw_bytes = decrypt_file(Path(batch.encrypted_path))
        batch.progress = 35
        db.commit()
        set_live_batch_progress(
            batch.id,
            stage="parsing",
            stage_label="Mengekstrak & memisahkan data file...",
            progress=35,
        )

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
                _sync_koding_from_eklaim(db, batch.facility_id, claims)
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

        elif batch.source_system == "laporan_tindakan" or (
            batch.file_type in {"excel", "csv"}
            and batch.source_system != "vclaim"
            and is_laporan_tindakan_excel(raw_bytes, batch.filename, password=excel_password)
        ):
            batch.source_system = "laporan_tindakan"
            icd9_refs = get_cached_icd_refs(db, batch.facility_id, "ICD9")
            records, errors, lt_stats = parse_laporan_tindakan_excel(
                raw_bytes,
                batch.filename,
                password=excel_password,
                icd9_refs=icd9_refs,
            )
            batch.progress = 75
            batch.column_mapping = lt_stats
            db.commit()

            if records:
                db.query(LaporanTindakan).filter(
                    LaporanTindakan.upload_batch_id == batch.id
                ).delete(synchronize_session=False)
                _delete_existing_by_seps(
                    db,
                    LaporanTindakan,
                    batch.facility_id,
                    [r["no_sep"] for r in records],
                )
                for r in records:
                    eff_per = (
                        r["tgl_masuk"][:7]
                        if len((r.get("tgl_masuk") or "").strip()) >= 7
                        else batch.periode
                    )
                    db.add(
                        LaporanTindakan(
                            facility_id=batch.facility_id,
                            upload_batch_id=batch.id,
                            periode=eff_per,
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

        elif batch.source_system == "sitb" or (
            batch.file_type in {"excel", "csv"}
            and batch.source_system != "vclaim"
            and is_sitb_excel(raw_bytes, batch.filename, password=excel_password)
        ):
            batch.source_system = "sitb"
            sitb_rows, errors = parse_sitb_excel(
                raw_bytes,
                batch.filename,
                password=excel_password,
            )
            batch.progress = 70
            db.commit()

            if sitb_rows:
                db.query(SitbRecord).filter(
                    SitbRecord.upload_batch_id == batch.id
                ).delete(synchronize_session=False)
                for sr in sitb_rows:
                    db.add(
                        SitbRecord(
                            facility_id=batch.facility_id,
                            upload_batch_id=batch.id,
                            periode=batch.periode,
                            **sr,
                        )
                    )
                db.flush()
                from app.services.ai_coder import sync_sitb_to_medical_records

                matched_count = sync_sitb_to_medical_records(db, batch.facility_id)
                batch.column_mapping = {
                    **(batch.column_mapping or {}),
                    "sitb_stats": {
                        "rows_imported": len(sitb_rows),
                        "matched_seps": matched_count,
                    },
                }
                flag_modified(batch, "column_mapping")

            batch.total_rows = len(sitb_rows) + len(errors)
            batch.success_rows = len(sitb_rows)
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
                incoming_seps = [v["no_sep"] for v in visits if v.get("no_sep")]
                existing_by_sep: Dict[str, VclaimVisit] = {}
                for i in range(0, len(incoming_seps), 500):
                    chunk = incoming_seps[i : i + 500]
                    for row_old in (
                        db.query(VclaimVisit)
                        .filter(
                            VclaimVisit.facility_id == batch.facility_id,
                            VclaimVisit.no_sep.in_(chunk),
                        )
                        .all()
                    ):
                        existing_by_sep[row_old.no_sep] = row_old
                        db.expunge(row_old)

                merged_visits: List[Dict[str, Any]] = []
                skipped_duplicates = 0
                skip_existing = (duplicate_action or "").strip().lower() == "skip"
                for v in visits:
                    old = existing_by_sep.get(v["no_sep"])
                    if old is None:
                        merged_visits.append(v)
                        continue
                    if skip_existing:
                        # User chose to keep existing SEP rows (and their koding link)
                        skipped_duplicates += 1
                        continue
                    old_raw = old.raw_data if isinstance(old.raw_data, dict) else {}
                    new_raw = v.get("raw_data") if isinstance(v.get("raw_data"), dict) else {}
                    old_sumber = str(old_raw.get("_sumber_import") or "")
                    new_sumber = str(new_raw.get("_sumber_import") or "")
                    old_from_vclaim = bool(old_raw.get("_from_vclaim")) or (
                        old_sumber != "simgos" and "NOSEP" in old_raw
                    )
                    new_from_vclaim = bool(new_raw.get("_from_vclaim"))
                    old_was_simgos = old_sumber in {"simgos", "simgos+vclaim"}
                    new_is_simgos = new_sumber == "simgos"

                    mv = dict(v)
                    if not new_is_simgos and old_was_simgos:
                        # Native V-Claim uploaded after SIMGOS: keep unmasked SIMGOS fields
                        # and mark SEP as matched with V-Claim (_from_vclaim = True).
                        for fld in ("nama_pasien", "no_kartu"):
                            nv = (mv.get(fld) or "").strip()
                            ov = (getattr(old, fld, "") or "").strip()
                            if (not nv or "*" in nv) and ov and "*" not in ov:
                                mv[fld] = ov
                        for fld in (
                            "no_rm",
                            "poli_tujuan",
                            "dpjp",
                            "tgl_sep",
                            "tgl_pulang",
                            "jenis_pelayanan",
                            "kelas_rawat",
                            "diagnosa_awal",
                            "faskes_perujuk",
                            "status_pulang",
                            "tgl_meninggal",
                            "pcare_kode_faskes",
                            "pcare_diagnosa",
                        ):
                            if not (mv.get(fld) or "").strip() and (getattr(old, fld, "") or "").strip():
                                mv[fld] = getattr(old, fld)
                        for fld in ("biaya_diajukan", "biaya_disetujui"):
                            if float(mv.get(fld) or 0.0) <= 0.0 and float(getattr(old, fld, 0.0) or 0.0) > 0.0:
                                mv[fld] = float(getattr(old, fld))
                        mv["raw_data"] = {
                            **old_raw,
                            **new_raw,
                            "_sumber_import": "simgos+vclaim",
                            "_from_vclaim": True,
                        }
                    elif new_is_simgos and old_from_vclaim:
                        # SIMGOS uploaded after native V-Claim: use rich SIMGOS data while
                        # preserving the V-Claim terkirim marker and any extra V-Claim fields.
                        for fld in (
                            "status_pulang",
                            "tgl_meninggal",
                            "faskes_perujuk",
                            "kelas_rawat",
                            "pcare_kode_faskes",
                            "pcare_diagnosa",
                        ):
                            if not (mv.get(fld) or "").strip() and (getattr(old, fld, "") or "").strip():
                                mv[fld] = getattr(old, fld)
                        mv["raw_data"] = {
                            **old_raw,
                            **new_raw,
                            "_sumber_import": "simgos+vclaim",
                            "_from_vclaim": True,
                        }
                    elif old_from_vclaim and not new_from_vclaim:
                        mv["raw_data"] = {
                            **new_raw,
                            "_sumber_import": "simgos+vclaim" if new_is_simgos else (new_sumber or "vclaim"),
                            "_from_vclaim": True,
                        }
                    merged_visits.append(mv)

                _delete_rows_safely(
                    db,
                    VclaimVisit,
                    db.query(VclaimVisit).filter(VclaimVisit.upload_batch_id == batch.id),
                )
                _delete_existing_by_seps(
                    db,
                    VclaimVisit,
                    batch.facility_id,
                    [v["no_sep"] for v in merged_visits],
                )
                for v in merged_visits:
                    db.add(
                        VclaimVisit(
                            facility_id=batch.facility_id,
                            upload_batch_id=batch.id,
                            periode=batch.periode,
                            **v,
                        )
                    )
            batch.total_rows = len(visits) + dup_in_file + len(errors)
            batch.success_rows = len(merged_visits) if visits else 0
            batch.error_rows = len(errors)
            batch.error_report = errors
            if skipped_duplicates:
                batch.column_mapping = {
                    **(batch.column_mapping or {}),
                    "skipped_duplicates": skipped_duplicates,
                }
                flag_modified(batch, "column_mapping")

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

        return _finalize_upload_batch(db, batch, auto_validate=auto_validate)

    except Exception as exc:
        clear_live_batch_progress(batch_id)
        db.rollback()
        batch = db.query(UploadBatch).filter(UploadBatch.id == batch_id).first()
        if batch:
            batch.status = "gagal"
            batch.progress = 100
            batch.error_report = [{"row": 0, "raw": batch.filename, "reason": str(exc)}]
            db.commit()
        return {"status": "gagal", "error": str(exc)}
