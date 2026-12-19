from pathlib import Path
from typing import Optional
import pandas as pd
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import String, and_, case, cast, exists, func, or_
from sqlalchemy.orm import Session, defer

from app.database import get_db
from app.models import EklaimClaim, MedicalRecordCheck, UploadBatch, User, VclaimVisit
from app.schemas import (
    VclaimDuplicateCheckRequest,
    VclaimImportRequest,
    VclaimPreviewRequest,
)
from app.security import decrypt_file, require_roles
from app.services.audit_service import log_audit
from app.services.batch_processor import process_upload_batch
from app.services.parsers import (
    VCLAIM_CANONICAL_FIELDS,
    detect_vclaim_column_mapping,
    parse_vclaim_excel,
    read_vclaim_dataframe,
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
        df, source_meta = read_vclaim_dataframe(raw, batch.filename, password=password)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=400,
            detail=f"Gagal membaca file Excel: {exc}",
        ) from exc

    columns = list(df.columns)
    detected = batch.column_mapping or detect_vclaim_column_mapping(
        columns, prefer_sep=source_meta.get("prefer_sep", "rj")
    )
    preview_rows = [
        {str(k): ("" if pd.isna(v) else str(v)) for k, v in row.items()}
        for _, row in df.head(5).iterrows()
    ]
    return {
        "batch_id": batch.id,
        "filename": batch.filename,
        "source_format": source_meta.get("source_format", "vclaim"),
        "default_jenis_pelayanan": source_meta.get("default_jenis_pelayanan", ""),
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


@router.post("/check-duplicates/{batch_id}")
def check_vclaim_duplicates(
    batch_id: int,
    payload: VclaimDuplicateCheckRequest,
    current_user: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
):
    batch = db.query(UploadBatch).filter(
        UploadBatch.id == batch_id,
        UploadBatch.facility_id == current_user.facility_id,
    ).first()
    if not batch or batch.file_type not in {"excel", "csv"}:
        raise HTTPException(status_code=404, detail="Batch Excel/CSV V-Claim tidak ditemukan.")

    raw = decrypt_file(Path(batch.encrypted_path))
    try:
        visits, _errors, _mapping, _cols = parse_vclaim_excel(
            raw,
            batch.filename,
            custom_mapping=payload.column_mapping,
            password=payload.excel_password or "",
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=400, detail=f"Gagal membaca file Excel: {exc}"
        ) from exc

    by_sep: dict = {}
    for v in visits:
        sep = (v.get("no_sep") or "").strip()
        if sep:
            by_sep[sep] = v
    seps = list(by_sep.keys())

    existing_visit: dict = {}
    existing_koding: set = set()
    for i in range(0, len(seps), 500):
        chunk = seps[i : i + 500]
        for row in (
            db.query(VclaimVisit.no_sep, VclaimVisit.nama_pasien, VclaimVisit.no_rm, VclaimVisit.poli_tujuan)
            .filter(
                VclaimVisit.facility_id == current_user.facility_id,
                VclaimVisit.no_sep.in_(chunk),
            )
            .all()
        ):
            existing_visit[row[0]] = row
        for (sep,) in (
            db.query(MedicalRecordCheck.no_sep)
            .filter(
                MedicalRecordCheck.facility_id == current_user.facility_id,
                MedicalRecordCheck.no_sep.in_(chunk),
            )
            .distinct()
            .all()
        ):
            existing_koding.add(sep)

    duplicate_seps = [s for s in seps if s in existing_visit]
    with_koding = sum(1 for s in duplicate_seps if s in existing_koding)
    max_samples = 25
    samples = []
    for sep in duplicate_seps[:max_samples]:
        old = existing_visit[sep]
        if old is None:
            continue
        samples.append(
            {
                "no_sep": sep,
                "nama_pasien": old[1] or (by_sep[sep].get("nama_pasien") or ""),
                "no_rm": old[2] or (by_sep[sep].get("no_rm") or ""),
                "poli": old[3] or (by_sep[sep].get("poli_tujuan") or ""),
                "in_koding": sep in existing_koding,
            }
        )
    return {
        "total_seps": len(seps),
        "duplicate_seps": len(duplicate_seps),
        "with_koding": with_koding,
        "samples": samples,
        "has_more": len(duplicate_seps) > max_samples,
    }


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
        duplicate_action=payload.duplicate_action or "overwrite",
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
    poli: Optional[str] = None,
    status_monitoring: Optional[str] = None,
    search: Optional[str] = None,
    sort_by: str = "id",
    sort_dir: str = "desc",
    limit: int = Query(500, le=5000),
    offset: int = 0,
    current_user: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
):
    base_q = db.query(VclaimVisit).filter(VclaimVisit.facility_id == current_user.facility_id)
    if periode:
        base_q = base_q.filter(VclaimVisit.periode == periode)
    if bulan:
        base_q = base_q.filter(
            or_(
                VclaimVisit.tgl_sep.like(f"{bulan.strip()}-%"),
                and_(VclaimVisit.tgl_sep == "", VclaimVisit.periode == bulan.strip()),
            )
        )
    if tanggal:
        base_q = base_q.filter(VclaimVisit.tgl_sep == tanggal.strip())
    if tanggal_awal:
        base_q = base_q.filter(VclaimVisit.tgl_sep != "", VclaimVisit.tgl_sep >= tanggal_awal.strip())
    if tanggal_akhir:
        base_q = base_q.filter(VclaimVisit.tgl_sep != "", VclaimVisit.tgl_sep <= tanggal_akhir.strip())
    if jenis_pelayanan and jenis_pelayanan != "all":
        jp = jenis_pelayanan.strip()
        if jp.upper() in {"RI", "RAWAT INAP"}:
            base_q = base_q.filter(VclaimVisit.jenis_pelayanan.in_(["RI", "Rawat Inap"]))
        elif jp.upper() in {"RJ", "RAWAT JALAN"}:
            base_q = base_q.filter(VclaimVisit.jenis_pelayanan.in_(["RJ", "Rawat Jalan"]))
        else:
            base_q = base_q.filter(VclaimVisit.jenis_pelayanan == jp)
    if search:
        like = f"%{search.strip()}%"
        base_q = base_q.filter(
            or_(
                VclaimVisit.no_sep.ilike(like),
                VclaimVisit.nama_pasien.ilike(like),
                VclaimVisit.no_kartu.ilike(like),
                VclaimVisit.diagnosa_awal.ilike(like),
                VclaimVisit.poli_tujuan.ilike(like),
            )
        )
    available_polis = sorted(
        {
            str(p).strip()
            for (p,) in base_q.with_entities(VclaimVisit.poli_tujuan)
            .filter(VclaimVisit.poli_tujuan.isnot(None), VclaimVisit.poli_tujuan != "")
            .distinct()
            .all()
            if p and str(p).strip()
        },
        key=lambda s: s.lower(),
    )
    if poli and poli != "all":
        base_q = base_q.filter(VclaimVisit.poli_tujuan.ilike(f"%{poli.strip()}%"))

    in_eklaim_cond = exists().where(
        and_(
            EklaimClaim.facility_id == VclaimVisit.facility_id,
            EklaimClaim.no_sep == VclaimVisit.no_sep,
        )
    )
    in_koding_cond = exists().where(
        and_(
            MedicalRecordCheck.facility_id == VclaimVisit.facility_id,
            MedicalRecordCheck.no_sep == VclaimVisit.no_sep,
        )
    )

    dialect_name = db.bind.dialect.name if db.bind is not None else "sqlite"
    if dialect_name == "sqlite":
        sumber_expr = func.coalesce(
            func.json_extract(VclaimVisit.raw_data, "$._sumber_import"),
            "",
        )
        from_vclaim_cond = or_(
            func.coalesce(func.json_extract(VclaimVisit.raw_data, "$._from_vclaim"), 0) == 1,
            and_(
                func.json_extract(VclaimVisit.raw_data, "$.NOSEP").isnot(None),
                sumber_expr != "simgos",
            ),
        )
    else:
        raw_txt = func.coalesce(cast(VclaimVisit.raw_data, String), "")
        sumber_expr = case(
            (raw_txt.like('%"_sumber_import": "simgos+vclaim"%'), "simgos+vclaim"),
            (raw_txt.like('%"_sumber_import": "simgos"%'), "simgos"),
            (raw_txt.like('%"_sumber_import": "vclaim"%'), "vclaim"),
            else_="",
        )
        from_vclaim_cond = or_(
            raw_txt.like('%"_from_vclaim": true%'),
            and_(
                raw_txt.like('%"NOSEP"%'),
                ~raw_txt.like('%"_sumber_import": "simgos"%'),
            ),
        )

    terkirim_cond = or_(in_eklaim_cond, from_vclaim_cond)
    terkoding_cond = and_(~terkirim_cond, in_koding_cond)
    belum_cond = and_(~terkirim_cond, ~in_koding_cond)

    summary_row = (
        base_q.with_entities(
            func.count(VclaimVisit.id),
            func.coalesce(func.sum(case((terkirim_cond, 1), else_=0)), 0),
            func.coalesce(func.sum(case((terkoding_cond, 1), else_=0)), 0),
            func.coalesce(func.sum(case((belum_cond, 1), else_=0)), 0),
        )
        .one()
    )
    summary = {
        "total": int(summary_row[0] or 0),
        "terkirim": int(summary_row[1] or 0),
        "terkoding": int(summary_row[2] or 0),
        "belum_terkoding": int(summary_row[3] or 0),
    }

    norm_status = (status_monitoring or "").strip().lower()
    if norm_status == "terkirim":
        q = base_q.filter(terkirim_cond)
        total = summary["terkirim"]
    elif norm_status in {"terkoding", "koding"}:
        q = base_q.filter(terkoding_cond)
        total = summary["terkoding"]
    elif norm_status in {"belum_terkoding", "belum"}:
        q = base_q.filter(belum_cond)
        total = summary["belum_terkoding"]
    else:
        q = base_q
        total = summary["total"]

    status_rank_expr = case((terkirim_cond, 3), (terkoding_cond, 2), else_=1)
    allowed_sort = {
        "id": VclaimVisit.id,
        "no_sep": VclaimVisit.no_sep,
        "no_kartu": VclaimVisit.no_kartu,
        "nama_pasien": VclaimVisit.nama_pasien,
        "jenis_pelayanan": VclaimVisit.jenis_pelayanan,
        "tgl_sep": VclaimVisit.tgl_sep,
        "poli_tujuan": VclaimVisit.poli_tujuan,
        "status_monitoring": status_rank_expr,
        "biaya_diajukan": VclaimVisit.biaya_diajukan,
    }
    sort_col = allowed_sort.get(sort_by, VclaimVisit.id)
    q = q.order_by(sort_col.asc() if sort_dir == "asc" else sort_col.desc())
    rows = (
        q.with_entities(
            VclaimVisit,
            in_eklaim_cond.label("in_eklaim"),
            in_koding_cond.label("in_koding"),
            from_vclaim_cond.label("from_vclaim"),
            sumber_expr.label("sumber_import"),
        )
        .options(defer(VclaimVisit.raw_data))
        .offset(offset)
        .limit(limit)
        .all()
    )

    items = []
    for v, in_eklaim, in_koding, from_vclaim, sumber_val in rows:
        b_ek = bool(in_eklaim)
        b_kd = bool(in_koding)
        b_vc = bool(from_vclaim)
        if b_ek or b_vc:
            st_code = "terkirim"
            st_label = "Terkirim"
            if b_ek and b_vc:
                st_source = "E-Klaim & V-Claim"
            elif b_ek:
                st_source = "E-Klaim"
            else:
                st_source = "V-Claim"
        elif b_kd:
            st_code = "terkoding"
            st_label = "Terkoding"
            st_source = "Koding"
        else:
            st_code = "belum_terkoding"
            st_label = "Belum Terkoding"
            st_source = "Belum ada di Koding / E-Klaim"

        sumber_str = str(sumber_val or "").strip()
        if not sumber_str:
            sumber_str = "vclaim" if b_vc else "manual"

        items.append(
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
                "status_monitoring": st_code,
                "status_monitoring_label": st_label,
                "status_monitoring_sumber": st_source,
                "in_koding": b_kd,
                "in_eklaim": b_ek,
                "from_vclaim": b_vc,
                "sumber_import": sumber_str,
            }
        )

    return {
        "total": total,
        "summary": summary,
        "available_polis": available_polis,
        "items": items,
    }
