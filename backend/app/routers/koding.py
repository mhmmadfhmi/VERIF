import io
import re
from typing import Any, Dict, List, Optional
import pandas as pd
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, Response, UploadFile
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from pydantic import BaseModel
from sqlalchemy import func, or_
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from app.config import settings
from app.database import get_db
from app.models import AiCodingCache, IcdReference, MedicalRecordCheck, User
from app.security import get_current_user, require_roles, sanitize_excel_rows, sanitize_filename
from app.services.ai_coder import run_ai_batch_coding
from app.services.audit_service import log_audit
from app.services.coding_helper import (
    build_koding_entry,
    filter_mr_by_date_range,
    resolve_mr_dates,
)
from app.services.icd_dictionary import (
    get_cached_icd_refs,
    invalidate_icd_cache,
    parse_icd_dictionary_file,
    save_icd_references,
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
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Gagal menghubungi layanan AI: {exc}") from exc

    log_audit(
        db,
        facility_id=current_user.facility_id,
        action="AI_BATCH_CODING",
        resource_type="medical_record_check",
        resource_id=str(payload.check_id or payload.periode or "semua"),
        detail=(
            f"Auto-Koding AI ({settings.AI_MODEL}): {res['patients_updated']}/{res['patients_scanned']} pasien, "
            f"ICD-10 +{res['icd10_filled']}, ICD-9 +{res['icd9_filled']}, token={res['tokens_used']}"
        ),
        user_id=current_user.id,
        username=current_user.username,
        ip_address=request.client.host if request.client else "",
    )
    return res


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
    rows = query.order_by(IcdReference.kode.asc()).limit(limit).all()
    return {
        "items": [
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
    }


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


def _expand_excel_rows_for_entry(idx: int, entry: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Expand each SEP into row-aligned Excel records (1 diagnosis/code pair per row; Konsul split per clinic)."""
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

    out_rows: List[Dict[str, Any]] = []
    first_for_sep = True
    for b in buckets:
        diags = b["diags"]
        tinds = b["tinds"]
        count = max(len(diags), len(tinds), 1)
        for i in range(count):
            d = diags[i] if i < len(diags) else None
            t = tinds[i] if i < len(tinds) else None
            row_poli = (
                (d.get("poli") or "").strip() if d else ""
            ) or (
                (t.get("poli") or "").strip() if t else ""
            ) or b["poli"]
            out_rows.append(
                {
                    "No": idx if first_for_sep else "",
                    "Periode": entry.get("periode") or "",
                    "No. SEP": entry.get("no_sep") or "",
                    "Jenis Kunjungan": jenis_kunjungan,
                    "Poliklinik": row_poli,
                    "Diagnosa": (d.get("diagnosa") or "").strip() if d else "",
                    "Kode ICD-10": (d.get("icd10") or "").strip() if d else "",
                    "Tindakan": (t.get("tindakan") or "").strip() if t else "",
                    "Kode ICD-9": (t.get("icd9") or "").strip() if t else "",
                }
            )
            first_for_sep = False
    return out_rows


def _export_koding_excel(
    db: Session,
    current_user: User,
    request: Request,
    periode: Optional[str] = None,
    tanggal_awal: Optional[str] = None,
    tanggal_akhir: Optional[str] = None,
    search: Optional[str] = None,
    check_ids: Optional[List[int]] = None,
) -> Response:
    icd10_refs = get_cached_icd_refs(db, current_user.facility_id, "ICD10")
    icd9_refs = get_cached_icd_refs(db, current_user.facility_id, "ICD9")

    entries: List[Dict[str, Any]] = []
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
            entries = [
                build_koding_entry(m, icd10_refs=icd10_refs, icd9_refs=icd9_refs)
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
            entries = [e for e in built if _matches_koding_search(e, search)]
        else:
            entries = built

    rows: List[Dict[str, Any]] = []
    sep_row_spans: List[tuple[int, int, List[Dict[str, Any]]]] = []
    cur_excel_row = 2  # Row 1 is Excel header
    for idx, entry in enumerate(entries, start=1):
        sep_rows = _expand_excel_rows_for_entry(idx, entry)
        rows.extend(sep_rows)
        end_excel_row = cur_excel_row + len(sep_rows) - 1
        sep_row_spans.append((cur_excel_row, end_excel_row, sep_rows))
        cur_excel_row = end_excel_row + 1

    sheet_name = "Data Koding"
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        df = pd.DataFrame(sanitize_excel_rows(rows) or [{"Info": "Tidak ada data koding yang cocok untuk diekspor."}])
        df.to_excel(writer, sheet_name=sheet_name, index=False)
        ws = writer.sheets[sheet_name]
        header_fill = PatternFill(start_color="0F766E", end_color="0F766E", fill_type="solid")
        header_font = Font(bold=True, color="FFFFFF")
        thin_side = Side(style="thin", color="CBD5E1")
        cell_border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)

        for cell in ws[1]:
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal="left", vertical="center")
            cell.border = cell_border
        for row_cells in ws.iter_rows(min_row=2):
            for cell in row_cells:
                cell.alignment = Alignment(vertical="top", wrap_text=True)
                cell.border = cell_border

        for col_cells in ws.columns:
            max_len = max(
                max((len(line) for line in str(cell.value or "").splitlines()), default=0)
                for cell in col_cells
            )
            col_letter = col_cells[0].column_letter
            ws.column_dimensions[col_letter].width = min(max(max_len + 4, 10), 60)

        if rows:
            for r_start, r_end, sep_rows in sep_row_spans:
                # Merge SEP-level columns (No, Periode, No. SEP, Jenis Kunjungan) when SEP spans multiple rows
                if r_end > r_start:
                    for col_idx in (1, 2, 3, 4):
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

                # Merge consecutive rows with the same Poliklinik (col 5) inside the same SEP
                p_start = r_start
                prev_poli = (sep_rows[0].get("Poliklinik") or "").strip()
                for offset in range(1, len(sep_rows) + 1):
                    cur_poli = (sep_rows[offset].get("Poliklinik") or "").strip() if offset < len(sep_rows) else None
                    if cur_poli != prev_poli:
                        p_end = r_start + offset - 1
                        if p_end > p_start and prev_poli:
                            ws.merge_cells(
                                start_row=p_start,
                                start_column=5,
                                end_row=p_end,
                                end_column=5,
                            )
                            ws.cell(p_start, 5).alignment = Alignment(
                                horizontal="left",
                                vertical="center",
                                wrap_text=True,
                            )
                        p_start = r_start + offset
                        prev_poli = cur_poli or ""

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
        detail=f"Ekspor Excel Koding ({len(entries)} SEP)",
        user_id=current_user.id,
        username=current_user.username,
        ip_address=request.client.host if request.client else "",
    )
    safe_period = re.sub(r"[^A-Za-z0-9_-]+", "_", period_label)
    fname = sanitize_filename(f"koding_icd_{safe_period}.xlsx")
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
    ordered = q.order_by(MedicalRecordCheck.id.desc())

    has_date_range = bool(tanggal_awal or tanggal_akhir)
    has_search = bool(search and search.strip())

    if has_date_range or has_search:
        all_rows = ordered.limit(5000).all()
        all_dates = resolve_mr_dates(db, current_user.facility_id, all_rows)
        if has_date_range:
            all_rows = filter_mr_by_date_range(all_rows, all_dates, tanggal_awal, tanggal_akhir)
        built_all = []
        q_low = (search or "").strip().lower()
        for m in all_rows:
            entry = build_koding_entry(m, icd10_refs=icd10_refs, icd9_refs=icd9_refs)
            if has_search:
                in_patient = q_low in (m.nama_pasien or "").lower() or q_low in (m.no_rm or "").lower()
                if not in_patient and not _matches_koding_search(entry, q_low):
                    continue
            built_all.append({**entry, "tgl_sep": all_dates.get(m.id, "")})
        total = len(built_all)
        return {"total": total, "items": built_all[offset : offset + limit]}

    total = q.count()
    items = ordered.offset(offset).limit(limit).all()
    date_map = resolve_mr_dates(db, current_user.facility_id, items)
    return {
        "total": total,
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

    meta = dict(mr.extracted_metadata or {})
    meta["koding_manual"] = True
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
    icd10_refs = get_cached_icd_refs(db, current_user.facility_id, "ICD10")
    icd9_refs = get_cached_icd_refs(db, current_user.facility_id, "ICD9")
    return build_koding_entry(mr, icd10_refs=icd10_refs, icd9_refs=icd9_refs)
