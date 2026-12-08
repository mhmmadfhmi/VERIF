import io
from typing import Optional
import pandas as pd
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import (
    DocumentMatch,
    EklaimClaim,
    MedicalRecordCheck,
    User,
    ValidationResult,
    ValidationRule,
    VclaimVisit,
)
from app.schemas import RunValidationRequest, ValidationRuleIn, ValidationRuleToggle, ValidationStatusUpdate
from app.security import get_current_user, require_roles, sanitize_excel_rows, sanitize_filename
from app.services.audit_service import log_audit
from app.services.coding_helper import _to_iso_date
from app.services.validator import ensure_default_rules, run_all_validations

router = APIRouter(prefix="/validations", tags=["Validasi Data"])
ALLOWED_FINDING_STATUSES = {"baru", "ditinjau", "diperbaiki", "diabaikan"}
ALLOWED_SEVERITIES = {"kritis", "tinggi", "sedang", "rendah"}

CATEGORY_LABELS = {
    "kaidah-koding": "Kaidah Koding",
    "ba-kesepakatan": "BA Kesepakatan",
    "purifikasi": "Purifikasi",
    "indikasi-pending": "Indikasi Pending",
    "kunjungan-berulang": "Kunjungan Berulang",
    "underklaim": "Underklaim",
}


@router.post("/run")
def run_validations(
    payload: RunValidationRequest,
    request: Request,
    current_user: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
):
    month_str, _ = _parse_periode_filter(payload.periode)
    result = run_all_validations(
        db,
        facility_id=current_user.facility_id,
        periode=month_str,
        categories=payload.categories,
    )
    log_audit(
        db,
        facility_id=current_user.facility_id,
        action="RUN_VALIDATION",
        resource_type="validation_result",
        resource_id=payload.periode or "semua",
        detail=f"Menjalankan validasi otomatis: {result['total_findings']} temuan dari {result['claims_checked']} klaim",
        user_id=current_user.id,
        username=current_user.username,
        ip_address=request.client.host if request.client else "",
    )
    return result


def _parse_periode_filter(periode: Optional[str]):
    """
    Accept 'YYYY-MM', 'DD-MM-YYYY', or 'YYYY-MM-DD'.
    Returns (month_str, exact_date_iso) where either or both may be set.
    """
    if not periode:
        return None, None
    p = periode.strip()
    import re
    if re.fullmatch(r"\d{2}-\d{2}-\d{4}", p):
        dd, mm, yyyy = p.split("-")
        return f"{yyyy}-{mm}", f"{yyyy}-{mm}-{dd}"
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", p):
        return p[:7], p
    return p, None


@router.get("/summary")
def get_validation_summary(
    periode: Optional[str] = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    fid = current_user.facility_id
    month_str, exact_date = _parse_periode_filter(periode)

    q_claims = db.query(EklaimClaim).filter(EklaimClaim.facility_id == fid)
    q_visits = db.query(VclaimVisit).filter(VclaimVisit.facility_id == fid)
    q_val = db.query(ValidationResult).filter(ValidationResult.facility_id == fid)
    q_mr = db.query(MedicalRecordCheck).filter(MedicalRecordCheck.facility_id == fid)
    q_dm = db.query(DocumentMatch).filter(DocumentMatch.facility_id == fid)

    if exact_date:
        q_claims = q_claims.filter(EklaimClaim.tgl_masuk == exact_date)
        q_visits = q_visits.filter(VclaimVisit.tgl_sep == exact_date)
        claim_seps = [c[0] for c in q_claims.with_entities(EklaimClaim.no_sep).all()]
        visit_seps = [v[0] for v in q_visits.with_entities(VclaimVisit.no_sep).all()]
        matched_seps = set(claim_seps) | set(visit_seps)
        if matched_seps:
            q_val = q_val.filter(ValidationResult.no_sep.in_(list(matched_seps)))
            q_mr = q_mr.filter(MedicalRecordCheck.no_sep.in_(list(matched_seps)))
            q_dm = q_dm.filter(DocumentMatch.no_sep.in_(list(matched_seps)))
        else:
            q_val = q_val.filter(ValidationResult.id == -1)
            q_mr = q_mr.filter(MedicalRecordCheck.id == -1)
            q_dm = q_dm.filter(DocumentMatch.id == -1)
    elif month_str:
        q_claims = q_claims.filter(
            or_(EklaimClaim.tgl_masuk.like(f"{month_str}-%"), EklaimClaim.periode == month_str)
        )
        q_visits = q_visits.filter(
            or_(VclaimVisit.tgl_sep.like(f"{month_str}-%"), VclaimVisit.periode == month_str)
        )
        q_val = q_val.filter(ValidationResult.periode == month_str)
        q_mr = q_mr.filter(MedicalRecordCheck.periode == month_str)
        q_dm = q_dm.filter(DocumentMatch.periode == month_str)

    total_claims = q_claims.count()
    total_visits = q_visits.count()
    claim_tarif_rows = q_claims.with_entities(
        EklaimClaim.no_sep,
        EklaimClaim.tarif_inacbg,
        EklaimClaim.tarif_rs,
    ).all()
    total_tarif_inacbg = sum(float(r[1] or 0) for r in claim_tarif_rows)
    total_tarif_rs = sum(float(r[2] or 0) for r in claim_tarif_rows)

    all_findings = q_val.with_entities(
        ValidationResult.kategori,
        ValidationResult.tingkat_keparahan,
        ValidationResult.no_sep,
        ValidationResult.status_tindak_lanjut,
    ).all()
    problematic_seps = {r[2] for r in all_findings if r[2] and r[3] != "diabaikan"}
    tarif_rs_bermasalah = sum(
        float(r[2] or 0) for r in claim_tarif_rows if r[0] in problematic_seps
    )
    tarif_rs_bersih = max(0.0, total_tarif_rs - tarif_rs_bermasalah)
    selisih_tarif = total_tarif_inacbg - total_tarif_rs

    by_category = []
    for key, label in CATEGORY_LABELS.items():
        cat_items = [r for r in all_findings if r[0] == key]
        cat_seps = {r[2] for r in cat_items if r[2]}
        by_category.append({
            "kategori": key,
            "label": label,
            "total_temuan": len(cat_items),
            "klaim_terdampak": len(cat_seps),
            "kritis": sum(1 for r in cat_items if r[1] == "kritis"),
            "tinggi": sum(1 for r in cat_items if r[1] == "tinggi"),
            "sedang": sum(1 for r in cat_items if r[1] == "sedang"),
            "rendah": sum(1 for r in cat_items if r[1] == "rendah"),
        })

    by_severity = {
        "kritis": sum(1 for r in all_findings if r[1] == "kritis"),
        "tinggi": sum(1 for r in all_findings if r[1] == "tinggi"),
        "sedang": sum(1 for r in all_findings if r[1] == "sedang"),
        "rendah": sum(1 for r in all_findings if r[1] == "rendah"),
    }

    mr_all = [r[0] for r in q_mr.with_entities(MedicalRecordCheck.status).all()]
    mr_summary = {
        "total": len(mr_all),
        "lengkap": sum(1 for s in mr_all if s == "Lengkap"),
        "tidak_lengkap": sum(1 for s in mr_all if s == "Tidak Lengkap"),
        "tidak_terbaca": sum(1 for s in mr_all if s == "Tidak Terbaca"),
    }

    dm_all = [r[0] for r in q_dm.with_entities(DocumentMatch.status_kesesuaian).all()]
    dm_summary = {
        "total": len(dm_all),
        "sesuai": sum(1 for s in dm_all if s == "Sesuai"),
        "tidak_sesuai": sum(1 for s in dm_all if s == "Tidak Sesuai"),
        "parsial": sum(1 for s in dm_all if s == "Parsial"),
    }

    periods = [
        p[0]
        for p in db.query(EklaimClaim.periode)
        .filter(EklaimClaim.facility_id == fid)
        .distinct()
        .order_by(EklaimClaim.periode.desc())
        .all()
    ]

    return {
        "total_klaim": total_claims,
        "total_kunjungan": total_visits,
        "total_temuan": len(all_findings),
        "klaim_bermasalah": len(problematic_seps),
        "klaim_bersih": max(0, total_claims - len(problematic_seps)),
        "total_tarif_inacbg": total_tarif_inacbg,
        "total_tarif_rs": total_tarif_rs,
        "tarif_rs_bermasalah": tarif_rs_bermasalah,
        "tarif_rs_bersih": tarif_rs_bersih,
        "selisih_tarif": selisih_tarif,
        "by_category": by_category,
        "by_severity": by_severity,
        "medical_record_summary": mr_summary,
        "document_match_summary": dm_summary,
        "available_periods": periods,
    }


@router.get("/rules")
def list_rules(
    kategori: Optional[str] = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    ensure_default_rules(db, current_user.facility_id)
    q = db.query(ValidationRule).filter(ValidationRule.facility_id == current_user.facility_id)
    if kategori:
        q = q.filter(ValidationRule.kategori == kategori)
    rules = q.order_by(ValidationRule.kode_aturan.asc()).all()
    return {
        "items": [
            {
                "id": r.id,
                "kategori": r.kategori,
                "kode_aturan": r.kode_aturan,
                "nama_aturan": r.nama_aturan,
                "deskripsi": r.deskripsi,
                "kondisi_json": r.kondisi_json or {},
                "referensi_regulasi": r.referensi_regulasi or "",
                "tanggal_berlaku": r.tanggal_berlaku or "",
                "tingkat_keparahan": r.tingkat_keparahan,
                "saran_perbaikan": r.saran_perbaikan,
                "is_active": r.is_active,
            }
            for r in rules
        ]
    }


@router.post("/rules")
def create_rule(
    payload: ValidationRuleIn,
    request: Request,
    current_user: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
):
    if payload.kategori not in CATEGORY_LABELS:
        raise HTTPException(status_code=400, detail="Kategori aturan tidak valid.")
    sev = (payload.tingkat_keparahan or "tinggi").strip().lower()
    if sev not in ALLOWED_SEVERITIES:
        raise HTTPException(status_code=400, detail="Tingkat keparahan tidak valid.")
    kode = payload.kode_aturan.strip().upper()
    if not kode or not payload.nama_aturan.strip() or not payload.deskripsi.strip():
        raise HTTPException(status_code=400, detail="Kode aturan, nama aturan, dan deskripsi wajib diisi.")
    if db.query(ValidationRule).filter(ValidationRule.kode_aturan == kode).first():
        raise HTTPException(status_code=400, detail="Kode aturan sudah terdaftar.")
    data = payload.model_dump()
    data["kode_aturan"] = kode
    data["tingkat_keparahan"] = sev
    r = ValidationRule(facility_id=current_user.facility_id, **data)
    db.add(r)
    db.commit()
    db.refresh(r)
    log_audit(
        db,
        facility_id=current_user.facility_id,
        action="CREATE_VALIDATION_RULE",
        resource_type="validation_rule",
        resource_id=str(r.id),
        detail=f"Menambahkan aturan validasi {r.kode_aturan}: {r.nama_aturan}",
        user_id=current_user.id,
        username=current_user.username,
        ip_address=request.client.host if request.client else "",
    )
    return {"id": r.id, "kode_aturan": r.kode_aturan, "nama_aturan": r.nama_aturan}


@router.patch("/rules/{rule_id}")
def update_rule(
    rule_id: int,
    payload: ValidationRuleToggle,
    current_user: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
):
    rule = db.query(ValidationRule).filter(
        ValidationRule.id == rule_id,
        ValidationRule.facility_id == current_user.facility_id,
    ).first()
    if not rule:
        raise HTTPException(status_code=404, detail="Aturan validasi tidak ditemukan.")
    if payload.is_active is not None:
        rule.is_active = payload.is_active
    if payload.tingkat_keparahan is not None:
        sev = payload.tingkat_keparahan.strip().lower()
        if sev not in ALLOWED_SEVERITIES:
            raise HTTPException(status_code=400, detail="Tingkat keparahan tidak valid.")
        rule.tingkat_keparahan = sev
    if payload.deskripsi is not None:
        rule.deskripsi = payload.deskripsi
    if payload.saran_perbaikan is not None:
        rule.saran_perbaikan = payload.saran_perbaikan
    if payload.referensi_regulasi is not None:
        rule.referensi_regulasi = payload.referensi_regulasi
    if payload.tanggal_berlaku is not None:
        rule.tanggal_berlaku = payload.tanggal_berlaku
    db.commit()
    return {"id": rule.id, "is_active": rule.is_active}


@router.delete("/rules/{rule_id}")
def delete_rule(
    rule_id: int,
    request: Request,
    current_user: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
):
    rule = db.query(ValidationRule).filter(
        ValidationRule.id == rule_id,
        ValidationRule.facility_id == current_user.facility_id,
    ).first()
    if not rule:
        raise HTTPException(status_code=404, detail="Aturan validasi tidak ditemukan.")
    kode = rule.kode_aturan
    db.delete(rule)
    db.commit()
    log_audit(
        db,
        facility_id=current_user.facility_id,
        action="DELETE_VALIDATION_RULE",
        resource_type="validation_rule",
        resource_id=str(rule_id),
        detail=f"Menghapus aturan validasi {kode}",
        user_id=current_user.id,
        username=current_user.username,
        ip_address=request.client.host if request.client else "",
    )
    return {"deleted": True, "id": rule_id}


@router.patch("/results/{result_id}")
def update_finding_status(
    result_id: int,
    payload: ValidationStatusUpdate,
    request: Request,
    current_user: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
):
    item = db.query(ValidationResult).filter(
        ValidationResult.id == result_id,
        ValidationResult.facility_id == current_user.facility_id,
    ).first()
    if not item:
        raise HTTPException(status_code=404, detail="Temuan validasi tidak ditemukan.")

    new_status = (payload.status_tindak_lanjut or "").strip().lower()
    if new_status not in ALLOWED_FINDING_STATUSES:
        raise HTTPException(status_code=400, detail="Status tindak lanjut tidak valid.")
    item.status_tindak_lanjut = new_status
    if payload.catatan_tindak_lanjut is not None:
        item.catatan_tindak_lanjut = payload.catatan_tindak_lanjut
    db.commit()
    log_audit(
        db,
        facility_id=current_user.facility_id,
        action="UPDATE_FINDING_STATUS",
        resource_type="validation_result",
        resource_id=str(item.id),
        detail=f"Temuan {item.no_sep} ({item.kode_aturan}) diubah menjadi '{item.status_tindak_lanjut}'",
        user_id=current_user.id,
        username=current_user.username,
        ip_address=request.client.host if request.client else "",
    )
    return {"id": item.id, "status_tindak_lanjut": item.status_tindak_lanjut}


def _query_validation_results(
    db: Session,
    facility_id: int,
    kategori: str,
    periode: Optional[str] = None,
    tanggal_awal: Optional[str] = None,
    tanggal_akhir: Optional[str] = None,
    severity: Optional[str] = None,
    status_tindak_lanjut: Optional[str] = None,
    search: Optional[str] = None,
):
    if kategori != "semua" and kategori not in CATEGORY_LABELS:
        raise HTTPException(
            status_code=404, detail=f"Kategori validasi '{kategori}' tidak dikenal."
        )

    q = db.query(ValidationResult).filter(ValidationResult.facility_id == facility_id)
    if kategori != "semua":
        q = q.filter(ValidationResult.kategori == kategori)
    if severity and severity != "all":
        q = q.filter(ValidationResult.tingkat_keparahan == severity)
    if status_tindak_lanjut and status_tindak_lanjut != "all":
        q = q.filter(ValidationResult.status_tindak_lanjut == status_tindak_lanjut)
    if search:
        like = f"%{search.strip()}%"
        q = q.filter(
            or_(
                ValidationResult.no_sep.ilike(like),
                ValidationResult.nama_pasien.ilike(like),
                ValidationResult.judul.ilike(like),
                ValidationResult.pesan.ilike(like),
                ValidationResult.kode_aturan.ilike(like),
            )
        )

    t_start = _to_iso_date(tanggal_awal)
    t_end = _to_iso_date(tanggal_akhir)
    if t_start or t_end:
        return q  # Date-range filtering applied cleanly using resolved SEP dates

    month_str, exact_date = _parse_periode_filter(periode)
    if exact_date:
        sep_c = [
            c[0]
            for c in db.query(EklaimClaim.no_sep)
            .filter(
                EklaimClaim.facility_id == facility_id,
                EklaimClaim.tgl_masuk == exact_date,
            )
            .all()
        ]
        sep_v = [
            v[0]
            for v in db.query(VclaimVisit.no_sep)
            .filter(
                VclaimVisit.facility_id == facility_id,
                VclaimVisit.tgl_sep == exact_date,
            )
            .all()
        ]
        matched = list(set(sep_c) | set(sep_v))
        if matched:
            q = q.filter(ValidationResult.no_sep.in_(matched))
        else:
            q = q.filter(ValidationResult.id == -1)
    elif month_str:
        q = q.filter(ValidationResult.periode == month_str)
    return q


def _filter_validations_by_date_range(
    db: Session,
    facility_id: int,
    items: list,
    tanggal_awal: Optional[str],
    tanggal_akhir: Optional[str],
) -> list:
    t_start = _to_iso_date(tanggal_awal)
    t_end = _to_iso_date(tanggal_akhir)
    if not t_start and not t_end:
        return items

    seps = list({f.no_sep for f in items if f.no_sep})
    sep_date: dict[str, str] = {}
    if seps:
        for no_sep, tgl_sep in (
            db.query(VclaimVisit.no_sep, VclaimVisit.tgl_sep)
            .filter(
                VclaimVisit.facility_id == facility_id,
                VclaimVisit.no_sep.in_(seps),
                VclaimVisit.tgl_sep != "",
            )
            .all()
        ):
            iso = _to_iso_date(tgl_sep)
            if iso and no_sep not in sep_date:
                sep_date[no_sep] = iso

        still_missing = [s for s in seps if s not in sep_date]
        if still_missing:
            for no_sep, tgl_masuk in (
                db.query(EklaimClaim.no_sep, EklaimClaim.tgl_masuk)
                .filter(
                    EklaimClaim.facility_id == facility_id,
                    EklaimClaim.no_sep.in_(still_missing),
                    EklaimClaim.tgl_masuk != "",
                )
                .all()
            ):
                iso = _to_iso_date(tgl_masuk)
                if iso and no_sep not in sep_date:
                    sep_date[no_sep] = iso

        still_missing = [s for s in seps if s not in sep_date]
        if still_missing:
            for mr in (
                db.query(MedicalRecordCheck)
                .filter(
                    MedicalRecordCheck.facility_id == facility_id,
                    MedicalRecordCheck.no_sep.in_(still_missing),
                )
                .all()
            ):
                meta = mr.extracted_metadata or {}
                iso = _to_iso_date(meta.get("tgl_sep_pdf"))
                if iso and mr.no_sep not in sep_date:
                    sep_date[mr.no_sep] = iso

    out = []
    for f in items:
        dt = sep_date.get(f.no_sep or "", "")
        if dt:
            if t_start and dt < t_start:
                continue
            if t_end and dt > t_end:
                continue
            out.append(f)
        else:
            p = (f.periode or "")[:7]
            if t_start and p and p < t_start[:7]:
                continue
            if t_end and p and p > t_end[:7]:
                continue
            if p:
                out.append(f)
    return out


@router.get("/{kategori}/export")
def export_validations_by_category(
    kategori: str,
    request: Request,
    periode: Optional[str] = None,
    tanggal_awal: Optional[str] = None,
    tanggal_akhir: Optional[str] = None,
    severity: Optional[str] = None,
    status_tindak_lanjut: Optional[str] = None,
    search: Optional[str] = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    q = _query_validation_results(
        db,
        facility_id=current_user.facility_id,
        kategori=kategori,
        periode=periode,
        tanggal_awal=tanggal_awal,
        tanggal_akhir=tanggal_akhir,
        severity=severity,
        status_tindak_lanjut=status_tindak_lanjut,
        search=search,
    )
    items = q.order_by(ValidationResult.id.desc()).limit(5000).all()
    if tanggal_awal or tanggal_akhir:
        items = _filter_validations_by_date_range(
            db, current_user.facility_id, items, tanggal_awal, tanggal_akhir
        )

    seps = {f.no_sep for f in items if f.no_sep}
    claim_by_sep = {}
    visit_by_sep = {}
    if seps:
        claims = (
            db.query(EklaimClaim)
            .filter(
                EklaimClaim.facility_id == current_user.facility_id,
                EklaimClaim.no_sep.in_(list(seps)),
            )
            .all()
        )
        claim_by_sep = {c.no_sep: c for c in claims}
        visits = (
            db.query(VclaimVisit)
            .filter(
                VclaimVisit.facility_id == current_user.facility_id,
                VclaimVisit.no_sep.in_(list(seps)),
            )
            .all()
        )
        visit_by_sep = {v.no_sep: v for v in visits}

    rows = []
    for idx, f in enumerate(items, start=1):
        claim = claim_by_sep.get(f.no_sep)
        visit = visit_by_sep.get(f.no_sep)
        meta = f.metadata_json or {}
        comp_vclaim = ((meta.get("comparison") or {}).get("vclaim") or {})
        rows.append(
            {
                "No": idx,
                "Periode": f.periode or "",
                "Kategori": CATEGORY_LABELS.get(f.kategori, f.kategori),
                "No. SEP": f.no_sep or "",
                "No. RM": f.no_rm or (claim.no_rm if claim else ""),
                "Nama Pasien": f.nama_pasien or (claim.nama_pasien if claim else ""),
                "Jenis Rawat": claim.jenis_rawat if claim else "",
                "Tgl Masuk": claim.tgl_masuk if claim else "",
                "Tgl Pulang": claim.tgl_pulang if claim else "",
                "Tgl SEP (V-Claim)": comp_vclaim.get("tgl_sep") or (visit.tgl_sep if visit else ""),
                "ICD-10 Utama": claim.icd10_utama if claim else "",
                "Kode INA-CBG": claim.kode_inacbg if claim else "",
                "Keparahan": f.tingkat_keparahan or "",
                "Kode Aturan": f.kode_aturan or "",
                "Referensi Regulasi": meta.get("referensi_regulasi", ""),
                "Judul Temuan": f.judul or "",
                "Penjelasan": f.pesan or "",
                "Saran Perbaikan": f.saran_perbaikan or "",
                "Status Tindak Lanjut": f.status_tindak_lanjut or "",
                "Catatan Tindak Lanjut": f.catatan_tindak_lanjut or "",
            }
        )

    label = CATEGORY_LABELS.get(kategori, "Semua Kategori")
    sheet_name = label[:31]
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        df = pd.DataFrame(
            sanitize_excel_rows(rows) or [{"Info": f"Tidak ada temuan validasi pada kategori {label}"}]
        )
        df.to_excel(writer, sheet_name=sheet_name, index=False)
        ws = writer.sheets[sheet_name]
        for col_cells in ws.columns:
            max_len = max(
                len(str(cell.value or "")) for cell in col_cells
            )
            col_letter = col_cells[0].column_letter
            ws.column_dimensions[col_letter].width = min(max(max_len + 3, 12), 55)

    log_audit(
        db,
        facility_id=current_user.facility_id,
        action="EXPORT_VALIDATION_EXCEL",
        resource_type="validation_result",
        resource_id=kategori,
        detail=f"Ekspor Excel kategori {label} ({len(items)} temuan)",
        user_id=current_user.id,
        username=current_user.username,
        ip_address=request.client.host if request.client else "",
    )
    safe_cat = kategori.replace("/", "_")
    period_tag = (
        f"{tanggal_awal}_sd_{tanggal_akhir}"
        if (tanggal_awal and tanggal_akhir and tanggal_awal != tanggal_akhir)
        else (tanggal_awal or tanggal_akhir or periode or "semua")
    )
    fname = sanitize_filename(f"validasi_{safe_cat}_{period_tag}.xlsx")
    return Response(
        content=buf.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@router.get("/{kategori}")
def list_validations_by_category(
    kategori: str,
    periode: Optional[str] = None,
    tanggal_awal: Optional[str] = None,
    tanggal_akhir: Optional[str] = None,
    severity: Optional[str] = None,
    status_tindak_lanjut: Optional[str] = None,
    search: Optional[str] = None,
    limit: int = Query(20, ge=1, le=20),
    offset: int = 0,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    q = _query_validation_results(
        db,
        facility_id=current_user.facility_id,
        kategori=kategori,
        periode=periode,
        tanggal_awal=tanggal_awal,
        tanggal_akhir=tanggal_akhir,
        severity=severity,
        status_tindak_lanjut=status_tindak_lanjut,
        search=search,
    )

    if tanggal_awal or tanggal_akhir:
        all_items = q.order_by(ValidationResult.id.desc()).limit(5000).all()
        filtered = _filter_validations_by_date_range(
            db, current_user.facility_id, all_items, tanggal_awal, tanggal_akhir
        )
        total = len(filtered)
        items = filtered[offset : offset + limit]
    else:
        total = q.count()
        items = q.order_by(ValidationResult.id.desc()).offset(offset).limit(limit).all()

    return {
        "kategori": kategori,
        "label": CATEGORY_LABELS.get(kategori, "Semua Kategori"),
        "total": total,
        "limit": limit,
        "offset": offset,
        "items": [
            {
                "id": f.id,
                "periode": f.periode,
                "kategori": f.kategori,
                "kategori_label": CATEGORY_LABELS.get(f.kategori, f.kategori),
                "tingkat_keparahan": f.tingkat_keparahan,
                "kode_aturan": f.kode_aturan,
                "judul": f.judul,
                "pesan": f.pesan,
                "saran_perbaikan": f.saran_perbaikan,
                "no_sep": f.no_sep,
                "no_rm": f.no_rm,
                "nama_pasien": f.nama_pasien,
                "status_tindak_lanjut": f.status_tindak_lanjut,
                "catatan_tindak_lanjut": f.catatan_tindak_lanjut,
                "metadata_json": f.metadata_json or {},
                "created_at": f.created_at.isoformat() if f.created_at else None,
            }
            for f in items
        ],
    }
