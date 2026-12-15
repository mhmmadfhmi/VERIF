import io
import os
import sys
from pathlib import Path

import openpyxl
import pytest
from fastapi.testclient import TestClient

TEST_DB = Path(__file__).resolve().parent / "test_bpjs_audit.db"
os.environ.setdefault("DATABASE_URL", f"sqlite:///{TEST_DB.as_posix()}")
os.environ.setdefault("UPLOAD_DIR", str(Path(__file__).resolve().parent / "test_uploads"))

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.main import app  # noqa: E402
from app.services.coding_helper import suggest_icd9_for_text  # noqa: E402
from app.services.parsers import is_laporan_tindakan_excel, parse_laporan_tindakan_excel  # noqa: E402


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def _login(client: TestClient, username: str, password: str) -> str:
    res = client.post("/auth/login", json={"username": username, "password": password})
    assert res.status_code == 200, res.text
    return res.json()["access_token"]


def _build_sample_laporan_tindakan_xls_bytes() -> bytes:
    """Build an OOXML workbook (saved as .xls) mirroring RSUD LAPORAN TINDAKAN PER PASIEN."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "LaporanGabPerPasien"

    ws.append([])
    ws.append([None, "RSUD SULTAN SURIANSYAH"])
    ws.append([None, "Jl. Rantauan Darat"])
    ws.append([])
    ws.append([None, "LAPORAN TINDAKAN PER PASIEN"])
    ws.append([None, "CARA BAYAR : BPJS / JKN"])
    ws.append([None, "INSTALASI : Instalasi Rawat Jalan"])
    ws.append([])
    ws.append([None, "PERIODE 1 DESEMBER 2026 S/D 2 DESEMBER 2026"])
    ws.append([])
    ws.append([
        None,
        "No.",
        "NoRM",
        "Nama Pasien",
        "No. Transaksi",
        "No. Pendaftaran",
        None,
        None,
        "Asal Order",
        None,
        "No. SEP",
        None,
        None,
        "Tgl Transaksi",
        None,
        "Tindakan",
        "Tarif",
        None,
        "CaraBayar",
        "Unit / Ruang",
        "Dokter",
        "Tgl Masuk",
        "Tgl Keluar",
    ])

    rows = [
        # SEP 1: Rehab Medik with SWD + Electrical Stimulation + Konsul Dokter + BIAYA OBAT -> missing ICD9 in E-Klaim
        (1, 30480, "NURUL BAITI, NY", "0290R0271226LT001", "Rawat Jalan - SWD/Superlizer/IRR/MWD (Rehab Medik)", 30000, "Instalasi Rehab Medik", "dr. RAMLAH, Sp.KFR"),
        (2, 30480, "NURUL BAITI, NY", "0290R0271226LT001", "Rawat Jalan - Electrical Stimulation (Rehab Medik)", 45000, "Instalasi Rehab Medik", "dr. RAMLAH, Sp.KFR"),
        (3, 30480, "NURUL BAITI, NY", "0290R0271226LT001", "Konsul Dokter Rawat Jalan Dengan Rujukan (Spesialis)", 60000, "Instalasi Rehab Medik", "dr. RAMLAH, Sp.KFR"),
        (4, 30480, "NURUL BAITI, NY", "0290R0271226LT001", "BIAYA OBAT", 25000, "Depo Farmasi", "dr. RAMLAH, Sp.KFR"),
        # SEP 2: USG Abdomen + Konsul -> already coded 88.76 in E-Klaim
        (5, 41111, "BUDI SANTOSO", "0290R0271226LT002", "Pemeriksaan Ultrasonografi - USG Abdomen (Radiologi)", 180000, "Instalasi Radiologi", "dr. RADIOLOGI"),
        (6, 41111, "BUDI SANTOSO", "0290R0271226LT002", "Konsultasi Dokter Spesialis - Dokter Spesialis Dengan rujukan (Urologi)", 60000, "Poli Urologi", "dr. URO"),
        # SEP 3: ONLY BIAYA OBAT and Konsul Dokter -> must be completely excluded
        (7, 52222, "HANYA OBAT KONSUL", "0290R0271226LT003", "Konsul Dokter Rawat Jalan Tanpa Rujukan (Spesialis)", 60000, "Poli Dalam", "dr. A"),
        (8, 52222, "HANYA OBAT KONSUL", "0290R0271226LT003", "BIAYA OBAT", 50000, "Depo Farmasi", "dr. A"),
        # SEP 4: Lab HDL Cholesterol (must map 90.59, NOT 39.95 Hemodialysis) & no E-Klaim claim yet
        (9, 63333, "SITI AMINAH", "0290R0271226LT004", "Kimia Klinik - HDL - Cholesterol (Laboratorium)", 40000, "Laboratorium", "dr. LAB"),
    ]
    for no_i, rm, nama, sep, tind, tarif, unit, dok in rows:
        ws.append([
            None,
            no_i,
            rm,
            nama,
            f"26120100{no_i:02d}",
            f"26120100{no_i:02d}",
            None,
            None,
            "Orderan berasal dari Rawat Jalan",
            None,
            sep,
            None,
            None,
            "2026-12-08 15:20:44",
            None,
            tind,
            tarif,
            None,
            "BPJS / JKN",
            unit,
            dok,
            "01-12-2026 07:41:38",
            "01-12-2026 08:04:21",
        ])
        ws.append([])

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_icd9_short_keyword_word_boundary():
    hdl = suggest_icd9_for_text("Kimia Klinik - HDL - Cholesterol")
    codes = [r["kode"] for r in hdl]
    assert "90.59" in codes
    assert "39.95" not in codes


def test_parse_laporan_tindakan_excludes_obat_and_konsul():
    raw = _build_sample_laporan_tindakan_xls_bytes()
    assert is_laporan_tindakan_excel(raw, "1796794110.xls") is True

    records, errors, stats = parse_laporan_tindakan_excel(raw, "1796794110.xls")
    assert errors == []
    assert stats["total_input_rows"] == 9
    assert stats["excluded_obat_count"] == 2
    assert stats["excluded_konsul_count"] == 3
    assert stats["kept_tindakan_count"] == 4
    assert stats["seps_with_tindakan"] == 3

    by_sep = {r["no_sep"]: r for r in records}
    assert "0290R0271226LT003" not in by_sep
    assert len(by_sep["0290R0271226LT001"]["tindakan_items"]) == 2
    assert by_sep["0290R0271226LT001"]["tindakan_items"][0]["expected_icd9"] == ["93.35"]
    assert by_sep["0290R0271226LT001"]["tindakan_items"][1]["expected_icd9"] == ["93.22"]
    assert by_sep["0290R0271226LT002"]["tindakan_items"][0]["expected_icd9"] == ["88.76"]
    assert by_sep["0290R0271226LT004"]["tindakan_items"][0]["expected_icd9"] == ["90.59"]


def test_upload_laporan_tindakan_and_match_eklaim_icd9(client: TestClient):
    from app.database import SessionLocal
    from app.models import DocumentMatch, EklaimClaim, LaporanTindakan, MedicalRecordCheck, ValidationResult

    periode = "2026-12"
    fid = 1
    db = SessionLocal()
    try:
        db.query(ValidationResult).filter(ValidationResult.periode == periode).delete()
        db.query(EklaimClaim).filter(EklaimClaim.no_sep.like("0290R0271226LT%")).delete()
        db.query(LaporanTindakan).filter(LaporanTindakan.no_sep.like("0290R0271226LT%")).delete()
        db.query(MedicalRecordCheck).filter(MedicalRecordCheck.no_sep.like("0290R0271226LT%")).delete()
        db.query(DocumentMatch).filter(DocumentMatch.no_sep.like("0290R0271226LT%")).delete()

        # SEP 1: E-Klaim has empty ICD-9 -> should become belum_terkoding & trigger UK-002
        db.add(EklaimClaim(
            facility_id=fid,
            periode=periode,
            no_sep="0290R0271226LT001",
            nama_pasien="NURUL BAITI, NY",
            tgl_masuk="2026-12-01",
            tgl_pulang="2026-12-01",
            jenis_rawat="RJ",
            icd10_utama="M54.5",
            icd10_sekunder=[],
            icd9_prosedur=[],
            kode_inacbg="Q-5-44-0",
            severity_level="I",
            tarif_inacbg=180000,
            tarif_rs=135000,
        ))
        # SEP 2: E-Klaim already coded 88.76 -> sudah_terkoding, NO UK-002
        db.add(EklaimClaim(
            facility_id=fid,
            periode=periode,
            no_sep="0290R0271226LT002",
            nama_pasien="BUDI SANTOSO",
            tgl_masuk="2026-12-01",
            tgl_pulang="2026-12-01",
            jenis_rawat="RJ",
            icd10_utama="K80.2",
            icd10_sekunder=[],
            icd9_prosedur=["88.76"],
            kode_inacbg="Q-5-44-0",
            severity_level="I",
            tarif_inacbg=250000,
            tarif_rs=240000,
        ))
        # SEP 3: Only obat + konsul in laporan tindakan -> NO UK-002
        db.add(EklaimClaim(
            facility_id=fid,
            periode=periode,
            no_sep="0290R0271226LT003",
            nama_pasien="HANYA OBAT KONSUL",
            tgl_masuk="2026-12-01",
            tgl_pulang="2026-12-01",
            jenis_rawat="RJ",
            icd10_utama="I10",
            icd10_sekunder=[],
            icd9_prosedur=[],
            kode_inacbg="Q-5-44-0",
            severity_level="I",
            tarif_inacbg=150000,
            tarif_rs=110000,
        ))
        db.commit()
    finally:
        db.close()

    tok = _login(client, "admin", "admin123")
    headers = {"Authorization": f"Bearer {tok}"}

    raw = _build_sample_laporan_tindakan_xls_bytes()
    up_res = client.post(
        "/uploads",
        headers=headers,
        data={"periode": periode, "source_system": "auto", "auto_process": "true"},
        files={"files": ("1796794110.xls", raw, "application/vnd.ms-excel")},
    )
    assert up_res.status_code == 200, up_res.text
    uploaded_batch = up_res.json()["uploaded"][0]
    assert uploaded_batch["source_system"] == "laporan_tindakan"

    match_res = client.get(
        "/validations/underklaim/tindakan-match?tanggal_awal=2026-12-01&tanggal_akhir=2026-12-02&search=0290R0271226LT",
        headers=headers,
    )
    assert match_res.status_code == 200, match_res.text
    body = match_res.json()
    summary = body["summary"]
    assert summary["total_sep"] == 3
    assert summary["excluded_obat"] == 1
    assert summary["excluded_konsul"] == 2
    assert summary["belum_terkoding"] == 1
    assert summary["sudah_terkoding"] == 1
    assert summary["belum_ada_eklaim"] == 1

    by_sep = {r["no_sep"]: r for r in body["items"]}
    assert by_sep["0290R0271226LT001"]["status_icd9"] == "belum_terkoding"
    assert set(by_sep["0290R0271226LT001"]["missing_icd9"]) == {"93.35", "93.22"}
    assert by_sep["0290R0271226LT002"]["status_icd9"] == "sudah_terkoding"
    assert by_sep["0290R0271226LT004"]["status_icd9"] == "belum_ada_eklaim"

    uk_res = client.get(f"/validations/underklaim?periode={periode}&search=0290R0271226LT", headers=headers)
    assert uk_res.status_code == 200, uk_res.text
    uk2_seps = {x["no_sep"]: x for x in uk_res.json()["items"] if x["kode_aturan"] == "UK-002"}
    assert "0290R0271226LT001" in uk2_seps
    assert "BIAYA OBAT" not in uk2_seps["0290R0271226LT001"]["pesan"]
    assert "Konsul Dokter" not in uk2_seps["0290R0271226LT001"]["pesan"]
    assert "0290R0271226LT002" not in uk2_seps
    assert "0290R0271226LT003" not in uk2_seps

    exp_res = client.get(
        f"/validations/underklaim/tindakan-match/export?periode={periode}",
        headers=headers,
    )
    assert exp_res.status_code == 200
    assert "spreadsheetml.sheet" in exp_res.headers.get("content-type", "")
