from datetime import datetime, timezone
import io
import re
from typing import Any, Dict, List, Optional, Tuple
import pandas as pd
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, Response, UploadFile
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from pydantic import BaseModel
from sqlalchemy import String, cast, func, or_
from sqlalchemy.orm import Session, defer
from sqlalchemy.orm.attributes import flag_modified

from app.config import settings
from app.database import get_db
from app.models import AiCodingCache, IcdReference, MedicalRecordCheck, User, ValidationRule
from app.security import get_current_user, require_roles, sanitize_excel_rows, sanitize_filename
from app.services.ai_coder import run_ai_batch_coding
from app.services.audit_service import log_audit
from app.services.coding_helper import (
    build_koding_entry,
    filter_mr_by_date_range,
    normalize_clinical_diagnosis_text,
    resolve_mr_dates,
    suggest_icd10_for_text,
)
from app.services.icd_dictionary import (
    get_cached_icd_refs,
    invalidate_icd_cache,
    parse_icd_dictionary_file,
    save_icd_references,
)
from app.services.icd10 import (
    get_icd10_service,
    get_who_icd10_summary,
    sync_who_icd10_to_reference,
)
from app.services.icd9 import (
    get_icd9_db_summary,
    get_icd9_service,
    sync_icd9_to_reference,
)

router = APIRouter(prefix="/koding", tags=["Fitur Koding"])


class KodingUpdateIn(BaseModel):
    diagnosa_rows: List[Dict[str, Any]] = []
    tindakan_rows: List[Dict[str, Any]] = []


class AiBatchCodingIn(BaseModel):
    periode: Optional[str] = None
    tanggal_awal: Optional[str] = None
    tanggal_akhir: Optional[str] = None
    check_id: Optional[int] = None
    check_ids: Optional[List[int]] = None
    overwrite_existing: bool = False
    target_system: str = "ALL"  # ALL, ICD10, ICD9


class AiConfigIn(BaseModel):
    api_key: Optional[str] = None
    base_url: Optional[str] = None
    model: Optional[str] = None


def _mask_api_key(key: str) -> str:
    k = (key or "").strip()
    if not k:
        return ""
    if len(k) <= 6:
        return "••••"
    return f"{k[:3]}••••{k[-4:]}"


def _persist_env_updates(updates: Dict[str, str]) -> None:
    from app.config import BASE_DIR

    env_path = BASE_DIR / ".env"
    lines: List[str] = []
    if env_path.exists():
        lines = env_path.read_text(encoding="utf-8").splitlines()

    remaining = dict(updates)
    out_lines: List[str] = []
    for ln in lines:
        stripped = ln.strip()
        matched_k = None
        if stripped and not stripped.startswith("#") and "=" in stripped:
            k = stripped.split("=", 1)[0].strip()
            if k in remaining:
                matched_k = k
        if matched_k:
            clean_val = re.sub(r"[\r\n]+", "", remaining.pop(matched_k))
            out_lines.append(f"{matched_k}={clean_val}")
        else:
            out_lines.append(ln)

    for k, v in remaining.items():
        clean_val = re.sub(r"[\r\n]+", "", v)
        out_lines.append(f"{k}={clean_val}")

    env_path.write_text("\n".join(out_lines) + "\n", encoding="utf-8")


class KodingExportIn(BaseModel):
    periode: Optional[str] = None
    tanggal_awal: Optional[str] = None
    tanggal_akhir: Optional[str] = None
    search: Optional[str] = None
    check_ids: Optional[List[int]] = None
    only_unexported: bool = False


class WhoSuggestIn(BaseModel):
    text: str
    context_codes: List[str] = []


class WhoValidateItemIn(BaseModel):
    diagnosis_text: str = ""
    code: str = ""


class WhoValidateCaseIn(BaseModel):
    items: List[WhoValidateItemIn] = []


class WhoSyncIn(BaseModel):
    replace_existing: bool = False


def _dictionary_stats(db: Session, facility_id: int) -> Dict[str, Any]:
    total_icd10 = (
        db.query(func.count(IcdReference.id))
        .filter(IcdReference.facility_id == facility_id, IcdReference.sistem == "ICD10")
        .scalar()
        or 0
    )
    total_icd9 = (
        db.query(func.count(IcdReference.id))
        .filter(IcdReference.facility_id == facility_id, IcdReference.sistem == "ICD9")
        .scalar()
        or 0
    )
    total_icd10_im = (
        db.query(func.count(IcdReference.id))
        .filter(
            IcdReference.facility_id == facility_id,
            IcdReference.sistem == "ICD10",
            IcdReference.is_im == True,
        )
        .scalar()
        or 0
    )
    total_icd9_im = (
        db.query(func.count(IcdReference.id))
        .filter(
            IcdReference.facility_id == facility_id,
            IcdReference.sistem == "ICD9",
            IcdReference.is_im == True,
        )
        .scalar()
        or 0
    )
    sources = [
        r[0]
        for r in db.query(IcdReference.sumber_file)
        .filter(IcdReference.facility_id == facility_id, IcdReference.sumber_file != "")
        .distinct()
        .limit(10)
        .all()
    ]
    return {
        "total_icd10": total_icd10,
        "total_icd9": total_icd9,
        "total_icd10_im": total_icd10_im,
        "total_icd9_im": total_icd9_im,
        "total_im": total_icd10_im + total_icd9_im,
        "sources": sources,
    }


@router.get("/ai-status")
def get_ai_coding_status(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    cache_count = (
        db.query(func.count(AiCodingCache.id))
        .filter(AiCodingCache.facility_id == current_user.facility_id)
        .scalar()
        or 0
    )
    return {
        "configured": bool(settings.AI_API_KEY),
        "model": settings.AI_MODEL,
        "base_url": settings.AI_BASE_URL,
        "key_hint": _mask_api_key(settings.AI_API_KEY),
        "cache_count": cache_count,
    }


@router.post("/ai-config")
def update_ai_coding_config(
    payload: AiConfigIn,
    request: Request,
    current_user: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
):
    updates: Dict[str, str] = {}
    if payload.base_url is not None and payload.base_url.strip():
        bu = payload.base_url.strip()
        if not (
            bu.startswith("https://")
            or bu.startswith("http://localhost")
            or bu.startswith("http://127.0.0.1")
        ):
            raise HTTPException(
                status_code=400,
                detail="Base URL AI harus menggunakan HTTPS (atau localhost untuk pengujian lokal).",
            )
        settings.AI_BASE_URL = bu
        updates["AI_BASE_URL"] = bu

    if payload.model is not None and payload.model.strip():
        mdl = re.sub(r"[\r\n\s]+", "", payload.model.strip())[:100]
        settings.AI_MODEL = mdl
        updates["AI_MODEL"] = mdl

    if payload.api_key is not None:
        key_clean = re.sub(r"[\r\n]+", "", payload.api_key.strip())
        if key_clean:
            settings.AI_API_KEY = key_clean
            updates["AI_API_KEY"] = key_clean

    if not settings.AI_API_KEY:
        raise HTTPException(status_code=400, detail="API Key AI wajib diisi agar fitur AI aktif.")

    if updates:
        _persist_env_updates(updates)

    log_audit(
        db,
        facility_id=current_user.facility_id,
        action="UPDATE_AI_CONFIG",
        resource_type="ai_config",
        resource_id=settings.AI_MODEL,
        detail=f"Memperbarui konfigurasi AI Koding (model={settings.AI_MODEL})",
        user_id=current_user.id,
        username=current_user.username,
        ip_address=request.client.host if request.client else "",
    )
    cache_count = (
        db.query(func.count(AiCodingCache.id))
        .filter(AiCodingCache.facility_id == current_user.facility_id)
        .scalar()
        or 0
    )
    return {
        "configured": bool(settings.AI_API_KEY),
        "model": settings.AI_MODEL,
        "base_url": settings.AI_BASE_URL,
        "key_hint": _mask_api_key(settings.AI_API_KEY),
        "cache_count": cache_count,
    }


@router.post("/ai-batch")
def run_collective_ai_coding(
    payload: AiBatchCodingIn,
    request: Request,
    current_user: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
):
    try:
        res = run_ai_batch_coding(
            db,
            facility_id=current_user.facility_id,
            periode=payload.periode,
            tanggal_awal=payload.tanggal_awal,
            tanggal_akhir=payload.tanggal_akhir,
            check_id=payload.check_id,
            check_ids=payload.check_ids,
            overwrite_existing=payload.overwrite_existing,
            target_system=payload.target_system,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Gagal menghubungi layanan AI: {exc}") from exc

    sys_lbl = (payload.target_system or "ALL").strip().upper()
    log_audit(
        db,
        facility_id=current_user.facility_id,
        action="AI_BATCH_CODING",
        resource_type="medical_record_check",
        resource_id=str(payload.check_id or payload.periode or "semua"),
        detail=(
            f"Auto-Koding AI [{sys_lbl}] ({settings.AI_MODEL}): {res['patients_updated']}/{res['patients_scanned']} pasien, "
            f"ICD-10 +{res['icd10_filled']}, ICD-9 +{res['icd9_filled']}, token={res['tokens_used']}"
        ),
        user_id=current_user.id,
        username=current_user.username,
        ip_address=request.client.host if request.client else "",
    )
    return res


@router.post("/validate-kaidah-batch")
def run_kaidah_validation_batch(
    payload: AiBatchCodingIn,
    request: Request,
    current_user: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
):
    """Run Uji Kaidah Kasus (ICD-10 + IM & ICD-9-CM) across matching MedicalRecordCheck records without AI calls."""
    from app.services.ai_coder import _normalize_periode_filter, validate_upload_batch_with_who

    q = db.query(MedicalRecordCheck).filter(
        MedicalRecordCheck.facility_id == current_user.facility_id
    )
    if payload.check_id is not None:
        q = q.filter(MedicalRecordCheck.id == payload.check_id)
    elif payload.check_ids:
        q = q.filter(MedicalRecordCheck.id.in_(payload.check_ids))
    elif payload.periode and not (payload.tanggal_awal or payload.tanggal_akhir):
        q = q.filter(MedicalRecordCheck.periode == _normalize_periode_filter(payload.periode))

    records = q.order_by(MedicalRecordCheck.id.desc()).limit(5000).all()
    if (
        (payload.tanggal_awal or payload.tanggal_akhir)
        and payload.check_id is None
        and not payload.check_ids
    ):
        date_map = resolve_mr_dates(db, current_user.facility_id, records)
        records = filter_mr_by_date_range(records, date_map, payload.tanggal_awal, payload.tanggal_akhir)

    updated = validate_upload_batch_with_who(
        db,
        facility_id=current_user.facility_id,
        upload_batch_id=None,
        records_override=records,
    )

    icd10_valid = 0
    icd10_review = 0
    icd10_im_rows = 0
    icd9_valid = 0
    icd9_review = 0
    for mr in records:
        ovr = (mr.extracted_metadata or {}).get("koding_override") or {}
        k10 = ovr.get("kaidah_kasus_icd10") or {}
        if k10.get("status_kasus") == "VALID":
            icd10_valid += 1
        elif k10.get("status_kasus"):
            icd10_review += 1
        for dr in ovr.get("diagnosa_rows") or []:
            if isinstance(dr, dict) and dr.get("icd10_db_is_im"):
                icd10_im_rows += 1
        k9 = ovr.get("kaidah_kasus_icd9") or {}
        if k9.get("status_kasus") == "VALID":
            icd9_valid += 1
        elif k9.get("status_kasus"):
            icd9_review += 1

    log_audit(
        db,
        facility_id=current_user.facility_id,
        action="VALIDATE_KAIDAH_BATCH",
        resource_type="medical_record_check",
        resource_id=str(payload.check_id or payload.periode or "semua"),
        detail=(
            f"Uji Kaidah Massal (ICD-10+IM & ICD-9): {updated}/{len(records)} SEP, "
            f"ICD-10 VALID={icd10_valid} (IM={icd10_im_rows}), ICD-9 VALID={icd9_valid}"
        ),
        user_id=current_user.id,
        username=current_user.username,
        ip_address=request.client.host if request.client else "",
    )
    return {
        "patients_scanned": len(records),
        "patients_updated": updated,
        "icd10_valid": icd10_valid,
        "icd10_review": icd10_review,
        "icd10_im_rows": icd10_im_rows,
        "icd9_valid": icd9_valid,
        "icd9_review": icd9_review,
    }


@router.get("/icd-dictionary/stats")
def get_icd_dictionary_stats(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return _dictionary_stats(db, current_user.facility_id)


@router.get("/icd-dictionary/search")
def search_icd_dictionary(
    q: str = "",
    sistem: str = "ALL",
    limit: int = Query(30, le=100),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    query = db.query(IcdReference).filter(IcdReference.facility_id == current_user.facility_id)
    sys_u = (sistem or "ALL").strip().upper()
    if sys_u in {"ICD10", "ICD9"}:
        query = query.filter(IcdReference.sistem == sys_u)
    term = (q or "").strip()
    if term:
        like = f"%{term}%"
        query = query.filter(
            or_(
                IcdReference.kode.ilike(like),
                IcdReference.deskripsi.ilike(like),
            )
        )
    rows = query.order_by(IcdReference.is_im.desc(), IcdReference.kode.asc()).limit(limit).all()
    items = [
        {
            "id": r.id,
            "sistem": r.sistem,
            "kode": r.kode,
            "deskripsi": r.deskripsi,
            "is_im": bool(r.is_im),
            "sumber_file": r.sumber_file,
        }
        for r in rows
    ]
    if sys_u in {"ALL", "ICD10"} and term and len(items) < limit:
        seen_k = {it["kode"].upper() for it in items if it["sistem"] == "ICD10"}
        norm_term = normalize_clinical_diagnosis_text(term)
        search_terms = [term]
        if norm_term and norm_term.lower() != term.lower():
            search_terms.append(norm_term)
        # Only fall back to abbreviation-to-code mapping when raw literal query has no direct IcdReference match
        if not items:
            try:
                for sh in suggest_icd10_for_text(term, use_ref_fallback=False):
                    sk = str(sh.get("kode") or "").strip().upper()
                    if sk and sk not in seen_k:
                        base_s = sk.split()[0].rstrip("†+*")
                        vol1_det = get_icd10_service().lookup_code(base_s)
                        is_im_s = bool((vol1_det or {}).get("is_im") or sh.get("is_im"))
                        seen_k.add(sk)
                        items.append({
                            "id": 0,
                            "sistem": "ICD10",
                            "kode": sk,
                            "deskripsi": (vol1_det or {}).get("judul") or sh.get("deskripsi") or "",
                            "is_im": is_im_s,
                            "sumber_file": "ICD 10 2010 IM.pdf" if is_im_s else "WHO ICD-10 (Normalisasi)",
                        })
            except Exception:
                pass
        try:
            for st in search_terms:
                vol1_hits = get_icd10_service().repo.search_vol1(st, limit=limit)
                for vh in vol1_hits:
                    if not vh.get("is_im"):
                        continue
                    vk = str(vh.get("kode") or "").strip().upper()
                    if vk and vk not in seen_k:
                        seen_k.add(vk)
                        items.insert(0 if vk.startswith(term.upper()) else len(items), {
                            "id": 0,
                            "sistem": "ICD10",
                            "kode": vk,
                            "deskripsi": str(vh.get("judul") or "").strip(),
                            "is_im": True,
                            "sumber_file": "ICD 10 2010 IM.pdf",
                        })
                    if len(items) >= limit:
                        break
        except Exception:
            pass
    return {"items": items[:limit]}


@router.post("/icd-dictionary/import")
async def import_icd_dictionary(
    request: Request,
    file: UploadFile = File(...),
    sistem: str = Form("AUTO"),
    replace_existing: bool = Form(False),
    current_user: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
):
    filename = file.filename or "kamus_icd.pdf"
    raw_bytes = await file.read()
    if not raw_bytes:
        raise HTTPException(status_code=400, detail="File kamus ICD kosong.")
    max_bytes = settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024
    if len(raw_bytes) > max_bytes:
        raise HTTPException(
            status_code=400,
            detail=f"Ukuran file melebihi batas maksimal {settings.MAX_UPLOAD_SIZE_MB} MB.",
        )

    try:
        entries = parse_icd_dictionary_file(raw_bytes, filename, sistem=sistem)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Gagal membaca file kamus ICD: {exc}") from exc

    if not entries:
        raise HTTPException(
            status_code=400,
            detail="Tidak ada pasangan kode & deskripsi ICD-10 / ICD-9 yang terdeteksi dari file ini.",
        )

    res = save_icd_references(
        db,
        facility_id=current_user.facility_id,
        entries=entries,
        filename=filename,
        replace_existing=replace_existing,
        forced_sistem=sistem,
    )
    stats = _dictionary_stats(db, current_user.facility_id)

    log_audit(
        db,
        facility_id=current_user.facility_id,
        action="IMPORT_ICD_DICTIONARY",
        resource_type="icd_reference",
        resource_id=filename[:64],
        detail=f"Impor kamus ICD dari {filename}: {res['imported']} kode (ICD-10: {res['icd10']}, ICD-9: {res['icd9']})",
        user_id=current_user.id,
        username=current_user.username,
        ip_address=request.client.host if request.client else "",
    )
    return {
        **res,
        "stats": stats,
        "sample": entries[:8],
    }


@router.delete("/icd-dictionary")
def clear_icd_dictionary(
    request: Request,
    sistem: Optional[str] = None,
    current_user: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
):
    q = db.query(IcdReference).filter(IcdReference.facility_id == current_user.facility_id)
    if sistem and sistem.upper() in {"ICD10", "ICD9"}:
        q = q.filter(IcdReference.sistem == sistem.upper())
    deleted = q.delete(synchronize_session=False)
    db.commit()
    invalidate_icd_cache(current_user.facility_id)
    log_audit(
        db,
        facility_id=current_user.facility_id,
        action="CLEAR_ICD_DICTIONARY",
        resource_type="icd_reference",
        resource_id=sistem or "ALL",
        detail=f"Menghapus {deleted} entri kamus ICD ({sistem or 'semua'})",
        user_id=current_user.id,
        username=current_user.username,
        ip_address=request.client.host if request.client else "",
    )
    return {"deleted": deleted, "stats": _dictionary_stats(db, current_user.facility_id)}


@router.get("/icd10-who/meta")
def get_who_icd10_meta(
    current_user: User = Depends(get_current_user),
):
    return get_who_icd10_summary()


@router.get("/icd10-who/lookup")
def lookup_who_icd10_code(
    code: str = Query(..., min_length=1),
    current_user: User = Depends(get_current_user),
):
    clean = (code or "").strip()
    if not clean:
        raise HTTPException(status_code=400, detail="Parameter 'code' wajib diisi.")
    detail = get_icd10_service().lookup_code(clean)
    if not detail:
        raise HTTPException(
            status_code=404,
            detail=f"Kode '{clean}' tidak ditemukan di kamus ICD-10 Volume 1.",
        )
    return detail


@router.get("/icd10-who/search")
def search_who_icd10_dictionary(
    q: str = "",
    current_user: User = Depends(get_current_user),
):
    term = (q or "").strip()
    if not term:
        return {"vol1": [], "vol3": []}
    return get_icd10_service().search_dictionary(term)


@router.post("/icd10-who/suggest")
def suggest_who_icd10_code(
    payload: WhoSuggestIn,
    current_user: User = Depends(get_current_user),
):
    text = (payload.text or "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="Teks diagnosa tidak boleh kosong.")
    return get_icd10_service().suggest_code(text, context_codes=payload.context_codes)


@router.post("/icd10-who/validate-case")
def validate_who_icd10_case(
    payload: WhoValidateCaseIn,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    cleaned = [
        {
            "diagnosis_text": (it.diagnosis_text or "").strip(),
            "code": (it.code or "").strip(),
        }
        for it in (payload.items or [])
        if (it.diagnosis_text or "").strip() or (it.code or "").strip()
    ]
    if not cleaned:
        raise HTTPException(
            status_code=400,
            detail="Minimal satu baris diagnosa atau kode harus diisi.",
        )
    kk005 = (
        db.query(ValidationRule)
        .filter(
            ValidationRule.facility_id == current_user.facility_id,
            ValidationRule.kode_aturan == "KK-005",
        )
        .first()
    )
    ba_enabled = bool(kk005.is_active) if kk005 is not None else True
    return get_icd10_service().suggest_batch(cleaned, enable_ba_rules=ba_enabled)


@router.post("/icd10-who/sync-to-reference")
def sync_who_icd10_reference_table(
    payload: WhoSyncIn,
    request: Request,
    current_user: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
):
    res = sync_who_icd10_to_reference(
        db,
        facility_id=current_user.facility_id,
        replace_existing=payload.replace_existing,
    )
    stats = _dictionary_stats(db, current_user.facility_id)
    log_audit(
        db,
        facility_id=current_user.facility_id,
        action="SYNC_WHO_ICD10_DICTIONARY",
        resource_type="icd_reference",
        resource_id="ICD-10-2010-WHO",
        detail=f"Sinkronisasi kamus WHO ICD-10 2010: {res['imported']} kode disinkronkan ke referensi DB",
        user_id=current_user.id,
        username=current_user.username,
        ip_address=request.client.host if request.client else "",
    )
    return {
        **res,
        "stats": stats,
    }


@router.get("/icd9/meta")
def get_icd9_db_meta(
    current_user: User = Depends(get_current_user),
):
    return get_icd9_db_summary()


@router.get("/icd9/lookup")
def lookup_icd9_db_code(
    code: str = Query(..., min_length=1),
    current_user: User = Depends(get_current_user),
):
    clean = (code or "").strip()
    if not clean:
        raise HTTPException(status_code=400, detail="Parameter 'code' wajib diisi.")
    detail = get_icd9_service().lookup_code(clean)
    if not detail:
        raise HTTPException(
            status_code=404,
            detail=f"Kode ICD-9-CM '{clean}' tidak ditemukan di kamus ICD-9-CM aktif.",
        )
    return detail


@router.get("/icd9/search")
def search_icd9_db_dictionary(
    q: str = "",
    current_user: User = Depends(get_current_user),
):
    term = (q or "").strip()
    if not term:
        return {"tabular": [], "index": []}
    return get_icd9_service().search_dictionary(term)


@router.post("/icd9/suggest")
def suggest_icd9_db_code(
    payload: WhoSuggestIn,
    current_user: User = Depends(get_current_user),
):
    text = (payload.text or "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="Teks tindakan tidak boleh kosong.")
    return get_icd9_service().suggest_code(text)


@router.post("/icd9/validate-case")
def validate_icd9_db_case(
    payload: WhoSuggestIn,
    current_user: User = Depends(get_current_user),
):
    codes = list(payload.context_codes or [])
    if payload.text and payload.text.strip():
        codes.extend([c.strip() for c in re.split(r"[,;\s]+", payload.text.strip()) if c.strip()])
    return get_icd9_service().validate_case(codes)


@router.post("/icd9/sync-to-reference")
def sync_icd9_db_reference_table(
    payload: WhoSyncIn,
    request: Request,
    current_user: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
):
    res = sync_icd9_to_reference(
        db,
        facility_id=current_user.facility_id,
        replace_existing=payload.replace_existing,
    )
    stats = _dictionary_stats(db, current_user.facility_id)
    log_audit(
        db,
        facility_id=current_user.facility_id,
        action="SYNC_ICD9_DICTIONARY",
        resource_type="icd_reference",
        resource_id="ICD-9-CM-PDF",
        detail=f"Sinkronisasi kamus ICD-9-CM PDF: {res['imported']} kode disinkronkan ke referensi DB",
        user_id=current_user.id,
        username=current_user.username,
        ip_address=request.client.host if request.client else "",
    )
    return {
        **res,
        "stats": stats,
    }


def _normalize_koding_periode(periode: str) -> str:
    p = periode.strip()
    if re.fullmatch(r"\d{2}-\d{2}-\d{4}", p):
        _, mm, yyyy = p.split("-")
        return f"{yyyy}-{mm}"
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", p):
        return p[:7]
    return p


def _query_koding_base(
    db: Session,
    facility_id: int,
    periode: Optional[str] = None,
    search: Optional[str] = None,
):
    q = db.query(MedicalRecordCheck).filter(
        MedicalRecordCheck.facility_id == facility_id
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
        q = q.filter(MedicalRecordCheck.periode == _normalize_koding_periode(periode))
    return q


def _matches_koding_search(entry: Dict[str, Any], query: str) -> bool:
    q = query.strip().lower()
    if not q:
        return True
    if q in (entry.get("no_sep") or "").lower():
        return True
    if any(q in (p or "").lower() for p in entry.get("poliklinik") or []):
        return True
    if any(
        q in (d.get("diagnosa") or "").lower() or q in (d.get("icd10") or "").lower()
        for d in entry.get("diagnosa_rows") or []
    ):
        return True
    return any(
        q in (t.get("tindakan") or "").lower() or q in (t.get("icd9") or "").lower()
        for t in entry.get("tindakan_rows") or []
    )


def _normalize_poli_key(val: str) -> str:
    low = re.sub(r"\s+", " ", (val or "").strip().lower())
    return re.sub(r"^(?:poli(?:klinik)?|instalasi)\s+", "", low).strip()


def _split_semicolon_items(val: Any) -> List[str]:
    s = str(val or "").strip()
    if not s:
        return []
    return [p.strip() for p in re.split(r"\s*;\s*", s) if p.strip() and p.strip() not in {"-", "--"}]


def _split_code_items(val: Any) -> List[str]:
    s = str(val or "").strip()
    if not s:
        return []
    return [p.strip() for p in re.split(r"\s*[,;]\s*", s) if p.strip() and p.strip() not in {"-", "--"}]


def _aligned_diag_pairs(diag_rows: List[Dict[str, Any]]) -> tuple[List[str], List[str]]:
    """Flatten diagnoses + ICD-10 codes into ordered lists, kept 1:1 where the source is aligned."""
    labels: List[str] = []
    codes: List[str] = []
    seen_labels = set()
    seen_codes = set()

    def _add(target: List[str], seen: set, value: str) -> None:
        clean = value.strip()
        key = re.sub(r"\s+", " ", clean.lower())
        if not key or key in seen:
            return
        seen.add(key)
        target.append(clean)

    for d in diag_rows:
        raw_label = str(d.get("diagnosa") or "").strip()
        raw_code = str(d.get("icd10") or "").strip()
        row_labels = _split_semicolon_items(raw_label)
        row_codes = _split_code_items(raw_code)
        # Merged rows often store "A, B, C" labels against "X, Y, Z" codes -> split labels by comma too.
        if row_codes and len(row_labels) != len(row_codes) and len(row_codes) > 1:
            comma_labels = [p.strip() for p in raw_label.split(",") if p.strip()]
            if len(comma_labels) == len(row_codes):
                row_labels = comma_labels
        for lab in row_labels:
            _add(labels, seen_labels, lab)
        for cod in row_codes:
            _add(codes, seen_codes, cod)
    return labels, codes


def _entry_icd9_codes(entry: Dict[str, Any]) -> set:
    codes = set()
    for t in entry.get("tindakan_rows") or []:
        for c in _split_code_items(t.get("icd9")):
            codes.add(re.sub(r"[†*+]+$", "", c).strip().upper())
    return codes


def _is_rehab_entry(entry: Dict[str, Any]) -> bool:
    names: List[str] = list(entry.get("poliklinik") or [])
    for coll in (entry.get("diagnosa_rows") or [], entry.get("tindakan_rows") or []):
        for item in coll:
            if item.get("poli"):
                names.append(item["poli"])
    # Rehab Medik / Instalasi Rehab Medik / KFR
    return any(re.search(r"rehab|kfr", str(n or "").lower()) for n in names)


def _primary_kode_icd10(entry: Dict[str, Any]) -> str:
    """Kode utama yang selalu ditaruh paling depan kolom Kode ICD-10."""
    codes = _entry_icd9_codes(entry)

    def _has(code: str) -> bool:
        return any(c == code or c.startswith(code + ".") for c in codes)

    if _is_rehab_entry(entry):
        return "Z50.5" if _has("93.75") else "Z50.8"
    if _has("93.57"):
        return "Z48.0"
    return "Z09.8"


def _strip_dagger_asterisk_for_excel(code_str: str) -> List[str]:
    """Strip dagger (†), asterisk (*), and '+' symbols and split combined codes for Excel export."""
    clean = re.sub(r"[†*+]+", " ", str(code_str or ""))
    return [tok.strip() for tok in clean.split() if tok.strip() and tok.strip() not in {"-", "--"}]


def _expand_excel_rows_for_entry(
    idx: int,
    entry: Dict[str, Any],
    export_status: str = "BARU / BELUM DIEXPORT",
    include_sitb: bool = False,
    include_tono: bool = False,
    include_echo: bool = False,
) -> List[Dict[str, Any]]:
    """Build Excel rows per SEP (Konsul split per clinic) with joined diagnosa/ICD-10 and tindakan/ICD-9."""
    poli_list = entry.get("poliklinik") or []
    is_konsul = bool(entry.get("is_konsul"))
    jenis_kunjungan = f"Konsul ({len(poli_list)} Poli)" if is_konsul else "Reguler"
    diag_rows = entry.get("diagnosa_rows") or []
    tind_rows = entry.get("tindakan_rows") or []

    buckets: List[Dict[str, Any]] = []
    exact_map: Dict[str, int] = {}
    norm_map: Dict[str, int] = {}

    def _ensure_bucket(poli_name: str) -> int:
        clean_name = (poli_name or "").strip() or "-"
        ex_key = clean_name.lower()
        if ex_key in exact_map:
            return exact_map[ex_key]
        n_key = _normalize_poli_key(clean_name)
        if n_key and n_key in norm_map:
            return norm_map[n_key]
        pos = len(buckets)
        buckets.append({"poli": clean_name, "diags": [], "tinds": []})
        exact_map[ex_key] = pos
        if n_key and n_key not in norm_map:
            norm_map[n_key] = pos
        return pos

    for d in diag_rows:
        pos = _ensure_bucket(d.get("poli") or (poli_list[0] if poli_list else "-"))
        buckets[pos]["diags"].append(d)

    if not buckets and poli_list:
        for p in poli_list:
            _ensure_bucket(p)

    single_clinic_mode = not is_konsul and len(buckets) == 1
    for t in tind_rows:
        t_poli = (t.get("poli") or "").strip()
        ex_key = t_poli.lower()
        n_key = _normalize_poli_key(t_poli)
        if ex_key in exact_map:
            pos = exact_map[ex_key]
        elif n_key and n_key in norm_map:
            pos = norm_map[n_key]
        elif single_clinic_mode:
            pos = 0
        else:
            pos = _ensure_bucket(t_poli or (poli_list[0] if poli_list else "-"))
        buckets[pos]["tinds"].append(t)

    if not buckets:
        buckets.append({"poli": poli_list[0] if poli_list else "-", "diags": [], "tinds": []})

    primary_kode = _primary_kode_icd10(entry)
    uji_sama_sep = bool(entry.get("uji_fungsi_sama_sep"))
    uji_fungsi_tgl = (str(entry.get("uji_fungsi_tanggal") or "").strip() if _is_rehab_entry(entry) else "")

    all_diags: List[Dict[str, Any]] = []
    all_tinds: List[Dict[str, Any]] = []
    poli_names: List[str] = []
    for b in buckets:
        p = (b.get("poli") or "").strip()
        if p and p not in poli_names:
            poli_names.append(p)
        all_diags.extend(b.get("diags") or [])
        all_tinds.extend(b.get("tinds") or [])

    diag_labels, diag_codes = _aligned_diag_pairs(all_diags)
    tind_names: List[str] = []
    tind_codes: List[str] = []
    seen_tind = set()
    for t in all_tinds:
        name = str(t.get("tindakan") or "").strip()
        if name:
            key = re.sub(r"\s+", " ", name.lower())
            if key not in seen_tind:
                seen_tind.add(key)
                tind_names.append(name)
        for c in _split_code_items(t.get("icd9")):
            if c == "89.07":
                continue
            if c not in tind_codes:
                tind_codes.append(c)

    # Uji Fungsi performed on the same date as the SEP -> add 89.01 ; 93.01 to the recap row.
    if uji_sama_sep:
        if "Uji Fungsi" not in tind_names:
            tind_names.append("Uji Fungsi")
        for code in ("89.01", "93.01"):
            if code not in tind_codes:
                tind_codes.append(code)

    # Tonometri > 20 mmHg (even one eye, e.g. 21/15) -> ensure 95.01 ; 89.11 appear first.
    if entry.get("tonometri_gt20") and not entry.get("koding_manual"):
        rest_codes = [c for c in tind_codes if c not in {"95.01", "89.11"}]
        tind_codes = ["95.01", "89.11"] + rest_codes

    row_poli = " ; ".join(poli_names) if poli_names else (poli_list[0] if poli_list else "-")
    clean_diag_codes: List[str] = []
    seen_excel_codes = {primary_kode.upper()} if primary_kode else set()
    for c in diag_codes:
        for part in _strip_dagger_asterisk_for_excel(c):
            part_u = part.upper()
            if part_u not in seen_excel_codes:
                seen_excel_codes.add(part_u)
                clean_diag_codes.append(part)
    icd10_cell = " ; ".join(([primary_kode] if primary_kode else []) + clean_diag_codes)
    # For Rehab Medik, export Tindakan Bawaan (Asli Dokter) verbatim so coders can audit ICD-9 against the doctor's raw text.
    rehab_bawaan_list = [
        str(tb.get("tindakan") or "").strip()
        for tb in (entry.get("tindakan_bawaan") or [])
        if str(tb.get("tindakan") or "").strip()
    ]
    if _is_rehab_entry(entry) and rehab_bawaan_list:
        tindakan_cell = " ; ".join(rehab_bawaan_list)
        if uji_sama_sep and "uji fungsi" not in tindakan_cell.lower():
            tindakan_cell = f"{tindakan_cell} ; Uji Fungsi"
    else:
        tindakan_cell = " ; ".join(tind_names)

    row_dict: Dict[str, Any] = {
        "No": idx,
        "Periode": entry.get("periode") or "",
        "No. SEP": entry.get("no_sep") or "",
        "No. Rekam Medis": entry.get("no_rm") or "",
        "Jenis Kunjungan": jenis_kunjungan,
        "Poliklinik": row_poli,
        "Diagnosa": " ; ".join(diag_labels),
        "Kode ICD-10": icd10_cell,
        "Tindakan": tindakan_cell,
        "Kode ICD-9": " ; ".join(tind_codes),
        "Tanggal Uji Fungsi": uji_fungsi_tgl,
    }
    if include_sitb:
        row_dict["No. SITB"] = str(entry.get("no_sitb") or "").strip()
    if include_tono:
        row_dict["Tonometri"] = str(entry.get("tonometri") or "").strip()
    if include_echo:
        row_dict["Echo"] = str(entry.get("echo") or "").strip()
    row_dict["Status Export"] = export_status

    return [row_dict]


def _is_mr_unexported(mr: MedicalRecordCheck) -> bool:
    return not bool((mr.extracted_metadata or {}).get("excel_exported_at"))


def _count_unexported_query(query_obj) -> int:
    return query_obj.filter(
        or_(
            MedicalRecordCheck.extracted_metadata.is_(None),
            ~cast(MedicalRecordCheck.extracted_metadata, String).like('%"excel_exported_at"%'),
        )
    ).count()


def _export_koding_excel(
    db: Session,
    current_user: User,
    request: Request,
    periode: Optional[str] = None,
    tanggal_awal: Optional[str] = None,
    tanggal_akhir: Optional[str] = None,
    search: Optional[str] = None,
    check_ids: Optional[List[int]] = None,
    only_unexported: bool = False,
) -> Response:
    icd10_refs = get_cached_icd_refs(db, current_user.facility_id, "ICD10")
    icd9_refs = get_cached_icd_refs(db, current_user.facility_id, "ICD9")

    exported_pairs: List[Tuple[MedicalRecordCheck, Dict[str, Any]]] = []
    if check_ids is not None:
        if check_ids:
            records = (
                db.query(MedicalRecordCheck)
                .filter(
                    MedicalRecordCheck.facility_id == current_user.facility_id,
                    MedicalRecordCheck.id.in_(check_ids),
                )
                .all()
            )
            order_map = {cid: idx for idx, cid in enumerate(check_ids)}
            records.sort(key=lambda r: order_map.get(r.id, 10**9))
            exported_pairs = [
                (m, build_koding_entry(m, icd10_refs=icd10_refs, icd9_refs=icd9_refs))
                for m in records
            ]
    else:
        q = db.query(MedicalRecordCheck).filter(
            MedicalRecordCheck.facility_id == current_user.facility_id
        )
        if periode:
            q = q.filter(MedicalRecordCheck.periode == _normalize_koding_periode(periode))
        records = q.order_by(MedicalRecordCheck.id.desc()).limit(5000).all()
        if tanggal_awal or tanggal_akhir:
            date_map = resolve_mr_dates(db, current_user.facility_id, records)
            records = filter_mr_by_date_range(records, date_map, tanggal_awal, tanggal_akhir)
        built = [
            build_koding_entry(m, icd10_refs=icd10_refs, icd9_refs=icd9_refs)
            for m in records
        ]
        if search and search.strip():
            q_low = search.strip().lower()
            exported_pairs = [
                (m, e)
                for m, e in zip(records, built)
                if q_low in (m.no_sep or "").lower()
                or q_low in (m.nama_pasien or "").lower()
                or q_low in (m.no_rm or "").lower()
                or _matches_koding_search(e, search)
            ]
        else:
            exported_pairs = list(zip(records, built))

    if only_unexported:
        exported_pairs = [(m, e) for m, e in exported_pairs if _is_mr_unexported(m)]

    has_any_sitb = any(str(e.get("no_sitb") or "").strip() for _, e in exported_pairs)
    has_any_tono = any(str(e.get("tonometri") or "").strip() for _, e in exported_pairs)
    has_any_echo = any(str(e.get("echo") or "").strip() for _, e in exported_pairs)

    rows: List[Dict[str, Any]] = []
    sep_row_spans: List[tuple[int, int, List[Dict[str, Any]]]] = []
    cur_excel_row = 2  # Row 1 is Excel header
    new_count = 0
    for idx, (m, entry) in enumerate(exported_pairs, start=1):
        is_new = _is_mr_unexported(m)
        if is_new:
            new_count += 1
        export_status = "BARU / BELUM DIEXPORT" if is_new else "SUDAH DIEXPORT"
        sep_rows = _expand_excel_rows_for_entry(
            idx,
            entry,
            export_status=export_status,
            include_sitb=has_any_sitb,
            include_tono=has_any_tono,
            include_echo=has_any_echo,
        )
        rows.extend(sep_rows)
        end_excel_row = cur_excel_row + len(sep_rows) - 1
        sep_row_spans.append((cur_excel_row, end_excel_row, sep_rows))
        cur_excel_row = end_excel_row + 1

    sheet_name = "Data Koding"
    buf = io.BytesIO()
    empty_info = (
        "Tidak ada berkas baru / belum diexport yang cocok."
        if only_unexported
        else "Tidak ada data koding yang cocok untuk diekspor."
    )
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        df = pd.DataFrame(sanitize_excel_rows(rows) or [{"Info": empty_info}])
        df.to_excel(writer, sheet_name=sheet_name, index=False)
        ws = writer.sheets[sheet_name]
        header_fill = PatternFill(start_color="0F766E", end_color="0F766E", fill_type="solid")
        header_font = Font(bold=True, color="FFFFFF")
        new_row_fill = PatternFill(start_color="FEF9C3", end_color="FEF9C3", fill_type="solid")
        new_status_font = Font(bold=True, color="92400E")
        done_status_font = Font(color="475569")
        thin_side = Side(style="thin", color="CBD5E1")
        cell_border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)

        status_col_idx: Optional[int] = None
        extra_sep_merge_cols: List[int] = []
        text_format_cols = set()
        for c_idx, cell in enumerate(ws[1], start=1):
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal="left", vertical="center")
            cell.border = cell_border
            hdr_lbl = str(cell.value or "").strip()
            if hdr_lbl == "Status Export":
                status_col_idx = c_idx
                extra_sep_merge_cols.append(c_idx)
            elif hdr_lbl in {"No. SITB", "Tonometri", "Echo"}:
                extra_sep_merge_cols.append(c_idx)
            if hdr_lbl in {"No. SEP", "No. Rekam Medis", "No. SITB", "Tonometri"}:
                text_format_cols.add(c_idx)
        for row_cells in ws.iter_rows(min_row=2):
            is_new_row = bool(
                status_col_idx
                and str(row_cells[status_col_idx - 1].value or "").strip() == "BARU / BELUM DIEXPORT"
            )
            for c_idx, cell in enumerate(row_cells, start=1):
                cell.alignment = Alignment(vertical="top", wrap_text=True)
                cell.border = cell_border
                if c_idx in text_format_cols:
                    cell.number_format = "@"
                if is_new_row:
                    cell.fill = new_row_fill
                if status_col_idx and c_idx == status_col_idx:
                    cell.font = new_status_font if is_new_row else done_status_font

        for col_cells in ws.columns:
            max_len = max(
                max((len(line) for line in str(cell.value or "").splitlines()), default=0)
                for cell in col_cells
            )
            col_letter = col_cells[0].column_letter
            ws.column_dimensions[col_letter].width = min(max(max_len + 4, 10), 60)

        if rows:
            sep_merge_cols = [1, 2, 3, 4, 5] + extra_sep_merge_cols
            for r_start, r_end, sep_rows in sep_row_spans:
                # Merge SEP-level columns (No, Periode, No. SEP, No. Rekam Medis, Jenis Kunjungan, Status Export) when SEP spans multiple rows
                if r_end > r_start:
                    for col_idx in sep_merge_cols:
                        ws.merge_cells(
                            start_row=r_start,
                            start_column=col_idx,
                            end_row=r_end,
                            end_column=col_idx,
                        )
                        ws.cell(r_start, col_idx).alignment = Alignment(
                            horizontal="left",
                            vertical="center",
                            wrap_text=True,
                        )

                # Merge consecutive rows with the same Poliklinik (col 6) inside the same SEP
                p_start = r_start
                prev_poli = (sep_rows[0].get("Poliklinik") or "").strip()
                for offset in range(1, len(sep_rows) + 1):
                    cur_poli = (sep_rows[offset].get("Poliklinik") or "").strip() if offset < len(sep_rows) else None
                    if cur_poli != prev_poli:
                        p_end = r_start + offset - 1
                        if p_end > p_start and prev_poli:
                            ws.merge_cells(
                                start_row=p_start,
                                start_column=6,
                                end_row=p_end,
                                end_column=6,
                            )
                            ws.cell(p_start, 6).alignment = Alignment(
                                horizontal="left",
                                vertical="center",
                                wrap_text=True,
                            )
                        p_start = r_start + offset
                        prev_poli = cur_poli or ""

    if exported_pairs:
        now_iso = datetime.now(timezone.utc).isoformat()
        for m, _ in exported_pairs:
            meta_upd = dict(m.extracted_metadata or {})
            meta_upd["excel_exported_at"] = now_iso
            m.extracted_metadata = meta_upd
            flag_modified(m, "extracted_metadata")
        db.commit()

    period_label = (
        f"{tanggal_awal}_sd_{tanggal_akhir}"
        if (tanggal_awal and tanggal_akhir and tanggal_awal != tanggal_akhir)
        else (tanggal_awal or tanggal_akhir or periode or "semua")
    )
    log_audit(
        db,
        facility_id=current_user.facility_id,
        action="EXPORT_KODING_EXCEL",
        resource_type="medical_record_check",
        resource_id=period_label,
        detail=(
            f"Ekspor Excel Koding ({len(exported_pairs)} SEP, {new_count} baru/susulan"
            + (", mode khusus belum diexport" if only_unexported else "")
            + ")"
        ),
        user_id=current_user.id,
        username=current_user.username,
        ip_address=request.client.host if request.client else "",
    )
    safe_period = re.sub(r"[^A-Za-z0-9_-]+", "_", period_label)
    suffix = "_baru" if only_unexported else ""
    fname = sanitize_filename(f"koding_icd_{safe_period}{suffix}.xlsx")
    return Response(
        content=buf.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@router.get("/export")
def export_koding_excel_get(
    request: Request,
    periode: Optional[str] = None,
    tanggal_awal: Optional[str] = None,
    tanggal_akhir: Optional[str] = None,
    search: Optional[str] = None,
    only_unexported: bool = False,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return _export_koding_excel(
        db,
        current_user=current_user,
        request=request,
        periode=periode,
        tanggal_awal=tanggal_awal,
        tanggal_akhir=tanggal_akhir,
        search=search,
        only_unexported=only_unexported,
    )


@router.post("/export")
def export_koding_excel_post(
    payload: KodingExportIn,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return _export_koding_excel(
        db,
        current_user=current_user,
        request=request,
        periode=payload.periode,
        tanggal_awal=payload.tanggal_awal,
        tanggal_akhir=payload.tanggal_akhir,
        search=payload.search,
        check_ids=payload.check_ids,
        only_unexported=payload.only_unexported,
    )


@router.get("")
def list_koding_from_rekam_medis(
    periode: Optional[str] = None,
    tanggal_awal: Optional[str] = None,
    tanggal_akhir: Optional[str] = None,
    search: Optional[str] = None,
    limit: int = Query(20, ge=1, le=20),
    offset: int = 0,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    q = db.query(MedicalRecordCheck).filter(
        MedicalRecordCheck.facility_id == current_user.facility_id
    )
    if periode and not (tanggal_awal or tanggal_akhir or (search and search.strip())):
        q = q.filter(MedicalRecordCheck.periode == _normalize_koding_periode(periode))

    icd10_refs = get_cached_icd_refs(db, current_user.facility_id, "ICD10")
    icd9_refs = get_cached_icd_refs(db, current_user.facility_id, "ICD9")
    ordered = q.options(defer(MedicalRecordCheck.extracted_text_preview)).order_by(
        MedicalRecordCheck.id.desc()
    )

    has_date_range = bool(tanggal_awal or tanggal_akhir)
    has_search = bool(search and search.strip())

    if has_date_range or has_search:
        q_low = (search or "").strip().lower()
        is_sep_query = bool(
            has_search
            and (
                re.fullmatch(r"[0-9]{4}[rv][0-9a-z]+", q_low)
                or re.search(r"[0-9]{4,}v[0-9a-z]+", q_low)
            )
        )
        if is_sep_query:
            ordered = ordered.filter(MedicalRecordCheck.no_sep.ilike(f"%{q_low}%"))
            if not has_date_range:
                total = ordered.count()
                unexported_total = _count_unexported_query(ordered)
                sliced = ordered.offset(offset).limit(limit).all()
                sliced_dates = resolve_mr_dates(db, current_user.facility_id, sliced)
                return {
                    "total": total,
                    "unexported_total": unexported_total,
                    "items": [
                        {
                            **build_koding_entry(m, icd10_refs=icd10_refs, icd9_refs=icd9_refs),
                            "tgl_sep": sliced_dates.get(m.id, ""),
                        }
                        for m in sliced
                    ],
                }

        all_rows = ordered.limit(5000).all()
        all_dates = resolve_mr_dates(db, current_user.facility_id, all_rows) if has_date_range else {}
        if has_date_range:
            all_rows = filter_mr_by_date_range(all_rows, all_dates, tanggal_awal, tanggal_akhir)
        if not has_search or is_sep_query:
            total = len(all_rows)
            unexported_total = sum(1 for m in all_rows if _is_mr_unexported(m))
            sliced = all_rows[offset : offset + limit]
            if not has_date_range:
                all_dates = resolve_mr_dates(db, current_user.facility_id, sliced)
            return {
                "total": total,
                "unexported_total": unexported_total,
                "items": [
                    {
                        **build_koding_entry(m, icd10_refs=icd10_refs, icd9_refs=icd9_refs),
                        "tgl_sep": all_dates.get(m.id, ""),
                    }
                    for m in sliced
                ],
            }
        matched_rows = []
        for m in all_rows:
            if (
                q_low in (m.no_sep or "").lower()
                or q_low in (m.nama_pasien or "").lower()
                or q_low in (m.no_rm or "").lower()
            ):
                matched_rows.append(m)
                continue
            raw_meta = m.extracted_metadata or {}
            ovr = raw_meta.get("koding_override") or {}
            if ovr.get("diagnosa_rows") or ovr.get("tindakan_rows"):
                fast_entry = {
                    "no_sep": m.no_sep or "",
                    "no_rm": m.no_rm or "",
                    "poliklinik": [raw_meta.get("poli_pdf") or ""],
                    "diagnosa_sep": raw_meta.get("diagnosa_sep_pdf") or "",
                    "diagnosa_rows": ovr.get("diagnosa_rows") or [],
                    "tindakan_rows": ovr.get("tindakan_rows") or [],
                }
                if _matches_koding_search(fast_entry, q_low):
                    matched_rows.append(m)
                continue
            entry = build_koding_entry(
                m,
                icd10_refs=None,
                icd9_refs=None,
                include_db_saran=False,
            )
            if _matches_koding_search(entry, q_low):
                matched_rows.append(m)
        total = len(matched_rows)
        unexported_total = sum(1 for m in matched_rows if _is_mr_unexported(m))
        sliced = matched_rows[offset : offset + limit]
        if not has_date_range:
            all_dates = resolve_mr_dates(db, current_user.facility_id, sliced)
        return {
            "total": total,
            "unexported_total": unexported_total,
            "items": [
                {
                    **build_koding_entry(m, icd10_refs=icd10_refs, icd9_refs=icd9_refs),
                    "tgl_sep": all_dates.get(m.id, ""),
                }
                for m in sliced
            ],
        }

    total = q.count()
    unexported_total = _count_unexported_query(q)
    items = ordered.offset(offset).limit(limit).all()
    date_map = resolve_mr_dates(db, current_user.facility_id, items)
    return {
        "total": total,
        "unexported_total": unexported_total,
        "items": [
            {
                **build_koding_entry(m, icd10_refs=icd10_refs, icd9_refs=icd9_refs),
                "tgl_sep": date_map.get(m.id, ""),
            }
            for m in items
        ],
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

    icd10_refs = get_cached_icd_refs(db, current_user.facility_id, "ICD10")
    icd9_refs = get_cached_icd_refs(db, current_user.facility_id, "ICD9")
    meta = dict(mr.extracted_metadata or {})
    meta["koding_manual"] = True
    meta.pop("excel_exported_at", None)
    meta["koding_override"] = {
        "diagnosa_rows": payload.diagnosa_rows,
        "tindakan_rows": payload.tindakan_rows,
    }
    mr.extracted_metadata = meta
    flag_modified(mr, "extracted_metadata")
    try:
        from app.services.ai_coder import (
            _is_kk005_active,
            _resolve_patient_sitb,
            validate_entry_with_who_case_rules,
        )
        from app.services.coding_helper import (
            build_icd10_ref_index,
            is_pregnancy_context,
            resolve_patient_age_context,
        )

        entry_tmp = build_koding_entry(mr, icd10_refs=icd10_refs, icd9_refs=icd9_refs)
        age_ctx = resolve_patient_age_context(mr, diagnosa_rows=entry_tmp.get("diagnosa_rows"))
        is_preg = is_pregnancy_context(mr, entry_tmp.get("diagnosa_rows"))
        sitb_num = _resolve_patient_sitb(mr)
        kaidah10 = validate_entry_with_who_case_rules(
            entry_tmp,
            icd10_refs=icd10_refs,
            ref_index=build_icd10_ref_index(icd10_refs) if icd10_refs else None,
            enable_ba_rules=_is_kk005_active(db, current_user.facility_id),
            age_ctx=age_ctx,
            is_pregnancy=is_preg,
            sitb_number=sitb_num,
            enforce_sitb=True,
        )
        tind_codes = [
            str(r.get("icd9") or "").strip()
            for r in (entry_tmp.get("tindakan_rows") or [])
            if isinstance(r, dict) and str(r.get("icd9") or "").strip()
        ]
        kaidah9 = (
            get_icd9_service().validate_case(tind_codes, is_pregnancy=is_preg)
            if tind_codes
            else None
        )
        meta["koding_override"] = {
            "diagnosa_rows": entry_tmp.get("diagnosa_rows") or payload.diagnosa_rows,
            "tindakan_rows": entry_tmp.get("tindakan_rows") or payload.tindakan_rows,
            "kaidah_kasus_icd10": kaidah10,
            "kaidah_kasus_icd9": kaidah9,
        }
        mr.extracted_metadata = meta
        flag_modified(mr, "extracted_metadata")
    except Exception:
        pass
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
    return build_koding_entry(mr, icd10_refs=icd10_refs, icd9_refs=icd9_refs)
