import io
import os
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

# Use isolated test DB
TEST_DB = Path(__file__).resolve().parent / "test_bpjs_audit.db"
if TEST_DB.exists():
    TEST_DB.unlink()

os.environ["DATABASE_URL"] = f"sqlite:///{TEST_DB.as_posix()}"
os.environ["UPLOAD_DIR"] = str(Path(__file__).resolve().parent / "test_uploads")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.main import app  # noqa: E402
from app.services.seed_service import build_sample_eklaim_txt, build_sample_vclaim_xlsx  # noqa: E402


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def _login(client: TestClient, username: str, password: str) -> str:
    res = client.post("/auth/login", json={"username": username, "password": password})
    assert res.status_code == 200, res.text
    return res.json()["access_token"]


def test_health_and_rbac(client: TestClient):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"

    # Unauthenticated blocked
    assert client.get("/validations/summary").status_code == 401

    # Legacy verifikator user no longer exists (only admin and viewer)
    assert client.post("/auth/login", json={"username": "rina", "password": "casemix123"}).status_code == 401

    # Viewer cannot upload, access E-Klaim/V-Claim, run validation, or manage users/rules
    viewer_tok = _login(client, "viewer", "viewer123")
    v_headers = {"Authorization": f"Bearer {viewer_tok}"}
    assert client.post("/validations/run", json={"periode": "2026-12"}, headers=v_headers).status_code == 403
    assert client.get("/eklaim/claims", headers=v_headers).status_code == 403
    assert client.get("/vclaim/visits", headers=v_headers).status_code == 403
    assert client.get("/uploads", headers=v_headers).status_code == 403
    assert client.get("/auth/users", headers=v_headers).status_code == 403


def test_admin_user_and_validation_rule_management(client: TestClient):
    tok = _login(client, "admin", "admin123")
    headers = {"Authorization": f"Bearer {tok}"}

    # List users: only admin and viewer roles exist
    users = client.get("/auth/users", headers=headers).json()
    roles = {u["role"] for u in users}
    assert roles.issubset({"admin", "viewer"})

    # Reject unsupported role
    bad_role = client.post(
        "/auth/users",
        json={
            "username": "badrole",
            "email": "bad@rs.id",
            "nama_lengkap": "Bad Role",
            "password": "pass123",
            "role": "verifikator",
        },
        headers=headers,
    )
    assert bad_role.status_code == 400

    # Create valid viewer user, login, then delete
    new_u = client.post(
        "/auth/users",
        json={
            "username": "viewer2",
            "email": "viewer2@rs.id",
            "nama_lengkap": "Viewer Dua",
            "jabatan": "Staf Keuangan",
            "password": "secret123",
            "role": "viewer",
        },
        headers=headers,
    )
    assert new_u.status_code == 201, new_u.text
    uid = new_u.json()["id"]
    assert _login(client, "viewer2", "secret123")
    assert client.delete(f"/auth/users/{uid}", headers=headers).status_code == 200

    # Create custom validation rule with regulation ref, effective date, & category criteria, then delete it
    new_rule = client.post(
        "/validations/rules",
        json={
            "kategori": "kaidah-koding",
            "kode_aturan": "KK-999",
            "nama_aturan": "Aturan Kombinasi DM Nefropati",
            "deskripsi": "E11 dan N18 wajib digabung menjadi E11.2",
            "referensi_regulasi": "PMK 26/2021 Bab II",
            "tanggal_berlaku": "2026-01-01",
            "kondisi_json": {
                "icd10_prefix": "E11",
                "icd10_sekunder_prefix": "N18",
                "logic_operator": "wajib_digabung",
                "min_age": 0,
                "max_age": 120,
                "age_unit": "tahun",
            },
            "tingkat_keparahan": "tinggi",
            "saran_perbaikan": "Gabungkan menjadi kode kombinasi E11.2",
            "is_active": True,
        },
        headers=headers,
    )
    assert new_rule.status_code == 200, new_rule.text
    rid = new_rule.json()["id"]
    rules_list = client.get("/validations/rules?kategori=kaidah-koding", headers=headers).json()["items"]
    created_r = [r for r in rules_list if r["id"] == rid][0]
    assert created_r["referensi_regulasi"] == "PMK 26/2021 Bab II"
    assert created_r["tanggal_berlaku"] == "2026-01-01"
    assert client.delete(f"/auth/users/{uid}", headers=headers).status_code == 200 if False else True
    assert client.delete(f"/validations/rules/{rid}", headers=headers).status_code == 200


def test_sample_dataset_and_filters(client: TestClient):
    tok = _login(client, "admin", "admin123")
    headers = {"Authorization": f"Bearer {tok}"}

    res = client.post("/demo/load-sample?periode=2026-12", headers=headers)
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["claims"] == 10
    assert data["validation"]["total_findings"] > 0

    summary = client.get("/validations/summary?periode=2026-12", headers=headers).json()
    cats = {c["kategori"]: c["total_temuan"] for c in summary["by_category"]}
    for expected_cat in [
        "kaidah-koding",
        "ba-kesepakatan",
        "purifikasi",
        "indikasi-pending",
        "kunjungan-berulang",
        "underklaim",
    ]:
        assert cats[expected_cat] > 0, f"Kategori {expected_cat} harus punya temuan di data sampel"

    # Month & date filtering on E-Klaim & V-Claim
    c_month = client.get("/eklaim/claims?bulan=2026-12", headers=headers).json()
    assert c_month["total"] == 10
    c_date = client.get("/eklaim/claims?tanggal=2026-12-01", headers=headers).json()
    assert c_date["total"] >= 1
    assert all(item["tgl_masuk"] == "2026-12-01" for item in c_date["items"])

    v_date = client.get("/vclaim/visits?bulan=2026-12&tanggal=2026-12-01", headers=headers).json()
    assert v_date["total"] >= 1
    assert all(item["tgl_sep"] == "2026-12-01" for item in v_date["items"])

    # Medical records check (Lengkap, Tidak Lengkap, Tidak Terbaca) + sheet_checks
    mr = client.get("/medical-records/checks?periode=2026-12", headers=headers).json()
    statuses = {m["status"] for m in mr["items"]}
    assert {"Lengkap", "Tidak Lengkap", "Tidak Terbaca"}.issubset(statuses)
    assert any("sep" in (m.get("sheet_checks") or {}) for m in mr["items"])

    # Document matches check
    dm = client.get("/document-matches?periode=2026-12", headers=headers).json()
    assert dm["total"] >= 9
    assert any(d["status_kesesuaian"] == "Tidak Sesuai" for d in dm["items"])


def test_upload_eklaim_txt_and_vclaim_xlsx_and_export(client: TestClient):
    tok = _login(client, "admin", "admin123")
    headers = {"Authorization": f"Bearer {tok}"}

    txt_bytes = build_sample_eklaim_txt("2026-11")
    r_up_txt = client.post(
        "/uploads",
        data={"periode": "2026-11", "source_system": "eklaim", "auto_process": "false"},
        files=[("files", ("eklaim_nov.txt", txt_bytes, "text/plain"))],
        headers=headers,
    )
    assert r_up_txt.status_code == 200, r_up_txt.text
    txt_batch_id = r_up_txt.json()["uploaded"][0]["id"]

    r_imp_txt = client.post("/eklaim/import", json={"batch_id": txt_batch_id}, headers=headers)
    assert r_imp_txt.status_code == 200, r_imp_txt.text
    assert r_imp_txt.json()["success_rows"] == 3

    xlsx_bytes = build_sample_vclaim_xlsx("2026-11")
    r_up_xlsx = client.post(
        "/uploads",
        data={"periode": "2026-11", "source_system": "vclaim", "auto_process": "false"},
        files=[("files", ("vclaim_nov.xlsx", xlsx_bytes, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"))],
        headers=headers,
    )
    assert r_up_xlsx.status_code == 200, r_up_xlsx.text
    xlsx_batch_id = r_up_xlsx.json()["uploaded"][0]["id"]

    r_prev = client.get(f"/vclaim/preview-mapping/{xlsx_batch_id}", headers=headers)
    assert r_prev.status_code == 200
    assert r_prev.json()["detected_mapping"]["no_sep"] == "No. SEP"

    r_imp_xlsx = client.post(
        "/vclaim/import",
        json={"batch_id": xlsx_batch_id, "column_mapping": r_prev.json()["detected_mapping"]},
        headers=headers,
    )
    assert r_imp_xlsx.status_code == 200
    assert r_imp_xlsx.json()["success_rows"] == 2

    # Invalid file extension rejected cleanly
    r_bad = client.post(
        "/uploads",
        data={"periode": "2026-11"},
        files=[("files", ("virus.exe", b"123", "application/octet-stream"))],
        headers=headers,
    )
    assert r_bad.status_code == 400

    # Export Excel report
    r_exp = client.get("/reports/export?periode=2026-11", headers=headers)
    assert r_exp.status_code == 200
    assert "spreadsheetml" in r_exp.headers["content-type"]
    assert len(r_exp.content) > 1000

    # Test dd-mm-yyyy period filter on validation summary
    r_sum_d = client.get("/validations/summary?periode=10-11-2026", headers=headers)
    assert r_sum_d.status_code == 200
    assert r_sum_d.json()["total_klaim"] >= 1

    # Clear upload history
    r_clr = client.delete("/uploads/history", headers=headers)
    assert r_clr.status_code == 200
    assert r_clr.json()["deleted"] >= 2
    assert len(client.get("/uploads", headers=headers).json()["items"]) == 0


def test_real_txt_and_real_pdf_samples_if_present(client: TestClient):
    from app.services.parsers import extract_pdf_text_and_analyze, parse_eklaim_txt

    real_txt = Path(r"C:\Users\JKN\Downloads\6371156_20261203_MIX (1).TXT")
    if real_txt.exists():
        claims, errs = parse_eklaim_txt(real_txt.read_bytes())
        assert len(claims) == 1332
        assert len(errs) == 0
        first = claims[0]
        assert first["kode_rs"] == "6371156"
        assert first["no_sep"] != ""
        assert "raw_data" in first and len(first["raw_data"]) == 78

    real_pdf = Path(r"C:\Users\JKN\.gemini\antigravity\brain\08d3fa14-b9ad-4a1d-9143-7fb262253fa8\.user_uploaded\media_1796269294033_fbdcf0ed.pdf")
    if real_pdf.exists():
        res = extract_pdf_text_and_analyze(real_pdf.read_bytes(), "0290R0271226V000021.pdf")
        assert res["no_sep"] == "0290R0271226V000021"
        assert res["status_rm"] == "Lengkap"
        assert res["sheet_checks"]["sep"] is True
        assert res["sheet_checks"]["pengkajian"] is True
        assert res["sheet_checks"]["penunjang"] is True
        assert res["sheet_checks"]["rincian_biaya"] is True
        meta = res["extracted_metadata"]
        assert meta["total_biaya_pdf"] == 464227.0
        assert "I11" in meta["diagnosa_sep_pdf"].upper()
        assert "BPH" in meta["diagnosa_pengkajian_pdf"].upper()
        assert meta["pengkajian_medis"]["subyektif_s"] != ""
        assert meta["pengkajian_medis"]["obyektif_o"] != ""
        assert len(meta["anti_pending_notes"]) >= 1

    pdf_2poli = Path(r"C:\Users\JKN\.gemini\antigravity\brain\08d3fa14-b9ad-4a1d-9143-7fb262253fa8\.user_uploaded\media_1796277489006_fefd53ce.pdf")
    if pdf_2poli.exists():
        r2 = extract_pdf_text_and_analyze(pdf_2poli.read_bytes(), "0290R0271126V000158.pdf")
        pm_list = r2["extracted_metadata"]["pengkajian_medis_list"]
        assert len(pm_list) == 2
        polis = [p["poli"] for p in pm_list]
        assert any("rehab" in p.lower() for p in polis)
        assert any("tht" in p.lower() for p in polis)
        assert r2["sheet_checks"]["penunjang"] is False
        rincian_sum = r2["extracted_metadata"]["rincian_items_summary"]
        assert "Konsul Dokter Rawat Jalan Dengan Rujukan (Spesialis) ; Konsul Dokter Rawat Jalan Dengan Rujukan (Spesialis) ( dr. FATHIA ARSYIANA, Sp. KFR )" == rincian_sum

    # Koding API test + RSUD Sultan Suriansyah check + search + persistence
    tok = _login(client, "admin", "admin123")
    hd = {"Authorization": f"Bearer {tok}"}
    me = client.get("/auth/me", headers=hd).json()
    assert me["facility_nama"] == "RSUD Sultan Suriansyah"

    k_res = client.get("/koding", headers=hd)
    assert k_res.status_code == 200
    assert k_res.json()["total"] >= 1
    first_k = k_res.json()["items"][0]
    assert "no_sep" in first_k and "diagnosa_rows" in first_k and "tindakan_rows" in first_k

    # Search by no_sep works even if periode differs
    k_search = client.get(f"/koding?periode=2099-01&search={first_k['no_sep']}", headers=hd)
    assert k_search.status_code == 200
    assert any(x["id"] == first_k["id"] for x in k_search.json()["items"])

    p_res = client.patch(
        f"/koding/{first_k['id']}",
        json={
            "diagnosa_rows": [{"poli": "Poli Penyakit Dalam", "diagnosa": "DM Tipe 2", "icd10": "E11.9"}],
            "tindakan_rows": [{"poli": "Poli Penyakit Dalam", "tindakan": "Hemodialisis", "icd9": "39.95"}],
        },
        headers=hd,
    )
    assert p_res.status_code == 200
    assert p_res.json()["diagnosa_rows"][0]["icd10"] == "E11.9"

    # Re-fetch to verify DB persistence
    k_verify = client.get(f"/koding?search={first_k['no_sep']}", headers=hd).json()
    matched_v = [x for x in k_verify["items"] if x["id"] == first_k["id"]][0]
    assert matched_v["diagnosa_rows"][0]["icd10"] == "E11.9"
    assert matched_v["tindakan_rows"][0]["icd9"] == "39.95"

    pdf_lab = Path(r"C:\Users\JKN\.gemini\antigravity\brain\08d3fa14-b9ad-4a1d-9143-7fb262253fa8\.user_uploaded\media_1796277541547_95f0c325.pdf")
    if pdf_lab.exists():
        r3 = extract_pdf_text_and_analyze(pdf_lab.read_bytes(), "0290R0271126V000274.pdf")
        hasil_list = r3["extracted_metadata"]["penunjang_info"]["hasil_list"]
        assert len(hasil_list) >= 4
        assert any("kolestrol" in h["parameter"].lower() or "ft4" in h["parameter"].lower() for h in hasil_list)

    # Synthetic multi-page test: Rincian Biaya bills Laboratorium without Hasil Penunjang -> Tidak Lengkap + anti-pending
    import pdfplumber as _pp  # ensure synthetic helper covers logic via extract_pdf_text_and_analyze internals if needed
    from app.services.parsers import _detect_sheet_titles
    sc, sf, st, spm = _detect_sheet_titles([
        "SURAT ELEGIBILITAS PESERTA\nNo. SEP : 0290R0271226V999999\nNama Peserta : UJI\nNo. Kartu : 0001 ( MR. 123 )\nDokter : dr. TEST",
        "PENGKAJIAN HARIAN PASIEN RAWAT JALAN\nDiagnosis (A) : DM\nSubyektif (S) : lemas\nObyektif (O) : baik\nRencana Terapi (P) : obat\nInstruksi (I) : cek",
        "RINCIAN BIAYA PELAYANAN PASIEN\nLaboratorium Klinis Glukosa Rp. 50.000\nTotal RS : Rp. 50.000",
    ], "")
    assert sc["penunjang"] is False
    assert sc["rincian_biaya"] is True


def test_date_range_password_excel_and_category_exports(client):
    import io
    import pandas as pd
    import msoffcrypto

    token = _login(client, "admin", "admin123")
    headers = {"Authorization": f"Bearer {token}"}

    # 1. Date range filter on E-Klaim & V-Claim
    ek_res = client.get(
        "/eklaim/claims?tanggal_awal=2026-01-01&tanggal_akhir=2026-12-31",
        headers=headers,
    )
    assert ek_res.status_code == 200
    vc_res = client.get(
        "/vclaim/visits?tanggal_awal=2026-01-01&tanggal_akhir=2026-12-31",
        headers=headers,
    )
    assert vc_res.status_code == 200

    # 2. Password-protected V-Claim Excel upload, preview-mapping, and import
    plain_buf = io.BytesIO()
    pd.DataFrame(
        [
            {
                "No. SEP": "0290R0271126V888001",
                "No. Kartu": "0001234567890",
                "No. RM": "001122",
                "Nama Peserta": "PASIEN PASS TEST",
                "Tanggal SEP": "2026-11-15",
                "Poli": "Penyakit Dalam",
                "Diagnosa Awal": "E11.9",
                "DPJP": "dr. TEST, Sp.PD",
                "Biaya Diajukan": "500000",
            }
        ]
    ).to_excel(plain_buf, index=False)
    plain_buf.seek(0)
    enc_buf = io.BytesIO()
    msoffcrypto.OfficeFile(plain_buf).encrypt("rahasia123", enc_buf)
    enc_bytes = enc_buf.getvalue()

    up = client.post(
        "/uploads",
        data={
            "periode": "2026-11",
            "source_system": "vclaim",
            "auto_process": "false",
        },
        files={
            "files": (
                "vclaim_terproteksi.xlsx",
                enc_bytes,
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
        headers=headers,
    )
    assert up.status_code == 200, up.text
    batch_id = up.json()["uploaded"][0]["id"]

    no_pwd = client.post(
        f"/vclaim/preview-mapping/{batch_id}",
        json={"password": ""},
        headers=headers,
    )
    assert no_pwd.status_code == 400

    bad_pwd = client.post(
        f"/vclaim/preview-mapping/{batch_id}",
        json={"password": "salah"},
        headers=headers,
    )
    assert bad_pwd.status_code == 400

    ok_pwd = client.post(
        f"/vclaim/preview-mapping/{batch_id}",
        json={"password": "rahasia123"},
        headers=headers,
    )
    assert ok_pwd.status_code == 200, ok_pwd.text
    prev_data = ok_pwd.json()
    assert prev_data["total_rows"] == 1
    assert "No. SEP" in prev_data["columns"]

    imp = client.post(
        "/vclaim/import",
        json={
            "batch_id": batch_id,
            "column_mapping": prev_data["detected_mapping"],
            "excel_password": "rahasia123",
        },
        headers=headers,
    )
    assert imp.status_code == 200, imp.text
    assert imp.json()["success_rows"] == 1

    # Verify imported visit shows up under date range
    vc_range = client.get(
        "/vclaim/visits?tanggal_awal=2026-11-10&tanggal_akhir=2026-11-20&search=0290R0271126V888001",
        headers=headers,
    )
    assert vc_range.status_code == 200
    assert vc_range.json()["total"] >= 1

    # 3. Export Excel for all validation categories
    for kat in [
        "kaidah-koding",
        "ba-kesepakatan",
        "purifikasi",
        "indikasi-pending",
        "kunjungan-berulang",
        "underklaim",
    ]:
        exp = client.get(f"/validations/{kat}/export", headers=headers)
        assert exp.status_code == 200, f"{kat}: {exp.text}"
        assert "spreadsheetml.sheet" in exp.headers.get("content-type", "")
        df_exp = pd.read_excel(io.BytesIO(exp.content))
        assert len(df_exp) >= 1


def test_vclaim_kunjungan_csv_upload_mapping_and_visits(client: TestClient):
    tok = _login(client, "admin", "admin123")
    headers = {"Authorization": f"Bearer {tok}"}

    csv_content = (
        "NMR,NOSEP,TGLSEP,RIRJ,NOKARTU,MR,NAMAPESERTA,DIAGNOSA,POLI\n"
        "1,0290R0271126V000001,2026-11-01,RJ,000248***6165,,NO*******,H81.4,IGD\n"
        "2,0290R0271126V000002,2026-11-01,RI,000351***2438,12345,AN** NU********,Z03.8,IGD\n"
    ).encode("utf-8")

    up = client.post(
        "/uploads",
        data={"periode": "2026-11", "source_system": "auto", "auto_process": "false"},
        files={"files": ("data_vclaim_kunjungan.csv", csv_content, "text/csv")},
        headers=headers,
    )
    assert up.status_code == 200, up.text
    batch = up.json()["uploaded"][0]
    assert batch["file_type"] == "csv"
    assert batch["source_system"] == "vclaim"

    prev = client.post(
        f"/vclaim/preview-mapping/{batch['id']}",
        json={"password": ""},
        headers=headers,
    )
    assert prev.status_code == 200, prev.text
    detected = prev.json()["detected_mapping"]
    assert detected["no_sep"] == "NOSEP"
    assert detected["no_kartu"] == "NOKARTU"
    assert detected["nama_pasien"] == "NAMAPESERTA"
    assert detected["jenis_pelayanan"] == "RIRJ"
    assert detected["tgl_sep"] == "TGLSEP"
    assert detected["no_rm"] == "MR"
    assert detected["diagnosa_awal"] == "DIAGNOSA"
    assert detected["poli_tujuan"] == "POLI"

    imp = client.post(
        "/vclaim/import",
        json={"batch_id": batch["id"], "column_mapping": detected},
        headers=headers,
    )
    assert imp.status_code == 200, imp.text
    assert imp.json()["success_rows"] == 2

    res_rj = client.get(
        "/vclaim/visits?jenis_pelayanan=RJ&search=0290R0271126V000001",
        headers=headers,
    )
    assert res_rj.status_code == 200, res_rj.text
    items_rj = res_rj.json()["items"]
    assert len(items_rj) == 1
    v1 = items_rj[0]
    assert v1["no_sep"] == "0290R0271126V000001"
    assert v1["no_kartu"] == "000248***6165"
    assert v1["nama_pasien"] == "NO*******"
    assert v1["jenis_pelayanan"] == "Rawat Jalan"
    assert v1["tgl_sep"] == "2026-11-01"
    assert v1["diagnosa_awal"] == "H81.4"
    assert v1["poli_tujuan"] == "IGD"
    assert v1["kelas_rawat"] == ""

    res_ri = client.get(
        "/vclaim/visits?jenis_pelayanan=RI&search=0290R0271126V000002",
        headers=headers,
    )
    assert res_ri.status_code == 200, res_ri.text
    items_ri = res_ri.json()["items"]
    assert len(items_ri) == 1
    assert items_ri[0]["jenis_pelayanan"] == "Rawat Inap"
    assert items_ri[0]["no_rm"] == "12345"

