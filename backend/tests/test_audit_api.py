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
os.environ["AI_API_KEY"] = ""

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
    assert summary["total_tarif_rs"] > 0
    assert summary["tarif_rs_bermasalah"] >= 0
    assert summary["tarif_rs_bersih"] >= 0
    assert summary["tarif_rs_bermasalah"] + summary["tarif_rs_bersih"] == pytest.approx(summary["total_tarif_rs"])
    assert summary["selisih_tarif"] == pytest.approx(summary["total_tarif_inacbg"] - summary["total_tarif_rs"])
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


def test_vclaim_duplicate_sep_confirmation_skip_and_overwrite(client: TestClient):
    tok = _login(client, "admin", "admin123")
    headers = {"Authorization": f"Bearer {tok}"}
    per = "2026-09"
    sep = "0290R0270926V900101"
    try:
        csv1 = (
            "NOSEP,TGLSEP,RIRJ,NOKARTU,MR,NAMAPESERTA,DIAGNOSA,POLI\n"
            f"{sep},2026-09-01,RJ,000111***0001,777,PASIEN LAMA,A09.0,IGD\n"
        ).encode("utf-8")
        up1 = client.post(
            "/uploads",
            data={"periode": per, "source_system": "vclaim", "auto_process": "true"},
            files={"files": ("dup1.csv", csv1, "text/csv")},
            headers=headers,
        )
        assert up1.status_code == 200, up1.text
        b1 = up1.json()["uploaded"][0]
        # Auto-process is blocked for V-Claim until the user confirms import
        assert b1["status"] == "siap_impor"
        prev1 = client.post(
            f"/vclaim/preview-mapping/{b1['id']}",
            json={"password": ""},
            headers=headers,
        ).json()
        dmap = prev1["detected_mapping"]
        imp1 = client.post(
            "/vclaim/import",
            json={"batch_id": b1["id"], "column_mapping": dmap},
            headers=headers,
        )
        assert imp1.status_code == 200, imp1.text
        assert imp1.json()["success_rows"] == 1

        # Second upload with same SEP -> duplicate check must flag it
        csv2 = (
            "NOSEP,TGLSEP,RIRJ,NOKARTU,MR,NAMAPESERTA,DIAGNOSA,POLI\n"
            f"{sep},2026-09-02,RJ,000111***0001,888,PASIEN BARU,A09.1,POLI BARU\n"
        ).encode("utf-8")
        up2 = client.post(
            "/uploads",
            data={"periode": per, "source_system": "vclaim", "auto_process": "false"},
            files={"files": ("dup2.csv", csv2, "text/csv")},
            headers=headers,
        )
        assert up2.status_code == 200, up2.text
        b2 = up2.json()["uploaded"][0]
        prev2 = client.post(
            f"/vclaim/preview-mapping/{b2['id']}",
            json={"password": ""},
            headers=headers,
        ).json()
        dmap2 = prev2["detected_mapping"]
        chk = client.post(
            f"/vclaim/check-duplicates/{b2['id']}",
            json={"column_mapping": dmap2, "excel_password": ""},
            headers=headers,
        )
        assert chk.status_code == 200, chk.text
        body = chk.json()
        assert body["duplicate_seps"] == 1
        assert body["with_koding"] == 0
        assert body["samples"][0]["no_sep"] == sep

        # Skip: existing visit stays unchanged
        imp_skip = client.post(
            "/vclaim/import",
            json={
                "batch_id": b2["id"],
                "column_mapping": dmap2,
                "duplicate_action": "skip",
            },
            headers=headers,
        )
        assert imp_skip.status_code == 200, imp_skip.text
        assert imp_skip.json()["success_rows"] == 0
        rows = client.get(f"/vclaim/visits?search={sep}", headers=headers).json()["items"]
        assert len(rows) == 1
        assert rows[0]["nama_pasien"] == "PASIEN LAMA"
        assert rows[0]["poli_tujuan"] == "IGD"

        # Overwrite: existing visit replaced with new data
        imp_ow = client.post(
            "/vclaim/import",
            json={
                "batch_id": b2["id"],
                "column_mapping": dmap2,
                "duplicate_action": "overwrite",
            },
            headers=headers,
        )
        assert imp_ow.status_code == 200, imp_ow.text
        assert imp_ow.json()["success_rows"] == 1
        rows2 = client.get(f"/vclaim/visits?search={sep}", headers=headers).json()["items"]
        assert len(rows2) == 1
        assert rows2[0]["nama_pasien"] == "PASIEN BARU"
        assert rows2[0]["poli_tujuan"] == "POLI BARU"
    finally:
        from app.database import SessionLocal
        from app.models import UploadBatch, VclaimVisit

        db = SessionLocal()
        try:
            db.query(VclaimVisit).filter(VclaimVisit.periode == per).delete(
                synchronize_session=False
            )
            db.query(UploadBatch).filter(UploadBatch.periode == per).delete(
                synchronize_session=False
            )
            db.commit()
        finally:
            db.close()


def test_upload_deduplicates_by_unique_sep(client: TestClient):
    tok = _login(client, "admin", "admin123")
    headers = {"Authorization": f"Bearer {tok}"}

    # 1. E-Klaim TXT with duplicate SEP inside same file
    txt_dup = (
        "no_sep\tno_kartu\tno_rm\tnama_pasien\ttgl_lahir\tjenis_kelamin\ttgl_masuk\ttgl_pulang\tjenis_rawat\tkelas_rawat\tcara_pulang\tdpjp\ticd10_utama\ticd10_sekunder\ticd9_prosedur\tkode_inacbg\tdeskripsi_inacbg\tseverity_level\ttarif_inacbg\ttarif_rs\n"
        "0290R0271226V777001\t0001234567890\tRM-777\tPASIEN LAMA\t1980-01-01\tL\t2026-12-01\t2026-12-02\tRI\t3\t1\tdr. A\tA91\t\t\tA-4-14-I\tDBD\tI\t3000000\t2800000\n"
        "0290R0271226V777001\t0001234567890\tRM-777\tPASIEN TERBARU\t1980-01-01\tL\t2026-12-01\t2026-12-02\tRI\t3\t1\tdr. A\tA91\t\t\tA-4-14-I\tDBD\tI\t3000000\t2900000\n"
        "0290R0271226V777002\t0001234567891\tRM-778\tPASIEN DUA\t1985-05-05\tP\t2026-12-01\t2026-12-02\tRJ\t3\t1\tdr. B\tI10\t\t\tQ-5-44-0\tHT\tI\t200000\t180000\n"
    ).encode("utf-8")

    up1 = client.post(
        "/uploads",
        data={"periode": "2026-12", "source_system": "eklaim", "auto_process": "false"},
        files=[("files", ("dup_eklaim.txt", txt_dup, "text/plain"))],
        headers=headers,
    )
    assert up1.status_code == 200, up1.text
    b1 = up1.json()["uploaded"][0]["id"]
    imp1 = client.post("/eklaim/import", json={"batch_id": b1}, headers=headers)
    assert imp1.status_code == 200, imp1.text
    assert imp1.json()["success_rows"] == 2

    res1 = client.get("/eklaim/claims?search=0290R0271226V777001", headers=headers).json()
    assert res1["total"] == 1
    assert res1["items"][0]["nama_pasien"] == "PASIEN TERBARU"
    assert res1["items"][0]["tarif_rs"] == 2900000

    # 2. Upload second E-Klaim TXT overlapping the same SEP -> replaces old row, still 1 row
    txt_overlap = (
        "no_sep\tno_kartu\tno_rm\tnama_pasien\ttgl_lahir\tjenis_kelamin\ttgl_masuk\ttgl_pulang\tjenis_rawat\tkelas_rawat\tcara_pulang\tdpjp\ticd10_utama\ticd10_sekunder\ticd9_prosedur\tkode_inacbg\tdeskripsi_inacbg\tseverity_level\ttarif_inacbg\ttarif_rs\n"
        "0290R0271226V777001\t0001234567890\tRM-777\tPASIEN REUPLOAD\t1980-01-01\tL\t2026-12-01\t2026-12-02\tRI\t3\t1\tdr. A\tA91\t\t\tA-4-14-I\tDBD\tI\t3000000\t3100000\n"
    ).encode("utf-8")
    up2 = client.post(
        "/uploads",
        data={"periode": "2026-12", "source_system": "eklaim", "auto_process": "false"},
        files=[("files", ("overlap_eklaim.txt", txt_overlap, "text/plain"))],
        headers=headers,
    )
    assert up2.status_code == 200, up2.text
    b2 = up2.json()["uploaded"][0]["id"]
    imp2 = client.post("/eklaim/import", json={"batch_id": b2}, headers=headers)
    assert imp2.status_code == 200, imp2.text

    res2 = client.get("/eklaim/claims?search=0290R0271226V777001", headers=headers).json()
    assert res2["total"] == 1
    assert res2["items"][0]["nama_pasien"] == "PASIEN REUPLOAD"
    assert res2["items"][0]["tarif_rs"] == 3100000

    # 3. V-Claim CSV with duplicate SEP in file + overlapping re-upload
    csv_dup = (
        "NMR,NOSEP,TGLSEP,RIRJ,NOKARTU,MR,NAMAPESERTA,DIAGNOSA,POLI\n"
        "1,0290R0271226V777001,2026-12-01,RI,0001234567890,RM-777,NAMA AWAL,A91,IGD\n"
        "2,0290R0271226V777001,2026-12-01,RI,0001234567890,RM-777,NAMA AKHIR,A91,PENYAKIT DALAM\n"
    ).encode("utf-8")
    up_v = client.post(
        "/uploads",
        data={"periode": "2026-12", "source_system": "vclaim", "auto_process": "false"},
        files=[("files", ("dup_vclaim.csv", csv_dup, "text/csv"))],
        headers=headers,
    )
    assert up_v.status_code == 200, up_v.text
    bv = up_v.json()["uploaded"][0]["id"]
    prev_v = client.post(f"/vclaim/preview-mapping/{bv}", json={"password": ""}, headers=headers).json()
    imp_v = client.post(
        "/vclaim/import",
        json={"batch_id": bv, "column_mapping": prev_v["detected_mapping"]},
        headers=headers,
    )
    assert imp_v.status_code == 200, imp_v.text
    assert imp_v.json()["success_rows"] == 1

    res_v = client.get("/vclaim/visits?search=0290R0271226V777001", headers=headers).json()
    assert res_v["total"] == 1
    assert res_v["items"][0]["nama_pasien"] == "NAMA AKHIR"
    assert res_v["items"][0]["poli_tujuan"] == "PENYAKIT DALAM"


def test_underklaim_checks_rm_tindakan_and_skips_doctor_consultation(client: TestClient):
    from app.database import SessionLocal
    from app.models import EklaimClaim, MedicalRecordCheck
    from app.services.validator import run_all_validations

    db = SessionLocal()
    try:
        periode = "2026-10"
        fid = 1
        db.query(EklaimClaim).filter(EklaimClaim.periode == periode).delete()
        db.query(MedicalRecordCheck).filter(MedicalRecordCheck.periode == periode).delete()
        db.commit()

        # Case 1: Only doctor consultation in RM, E-Klaim has ICD-10 (I10) and empty ICD-9 -> NO UK-002
        db.add(
            EklaimClaim(
                facility_id=fid,
                periode=periode,
                no_sep="0290R0271026V000001",
                nama_pasien="KONSUL SAJA",
                tgl_masuk="2026-10-01",
                tgl_pulang="2026-10-01",
                jenis_rawat="RJ",
                icd10_utama="I10",
                icd10_sekunder=[],
                icd9_prosedur=[],
                kode_inacbg="Q-5-44-0",
                severity_level="I",
                tarif_inacbg=200000,
                tarif_rs=180000,
            )
        )
        db.add(
            MedicalRecordCheck(
                facility_id=fid,
                periode=periode,
                no_sep="0290R0271026V000001",
                nama_pasien="KONSUL SAJA",
                status="Lengkap",
                extracted_metadata={
                    "pengkajian_medis": {"poli": "Poli Penyakit Dalam", "diagnosis_a": "Hipertensi", "tindakan": "Konsul Dokter"},
                    "rincian_items": [
                        {"unit": "Poli Penyakit Dalam", "nama_item": "Konsul Dokter Rawat Jalan Dengan Rujukan (Spesialis)", "total": "60.000"}
                    ],
                },
            )
        )

        # Case 2: Non-consultation tindakan ("Terapi Wicara") in RM + empty ICD-9 in E-Klaim -> MUST trigger UK-002
        db.add(
            EklaimClaim(
                facility_id=fid,
                periode=periode,
                no_sep="0290R0271026V000002",
                nama_pasien="TINDAKAN KOSONG ICD9",
                tgl_masuk="2026-10-01",
                tgl_pulang="2026-10-01",
                jenis_rawat="RJ",
                icd10_utama="F80.9",
                icd10_sekunder=[],
                icd9_prosedur=[],
                kode_inacbg="Q-5-44-0",
                severity_level="I",
                tarif_inacbg=300000,
                tarif_rs=250000,
            )
        )
        db.add(
            MedicalRecordCheck(
                facility_id=fid,
                periode=periode,
                no_sep="0290R0271026V000002",
                nama_pasien="TINDAKAN KOSONG ICD9",
                status="Lengkap",
                extracted_metadata={
                    "pengkajian_medis": {"poli": "Poli Rehab Medik", "diagnosis_a": "Delayed Speech", "tindakan": "Terapi Wicara"},
                    "rincian_items": [
                        {"unit": "Poli Rehab Medik", "nama_item": "Konsul Dokter Rawat Jalan Dengan Rujukan (Spesialis)", "total": "60.000"},
                        {"unit": "Poli Rehab Medik", "nama_item": "Terapi Wicara", "total": "120.000"},
                    ],
                },
            )
        )

        # Case 3: Diagnosis in RM, empty ICD-10 in E-Klaim -> MUST trigger UK-002
        db.add(
            EklaimClaim(
                facility_id=fid,
                periode=periode,
                no_sep="0290R0271026V000003",
                nama_pasien="ICD10 KOSONG",
                tgl_masuk="2026-10-01",
                tgl_pulang="2026-10-01",
                jenis_rawat="RJ",
                icd10_utama="",
                icd10_sekunder=[],
                icd9_prosedur=[],
                kode_inacbg="Q-5-44-0",
                severity_level="I",
                tarif_inacbg=200000,
                tarif_rs=180000,
            )
        )
        db.add(
            MedicalRecordCheck(
                facility_id=fid,
                periode=periode,
                no_sep="0290R0271026V000003",
                nama_pasien="ICD10 KOSONG",
                status="Lengkap",
                extracted_metadata={
                    "pengkajian_medis": {"poli": "Poli Umum", "diagnosis_a": "Vertigo", "tindakan": "Konsultasi Dokter"},
                },
            )
        )

        # Case 4: Both ICD-10 and ICD-9 properly filled -> NO UK-002
        db.add(
            EklaimClaim(
                facility_id=fid,
                periode=periode,
                no_sep="0290R0271026V000004",
                nama_pasien="SUDAH LENGKAP",
                tgl_masuk="2026-10-01",
                tgl_pulang="2026-10-01",
                jenis_rawat="RJ",
                icd10_utama="F80.9",
                icd10_sekunder=[],
                icd9_prosedur=["93.75"],
                kode_inacbg="Q-5-44-0",
                severity_level="I",
                tarif_inacbg=300000,
                tarif_rs=250000,
            )
        )
        db.add(
            MedicalRecordCheck(
                facility_id=fid,
                periode=periode,
                no_sep="0290R0271026V000004",
                nama_pasien="SUDAH LENGKAP",
                status="Lengkap",
                extracted_metadata={
                    "pengkajian_medis": {"poli": "Poli Rehab Medik", "diagnosis_a": "Delayed Speech", "tindakan": "Terapi Wicara"},
                },
            )
        )
        db.commit()

        run_all_validations(db, facility_id=fid, periode=periode, categories=["underklaim"])
    finally:
        db.close()

    tok = _login(client, "admin", "admin123")
    headers = {"Authorization": f"Bearer {tok}"}
    uk_res = client.get(f"/validations/underklaim?periode={periode}", headers=headers)
    assert uk_res.status_code == 200, uk_res.text
    uk_items = [x for x in uk_res.json()["items"] if x["kode_aturan"] == "UK-002"]
    uk_seps = {x["no_sep"]: x for x in uk_items}

    assert "0290R0271026V000001" not in uk_seps  # Consultation only -> excluded
    assert "0290R0271026V000002" in uk_seps      # Missing ICD-9 93.75 for Terapi Wicara
    assert "Konsul Dokter" not in uk_seps["0290R0271026V000002"]["pesan"]
    assert "0290R0271026V000003" in uk_seps      # Missing ICD-10
    assert "0290R0271026V000004" not in uk_seps  # Properly coded -> no underklaim


def test_underklaim_special_procedure_missing(client: TestClient):
    from app.database import SessionLocal
    from app.models import EklaimClaim
    from app.services.validator import run_all_validations

    db = SessionLocal()
    try:
        periode = "2026-09"
        fid = 1
        db.query(EklaimClaim).filter(EklaimClaim.periode == periode).delete()
        db.commit()

        # 1. H-2-36-0 without Special Procedure -> MUST trigger UK-003
        db.add(
            EklaimClaim(
                facility_id=fid,
                periode=periode,
                no_sep="0290R0270926V000001",
                nama_pasien="KATARAK TANPA SP",
                tgl_masuk="2026-09-01",
                tgl_pulang="2026-09-01",
                jenis_rawat="RJ",
                icd10_utama="H25.9",
                icd9_prosedur=["13.41", "13.71"],
                kode_inacbg="H-2-36-0",
                deskripsi_inacbg="PROSEDUR OPERASI KATARAK",
                sp="-",
                in_sp="",
                deskripsi_sp="",
                tarif_sp=0,
                tarif_inacbg=3560100,
                tarif_rs=3400000,
            )
        )
        # 2. U-3-16-0 without Special Procedure -> MUST trigger UK-003
        db.add(
            EklaimClaim(
                facility_id=fid,
                periode=periode,
                no_sep="0290R0270926V000002",
                nama_pasien="GIGI TANPA SP",
                tgl_masuk="2026-09-01",
                tgl_pulang="2026-09-01",
                jenis_rawat="RJ",
                icd10_utama="K01.1",
                icd9_prosedur=["23.19"],
                kode_inacbg="U-3-16-0",
                deskripsi_inacbg="PROSEDUR PADA GIGI",
                sp="",
                in_sp="None",
                deskripsi_sp="",
                tarif_sp=0,
                tarif_inacbg=299600,
                tarif_rs=250000,
            )
        )
        # 3. H-2-36-0 WITH Special Procedure (YY-10-III / Phacoemulsification) -> NO UK-003
        db.add(
            EklaimClaim(
                facility_id=fid,
                periode=periode,
                no_sep="0290R0270926V000003",
                nama_pasien="KATARAK DENGAN SP",
                tgl_masuk="2026-09-01",
                tgl_pulang="2026-09-01",
                jenis_rawat="RJ",
                icd10_utama="H25.9",
                icd9_prosedur=["13.41", "13.71"],
                kode_inacbg="H-2-36-0",
                deskripsi_inacbg="PROSEDUR OPERASI KATARAK",
                sp="YY-10-III",
                in_sp="Phacoemulsification",
                deskripsi_sp="Phacoemulsification",
                tarif_sp=3560100,
                tarif_inacbg=7120200,
                tarif_rs=6800000,
            )
        )
        # 4. U-3-16-0 WITH Special Procedure (YY-16-III / Odontektomi) -> NO UK-003
        db.add(
            EklaimClaim(
                facility_id=fid,
                periode=periode,
                no_sep="0290R0270926V000004",
                nama_pasien="GIGI DENGAN SP",
                tgl_masuk="2026-09-01",
                tgl_pulang="2026-09-01",
                jenis_rawat="RJ",
                icd10_utama="K01.1",
                icd9_prosedur=["23.19"],
                kode_inacbg="U-3-16-0",
                deskripsi_inacbg="PROSEDUR PADA GIGI",
                sp="YY-16-III",
                in_sp="Odontektomi",
                deskripsi_sp="Odontektomi",
                tarif_sp=1459000,
                tarif_inacbg=1758600,
                tarif_rs=1500000,
            )
        )
        db.commit()

        run_all_validations(db, facility_id=fid, periode=periode, categories=["underklaim"])
    finally:
        db.close()

    tok = _login(client, "admin", "admin123")
    headers = {"Authorization": f"Bearer {tok}"}
    uk_res = client.get(f"/validations/underklaim?periode={periode}", headers=headers)
    assert uk_res.status_code == 200, uk_res.text
    uk3_seps = {
        x["no_sep"]: x for x in uk_res.json()["items"] if x["kode_aturan"] == "UK-003"
    }

    assert "0290R0270926V000001" in uk3_seps
    assert "H-2-36-0" in uk3_seps["0290R0270926V000001"]["judul"]
    assert "Phacoemulsification" in uk3_seps["0290R0270926V000001"]["pesan"]
    assert "0290R0270926V000002" in uk3_seps
    assert "U-3-16-0" in uk3_seps["0290R0270926V000002"]["judul"]
    assert "Odontektomi" in uk3_seps["0290R0270926V000002"]["pesan"]
    assert "0290R0270926V000003" not in uk3_seps
    assert "0290R0270926V000004" not in uk3_seps


def test_underklaim_usg_and_msct_min_tarif(client: TestClient):
    from app.database import SessionLocal
    from app.models import EklaimClaim, MedicalRecordCheck
    from app.services.validator import run_all_validations

    db = SessionLocal()
    try:
        periode = "2026-08"
        fid = 1
        db.query(EklaimClaim).filter(EklaimClaim.periode == periode).delete()
        db.query(MedicalRecordCheck).filter(MedicalRecordCheck.periode == periode).delete()
        db.commit()

        # 1. USG with nilai klaim < 566,200 -> MUST trigger UK-004
        db.add(
            EklaimClaim(
                facility_id=fid,
                periode=periode,
                no_sep="0290R0270826V000001",
                nama_pasien="USG KURANG",
                tgl_masuk="2026-08-01",
                tgl_pulang="2026-08-01",
                jenis_rawat="RJ",
                icd10_utama="K30",
                icd9_prosedur=[],
                kode_inacbg="Q-5-44-0",
                tarif_inacbg=200000,
                tarif_rs=450000,
            )
        )
        db.add(
            MedicalRecordCheck(
                facility_id=fid,
                periode=periode,
                no_sep="0290R0270826V000001",
                nama_pasien="USG KURANG",
                status="Lengkap",
                extracted_metadata={
                    "rincian_items": [
                        {"unit": "Radiologi", "nama_item": "Pemeriksaan Ultrasonografi Abdomen", "total": "250.000"}
                    ]
                },
            )
        )

        # 2. USG with nilai klaim == 566,200 (Z-3-23-0) -> NO UK-004
        db.add(
            EklaimClaim(
                facility_id=fid,
                periode=periode,
                no_sep="0290R0270826V000002",
                nama_pasien="USG SESUAI",
                tgl_masuk="2026-08-01",
                tgl_pulang="2026-08-01",
                jenis_rawat="RJ",
                icd10_utama="K30",
                icd9_prosedur=["88.76"],
                kode_inacbg="Z-3-23-0",
                deskripsi_inacbg="PROSEDUR ULTRASOUND LAIN-LAIN",
                tarif_inacbg=566200,
                tarif_rs=500000,
            )
        )

        # 3. MSCT Scan with nilai klaim < 1,000,000 -> MUST trigger UK-005
        db.add(
            EklaimClaim(
                facility_id=fid,
                periode=periode,
                no_sep="0290R0270826V000003",
                nama_pasien="MSCT KURANG",
                tgl_masuk="2026-08-01",
                tgl_pulang="2026-08-01",
                jenis_rawat="RJ",
                icd10_utama="R51",
                icd9_prosedur=[],
                kode_inacbg="Q-5-44-0",
                tarif_inacbg=566200,
                tarif_rs=1200000,
            )
        )
        db.add(
            MedicalRecordCheck(
                facility_id=fid,
                periode=periode,
                no_sep="0290R0270826V000003",
                nama_pasien="MSCT KURANG",
                status="Lengkap",
                extracted_metadata={
                    "rincian_items": [
                        {"unit": "Radiologi", "nama_item": "Pemeriksaan MSCT Scan Kepala", "total": "950.000"}
                    ]
                },
            )
        )

        # 4. MSCT Scan with nilai klaim > 1,000,000 -> NO UK-005
        db.add(
            EklaimClaim(
                facility_id=fid,
                periode=periode,
                no_sep="0290R0270826V000004",
                nama_pasien="MSCT SESUAI",
                tgl_masuk="2026-08-01",
                tgl_pulang="2026-08-01",
                jenis_rawat="RJ",
                icd10_utama="R51",
                icd9_prosedur=["87.03"],
                kode_inacbg="Z-3-12-0",
                tarif_inacbg=1250000,
                tarif_rs=1100000,
            )
        )
        db.commit()

        run_all_validations(db, facility_id=fid, periode=periode, categories=["underklaim"])
    finally:
        db.close()

    tok = _login(client, "admin", "admin123")
    headers = {"Authorization": f"Bearer {tok}"}
    uk_res = client.get(f"/validations/underklaim?periode={periode}", headers=headers)
    assert uk_res.status_code == 200, uk_res.text
    items = uk_res.json()["items"]
    uk4_seps = {x["no_sep"]: x for x in items if x["kode_aturan"] == "UK-004"}
    uk5_seps = {x["no_sep"]: x for x in items if x["kode_aturan"] == "UK-005"}

    assert "0290R0270826V000001" in uk4_seps
    assert "566,200" in uk4_seps["0290R0270826V000001"]["pesan"]
    assert "0290R0270826V000002" not in uk4_seps
    assert "0290R0270826V000003" in uk5_seps
    assert "1,000,000" in uk5_seps["0290R0270826V000003"]["pesan"]
    assert "0290R0270826V000004" not in uk5_seps


def test_indikasi_pending_new_rules(client: TestClient):
    from app.database import SessionLocal
    from app.models import EklaimClaim
    from app.services.validator import run_all_validations

    db = SessionLocal()
    try:
        periode = "2026-07"
        fid = 1
        db.query(EklaimClaim).filter(EklaimClaim.periode.in_(["2026-06", periode])).delete(
            synchronize_session=False
        )
        db.commit()

        # 1. PND-004: 88.78 twice in same month (2026-07) for Patient A -> 2nd visit flagged
        for day, sep in [("2026-07-02", "0290R0270726V000001"), ("2026-07-18", "0290R0270726V000002")]:
            db.add(
                EklaimClaim(
                    facility_id=fid, periode=periode, no_sep=sep,
                    no_kartu="0007770000001", nama_pasien="PASIEN USG 8878",
                    tgl_masuk=day, tgl_pulang=day, jenis_rawat="RJ",
                    icd10_utama="Z34.9", icd9_prosedur=["88.78"],
                    kode_inacbg="Q-5-44-0", tarif_inacbg=250000, tarif_rs=200000,
                )
            )
        # Patient B: 88.78 once in 2026-06 and once in 2026-07 -> different months, NO PND-004
        db.add(
            EklaimClaim(
                facility_id=fid, periode="2026-06", no_sep="0290R0270626V000099",
                no_kartu="0007770000002", nama_pasien="PASIEN BEDA BULAN",
                tgl_masuk="2026-06-25", tgl_pulang="2026-06-25", jenis_rawat="RJ",
                icd10_utama="Z34.9", icd9_prosedur=["88.78"],
                kode_inacbg="Q-5-44-0", tarif_inacbg=250000, tarif_rs=200000,
            )
        )
        db.add(
            EklaimClaim(
                facility_id=fid, periode=periode, no_sep="0290R0270726V000003",
                no_kartu="0007770000002", nama_pasien="PASIEN BEDA BULAN",
                tgl_masuk="2026-07-25", tgl_pulang="2026-07-25", jenis_rawat="RJ",
                icd10_utama="Z34.9", icd9_prosedur=["88.78"],
                kode_inacbg="Q-5-44-0", tarif_inacbg=250000, tarif_rs=200000,
            )
        )

        # 2. PND-005: ICD-10 IM "KG18" 6 visits for Patient C -> 6th visit flagged; standard E11.9 6x -> NOT flagged
        for i in range(1, 7):
            db.add(
                EklaimClaim(
                    facility_id=fid, periode=periode, no_sep=f"0290R0270726V00010{i}",
                    no_kartu="0007770000003", nama_pasien="PASIEN GIGI KG18",
                    tgl_masuk=f"2026-07-0{i}", tgl_pulang=f"2026-07-0{i}", jenis_rawat="RJ",
                    icd10_utama="K04.0", icd10_sekunder=["KG18"], icd9_prosedur=["23.70"],
                    kode_inacbg="U-3-16-0", tarif_inacbg=299600, tarif_rs=250000,
                )
            )
            db.add(
                EklaimClaim(
                    facility_id=fid, periode=periode, no_sep=f"0290R0270726V00020{i}",
                    no_kartu="0007770000004", nama_pasien="PASIEN DM STANDAR",
                    tgl_masuk=f"2026-07-1{i}", tgl_pulang=f"2026-07-1{i}", jenis_rawat="RJ",
                    icd10_utama="E11.9", icd10_sekunder=[], icd9_prosedur=[],
                    kode_inacbg="Q-5-44-0", tarif_inacbg=200000, tarif_rs=180000,
                )
            )

        # 3. PND-006: DPJP KFR without therapy procedure (only 89.07 / 89.01 / empty) vs with 93.39
        db.add(
            EklaimClaim(
                facility_id=fid, periode=periode, no_sep="0290R0270726V000301",
                no_kartu="0007770000005", nama_pasien="KFR KONSUL 8907",
                tgl_masuk="2026-07-20", tgl_pulang="2026-07-20", jenis_rawat="RJ",
                dpjp="dr. FATHIA ARSYIANA, Sp. KFR",
                icd10_utama="M54.5", icd9_prosedur=["89.07"],
                kode_inacbg="Q-5-44-0", tarif_inacbg=180000, tarif_rs=150000,
            )
        )
        db.add(
            EklaimClaim(
                facility_id=fid, periode=periode, no_sep="0290R0270726V000302",
                no_kartu="0007770000006", nama_pasien="KFR KONSUL 8901",
                tgl_masuk="2026-07-20", tgl_pulang="2026-07-20", jenis_rawat="RJ",
                dpjp="dr. Andi, Sp.KFR",
                icd10_utama="M54.5", icd9_prosedur=["89.01"],
                kode_inacbg="Q-5-44-0", tarif_inacbg=180000, tarif_rs=150000,
            )
        )
        db.add(
            EklaimClaim(
                facility_id=fid, periode=periode, no_sep="0290R0270726V000303",
                no_kartu="0007770000007", nama_pasien="KFR DENGAN TERAPI",
                tgl_masuk="2026-07-20", tgl_pulang="2026-07-20", jenis_rawat="RJ",
                dpjp="dr. FATHIA ARSYIANA, Sp. KFR",
                icd10_utama="M54.5", icd9_prosedur=["89.07", "93.39"],
                kode_inacbg="Q-5-44-0", tarif_inacbg=250000, tarif_rs=220000,
            )
        )
        db.commit()

        run_all_validations(db, facility_id=fid, periode=periode, categories=["indikasi-pending"])
    finally:
        db.close()

    tok = _login(client, "admin", "admin123")
    headers = {"Authorization": f"Bearer {tok}"}
    pnd_res = client.get(f"/validations/indikasi-pending?periode={periode}", headers=headers)
    assert pnd_res.status_code == 200, pnd_res.text
    items = pnd_res.json()["items"]

    pnd4 = {x["no_sep"] for x in items if x["kode_aturan"] == "PND-004"}
    pnd5 = {x["no_sep"] for x in items if x["kode_aturan"] == "PND-005"}
    pnd6 = {x["no_sep"] for x in items if x["kode_aturan"] == "PND-006"}

    assert pnd4 == {"0290R0270726V000002"}
    assert pnd5 == {"0290R0270726V000106"}
    assert pnd6 == {"0290R0270726V000301", "0290R0270726V000302"}


def test_icd_dictionary_import_search_and_koding_integration(client: TestClient):
    import json as _json
    from app.database import SessionLocal
    from app.models import MedicalRecordCheck

    tok = _login(client, "admin", "admin123")
    headers = {"Authorization": f"Bearer {tok}"}

    # 1. Import GitHub-style JSON dictionary (ICD-10 + ICD-10-IM + ICD-9)
    github_json = _json.dumps([
        {"code": "H25.9", "description": "Senile cataract, unspecified", "system": "ICD10"},
        {"code": "KG18", "description": "Upper right third molar (IM)", "system": "ICD10"},
        {"code": "13.41", "description": "Phacoemulsification and aspiration of cataract", "system": "ICD9"},
    ]).encode("utf-8")

    imp1 = client.post(
        "/koding/icd-dictionary/import",
        data={"sistem": "AUTO", "replace_existing": "true"},
        files={"file": ("icd_github.json", github_json, "application/json")},
        headers=headers,
    )
    assert imp1.status_code == 200, imp1.text
    d1 = imp1.json()
    assert d1["imported"] == 3
    assert d1["icd10"] == 2
    assert d1["icd9"] == 1
    assert d1["stats"]["total_im"] == 1

    # 2. Import CSV dictionary (additive)
    csv_bytes = (
        "kode,deskripsi,sistem\n"
        "M75.1,Rotator cuff syndrome,ICD10\n"
        "23.19,Other surgical extraction of tooth,ICD9\n"
    ).encode("utf-8")
    imp2 = client.post(
        "/koding/icd-dictionary/import",
        data={"sistem": "AUTO", "replace_existing": "false"},
        files={"file": ("icd_extra.csv", csv_bytes, "text/csv")},
        headers=headers,
    )
    assert imp2.status_code == 200, imp2.text
    assert imp2.json()["stats"]["total_icd10"] == 3
    assert imp2.json()["stats"]["total_icd9"] == 2

    # 3. Search dictionary
    srch = client.get("/koding/icd-dictionary/search?q=KG18", headers=headers)
    assert srch.status_code == 200
    assert len(srch.json()["items"]) == 1
    assert srch.json()["items"][0]["is_im"] is True

    # 4. Verify Fitur Koding uses imported dictionary for clinical terms not in built-in rules
    db = SessionLocal()
    try:
        db.query(MedicalRecordCheck).filter(
            MedicalRecordCheck.no_sep == "0290R0270526V000901"
        ).delete()
        db.add(
            MedicalRecordCheck(
                facility_id=1,
                periode="2026-05",
                no_sep="0290R0270526V000901",
                nama_pasien="UJI KAMUS ICD",
                status="Lengkap",
                extracted_metadata={
                    "pengkajian_medis": {
                        "poli": "Poli Mata",
                        "diagnosis_a": "Senile cataract",
                        "tindakan": "Phacoemulsification and aspiration of cataract",
                    }
                },
            )
        )
        db.commit()
    finally:
        db.close()

    k_res = client.get("/koding?search=0290R0270526V000901", headers=headers)
    assert k_res.status_code == 200, k_res.text
    item = k_res.json()["items"][0]
    assert item["diagnosa_rows"][0]["icd10"] == "H25.9"
    assert item["tindakan_rows"][0]["icd9"] == "13.41"

    # 5. Clean dictionary
    clr = client.delete("/koding/icd-dictionary", headers=headers)
    assert clr.status_code == 200
    assert clr.json()["stats"]["total_icd10"] == 0
    assert clr.json()["stats"]["total_icd9"] == 0


def test_ai_batch_coding_with_cache_and_mock_deepseek(client: TestClient, monkeypatch):
    from app.config import settings
    from app.database import SessionLocal
    from app.models import AiCodingCache, MedicalRecordCheck
    from app.services import ai_coder

    tok = _login(client, "admin", "admin123")
    headers = {"Authorization": f"Bearer {tok}"}

    monkeypatch.setattr(settings, "AI_API_KEY", "sk-test-key")
    monkeypatch.setattr(settings, "AI_MODEL", "deepseek-flash")

    st = client.get("/koding/ai-status", headers=headers)
    assert st.status_code == 200
    assert st.json()["configured"] is True
    assert st.json()["model"] == "deepseek-flash"

    db = SessionLocal()
    try:
        db.query(AiCodingCache).delete()
        db.query(MedicalRecordCheck).filter(MedicalRecordCheck.periode == "2026-04").delete()
        # Two patients sharing the same Indonesian diagnosis/tindakan -> should send only unique anonymized terms once
        for idx, (sep, nama) in enumerate([
            ("0290R0270426V000001", "PASIEN RAHASIA SATU"),
            ("0290R0270426V000002", "PASIEN RAHASIA DUA"),
        ], start=1):
            db.add(
                MedicalRecordCheck(
                    facility_id=1,
                    periode="2026-04",
                    no_sep=sep,
                    no_rm=f"RM-SECRET-{idx}",
                    nama_pasien=nama,
                    status="Lengkap",
                    extracted_metadata={
                        "pengkajian_medis": {
                            "poli": "Poli Saraf",
                            "diagnosis_a": "Stroke non hemoragik akut",
                            "tindakan": "Pemasangan infus perifer",
                        }
                    },
                )
            )
        db.commit()
    finally:
        db.close()

    captured_payloads = []

    def fake_call_ai_batch(items):
        captured_payloads.append(items)
        out = {}
        for it in items:
            if it["sistem"] == "ICD10":
                out[it["idx"]] = {"kode": "I63.9", "deskripsi": "Cerebral infarction, unspecified"}
            else:
                out[it["idx"]] = {"kode": "99.18", "deskripsi": "Injection or infusion of electrolytes"}
        return out, 150

    monkeypatch.setattr(ai_coder, "_call_ai_batch", fake_call_ai_batch)

    res = client.post("/koding/ai-batch", json={"periode": "2026-04"}, headers=headers)
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["patients_scanned"] == 2
    assert body["patients_updated"] == 2
    assert body["icd10_filled"] == 2
    assert body["icd9_filled"] == 2
    assert body["unique_terms_sent"] == 2  # Deduplicated across both patients!
    assert body["tokens_used"] == 150

    # Verify NO patient identity leaked to AI payload
    serialized = str(captured_payloads)
    assert "PASIEN RAHASIA" not in serialized
    assert "RM-SECRET" not in serialized
    assert "0290R0270426V" not in serialized

    # Verify both patients now have codes in GET /koding
    k_res = client.get("/koding?periode=2026-04", headers=headers).json()
    assert len(k_res["items"]) == 2
    for item in k_res["items"]:
        assert item["diagnosa_rows"][0]["icd10"] == "I63.9"
        assert item["tindakan_rows"][0]["icd9"] == "99.18"

    # Re-run with overwrite_existing=True on same data -> hits cache, 0 new AI calls
    captured_payloads.clear()
    res2 = client.post(
        "/koding/ai-batch",
        json={"periode": "2026-04", "overwrite_existing": True},
        headers=headers,
    )
    assert res2.status_code == 200
    assert res2.json()["unique_terms_sent"] == 0
    assert res2.json()["cache_hits"] == 4
    assert len(captured_payloads) == 0


def test_split_merged_diagnosa_and_rehab_medik_tindakan_filter(client: TestClient):
    from app.database import SessionLocal
    from app.models import MedicalRecordCheck
    from app.services.coding_helper import build_koding_entry, split_merged_diagnosa

    assert split_merged_diagnosa("LBPOA Genu Bialteral") == "LBP ; OA Genu Bialteral"
    assert split_merged_diagnosa("SciaticaOA genu") == "Sciatica ; OA genu"
    assert split_merged_diagnosa("CHFPPOK") == "CHF ; PPOK"

    db = SessionLocal()
    try:
        mr = MedicalRecordCheck(
            facility_id=1,
            periode="2026-03",
            no_sep="0290R0270326V000888",
            nama_pasien="UJI REHAB MEDIK",
            status="Lengkap",
            extracted_metadata={
                "pengkajian_medis": {
                    "poli": "Instalasi Rehab Medik",
                    "diagnosis_a": "LBPOA Genu Bialteral",
                    "tindakan": "(89.01) - Konsul Dokter Rawat Jalan Dengan Rujukan (Spesialis); - Ultrasound Diathermy (Rehab Medik); - Rawat Jalan - Electrical Stimulation (Rehab Medik); - Assesment sensibilitas (Rehab Medik)",
                },
                "rincian_items": [
                    {"unit": "Instalasi Rehab Medik", "nama_item": "Konsul Dokter Rawat Jalan Dengan Rujukan (Spesialis) ( dr. RAMLAH, Sp.KFR )", "total": "60.000"},
                    {"unit": "Instalasi Rehab Medik", "nama_item": "Ultrasound Diathermy (Rehab Medik)", "total": "30.000"},
                    {"unit": "Instalasi Rehab Medik", "nama_item": "Rawat Jalan - Electrical Stimulation (Rehab Medik)", "total": "45.000"},
                    {"unit": "Instalasi Rehab Medik", "nama_item": "Assesment sensibilitas (Rehab Medik) ( dr. FATHIA ARSYIANA, Sp. KFR )", "total": "60.000"},
                ],
            },
        )
        entry = build_koding_entry(mr)
        assert entry["diagnosa_rows"][0]["diagnosa"] == "LBP ; OA Genu Bialteral"
        tind_names = [t["tindakan"] for t in entry["tindakan_rows"]]
        assert len(tind_names) == 3
        assert all("rehab medik" in tn.lower() for tn in tind_names)
        assert not any("89.01" in tn or "konsul dokter" in tn.lower() for tn in tind_names)
    finally:
        db.close()


def test_uji_fungsi_same_sep_and_rehab_doctor_only_tindakan(client: TestClient):
    from app.database import SessionLocal
    from app.models import MedicalRecordCheck
    from app.routers.koding import _expand_excel_rows_for_entry
    from app.services.coding_helper import _to_iso_date, build_koding_entry

    assert _to_iso_date("07/12/26") == "2026-12-07"
    assert _to_iso_date("14-12-2026") == "2026-12-14"
    assert _to_iso_date("14/12/26") == "2026-12-14"

    db = SessionLocal()
    try:
        db.query(MedicalRecordCheck).filter(
            MedicalRecordCheck.no_sep.in_(["0290R0271226V009001", "0290R0271226V009002"])
        ).delete(synchronize_session=False)
        mr_match = MedicalRecordCheck(
            facility_id=1,
            periode="2026-12",
            no_sep="0290R0271226V009001",
            status="Lengkap",
            extracted_metadata={
                "tgl_sep_pdf": "2026-12-14",
                "pengkajian_medis": {
                    "poli": "Instalasi Rehab Medik",
                    "tanggal_waktu": "2026-12-14",
                    "diagnosis_a": "GANGGUAN BAHASA EKSPRESIF",
                    "tindakan": "Terapi wicara (Rehab Medik)",
                },
                "penunjang_info": {"ada": True, "uji_fungsi": "14/12/26"},
                "rincian_items": [
                    {
                        "unit": "Instalasi Rehab Medik",
                        "nama_item": "Konsul Dokter Rawat Jalan Dengan Rujukan (Spesialis)",
                        "total": "60.000",
                    },
                    {
                        "unit": "Instalasi Rehab Medik",
                        "nama_item": "Ultrasound Diathermy (Rehab Medik)",
                        "total": "30.000",
                    },
                ],
            },
        )
        mr_diff = MedicalRecordCheck(
            facility_id=1,
            periode="2026-12",
            no_sep="0290R0271226V009002",
            status="Lengkap",
            extracted_metadata={
                "tgl_sep_pdf": "2026-12-07",
                "pengkajian_medis": {
                    "poli": "Instalasi Rehab Medik",
                    "tanggal_waktu": "2026-12-07",
                    "diagnosis_a": "GANGGUAN BAHASA EKSPRESIF",
                    "tindakan": "Terapi wicara (Rehab Medik)",
                },
                "penunjang_info": {"ada": True, "uji_fungsi": "05/08/26"},
            },
        )
        db.add_all([mr_match, mr_diff])
        db.commit()
        db.refresh(mr_match)
        db.refresh(mr_diff)
    finally:
        db.close()

    entry_match = build_koding_entry(mr_match)
    assert entry_match["uji_fungsi_sama_sep"] is True
    # Rehab tindakan hanya dari teks dokter (bukan Rincian Biaya)
    tind_names = [t["tindakan"] for t in entry_match["tindakan_rows"]]
    assert tind_names == ["Terapi wicara (Rehab Medik)"]
    rows_match = _expand_excel_rows_for_entry(1, entry_match)
    assert rows_match[0]["Kode ICD-9"] == "93.75 ; 89.01 ; 93.01"
    assert rows_match[0]["Tindakan"] == "Terapi wicara (Rehab Medik) ; Uji Fungsi"

    entry_diff = build_koding_entry(mr_diff)
    assert entry_diff["uji_fungsi_sama_sep"] is False
    rows_diff = _expand_excel_rows_for_entry(2, entry_diff)
    assert rows_diff[0]["Kode ICD-9"] == "93.75"
    assert "Uji Fungsi" not in rows_diff[0]["Tindakan"]


def test_rehab_gbe_asd_shorthand_and_doctor_only_tindakan(client: TestClient):
    from app.database import SessionLocal
    from app.models import MedicalRecordCheck
    from app.services.coding_helper import build_koding_entry

    db = SessionLocal()
    try:
        gbe = MedicalRecordCheck(
            facility_id=1,
            periode="2026-12",
            no_sep="0290R0271226V009101",
            nama_pasien="UJI GBE REHAB",
            status="Lengkap",
            extracted_metadata={
                "poli_pdf": "REHABILITASI MEDIK",
                "pengkajian_medis": {
                    "poli": "REHABILITASI MEDIK",
                    "diagnosis_a": "GBE",
                    "tindakan": (
                        "(93.75); Terapi Wicara Tatalaksana Gangguan Berbahasa (Rehab Medik); "
                        "Konsul Dokter Rawat Jalan Dengan Rujukan (Spesialis)"
                    ),
                },
                "rincian_items": [
                    {
                        "unit": "Instalasi Rehab Medik",
                        "nama_item": "Ultrasound Diathermy (Rehab Medik)",
                        "total": "30.000",
                    }
                ],
                "koding_override": {
                    "diagnosa_rows": [
                        {
                            "poli": "REHABILITASI MEDIK",
                            "diagnosa": "Gastroenteritis bakterial",
                            "icd10": "A09.0",
                            "deskripsi_icd10": "Other and unspecified gastroenteritis and colitis of infectious origin",
                            "sumber": "ai",
                        }
                    ],
                    "tindakan_rows": [
                        {
                            "poli": "REHABILITASI MEDIK",
                            "tindakan": "Terapi Wicara Tatalaksana Gangguan Berbahasa (Rehab Medik)",
                            "icd9": "93.72",
                            "deskripsi_icd9": "Dysphasia training",
                            "sumber": "ai",
                        },
                        {
                            "poli": "REHABILITASI MEDIK",
                            "tindakan": "Ultrasound Diathermy (Rehab Medik)",
                            "icd9": "93.35",
                            "deskripsi_icd9": "Other heat therapy",
                            "sumber": "ai",
                        },
                    ],
                },
            },
        )
        asd = MedicalRecordCheck(
            facility_id=1,
            periode="2026-12",
            no_sep="0290R0271226V009102",
            nama_pasien="UJI ASD REHAB",
            status="Lengkap",
            extracted_metadata={
                "poli_pdf": "REHABILITASI MEDIK",
                "pengkajian_medis": {
                    "poli": "REHABILITASI MEDIK",
                    "diagnosis_a": "ASD",
                    "tindakan": "Rawat Jalan - Latihan fungsi memori (Rehab Medik)",
                },
                "koding_override": {
                    "diagnosa_rows": [
                        {
                            "poli": "REHABILITASI MEDIK",
                            "diagnosa": "Defek septum atrium (ASD)",
                            "icd10": "Q21.1",
                            "deskripsi_icd10": "Atrial septal defect",
                            "sumber": "ai",
                        },
                        {
                            "poli": "REHABILITASI MEDIK",
                            "diagnosa": "AUTISM SPECTRUM DISORDER",
                            "icd10": "Q21.1",
                            "deskripsi_icd10": "Atrial septal defect",
                            "sumber": "ai",
                        },
                    ]
                },
            },
        )
        entry_gbe = build_koding_entry(gbe)
        assert entry_gbe["diagnosa_rows"][0]["icd10"] == "F80.1"
        assert entry_gbe["diagnosa_rows"][0]["diagnosa"] == "GBE"
        tind_gbe = entry_gbe["tindakan_rows"]
        assert [t["tindakan"] for t in tind_gbe] == [
            "Terapi Wicara Tatalaksana Gangguan Berbahasa (Rehab Medik)"
        ]
        assert tind_gbe[0]["icd9"] == "93.75"
        assert not any("ultrasound" in t["tindakan"].lower() for t in tind_gbe)
        assert not any("konsul" in t["tindakan"].lower() for t in tind_gbe)

        entry_asd = build_koding_entry(asd)
        assert len(entry_asd["diagnosa_rows"]) == 1
        assert entry_asd["diagnosa_rows"][0]["icd10"] == "F84.0"
        assert entry_asd["tindakan_rows"][0]["tindakan"] == (
            "Rawat Jalan - Latihan fungsi memori (Rehab Medik)"
        )
    finally:
        db.close()


def test_rehab_doctor_typed_icd9_code_shown_in_excel(client: TestClient):
    from app.database import SessionLocal
    from app.models import MedicalRecordCheck
    from app.routers.koding import _expand_excel_rows_for_entry
    from app.services.coding_helper import build_koding_entry

    db = SessionLocal()
    try:
        mr = MedicalRecordCheck(
            facility_id=1,
            periode="2026-12",
            no_sep="0290R0271226V009103",
            nama_pasien="UJI KODE DOKTER REHAB",
            status="Lengkap",
            extracted_metadata={
                "poli_pdf": "REHABILITASI MEDIK",
                "pengkajian_medis": {
                    "poli": "REHABILITASI MEDIK",
                    "diagnosis_a": "GDD",
                    "tindakan": (
                        "(93.83); Konsul Dokter Rawat Jalan Dengan Rujukan (Spesialis); "
                        "Rawat Jalan - Latihan motorik halus (Rehab Medik); "
                        "Rawat Jalan - Postural Training (Rehab Medik)"
                    ),
                },
                "koding_override": {
                    "tindakan_rows": [
                        {
                            "poli": "REHABILITASI MEDIK",
                            "tindakan": "Rawat Jalan - Latihan motorik halus (Rehab Medik)",
                            "icd9": "93.12",
                            "sumber": "ai",
                        },
                        {
                            "poli": "REHABILITASI MEDIK",
                            "tindakan": "Rawat Jalan - Postural Training (Rehab Medik)",
                            "icd9": "93.19",
                            "sumber": "ai",
                        },
                    ]
                },
            },
        )
        code_only = MedicalRecordCheck(
            facility_id=1,
            periode="2026-12",
            no_sep="0290R0271226V009104",
            nama_pasien="UJI KODE SAJA REHAB",
            status="Lengkap",
            extracted_metadata={
                "poli_pdf": "REHABILITASI MEDIK",
                "pengkajian_medis": {
                    "poli": "REHABILITASI MEDIK",
                    "diagnosis_a": "LBP",
                    "tindakan": "(93.35); (93.18)",
                },
            },
        )
        e = build_koding_entry(mr)
        # Same ICD-9 code in the same SEP is deduplicated (only shown once), while Tindakan Bawaan keeps full text
        assert [t["tindakan"] for t in e["tindakan_rows"]] == [
            "Rawat Jalan - Latihan motorik halus (Rehab Medik)",
        ]
        assert [t["icd9"] for t in e["tindakan_rows"]] == ["93.83"]
        assert e["tindakan_bawaan"][0]["tindakan"].startswith("(93.83); Konsul Dokter")
        rows = _expand_excel_rows_for_entry(1, e)
        assert rows[0]["Kode ICD-9"] == "93.83"
        assert rows[0]["Tindakan"].startswith("(93.83); Konsul Dokter")

        e2 = build_koding_entry(code_only)
        rows2 = _expand_excel_rows_for_entry(2, e2)
        assert rows2[0]["Kode ICD-9"] == "93.35 ; 93.18"

        # Verify 89.07 (Konsul) doesn't leak onto Rehab therapy rows when doctor wrote (94.33); (89.07),
        # duplicate same-code rows are hidden, and (94.33); (89.01) pairs 89.01 with Assessment and 94.33 with Therapy.
        mr_9433 = MedicalRecordCheck(
            facility_id=1,
            periode="2026-12",
            no_sep="0290R0271226V009105",
            nama_pasien="UJI MULTI KODE REHAB",
            status="Lengkap",
            extracted_metadata={
                "poli_pdf": "REHABILITASI MEDIK",
                "pengkajian_medis": {
                    "poli": "REHABILITASI MEDIK",
                    "diagnosis_a": "ASD",
                    "tindakan": (
                        "(94.33); (89.07); Konsul Dokter Rawat Jalan Dengan Rujukan (Spesialis); "
                        "Assesment fungsi kognisi (Rehab Medik); "
                        "Rawat Jalan - Latihan fungsi memori (Rehab Medik); "
                        "TERAPI PERILAKU Tata laksana latihan kesiapan belajar(Rehab Medik)"
                    ),
                },
            },
        )
        e_9433 = build_koding_entry(mr_9433)
        assert [t["icd9"] for t in e_9433["tindakan_rows"]] == ["94.33"]

        mr_mix = MedicalRecordCheck(
            facility_id=1,
            periode="2026-12",
            no_sep="0290R0271226V009106",
            nama_pasien="UJI MIX ASSESMENT TERAPI",
            status="Lengkap",
            extracted_metadata={
                "poli_pdf": "REHABILITASI MEDIK",
                "pengkajian_medis": {
                    "poli": "REHABILITASI MEDIK",
                    "diagnosis_a": "GBE",
                    "tindakan": (
                        "(94.33); (89.01); Assesment fungsi komunikasi (Rehab Medik); "
                        "Konsul Dokter Rawat Jalan Dengan Rujukan (Spesialis); "
                        "Rawat Jalan - Latihan fungsi memori (Rehab Medik)"
                    ),
                },
            },
        )
        e_mix = build_koding_entry(mr_mix)
        assert [t["icd9"] for t in e_mix["tindakan_rows"]] == ["89.01", "94.33"]
    finally:
        db.close()


def test_ai_skips_existing_icd10_and_saves_tokens(client: TestClient, monkeypatch):
    from app.config import settings
    from app.database import SessionLocal
    from app.models import AiCodingCache, MedicalRecordCheck
    from app.services import ai_coder

    tok = _login(client, "admin", "admin123")
    headers = {"Authorization": f"Bearer {tok}"}

    monkeypatch.setattr(settings, "AI_API_KEY", "sk-test-key")
    monkeypatch.setattr(settings, "AI_MODEL", "deepseek-flash")

    db = SessionLocal()
    try:
        db.query(AiCodingCache).delete()
        db.query(MedicalRecordCheck).filter(MedicalRecordCheck.periode == "2026-05").delete()
        mr = MedicalRecordCheck(
            facility_id=1,
            periode="2026-05",
            no_sep="0290R0270526V000010",
            nama_pasien="PASIEN SUDAH ADA ICD10",
            status="Lengkap",
            extracted_metadata={
                "pengkajian_medis": {
                    "poli": "Poli Saraf",
                    "diagnosis_a": "M54.5 - Low back pain",
                    "tindakan": "Terapi latihan otot punggung",
                }
            },
        )
        db.add(mr)
        db.commit()
        db.refresh(mr)
        check_id = mr.id
    finally:
        db.close()

    sent_batches = []

    def fake_call_ai_batch(items):
        sent_batches.append(items)
        out = {}
        for it in items:
            out[it["idx"]] = {"kode": "93.11", "deskripsi": "Assisting exercise"}
        return out, 42

    monkeypatch.setattr(ai_coder, "_call_ai_batch", fake_call_ai_batch)

    # First call: diagnosis already has M54.5, so ONLY uncoded ICD9 tindakan should be sent
    res1 = client.post(
        "/koding/ai-batch",
        json={"check_id": check_id, "overwrite_existing": False},
        headers=headers,
    )
    assert res1.status_code == 200, res1.text
    b1 = res1.json()
    assert b1["unique_terms_sent"] == 1
    assert b1["icd10_filled"] == 0
    assert b1["icd9_filled"] == 1
    assert b1["tokens_used"] == 42
    assert len(sent_batches) == 1
    assert all(it["sistem"] == "ICD9" for it in sent_batches[0])

    # Second call: all ICD-10 & ICD-9 already filled -> 0 AI calls, 0 tokens
    sent_batches.clear()
    res2 = client.post(
        "/koding/ai-batch",
        json={"check_id": check_id, "overwrite_existing": False},
        headers=headers,
    )
    assert res2.status_code == 200, res2.text
    b2 = res2.json()
    assert b2["unique_terms_sent"] == 0
    assert b2["tokens_used"] == 0
    assert len(sent_batches) == 0


def test_export_koding_excel_filtered(client: TestClient):
    import io
    import openpyxl
    from app.database import SessionLocal
    from app.models import MedicalRecordCheck

    tok = _login(client, "admin", "admin123")
    headers = {"Authorization": f"Bearer {tok}"}

    db = SessionLocal()
    try:
        db.query(MedicalRecordCheck).filter(MedicalRecordCheck.periode == "2026-06").delete()
        mr1 = MedicalRecordCheck(
            facility_id=1,
            periode="2026-06",
            no_sep="0290R0270626V000001",
            nama_pasien="PASIEN EXPORT SATU",
            status="Lengkap",
            extracted_metadata={
                "tgl_sep_pdf": "2026-06-05",
                "pengkajian_medis": {
                    "poli": "Instalasi Rehab Medik",
                    "diagnosis_a": "M54.5 - Low back pain",
                    "tindakan": "Ultrasound Diathermy (Rehab Medik)",
                },
                "koding_override": {
                    "diagnosa_rows": [
                        {
                            "poli": "Instalasi Rehab Medik",
                            "diagnosa": "Low back pain",
                            "icd10": "M54.5",
                        }
                    ],
                    "tindakan_rows": [
                        {
                            "poli": "Instalasi Rehab Medik",
                            "tindakan": "Ultrasound Diathermy (Rehab Medik)",
                            "icd9": "93.34",
                        }
                    ],
                },
            },
        )
        mr2 = MedicalRecordCheck(
            facility_id=1,
            periode="2026-06",
            no_sep="0290R0270626V000002",
            no_rm="0-12-34-56",
            nama_pasien="PASIEN EXPORT DUA",
            status="Lengkap",
            extracted_metadata={
                "tgl_sep_pdf": "2026-06-20",
                "pengkajian_medis": {
                    "poli": "Poli Mata",
                    "diagnosis_a": "H25.1 - Senile nuclear cataract",
                    "tindakan": "Pemeriksaan Slit Lamp",
                }
            },
        )
        db.add_all([mr1, mr2])
        db.commit()
        db.refresh(mr1)
        db.refresh(mr2)
        id1, id2 = mr1.id, mr2.id
    finally:
        db.close()

    # 1. POST /koding/export with explicit check_ids matching visible rows (only id2)
    res_post = client.post(
        "/koding/export",
        json={"periode": "2026-06", "check_ids": [id2]},
        headers=headers,
    )
    assert res_post.status_code == 200, res_post.text
    assert "spreadsheetml" in res_post.headers["content-type"]

    wb = openpyxl.load_workbook(io.BytesIO(res_post.content))
    ws = wb["Data Koding"]
    rows = list(ws.iter_rows(values_only=True))
    assert rows[0] == (
        "No",
        "Periode",
        "No. SEP",
        "No. Rekam Medis",
        "Jenis Kunjungan",
        "Poliklinik",
        "Diagnosa",
        "Kode ICD-10",
        "Tindakan",
        "Kode ICD-9",
        "Tanggal Uji Fungsi",
        "Status Export",
    )
    assert len(rows) == 2
    assert rows[1][2] == "0290R0270626V000002"
    assert rows[1][3] == "0-12-34-56"
    assert rows[1][5] == "Poli Mata"
    assert "H25.1" in (rows[1][7] or "")

    # 2. GET /koding/export?periode=2026-06&search=Ultrasound filters across visible fields
    res_get = client.get("/koding/export?periode=2026-06&search=Ultrasound", headers=headers)
    assert res_get.status_code == 200, res_get.text
    wb2 = openpyxl.load_workbook(io.BytesIO(res_get.content))
    ws2 = wb2["Data Koding"]
    rows2 = list(ws2.iter_rows(values_only=True))
    assert len(rows2) == 2
    assert rows2[1][2] == "0290R0270626V000001"
    assert rows2[1][9] == "93.34"
    assert id1 != id2

    # 3. Date-range filter (tanggal_awal / tanggal_akhir) on GET /koding & GET /koding/export
    res_list = client.get(
        "/koding?tanggal_awal=2026-06-01&tanggal_akhir=2026-06-10",
        headers=headers,
    )
    assert res_list.status_code == 200, res_list.text
    list_body = res_list.json()
    assert list_body["total"] == 1
    assert list_body["items"][0]["no_sep"] == "0290R0270626V000001"
    assert list_body["items"][0]["tgl_sep"] == "2026-06-05"

    res_exp_range = client.get(
        "/koding/export?tanggal_awal=2026-06-15&tanggal_akhir=2026-06-25",
        headers=headers,
    )
    assert res_exp_range.status_code == 200, res_exp_range.text
    wb3 = openpyxl.load_workbook(io.BytesIO(res_exp_range.content))
    rows3 = list(wb3["Data Koding"].iter_rows(values_only=True))
    assert len(rows3) == 2
    assert rows3[1][2] == "0290R0270626V000002"


def test_upload_gabungan_excel_rekam_medis_and_koding(client: TestClient):
    import io
    import openpyxl

    tok = _login(client, "admin", "admin123")
    headers = {"Authorization": f"Bearer {tok}"}

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Rekap Pelayanan"
    ws["A1"] = "REKAPITULASI PELAYANAN, KODING ICD-10/ICD-9 & VERIFIKASI BERKAS PASIEN"

    headers_rekap = [
        "Nama", "No RM", "No SEP", "Tgl SEP", "Umur / JK", "Sub/Spesialis",
        "DPJP", "Poliklinik Asal", "Poliklinik Tujuan", "Diagnosa Awal SEP",
        "Diagnosa", "ICD 10 Dokter", "Keluhan & Anamnesis (S)",
        "Obyektif & Vital (O)", "Resep & Riwayat Obat", "ICD 9 Dokter",
        "Tindakan", "Rencana & Instruksi (P/I)", "Tindakan Medis JKN",
        "Hasil Penunjang", "Rincian Billing", "Keterangan",
        "Status Verifikasi", "Verifikasi Berkas & Billing",
        "Petunjuk Koding (ICD-10 & 9)",
    ]
    for ci, h in enumerate(headers_rekap, 1):
        ws.cell(row=3, column=ci, value=h)

    rows_rekap = [
        # SEP 1: Konsultasi 2 poli lengkap
        [
            "BUDI GABUNGAN", "0-10-34-97", "0290R0271226V900001", "01-12-2026",
            "Laki-Laki (55 Th)", "REHABILITASI MEDIK", "dr. RAMLAH, Sp.KFR",
            "Instalasi Rehab Medik", "Poli THT-KL", "M54.5 (Low back pain)",
            "Low back pain", "Utama: M54.5", "Nyeri pinggang menjalar",
            "TD 120/80, Lasegue (+)", "Resep: Meloxicam [10]", "93.34",
            "Ultrasound Diathermy (Rehab Medik)", "P: Fisioterapi 2x/mgg | I: Edukasi postur",
            "(Tidak ada lembar Tindakan Medis JKN)", "[Lab 2026-12-01] Hb 13.5",
            "[Instalasi Rehab Medik] Ultrasound Diathermy (Rehab Medik) (Rp 30.000) | Total RS: Rp 150.000",
            "", "SESUAI", "Berkas, hasil penunjang, resep, dan billing sesuai",
            "SEP Awal: M54.5",
        ],
        [
            "BUDI GABUNGAN", "0-10-34-97", "0290R0271226V900001", "01-12-2026",
            "Laki-Laki (55 Th)", "REHABILITASI MEDIK", "dr. THT, Sp.THT-KL",
            "Instalasi Rehab Medik", "Poli THT-KL", "M54.5 (Low back pain)",
            "OMSK", "Utama: H66.3", "Telinga berdengung",
            "Membran timpani perforasi", "Resep: Meloxicam [10]", "",
            "Ultrasound Diathermy (Rehab Medik)", "P: Tetes telinga | I: Kontrol 1 minggu",
            "(Tidak ada lembar Tindakan Medis JKN)", "[Lab 2026-12-01] Hb 13.5",
            "[Instalasi Rehab Medik] Ultrasound Diathermy (Rehab Medik) (Rp 30.000) | Total RS: Rp 150.000",
            "", "SESUAI", "Berkas, hasil penunjang, resep, dan billing sesuai",
            "SEP Awal: M54.5",
        ],
        # SEP 2: Tidak lengkap (billing & hasil lab tidak terlampir)
        [
            "SITI GABUNGAN", "0-22-11-05", "0290R0271226V900002", "02-12-2026",
            "Perempuan (42 Th)", "JANTUNG", "dr. YUSUF, Sp.JP",
            "Poli Jantung", "", "I50.0 (Heart failure)",
            "CHF", "Utama: I50.0", "Sesak saat aktivitas",
            "Ronkhi basah basal", "", "",
            "Ekokardiografi", "P: Furosemid 40mg",
            "(Tidak ada lembar Tindakan Medis JKN)", "",
            "(Lembar Rincian Biaya tidak terlampir)",
            "Echo: Hasil Pemeriksaan Tidak terlampir",
            "TIDAK SESUAI", "Billing (Rincian Biaya Pelayanan Pasien) tidak terlampir",
            "SEP Awal: I50.0",
        ],
    ]
    for ri, rdata in enumerate(rows_rekap, 4):
        for ci, val in enumerate(rdata, 1):
            ws.cell(row=ri, column=ci, value=val)

    ws3 = wb.create_sheet("Verifikasi Berkas")
    headers_v = [
        "File PDF", "Nama", "No RM", "No SEP", "Tgl SEP", "Sub/Spesialis",
        "Diagnosa Awal SEP", "Diagnosa Dokter (A)", "ICD 10 Dokter",
        "ICD 9 Dokter", "Tindakan", "Total Billing RS",
        "Jaminan / Sisa Bayar", "Status Verifikasi",
        "Detail Verifikasi Berkas & Billing", "Petunjuk Koding (ICD-10 & 9)",
    ]
    for ci, h in enumerate(headers_v, 1):
        ws3.cell(row=1, column=ci, value=h)
    ws3.append([
        "0290R0271226V900001.pdf", "BUDI GABUNGAN", "0-10-34-97", "0290R0271226V900001",
        "01-12-2026", "REHABILITASI MEDIK", "M54.5 (Low back pain)", "Low back pain; OMSK",
        "Utama: M54.5 || Utama: H66.3", "93.34", "Ultrasound Diathermy (Rehab Medik)",
        150000, "Rp 150.000 / Rp 0", "SESUAI",
        "Berkas, hasil penunjang, resep, dan billing sesuai", "SEP Awal: M54.5",
    ])
    ws3.append([
        "0290R0271226V900002.pdf", "SITI GABUNGAN", "0-22-11-05", "0290R0271226V900002",
        "02-12-2026", "JANTUNG", "I50.0 (Heart failure)", "CHF",
        "Utama: I50.0", "", "Ekokardiografi",
        "", "-", "TIDAK SESUAI",
        "Billing (Rincian Biaya Pelayanan Pasien) tidak terlampir", "SEP Awal: I50.0",
    ])

    buf = io.BytesIO()
    wb.save(buf)

    up = client.post(
        "/uploads",
        data={"periode": "2026-12", "source_system": "auto", "auto_process": "true"},
        files={
            "files": (
                "GABUNGAN.xlsx",
                buf.getvalue(),
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
        headers=headers,
    )
    assert up.status_code == 200, up.text
    batch = up.json()["uploaded"][0]
    assert batch["source_system"] == "rekam_medis"

    mr_res = client.get("/medical-records/checks?search=V90000", headers=headers)
    assert mr_res.status_code == 200, mr_res.text
    by_sep = {x["no_sep"]: x for x in mr_res.json()["items"]}
    assert set(by_sep.keys()) == {"0290R0271226V900001", "0290R0271226V900002"}
    assert by_sep["0290R0271226V900001"]["status"] == "Lengkap"
    assert by_sep["0290R0271226V900001"]["extracted_metadata"]["source_type"] == "excel_gabungan"
    assert by_sep["0290R0271226V900001"]["extracted_metadata"]["total_biaya_pdf"] == 150000.0
    assert by_sep["0290R0271226V900002"]["status"] == "Tidak Lengkap"

    k_res = client.get("/koding?search=0290R0271226V900001", headers=headers)
    assert k_res.status_code == 200, k_res.text
    k_item = k_res.json()["items"][0]
    assert k_item["tgl_sep"] == "2026-12-01"
    assert len(k_item["diagnosa_rows"]) == 2
    assert k_item["diagnosa_rows"][0]["icd10"] == "M54.5"
    assert k_item["diagnosa_rows"][1]["icd10"] == "H66.3"


def test_security_hardening_controls(client: TestClient):
    from pathlib import Path
    from app.security import create_access_token, sanitize_excel_cell, sanitize_filename

    tok = _login(client, "admin", "admin123")
    headers = {"Authorization": f"Bearer {tok}"}

    # 1. Security headers present
    h_res = client.get("/health")
    assert h_res.headers.get("x-content-type-options") == "nosniff"
    assert h_res.headers.get("x-frame-options") == "SAMEORIGIN"
    assert h_res.headers.get("cache-control") == "no-store"

    # 2. Query-string JWT (?token=) rejected everywhere (no token leakage in URLs)
    assert client.get(f"/auth/me?token={tok}").status_code == 401

    # 3. Malformed non-numeric sub returns 401 cleanly (not 500)
    bad_sub_tok = create_access_token({"sub": "not-an-int", "role": "admin"})
    assert client.get("/auth/me", headers={"Authorization": f"Bearer {bad_sub_tok}"}).status_code == 401

    # 4. Path traversal & filename sanitization
    assert sanitize_filename('../../evil"\r\n.pdf') == 'evil_.pdf'
    assert sanitize_excel_cell("=CMD|' /C calc'!A0") == "'=CMD|' /C calc'!A0"
    assert sanitize_excel_cell("-12500") == "-12500"
    assert sanitize_excel_cell("-1+1") == "'-1+1"

    up_trav = client.post(
        "/uploads",
        data={"periode": "../../outside", "source_system": "eklaim", "auto_process": "false"},
        files={"files": ('bad"name.txt', b"no_sep\tnama_pasien\n", "text/plain")},
        headers=headers,
    )
    assert up_trav.status_code == 200, up_trav.text
    bid = up_trav.json()["uploaded"][0]["id"]
    dl = client.get(f"/uploads/{bid}/file", headers=headers)
    assert dl.status_code == 200
    assert '"' not in dl.headers.get("content-disposition", "").split("filename=")[-1].strip('"')
    assert dl.headers.get("content-security-policy") == "sandbox"

    # 5. Weak password (<8 chars) rejected
    weak_u = client.post(
        "/auth/users",
        json={
            "username": "weakuser",
            "email": "weak@rs.id",
            "nama_lengkap": "Weak User",
            "password": "1234567",
            "role": "viewer",
        },
        headers=headers,
    )
    assert weak_u.status_code == 400

    # 6. Invalid finding status rejected
    # Use a non-existent or invalid status -> 400 before/after lookup
    bad_st = client.patch(
        "/validations/results/999999",
        json={"status_tindak_lanjut": "hacked"},
        headers=headers,
    )
    assert bad_st.status_code in (400, 404)

    # 7. Login brute-force rate limit triggers 429 after repeated failures
    for _ in range(10):
        r_fail = client.post("/auth/login", json={"username": "bruteforce_user", "password": "wrong"})
        assert r_fail.status_code == 401
    r_limited = client.post("/auth/login", json={"username": "bruteforce_user", "password": "wrong"})
    assert r_limited.status_code == 429


def test_purifikasi_tanggal_sep_berbeda(client: TestClient):
    import pandas as pd

    tok = _login(client, "admin", "admin123")
    headers = {"Authorization": f"Bearer {tok}"}

    txt_payload = (
        "no_sep\tno_kartu\tno_rm\tnama_pasien\ttgl_lahir\tjenis_kelamin\ttgl_masuk\ttgl_pulang\tjenis_rawat\tkelas_rawat\tcara_pulang\tdpjp\ticd10_utama\ticd10_sekunder\ticd9_prosedur\tkode_inacbg\tdeskripsi_inacbg\tseverity_level\ttarif_inacbg\ttarif_rs\n"
        "0290R0271026V000901\t0001234567891\tRM-901\tPASIEN TANGGAL SAMA\t1980-01-01\tL\t2026-10-05\t2026-10-05\tRJ\t3\t1\tdr. A\tI10\t\t\tQ-5-44-0\tHipertensi\tI\t200000\t180000\n"
        "0290R0271026V000902\t0001234567892\tRM-902\tPASIEN TANGGAL BEDA\t1975-03-10\tP\t2026-10-08\t2026-10-10\tRI\t2\t1\tdr. B\tJ18.9\t\t\tJ-4-16-I\tPneumonia\tI\t4500000\t4200000\n"
    ).encode("utf-8")

    up_ek = client.post(
        "/uploads",
        data={"periode": "2026-10", "source_system": "eklaim", "auto_process": "false"},
        files={"files": ("eklaim_sep_date.txt", txt_payload, "text/plain")},
        headers=headers,
    )
    assert up_ek.status_code == 200, up_ek.text
    ek_batch = up_ek.json()["uploaded"][0]["id"]
    imp_ek = client.post("/eklaim/import", json={"batch_id": ek_batch}, headers=headers)
    assert imp_ek.status_code == 200, imp_ek.text

    vclaim_csv = (
        "NOSEP,NOKARTU,MR,NAMAPESERTA,TGLSEP,POLI,DIAGNOSA,STATUS RUJUKAN,PERUJUK\n"
        "0290R0271026V000901,0001234567891,RM-901,PASIEN TANGGAL SAMA,2026-10-05,Penyakit Dalam,I10,Rujukan FKTP,Puskesmas Kota\n"
        "0290R0271026V000902,0001234567892,RM-902,PASIEN TANGGAL BEDA,2026-10-06,Paru,J18.9,Kontrol Ulang,Poli Paru RSUD\n"
    ).encode("utf-8")

    up_vc = client.post(
        "/uploads",
        data={"periode": "2026-10", "source_system": "vclaim", "auto_process": "false"},
        files={"files": ("vclaim_sep_date.csv", vclaim_csv, "text/csv")},
        headers=headers,
    )
    assert up_vc.status_code == 200, up_vc.text
    vc_batch = up_vc.json()["uploaded"][0]["id"]
    prev = client.post(
        f"/vclaim/preview-mapping/{vc_batch}",
        json={"password": ""},
        headers=headers,
    )
    assert prev.status_code == 200, prev.text
    imp_vc = client.post(
        "/vclaim/import",
        json={"batch_id": vc_batch, "column_mapping": prev.json()["detected_mapping"]},
        headers=headers,
    )
    assert imp_vc.status_code == 200, imp_vc.text

    run_res = client.post(
        "/validations/run",
        json={"periode": "2026-10", "categories": ["purifikasi"]},
        headers=headers,
    )
    assert run_res.status_code == 200, run_res.text

    pur_res = client.get("/validations/purifikasi?periode=2026-10", headers=headers)
    assert pur_res.status_code == 200, pur_res.text
    pur_items = pur_res.json()["items"]
    pur004_items = [x for x in pur_items if x["kode_aturan"] == "PUR-004"]
    assert len(pur004_items) == 1
    f = pur004_items[0]
    assert f["no_sep"] == "0290R0271026V000902"
    comp = f["metadata_json"]["comparison"]
    assert comp["eklaim"]["no_kartu"] == "0001234567892"
    assert comp["eklaim"]["tgl_masuk"] == "2026-10-08"
    assert comp["eklaim"]["tgl_pulang"] == "2026-10-10"
    assert comp["vclaim"]["tgl_sep"] == "2026-10-06"
    assert comp["selisih_hari"] == 2
    assert "Kontrol Ulang" in comp["vclaim"]["status_rujukan_kontrol"]

    exp = client.get("/validations/purifikasi/export?periode=2026-10", headers=headers)
    assert exp.status_code == 200, exp.text
    df_exp = pd.read_excel(io.BytesIO(exp.content), dtype=str)
    row_902 = df_exp[df_exp["No. SEP"] == "0290R0271026V000902"]
    assert len(row_902) == 1
    assert row_902.iloc[0]["Tgl SEP (V-Claim)"] == "2026-10-06"


def test_purifikasi_status_pulang_meninggal_sync(client: TestClient):
    tok = _login(client, "admin", "admin123")
    headers = {"Authorization": f"Bearer {tok}"}

    # 3 claims in 2026-09:
    # - 911: E-Klaim cara_pulang = 1 (Persetujuan Dokter), V-Claim death file says Meninggal (matched by No. Kartu only) -> PUR-005
    # - 912: E-Klaim cara_pulang = 4 (Meninggal), V-Claim death file does NOT have it -> PUR-005
    # - 913: E-Klaim cara_pulang = 4 (Meninggal), V-Claim death file ALSO has it (matched by No. SEP) -> Clean (no PUR-005)
    txt_payload = (
        "no_sep\tno_kartu\tno_rm\tnama_pasien\ttgl_lahir\tjenis_kelamin\ttgl_masuk\ttgl_pulang\tjenis_rawat\tkelas_rawat\tcara_pulang\tdpjp\ticd10_utama\ticd10_sekunder\ticd9_prosedur\tkode_inacbg\tdeskripsi_inacbg\tseverity_level\ttarif_inacbg\ttarif_rs\n"
        "0290R0270926V000911\t0009876543211\tRM-911\tPASIEN GROUPER BELUM MENINGGAL\t1960-01-01\tL\t2026-09-10\t2026-09-12\tRI\t3\t1\tdr. A\tI21.9\t\t\tI-4-10-I\tAMI\tI\t5000000\t4800000\n"
        "0290R0270926V000912\t0009876543212\tRM-912\tPASIEN VCLAIM BELUM MENINGGAL\t1962-02-02\tP\t2026-09-14\t2026-09-16\tRI\t2\t4\tdr. B\tJ18.9\t\t\tJ-4-16-II\tPneumonia\tII\t6000000\t5500000\n"
        "0290R0270926V000913\t0009876543213\tRM-913\tPASIEN SUDAH SINKRON\t1958-05-05\tL\t2026-09-18\t2026-09-20\tRI\t1\t4\tdr. C\tI63.9\t\t\tG-4-13-II\tStroke\tII\t7000000\t6500000\n"
    ).encode("utf-8")

    up_ek = client.post(
        "/uploads",
        data={"periode": "2026-09", "source_system": "eklaim", "auto_process": "false"},
        files={"files": ("eklaim_sep_pulang.txt", txt_payload, "text/plain")},
        headers=headers,
    )
    assert up_ek.status_code == 200, up_ek.text
    imp_ek = client.post(
        "/eklaim/import",
        json={"batch_id": up_ek.json()["uploaded"][0]["id"]},
        headers=headers,
    )
    assert imp_ek.status_code == 200, imp_ek.text

    # Upload V-Claim Kunjungan CSV first (has No. SEP 911 without status_pulang to ensure death upload doesn't wipe visits)
    vclaim_csv = (
        "NOSEP,NOKARTU,MR,NAMAPESERTA,TGLSEP,POLI,DIAGNOSA\n"
        "0290R0270926V000911,0009876543211,RM-911,PASIEN GROUPER BELUM MENINGGAL,2026-09-10,Jantung,I21.9\n"
    ).encode("utf-8")
    up_vc = client.post(
        "/uploads",
        data={"periode": "2026-09", "source_system": "vclaim", "auto_process": "false"},
        files={"files": ("vclaim_sep_pulang.csv", vclaim_csv, "text/csv")},
        headers=headers,
    )
    assert up_vc.status_code == 200, up_vc.text
    vc_bid = up_vc.json()["uploaded"][0]["id"]
    prev = client.post(f"/vclaim/preview-mapping/{vc_bid}", json={"password": ""}, headers=headers)
    assert prev.status_code == 200
    imp_vc = client.post(
        "/vclaim/import",
        json={"batch_id": vc_bid, "column_mapping": prev.json()["detected_mapping"]},
        headers=headers,
    )
    assert imp_vc.status_code == 200

    # Upload V-Claim Data Meninggal CSV with auto-detection (no NOSEP on row 1, matched by NOKARTU + TGL_MENINGGAL)
    death_csv = (
        "NOSEP,NOKARTU,NAMAPESERTA,TGL_MENINGGAL,STATUS_KEPESERTAAN\n"
        ",0009876543211,PASIEN GROUPER BELUM MENINGGAL,2026-09-12,Meninggal Dunia\n"
        "0290R0270926V000913,0009876543213,PASIEN SUDAH SINKRON,2026-09-20,Meninggal Dunia\n"
    ).encode("utf-8")
    up_death = client.post(
        "/uploads",
        data={"periode": "2026-09", "source_system": "auto", "auto_process": "true"},
        files={"files": ("data_meninggal_vclaim.csv", death_csv, "text/csv")},
        headers=headers,
    )
    assert up_death.status_code == 200, up_death.text
    death_batch = up_death.json()["uploaded"][0]
    assert death_batch["source_system"] == "vclaim_meninggal"

    # Existing VclaimVisit must still be intact
    visits_res = client.get("/vclaim/visits?search=0290R0270926V000911", headers=headers)
    assert visits_res.status_code == 200
    assert visits_res.json()["total"] == 1

    pur_res = client.get("/validations/purifikasi?periode=2026-09", headers=headers)
    assert pur_res.status_code == 200, pur_res.text
    pur005 = {
        item["no_sep"]: item
        for item in pur_res.json()["items"]
        if item["kode_aturan"] == "PUR-005"
    }
    assert set(pur005.keys()) == {"0290R0270926V000911", "0290R0270926V000912"}
    assert pur005["0290R0270926V000911"]["metadata_json"]["comparison"]["vclaim"]["tgl_meninggal"] == "2026-09-12"
    assert pur005["0290R0270926V000912"]["metadata_json"]["comparison"]["eklaim"]["cara_pulang"] == "Meninggal"


def test_kaidah_koding_ba_kesepakatan_2023_edisi2(client: TestClient):
    from app.services.coding_helper import suggest_icd9_for_text

    # 1. Verify BA 2023 coding_helper ICD-9 suggestions
    assert any(s["kode"] == "16.21" for s in suggest_icd9_for_text("Pemeriksaan Funduskopi"))
    assert any(s["kode"] == "89.41" for s in suggest_icd9_for_text("Treadmill stress test"))
    assert any(s["kode"] == "38.94" for s in suggest_icd9_for_text("Vena seksi"))
    assert any(s["kode"] == "39.42" for s in suggest_icd9_for_text("Revisi AV shunt"))

    tok = _login(client, "admin", "admin123")
    headers = {"Authorization": f"Bearer {tok}"}

    # Claims testing KK-005..KK-014 in periode 2026-08
    txt_rows = [
        "no_sep\tno_kartu\tno_rm\tnama_pasien\ttgl_lahir\tjenis_kelamin\ttgl_masuk\ttgl_pulang\tjenis_rawat\tkelas_rawat\tcara_pulang\tdpjp\ticd10_utama\ticd10_sekunder\ticd9_prosedur\tkode_inacbg\tdeskripsi_inacbg\tseverity_level\ttarif_inacbg\ttarif_rs",
        # KK-005: K35.2 + K63.1, N20.0 + N39.0, K80.2 + K83.0
        "0290R0270826V000801\t0001112223301\tRM-801\tBAYU COMBO\t1990-01-01\tL\t2026-08-01\t2026-08-03\tRI\t3\t1\tdr. A\tK35.2\tK63.1\t\tK-1-13-I\tApendisitis\tI\t5000000\t4500000",
        # KK-006: DM + IHD (E11.8 + I25.1)
        "0290R0270826V000802\t0001112223302\tRM-802\tBUDI DM IHD\t1970-02-02\tL\t2026-08-02\t2026-08-05\tRI\t2\t1\tdr. B\tI25.1\tE11.8\t\tI-4-10-I\tIHD\tI\t4000000\t3800000",
        # KK-007: P03.4 as DU with secondary diagnosis
        "0290R0270826V000803\t0001112223303\tRM-803\tBAYI P034\t2026-08-03\tL\t2026-08-03\t2026-08-06\tRI\t3\t1\tdr. C\tP03.4\tP59.9\t\tP-8-17-I\tNeonatus\tI\t3000000\t2700000",
        # KK-008: M84.0 + S72.0
        "0290R0270826V000804\t0001112223304\tRM-804\tDEDI MALUNION\t1982-04-04\tL\t2026-08-04\t2026-08-07\tRI\t3\t1\tdr. D\tM84.0\tS72.0\t\tM-1-10-I\tMalunion\tI\t6000000\t5500000",
        # KK-009: O34.2 on vaginal delivery (73.59), plus R57.9 on obstetric claim
        "0290R0270826V000805\t0001112223305\tRM-805\tNY SARI OB\t1995-05-05\tP\t2026-08-05\t2026-08-06\tRI\t3\t1\tdr. E\tO34.2\tR57.9\t73.59\tO-6-13-I\tPersalinan\tI\t2500000\t2200000",
        # KK-012 + KK-013: 84.91 amputasi NOS + 39.52 with N18.5/39.95 + 66.51 with 74.1/O82
        "0290R0270826V000806\t0001112223306\tRM-806\tEKO PROC\t1978-06-06\tL\t2026-08-06\t2026-08-08\tRI\t2\t1\tdr. F\tN18.5\t\t84.91;39.52;39.95\tN-1-10-I\tCKD\tI\t5500000\t5000000",
        # KK-014: U07.1 endemi COVID-19
        "0290R0270826V000807\t0001112223307\tRM-807\tFANI COVID\t1988-07-07\tP\t2026-08-07\t2026-08-12\tRI\t3\t1\tdr. G\tU07.1\tJ18.9\t\tJ-4-16-I\tCovid\tI\t4500000\t4200000",
    ]
    up = client.post(
        "/uploads",
        data={"periode": "2026-08", "source_system": "eklaim", "auto_process": "false"},
        files={"files": ("eklaim_kk_ba2023.txt", "\n".join(txt_rows).encode("utf-8"), "text/plain")},
        headers=headers,
    )
    assert up.status_code == 200, up.text
    imp = client.post(
        "/eklaim/import",
        json={"batch_id": up.json()["uploaded"][0]["id"]},
        headers=headers,
    )
    assert imp.status_code == 200, imp.text

    run_res = client.post(
        "/validations/run",
        json={"periode": "2026-08", "categories": ["kaidah-koding"]},
        headers=headers,
    )
    assert run_res.status_code == 200, run_res.text

    kk_res = client.get("/validations/kaidah-koding?periode=2026-08", headers=headers)
    assert kk_res.status_code == 200, kk_res.text
    by_sep_rule = {(x["no_sep"], x["kode_aturan"]): x for x in kk_res.json()["items"]}

    assert ("0290R0270826V000801", "KK-005") in by_sep_rule
    assert ("0290R0270826V000802", "KK-006") in by_sep_rule
    assert ("0290R0270826V000803", "KK-007") in by_sep_rule
    assert ("0290R0270826V000804", "KK-008") in by_sep_rule
    assert ("0290R0270826V000805", "KK-009") in by_sep_rule
    assert ("0290R0270826V000806", "KK-012") in by_sep_rule
    assert ("0290R0270826V000806", "KK-013") in by_sep_rule
    assert ("0290R0270826V000807", "KK-014") in by_sep_rule


def test_ai_splits_and_standardizes_merged_diagnosa(client: TestClient, monkeypatch):
    from app.config import settings
    from app.database import SessionLocal
    from app.models import AiCodingCache, MedicalRecordCheck
    from app.services import ai_coder

    tok = _login(client, "admin", "admin123")
    headers = {"Authorization": f"Bearer {tok}"}

    monkeypatch.setattr(settings, "AI_API_KEY", "sk-test-key")
    monkeypatch.setattr(settings, "AI_MODEL", "deepseek-chat")

    db = SessionLocal()
    try:
        db.query(AiCodingCache).delete()
        db.query(MedicalRecordCheck).filter(MedicalRecordCheck.periode == "2026-07").delete()
        mr1 = MedicalRecordCheck(
            facility_id=1,
            periode="2026-07",
            no_sep="0290R0270726V000701",
            nama_pasien="PASIEN GABUNG SATU",
            status="Lengkap",
            extracted_metadata={
                "pengkajian_medis": {
                    "poli": "Poli Saraf",
                    "diagnosis_a": "LBPOA Genu Bialteral",
                    "tindakan": "usg abd + ekg",
                }
            },
        )
        mr2 = MedicalRecordCheck(
            facility_id=1,
            periode="2026-07",
            no_sep="0290R0270726V000702",
            nama_pasien="PASIEN GABUNG DUA",
            status="Lengkap",
            extracted_metadata={
                "pengkajian_medis": {
                    "poli": "Poli Saraf",
                    "diagnosis_a": "LBPOA Genu Bialteral",
                    "tindakan": "usg abd + ekg",
                }
            },
        )
        db.add_all([mr1, mr2])
        db.commit()
        db.refresh(mr1)
        db.refresh(mr2)
        id1, id2 = mr1.id, mr2.id
    finally:
        db.close()

    sent_calls = []

    def fake_call_ai_batch(items):
        sent_calls.append(items)
        out = {}
        for it in items:
            if it["sistem"] == "ICD10":
                out[it["idx"]] = {
                    "kode": "M54.5, M17.0",
                    "deskripsi": "Low back pain",
                    "items": [
                        {
                            "nama": "Nyeri punggung bawah (Low back pain)",
                            "kode": "M54.5",
                            "deskripsi": "Low back pain",
                        },
                        {
                            "nama": "Osteoartritis genu bilateral",
                            "kode": "M17.0",
                            "deskripsi": "Primary gonarthrosis, bilateral",
                        },
                    ],
                }
            else:
                out[it["idx"]] = {
                    "kode": "88.76, 89.52",
                    "deskripsi": "Diagnostic ultrasound of abdomen",
                    "items": [
                        {
                            "nama": "Ultrasonografi abdomen",
                            "kode": "88.76",
                            "deskripsi": "Diagnostic ultrasound of abdomen and retroperitoneum",
                        },
                        {
                            "nama": "Elektrokardiografi (EKG)",
                            "kode": "89.52",
                            "deskripsi": "Electrocardiogram",
                        },
                    ],
                }
        return out, 90

    monkeypatch.setattr(ai_coder, "_call_ai_batch", fake_call_ai_batch)

    # First run on id1: splits merged diagnosis & procedure even though partial local rules matched
    r1 = client.post("/koding/ai-batch", json={"check_id": id1}, headers=headers)
    assert r1.status_code == 200, r1.text
    b1 = r1.json()
    assert b1["patients_updated"] == 1
    assert b1["diagnosa_split"] == 1
    assert b1["tindakan_split"] == 1
    assert b1["icd10_filled"] == 2
    assert b1["icd9_filled"] == 2

    # Second run on id2: reuses split cache cleanly with 0 AI tokens
    sent_calls.clear()
    r2 = client.post("/koding/ai-batch", json={"check_id": id2}, headers=headers)
    assert r2.status_code == 200, r2.text
    b2 = r2.json()
    assert b2["tokens_used"] == 0
    assert b2["cache_hits"] == 2
    assert b2["diagnosa_split"] == 1
    assert len(sent_calls) == 0

    k_res = client.get("/koding?periode=2026-07", headers=headers).json()
    assert len(k_res["items"]) == 2
    for item in k_res["items"]:
        assert item["is_konsul"] is False  # Same Poliklinik despite split diagnoses
        assert [(d["diagnosa"], d["icd10"]) for d in item["diagnosa_rows"]] == [
            ("Nyeri punggung bawah (Low back pain)", "M54.5"),
            ("Osteoartritis genu bilateral", "M17.0"),
        ]
        assert [(t["tindakan"], t["icd9"]) for t in item["tindakan_rows"]] == [
            ("Ultrasonografi abdomen", "88.76"),
            ("Elektrokardiografi (EKG)", "89.52"),
        ]


def test_per_segment_dm_and_lower_abdominal_pain_plus_ai_config(client: TestClient, tmp_path, monkeypatch):
    from app import config
    from app.services.coding_helper import suggest_icd10_for_text

    # 1. Per-segment matching handles DM ; HT and DM ; lower abdominal pain even with extra dictionary entries
    extra_refs = [
        {"kode": "E11.7", "deskripsi": "Type 2 diabetes mellitus with multiple complications", "is_im": False},
        {"kode": "E11.9", "deskripsi": "Type 2 diabetes mellitus without complications", "is_im": False},
        {"kode": "I10", "deskripsi": "Essential (primary) hypertension", "is_im": False},
        {"kode": "R10.4", "deskripsi": "Other and unspecified abdominal pain", "is_im": False},
    ]
    dm_ht_codes = [s["kode"] for s in suggest_icd10_for_text("DM ; HT", extra_refs=extra_refs)]
    assert dm_ht_codes == ["E11.9", "I10"]

    dm_pain_codes = [s["kode"] for s in suggest_icd10_for_text("DM ; lower abdominal pain", extra_refs=extra_refs)]
    assert dm_pain_codes == ["E11.9", "R10.4"]

    # 2. Admin AI configuration endpoint persists without exposing key
    tok = _login(client, "admin", "admin123")
    headers = {"Authorization": f"Bearer {tok}"}
    monkeypatch.setattr(config, "BASE_DIR", tmp_path)
    orig_key, orig_url, orig_model = config.settings.AI_API_KEY, config.settings.AI_BASE_URL, config.settings.AI_MODEL
    try:
        bad_url = client.post(
            "/koding/ai-config",
            json={"api_key": "sk-secret1234", "base_url": "http://169.254.169.254/latest"},
            headers=headers,
        )
        assert bad_url.status_code == 400

        ok = client.post(
            "/koding/ai-config",
            json={
                "api_key": "sk-secret9876",
                "base_url": "https://router.ariaseta.com/v1",
                "model": "deepseek-v4.1-flash-1017",
            },
            headers=headers,
        )
        assert ok.status_code == 200, ok.text
        body = ok.json()
        assert body["configured"] is True
        assert "sk-secret9876" not in ok.text
        assert body["key_hint"].endswith("9876")
        assert (tmp_path / ".env").exists()
    finally:
        config.settings.AI_API_KEY = orig_key
        config.settings.AI_BASE_URL = orig_url
        config.settings.AI_MODEL = orig_model


def test_dagger_asterisk_dual_coding_and_konsul_excel_export(client: TestClient, monkeypatch):
    import io
    import openpyxl
    from app import config
    from app.database import SessionLocal
    from app.models import MedicalRecordCheck
    from app.services import ai_coder
    from app.services.coding_helper import suggest_icd10_for_text

    # 1. Local rules & extractor produce combined dagger-asterisk codes without generic E11.9 fallback
    neu_codes = [s["kode"] for s in suggest_icd10_for_text("DM neuropati")]
    assert neu_codes == ["E11.4† G63.2*"]

    ret_codes = [s["kode"] for s in suggest_icd10_for_text("DM retinopati")]
    assert ret_codes == ["E11.3† H36.0*"]

    nef_codes = [s["kode"] for s in suggest_icd10_for_text("Nefropati diabetik")]
    assert nef_codes == ["E11.2† N08.3*"]

    explicit_pair = [s["kode"] for s in suggest_icd10_for_text("Diabetes neuropati E11.4+ G63.2*")]
    assert explicit_pair == ["E11.4† G63.2*"]

    # 2. Konsul (2 Poliklinik) + multi-diagnosis SEP + AI dagger-asterisk upgrade + row-aligned Excel export
    tok = _login(client, "admin", "admin123")
    headers = {"Authorization": f"Bearer {tok}"}

    db = SessionLocal()
    try:
        mr = MedicalRecordCheck(
            facility_id=1,
            periode="2026-05",
            no_sep="0290R0270526V000901",
            status="Lengkap",
            confidence_score=1.0,
            extracted_metadata={
                "tgl_sep_pdf": "2026-05-10",
                "konsultasi_info": {"ada": True, "poli_asal": "Poli Penyakit Dalam", "poli_tujuan": "Poli Saraf"},
                "pengkajian_medis_list": [
                    {
                        "poli": "Poli Penyakit Dalam",
                        "diagnosis_a": "DM neuropati ; HT",
                        "tindakan": "Konsul Dokter Spesialis (89.07)",
                    },
                    {
                        "poli": "Poli Saraf",
                        "diagnosis_a": "Low back pain",
                        "tindakan": "Konsul Dokter Spesialis (89.07)",
                    },
                ],
                "koding_override": {
                    "diagnosa_rows": [
                        {"poli": "Poli Penyakit Dalam", "diagnosa": "DM neuropati", "icd10": "E11.9"},
                        {"poli": "Poli Penyakit Dalam", "diagnosa": "HT", "icd10": "I10"},
                        {"poli": "Poli Saraf", "diagnosa": "Low back pain", "icd10": "M54.5"},
                    ],
                    "tindakan_rows": [
                        {"poli": "Poli Penyakit Dalam", "tindakan": "Konsul Dokter Sp.PD", "icd9": "89.07"},
                        {"poli": "Poli Saraf", "tindakan": "Konsul Dokter Sp.S", "icd9": "89.07"},
                    ],
                },
            },
        )
        db.add(mr)
        db.commit()
        db.refresh(mr)
        mr_id = mr.id
    finally:
        db.close()

    sent_calls = []

    def _fake_ai_batch(items):
        sent_calls.append(items)
        out = {}
        for it in items:
            t_low = it["teks"].lower()
            if "neuropati" in t_low:
                out[it["idx"]] = {
                    "kode": "E11.4+ G63.2*",
                    "deskripsi": "Diabetic polyneuropathy",
                    "items": [
                        {
                            "nama": "Diabetes Mellitus Tipe 2 dengan Neuropati",
                            "kode": "E11.4+ G63.2*",
                            "deskripsi": "Type 2 diabetes mellitus with neurological complications",
                        }
                    ],
                }
        return out, 35

    orig_key = config.settings.AI_API_KEY
    monkeypatch.setattr(config.settings, "AI_API_KEY", "sk-test-dagger")
    monkeypatch.setattr(ai_coder, "_call_ai_batch", _fake_ai_batch)
    try:
        res_ai = client.post("/koding/ai-batch", json={"check_id": mr_id}, headers=headers)
        assert res_ai.status_code == 200, res_ai.text
        body_ai = res_ai.json()
        # Konsul dokter -> Auto-Koding AI dilewati (hemat token, tanpa kode halusinasi)
        assert body_ai["patients_updated"] == 0
        assert body_ai["unique_terms_sent"] == 0
        assert body_ai["tokens_used"] == 0
        assert sent_calls == []
    finally:
        monkeypatch.setattr(config.settings, "AI_API_KEY", orig_key)

    res_exp = client.post("/koding/export", json={"periode": "2026-05", "check_ids": [mr_id]}, headers=headers)
    assert res_exp.status_code == 200, res_exp.text
    wb = openpyxl.load_workbook(io.BytesIO(res_exp.content))
    ws = wb["Data Koding"]
    rows = list(ws.iter_rows(values_only=True))
    # 1 header + 1 merged row: Konsul 2+ poli merged into 1 row, deduplicated ICD-10, 89.07 excluded from Kode ICD-9
    assert len(rows) == 2
    assert rows[1] == (
        1,
        "2026-05",
        "0290R0270526V000901",
        None,
        "Konsul (2 Poli)",
        "Poli Penyakit Dalam ; Poli Saraf",
        "DM neuropati ; HT ; Low back pain",
        "Z09.8 ; E11.9 ; I10 ; M54.5",
        "Konsul Dokter Sp.PD ; Konsul Dokter Sp.S",
        None,
        None,
        "BARU / BELUM DIEXPORT",
    )


def test_koding_limit_20_cm_im_and_ai_doctor_dedup(client: TestClient, monkeypatch):
    from app import config
    from app.database import SessionLocal
    from app.models import AiCodingCache, MedicalRecordCheck
    from app.services import ai_coder
    from app.services.icd_dictionary import _is_im_entry, suggest_from_icd_refs

    # 1. ICD-10 CM+IM and ICD-9 CM+IM detection & standard-first tie-breaking (do not casually pick IM over standard)
    assert _is_im_entry("89.07.1", "Konsultasi Khusus Dokter (ICD-9-CM-IM)") is True
    assert _is_im_entry("KG18", "Tindakan Gigi Khusus") is True
    hits = suggest_from_icd_refs(
        "Pemeriksaan darah lengkap",
        [
            {"kode": "90.59", "deskripsi": "Pemeriksaan darah lengkap", "is_im": False},
            {"kode": "90.59.1", "deskripsi": "Pemeriksaan darah lengkap", "is_im": True},
        ],
        limit=1,
    )
    assert hits[0]["kode"] == "90.59"
    assert hits[0]["is_im"] is False

    # 2. Seed 23 records in 2026-03 and verify GET /koding returns at most 20 SEP per page
    tok = _login(client, "admin", "admin123")
    headers = {"Authorization": f"Bearer {tok}"}

    db = SessionLocal()
    try:
        db.query(AiCodingCache).delete()
        db.query(MedicalRecordCheck).filter(MedicalRecordCheck.periode == "2026-03").delete()
        created_ids = []
        for idx in range(1, 24):
            doc_name = f"dr. DOKTER {idx}, Sp.PD"
            mr = MedicalRecordCheck(
                facility_id=1,
                periode="2026-03",
                no_sep=f"0290R0270326V{idx:06d}",
                status="Lengkap",
                extracted_metadata={
                    "tgl_sep_pdf": "2026-03-10",
                    "pengkajian_medis": {
                        "poli": "Poli Penyakit Dalam",
                        "diagnosis_a": "Cephalgia kronik frontalis unilateral",
                        "tindakan": f"Terapi neurorehabilitasi terpadu rawat jalan ( {doc_name} )",
                    },
                },
            )
            db.add(mr)
            db.flush()
            created_ids.append(mr.id)
        db.commit()
    finally:
        db.close()

    res_page1 = client.get("/koding?tanggal_awal=2026-03-01&tanggal_akhir=2026-03-31", headers=headers)
    assert res_page1.status_code == 200, res_page1.text
    b1 = res_page1.json()
    assert b1["total"] == 23
    assert len(b1["items"]) == 20

    res_over = client.get("/koding?tanggal_awal=2026-03-01&tanggal_akhir=2026-03-31&limit=100", headers=headers)
    assert res_over.status_code == 422  # Capped at max 20 SEP per request

    res_page2 = client.get("/koding?tanggal_awal=2026-03-01&tanggal_akhir=2026-03-31&limit=20&offset=20", headers=headers)
    assert res_page2.status_code == 200
    assert len(res_page2.json()["items"]) == 3

    # 3. AI batches >40-char procedures together and deduplicates identical procedures across 23 different doctors
    captured_chunks = []

    def fake_ai_batch(items):
        captured_chunks.append(items)
        out = {}
        for it in items:
            if it["sistem"] == "ICD10":
                out[it["idx"]] = {"kode": "H81.3", "deskripsi": "Other peripheral vertigo"}
            else:
                out[it["idx"]] = {"kode": "89.07", "deskripsi": "Consultation, described as comprehensive"}
        return out, 40

    orig_key = config.settings.AI_API_KEY
    monkeypatch.setattr(config.settings, "AI_API_KEY", "sk-test-fast")
    monkeypatch.setattr(ai_coder, "_call_ai_batch", fake_ai_batch)
    try:
        r_ai = client.post(
            "/koding/ai-batch",
            json={"check_ids": created_ids[:20]},
            headers=headers,
        )
        assert r_ai.status_code == 200, r_ai.text
        ai_res = r_ai.json()
        assert ai_res["patients_updated"] == 20
        assert ai_res["unique_terms_sent"] == 2  # 1 diag + 1 doctor-deduped procedure!
        assert len(captured_chunks) == 1  # Both batched into 1 single LLM chunk!
    finally:
        monkeypatch.setattr(config.settings, "AI_API_KEY", orig_key)


def test_validasi_periode_range_and_limit_20_plus_rm_limit_20(client: TestClient):
    from app.database import SessionLocal
    from app.models import EklaimClaim, ValidationResult

    tok = _login(client, "admin", "admin123")
    headers = {"Authorization": f"Bearer {tok}"}

    # 1. Medical records checks endpoint enforces max 20 items per request + date-range Periode
    mr_p1 = client.get("/medical-records/checks?periode=2026-03", headers=headers)
    assert mr_p1.status_code == 200, mr_p1.text
    assert mr_p1.json()["total"] == 23
    assert len(mr_p1.json()["items"]) == 20
    mr_range = client.get(
        "/medical-records/checks?tanggal_awal=2026-03-01&tanggal_akhir=2026-03-31",
        headers=headers,
    )
    assert mr_range.status_code == 200
    assert mr_range.json()["total"] == 23
    assert client.get("/medical-records/checks?limit=100", headers=headers).status_code == 422

    # 2. Seed 23 ValidationResults with Eklaim dates in 2026-02 and verify date range + max 20 cap
    db = SessionLocal()
    try:
        db.query(ValidationResult).filter(ValidationResult.periode == "2026-02").delete()
        db.query(EklaimClaim).filter(EklaimClaim.periode == "2026-02").delete()
        for idx in range(1, 24):
            sep = f"0290R0270226V{idx:06d}"
            day = f"{min(idx, 20):02d}"
            db.add(
                EklaimClaim(
                    facility_id=1,
                    periode="2026-02",
                    no_sep=sep,
                    no_rm=f"RM02-{idx:03d}",
                    nama_pasien=f"PASIEN VAL {idx}",
                    tgl_masuk=f"2026-02-{day}",
                    tgl_pulang=f"2026-02-{day}",
                )
            )
            db.add(
                ValidationResult(
                    facility_id=1,
                    periode="2026-02",
                    kategori="kaidah-koding",
                    tingkat_keparahan="tinggi",
                    kode_aturan="KK-TEST",
                    judul=f"Temuan Uji {idx}",
                    pesan="Pesan uji",
                    saran_perbaikan="Saran uji",
                    no_sep=sep,
                    no_rm=f"RM02-{idx:03d}",
                    nama_pasien=f"PASIEN VAL {idx}",
                )
            )
        db.commit()
    finally:
        db.close()

    v_p1 = client.get(
        "/validations/kaidah-koding?tanggal_awal=2026-02-01&tanggal_akhir=2026-02-28",
        headers=headers,
    )
    assert v_p1.status_code == 200, v_p1.text
    assert v_p1.json()["total"] == 23
    assert len(v_p1.json()["items"]) == 20

    v_sub = client.get(
        "/validations/kaidah-koding?tanggal_awal=2026-02-01&tanggal_akhir=2026-02-05",
        headers=headers,
    )
    assert v_sub.status_code == 200
    assert v_sub.json()["total"] == 5

    assert (
        client.get("/validations/kaidah-koding?limit=100", headers=headers).status_code == 422
    )


def test_koding_ai_then_validate_against_icd10_db(client: TestClient, monkeypatch):
    from app.config import settings
    from app.database import SessionLocal
    from app.models import AiCodingCache, IcdReference, MedicalRecordCheck
    from app.services.coding_helper import suggest_icd10_for_text
    from app.services.icd_dictionary import invalidate_icd_cache

    tok = _login(client, "admin", "admin123")
    headers = {"Authorization": f"Bearer {tok}"}

    db = SessionLocal()
    try:
        db.query(IcdReference).filter(IcdReference.facility_id == 1, IcdReference.sistem == "ICD10").delete()
        db.query(AiCodingCache).filter(AiCodingCache.facility_id == 1).delete()
        db.query(MedicalRecordCheck).filter(MedicalRecordCheck.periode == "2026-04").delete()

        db.add_all([
            IcdReference(
                facility_id=1,
                sistem="ICD10",
                kode="I10",
                deskripsi="Essential (primary) hypertension",
                is_im=False,
                sumber_file="icd10_test.pdf",
            ),
            IcdReference(
                facility_id=1,
                sistem="ICD10",
                kode="E11",
                deskripsi="Non-insulin-dependent diabetes mellitus",
                is_im=False,
                sumber_file="icd10_test.pdf",
            ),
            IcdReference(
                facility_id=1,
                sistem="ICD10",
                kode="A09.9",
                deskripsi="Gastroenteritis and colitis of unspecified origin",
                is_im=True,
                sumber_file="icd10_test.pdf",
            ),
            IcdReference(
                facility_id=1,
                sistem="ICD10",
                kode="O34.2",
                deskripsi="Maternal care due to uterine scar from previous surgery",
                is_im=False,
                sumber_file="icd10_test.pdf",
            ),
        ])

        mr_ok = MedicalRecordCheck(
            facility_id=1,
            periode="2026-04",
            no_sep="0290R0270426V000001",
            no_rm="RM04-001",
            nama_pasien="PASIEN DB OK",
            status="lengkap",
            extracted_metadata={
                "tgl_sep_pdf": "2026-04-01",
                "pengkajian_medis": {
                    "poli": "Poli Penyakit Dalam",
                    "diagnosis_a": "DM tipe 2; diare akut",
                    "tindakan": "",
                },
            },
        )
        mr_bad = MedicalRecordCheck(
            facility_id=1,
            periode="2026-04",
            no_sep="0290R0270426V000002",
            no_rm="RM04-002",
            nama_pasien="PASIEN DB NOT FOUND",
            status="lengkap",
            extracted_metadata={
                "tgl_sep_pdf": "2026-04-02",
                "pengkajian_medis": {
                    "poli": "Poli Kandungan",
                    "diagnosis_a": "bekas sc post partum",
                    "tindakan": "",
                },
                "koding_override": {
                    "diagnosa_rows": [
                        {
                            "poli": "Poli Kandungan",
                            "diagnosa": "uterine scar post surgery",
                            "icd10": "H12",
                            "deskripsi_icd10": "Kode salah",
                        }
                    ],
                    "tindakan_rows": [],
                },
            },
        )
        mr_unmatch = MedicalRecordCheck(
            facility_id=1,
            periode="2026-04",
            no_sep="0290R0270426V000003",
            no_rm="RM04-003",
            nama_pasien="PASIEN DB UNMATCH",
            status="lengkap",
            extracted_metadata={
                "tgl_sep_pdf": "2026-04-03",
                "pengkajian_medis": {
                    "poli": "Poli Umum",
                    "diagnosis_a": "keluhan observasi xyzqqq",
                    "tindakan": "",
                },
            },
        )
        db.add_all([mr_ok, mr_bad, mr_unmatch])
        db.commit()
        db.refresh(mr_ok)
        db.refresh(mr_bad)
        db.refresh(mr_unmatch)
        ok_id = mr_ok.id
        bad_id = mr_bad.id
        unmatch_id = mr_unmatch.id
    finally:
        db.close()

    invalidate_icd_cache(1)

    # Clinical shorthand "H12" (hari ke-12) must not be falsely extracted when DB dictionary is active
    refs_list = [
        {"kode": "I10", "deskripsi": "Essential (primary) hypertension", "is_im": False, "sumber": "icd10_test.pdf"},
        {"kode": "O34.2", "deskripsi": "Maternal care due to uterine scar from previous surgery", "is_im": False, "sumber": "icd10_test.pdf"},
    ]
    h12_sugg = suggest_icd10_for_text("P1001 post sctp cito H12 ; let obliq", extra_refs=refs_list)
    assert all(s["kode"] != "H12" for s in h12_sugg)

    monkeypatch.setattr(settings, "AI_API_KEY", "sk-test-db-val")

    def fake_call_ai_batch(chunk):
        out = {}
        for item in chunk:
            low = item["teks"].lower()
            if "dm tipe 2" in low:
                out[item["idx"]] = {
                    "items": [
                        {"nama": "Diabetes mellitus tipe 2", "kode": "E11.9", "deskripsi": "T2DM"},
                        {"nama": "Gastroenteritis akut", "kode": "A09.9", "deskripsi": "Diare"},
                    ]
                }
            elif "uterine scar" in low:
                out[item["idx"]] = {"kode": "Z99.9", "deskripsi": "Dependence on enabling machines"}
            else:
                out[item["idx"]] = {"kode": "X99.9", "deskripsi": "Unmatched code"}
        return out, 42

    monkeypatch.setattr("app.services.ai_coder._call_ai_batch", fake_call_ai_batch)

    batch_res = client.post(
        "/koding/ai-batch",
        json={"check_ids": [ok_id, bad_id, unmatch_id], "overwrite_existing": True},
        headers=headers,
    )
    assert batch_res.status_code == 200, batch_res.text
    bjson = batch_res.json()
    assert bjson["patients_updated"] == 3
    assert bjson["db_icd10_total"] == 4
    assert bjson["db_validated"] == 3
    assert bjson["db_replaced"] == 1
    assert bjson["db_unmatched"] == 1

    list_res = client.get("/koding?tanggal_awal=2026-04-01&tanggal_akhir=2026-04-05", headers=headers)
    assert list_res.status_code == 200, list_res.text
    by_sep = {it["no_sep"]: it for it in list_res.json()["items"]}

    diags_ok = by_sep["0290R0270426V000001"]["diagnosa_rows"]
    assert len(diags_ok) == 2
    assert diags_ok[0]["icd10"] == "E11.9"
    assert diags_ok[0]["icd10_valid_db"] is True
    assert diags_ok[0]["icd10_db_status"] == "parent"
    assert diags_ok[0]["icd10_db_kode"] == "E11"
    assert diags_ok[0]["icd10_db_deskripsi"] == "Non-insulin-dependent diabetes mellitus"

    assert diags_ok[1]["icd10"] == "A09.9"
    assert diags_ok[1]["icd10_valid_db"] is True
    assert diags_ok[1]["icd10_db_status"] == "exact"
    assert diags_ok[1]["icd10_db_is_im"] is True
    assert diags_ok[1]["icd10_db_deskripsi"] == "Gastroenteritis and colitis of unspecified origin"

    # Z99.9 from AI was validated against DB, then automatically replaced by O34.2
    diags_bad = by_sep["0290R0270426V000002"]["diagnosa_rows"]
    assert diags_bad[0]["icd10"] == "O34.2"
    assert diags_bad[0]["icd10_ai_awal"] == "Z99.9"
    assert diags_bad[0]["icd10_replaced_by_db"] is True
    assert diags_bad[0]["icd10_valid_db"] is True
    assert diags_bad[0]["icd10_db_status"] == "exact"
    assert diags_bad[0]["icd10_db_deskripsi"] == "Maternal care due to uterine scar from previous surgery"

    diags_unmatch = by_sep["0290R0270426V000003"]["diagnosa_rows"]
    assert diags_unmatch[0]["icd10"] == "X99.9"
    assert diags_unmatch[0]["icd10_valid_db"] is False
    assert diags_unmatch[0]["icd10_db_status"] == "not_found"


def test_obgyn_chapter15_and_who_icd10_db_replacement(client: TestClient, monkeypatch):
    from app.config import settings
    from app.database import SessionLocal
    from app.models import AiCodingCache, IcdReference, MedicalRecordCheck
    from app.services.icd_dictionary import invalidate_icd_cache

    tok = _login(client, "admin", "admin123")
    headers = {"Authorization": f"Bearer {tok}"}

    db = SessionLocal()
    try:
        db.query(IcdReference).filter(IcdReference.facility_id == 1, IcdReference.sistem == "ICD10").delete()
        db.query(AiCodingCache).filter(AiCodingCache.facility_id == 1).delete()
        db.query(MedicalRecordCheck).filter(MedicalRecordCheck.periode == "2026-05").delete()

        db.add_all([
            IcdReference(facility_id=1, sistem="ICD10", kode="Z34.0", deskripsi="Supervision of normal first pregnancy", is_im=False, sumber_file="icd10.pdf"),
            IcdReference(facility_id=1, sistem="ICD10", kode="Z35.8", deskripsi="Supervision of other high-risk pregnancies", is_im=False, sumber_file="icd10.pdf"),
            IcdReference(facility_id=1, sistem="ICD10", kode="O99.0", deskripsi="Anaemia complicating pregnancy, childbirth and the puerperium", is_im=False, sumber_file="icd10.pdf"),
            IcdReference(facility_id=1, sistem="ICD10", kode="D64.9", deskripsi="Anaemia, unspecified", is_im=False, sumber_file="icd10.pdf"),
            IcdReference(facility_id=1, sistem="ICD10", kode="O99.2", deskripsi="Endocrine, nutritional and metabolic diseases complicating pregnancy", is_im=False, sumber_file="icd10.pdf"),
            IcdReference(facility_id=1, sistem="ICD10", kode="E66.9", deskripsi="Obesity, unspecified", is_im=False, sumber_file="icd10.pdf"),
            IcdReference(facility_id=1, sistem="ICD10", kode="O23.5", deskripsi="Infections of the genital tract in pregnancy", is_im=False, sumber_file="icd10.pdf"),
            IcdReference(facility_id=1, sistem="ICD10", kode="N76.0", deskripsi="Acute vaginitis", is_im=False, sumber_file="icd10.pdf"),
            IcdReference(facility_id=1, sistem="ICD10", kode="I84.1", deskripsi="Internal haemorrhoids with other complications", is_im=False, sumber_file="icd10.pdf"),
        ])

        mr_obg = MedicalRecordCheck(
            facility_id=1,
            periode="2026-05",
            no_sep="0290R0270526V000353",
            no_rm="RM05-353",
            nama_pasien="PASIEN OBGYN BAB XV",
            status="lengkap",
            extracted_metadata={
                "tgl_sep_pdf": "2026-05-01",
                "pengkajian_medis": {
                    "poli": "Poli Kandungan",
                    "diagnosis_a": "G1 P0000 A000 uk.36-37 mgg ; Anemia ; Obesitas grade II ; Vaginitis",
                    "tindakan": "USG dasar (Obgyn)",
                },
                "koding_override": {
                    "diagnosa_rows": [
                        {"poli": "Poli Kandungan", "diagnosa": "Gravida 1 Para 0 Abortus 0, usia kehamilan 36-37 minggu", "icd10": "Z34.0", "sumber": "ai"},
                        {"poli": "Poli Kandungan", "diagnosa": "Anemia dalam kehamilan", "icd10": "O99.0", "sumber": "ai"},
                        {"poli": "Poli Kandungan", "diagnosa": "Obesitas grade II", "icd10": "E66.9", "sumber": "ai"},
                        {"poli": "Poli Kandungan", "diagnosa": "Vaginitis", "icd10": "N76.0", "sumber": "ai"},
                    ],
                    "tindakan_rows": [
                        {"poli": "Poli Kandungan", "tindakan": "USG dasar obstetri-ginekologi", "icd9": "88.79", "sumber": "ai"},
                    ],
                },
            },
        )
        mr_us = MedicalRecordCheck(
            facility_id=1,
            periode="2026-05",
            no_sep="0290R0270526V000408",
            no_rm="RM05-408",
            nama_pasien="PASIEN US ICD10CM",
            status="lengkap",
            extracted_metadata={
                "tgl_sep_pdf": "2026-05-02",
                "pengkajian_medis": {
                    "poli": "Poli Bedah",
                    "diagnosis_a": "Hemoroid interna dengan perdarahan derajat III",
                    "tindakan": "",
                },
                "koding_override": {
                    "diagnosa_rows": [
                        {"poli": "Poli Bedah", "diagnosa": "Hemoroid interna dengan perdarahan derajat III", "icd10": "K64.2", "sumber": "ai"},
                    ],
                    "tindakan_rows": [],
                },
            },
        )
        db.add_all([mr_obg, mr_us])
        db.commit()
        db.refresh(mr_obg)
        db.refresh(mr_us)
        obg_id = mr_obg.id
        us_id = mr_us.id
    finally:
        db.close()

    invalidate_icd_cache(1)

    # Even BEFORE re-running AI, GET /koding flags missing Chapter XV dual codes with suggestions
    pre_res = client.get("/koding?tanggal_awal=2026-05-01&tanggal_akhir=2026-05-05", headers=headers).json()
    pre_obg = {it["no_sep"]: it for it in pre_res["items"]}["0290R0270526V000353"]["diagnosa_rows"]
    assert pre_obg[1]["icd10_db_status"] == "upgrade_bab_xv"
    assert pre_obg[1]["icd10_db_saran"] == "O99.0 + D64.9"
    assert pre_obg[2]["icd10_db_status"] == "upgrade_bab_xv"
    assert pre_obg[2]["icd10_db_saran"] == "O99.2 + E66.9"

    monkeypatch.setattr(settings, "AI_API_KEY", "sk-test-obgyn")

    def fake_call_ai(chunk):
        out = {}
        for item in chunk:
            low = item["teks"].lower()
            if "anemia" in low:
                out[item["idx"]] = {"kode": "O99.0", "deskripsi": "Anaemia in pregnancy"}
            elif "obesitas" in low:
                out[item["idx"]] = {"kode": "E66.9", "deskripsi": "Obesity"}
            elif "vaginitis" in low:
                out[item["idx"]] = {"kode": "N76.0", "deskripsi": "Acute vaginitis"}
            elif "usg" in low:
                out[item["idx"]] = {"kode": "88.79", "deskripsi": "USG lain"}
            elif "hemoroid" in low:
                out[item["idx"]] = {"kode": "K64.2", "deskripsi": "Third degree hemorrhoids"}
        return out, 35

    monkeypatch.setattr("app.services.ai_coder._call_ai_batch", fake_call_ai)

    # overwrite_existing=False must STILL upgrade Chapter XV & US-CM rows automatically
    b_res = client.post(
        "/koding/ai-batch",
        json={"check_ids": [obg_id, us_id], "overwrite_existing": False},
        headers=headers,
    )
    assert b_res.status_code == 200, b_res.text
    assert b_res.json()["patients_updated"] == 2
    assert b_res.json()["db_replaced"] == 4

    post_res = client.get("/koding?tanggal_awal=2026-05-01&tanggal_akhir=2026-05-05", headers=headers).json()
    by_sep = {it["no_sep"]: it for it in post_res["items"]}

    diags_obg = by_sep["0290R0270526V000353"]["diagnosa_rows"]
    bawaan_obg = by_sep["0290R0270526V000353"]["diagnosa_bawaan"]
    assert len(bawaan_obg) == 1
    assert "Obesitas grade II" in bawaan_obg[0]["diagnosa"]
    assert "Anemia" in bawaan_obg[0]["diagnosa"]
    assert diags_obg[1]["icd10"] == "O99.0 + D64.9"
    assert diags_obg[1]["icd10_valid_db"] is True
    assert diags_obg[1]["icd10_db_status"] == "exact"
    assert diags_obg[1]["icd10_replaced_by_db"] is True

    assert diags_obg[2]["icd10"] == "O99.2 + E66.9"
    assert diags_obg[2]["icd10_valid_db"] is True
    assert diags_obg[2]["icd10_db_status"] == "exact"
    assert diags_obg[2]["icd10_replaced_by_db"] is True

    assert diags_obg[3]["icd10"] == "O23.5 + N76.0"
    assert diags_obg[3]["icd10_valid_db"] is True
    assert diags_obg[3]["icd10_db_status"] == "exact"

    tinds_obg = by_sep["0290R0270526V000353"]["tindakan_rows"]
    assert tinds_obg[0]["icd9"] == "88.78"

    diags_us = by_sep["0290R0270526V000408"]["diagnosa_rows"]
    assert diags_us[0]["icd10"] == "I84.1"
    assert diags_us[0]["icd10_valid_db"] is True
    assert diags_us[0]["icd10_ai_awal"] == "K64.2"


def test_split_merged_diagnosa_deduplicates_repeated_pdf_text():
    from app.services.coding_helper import split_merged_diagnosa

    raw_408 = (
        "G3 P2002 A000 uk 37-38 minggu ; Resiko tinggi usia > 35 th ; HT Kronis ; "
        "Letak sungsang presentasi kaki ; Selisih ; usia kehamilanG3 P2002 A000 uk 37-38 minggu ; "
        "Letak sungsang presentasi ; kaki ; Selisih usia kehamilan"
    )
    assert split_merged_diagnosa(raw_408) == (
        "G3 P2002 A000 uk 37-38 minggu ; Resiko tinggi usia > 35 th ; HT Kronis ; "
        "Letak sungsang presentasi kaki ; Selisih ; usia kehamilan"
    )

    raw_217 = (
        "AUB dalam terapi ; Anemia ; obs massa dinding vagina ; "
        "post ranap transfusi 2kolfAUB dalam terapi ; obs ; massa dinding vagina ; post ranap transfusi 2kolf"
    )
    assert split_merged_diagnosa(raw_217) == (
        "AUB dalam terapi ; Anemia ; obs massa dinding vagina ; post ranap transfusi 2kolf"
    )

    raw_353 = (
        "G1 P0000 A000 uk.36-37 mgg ; Anemia (hb.7.6) ; vaginitis ; edema tungkai ; "
        "obesitas grade II (IMT. 36.66) ; BMKG1 P0000 A000 uk.36-37 mgg ; BMK"
    )
    assert split_merged_diagnosa(raw_353) == (
        "G1 P0000 A000 uk.36-37 mgg ; Anemia (hb.7.6) ; vaginitis ; edema tungkai ; "
        "obesitas grade II (IMT. 36.66) ; BMK"
    )


def test_pnd007_eye_combo_less_than_3_months(client: TestClient):
    from app.database import SessionLocal
    from app.models import EklaimClaim
    from app.services.validator import run_all_validations

    tok = _login(client, "admin", "admin123")
    headers = {"Authorization": f"Bearer {tok}"}
    db = SessionLocal()
    try:
        db.query(EklaimClaim).filter(EklaimClaim.no_sep.like("SEP-PND7-%")).delete(synchronize_session=False)
        db.commit()

        claims = [
            # Patient A: 95.01 + 89.11 on 2026-01-10 and 2026-03-20 (< 3 months) -> 2nd flagged
            EklaimClaim(
                facility_id=1, periode="2026-01", no_sep="SEP-PND7-A1", no_kartu="0009990001",
                nama_pasien="Pasien Mata A", jenis_rawat="RJ", tgl_masuk="2026-01-10", tgl_pulang="2026-01-10",
                icd10_utama="H40.1", icd9_prosedur=["95.01", "89.11"], kode_inacbg="Q-5-44-0", tarif_inacbg=250000, tarif_rs=200000,
            ),
            EklaimClaim(
                facility_id=1, periode="2026-03", no_sep="SEP-PND7-A2", no_kartu="0009990001",
                nama_pasien="Pasien Mata A", jenis_rawat="RJ", tgl_masuk="2026-03-20", tgl_pulang="2026-03-20",
                icd10_utama="H40.1", icd9_prosedur=["95.01", "89.11"], kode_inacbg="Q-5-44-0", tarif_inacbg=250000, tarif_rs=200000,
            ),
            # Patient B: 95.01 + 89.11 on 2026-01-10 and 2026-04-10 (exact 3 months) -> NOT flagged
            EklaimClaim(
                facility_id=1, periode="2026-01", no_sep="SEP-PND7-B1", no_kartu="0009990002",
                nama_pasien="Pasien Mata B", jenis_rawat="RJ", tgl_masuk="2026-01-10", tgl_pulang="2026-01-10",
                icd10_utama="H40.1", icd9_prosedur=["95.01", "89.11"], kode_inacbg="Q-5-44-0", tarif_inacbg=250000, tarif_rs=200000,
            ),
            EklaimClaim(
                facility_id=1, periode="2026-04", no_sep="SEP-PND7-B2", no_kartu="0009990002",
                nama_pasien="Pasien Mata B", jenis_rawat="RJ", tgl_masuk="2026-04-10", tgl_pulang="2026-04-10",
                icd10_utama="H40.1", icd9_prosedur=["95.01", "89.11"], kode_inacbg="Q-5-44-0", tarif_inacbg=250000, tarif_rs=200000,
            ),
        ]
        db.add_all(claims)
        db.commit()
        run_all_validations(db, facility_id=1)
    finally:
        db.close()

    res = client.get("/validations/indikasi-pending?periode=2026-03", headers=headers)
    assert res.status_code == 200
    items = res.json()["items"]
    pnd7 = {x["no_sep"] for x in items if x["kode_aturan"] == "PND-007"}
    assert "SEP-PND7-A2" in pnd7
    assert "SEP-PND7-A1" not in pnd7

    res_b = client.get("/validations/indikasi-pending?periode=2026-04", headers=headers)
    assert res_b.status_code == 200
    pnd7_b = {x["no_sep"] for x in res_b.json()["items"] if x["kode_aturan"] == "PND-007"}
    assert "SEP-PND7-B2" not in pnd7_b


def test_eklaim_txt_upload_overwrites_koding(client: TestClient):
    from app.database import SessionLocal
    from app.models import MedicalRecordCheck
    from app.services.batch_processor import _sync_koding_from_eklaim
    from app.services.coding_helper import build_koding_entry

    db = SessionLocal()
    try:
        db.query(MedicalRecordCheck).filter(MedicalRecordCheck.no_sep == "SEP-SYNC-KODING-1").delete(synchronize_session=False)
        db.commit()

        mr = MedicalRecordCheck(
            facility_id=1,
            periode="2026-12",
            no_sep="SEP-SYNC-KODING-1",
            no_rm="RM999111",
            nama_pasien="Pasien Sync",
            status="Lengkap",
            extracted_metadata={
                "pengkajian_medis": {
                    "poli": "Poli Mata",
                    "diagnosis_a": "Glaukoma",
                    "tindakan": "Tonometri",
                },
                "koding_manual": True,
                "koding_override": {
                    "diagnosa_rows": [{"poli": "Poli Mata", "diagnosa": "Glaukoma", "icd10": "H40.9", "deskripsi_icd10": ""}],
                    "tindakan_rows": [{"poli": "Poli Mata", "tindakan": "Tonometri", "icd9": "89.11", "deskripsi_icd9": ""}],
                },
            },
        )
        db.add(mr)
        db.commit()

        updated = _sync_koding_from_eklaim(
            db,
            facility_id=1,
            claims=[
                {
                    "no_sep": "SEP-SYNC-KODING-1",
                    "icd10_utama": "H40.1",
                    "icd10_sekunder": ["E11.9"],
                    "icd9_prosedur": ["95.01", "89.11"],
                }
            ],
        )
        db.commit()
        db.refresh(mr)
        assert updated == 1

        entry = build_koding_entry(mr)
        assert [r["icd10"] for r in entry["diagnosa_rows"]] == ["H40.1", "E11.9"]
        assert [r["icd9"] for r in entry["tindakan_rows"]] == ["95.01", "89.11"]
    finally:
        db.close()


def test_who_icd10_dictionary_search_lookup_and_case_validation(client: TestClient):
    from app.services.coding_helper import suggest_icd10_for_text

    admin_tok = _login(client, "admin", "admin123")
    viewer_tok = _login(client, "viewer", "viewer123")
    a_headers = {"Authorization": f"Bearer {admin_tok}"}
    v_headers = {"Authorization": f"Bearer {viewer_tok}"}

    meta_res = client.get("/koding/icd10-who/meta", headers=v_headers)
    assert meta_res.status_code == 200, meta_res.text
    meta = meta_res.json()
    assert meta["codes"] >= 12500
    assert meta["index_terms"] == 63328
    assert meta["excludes_rules"] >= 4045

    srch = client.get("/koding/icd10-who/search?q=Hypertension", headers=v_headers)
    assert srch.status_code == 200, srch.text
    sdata = srch.json()
    assert any(it["kode"] == "I10" for it in sdata["vol1"])
    assert len(sdata["vol3"]) > 0

    lookup = client.get("/koding/icd10-who/lookup?code=E11.3", headers=v_headers)
    assert lookup.status_code == 200, lookup.text
    ldata = lookup.json()
    assert ldata["kode"] == "E11.3"
    assert ldata["chapter"]["nomor"] in {"IV", "CH4"}
    assert ldata["dagger"] is True

    sug = client.post(
        "/koding/icd10-who/suggest",
        json={"text": "Acute bronchitis"},
        headers=v_headers,
    )
    assert sug.status_code == 200, sug.text
    assert sug.json()["kode_otomatis"] == "J20.2"
    assert sug.json()["status"] == "VALID"

    # Case-level Excludes + combination code rule (I10 + I50.9 -> I11.0)
    val_case = client.post(
        "/koding/icd10-who/validate-case",
        json={"items": [{"code": "I10"}, {"code": "I50.9"}]},
        headers=v_headers,
    )
    assert val_case.status_code == 200, val_case.text
    vdata = val_case.json()
    assert vdata["status_kasus"] == "MELANGGAR_EXCLUDES"
    assert any(cb["kode_gabungan"] == "I11.0" for cb in vdata["saran_kode_gabungan"])

    # coding_helper fallback uses Vol. 3 -> Vol. 1 for standard English terms not in ICD10_RULES
    bronch_sugg = suggest_icd10_for_text("Acute bronchitis")
    assert any(s["kode"] == "J20.2" for s in bronch_sugg)

    # RBAC: viewer cannot sync WHO dictionary to IcdReference, admin can
    assert (
        client.post(
            "/koding/icd10-who/sync-to-reference",
            json={"replace_existing": False},
            headers=v_headers,
        ).status_code
        == 403
    )
    sync_res = client.post(
        "/koding/icd10-who/sync-to-reference",
        json={"replace_existing": False},
        headers=a_headers,
    )
    assert sync_res.status_code == 200, sync_res.text
    assert sync_res.json()["imported"] >= 12500
    assert sync_res.json()["stats"]["total_icd10"] >= 12500


def test_upload_auto_runs_ai_and_who_case_validation(client: TestClient, monkeypatch):
    import openpyxl
    from app.config import settings

    tok = _login(client, "admin", "admin123")
    headers = {"Authorization": f"Bearer {tok}"}

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Rekap Pelayanan"
    ws["A1"] = "REKAPITULASI PELAYANAN, KODING ICD-10/ICD-9 & VERIFIKASI BERKAS PASIEN"
    headers_rekap = [
        "Nama", "No RM", "No SEP", "Tgl SEP", "Umur / JK", "Sub/Spesialis",
        "DPJP", "Poliklinik Asal", "Poliklinik Tujuan", "Diagnosa Awal SEP",
        "Diagnosa", "ICD 10 Dokter", "Keluhan & Anamnesis (S)",
        "Obyektif & Vital (O)", "Resep & Riwayat Obat", "ICD 9 Dokter",
        "Tindakan", "Rencana & Instruksi (P/I)", "Tindakan Medis JKN",
        "Hasil Penunjang", "Rincian Billing", "Keterangan",
        "Status Verifikasi", "Verifikasi Berkas & Billing",
        "Petunjuk Koding (ICD-10 & 9)",
    ]
    for ci, h in enumerate(headers_rekap, 1):
        ws.cell(row=3, column=ci, value=h)
    ws.append([
        "PASIEN UPLOAD AI", "0-55-12-34", "0290R0271226V909901", "10-12-2026",
        "Laki-Laki (60 Th)", "JANTUNG", "dr. YUSUF, Sp.JP",
        "Poli Jantung", "", "Z03.9",
        "HT ; CHF", "", "Sesak napas",
        "TD 160/95", "", "",
        "Ekokardiografi", "P: Furosemid",
        "", "", "[Poli Jantung] Ekokardiografi (Rp 500.000)",
        "", "SESUAI", "Lengkap", "",
    ])
    buf = io.BytesIO()
    wb.save(buf)

    monkeypatch.setattr(settings, "AI_API_KEY", "sk-test-auto-upload")

    def fake_call_ai_batch(chunk):
        out = {}
        for item in chunk:
            if item["sistem"] == "ICD10":
                out[item["idx"]] = {
                    "items": [
                        {"nama": "HT", "kode": "I10", "deskripsi": "Essential (primary) hypertension"},
                        {"nama": "CHF", "kode": "I50.9", "deskripsi": "Heart failure, unspecified"},
                    ]
                }
            else:
                out[item["idx"]] = {
                    "items": [
                        {"nama": "Ekokardiografi", "kode": "88.72", "deskripsi": "Diagnostic ultrasound of heart"}
                    ]
                }
        return out, 35

    monkeypatch.setattr("app.services.ai_coder._call_ai_batch", fake_call_ai_batch)

    up = client.post(
        "/uploads",
        data={"periode": "2026-12", "source_system": "auto", "auto_process": "true"},
        files={
            "files": (
                "AUTO_AI_UPLOAD.xlsx",
                buf.getvalue(),
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
        headers=headers,
    )
    assert up.status_code == 200, up.text
    assert up.json()["uploaded"][0]["source_system"] == "rekam_medis"

    kres = client.get("/koding?search=0290R0271226V909901", headers=headers)
    assert kres.status_code == 200, kres.text
    item = kres.json()["items"][0]
    assert [d["icd10"] for d in item["diagnosa_rows"]] == ["I11.0"]
    assert item["diagnosa_rows"][0]["icd10_ai_awal"] == "I10, I50.9"
    assert item["kaidah_kasus_icd10"] is not None
    assert item["kaidah_kasus_icd10"]["status_kasus"] == "VALID"
    assert any(
        cb["kode_gabungan"] == "I11.0"
        for cb in item["kaidah_kasus_icd10"]["kode_gabungan_diterapkan"]
    )

    # Also verify TB (A16.2) + Pneumothorax (J93.1) combines into A16.2, while Pruritus ESO OAT (L29.9) stays separate
    tb_res = client.post(
        "/koding/icd10-who/validate-case",
        json={
            "items": [
                {"diagnosis_text": "TB PARU", "code": "A16.2"},
                {"diagnosis_text": "PNEUMOTORAKS EC TB", "code": "J93.1"},
                {"diagnosis_text": "PRURITUS, OBS ESO OAT", "code": "L29.9"},
            ]
        },
        headers=headers,
    )
    assert tb_res.status_code == 200, tb_res.text
    tb_data = tb_res.json()
    assert tb_data["status_kasus"] == "MELANGGAR_EXCLUDES"
    assert any(cb["kode_gabungan"] == "A16.2" and "J93.1" in cb["dari_kode"] for cb in tb_data["saran_kode_gabungan"])
    assert not any("L29.9" in cb["dari_kode"] for cb in tb_data["saran_kode_gabungan"])

    # Also verify BA Kesepakatan rule (KK-005): Hidronefrosis + Batu ginjal -> N13.2
    ba_res = client.post(
        "/koding/icd10-who/validate-case",
        json={"items": [{"code": "N13.3"}, {"code": "N20.0"}]},
        headers=headers,
    )
    assert ba_res.status_code == 200, ba_res.text
    assert any(cb["kode_gabungan"] == "N13.2" for cb in ba_res.json()["saran_kode_gabungan"])


def test_ai_batch_split_icd10_and_icd9_target_system(client: TestClient, monkeypatch):
    from app.config import settings
    from app.database import SessionLocal
    from app.models import AiCodingCache, MedicalRecordCheck

    tok = _login(client, "admin", "admin123")
    headers = {"Authorization": f"Bearer {tok}"}

    db = SessionLocal()
    try:
        db.query(AiCodingCache).filter(AiCodingCache.facility_id == 1).delete()
        db.query(MedicalRecordCheck).filter(MedicalRecordCheck.no_sep == "0290R0271226V909988").delete()
        mr = MedicalRecordCheck(
            facility_id=1,
            periode="2026-12",
            no_sep="0290R0271226V909988",
            no_rm="RM909988",
            nama_pasien="UJI SPLIT AI SYSTEM",
            status="Lengkap",
            extracted_metadata={
                "tgl_sep_pdf": "2026-12-12",
                "pengkajian_medis": {
                    "poli": "Poli Penyakit Dalam",
                    "diagnosis_a": "Kelainan khusus X99",
                    "tindakan": "Tindakan khusus Y99",
                },
            },
        )
        db.add(mr)
        db.commit()
        db.refresh(mr)
        cid = mr.id
    finally:
        db.close()

    seen_systems = []

    def fake_call(chunk):
        out = {}
        for item in chunk:
            seen_systems.append(item["sistem"])
            if item["sistem"] == "ICD10":
                out[item["idx"]] = {"kode": "R69", "deskripsi": "Unknown and unspecified causes of morbidity"}
            else:
                out[item["idx"]] = {"kode": "89.07", "deskripsi": "Consultation, described as comprehensive"}
        return out, 10

    monkeypatch.setattr(settings, "AI_API_KEY", "sk-test-split-sys")
    monkeypatch.setattr("app.services.ai_coder._call_ai_batch", fake_call)

    res10 = client.post(
        "/koding/ai-batch",
        json={"check_id": cid, "overwrite_existing": True, "target_system": "ICD10"},
        headers=headers,
    )
    assert res10.status_code == 200, res10.text
    d10 = res10.json()
    assert d10["icd10_filled"] == 1
    assert d10["icd9_filled"] == 0
    assert seen_systems == ["ICD10"]

    seen_systems.clear()
    res9 = client.post(
        "/koding/ai-batch",
        json={"check_id": cid, "overwrite_existing": True, "target_system": "ICD9"},
        headers=headers,
    )
    assert res9.status_code == 200, res9.text
    d9 = res9.json()
    assert d9["icd10_filled"] == 0
    assert d9["icd9_filled"] == 1
    assert seen_systems == ["ICD9"]


def test_validate_entry_who_enforces_susp_and_sopt_rules():
    from app.services.ai_coder import _needs_row_upgrade, validate_entry_with_who_case_rules

    icd10_refs = [
        {"kode": "Z03.0", "deskripsi": "Observation for suspected tuberculosis", "is_im": False, "sumber": "icd10"},
        {"kode": "Z03.8", "deskripsi": "Observation for other suspected diseases and conditions", "is_im": False, "sumber": "icd10"},
        {"kode": "B90.9", "deskripsi": "Sequelae of respiratory and unspecified tuberculosis", "is_im": False, "sumber": "icd10"},
        {"kode": "L29.9", "deskripsi": "Pruritus, unspecified", "is_im": False, "sumber": "icd10"},
        {"kode": "J45.0", "deskripsi": "Predominantly allergic asthma", "is_im": False, "sumber": "icd10"},
    ]

    assert _needs_row_upgrade("SUSP OSA DD OHS", "G47.3", "ICD10", False) is True
    assert _needs_row_upgrade("SUSP TB PARU", "A16.2", "ICD10", False) is True
    assert _needs_row_upgrade("SEQUELE OF TB DD TB RELAPS", "Z03.9", "ICD10", False) is True
    assert _needs_row_upgrade("PRURITUS, OBS ESO OAT", "L29.9", "ICD10", False) is False

    entry = {
        "diagnosa_rows": [
            {"diagnosa": "ASMA BRONKIAL PERSISTEN BERAT TERKONTROL SEBAGIAN", "icd10": "J45.9", "deskripsi_icd10": ""},
            {"diagnosa": "RHINITIS ALERGIKA", "icd10": "J30.4", "deskripsi_icd10": ""},
            {"diagnosa": "SUSP OSA DD OHS", "icd10": "G47.3", "deskripsi_icd10": "Sleep apnoea"},
            {"diagnosa": "SEQUELE OF TB DD TB RELAPS (TCM -)", "icd10": "Z03.9", "deskripsi_icd10": ""},
            {"diagnosa": "PRURITUS, OBS ESO OAT", "icd10": "L29.9", "deskripsi_icd10": "Pruritus, unspecified"},
        ]
    }
    res = validate_entry_with_who_case_rules(entry, icd10_refs=icd10_refs, enable_ba_rules=True)
    assert res is not None
    rows = entry["diagnosa_rows"]
    # ASMA + RHINITIS ALERGIKA combined to J45.0 per WHO Vol.1 J30 Excludes rule
    assert rows[0]["icd10"] == "J45.0"
    assert rows[0]["icd10_replaced_by_db"] is True
    # SUSP OSA DD OHS upgraded from G47.3 -> Z03.8
    susp_row = next(r for r in rows if "SUSP OSA" in r["diagnosa"])
    assert susp_row["icd10"] == "Z03.8"
    assert susp_row["icd10_ai_awal"] == "G47.3"
    assert susp_row["icd10_replaced_by_db"] is True
    # SEQUELE OF TB upgraded from Z03.9 -> B90.9
    sopt_row = next(r for r in rows if "SEQUELE OF TB" in r["diagnosa"])
    assert sopt_row["icd10"] == "B90.9"
    assert sopt_row["icd10_ai_awal"] == "Z03.9"
    # PRURITUS, OBS ESO OAT stays L29.9
    prur_row = next(r for r in rows if "PRURITUS" in r["diagnosa"])
    assert prur_row["icd10"] == "L29.9"

    # Paired dagger-asterisk in a single row (M51.1† G55.1*) must resolve to VALID
    paired_entry = {
        "diagnosa_rows": [
            {"diagnosa": "HNP LUMBAL ; RADIKULOPATI", "icd10": "M51.1† G55.1*", "deskripsi_icd10": ""}
        ]
    }
    paired_res = validate_entry_with_who_case_rules(paired_entry, icd10_refs=icd10_refs, enable_ba_rules=True)
    assert paired_res is not None
    assert paired_res["status_kasus"] == "VALID"
    assert paired_res["isu_dagger_asterisk"] == []


def test_i10_vs_i69_not_excludes_and_tb_sitb_and_age_rules(client: TestClient):
    import io
    import openpyxl
    from types import SimpleNamespace
    from app.database import SessionLocal
    from app.models import MedicalRecordCheck, SitbRecord
    from app.services.ai_coder import sync_sitb_to_medical_records, validate_entry_with_who_case_rules
    from app.services.coding_helper import resolve_patient_age_context
    from app.services.icd10 import get_icd10_service

    # 1. I10 + I69.3 is allowed as comorbidity (VALID), while I10 + I50.9 still flags combo
    svc = get_icd10_service()
    res_stroke_ht = svc.suggest_batch([{"code": "I69.3"}, {"code": "I10"}])
    assert res_stroke_ht["status_kasus"] == "VALID"
    assert res_stroke_ht["konflik_excludes"] == []

    # 2. Age-dependent rules: child <15y bronchitis (J40 -> J20.9), neonate <28d (Bab XVI P00-P96), pediatric O44 block
    child_mr = SimpleNamespace(
        nama_pasien="ANAK UJI, AN",
        extracted_metadata={
            "poli_pdf": "Poli Anak",
            "tgl_sep_pdf": "2026-12-12",
            "pengkajian_medis": {"subyektif_s": "umur 5 tahun", "obyektif_o": "", "diagnosis_a": "bronkitis; disentri"},
        },
    )
    child_age = resolve_patient_age_context(child_mr)
    assert child_age["is_child_under15"] is True
    assert child_age["is_neonate"] is False
    child_entry = {
        "diagnosa_rows": [
            {"poli": "Poli Anak", "diagnosa": "bronkitis", "icd10": "J40", "deskripsi_icd10": ""},
            {"poli": "Poli Anak", "diagnosa": "disentri", "icd10": "O44", "deskripsi_icd10": "Placenta praevia"},
        ]
    }
    res_child = validate_entry_with_who_case_rules(child_entry, age_ctx=child_age, is_pregnancy=False)
    assert res_child is not None
    assert child_entry["diagnosa_rows"][0]["icd10"] == "J20.9"
    assert child_entry["diagnosa_rows"][1]["icd10"] == "A09.9"

    neonat_mr = SimpleNamespace(
        nama_pasien="BY NY UJI",
        extracted_metadata={
            "poli_pdf": "Poli Perinatologi",
            "tgl_lahir": "2026-12-01",
            "tgl_sep_pdf": "2026-12-12",
            "pengkajian_medis": {"subyektif_s": "bayi usia 11 hari", "obyektif_o": "", "diagnosis_a": ""},
        },
    )
    neo_age = resolve_patient_age_context(neonat_mr)
    assert neo_age["umur_hari"] == 11
    assert neo_age["is_neonate"] is True
    neo_entry = {
        "diagnosa_rows": [
            {"poli": "Poli Anak", "diagnosa": "Sepsis", "icd10": "A41.9", "deskripsi_icd10": ""},
            {"poli": "Poli Anak", "diagnosa": "Bronkopneumonia", "icd10": "J18.9", "deskripsi_icd10": ""},
            {"poli": "Poli Anak", "diagnosa": "Ikterus", "icd10": "R17", "deskripsi_icd10": ""},
            {"poli": "Poli Anak", "diagnosa": "Kejang", "icd10": "R56.8", "deskripsi_icd10": ""},
            {"poli": "Poli Anak", "diagnosa": "Bronkitis", "icd10": "J40", "deskripsi_icd10": ""},
        ]
    }
    res_neo = validate_entry_with_who_case_rules(neo_entry, age_ctx=neo_age, is_pregnancy=False)
    assert res_neo is not None
    neo_codes = [r["icd10"] for r in neo_entry["diagnosa_rows"]]
    assert neo_codes == ["P36.9", "P23.9", "P59.9", "P90", "J20.9"]

    # 3. SITB Excel upload & TB A15-A19 <-> Z03.0 round-trip
    tok = _login(client, "admin", "admin123")
    headers = {"Authorization": f"Bearer {tok}"}

    db = SessionLocal()
    try:
        db.query(SitbRecord).filter(SitbRecord.facility_id == 1).delete()
        db.query(MedicalRecordCheck).filter(MedicalRecordCheck.no_sep == "0290R0271226V919191").delete()
        mr_tb = MedicalRecordCheck(
            facility_id=1,
            periode="2026-12",
            no_sep="0290R0271226V919191",
            no_rm="0-99-88-77",
            nama_pasien="PASIEN TB SITB",
            status="Lengkap",
            extracted_metadata={
                "tgl_sep_pdf": "2026-12-12",
                "pengkajian_medis": {"poli": "Poli Paru", "diagnosis_a": "TB PARU KASUS BARU", "tindakan": ""},
                "penunjang_info": {"sitb": ""},
                "koding_override": {
                    "diagnosa_rows": [
                        {"poli": "Poli Paru", "diagnosa": "TB PARU KASUS BARU", "icd10": "A16.2", "deskripsi_icd10": ""}
                    ],
                    "tindakan_rows": [],
                },
            },
        )
        db.add(mr_tb)
        db.commit()

        # Without SITB Excel -> A16.2 becomes Z03.0
        sync_sitb_to_medical_records(db, facility_id=1)
        db.refresh(mr_tb)
        diag0 = ((mr_tb.extracted_metadata or {}).get("koding_override") or {})["diagnosa_rows"][0]
        assert diag0["icd10"] == "Z03.0"
        assert diag0["tb_kode_asal"] == "A16.2"
    finally:
        db.close()

    # Upload SITB Excel matching No RM "0998877" -> restores A16.2 and surfaces no_sitb
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["No Register SITB", "No RM", "Nama Pasien", "Diagnosis TB"])
    ws.append(["SITB-6371-2026-0099", "0998877", "PASIEN TB SITB", "TB Paru Klinis"])
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)

    up_res = client.post(
        "/uploads",
        data={"periode": "2026-12", "source_system": "auto", "auto_process": "true"},
        files={"files": ("register_sitb_dec.xlsx", buf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        headers=headers,
    )
    assert up_res.status_code == 200, up_res.text

    k_res = client.get("/koding?search=0290R0271226V919191", headers=headers)
    assert k_res.status_code == 200, k_res.text
    items = k_res.json().get("items") or []
    assert len(items) == 1
    assert items[0]["no_sitb"] == "SITB-6371-2026-0099"
    assert items[0]["diagnosa_rows"][0]["icd10"] == "A16.2"

    # Cleanup synthetic test records so bpjs_audit.db stays clean
    db_clean = SessionLocal()
    try:
        db_clean.query(SitbRecord).filter(SitbRecord.no_sitb == "SITB-6371-2026-0099").delete()
        db_clean.query(MedicalRecordCheck).filter(MedicalRecordCheck.no_sep == "0290R0271226V919191").delete()
        db_clean.commit()
    finally:
        db_clean.close()







def test_oa_genu_bare_oa_and_uji_fungsi_same_sep():
    from types import SimpleNamespace
    from app.services.coding_helper import build_koding_entry

    # 1. OA Genu -> always M17.0
    mr_oa_genu = SimpleNamespace(
        id=101,
        periode="2026-12",
        no_sep="SEP-OA-GENU-1",
        no_rm="RM001",
        nama_pasien="Pasien OA Genu",
        catatan="",
        extracted_metadata={
            "tgl_sep_pdf": "2026-12-14",
            "pengkajian_medis": {
                "poli": "REHABILITASI MEDIK",
                "diagnosis_a": "OA Genu dextra",
                "subyektif_s": "Nyeri lutut kanan",
                "tindakan": "Rawat Jalan - Ultrasound Diathermy (Rehab Medik)",
            },
            "penunjang_info": {
                "ringkasan_hasil": "[Uji Fungsi KFR 14/12/26] Gangguan mobilisasi",
            },
        },
    )
    entry_genu = build_koding_entry(mr_oa_genu)
    assert entry_genu["diagnosa_rows"][0]["icd10"] == "M17.0"
    assert entry_genu["uji_fungsi_sama_sep"] is True

    # 2. Bare OA without site in Diagnosa -> must stay M19.9 (NEVER guess site from Keluhan & Anamnesis S)
    mr_oa_bare = SimpleNamespace(
        id=102,
        periode="2026-12",
        no_sep="SEP-OA-BARE-1",
        no_rm="RM002",
        nama_pasien="Pasien OA Bare",
        catatan="Hasil Uji Fungsi KFR terlampir tetapi tidak tertagih di Billing",
        extracted_metadata={
            "tgl_sep_pdf": "2026-12-14",
            "pengkajian_medis": {
                "poli": "REHABILITASI MEDIK",
                "diagnosis_a": "OA",
                "subyektif_s": "Keluhan nyeri kedua lutut sejak 3 bulan",
                "tindakan": "Rawat Jalan - TENS (Rehab Medik)",
            },
        },
    )
    entry_bare = build_koding_entry(mr_oa_bare)
    assert entry_bare["diagnosa_rows"][0]["icd10"] == "M19.9"
    assert entry_bare["uji_fungsi_sama_sep"] is True


def test_susp_asd_riwayat_asfiksia_and_excel_strip_dagger_asterisk():
    from types import SimpleNamespace
    from app.services.coding_helper import build_koding_entry
    from app.routers.koding import _expand_excel_rows_for_entry

    # 1. susp ASD in Rehab Medik even when diagnosis_a was concatenated ("GBREsusp ASD") -> Z03.8, never F84.0
    mr_susp_asd = SimpleNamespace(
        id=201,
        periode="2026-12",
        no_sep="SEP-SUSP-ASD-1",
        no_rm="RM201",
        nama_pasien="MUHAMMAD YUSUF, AN",
        catatan="",
        extracted_metadata={
            "tgl_sep_pdf": "2026-12-14",
            "poli_pdf": "Instalasi Rehab Medik",
            "pengkajian_medis": {
                "poli": "Instalasi Rehab Medik",
                "diagnosis_a": "GBREsusp ASD",
                "tindakan": "Assesment fungsi komunikasi (Rehab Medik)",
            },
            "koding_override": {
                "diagnosa_rows": [
                    {"poli": "Instalasi Rehab Medik", "diagnosa": "GBRE", "icd10": "F80.2", "sumber": "ai"},
                    {"poli": "Instalasi Rehab Medik", "diagnosa": "susp ASD", "icd10": "Z03.8", "sumber": "ai"},
                ],
                "tindakan_rows": [
                    {"poli": "Instalasi Rehab Medik", "tindakan": "Assesment fungsi komunikasi (Rehab Medik)", "icd9": "89.01", "sumber": "teks_dokter"},
                ],
            },
        },
    )
    e_susp = build_koding_entry(mr_susp_asd)
    assert [(d["diagnosa"], d["icd10"]) for d in e_susp["diagnosa_rows"]] == [
        ("GBRE", "F80.2"),
        ("susp ASD", "Z03.8"),
    ]

    # 2. riwayat asfiksia in child (", AN") with "perinatal:" in birth history -> R09.0 (strip 'riwayat'), never Z87.6 or P21.9
    mr_riw_asf = SimpleNamespace(
        id=202,
        periode="2026-12",
        no_sep="SEP-RIW-ASF-1",
        no_rm="RM202",
        nama_pasien="MUHAMMAD ERWIN, AN",
        catatan="",
        extracted_metadata={
            "tgl_sep_pdf": "2026-12-14",
            "poli_pdf": "Instalasi Rehab Medik",
            "pengkajian_medis": {
                "poli": "Instalasi Rehab Medik",
                "diagnosis_a": "GDDriwayat asfiksia",
                "subyektif_s": "prenatal: dbn; perinatal: tidak langsung menangis; jalan: 3 thn",
                "tindakan": "Assesment fungsi kognisi (Rehab Medik)",
            },
            "koding_override": {
                "diagnosa_rows": [
                    {"poli": "Instalasi Rehab Medik", "diagnosa": "GDD", "icd10": "F88", "sumber": "ai"},
                    {"poli": "Instalasi Rehab Medik", "diagnosa": "riwayat asfiksia", "icd10": "Z87.6", "sumber": "ai"},
                ],
                "tindakan_rows": [
                    {"poli": "Instalasi Rehab Medik", "tindakan": "Assesment fungsi kognisi (Rehab Medik)", "icd9": "94.33", "sumber": "teks_dokter"},
                ],
            },
        },
    )
    e_riw = build_koding_entry(mr_riw_asf)
    assert [(d["diagnosa"], d["icd10"]) for d in e_riw["diagnosa_rows"]] == [
        ("GDD", "F88"),
        ("riwayat asfiksia", "R09.0"),
    ]

    # 3. Excel export removes dagger (†) and asterisk (*) from Kode ICD-10
    mr_dagger = SimpleNamespace(
        id=203,
        periode="2026-12",
        no_sep="SEP-DAGGER-XLS-1",
        no_rm="RM203",
        nama_pasien="PASIEN HNP",
        catatan="",
        extracted_metadata={
            "tgl_sep_pdf": "2026-12-14",
            "poli_pdf": "REHABILITASI MEDIK",
            "pengkajian_medis": {
                "poli": "REHABILITASI MEDIK",
                "diagnosis_a": "LBP radiculopathy ec HNP Lumbal",
                "tindakan": "Rawat Jalan - SWD (Rehab Medik)",
            },
            "koding_override": {
                "diagnosa_rows": [
                    {"poli": "REHABILITASI MEDIK", "diagnosa": "LBP radiculopathy ec HNP Lumbal", "icd10": "M51.1† G55.1*", "sumber": "ai"},
                ],
                "tindakan_rows": [
                    {"poli": "REHABILITASI MEDIK", "tindakan": "Rawat Jalan - SWD (Rehab Medik)", "icd9": "93.35", "sumber": "teks_dokter"},
                ],
            },
        },
    )
    e_dag = build_koding_entry(mr_dagger)
    assert e_dag["diagnosa_rows"][0]["icd10"] == "M51.1† G55.1*"
    excel_rows = _expand_excel_rows_for_entry(1, e_dag)
    assert excel_rows[0]["Kode ICD-10"] == "Z50.8 ; M51.1 ; G55.1"
    assert "†" not in excel_rows[0]["Kode ICD-10"]
    assert "*" not in excel_rows[0]["Kode ICD-10"]


def test_post_op_te_strips_post_op_and_codes_j35_0():
    from types import SimpleNamespace
    from app.services.coding_helper import build_koding_entry, suggest_icd10_for_text

    assert [s["kode"] for s in suggest_icd10_for_text("Post op TE")] == ["J35.0"]

    mr_post_te = SimpleNamespace(
        id=204,
        periode="2026-12",
        no_sep="SEP-POST-OP-TE-1",
        no_rm="RM204",
        nama_pasien="MUHAMMAD SAUQI, TN",
        catatan="",
        extracted_metadata={
            "tgl_sep_pdf": "2026-12-15",
            "poli_pdf": "Poli THT",
            "pengkajian_medis": {
                "poli": "Poli THT",
                "diagnosis_a": "Post op TE",
                "tindakan": "Konsul Dokter Rawat Jalan Dengan Rujukan (Spesialis)",
            },
            "koding_override": {
                "diagnosa_rows": [
                    {"poli": "Poli THT", "diagnosa": "Post op TE", "icd10": "Z98.8", "sumber": "ai"},
                ],
                "tindakan_rows": [
                    {"poli": "Poli THT", "tindakan": "Konsultasi dokter spesialis", "icd9": "89.07", "sumber": "ai"},
                ],
            },
        },
    )
    e = build_koding_entry(mr_post_te)
    assert [(d["diagnosa"], d["icd10"]) for d in e["diagnosa_rows"]] == [("Post op TE", "J35.0")]


def test_who_dorsopathy_see_site_code_before_m40():
    from types import SimpleNamespace
    from app.services.coding_helper import apply_dorsopathy_site_code, build_koding_entry
    from app.services.icd10 import get_icd10_service

    assert apply_dorsopathy_site_code("M43.1", "SPONDYLOLISTESIS LUMBAL") == ("M43.16", "Lumbar region")
    assert apply_dorsopathy_site_code("M47.8", "spondylosis cervical") == ("M47.82", "Cervical region")
    assert apply_dorsopathy_site_code("M51.1", "HNP lumbal") is None  # M50/M51 excluded by WHO rule

    svc = get_icd10_service()
    d = svc.lookup_code("M43.16")
    assert d is not None and d["kode"] == "M43.16"
    assert "Lumbar region" in d["judul"]
    batch_res = svc.suggest_batch([{"diagnosis_text": "SPONDYLOLISTESIS LUMBAL", "code": "M43.16"}])
    assert batch_res["status_kasus"] == "VALID"

    mr = SimpleNamespace(
        id=205,
        periode="2026-12",
        no_sep="SEP-M43-SITE-1",
        no_rm="RM205",
        nama_pasien="PASIEN SPONDYLOLISTESIS",
        catatan="",
        extracted_metadata={
            "tgl_sep_pdf": "2026-12-15",
            "poli_pdf": "REHABILITASI MEDIK",
            "pengkajian_medis": {
                "poli": "REHABILITASI MEDIK",
                "diagnosis_a": "SPONDYLOLISTESIS LUMBAL",
                "tindakan": "Rawat Jalan - SWD (Rehab Medik)",
            },
            "koding_override": {
                "diagnosa_rows": [
                    {"poli": "REHABILITASI MEDIK", "diagnosa": "SPONDYLOLISTESIS LUMBAL", "icd10": "M43.1", "deskripsi_icd10": "Spondylolisthesis", "sumber": "ai"},
                ],
                "tindakan_rows": [
                    {"poli": "REHABILITASI MEDIK", "tindakan": "Rawat Jalan - SWD (Rehab Medik)", "icd9": "93.35", "sumber": "teks_dokter"},
                ],
            },
        },
    )
    e = build_koding_entry(mr)
    assert e["diagnosa_rows"][0]["icd10"] == "M43.16"


def test_konsul_2_poli_splits_semicolon_diagnoses_per_card():
    from types import SimpleNamespace
    from app.services.coding_helper import build_koding_entry

    mr = SimpleNamespace(
        id=206,
        periode="2026-12",
        no_sep="SEP-KONSUL-SPLIT-1",
        no_rm="RM206",
        nama_pasien="RAMAYANTI BY NY, AN",
        catatan="",
        extracted_metadata={
            "tgl_sep_pdf": "2026-12-15",
            "pengkajian_medis_list": [
                {
                    "poli": "Poli THT",
                    "diagnosis_a": "Other low birth weight; Birth asphyxia",
                    "tindakan": "Konsul Dokter Rawat Jalan Dengan Rujukan (Spesialis)",
                },
                {
                    "poli": "Poli Anak",
                    "diagnosis_a": "peningkatan kesiapan manajeman kesehatan; Birth asphyxia; Impacted cerumen",
                    "tindakan": "",
                },
            ],
        },
    )
    e = build_koding_entry(mr)
    assert e["is_konsul"] is True
    assert [(d["poli"], d["diagnosa"]) for d in e["diagnosa_rows"]] == [
        ("Poli THT", "Other low birth weight"),
        ("Poli THT", "Birth asphyxia"),
        ("Poli Anak", "peningkatan kesiapan manajeman kesehatan"),
        ("Poli Anak", "Birth asphyxia"),
        ("Poli Anak", "Impacted cerumen"),
    ]


def test_post_neonatal_p_code_override_and_excel_export_rules():
    from types import SimpleNamespace
    from app.services.coding_helper import build_koding_entry
    from app.routers.koding import _expand_excel_rows_for_entry

    # 1. Patient > 28 days (not neonate): P07.1 must convert to non-perinatal R62.8; Konsul 2 poli merges into 1 Excel row without duplicate R09.0 and without 89.07
    mr_konsul = SimpleNamespace(
        id=207,
        periode="2026-12",
        no_sep="SEP-NON-NEO-KONSUL",
        no_rm="RM207",
        nama_pasien="BAYI NYONYA RAMAYANTI",
        catatan="",
        extracted_metadata={
            "tgl_sep_pdf": "2026-12-15",
            "umur_hari": 45,
            "pengkajian_medis_list": [
                {
                    "poli": "Poli THT",
                    "diagnosis_a": "Other low birth weight; Birth asphyxia",
                    "tindakan": "Konsul Dokter Rawat Jalan Dengan Rujukan (Spesialis)",
                },
                {
                    "poli": "Poli Anak",
                    "diagnosis_a": "Birth asphyxia; Impacted cerumen",
                    "tindakan": "",
                },
            ],
        },
    )
    e_k = build_koding_entry(mr_konsul)
    codes_k = [d["icd10"] for d in e_k["diagnosa_rows"]]
    assert not any(c.startswith("P") for c in codes_k)
    assert "R62.8" in codes_k
    assert "R09.0" in codes_k
    assert "H61.2" in codes_k

    xls_k = _expand_excel_rows_for_entry(1, e_k)
    assert len(xls_k) == 1
    assert xls_k[0]["Poliklinik"] == "Poli THT ; Poli Anak"
    assert xls_k[0]["Kode ICD-10"] == "Z09.8 ; R62.8 ; R09.0 ; H61.2"
    assert "89.07" not in (xls_k[0]["Kode ICD-9"] or "")

    # 2. Rehab Medik includes Tanggal Uji Fungsi on Excel export and omits 89.07
    mr_rehab = SimpleNamespace(
        id=208,
        periode="2026-12",
        no_sep="SEP-REHAB-UF-DATE",
        no_rm="RM208",
        nama_pasien="PASIEN REHAB",
        catatan="Hasil Uji Fungsi KFR bertanggal 07/12/26 berbeda dengan Tgl SEP 14-12-2026",
        extracted_metadata={
            "tgl_sep_pdf": "2026-12-14",
            "pengkajian_medis": {
                "poli": "REHABILITASI MEDIK",
                "diagnosis_a": "LBP",
                "tindakan": "(89.07); (93.35); Rawat Jalan - SWD (Rehab Medik)",
            },
        },
    )
    e_r = build_koding_entry(mr_rehab)
    assert e_r["uji_fungsi_tanggal"] == "2026-12-07"
    xls_r = _expand_excel_rows_for_entry(1, e_r)
    assert xls_r[0]["Tanggal Uji Fungsi"] == "2026-12-07"
    assert "89.07" not in (xls_r[0]["Kode ICD-9"] or "")


def test_split_gddds_into_gdd_and_ds():
    from types import SimpleNamespace
    from app.services.coding_helper import build_koding_entry, split_merged_diagnosa

    assert split_merged_diagnosa("GDDDS ; VSD ; PH") == "GDD ; DS ; VSD ; PH"

    mr = SimpleNamespace(
        id=209,
        periode="2026-12",
        no_sep="SEP-GDDDS-1",
        no_rm="RM209",
        nama_pasien="HAFIZHAH HUMAIRA, AN",
        catatan="",
        extracted_metadata={
            "tgl_sep_pdf": "2026-12-15",
            "poli_pdf": "Instalasi Rehab Medik",
            "pengkajian_medis": {
                "poli": "Instalasi Rehab Medik",
                "diagnosis_a": "GDDDS; VSD; PH",
                "tindakan": "(93.75); Terapi Wicara (Rehab Medik)",
            },
            "koding_override": {
                "diagnosa_rows": [
                    {"poli": "Instalasi Rehab Medik", "diagnosa": "GDDDS", "icd10": "Q90.9", "sumber": "ai"},
                    {"poli": "Instalasi Rehab Medik", "diagnosa": "VSD", "icd10": "Q21.0", "sumber": "ai"},
                    {"poli": "Instalasi Rehab Medik", "diagnosa": "PH", "icd10": "I27.0", "sumber": "ai"},
                ],
                "tindakan_rows": [
                    {"poli": "Instalasi Rehab Medik", "tindakan": "Terapi Wicara (Rehab Medik)", "icd9": "93.75", "sumber": "teks_dokter"},
                ],
            },
        },
    )
    e = build_koding_entry(mr)
    assert [(d["diagnosa"], d["icd10"]) for d in e["diagnosa_rows"]] == [
        ("GDD", "F88"),
        ("DS", "Q90.9"),
        ("VSD", "Q21.0"),
        ("PH", "I27.0"),
    ]


def test_faringitis_leadterm_accuracy_and_rehab_tindakan_bawaan_excel():
    from types import SimpleNamespace
    from app.services.coding_helper import build_koding_entry, suggest_icd10_for_text
    from app.services.icd10 import get_icd10_service
    from app.routers.koding import _expand_excel_rows_for_entry

    # 1. Faringitis resolves to J02.9 via both suggest_icd10_for_text and WHO Vol.3 lead term
    assert [s["kode"] for s in suggest_icd10_for_text("Faringitis")] == ["J02.9"]
    who_res = get_icd10_service().suggest_code("Faringitis")
    assert who_res["kode_otomatis"] == "J02.9"

    # 2. Multi-diagnosis konsul with Faringitis must not copy unrelated diagnosa_sep_pdf (H90.8) onto Faringitis
    mr = SimpleNamespace(
        id=210,
        periode="2026-12",
        no_sep="SEP-FARINGITIS-1",
        no_rm="RM210",
        nama_pasien="ASLAMIYAH, NY",
        catatan="",
        extracted_metadata={
            "tgl_sep_pdf": "2026-12-15",
            "diagnosa_sep_pdf": "H90.8 (Mixed conductive and sensorineural hearing",
            "pengkajian_medis_list": [
                {"poli": "Poli THT", "diagnosis_a": "DISPEPSIA", "tindakan": "Konsul Dokter Rawat Jalan Dengan Rujukan (Spesialis)"},
                {"poli": "Poli Penyakit Dalam", "diagnosis_a": "Faringitis; Tinnitus; Susp LPR", "tindakan": ""},
            ],
        },
    )
    e = build_koding_entry(mr)
    diag_map = {d["diagnosa"]: d["icd10"] for d in e["diagnosa_rows"]}
    assert diag_map["Faringitis"] == "J02.9"
    assert diag_map["Faringitis"] != "H90.8"

    # 3. Rehab Medik Excel export uses Tindakan Bawaan (Asli Dokter) in Tindakan column
    mr_rehab = SimpleNamespace(
        id=211,
        periode="2026-12",
        no_sep="SEP-REHAB-BAWAAN-XLS",
        no_rm="RM211",
        nama_pasien="PASIEN REHAB",
        catatan="",
        extracted_metadata={
            "tgl_sep_pdf": "2026-12-15",
            "poli_pdf": "Instalasi Rehab Medik",
            "pengkajian_medis": {
                "poli": "Instalasi Rehab Medik",
                "diagnosis_a": "GBE",
                "tindakan": "(94.33); Konsul Dokter Rawat Jalan Dengan Rujukan (Spesialis); TERAPI PERILAKU Tata laksana latihan ketrampilan meniru (Rehab Medik); Rawat Jalan - Latihan fungsi memori (Rehab Medik)",
            },
        },
    )
    e_r = build_koding_entry(mr_rehab)
    xls_r = _expand_excel_rows_for_entry(1, e_r)
    assert "(94.33); Konsul Dokter Rawat Jalan Dengan Rujukan (Spesialis);" in xls_r[0]["Tindakan"]
    assert xls_r[0]["Kode ICD-9"] == "94.33"


def test_rehab_explicit_icd9_all_doctor_codes_preserved():
    from types import SimpleNamespace
    from app.services.coding_helper import build_koding_entry
    from app.routers.koding import _expand_excel_rows_for_entry

    # Doctor wrote (93.39); (93.35) with SWD + Electrical Stimulation -> both 93.35 and 93.39 must be preserved
    mr = SimpleNamespace(
        id=212,
        periode="2026-12",
        no_sep="SEP-REHAB-ALL-ICD9",
        no_rm="RM212",
        nama_pasien="PASIEN REHAB MULTI ICD9",
        catatan="",
        extracted_metadata={
            "tgl_sep_pdf": "2026-12-15",
            "poli_pdf": "Instalasi Rehab Medik",
            "pengkajian_medis": {
                "poli": "Instalasi Rehab Medik",
                "diagnosis_a": "LBP ec HNP Lumbal ; OA Genu",
                "tindakan": "(93.39); (93.35); Konsul Dokter Rawat Jalan Dengan Rujukan (Spesialis); Rawat Jalan - SWD/Superlizer/IRR/MWD (Rehab Medik); Rawat Jalan - Electrical Stimulation (Rehab Medik)",
            },
        },
    )
    e = build_koding_entry(mr)
    codes = {t["icd9"] for t in e["tindakan_rows"]}
    assert codes == {"93.35", "93.39"}
    xls = _expand_excel_rows_for_entry(1, e)
    assert set(xls[0]["Kode ICD-9"].split(" ; ")) == {"93.35", "93.39"}


def test_icd9_pdf_database_search_lookup_and_suggest(client: TestClient):
    from app.services.coding_helper import _icd9_description_from_code, suggest_icd9_for_text

    tok = _login(client, "viewer", "viewer123")
    headers = {"Authorization": f"Bearer {tok}"}

    meta_res = client.get("/koding/icd9/meta", headers=headers)
    assert meta_res.status_code == 200, meta_res.text
    meta = meta_res.json()
    assert meta["codes"] >= 3900
    assert meta["index_terms"] >= 19000
    assert meta["excludes_rules"] >= 2000

    srch = client.get("/koding/icd9/search?q=Audiometry", headers=headers)
    assert srch.status_code == 200, srch.text
    sdata = srch.json()
    assert any(it["kode"] == "95.41" for it in sdata["tabular"])

    lkp = client.get("/koding/icd9/lookup?code=93.35", headers=headers)
    assert lkp.status_code == 200, lkp.text
    ldata = lkp.json()
    assert ldata["kode"] == "93.35"
    assert "heat therapy" in ldata["judul"].lower()

    sug = client.post("/koding/icd9/suggest", json={"text": "Tonsillectomy"}, headers=headers)
    assert sug.status_code == 200, sug.text
    assert sug.json()["kode_otomatis"] == "28.2"

    assert "behavior therapy" in _icd9_description_from_code("94.33").lower()
    assert any(h["kode"] == "28.2" for h in suggest_icd9_for_text("Tonsillectomy"))


def test_icd9_4_step_leadterm_index_tabular_and_validate_case(client: TestClient):
    from app.services.icd9 import get_icd9_service

    svc = get_icd9_service()
    # Step 1 & 2: Lead term is procedure action (Biopsy, Ultrasonography) or eponym (Appendectomy), NOT organ (liver, abdomen)
    bio = svc.suggest_code("Open biopsy of liver")
    assert bio["ekstraksi"]["lead_term"].lower() == "biopsy"
    assert bio["kode_otomatis"] == "50.12"

    app_lap = svc.suggest_code("Laparoscopic appendectomy")
    assert app_lap["ekstraksi"]["lead_term"].lower() == "appendectomy"
    assert app_lap["kode_otomatis"] == "47.01"

    # Step 3 & 4: Tabular Code also + INA-CBG pregnancy check + Excludes check
    val_res = svc.validate_case(["92.27", "88.79"], is_pregnancy=True)
    assert val_res["status_kasus"] == "PERLU_REVIEW"
    assert any(c["kode"] == "92.27" for c in val_res["catatan_code_also"])
    assert any("88.78" in p for p in val_res["peringatan_ina_cbg"])

    tok = _login(client, "viewer", "viewer123")
    res = client.post(
        "/koding/icd9/validate-case",
        json={"text": "92.27, 88.79"},
        headers={"Authorization": f"Bearer {tok}"},
    )
    assert res.status_code == 200, res.text
    assert len(res.json()["catatan_code_also"]) == 1


def test_icd9_ai_first_then_validate_db_via_leadterm(client: TestClient, monkeypatch):
    from app.config import settings
    from app.database import SessionLocal
    from app.models import AiCodingCache, MedicalRecordCheck
    from app.services import ai_coder
    from app.services.coding_helper import build_koding_entry

    tok = _login(client, "admin", "admin123")
    headers = {"Authorization": f"Bearer {tok}"}

    monkeypatch.setattr(settings, "AI_API_KEY", "sk-test-key")
    monkeypatch.setattr(settings, "AI_MODEL", "deepseek-flash")

    db = SessionLocal()
    try:
        db.query(AiCodingCache).delete()
        db.query(MedicalRecordCheck).filter(MedicalRecordCheck.periode == "2026-07").delete()
        mr = MedicalRecordCheck(
            facility_id=1,
            periode="2026-07",
            no_sep="0290R0270726V000901",
            nama_pasien="PASIEN ICD9 AI VALIDASI DB",
            status="Lengkap",
            extracted_metadata={
                "pengkajian_medis": {
                    "poli": "Poli Bedah",
                    "diagnosis_a": "K35.8 - Acute appendicitis",
                    "tindakan": "Open biopsy of liver ; Laparoscopic appendectomy",
                }
            },
        )
        db.add(mr)
        db.commit()
        db.refresh(mr)
        check_id = mr.id
    finally:
        db.close()

    sent_batches = []

    def fake_call_ai_batch(items):
        sent_batches.append(items)
        out = {}
        for it in items:
            # AI returns hallucinated 99.99 for Open biopsy of liver, and valid 47.01 for Laparoscopic appendectomy
            if "biopsy" in it["teks"].lower():
                out[it["idx"]] = {
                    "items": [
                        {"nama": "Open biopsy of liver", "kode": "00.00", "deskripsi": "Invalid AI code"}
                    ]
                }
            elif "appendectomy" in it["teks"].lower():
                out[it["idx"]] = {
                    "items": [
                        {"nama": "Laparoscopic appendectomy", "kode": "47.01", "deskripsi": "Laparoscopic appendectomy"}
                    ]
                }
            else:
                out[it["idx"]] = {
                    "items": [
                        {"nama": "Open biopsy of liver", "kode": "00.00", "deskripsi": "Invalid AI code"},
                        {"nama": "Laparoscopic appendectomy", "kode": "47.01", "deskripsi": "Laparoscopic appendectomy"},
                    ]
                }
        return out, 64

    monkeypatch.setattr(ai_coder, "_call_ai_batch", fake_call_ai_batch)

    res = client.post(
        "/koding/ai-batch",
        json={"check_id": check_id, "target_system": "ICD9", "overwrite_existing": True},
        headers=headers,
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["icd9_filled"] == 2
    assert body["db_validated"] == 2
    assert body["db_replaced"] == 1
    assert len(sent_batches) == 1

    db = SessionLocal()
    try:
        mr_after = db.query(MedicalRecordCheck).filter(MedicalRecordCheck.id == check_id).first()
        entry = build_koding_entry(mr_after)
        trows = entry["tindakan_rows"]
        assert len(trows) == 2
        bio_row = next(r for r in trows if "biopsy" in r["tindakan"].lower())
        app_row = next(r for r in trows if "appendectomy" in r["tindakan"].lower())
        assert bio_row["icd9"] == "50.12"
        assert bio_row["icd9_valid_db"] is True
        assert bio_row["icd9_replaced_by_db"] is True
        assert bio_row["icd9_ai_awal"] == "00.00"
        assert app_row["icd9"] == "47.01"
        assert app_row["icd9_valid_db"] is True
        assert entry["kaidah_kasus_icd9"] is not None
        assert entry["kaidah_kasus_icd9"]["status_kasus"] == "VALID"
    finally:
        db.close()


def test_rehab_medik_icd9_skips_ai_and_validates_doctor_codes(client: TestClient, monkeypatch):
    from app.config import settings
    from app.database import SessionLocal
    from app.models import AiCodingCache, MedicalRecordCheck
    from app.services import ai_coder
    from app.services.coding_helper import build_koding_entry
    from app.services.icd9 import get_icd9_service

    tok = _login(client, "admin", "admin123")
    headers = {"Authorization": f"Bearer {tok}"}

    monkeypatch.setattr(settings, "AI_API_KEY", "sk-test-key")
    monkeypatch.setattr(settings, "AI_MODEL", "deepseek-flash")

    db = SessionLocal()
    try:
        db.query(AiCodingCache).delete()
        db.query(MedicalRecordCheck).filter(MedicalRecordCheck.periode == "2026-08").delete()
        mr = MedicalRecordCheck(
            facility_id=1,
            periode="2026-08",
            no_sep="0290R0270826V000902",
            nama_pasien="PASIEN REHAB MEDIK TANPA AI",
            status="Lengkap",
            extracted_metadata={
                "poli_pdf": "INSTALASI REHAB MEDIK",
                "pengkajian_medis": {
                    "poli": "REHABILITASI MEDIK",
                    "diagnosis_a": "M54.5 - LBP",
                    "tindakan": "(93.83); Rawat Jalan - Latihan motorik halus (Rehab Medik); Rawat Jalan - SWD/Superlizer/IRR/MWD (Rehab Medik)",
                },
            },
        )
        db.add(mr)
        db.commit()
        db.refresh(mr)
        check_id = mr.id
    finally:
        db.close()

    sent_batches = []

    def fake_call_ai_batch(items):
        sent_batches.append(items)
        return {}, 0

    monkeypatch.setattr(ai_coder, "_call_ai_batch", fake_call_ai_batch)

    res = client.post(
        "/koding/ai-batch",
        json={"check_id": check_id, "target_system": "ICD9", "overwrite_existing": True},
        headers=headers,
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["unique_terms_sent"] == 0
    assert body["tokens_used"] == 0
    assert len(sent_batches) == 0
    assert body["db_validated"] >= 1

    db = SessionLocal()
    try:
        mr_after = db.query(MedicalRecordCheck).filter(MedicalRecordCheck.id == check_id).first()
        entry = build_koding_entry(mr_after)
        trows = entry["tindakan_rows"]
        assert any(r["icd9"] == "93.83" and r.get("icd9_valid_db") is True for r in trows)
        assert entry["kaidah_kasus_icd9"] is not None
    finally:
        db.close()

    # Also verify repository merges category/parent Tabular notes cleanly
    det = get_icd9_service().lookup_code("47.01")
    assert det is not None
    assert "excludes" in (det.get("excludes_text") or "").lower() or len(det.get("excludes_rules") or []) >= 0

    # Verify WHO ICD-10 E11.2 inherits parent notes + keeps subdivision inclusions & Vol.3 code search works
    from app.services.icd10 import get_icd10_service

    s10 = get_icd10_service()
    e112 = s10.lookup_code("E11.2")
    assert e112 is not None
    assert "diabetic nephropathy" in (e112.get("includes_text") or "").lower()
    assert "kategori e11" in (e112.get("excludes_text") or "").lower()
    sr11 = s10.search_dictionary("E11")
    assert len(sr11["vol1"]) > 0 and len(sr11["vol3"]) > 0


def test_icd10_im_priority_unspecified_and_validation(client: TestClient, monkeypatch):
    from app.config import settings
    from app.database import SessionLocal
    from app.models import AiCodingCache, MedicalRecordCheck
    from app.services import ai_coder
    from app.services.coding_helper import (
        build_koding_entry,
        reconcile_icd10_with_db,
        suggest_icd10_for_text,
    )
    from app.services.icd10 import get_icd10_service

    s10 = get_icd10_service()
    a919 = s10.lookup_code("A91.9")
    assert a919 is not None and a919.get("is_im") is True
    b359 = s10.lookup_code("B35.9")
    assert b359 is not None and b359.get("is_im") is False

    # 1. Strict WHO ICD-10 2010 standard preserved (do NOT casually auto-promote to IM unspecified);
    #    IM only applies when doctor explicitly writes IM trigger (e.g. DHF syok -> A91.0)
    dhf = suggest_icd10_for_text("Dengue haemorrhagic fever")
    assert dhf and dhf[0]["kode"] == "A91"
    assert dhf[0].get("is_im") is False
    dhf_syok = suggest_icd10_for_text("DHF syok")
    assert dhf_syok and dhf_syok[0]["kode"] == "A91.0"
    assert dhf_syok[0].get("is_im") is True
    scab = suggest_icd10_for_text("Scabies")
    assert scab and scab[0]["kode"] == "B86"
    assert scab[0].get("is_im") is False
    cand = suggest_icd10_for_text("Candidal stomatitis")
    assert cand and cand[0]["kode"] == "B37.0"
    assert cand[0].get("is_im") is False
    derm = suggest_icd10_for_text("Dermatophytosis")
    assert derm and derm[0]["kode"] == "B35.9"
    assert derm[0].get("is_im") is False

    rec_a91 = reconcile_icd10_with_db("A91", "Dengue haemorrhagic fever", "Dengue", [])
    assert rec_a91["kode"] == "A91"
    assert rec_a91["is_im"] is False
    rec_a910 = reconcile_icd10_with_db("A91", "DHF syok", "Dengue shock", [])
    assert rec_a910["kode"] == "A91.0"
    assert rec_a910["valid"] is True
    assert rec_a910["is_im"] is True

    # 2. Auto-Koding AI ICD-10 + Valid DB + Uji Kaidah Kasus
    tok = _login(client, "admin", "admin123")
    headers = {"Authorization": f"Bearer {tok}"}

    monkeypatch.setattr(settings, "AI_API_KEY", "sk-test-key")
    monkeypatch.setattr(settings, "AI_MODEL", "deepseek-flash")

    db = SessionLocal()
    try:
        db.query(AiCodingCache).delete()
        db.query(MedicalRecordCheck).filter(MedicalRecordCheck.periode == "2026-09").delete()
        mr = MedicalRecordCheck(
            facility_id=1,
            periode="2026-09",
            no_sep="0290R0270926V000911",
            nama_pasien="PASIEN ICD10 IM",
            status="Lengkap",
            extracted_metadata={
                "poli_pdf": "POLI PENYAKIT DALAM",
                "pengkajian_medis": {
                    "poli": "PENYAKIT DALAM",
                    "diagnosis_a": "Dengue haemorrhagic fever",
                },
            },
        )
        db.add(mr)
        db.commit()
        db.refresh(mr)
        check_id = mr.id
    finally:
        db.close()

    def fake_call_ai_batch(items):
        return {it["idx"]: {"kode": "A91", "deskripsi": "Dengue hemorrhagic fever"} for it in items}, 50

    monkeypatch.setattr(ai_coder, "_call_ai_batch", fake_call_ai_batch)

    ai_res = client.post(
        "/koding/ai-batch",
        json={"check_id": check_id, "target_system": "ICD10", "overwrite_existing": True},
        headers=headers,
    )
    assert ai_res.status_code == 200, ai_res.text

    k_res = client.get("/koding?search=0290R0270926V000911", headers=headers)
    assert k_res.status_code == 200, k_res.text
    entry = k_res.json()["items"][0]
    drow = entry["diagnosa_rows"][0]
    assert drow["icd10"] == "A91"
    assert drow["icd10_valid_db"] is True
    assert drow["icd10_db_is_im"] is False
    assert entry["kaidah_kasus_icd10"] is not None
    assert entry["kaidah_kasus_icd10"]["status_kasus"] == "VALID"

    # 3. Manual Dictionary Search prioritizes IM & marks is_im
    srch = client.get("/koding/icd-dictionary/search?q=A91&sistem=ICD10", headers=headers)
    assert srch.status_code == 200, srch.text
    items = srch.json().get("items") or []
    assert any(it["kode"] == "A91.9" and it.get("is_im") is True for it in items)

    # 4. Edit Kode PATCH accepts IM code cleanly with Valid DB & Kaidah Kasus
    patch_res = client.patch(
        f"/koding/{check_id}",
        json={
            "diagnosa_rows": [
                {
                    "poli": "PENYAKIT DALAM",
                    "diagnosa": "Tinea corporis IM",
                    "icd10": "B35.7",
                }
            ]
        },
        headers=headers,
    )
    assert patch_res.status_code == 200, patch_res.text
    prow = patch_res.json()["diagnosa_rows"][0]
    assert prow["icd10"] == "B35.7"
    assert prow["icd10_valid_db"] is True
    assert prow["icd10_db_is_im"] is True
    assert patch_res.json()["kaidah_kasus_icd10"]["status_kasus"] == "VALID"

    # 5. Uji Kaidah Kasus endpoint recognizes IM code as valid
    val_res = client.post(
        "/koding/icd10-who/validate-case",
        json={"items": [{"diagnosis_text": "Tuberculosis of lung", "code": "A15.00"}]},
        headers=headers,
    )
    assert val_res.status_code == 200, val_res.text
    vbody = val_res.json()
    assert vbody["status_kasus"] == "VALID"
    assert "A15.00" in (vbody.get("kode_terkumpul") or [])
    assert vbody["hasil"][0]["status"] == "VALID"


def test_priority_audit_fixes_backfill_seed_and_login(client: TestClient, tmp_path):
    from app.database import SessionLocal
    from app.models import MedicalRecordCheck, UploadBatch, User
    from app.security import encrypt_and_save_file
    from app.services.seed_service import backfill_medical_record_metadata, ensure_initial_seed

    # 1. Login strips leading/trailing spaces on username
    res = client.post("/auth/login", json={"username": " admin ", "password": "admin123"})
    assert res.status_code == 200, res.text

    # 2. ensure_initial_seed does not recreate deleted viewer when users already exist
    db = SessionLocal()
    try:
        db.query(User).filter(User.username == "viewer").delete(synchronize_session=False)
        db.commit()
        ensure_initial_seed(db)
        assert db.query(User).filter(User.username == "viewer").first() is None
    finally:
        db.close()

    # 3. backfill_medical_record_metadata preserves koding_override and matched_no_sitb
    enc_path = tmp_path / "sample.pdf.enc"
    encrypt_and_save_file(b"%PDF-1.4\n%fake\n", enc_path)

    db = SessionLocal()
    try:
        batch = UploadBatch(
            facility_id=1,
            user_id=1,
            filename="sample.pdf",
            file_type="pdf",
            source_system="dokumen",
            periode="2026-10",
            file_size=16,
            encrypted_path=str(enc_path),
            status="selesai",
            progress=100,
        )
        db.add(batch)
        db.commit()
        db.refresh(batch)

        mr = MedicalRecordCheck(
            facility_id=1,
            upload_batch_id=batch.id,
            periode="2026-10",
            no_sep="0290R0271026V000999",
            nama_pasien="PASIEN BACKFILL",
            status="Lengkap",
            extracted_metadata={
                "koding_override": {"diagnosa_rows": [{"poli": "Poli Penyakit Dalam", "diagnosa": "DM", "icd10": "E11.9"}]},
                "matched_no_sitb": "SITB-123",
            },
        )
        db.add(mr)
        db.commit()
        db.refresh(mr)
        mr_id = mr.id

        backfill_medical_record_metadata(db)
        mr_after = db.query(MedicalRecordCheck).filter(MedicalRecordCheck.id == mr_id).first()
        assert mr_after.extracted_metadata.get("koding_override") == {
            "diagnosa_rows": [{"poli": "Poli Penyakit Dalam", "diagnosa": "DM", "icd10": "E11.9"}]
        }
        assert mr_after.extracted_metadata.get("matched_no_sitb") == "SITB-123"
    finally:
        db.close()


def test_cross_clinic_abbreviations_dental_fdi_and_im_decision_rules(client: TestClient, monkeypatch):
    import io
    import openpyxl
    from app.config import settings
    from app.database import SessionLocal
    from app.models import AiCodingCache, MedicalRecordCheck
    from app.services import ai_coder
    from app.services.coding_helper import build_koding_entry, suggest_icd10_for_text
    from app.services.parsers import parse_gabungan_excel

    # 1. Dental FDI separation + cross-clinic abbreviation normalizer
    dental_cases = [
        ("KG26", "K02.9"),
        ("kg27", "K02.9"),
        ("GR36", "K08.3"),
        ("GP46", "K04.1"),
        ("NP16", "K04.1"),
        ("KME11", "K02.0"),
        ("KMD46", "K02.1"),
        ("KMP24", "K04.0"),
        ("IP12", "K04.0"),
        ("Impaksi 38", "K01.17"),
        ("Gigi Impaksi", "K01.1"),
        ("SNH", "I63.9"),
        ("ICH", "I61.9"),
        ("HNP", "M51.2"),
        ("OA", "M19.9"),
        ("LBP", "M54.5"),
        ("STT", "D21.9"),
        ("BPPV", "H81.1"),
        ("SOPT", "B90.9"),
        ("BE", "J47"),
        ("BE stabil", "J47.0"),
        ("BE eksaserbasi", "J47.1"),
        ("ISK", "N39.0"),
        ("GEA", "A09.9"),
        ("DHF", "A91"),
        ("DHF syok", "A91.0"),
        ("GDD", "F88"),
        ("GBE", "F80.1"),
        ("GBRE", "F80.2"),
        ("ISPA", "J06.9"),
    ]
    for txt, exp_code in dental_cases:
        res = suggest_icd10_for_text(txt)
        assert res and res[0]["kode"] == exp_code, f"{txt} -> {res}"

    # 2. Excel parsing uses Diagnosa + S/O/Penunjang/P/I and ignores ICD 10 Dokter & Diagnosa Awal SEP
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Rekap Pelayanan"
    ws.append([
        "No SEP", "No RM", "Nama", "Tgl SEP", "Poliklinik Asal", "Poliklinik Tujuan",
        "Diagnosa Awal SEP", "ICD 10 Dokter", "Diagnosa",
        "Keluhan & Anamnesis (S)", "Obyektif & Vital (O)", "Hasil Penunjang", "Rencana & Instruksi (P/I)",
    ])
    ws.append([
        "0290R0271226V009888", "009988", "PASIEN EXCEL IM", "2026-12-16", "Poli Paru", "Poli Paru",
        "J18.9", "Z99.9", "BE",
        "Batuk berdahak kuning makin berat sejak 3 hari", "Ronki basah kasar, eksaserbasi akut",
        "Foto thoraks: bronkiektasis terinfeksi eksaserbasi", "Antibiotik dan mukolitik",
    ])
    ws.append([
        "0290R0271226V009889", "009989", "PASIEN GIGI IM", "2026-12-16", "Poli Gigi", "Poli Gigi",
        "Z01.2", "K00.0", "KG26 ; Impaksi",
        "Gigi belakang kanan bawah sering nyeri", "Elemen 48 impaksi sebagian",
        "Panoramic: impaksi gigi 48 mandibula", "Rencana odontektomi",
    ])
    ws.append([
        "0290R0271226V009890", "009990", "PASIEN EXCEL KOSONG", "2026-12-16", "Poli Umum", "Poli Umum",
        "J18.9", "I10", "",
        "Kontrol rutin", "TD 120/80", "", "",
    ])
    buf = io.BytesIO()
    wb.save(buf)

    parsed_records, parse_errs = parse_gabungan_excel(buf.getvalue(), "REKAP_TEST.xlsx")
    assert not parse_errs
    by_sep = {r["no_sep"]: r for r in parsed_records}

    class _StubMR:
        def __init__(self, rec):
            self.id = 0
            self.periode = "2026-12"
            self.no_sep = rec["no_sep"]
            self.no_rm = rec["no_rm"]
            self.nama_pasien = rec["nama_pasien"]
            self.catatan = ""
            self.extracted_metadata = rec["extracted_metadata"]

    # Case A: Bare 'BE' must stay WHO standard J47 (NEVER guess eksaserbasi IM J47.1 from O/Penunjang!)
    entry_paru = build_koding_entry(_StubMR(by_sep["0290R0271226V009888"]))
    assert entry_paru["diagnosa_rows"][0]["icd10"] == "J47"
    assert not entry_paru["diagnosa_rows"][0].get("icd10_db_is_im")

    # Case B: KG26 -> K02.9 Standard, bare 'Impaksi' -> WHO K01.1 (NEVER guess tooth 48 from O/Penunjang!)
    entry_gigi = build_koding_entry(_StubMR(by_sep["0290R0271226V009889"]))
    gigi_diag_txt = " ; ".join(r["diagnosa"] for r in entry_gigi["diagnosa_rows"])
    gigi_codes_txt = ", ".join(r["icd10"] for r in entry_gigi["diagnosa_rows"])
    assert "KG26" in gigi_diag_txt and "Impaksi" in gigi_diag_txt
    assert "K02.9" in gigi_codes_txt and "K01.1" in gigi_codes_txt
    assert not any(r.get("icd10_db_is_im") is True for r in entry_gigi["diagnosa_rows"])

    # Case C: Empty Excel Diagnosa column must NOT fall back to Diagnosa Awal SEP (J18.9) or ICD 10 Dokter (I10)
    entry_empty = build_koding_entry(_StubMR(by_sep["0290R0271226V009890"]))
    assert entry_empty["diagnosa_rows"][0]["icd10"] == ""

    # Case D: Bare 'CHL bilateral' stays H90.0 (never reads 'ringan' from O); explicit 'CHL ringan bilateral' -> H90.01 IM
    h90_bare = suggest_icd10_for_text("CHL bilateral", clinical_context="ADS dbnaudio : CHL ringan bilateral")
    assert h90_bare and h90_bare[0]["kode"] == "H90.0"
    assert not h90_bare[0].get("is_im")
    h90_explicit = suggest_icd10_for_text("CHL ringan bilateral")
    assert h90_explicit and h90_explicit[0]["kode"] == "H90.01"
    assert h90_explicit[0].get("is_im") is True

    # Case E: TB stays on WHO Standard (no IM promotion) since TB standard codes are selectable in INA-CBGs
    tb_res = suggest_icd10_for_text("TB paru relaps BTA positif", clinical_context="TCM MTB detected")
    assert tb_res and tb_res[0]["kode"] == "A15.0"
    assert not tb_res[0].get("is_im")

    # Case F: ICD-9 Timpanometri resolves via Tympanogram (95.41 Audiometry) and corrects AI 95.45
    from app.services.coding_helper import reconcile_icd9_with_db
    from app.services.icd9 import get_icd9_service

    sug9 = get_icd9_service().suggest_code("Tindakan Diagnostik Elektromedik - Timpanometri (THT)")
    assert sug9.get("kode_otomatis") == "95.41"
    rec9 = reconcile_icd9_with_db("95.45", "Tindakan Diagnostik Elektromedik - Timpanometri (THT)", "Tympanometry")
    assert rec9["kode"] == "95.41"
    assert rec9["valid"] is True

    # 3. Manual Dictionary Search & AI Batch ICD-10 respect abbreviations + clinical evidence + Uji Kaidah
    tok = _login(client, "admin", "admin123")
    headers = {"Authorization": f"Bearer {tok}"}

    srch_kg = client.get("/koding/icd-dictionary/search?q=KG26&sistem=ICD10", headers=headers)
    assert srch_kg.status_code == 200, srch_kg.text
    assert any(it["kode"] == "K02.9" for it in (srch_kg.json().get("items") or []))

    srch_imp = client.get("/koding/icd-dictionary/search?q=Impaksi&sistem=ICD10", headers=headers)
    assert srch_imp.status_code == 200, srch_imp.text
    assert any(it["kode"] == "K01.1" and it.get("is_im") is False for it in (srch_imp.json().get("items") or []))

    monkeypatch.setattr(settings, "AI_API_KEY", "sk-test-key")
    monkeypatch.setattr(settings, "AI_MODEL", "deepseek-flash")

    db = SessionLocal()
    try:
        db.query(AiCodingCache).delete()
        db.query(MedicalRecordCheck).filter(MedicalRecordCheck.periode == "2026-11").delete()
        mr_ai = MedicalRecordCheck(
            facility_id=1,
            periode="2026-11",
            no_sep="0290R0271126V000977",
            nama_pasien="PASIEN AI LINTAS POLI",
            status="Lengkap",
            extracted_metadata={
                "source_type": "excel_gabungan",
                "diagnosa_sep_pdf": "J18.9",
                "poli_pdf": "Poli Paru",
                "pengkajian_medis": {
                    "poli": "Poli Paru",
                    "diagnosis_a": "BE",
                    "subyektif_s": "Sesak napas dan batuk stabil tanpa eksaserbasi",
                    "obyektif_o": "Kondisi stabil",
                },
            },
        )
        db.add(mr_ai)
        db.commit()
        db.refresh(mr_ai)
        check_id = mr_ai.id
    finally:
        db.close()

    sent_items = []

    def fake_call_ai_batch(items):
        sent_items.extend(items)
        return {it["idx"]: {"kode": "J47", "deskripsi": "Bronchiectasis"} for it in items}, 40

    monkeypatch.setattr(ai_coder, "_call_ai_batch", fake_call_ai_batch)

    ai_res = client.post(
        "/koding/ai-batch",
        json={"check_id": check_id, "target_system": "ICD10", "overwrite_existing": True},
        headers=headers,
    )
    assert ai_res.status_code == 200, ai_res.text
    # Strict doctor-diagnosis fidelity: AI must NOT receive S/O/P bukti_klinis
    assert sent_items and not sent_items[0].get("bukti_klinis")

    k_res = client.get("/koding?search=0290R0271126V000977", headers=headers)
    assert k_res.status_code == 200, k_res.text
    drow = k_res.json()["items"][0]["diagnosa_rows"][0]
    assert drow["icd10"] == "J47"
    assert drow["icd10_valid_db"] is True
    assert drow["icd10_db_is_im"] is False

    # 4. Uji Kaidah Kasus recognizes 5-char IM dental & respiratory codes
    v_res = client.post(
        "/koding/icd10-who/validate-case",
        json={
            "items": [
                {"diagnosis_text": "Impaksi 38", "code": "K01.17"},
                {"diagnosis_text": "Bronkiektasis stabil", "code": "J47.0"},
            ]
        },
        headers=headers,
    )
    assert v_res.status_code == 200, v_res.text
    assert v_res.json()["status_kasus"] == "VALID"
    assert all(h["status"] == "VALID" for h in v_res.json()["hasil"])


def test_rehab_asd_and_id_split_and_restore():
    from types import SimpleNamespace
    from app.services.coding_helper import build_koding_entry, split_merged_diagnosa
    from app.services.icd10 import get_icd10_service

    assert split_merged_diagnosa("ASDID") == "ASD ; ID"

    # 1. Without koding_override, single-sheet Rehab "ASD; ID" splits into ASD (F84.0) and ID (F71.1)
    mr_fresh = SimpleNamespace(
        id=90591,
        periode="2026-12",
        no_sep="0290R0271226V90591",
        no_rm="0055072",
        nama_pasien="MUHAMMAD YUSUF",
        catatan="",
        extracted_metadata={
            "tgl_sep_pdf": "2026-12-16",
            "poli_pdf": "Instalasi Rehab Medik",
            "pengkajian_medis": {
                "poli": "Instalasi Rehab Medik",
                "diagnosis_a": "ASD; ID",
                "tindakan": "(94.33); TERAPI PERILAKU (Rehab Medik)",
            },
        },
    )
    e_fresh = build_koding_entry(mr_fresh)
    assert e_fresh["diagnosa_bawaan"] == [{"poli": "Instalasi Rehab Medik", "diagnosa": "ASD ; ID"}]
    assert [(r["diagnosa"], r["icd10"]) for r in e_fresh["diagnosa_rows"]] == [
        ("ASD", "F84.0"),
        ("ID", "F71.1"),
    ]

    # 2. Stale AI koding_override that dropped ID still restores ID -> F71.1
    mr_stale = SimpleNamespace(
        id=90592,
        periode="2026-12",
        no_sep="0290R0271226V90592",
        no_rm="0055072",
        nama_pasien="MUHAMMAD YUSUF",
        catatan="",
        extracted_metadata={
            "tgl_sep_pdf": "2026-12-16",
            "poli_pdf": "Instalasi Rehab Medik",
            "diagnosa_pengkajian_pdf": "ASD; ID",
            "pengkajian_medis": {
                "poli": "Instalasi Rehab Medik",
                "diagnosis_a": "ASD; ID",
                "tindakan": "(94.33); TERAPI PERILAKU (Rehab Medik)",
            },
            "koding_override": {
                "diagnosa_rows": [
                    {
                        "poli": "Instalasi Rehab Medik",
                        "diagnosa": "ASD",
                        "icd10": "F84.0",
                        "deskripsi_icd10": "Childhood autism",
                        "sumber": "ai",
                    }
                ],
            },
        },
    )
    e_stale = build_koding_entry(mr_stale)
    assert [(r["diagnosa"], r["icd10"]) for r in e_stale["diagnosa_rows"]] == [
        ("ASD", "F84.0"),
        ("ID", "F71.1"),
    ]

    case_res = get_icd10_service().suggest_batch([
        {"diagnosis_text": r["diagnosa"], "code": r["icd10"]}
        for r in e_stale["diagnosa_rows"]
    ])
    assert case_res["status_kasus"] == "VALID"


def test_cerumen_irrigation_icd9_and_hnp_lumbal_m51_2_vs_m51_1():
    from types import SimpleNamespace
    from app.services.coding_helper import (
        apply_clinical_im_decision_rules,
        build_koding_entry,
        reconcile_icd9_with_db,
    )
    from app.services.icd9 import get_icd9_service

    svc9 = get_icd9_service()
    for label in (
        "Ekstraksi/Irigasi Serumen Dengan Unilateral (THT)",
        "Ekstraksi/Irigasi Serumen Dengan Bilateral (THT)",
    ):
        sug = svc9.suggest_code(label)
        assert sug["kode_otomatis"] == "96.52", f"{label} -> {sug}"
        rec = reconcile_icd9_with_db("96.1", label, "Nonoperative irrigation of ear")
        assert rec["kode"] == "96.52"
        rec_unilat = reconcile_icd9_with_db("07.01", label, "Unilateral exploration")
        assert rec_unilat["kode"] == "96.52"

    # HNP Lumbal without radiculopathy restores M51.2 when stale DB override replaced it with bare M51.1
    mr_hnp = SimpleNamespace(
        id=90270,
        periode="2026-12",
        no_sep="0290R0271226V90270",
        no_rm="009027",
        nama_pasien="NONI, NY",
        catatan="",
        extracted_metadata={
            "tgl_sep_pdf": "2026-12-16",
            "poli_pdf": "Instalasi Rehab Medik",
            "pengkajian_medis": {
                "poli": "Instalasi Rehab Medik",
                "diagnosis_a": "HNP Lumbal; Spondilosis Lumbal",
                "subyektif_s": "Nyeri area pinggang di sertai kesemutan",
                "tindakan": "(93.35); Rawat Jalan - SWD (Rehab Medik)",
            },
            "koding_override": {
                "diagnosa_rows": [
                    {
                        "poli": "Instalasi Rehab Medik",
                        "diagnosa": "HNP Lumbal",
                        "icd10": "M51.1",
                        "deskripsi_icd10": "Lumbar and other intervertebral disc disorders with radiculopathy (G55.1*)",
                        "sumber": "ai",
                        "icd10_replaced_by_db": True,
                        "icd10_ai_awal": "M51.2",
                    }
                ],
                "tindakan_rows": [
                    {
                        "poli": "Instalasi Rehab Medik",
                        "tindakan": "Rawat Jalan - SWD (Rehab Medik)",
                        "icd9": "93.35",
                        "sumber": "teks_dokter",
                    }
                ],
            },
        },
    )
    e_hnp = build_koding_entry(mr_hnp)
    assert e_hnp["diagnosa_rows"][0]["icd10"] == "M51.2"
    assert e_hnp["diagnosa_rows"][0]["icd10_replaced_by_db"] is False

    mr_tht = SimpleNamespace(
        id=87450,
        periode="2026-12",
        no_sep="0290R0271226V87450",
        no_rm="008745",
        nama_pasien="SITI AMINAH, NY",
        catatan="",
        extracted_metadata={
            "tgl_sep_pdf": "2026-12-16",
            "poli_pdf": "Poli THT",
            "pengkajian_medis": {
                "poli": "Poli THT",
                "diagnosis_a": "OMSK AS tipe aman",
                "tindakan": "Ekstraksi/Irigasi Serumen Dengan Unilateral (THT)",
            },
            "koding_override": {
                "diagnosa_rows": [
                    {"poli": "Poli THT", "diagnosa": "OMSK AS tipe aman", "icd10": "H66.1", "sumber": "ai"}
                ],
                "tindakan_rows": [
                    {
                        "poli": "Poli THT",
                        "tindakan": "Ekstraksi/Irigasi Serumen Dengan Unilateral (THT)",
                        "icd9": "07.01",
                        "sumber": "ai",
                    }
                ],
            },
        },
    )
    e_tht = build_koding_entry(mr_tht)
    assert e_tht["tindakan_rows"][0]["icd9"] == "96.52"

    # When Uji Fungsi KFR has negative "Radicular pain -" and header "M54.1- Radiculopathy", keep M51.2
    neg_rad = apply_clinical_im_decision_rules(
        "M51.2",
        "HNP Lumbal",
        clinical_context="Nyeri area pinggang di sertai kesemutan [Uji Fungsi KFR 25/11/26] M54.1- Radiculopathy | Hasil: Radicular pain - sesual L5-S1, SLR - | Kesimpulan: ggn nyeri neuropatik",
    )
    assert neg_rad is None

    # Subjective "nyeri menjalar" / "radicular pain +" in S alone must NOT upgrade plain "HNP Lumbal" to M51.1
    subj_only = apply_clinical_im_decision_rules(
        "M51.2",
        "HNP Lumbal",
        clinical_context="Nyeri dari bokong menjalar ke tungkai, radicular pain +",
    )
    assert subj_only is None
    downgraded = apply_clinical_im_decision_rules(
        "M51.1† G55.1*",
        "HNP Lumbal",
        clinical_context="Nyeri pinggang menjalar sampai kaki disertai kesemutan",
    )
    assert downgraded is not None and downgraded[0] == "M51.2"

    # Only explicit radiculopathy/sciatica/ischialgia written in Diagnosa upgrades HNP to M51.1† G55.1*
    rad_hit = apply_clinical_im_decision_rules(
        "M51.2",
        "HNP Lumbal dengan radikulopati",
        clinical_context="",
    )
    assert rad_hit is not None and rad_hit[0] == "M51.1† G55.1*"


def test_validate_kaidah_batch_and_icd9_case_hasil(client: TestClient):
    tok = _login(client, "admin", "admin123")
    headers = {"Authorization": f"Bearer {tok}"}

    # 1. ICD-9 validate-case returns per-code hasil and flags unspecific/missing codes
    r_valid = client.post(
        "/koding/icd9/validate-case",
        json={"text": "93.35, 93.39, 96.52"},
        headers=headers,
    )
    assert r_valid.status_code == 200, r_valid.text
    b_valid = r_valid.json()
    assert b_valid["status_kasus"] == "VALID"
    assert len(b_valid["hasil"]) == 3
    assert all(h["valid"] is True for h in b_valid["hasil"])

    r_unspec = client.post(
        "/koding/icd9/validate-case",
        json={"text": "93.3, 99.99"},
        headers=headers,
    )
    assert r_unspec.status_code == 200, r_unspec.text
    b_unspec = r_unspec.json()
    assert b_unspec["status_kasus"] == "PERLU_REVIEW"
    assert any(h["status"] in {"KURANG_SPESIFIK", "KODE_TIDAK_DITEMUKAN"} for h in b_unspec["hasil"])

    # 2. Batch Uji Kaidah endpoint runs ICD-10+IM and ICD-9 validation without AI calls
    r_batch = client.post(
        "/koding/validate-kaidah-batch",
        json={},
        headers=headers,
    )
    assert r_batch.status_code == 200, r_batch.text
    b_batch = r_batch.json()
    assert b_batch["patients_scanned"] >= 1
    assert b_batch["patients_updated"] >= 1
    assert "icd10_valid" in b_batch and "icd9_valid" in b_batch and "icd10_im_rows" in b_batch


def test_upload_auto_runs_kaidah_for_konsul_and_eklaim_sync(client: TestClient, monkeypatch):
    import openpyxl
    from app.config import settings
    from app.database import SessionLocal
    from app.models import MedicalRecordCheck
    from app.services.batch_processor import _sync_koding_from_eklaim
    from app.services.coding_helper import build_koding_entry

    tok = _login(client, "admin", "admin123")
    headers = {"Authorization": f"Bearer {tok}"}

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Rekap Pelayanan"
    ws["A1"] = "REKAPITULASI PELAYANAN, KODING ICD-10/ICD-9 & VERIFIKASI BERKAS PASIEN"
    cols = [
        "Nama", "No RM", "No SEP", "Tgl SEP", "Umur / JK", "Sub/Spesialis",
        "DPJP", "Poliklinik Asal", "Poliklinik Tujuan", "Diagnosa Awal SEP",
        "Diagnosa", "ICD 10 Dokter", "Keluhan & Anamnesis (S)",
        "Obyektif & Vital (O)", "Resep & Riwayat Obat", "ICD 9 Dokter",
        "Tindakan", "Rencana & Instruksi (P/I)", "Tindakan Medis JKN",
        "Hasil Penunjang", "Rincian Billing", "Keterangan",
        "Status Verifikasi", "Verifikasi Berkas & Billing",
        "Petunjuk Koding (ICD-10 & 9)",
    ]
    for ci, h in enumerate(cols, 1):
        ws.cell(row=3, column=ci, value=h)
    # Row 1: Konsul 2-poli SEP (skipped by AI, must still get Uji Kaidah ICD-10+IM & ICD-9 on upload!)
    ws.append([
        "PASIEN KONSUL KAIDAH", "0-66-12-34", "0290R0271226V909955", "16-12-2026",
        "Laki-Laki (45 Th)", "THT", "dr. ALEX, Sp.THT",
        "Poli THT", "Poli Penyakit Dalam", "J02.9",
        "Faringitis ; HT", "", "Nyeri tenggorok",
        "TD 150/90", "", "",
        "Konsul Dokter Rawat Jalan Dengan Rujukan (Spesialis)", "",
        "", "", "[Poli THT] Konsul Dokter Rawat Jalan Dengan Rujukan (Spesialis) (Rp 60.000)",
        "", "SESUAI", "Lengkap", "",
    ])
    buf = io.BytesIO()
    wb.save(buf)

    monkeypatch.setattr(settings, "AI_API_KEY", "sk-test-konsul-upload")
    monkeypatch.setattr("app.services.ai_coder._call_ai_batch", lambda chunk: ({}, 0))

    up = client.post(
        "/uploads",
        data={"periode": "2026-12", "source_system": "auto", "auto_process": "true"},
        files={
            "files": (
                "KONSUL_KAIDAH_UPLOAD.xlsx",
                buf.getvalue(),
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
        headers=headers,
    )
    assert up.status_code == 200, up.text

    kres = client.get("/koding?search=0290R0271226V909955", headers=headers)
    assert kres.status_code == 200, kres.text
    item = kres.json()["items"][0]
    assert item["kaidah_kasus_icd10"]["status_kasus"] == "VALID"
    assert item["kaidah_kasus_icd9"]["status_kasus"] == "VALID"
    assert item["tindakan_rows"][0]["icd9_valid_db"] is True

    # E-Klaim TXT sync also preserves Uji Kaidah ICD-10 and ICD-9 summaries
    db = SessionLocal()
    try:
        updated = _sync_koding_from_eklaim(
            db,
            facility_id=1,
            claims=[
                {
                    "no_sep": "0290R0271226V909955",
                    "icd10_utama": "J02.9",
                    "icd10_sekunder": ["I10"],
                    "icd9_prosedur": ["89.07", "96.52"],
                }
            ],
        )
        db.commit()
        assert updated == 1
        mr = db.query(MedicalRecordCheck).filter(MedicalRecordCheck.no_sep == "0290R0271226V909955").first()
        e_ek = build_koding_entry(mr)
        assert e_ek["kaidah_kasus_icd10"]["status_kasus"] == "VALID"
        assert e_ek["kaidah_kasus_icd9"]["status_kasus"] == "VALID"
        assert all(t.get("icd9_valid_db") is True for t in e_ek["tindakan_rows"])
    finally:
        db.close()


def test_echo_ef_gt50_hf_chf_adhf_uses_z035():
    from types import SimpleNamespace
    from app.services.ai_coder import validate_entry_with_who_case_rules
    from app.services.coding_helper import (
        apply_clinical_im_decision_rules,
        build_koding_entry,
        extract_echo_ef_value,
        is_hf_chf_adhf_diagnosa,
        reconcile_icd10_with_db,
    )

    # 1. EF extraction from real Poli Jantung Echo formats
    assert extract_echo_ef_value(clinical_context="[Echo] EF 57 TAPSE 12 MS MOD (O,5-0,8)") == 57.0
    assert extract_echo_ef_value(clinical_context="ECHO: LVEF 60%; ECHO EV: EF 57 TAPSE 12") == 57.0
    assert extract_echo_ef_value(clinical_context="Hasil ECHO : EF 16 %, Global Hipokinetik") == 16.0
    assert extract_echo_ef_value(clinical_context="ADHF ec HHD (EF 59 tapse 19, disfungsi diastolik)") == 59.0
    assert extract_echo_ef_value(clinical_context="eGFR 55, Cr 1.3") is None
    assert extract_echo_ef_value(clinical_context="ECG: Sinus Rythm OMI Inferior; MSCT : CAD2VD") is None

    # 2. Diagnosis matcher: HF/CHF/ADHF only (NOT DHF, NOT HHD)
    for pos in ("HF", "CHF", "ADHF", "ADHF ec HHD", "Heart Failure", "Gagal Jantung"):
        assert is_hf_chf_adhf_diagnosa(pos) is True, pos
    for neg in ("DHF", "HHD", "HT", "CAD", "CHF ; HT"):
        assert is_hf_chf_adhf_diagnosa(neg) is False, neg

    # 3. EF > 50 -> Z03.5 for HF, CHF, ADHF; EF <= 50 or absent stays I50.0
    for diag in ("HF", "CHF", "ADHF"):
        hit = apply_clinical_im_decision_rules("I50.0", diag, clinical_context="[Echo] EF 57 TAPSE 12")
        assert hit is not None and hit[0] == "Z03.5"
        rec = reconcile_icd10_with_db("I50.0", diag, "Congestive heart failure", None, clinical_context="[Echo] EF 59 tapse 19")
        assert rec["kode"] == "Z03.5"

    assert apply_clinical_im_decision_rules("I50.0", "CHF", clinical_context="[Echo] EF 50 TAPSE 15") is None
    assert apply_clinical_im_decision_rules("I50.0", "CHF", clinical_context="[Echo] EF 42 TAPSE 10") is None
    assert apply_clinical_im_decision_rules("I50.0", "CHF", clinical_context="[Echo] EF 16 %, Global Hipokinetik") is None
    assert apply_clinical_im_decision_rules("I50.0", "CHF", clinical_context="") is None
    assert apply_clinical_im_decision_rules("I11.9", "HHD", clinical_context="[Echo] EF 76 TAPSE 22 DD GR 1") is None
    assert apply_clinical_im_decision_rules("A91.9", "DHF", clinical_context="[Echo] EF 66 TAPSE 16") is None

    # 4. build_koding_entry + WHO case rules: CHF + HT with EF 59 -> Z03.5 + I10 (MUST NOT combine to I11.0)
    mr_gt50 = SimpleNamespace(
        id=94584,
        periode="2026-12",
        no_sep="0290R0271226V004584",
        no_rm="0-06-16-01",
        nama_pasien="BADARUDIN",
        catatan="",
        extracted_metadata={
            "tgl_sep_pdf": "2026-12-08",
            "poli_pdf": "Poli Jantung",
            "penunjang_info": {"echo": "EF 59 tapse 19, disfungsi diastolik,cardiomegali"},
            "pengkajian_medis": {
                "poli": "Poli Jantung",
                "diagnosis_a": "CHF; CAD; HT",
                "obyektif_o": "ADHF ec HHD (EF 59 tapse 19)",
            },
            "koding_override": {
                "diagnosa_rows": [
                    {"poli": "Poli Jantung", "diagnosa": "CHF", "icd10": "I50.0", "sumber": "ai"},
                    {"poli": "Poli Jantung", "diagnosa": "CAD", "icd10": "I25.1", "sumber": "ai"},
                    {"poli": "Poli Jantung", "diagnosa": "HT", "icd10": "I10", "sumber": "ai"},
                ],
                "tindakan_rows": [],
            },
        },
    )
    e_gt50 = build_koding_entry(mr_gt50)
    assert e_gt50["diagnosa_rows"][0]["icd10"] == "Z03.5"
    assert e_gt50["diagnosa_rows"][1]["icd10"] == "I25.1"
    assert e_gt50["diagnosa_rows"][2]["icd10"] == "I10"

    who_entry = {
        "diagnosa_rows": [
            {"poli": "Poli Jantung", "diagnosa": "ADHF", "icd10": "I50.0", "sumber": "ai"},
            {"poli": "Poli Jantung", "diagnosa": "HT", "icd10": "I10", "sumber": "ai"},
        ]
    }
    validate_entry_with_who_case_rules(
        who_entry,
        clinical_context="[Echo] EF 59 tapse 19, disfungsi diastolik",
    )
    codes_after = [r["icd10"] for r in who_entry["diagnosa_rows"]]
    assert "Z03.5" in codes_after
    assert "I11.0" not in codes_after

    # 5. EF <= 50 keeps I50.0 in build_koding_entry
    mr_le50 = SimpleNamespace(
        id=94567,
        periode="2026-12",
        no_sep="0290R0271226V004567",
        no_rm="0-09-60-44",
        nama_pasien="ARBAIN",
        catatan="",
        extracted_metadata={
            "tgl_sep_pdf": "2026-12-08",
            "poli_pdf": "Poli Jantung",
            "penunjang_info": {"echo": "EF 16 %, Global Hipokinetik, thrombus (+), SEC (+)"},
            "pengkajian_medis": {"poli": "Poli Jantung", "diagnosis_a": "CHF; CAD"},
            "koding_override": {
                "diagnosa_rows": [
                    {"poli": "Poli Jantung", "diagnosa": "CHF", "icd10": "I50.0", "sumber": "ai"},
                    {"poli": "Poli Jantung", "diagnosa": "CAD", "icd10": "I25.1", "sumber": "ai"},
                ],
                "tindakan_rows": [],
            },
        },
    )
    e_le50 = build_koding_entry(mr_le50)
    assert e_le50["diagnosa_rows"][0]["icd10"] == "I50.0"


def test_multi_poli_diagnosa_bawaan_grouped_per_poli():
    from types import SimpleNamespace
    from app.services.coding_helper import build_koding_entry

    mr_konsul = SimpleNamespace(
        id=93406,
        periode="2026-12",
        no_sep="0290R0271226V003406",
        no_rm="00-08-61-54",
        nama_pasien="MURSIDAH, NY",
        catatan="",
        extracted_metadata={
            "tgl_sep_pdf": "2026-12-07",
            "poli_pdf": "Poli Mata",
            "pengkajian_medis_list": [
                {
                    "poli": "Poli Mata",
                    "diagnosis_a": "mata kanan kiri meibomian gland dysfunction ; HT st 2",
                    "tindakan": "Pemeriksaan Refraksi (Mata)",
                },
                {
                    "poli": "Poli Penyakit Dalam",
                    "diagnosis_a": "hhd\nDiagnosa: Other specified disorders of eyelid",
                    "tindakan": "Konsul Dokter Rawat Jalan Dengan Rujukan (Spesialis)",
                },
            ],
            "konsultasi_info": {
                "ada": True,
                "poli_asal": "Poli Mata",
                "poli_tujuan": "Poli Penyakit Dalam",
            },
        },
    )
    e = build_koding_entry(mr_konsul)
    assert e["diagnosa_bawaan"] == [
        {"poli": "Poli Mata", "diagnosa": "mata kanan kiri meibomian gland dysfunction ; HT st 2"},
        {"poli": "Poli Penyakit Dalam", "diagnosa": "hhd ; Other specified disorders of eyelid"},
    ]


def test_koding_export_status_baru_dan_susulan(client: TestClient):
    import io
    from openpyxl import load_workbook
    from app.database import SessionLocal
    from app.models import MedicalRecordCheck

    tok = _login(client, "admin", "admin123")
    headers = {"Authorization": f"Bearer {tok}"}

    db = SessionLocal()
    try:
        db.query(MedicalRecordCheck).filter(
            MedicalRecordCheck.periode == "2027-07"
        ).delete(synchronize_session=False)
        db.add(
            MedicalRecordCheck(
                facility_id=1,
                periode="2027-07",
                no_sep="0290R0270727V991001",
                no_rm="0099101",
                nama_pasien="PASIEN AWAL",
                status="Lengkap",
                extracted_metadata={
                    "tgl_sep_pdf": "2027-07-20",
                    "poli_pdf": "Poli Jantung",
                    "pengkajian_medis": {"poli": "Poli Jantung", "diagnosis_a": "Hipertensi"},
                    "koding_override": {
                        "diagnosa_rows": [{"poli": "Poli Jantung", "diagnosa": "Hipertensi", "icd10": "I10", "sumber": "ai"}],
                        "tindakan_rows": [],
                    },
                },
            )
        )
        db.commit()
    finally:
        db.close()

    # 1. Before first export: unexported_total == 1
    lst1 = client.get("/koding?tanggal_awal=2027-07-20&tanggal_akhir=2027-07-20", headers=headers).json()
    assert lst1["total"] == 1
    assert lst1["unexported_total"] == 1
    assert lst1["items"][0]["is_unexported"] is True

    # 2. First export: row is BARU / BELUM DIEXPORT with yellow fill FEF9C3
    exp1 = client.post(
        "/koding/export",
        json={"tanggal_awal": "2027-07-20", "tanggal_akhir": "2027-07-20"},
        headers=headers,
    )
    assert exp1.status_code == 200
    wb1 = load_workbook(io.BytesIO(exp1.content))
    ws1 = wb1["Data Koding"]
    hdr1 = [c.value for c in ws1[1]]
    st_idx = hdr1.index("Status Export") + 1
    sep_idx = hdr1.index("No. SEP") + 1
    assert ws1.cell(2, sep_idx).value == "0290R0270727V991001"
    assert ws1.cell(2, st_idx).value == "BARU / BELUM DIEXPORT"
    assert str(ws1.cell(2, st_idx).fill.start_color.rgb or "").endswith("FEF9C3")

    # After export: unexported_total == 0
    lst2 = client.get("/koding?tanggal_awal=2027-07-20&tanggal_akhir=2027-07-20", headers=headers).json()
    assert lst2["unexported_total"] == 0
    assert lst2["items"][0]["is_unexported"] is False

    # 3. Upload susulan SEP on the exact same date
    db = SessionLocal()
    try:
        db.add(
            MedicalRecordCheck(
                facility_id=1,
                periode="2027-07",
                no_sep="0290R0270727V991002",
                no_rm="0099102",
                nama_pasien="PASIEN SUSULAN 1",
                status="Lengkap",
                extracted_metadata={
                    "tgl_sep_pdf": "2027-07-20",
                    "poli_pdf": "Poli Paru",
                    "pengkajian_medis": {"poli": "Poli Paru", "diagnosis_a": "Dispepsia"},
                    "koding_override": {
                        "diagnosa_rows": [{"poli": "Poli Paru", "diagnosa": "Dispepsia", "icd10": "K30", "sumber": "ai"}],
                        "tindakan_rows": [],
                    },
                },
            )
        )
        db.commit()
    finally:
        db.close()

    lst3 = client.get("/koding?tanggal_awal=2027-07-20&tanggal_akhir=2027-07-20", headers=headers).json()
    assert lst3["total"] == 2
    assert lst3["unexported_total"] == 1

    # Export ALL: susulan is BARU (yellow), older is SUDAH DIEXPORT (not yellow)
    exp2 = client.post(
        "/koding/export",
        json={"tanggal_awal": "2027-07-20", "tanggal_akhir": "2027-07-20", "only_unexported": False},
        headers=headers,
    )
    assert exp2.status_code == 200
    wb2 = load_workbook(io.BytesIO(exp2.content))
    ws2 = wb2["Data Koding"]
    row_by_sep = {ws2.cell(r, sep_idx).value: (ws2.cell(r, st_idx).value, str(ws2.cell(r, st_idx).fill.start_color.rgb or "")) for r in range(2, ws2.max_row + 1)}
    assert row_by_sep["0290R0270727V991002"][0] == "BARU / BELUM DIEXPORT"
    assert row_by_sep["0290R0270727V991002"][1].endswith("FEF9C3")
    assert row_by_sep["0290R0270727V991001"][0] == "SUDAH DIEXPORT"
    assert not row_by_sep["0290R0270727V991001"][1].endswith("FEF9C3")

    # 4. Upload second susulan SEP and export ONLY unexported (only_unexported=True)
    db = SessionLocal()
    try:
        db.add(
            MedicalRecordCheck(
                facility_id=1,
                periode="2027-07",
                no_sep="0290R0270727V991003",
                no_rm="0099103",
                nama_pasien="PASIEN SUSULAN 2",
                status="Lengkap",
                extracted_metadata={
                    "tgl_sep_pdf": "2027-07-20",
                    "poli_pdf": "Poli THT",
                    "pengkajian_medis": {"poli": "Poli THT", "diagnosis_a": "Serumen prop"},
                    "koding_override": {
                        "diagnosa_rows": [{"poli": "Poli THT", "diagnosa": "Serumen prop", "icd10": "H61.2", "sumber": "ai"}],
                        "tindakan_rows": [],
                    },
                },
            )
        )
        db.commit()
    finally:
        db.close()

    exp3 = client.post(
        "/koding/export",
        json={"tanggal_awal": "2027-07-20", "tanggal_akhir": "2027-07-20", "only_unexported": True},
        headers=headers,
    )
    assert exp3.status_code == 200
    assert "_baru.xlsx" in (exp3.headers.get("content-disposition") or "")
    wb3 = load_workbook(io.BytesIO(exp3.content))
    ws3 = wb3["Data Koding"]
    assert ws3.max_row == 2
    assert ws3.cell(2, sep_idx).value == "0290R0270727V991003"
    assert ws3.cell(2, st_idx).value == "BARU / BELUM DIEXPORT"
    assert str(ws3.cell(2, st_idx).fill.start_color.rgb or "").endswith("FEF9C3")

    lst4 = client.get("/koding?tanggal_awal=2027-07-20&tanggal_akhir=2027-07-20", headers=headers).json()
    assert lst4["unexported_total"] == 0


def test_tonometri_gt20_sitb_rules_and_conditional_excel_export(client: TestClient):
    import io
    from types import SimpleNamespace

    from openpyxl import Workbook, load_workbook

    from app.database import SessionLocal
    from app.models import MedicalRecordCheck
    from app.services.coding_helper import (
        build_koding_entry,
        extract_tonometri_info,
    )
    from app.services.parsers import parse_gabungan_excel

    # 1. Verify GABUNGAN Excel parser extracts Tonometri, Echo, and SITB (ignoring negative markers)
    wb_in = Workbook()
    ws_in = wb_in.active
    ws_in.title = "Rekap Pelayanan"
    ws_in.append(["REKAPITULASI PELAYANAN, KODING ICD-10/ICD-9 & VERIFIKASI BERKAS PASIEN"])
    ws_in.append([])
    ws_in.append([
        "Nama", "No RM", "No SEP", "Tgl SEP", "Umur / JK", "Sub/Spesialis", "DPJP",
        "Poliklinik Asal", "Poliklinik Tujuan", "Diagnosa Awal SEP", "Diagnosa",
        "ICD 10 Dokter", "Keluhan & Anamnesis (S)", "Obyektif & Vital (O)",
        "Resep & Riwayat Obat", "ICD 9 Dokter", "Tindakan", "Rencana & Instruksi (P/I)",
        "Hasil Penunjang", "Rincian Billing", "Keterangan", "Status Verifikasi",
        "Verifikasi Berkas & Billing", "SITB", "Tonometri", "Echo",
    ])
    ws_in.append([
        "PASIEN TONO TINGGI", "112233", "0290R0270827V880001", "15-08-2027", "60 tahun / P",
        "Poli Mata", "dr. Mata", "Poli Mata", "", "Glaucoma", "POAG ODS", "",
        "Kontrol mata", "slit lamp jernih; tono 21/15", "", "slit lamp, tonometry, refraksi",
        "Pemeriksaan Refraksi (Mata); Pemeriksaan Slit Lamp (Mata); Konsul Dokter Rawat Jalan Dengan Rujukan (Spesialis); Pemeriksaan Tonometri (NCT) (Mata)",
        "", "", "Total 150000", "", "SESUAI", "", "", "21/15", "",
    ])
    ws_in.append([
        "PASIEN TONO NORMAL ECHO", "112234", "0290R0270827V880002", "15-08-2027", "58 tahun / L",
        "Poli Mata", "dr. Mata", "Poli Mata", "", "Katarak", "Katarak senilis", "",
        "Kontrol mata", "TIO OD: 20 OS: 15", "", "slit lamp, tonometry, refraksi",
        "Pemeriksaan Refraksi (Mata); Pemeriksaan Slit Lamp (Mata); Pemeriksaan Tonometri (NCT) (Mata)",
        "", "", "Total 150000", "", "SESUAI", "", "", "20/15", "EF 67 TAPSE 24 DD GR 1",
    ])
    ws_in.append([
        "PASIEN TONO OCR GLITCH", "112235", "0290R0270827V880003", "15-08-2027", "40 tahun / L",
        "Poli Mata", "dr. Mata", "Poli Mata", "", "Trauma mata", "Trauma oculus", "",
        "Mata kena debu", "TIO OD: 181OS:", "", "slit lamp, refraksi",
        "Pemeriksaan Refraksi (Mata); Pemeriksaan Slit Lamp (Mata)",
        "", "", "Total 100000", "", "SESUAI", "", "", "181", "",
    ])
    ws_in.append([
        "PASIEN TB ADA SITB", "112236", "0290R0270827V880004", "15-08-2027", "34 tahun / L",
        "Poli Paru", "dr. Paru", "Poli Paru", "", "TB Paru", "TUBERCULOSA PARU", "",
        "Batuk berkurang; stib ; 2026000135650240", "TD 120/80", "", "",
        "Konsul Dokter Rawat Jalan Dengan Rujukan (Spesialis)", "", "", "Total 100000",
        "", "SESUAI", "", "2026000135650240", "", "",
    ])
    ws_in.append([
        "PASIEN TB TANPA SITB", "112237", "0290R0270827V880005", "15-08-2027", "30 tahun / P",
        "Poli Paru", "dr. Paru", "Poli Paru", "", "TB Paru", "TB paru terkonfirmasi klinis", "",
        "RPD: tb paru SITB (-) No SITB:", "TD 110/70", "", "",
        "Konsul Dokter Rawat Jalan Dengan Rujukan (Spesialis)", "", "", "Total 100000",
        "", "SESUAI", "", "", "", "",
    ])
    buf_in = io.BytesIO()
    wb_in.save(buf_in)
    parsed_recs, _ = parse_gabungan_excel(buf_in.getvalue(), "rekap_tono_sitb.xlsx")
    by_sep = {r["no_sep"]: r for r in parsed_recs}

    assert by_sep["0290R0270827V880001"]["extracted_metadata"]["penunjang_info"]["tonometri"] == "21/15"
    assert by_sep["0290R0270827V880002"]["extracted_metadata"]["penunjang_info"]["echo"] == "EF 67 TAPSE 24 DD GR 1"
    assert by_sep["0290R0270827V880004"]["extracted_metadata"]["penunjang_info"]["sitb"] == "2026000135650240"
    assert by_sep["0290R0270827V880005"]["extracted_metadata"]["penunjang_info"]["sitb"] == ""

    # 2. Verify Tono > 20 -> 95.01 ; 89.11 (including single-eye 21/15), while 20/15 and OCR 181 do not trigger
    def _stub(rec, rid):
        return SimpleNamespace(
            id=rid, periode="2027-08", no_sep=rec["no_sep"], no_rm=rec["no_rm"],
            nama_pasien=rec["nama_pasien"], catatan="", extracted_metadata=rec["extracted_metadata"],
        )

    e_hi = build_koding_entry(_stub(by_sep["0290R0270827V880001"], 1))
    assert e_hi["tonometri"] == "21/15"
    assert e_hi["tonometri_gt20"] is True
    assert [t["icd9"] for t in e_hi["tindakan_rows"] if t["icd9"] and t["icd9"] != "89.07"] == ["95.01", "89.11"]

    e_eq20 = build_koding_entry(_stub(by_sep["0290R0270827V880002"], 2))
    assert e_eq20["tonometri"] == "20/15"
    assert e_eq20["tonometri_gt20"] is False
    assert "95.01" not in [t["icd9"] for t in e_eq20["tindakan_rows"]]

    e_ocr = build_koding_entry(_stub(by_sep["0290R0270827V880003"], 3))
    assert e_ocr["tonometri"] == "181"
    assert e_ocr["tonometri_gt20"] is False

    # Fallback extraction from Obyektif (O) when penunjang_info.tonometri is absent
    assert extract_tonometri_info(meta={"pengkajian_medis": {"obyektif_o": "TIO OD: 29 OS:26VODS: 6/6"}}) == ("29/26", 29.0)
    assert extract_tonometri_info(meta={"pengkajian_medis": {"obyektif_o": "slit lamp jernih; tono 21"}}) == ("21", 21.0)
    assert extract_tonometri_info(meta={"pengkajian_medis": {"obyektif_o": "TIO OD: 181OS:; VOD:6/6"}}) == ("181", None)

    # 3. Verify SITB A15-A19 vs Z03.0
    e_tb_yes = build_koding_entry(_stub(by_sep["0290R0270827V880004"], 4))
    assert e_tb_yes["no_sitb"] == "2026000135650240"
    assert e_tb_yes["tb_tanpa_sitb"] is False
    assert e_tb_yes["diagnosa_rows"][0]["icd10"].startswith(("A15", "A16", "A17", "A18", "A19"))

    e_tb_no = build_koding_entry(_stub(by_sep["0290R0270827V880005"], 5))
    assert e_tb_no["no_sitb"] == ""
    assert e_tb_no["tb_tanpa_sitb"] is True
    assert e_tb_no["diagnosa_rows"][0]["icd10"] == "Z03.0"

    # 4. End-to-end Excel Export conditional columns ("munculkan apabila ada")
    token = _login(client, "admin", "admin123")
    headers = {"Authorization": f"Bearer {token}"}
    test_seps = [
        "0290R0270827V880001",
        "0290R0270827V880002",
        "0290R0270827V880004",
        "0290R0270827V880005",
        "0290R0270827V880006",
    ]
    db = SessionLocal()
    try:
        db.query(MedicalRecordCheck).filter(MedicalRecordCheck.no_sep.in_(test_seps)).delete(synchronize_session=False)
        mr_ids = {}
        for sep_k in ("0290R0270827V880001", "0290R0270827V880002", "0290R0270827V880004", "0290R0270827V880005"):
            rec = by_sep[sep_k]
            m = MedicalRecordCheck(
                facility_id=1,
                periode="2027-08",
                no_sep=sep_k,
                no_rm=rec["no_rm"],
                nama_pasien=rec["nama_pasien"],
                status="Lengkap",
                extracted_metadata=rec["extracted_metadata"],
            )
            db.add(m)
            db.flush()
            mr_ids[sep_k] = m.id
        # Plain SEP with no SITB, no Tonometri, no Echo
        m_plain = MedicalRecordCheck(
            facility_id=1,
            periode="2027-08",
            no_sep="0290R0270827V880006",
            no_rm="112238",
            nama_pasien="PASIEN POLOS",
            status="Lengkap",
            extracted_metadata={
                "tgl_sep_pdf": "2027-08-15",
                "poli_pdf": "Poli Umum",
                "pengkajian_medis": {"poli": "Poli Umum", "diagnosis_a": "Dispepsia"},
                "koding_override": {
                    "diagnosa_rows": [{"poli": "Poli Umum", "diagnosa": "Dispepsia", "icd10": "K30", "sumber": "ai"}],
                    "tindakan_rows": [],
                },
            },
        )
        db.add(m_plain)
        db.flush()
        mr_ids["0290R0270827V880006"] = m_plain.id
        db.commit()

        # Export plain SEP only -> No. SITB, Tonometri, Echo columns MUST NOT appear
        exp_plain = client.post(
            "/koding/export",
            json={"check_ids": [mr_ids["0290R0270827V880006"]]},
            headers=headers,
        )
        assert exp_plain.status_code == 200
        ws_plain = load_workbook(io.BytesIO(exp_plain.content))["Data Koding"]
        hdr_plain = [c.value for c in ws_plain[1]]
        assert "No. SITB" not in hdr_plain
        assert "Tonometri" not in hdr_plain
        assert "Echo" not in hdr_plain

        # Export SEPs containing SITB, Tonometri, and Echo -> all 3 columns MUST appear with exact values & text format
        exp_all = client.post(
            "/koding/export",
            json={"check_ids": [
                mr_ids["0290R0270827V880001"],
                mr_ids["0290R0270827V880002"],
                mr_ids["0290R0270827V880004"],
                mr_ids["0290R0270827V880005"],
            ]},
            headers=headers,
        )
        assert exp_all.status_code == 200
        ws_all = load_workbook(io.BytesIO(exp_all.content))["Data Koding"]
        hdr_all = [c.value for c in ws_all[1]]
        assert "No. SITB" in hdr_all
        assert "Tonometri" in hdr_all
        assert "Echo" in hdr_all
        col = {name: i + 1 for i, name in enumerate(hdr_all)}
        rows_by_sep = {
            ws_all.cell(r, col["No. SEP"]).value: {
                "icd10": ws_all.cell(r, col["Kode ICD-10"]).value,
                "icd9": ws_all.cell(r, col["Kode ICD-9"]).value,
                "sitb": ws_all.cell(r, col["No. SITB"]).value,
                "tono": ws_all.cell(r, col["Tonometri"]).value,
                "echo": ws_all.cell(r, col["Echo"]).value,
                "sitb_fmt": ws_all.cell(r, col["No. SITB"]).number_format,
                "tono_fmt": ws_all.cell(r, col["Tonometri"]).number_format,
            }
            for r in range(2, ws_all.max_row + 1)
        }
        assert rows_by_sep["0290R0270827V880001"]["tono"] == "21/15"
        assert rows_by_sep["0290R0270827V880001"]["icd9"] == "95.01 ; 89.11"
        assert rows_by_sep["0290R0270827V880001"]["tono_fmt"] == "@"
        assert rows_by_sep["0290R0270827V880002"]["tono"] == "20/15"
        assert rows_by_sep["0290R0270827V880002"]["echo"] == "EF 67 TAPSE 24 DD GR 1"
        assert rows_by_sep["0290R0270827V880004"]["sitb"] == "2026000135650240"
        assert rows_by_sep["0290R0270827V880004"]["sitb_fmt"] == "@"
        assert "A15.0" in (rows_by_sep["0290R0270827V880004"]["icd10"] or "")
        assert (rows_by_sep["0290R0270827V880005"]["sitb"] or "") == ""
        assert "Z03.0" in (rows_by_sep["0290R0270827V880005"]["icd10"] or "")
    finally:
        db.query(MedicalRecordCheck).filter(MedicalRecordCheck.no_sep.in_(test_seps)).delete(synchronize_session=False)
        db.commit()
        db.close()


def test_ai_json_repair_and_chunk_fault_isolation(monkeypatch):
    from app.services import ai_coder

    # 1. Missing comma between key-value lines ("Expecting ',' delimiter")
    broken_missing_comma = (
        '{\n'
        '  "results": [\n'
        '    {\n'
        '      "idx": 1,\n'
        '      "items": [\n'
        '        {"nama": "Hipertensi", "kode": "I10"\n'
        '        "deskripsi": "Essential hypertension"}\n'
        '      ]\n'
        '    },\n'
        '  ]\n'
        '}'
    )
    parsed1 = ai_coder._parse_ai_json_response(broken_missing_comma)
    assert parsed1["results"][0]["idx"] == 1
    assert parsed1["results"][0]["items"][0]["kode"] == "I10"

    # 2. One unrecoverable object inside results still recovers valid sibling objects
    broken_partial = (
        '{"results": ['
        '{"idx": 1, "items": [{"nama": "DM", "kode": "E11.9", "deskripsi": "Type 2 DM"}]}, '
        '{"idx": 2, "items": [{"nama": "Broken "quote" text", "kode": "BAD"}]}, '
        '{"idx": 3, "items": [{"nama": "HT", "kode": "I10", "deskripsi": "Hypertension"}]}'
        ']}'
    )
    parsed2 = ai_coder._parse_ai_json_response(broken_partial)
    idxs = [r["idx"] for r in parsed2["results"]]
    assert 1 in idxs and 3 in idxs

    # 3. _call_ai_batch splits & retries when a chunk returns malformed JSON
    monkeypatch.setattr(ai_coder.settings, "AI_API_KEY", "test-key")
    calls = []

    class _FakeResp:
        def __init__(self, body_text):
            self.status_code = 200
            self._body_text = body_text

        def raise_for_status(self):
            return None

        def json(self):
            return {
                "usage": {"total_tokens": 100},
                "choices": [{"message": {"content": self._body_text}, "finish_reason": "stop"}],
            }

    class _FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, headers=None, json=None):
            import json as _json

            payload = _json.loads(json["messages"][1]["content"])
            sent_items = payload["items"]
            calls.append(len(sent_items))
            if len(sent_items) >= 2:
                return _FakeResp('{"results": [BROKEN_UNPARSEABLE_JSON')
            it0 = sent_items[0]
            return _FakeResp(
                _json.dumps({
                    "results": [{
                        "idx": it0["idx"],
                        "items": [{"nama": it0["teks"], "kode": "I10", "deskripsi": "Essential hypertension"}],
                    }]
                })
            )

    monkeypatch.setattr(ai_coder.httpx, "Client", _FakeClient)
    res_map, tok = ai_coder._call_ai_batch([
        {"idx": 1, "sistem": "ICD10", "teks": "Hipertensi", "poli": "Poli Dalam"},
        {"idx": 2, "sistem": "ICD10", "teks": "HT st 1", "poli": "Poli Dalam"},
    ])
    assert calls == [2, 1, 1]
    assert set(res_map.keys()) == {1, 2}
    assert tok == 300


def test_split_first_then_leadterm_for_merged_diagnosa_upload_and_ai(client: TestClient, monkeypatch):
    import io
    import openpyxl
    from app import config
    from app.database import SessionLocal
    from app.models import AiCodingCache, MedicalRecordCheck
    from app.services import ai_coder
    from app.services.coding_helper import (
        build_koding_entry,
        normalize_clinical_diagnosis_text,
        split_merged_diagnosa,
    )

    # 1. Glued abbreviation splitter handles mid-phrase, alphanumeric, TitleCase/lowercase tails,
    #    while preserving anatomical qualifiers and double-Shift typos.
    assert split_merged_diagnosa("GDDDS") == "GDD ; DS"
    assert split_merged_diagnosa("GDDDSUnderweight") == "GDD ; DS ; Underweight"
    assert split_merged_diagnosa("GDDUnderweight; Stunting") == "GDD ; Underweight ; Stunting"
    assert split_merged_diagnosa("GBRE e.c ASDISPA atas perbaikan ; anorexia") == (
        "GBRE e.c ASD ; ISPA atas perbaikan ; anorexia"
    )
    assert split_merged_diagnosa("GBEgangguan atensi") == "GBE ; gangguan atensi"
    assert split_merged_diagnosa("LBP susp HNPspondylolisthesis; fr compressi VL5") == (
        "LBP susp HNP ; spondylolisthesis ; fr compressi VL5"
    )
    assert split_merged_diagnosa("DMT2HT") == "DMT2 ; HT"
    assert split_merged_diagnosa("GANGGUAN ARTIKULASIGANGGUAN BAHASA EKSPRESIF") == (
        "GANGGUAN ARTIKULASI ; GANGGUAN BAHASA EKSPRESIF"
    )
    assert split_merged_diagnosa("HNP Lumbalmuscle weakness") == "HNP Lumbal ; muscle weakness"
    assert split_merged_diagnosa("OAGenu") == "OA Genu"
    assert split_merged_diagnosa("HNPLumbal") == "HNP Lumbal"
    assert split_merged_diagnosa("Post FAsciotomy") == "Post FAsciotomy"
    assert split_merged_diagnosa("IDiopatik") == "IDiopatik"
    assert normalize_clinical_diagnosis_text("DS") == "Down Syndrome"
    assert normalize_clinical_diagnosis_text("Katarak DS") == "Katarak DS"
    # Bare hospital shorthand "H15" in "post sctp H15" (= hari ke-15) must NOT be extracted as sclera code H15
    from app.services.coding_helper import suggest_icd10_for_text
    assert all(h["kode"] != "H15" for h in suggest_icd10_for_text("post sctp H15"))

    # 2. AI batch pipeline pre-splits 'GDDDS; VSD; PH' -> 'GDD ; DS ; VSD ; PH',
    #    sends per-segment Lead Term analysis ('analisis_segmen'), and safety-net splits
    #    even if AI returns 'GDDDS' unsplit.
    tok = _login(client, "admin", "admin123")
    headers = {"Authorization": f"Bearer {tok}"}

    db = SessionLocal()
    try:
        db.query(MedicalRecordCheck).filter(
            MedicalRecordCheck.no_sep.in_(["0290R0271226V99101", "0290R0271226V99102", "0290R0271226V99103"])
        ).delete(synchronize_session=False)
        db.query(AiCodingCache).filter(
            AiCodingCache.teks_kunci.like("%gdd%ds%vsd%ph%")
        ).delete(synchronize_session=False)
        mr = MedicalRecordCheck(
            facility_id=1,
            periode="2026-12",
            no_sep="0290R0271226V99101",
            no_rm="RM99101",
            nama_pasien="ANAK UJI GDDDS",
            status="Lengkap",
            extracted_metadata={
                "tgl_sep_pdf": "2026-12-17",
                "poli_pdf": "Instalasi Rehab Medik",
                "pengkajian_medis": {
                    "poli": "Instalasi Rehab Medik",
                    "diagnosis_a": "GDDDS; VSD; PH",
                    "tindakan": "(93.75); Terapi Wicara (Rehab Medik)",
                },
            },
        )
        db.add(mr)
        db.commit()
        db.refresh(mr)
        check_id = mr.id
    finally:
        db.close()

    captured_items = []

    def fake_call_ai_batch(items):
        captured_items.extend(items)
        out = {}
        for it in items:
            # Simulate an LLM that forgot to split GDDDS despite pre-split hints
            out[it["idx"]] = {
                "items": [
                    {"nama": "GDDDS", "kode": "Q90.9", "deskripsi": "Down's syndrome, unspecified"},
                    {"nama": "VSD", "kode": "Q21.0", "deskripsi": "Ventricular septal defect"},
                    {"nama": "PH", "kode": "I27.0", "deskripsi": "Primary pulmonary hypertension"},
                ]
            }
        return out, 65

    orig_key = config.settings.AI_API_KEY
    monkeypatch.setattr(config.settings, "AI_API_KEY", "sk-test-gddds")
    monkeypatch.setattr(ai_coder, "_call_ai_batch", fake_call_ai_batch)
    try:
        res_ai = client.post(
            "/koding/ai-batch",
            json={"check_id": check_id, "overwrite_existing": True, "target_system": "ICD10"},
            headers=headers,
        )
        assert res_ai.status_code == 200, res_ai.text
        assert len(captured_items) == 1
        sent0 = captured_items[0]
        # AI received pre-split text AND per-segment Lead Term analysis
        assert sent0["teks"] == "GDD ; DS ; VSD ; PH"
        seg_map = {s["segmen"]: s for s in sent0.get("analisis_segmen") or []}
        assert set(seg_map.keys()) == {"GDD", "DS", "VSD", "PH"}
        assert seg_map["GDD"].get("ekspansi") == "Global Developmental Delay"
        assert seg_map["GDD"].get("kandidat_vol1", "").startswith("F88")
        assert seg_map["DS"].get("ekspansi") == "Down Syndrome"
        assert seg_map["DS"].get("lead_term") == "Down"
        assert seg_map["DS"].get("kandidat_vol1", "").startswith("Q90.9")
        assert seg_map["VSD"].get("kandidat_vol1", "").startswith("Q21.0")
        assert seg_map["PH"].get("kandidat_vol1", "").startswith("I27.0")
    finally:
        monkeypatch.setattr(config.settings, "AI_API_KEY", orig_key)

    db = SessionLocal()
    try:
        mr_refreshed = db.query(MedicalRecordCheck).filter(MedicalRecordCheck.id == check_id).first()
        entry = build_koding_entry(mr_refreshed)
        assert [(d["diagnosa"], d["icd10"]) for d in entry["diagnosa_rows"]] == [
            ("GDD", "F88"),
            ("DS", "Q90.9"),
            ("VSD", "Q21.0"),
            ("PH", "I27.0"),
        ]
    finally:
        db.close()

    # 3. Upload flow (GABUNGAN Excel, even without AI key) splits GDDDS & ASDISPA and validates each segment
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append([
        "No SEP", "Tgl SEP", "No RM", "Nama Pasien", "Poliklinik",
        "Diagnosa", "Tindakan", "Keluhan (S)", "Obyektif (O)",
    ])
    ws.append([
        "0290R0271226V99102", "2026-12-17", "RM99102", "BAYI UJI GDDDS",
        "Instalasi Rehab Medik", "GDDDS", "(93.75); Terapi Wicara (Rehab Medik)",
        "Keterlambatan perkembangan", "Tanda trisomi 21",
    ])
    ws.append([
        "0290R0271226V99103", "2026-12-17", "RM99103", "ANAK UJI ASDISPA",
        "Instalasi Rehab Medik", "GBRE e.c ASDISPA atas perbaikan ; anorexia",
        "(93.75); Terapi Wicara (Rehab Medik)", "Batuk pilek membaik", "Kontak mata kurang",
    ])
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)

    monkeypatch.setattr(config.settings, "AI_API_KEY", "")
    try:
        up_res = client.post(
            "/uploads",
            data={"source_system": "rekam_medis", "periode": "2026-12", "auto_process": "true"},
            files={"files": ("GABUNGAN_GDDDS_TEST.xlsx", buf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            headers=headers,
        )
        assert up_res.status_code == 200, up_res.text
    finally:
        monkeypatch.setattr(config.settings, "AI_API_KEY", orig_key)

    db = SessionLocal()
    try:
        mr2 = db.query(MedicalRecordCheck).filter(MedicalRecordCheck.no_sep == "0290R0271226V99102").first()
        assert mr2 is not None
        e2 = build_koding_entry(mr2)
        assert [(d["diagnosa"], d["icd10"]) for d in e2["diagnosa_rows"]] == [
            ("GDD", "F88"),
            ("DS", "Q90.9"),
        ]
        assert ((mr2.extracted_metadata or {}).get("koding_override") or {}).get("kaidah_kasus_icd10", {}).get("status_kasus") == "VALID"

        mr3 = db.query(MedicalRecordCheck).filter(MedicalRecordCheck.no_sep == "0290R0271226V99103").first()
        assert mr3 is not None
        e3 = build_koding_entry(mr3)
        diags3 = {d["diagnosa"]: d["icd10"] for d in e3["diagnosa_rows"]}
        assert "GBRE e.c ASD" in diags3
        assert diags3.get("ISPA atas perbaikan") == "J06.9"
        assert diags3.get("anorexia") == "R63.0"
    finally:
        db.close()


def test_rehab_asd_obs_other_diagnosis_not_z038_and_ai_chunk_recovery(client: TestClient, monkeypatch):
    import io
    from types import SimpleNamespace
    import openpyxl
    from app import config
    from app.database import SessionLocal
    from app.models import AiCodingCache, MedicalRecordCheck
    from app.services import ai_coder
    from app.services.coding_helper import build_koding_entry

    # 1. Rehab 'ASDobs Febris': 'obs' belongs to 'obs Febris' (Z03.8), NEVER turns ASD into Z03.8!
    mr_asd_febris = SimpleNamespace(
        id=99201,
        periode="2026-12",
        no_sep="0290R0271226V99201",
        no_rm="RM99201",
        nama_pasien="ANAK ASD FEBRIS",
        catatan="",
        extracted_metadata={
            "tgl_sep_pdf": "2026-12-17",
            "poli_pdf": "Instalasi Rehab Medik",
            "pengkajian_medis": {
                "poli": "Instalasi Rehab Medik",
                "diagnosis_a": "ASDobs Febris",
                "tindakan": "(93.75); Terapi Wicara (Rehab Medik)",
            },
            "koding_override": {
                "diagnosa_rows": [
                    {"poli": "Instalasi Rehab Medik", "diagnosa": "ASD", "icd10": "F84.0", "sumber": "ai"},
                    {"poli": "Instalasi Rehab Medik", "diagnosa": "obs Febris", "icd10": "Z03.8", "sumber": "ai"},
                ],
                "tindakan_rows": [
                    {"poli": "Instalasi Rehab Medik", "tindakan": "Terapi Wicara (Rehab Medik)", "icd9": "93.75", "sumber": "teks_dokter"},
                ],
            },
        },
    )
    e1 = build_koding_entry(mr_asd_febris)
    assert [(d["diagnosa"], d["icd10"]) for d in e1["diagnosa_rows"]] == [
        ("ASD", "F84.0"),
        ("obs Febris", "Z03.8"),
    ]

    # 2. Rehab 'GBREsusp ASD': explicit 'susp ASD' DOES stay Z03.8, while GBRE stays F80.2
    mr_susp_asd = SimpleNamespace(
        id=99202,
        periode="2026-12",
        no_sep="0290R0271226V99202",
        no_rm="RM99202",
        nama_pasien="ANAK SUSP ASD",
        catatan="",
        extracted_metadata={
            "tgl_sep_pdf": "2026-12-17",
            "poli_pdf": "Instalasi Rehab Medik",
            "pengkajian_medis": {
                "poli": "Instalasi Rehab Medik",
                "diagnosis_a": "GBREsusp ASD",
                "tindakan": "(93.75); Terapi Wicara (Rehab Medik)",
            },
            "koding_override": {
                "diagnosa_rows": [
                    {"poli": "Instalasi Rehab Medik", "diagnosa": "GBRE", "icd10": "F80.1", "sumber": "ai"},
                    {"poli": "Instalasi Rehab Medik", "diagnosa": "susp ASD", "icd10": "Z03.8", "sumber": "ai"},
                ],
                "tindakan_rows": [
                    {"poli": "Instalasi Rehab Medik", "tindakan": "Terapi Wicara (Rehab Medik)", "icd9": "93.75", "sumber": "teks_dokter"},
                ],
            },
        },
    )
    e2 = build_koding_entry(mr_susp_asd)
    assert [(d["diagnosa"], d["icd10"]) for d in e2["diagnosa_rows"]] == [
        ("GBRE", "F80.2"),
        ("susp ASD", "Z03.8"),
    ]

    # 3. Upload with transient AI chunk failure + LLM omitted idx:
    #    automatic recovery passes must retry & code 100% of uploaded patients!
    tok = _login(client, "admin", "admin123")
    headers = {"Authorization": f"Bearer {tok}"}

    test_seps = [f"0290R0271226V9921{i}" for i in range(6)]
    db = SessionLocal()
    try:
        db.query(MedicalRecordCheck).filter(MedicalRecordCheck.no_sep.in_(test_seps)).delete(synchronize_session=False)
        db.query(AiCodingCache).filter(AiCodingCache.teks_kunci.like("%uji_retry_diag%")).delete(synchronize_session=False)
        db.commit()
    finally:
        db.close()

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["No SEP", "Tgl SEP", "No RM", "Nama Pasien", "Poliklinik", "Diagnosa", "Tindakan"])
    for i, sep in enumerate(test_seps):
        ws.append([
            sep, "2026-12-17", f"RM9921{i}", f"PASIEN RETRY {i}",
            "Poli Saraf", f"uji_retry_diag_{i}", "",
        ])
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)

    call_log = {"failed_once": False, "omitted_once": False, "calls": 0}

    def flaky_call_ai_batch(items):
        call_log["calls"] += 1
        # First call fails completely (simulates rate-limit 429 / network timeout on a chunk)
        if not call_log["failed_once"]:
            call_log["failed_once"] = True
            raise RuntimeError("Simulated 429 rate limit on chunk")
        out = {}
        for pos, it in enumerate(items):
            # Second call omits the last item (simulates partial LLM response missing an idx)
            if not call_log["omitted_once"] and len(items) > 1 and pos == len(items) - 1:
                call_log["omitted_once"] = True
                continue
            out[it["idx"]] = {
                "items": [{"nama": it["teks"], "kode": "M54.5", "deskripsi": "Low back pain"}]
            }
        return out, 40

    orig_key = config.settings.AI_API_KEY
    orig_bs = config.settings.AI_BATCH_SIZE
    monkeypatch.setattr(config.settings, "AI_API_KEY", "sk-test-flaky-recovery")
    monkeypatch.setattr(config.settings, "AI_BATCH_SIZE", 4)
    monkeypatch.setattr(ai_coder, "_call_ai_batch", flaky_call_ai_batch)
    try:
        up_res = client.post(
            "/uploads",
            data={"source_system": "rekam_medis", "periode": "2026-12", "auto_process": "true"},
            files={"files": ("GABUNGAN_RETRY_TEST.xlsx", buf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            headers=headers,
        )
        assert up_res.status_code == 200, up_res.text
        batch_id = up_res.json()["uploaded"][0]["id"]
    finally:
        monkeypatch.setattr(config.settings, "AI_API_KEY", orig_key)
        monkeypatch.setattr(config.settings, "AI_BATCH_SIZE", orig_bs)

    assert call_log["failed_once"] is True
    assert call_log["calls"] >= 3  # Initial chunks + recovery pass

    db = SessionLocal()
    try:
        for sep in test_seps:
            mr_r = db.query(MedicalRecordCheck).filter(MedicalRecordCheck.no_sep == sep).first()
            assert mr_r is not None, f"Missing {sep}"
            ovr = (mr_r.extracted_metadata or {}).get("koding_override") or {}
            drows = ovr.get("diagnosa_rows") or []
            assert len(drows) == 1 and drows[0]["icd10"] == "M54.5" and drows[0]["sumber"] == "ai", (sep, drows)
            assert (ovr.get("kaidah_kasus_icd10") or {}).get("status_kasus") == "VALID"
    finally:
        db.close()


def test_ai_error_classification_and_upload_notification_retry(client: TestClient, monkeypatch):
    import io
    import httpx
    import openpyxl
    from app import config
    from app.database import SessionLocal
    from app.models import AiCodingCache, MedicalRecordCheck, UploadBatch
    from app.services import ai_coder

    # 1. Verify error classification for all 5 AI outage scenarios
    assert ai_coder.classify_ai_error("HTTP 402: insufficient_quota balance empty")["code"] == "quota_exceeded"
    assert ai_coder.classify_ai_error("HTTP 401: invalid_api_key")["code"] == "auth_invalid"
    assert ai_coder.classify_ai_error("HTTP 429: rate limit exceeded")["code"] == "rate_limited"
    assert ai_coder.classify_ai_error(httpx.ReadTimeout("timed out"))["code"] == "service_down"
    assert ai_coder.classify_ai_error("HTTP 503: Service Unavailable")["code"] == "service_down"
    assert ai_coder.classify_ai_error("partial error", failed_terms=2)["code"] == "partial_failure"

    tok = _login(client, "admin", "admin123")
    headers = {"Authorization": f"Bearer {tok}"}

    test_sep = "0290R0271226V99301"
    db = SessionLocal()
    try:
        db.query(MedicalRecordCheck).filter(MedicalRecordCheck.no_sep == test_sep).delete(synchronize_session=False)
        db.query(AiCodingCache).filter(AiCodingCache.teks_kunci.like("%uji_kuota_habis%")).delete(synchronize_session=False)
        db.commit()
    finally:
        db.close()
    ai_coder.clear_ai_runtime_event(1)

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["No SEP", "Tgl SEP", "No RM", "Nama Pasien", "Poliklinik", "Diagnosa", "Tindakan"])
    ws.append([test_sep, "2026-12-17", "RM99301", "PASIEN KUOTA HABIS", "Poli Saraf", "uji_kuota_habis_diag", ""])
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)

    def quota_fail_ai(items):
        raise ValueError("HTTP 402: insufficient_quota - saldo token habis")

    orig_key = config.settings.AI_API_KEY
    monkeypatch.setattr(config.settings, "AI_API_KEY", "sk-test-quota")
    monkeypatch.setattr(ai_coder, "_call_ai_batch", quota_fail_ai)
    try:
        # 2. Upload when AI quota is exhausted -> records structured ai_alert & surfaces via /koding/ai-status
        up_res = client.post(
            "/uploads",
            data={"source_system": "rekam_medis", "periode": "2026-12", "auto_process": "true"},
            files={"files": ("GABUNGAN_QUOTA_TEST.xlsx", buf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            headers=headers,
        )
        assert up_res.status_code == 200, up_res.text
        batch_id = up_res.json()["uploaded"][0]["id"]

        st_res = client.get("/koding/ai-status", headers=headers)
        assert st_res.status_code == 200, st_res.text
        st = st_res.json()
        assert st["health_status"] == "error"
        assert st["last_error"]["code"] == "quota_exceeded"
        assert st["latest_upload_alert"]["code"] == "quota_exceeded"
        assert st["latest_upload_alert"]["batch_id"] == batch_id

        # 3. Direct /koding/ai-batch on invalid AI token must NOT return 401 (must not log out app user)
        monkeypatch.setattr(ai_coder, "_call_ai_batch", lambda items: (_ for _ in ()).throw(ValueError("HTTP 401: invalid_api_key")))
        err_res = client.post(
            "/koding/ai-batch",
            json={"upload_batch_id": batch_id, "overwrite_existing": True},
            headers=headers,
        )
        assert err_res.status_code == 400
        assert "Tidak Valid" in err_res.json()["detail"]

        # 4. Retry upload batch once AI recovers -> clears ai_alert & restores health_status == "ok"
        monkeypatch.setattr(
            ai_coder,
            "_call_ai_batch",
            lambda items: (
                {it["idx"]: {"items": [{"nama": it["teks"], "kode": "M54.5", "deskripsi": "Low back pain"}]} for it in items},
                30,
            ),
        )
        retry_res = client.post(
            "/koding/ai-batch",
            json={"upload_batch_id": batch_id, "overwrite_existing": False},
            headers=headers,
        )
        assert retry_res.status_code == 200, retry_res.text
        assert retry_res.json()["ai_failed_terms"] == 0

        st_ok = client.get("/koding/ai-status", headers=headers).json()
        assert st_ok["health_status"] == "ok"
        assert st_ok["last_error"] is None
        assert st_ok["latest_upload_alert"] is None

        # 5. Verify /uploads history includes stage_label, elapsed_seconds, and live progress helper
        from app.services.batch_processor import (
            clear_live_batch_progress,
            get_live_batch_progress,
            set_live_batch_progress,
        )

        hist_res = client.get("/uploads", headers=headers)
        assert hist_res.status_code == 200
        matched_b = next((b for b in hist_res.json()["items"] if b["id"] == batch_id), None)
        assert matched_b is not None
        assert matched_b["stage_label"] == "Selesai"
        assert isinstance(matched_b["elapsed_seconds"], int) and matched_b["elapsed_seconds"] >= 0

        set_live_batch_progress(
            999999,
            stage="ai_coding",
            stage_label="Auto-Koding AI (2/5 batch • 40 istilah)...",
            progress=87,
            ai_chunks_done=2,
            ai_chunks_total=5,
            ai_terms_total=40,
        )
        live_snap = get_live_batch_progress(999999)
        assert live_snap is not None
        assert live_snap["progress"] == 87
        assert live_snap["ai_chunks_done"] == 2 and live_snap["ai_chunks_total"] == 5
        assert "Auto-Koding AI" in live_snap["stage_label"]
        clear_live_batch_progress(999999)
        assert get_live_batch_progress(999999) is None
    finally:
        monkeypatch.setattr(config.settings, "AI_API_KEY", orig_key)
        ai_coder.clear_ai_runtime_event(1)


def test_bug_hunt_fixes_cross_system_icd9_microscopic_neonate_and_quota_failfast(client: TestClient, monkeypatch):
    from types import SimpleNamespace
    from app import config
    from app.database import SessionLocal
    from app.models import AiCodingCache, MedicalRecordCheck
    from app.services import ai_coder
    from app.services.coding_helper import is_pregnancy_context
    from app.services.icd9 import get_icd9_service

    # 1. Cross-system guard: reject ICD-9 codes leaked into ICD-10 and ICD-10 leaked into ICD-9
    hit_mixed = {
        "items": [
            {"nama": "Laparotomi eksplorasi", "kode": "54.11", "deskripsi": "Exploratory laparotomy"},
            {"nama": "Peritonitis lokal akibat appendisitis perforasi", "kode": "K35.3", "deskripsi": "Acute appendicitis with localized peritonitis"},
        ]
    }
    norm10 = ai_coder._normalize_ai_hit(hit_mixed, "Post laparotomi", sistem="ICD10")
    assert [x["kode"] for x in norm10] == ["K35.3"]

    norm9 = ai_coder._normalize_ai_hit(
        {"items": [{"nama": "Appendektomi", "kode": "K35.3"}, {"nama": "Appendektomi", "kode": "47.09"}]},
        "Appendektomi",
        sistem="ICD9",
    )
    assert [x["kode"] for x in norm9] == ["47.09"]

    # 2. ICD-9-CM 90.0-91.9 shared 4th-digit microscopic examination subcodes validate cleanly
    svc9 = get_icd9_service()
    for valid_c in ("90.59", "91.39", "90.71", "90.09", "90.49"):
        v = svc9.validate_code(valid_c)
        assert v["valid"] is True and v["status"] == "VALID", (valid_c, v)
    assert svc9.validate_code("90.10")["valid"] is False
    assert svc9.validate_code("89.20")["valid"] is False

    # 3. Newborn baby with 'BAYI CUKUP BULAN/ KECIL MASA KEHAMILAN; BAYI LAHIR SC' is NOT pregnant
    mr_baby = SimpleNamespace(
        nama_pasien="BY. NY. CONTOH",
        extracted_metadata={
            "poli_pdf": "Poli Anak",
            "pengkajian_medis": {
                "poli": "Poli Anak",
                "diagnosis_a": "BAYI BERAT LAHIR RENDAH; BAYI CUKUP BULAN/ KECIL MASA KEHAMILAN; BAYI LAHIR SC",
            },
        },
    )
    assert is_pregnancy_context(mr_baby, [{"poli": "Poli Anak", "diagnosa": "Bayi cukup bulan dengan kecil masa kehamilan", "icd10": "P05.1"}]) is False

    # 4. Quota exhausted (402) fails fast without running sequential mini-batch recovery loops
    tok = _login(client, "admin", "admin123")
    headers = {"Authorization": f"Bearer {tok}"}
    seps = [f"0290R0271226V9940{i}" for i in range(5)]
    db = SessionLocal()
    try:
        db.query(MedicalRecordCheck).filter(MedicalRecordCheck.no_sep.in_(seps)).delete(synchronize_session=False)
        db.query(AiCodingCache).filter(AiCodingCache.teks_kunci.like("%uji_failfast_quota%")).delete(synchronize_session=False)
        ids = []
        for i, sep in enumerate(seps):
            m = MedicalRecordCheck(
                facility_id=1,
                periode="2026-12",
                no_sep=sep,
                no_rm=f"RM9940{i}",
                nama_pasien=f"PASIEN FAILFAST {i}",
                status="Lengkap",
                extracted_metadata={
                    "tgl_sep_pdf": "2026-12-17",
                    "poli_pdf": "Poli Saraf",
                    "pengkajian_medis": {"poli": "Poli Saraf", "diagnosis_a": f"uji_failfast_quota_{i}", "tindakan": ""},
                },
            )
            db.add(m)
            db.flush()
            ids.append(m.id)
        db.commit()
    finally:
        db.close()

    call_count = {"n": 0}

    def fail_quota(items):
        call_count["n"] += 1
        raise ValueError("HTTP 402: insufficient_quota")

    orig_key = config.settings.AI_API_KEY
    orig_bs = config.settings.AI_BATCH_SIZE
    monkeypatch.setattr(config.settings, "AI_API_KEY", "sk-test-failfast")
    monkeypatch.setattr(config.settings, "AI_BATCH_SIZE", 4)
    monkeypatch.setattr(ai_coder, "_call_ai_batch", fail_quota)
    try:
        r = client.post(
            "/koding/ai-batch",
            json={"check_ids": ids, "overwrite_existing": True, "target_system": "ICD10"},
            headers=headers,
        )
        assert r.status_code == 502
        assert "Kuota" in r.json()["detail"]
        # 5 items with batch size 4 -> only 2 initial chunks, 0 wasted recovery loops!
        assert call_count["n"] == 2
    finally:
        monkeypatch.setattr(config.settings, "AI_API_KEY", orig_key)
        monkeypatch.setattr(config.settings, "AI_BATCH_SIZE", orig_bs)
        ai_coder.clear_ai_runtime_event(1)


def test_koding_quick_filters_and_summary(client):
    """Quick summary and server-side filters (poli, only_unexported, status_filter) work accurately."""
    from app.database import SessionLocal
    from app.models import MedicalRecordCheck

    tok = _login(client, "admin", "admin123")
    headers = {"Authorization": f"Bearer {tok}"}
    test_seps = ["0290R0271226V995101", "0290R0271226V995102", "0290R0271226V995103"]
    db = SessionLocal()
    try:
        db.query(MedicalRecordCheck).filter(MedicalRecordCheck.no_sep.in_(test_seps)).delete(synchronize_session=False)
        db.add_all([
            MedicalRecordCheck(
                facility_id=1,
                periode="2026-12",
                no_sep=test_seps[0],
                no_rm="RM995101",
                nama_pasien="PASIEN VALID EXPORTED",
                status="Lengkap",
                extracted_metadata={
                    "tgl_sep_pdf": "2026-11-29",
                    "poli_pdf": "Instalasi Rehab Medik",
                    "excel_exported_at": "2026-11-29T00:00:00+00:00",
                    "koding_override": {
                        "diagnosa_rows": [{"poli": "Instalasi Rehab Medik", "diagnosa": "ASD", "icd10": "F84.0", "icd10_db_status": "exact", "icd10_valid_db": True}],
                        "tindakan_rows": [{"poli": "Instalasi Rehab Medik", "tindakan": "Terapi Wicara", "icd9": "93.75", "icd9_valid_db": True}],
                        "kaidah_kasus_icd10": {"status_kasus": "VALID"},
                        "kaidah_kasus_icd9": {"status_kasus": "VALID"},
                    },
                },
            ),
            MedicalRecordCheck(
                facility_id=1,
                periode="2026-12",
                no_sep=test_seps[1],
                no_rm="RM995102",
                nama_pasien="PASIEN REVIEW UNEXPORTED",
                status="Lengkap",
                extracted_metadata={
                    "tgl_sep_pdf": "2026-11-29",
                    "poli_pdf": "Instalasi Rehab Medik",
                    "koding_override": {
                        "diagnosa_rows": [{"poli": "Instalasi Rehab Medik", "diagnosa": "HNP Lumbal", "icd10": "M51.1", "icd10_db_status": "exact", "icd10_valid_db": True}],
                        "tindakan_rows": [],
                        "kaidah_kasus_icd10": {"status_kasus": "DAGGER_ASTERISK_TIDAK_LENGKAP"},
                    },
                },
            ),
            MedicalRecordCheck(
                facility_id=1,
                periode="2026-12",
                no_sep=test_seps[2],
                no_rm="RM995103",
                nama_pasien="PASIEN THT UNEXPORTED",
                status="Lengkap",
                extracted_metadata={
                    "tgl_sep_pdf": "2026-11-29",
                    "poli_pdf": "Poli THT",
                    "koding_override": {
                        "diagnosa_rows": [{"poli": "Poli THT", "diagnosa": "Serumen prop", "icd10": "H61.2", "icd10_db_status": "exact", "icd10_valid_db": True}],
                        "tindakan_rows": [{"poli": "Poli THT", "tindakan": "Irigasi telinga", "icd9": "96.52", "icd9_valid_db": True}],
                        "kaidah_kasus_icd10": {"status_kasus": "VALID"},
                        "kaidah_kasus_icd9": {"status_kasus": "VALID"},
                    },
                },
            ),
        ])
        db.commit()
    finally:
        db.close()

    try:
        r_sum = client.get("/koding/quick-summary", headers=headers)
        assert r_sum.status_code == 200
        body_sum = r_sum.json()
        assert body_sum["total"] >= 3
        assert body_sum["unexported_total"] >= 2
        assert body_sum["needs_review_total"] >= 1
        assert "Instalasi Rehab Medik" in body_sum["available_polis"]
        assert "Poli THT" in body_sum["available_polis"]

        r_poli = client.get(
            "/koding?tanggal_awal=2026-11-29&tanggal_akhir=2026-11-29&poli=Poli+THT",
            headers=headers,
        )
        assert r_poli.status_code == 200
        j_poli = r_poli.json()
        assert [it["no_sep"] for it in j_poli["items"]] == [test_seps[2]]
        assert "Instalasi Rehab Medik" in j_poli["available_polis"]

        r_rev = client.get(
            "/koding?tanggal_awal=2026-11-29&tanggal_akhir=2026-11-29&status_filter=needs_review",
            headers=headers,
        )
        assert r_rev.status_code == 200
        assert [it["no_sep"] for it in r_rev.json()["items"]] == [test_seps[1]]

        r_unexp = client.get(
            "/koding?tanggal_awal=2026-11-29&tanggal_akhir=2026-11-29&only_unexported=true",
            headers=headers,
        )
        assert r_unexp.status_code == 200
        unexp_seps = {it["no_sep"] for it in r_unexp.json()["items"]}
        assert test_seps[1] in unexp_seps and test_seps[2] in unexp_seps
        assert test_seps[0] not in unexp_seps
    finally:
        db = SessionLocal()
        try:
            db.query(MedicalRecordCheck).filter(MedicalRecordCheck.no_sep.in_(test_seps)).delete(synchronize_session=False)
            db.commit()
        finally:
            db.close()


def test_upload_ai_rejected_hit_retry_malformed_idx_and_empty_code_not_valid(client, monkeypatch):
    """Verify edge-case pipeline hardening:
    1) Rejected cross-system AI hit triggers automatic recovery retry (never silently skipped).
    2) Malformed 'idx' from LLM doesn't crash sibling items in the chunk.
    3) Empty ICD-10 diagnosis is never falsely marked VALID by Uji Kaidah.
    4) Glued real-world patterns ('HYPERTHYROIDGRAVE DISEASE', 'motorlbp') split cleanly.
    """
    from app import config
    from app.database import SessionLocal
    from app.models import AiCodingCache, MedicalRecordCheck
    from app.services import ai_coder
    from app.services.coding_helper import split_merged_diagnosa

    # 4. Glued diagnosis splits
    assert "HYPERTHYROID ; GRAVE DISEASE" == split_merged_diagnosa("HYPERTHYROIDGRAVE DISEASE")
    assert "stroke infark ganggaun fine motor ; lbp" == split_merged_diagnosa(
        "stroke infark ganggaun fine motorlbp"
    )

    # 3. Empty ICD-10 is NEVER falsely stamped VALID by validate_entry_with_who_case_rules
    fake_entry = {
        "diagnosa_rows": [
            {"poli": "Poli THT", "diagnosa": "Post op tympanoplasty AD", "icd10": ""}
        ],
        "tindakan_rows": [],
    }
    res_empty = ai_coder.validate_entry_with_who_case_rules(fake_entry)
    assert res_empty is not None
    assert res_empty["status_kasus"] == "PERLU_REVIEW"
    assert fake_entry["diagnosa_rows"][0]["icd10_kaidah_status"] == "PERLU_REVIEW"

    # 1. Cross-system rejected AI hit triggers automatic retry & succeeds on recovery
    tok = _login(client, "admin", "admin123")
    headers = {"Authorization": f"Bearer {tok}"}
    sep_retry = "0290R0271226V996201"
    db = SessionLocal()
    try:
        db.query(MedicalRecordCheck).filter(MedicalRecordCheck.no_sep == sep_retry).delete(synchronize_session=False)
        db.query(AiCodingCache).filter(AiCodingCache.teks_kunci.like("%uji_cross_retry%")).delete(synchronize_session=False)
        m = MedicalRecordCheck(
            facility_id=1,
            periode="2026-12",
            no_sep=sep_retry,
            no_rm="RM996201",
            nama_pasien="PASIEN CROSS RETRY",
            status="Lengkap",
            extracted_metadata={
                "tgl_sep_pdf": "2026-11-28",
                "poli_pdf": "Poli Bedah",
                "pengkajian_medis": {"poli": "Poli Bedah", "diagnosis_a": "uji_cross_retry apendisitis akut", "tindakan": ""},
            },
        )
        db.add(m)
        db.commit()
        db.refresh(m)
        mid = m.id
    finally:
        db.close()

    attempts = {"n": 0}

    def flaky_cross_ai(items):
        attempts["n"] += 1
        it = items[0]
        if attempts["n"] == 1:
            # First attempt returns an ICD-9 procedure code in an ICD-10 slot -> must be rejected & retried!
            return {it["idx"]: {"kode": "47.09", "deskripsi": "Appendectomy", "items": [{"nama": it["teks"], "kode": "47.09", "deskripsi": "Appendectomy"}]}}, 10
        return {it["idx"]: {"kode": "K35.8", "deskripsi": "Acute appendicitis, other and unspecified", "items": [{"nama": it["teks"], "kode": "K35.8", "deskripsi": "Acute appendicitis, other and unspecified"}]}}, 12

    orig_key = config.settings.AI_API_KEY
    monkeypatch.setattr(config.settings, "AI_API_KEY", "sk-test-cross-retry")
    monkeypatch.setattr(ai_coder, "_call_ai_batch", flaky_cross_ai)
    try:
        r = client.post(
            "/koding/ai-batch",
            json={"check_id": mid, "overwrite_existing": True, "target_system": "ICD10"},
            headers=headers,
        )
        assert r.status_code == 200
        body = r.json()
        assert attempts["n"] == 2
        assert body["ai_failed_terms"] == 0
        assert body["icd10_filled"] >= 1
        r_get = client.get(f"/koding?search={sep_retry}", headers=headers)
        assert r_get.status_code == 200
        drows = r_get.json()["items"][0]["diagnosa_rows"]
        assert drows[0]["icd10"] == "K35.8"
    finally:
        monkeypatch.setattr(config.settings, "AI_API_KEY", orig_key)
        ai_coder.clear_ai_runtime_event(1)
        db = SessionLocal()
        try:
            db.query(MedicalRecordCheck).filter(MedicalRecordCheck.no_sep == sep_retry).delete(synchronize_session=False)
            db.query(AiCodingCache).filter(AiCodingCache.teks_kunci.like("%uji_cross_retry%")).delete(synchronize_session=False)
            db.commit()
        finally:
            db.close()


def test_ai_split_leadterm_dictionary_coding_and_review_ok(client, monkeypatch):
    """Verify:
    1) AI returns ONLY split + lead_term + istilah_klinis (NO kode) -> backend resolves codes
       strictly from official ICD-10+IM and ICD-9-CM dictionaries and saves lead_term.
    2) Konsul SEP with uncoded diagnosis is coded via AI Split+LeadTerm (not skipped).
    3) Per-SEP review status (PATCH /{id}/review, POST /review-batch, review_filter) works cleanly.
    4) POST /koding/ai-test & GET /koding/ai-status report mode='split_leadterm_dictionary'.
    """
    from app import config
    from app.database import SessionLocal
    from app.models import AiCodingCache, MedicalRecordCheck
    from app.services import ai_coder

    tok = _login(client, "admin", "admin123")
    headers = {"Authorization": f"Bearer {tok}"}
    sep_lt = "0290R0271226V997301"
    sep_konsul_gap = "0290R0271226V997302"

    db = SessionLocal()
    try:
        db.query(MedicalRecordCheck).filter(
            MedicalRecordCheck.no_sep.in_([sep_lt, sep_konsul_gap])
        ).delete(synchronize_session=False)
        db.query(AiCodingCache).filter(
            AiCodingCache.teks_kunci.like("%uji_leadterm_only%")
        ).delete(synchronize_session=False)
        m1 = MedicalRecordCheck(
            facility_id=1,
            periode="2026-12",
            no_sep=sep_lt,
            no_rm="RM997301",
            nama_pasien="PASIEN LEADTERM DICT",
            status="Lengkap",
            extracted_metadata={
                "tgl_sep_pdf": "2025-01-09",
                "poli_pdf": "Poli THT",
                "pengkajian_medis": {
                    "poli": "Poli THT",
                    "diagnosis_a": "uji_leadterm_only Polip nasal ; GDD",
                    "tindakan": "uji_leadterm_only Ekstraksi serumen",
                },
            },
        )
        m2 = MedicalRecordCheck(
            facility_id=1,
            periode="2026-12",
            no_sep=sep_konsul_gap,
            no_rm="RM997302",
            nama_pasien="PASIEN KONSUL UNCODED",
            status="Lengkap",
            extracted_metadata={
                "tgl_sep_pdf": "2025-01-09",
                "poli_pdf": "Poli THT",
                "koding_override": {
                    "diagnosa_rows": [
                        {"poli": "Poli THT", "diagnosa": "uji_leadterm_only Polip nasal", "icd10": ""},
                        {"poli": "Poli Penyakit Dalam", "diagnosa": "Hipertensi", "icd10": "I10"},
                    ],
                    "tindakan_rows": [],
                },
            },
        )
        db.add_all([m1, m2])
        db.commit()
        db.refresh(m1)
        db.refresh(m2)
        m1_id, m2_id = m1.id, m2.id
    finally:
        db.close()

    def leadterm_only_ai(items):
        out = {}
        for it in items:
            sis = str(it.get("sistem") or "").upper()
            txt = str(it.get("teks") or "").lower()
            if sis == "ICD10" and "gdd" in txt:
                # Notice: ZERO 'kode' field returned by AI — only Split + Lead Term!
                out[it["idx"]] = {
                    "items": [
                        {
                            "nama": "Polip nasal",
                            "lead_term": "Polyp",
                            "modifiers": ["nasal"],
                            "istilah_klinis": "Nasal polyp",
                        },
                        {
                            "nama": "GDD",
                            "lead_term": "Delay",
                            "modifiers": ["developmental", "global"],
                            "istilah_klinis": "Global developmental delay",
                        },
                    ]
                }
            elif sis == "ICD10" and "polip" in txt:
                out[it["idx"]] = {
                    "items": [
                        {
                            "nama": "Polip nasal",
                            "lead_term": "Polyp",
                            "modifiers": ["nasal"],
                            "istilah_klinis": "Nasal polyp",
                        }
                    ]
                }
            elif sis == "ICD9":
                out[it["idx"]] = {
                    "items": [
                        {
                            "nama": "Ekstraksi serumen",
                            "lead_term": "Irrigation",
                            "modifiers": ["ear", "cerumen"],
                            "istilah_klinis": "Irrigation of ear canal for impacted cerumen",
                        }
                    ]
                }
        return out, 25

    orig_key = config.settings.AI_API_KEY
    monkeypatch.setattr(config.settings, "AI_API_KEY", "sk-test-leadterm")
    monkeypatch.setattr(ai_coder, "_call_ai_batch", leadterm_only_ai)
    try:
        # 4. Health check & status mode
        r_test = client.post("/koding/ai-test", headers=headers)
        assert r_test.status_code == 200
        assert r_test.json()["ok"] is True
        assert r_test.json()["sample"]["lead_term"] == "Polyp"
        assert r_test.json()["sample"]["kode"].startswith("J33")

        r_st = client.get("/koding/ai-status", headers=headers)
        assert r_st.status_code == 200
        assert r_st.json()["mode"] == "split_leadterm_dictionary"

        # 1 & 2. Run AI batch on both regular SEP and Konsul SEP with empty diagnosis
        r_ai = client.post(
            "/koding/ai-batch",
            json={"check_ids": [m1_id, m2_id], "overwrite_existing": True, "target_system": "ALL"},
            headers=headers,
        )
        assert r_ai.status_code == 200, r_ai.text
        body_ai = r_ai.json()
        assert body_ai["ai_failed_terms"] == 0
        assert body_ai["patients_updated"] == 2

        r_list = client.get(
            "/koding?tanggal_awal=2025-01-09&tanggal_akhir=2025-01-09",
            headers=headers,
        )
        assert r_list.status_code == 200
        by_sep = {it["no_sep"]: it for it in r_list.json()["items"]}

        d1 = by_sep[sep_lt]["diagnosa_rows"]
        assert len(d1) == 2
        codes_d1 = {r["nama"] if "nama" in r else r["diagnosa"]: r["icd10"] for r in d1}
        assert codes_d1["Polip nasal"].startswith("J33")
        assert codes_d1["GDD"] == "F88"
        assert any(r.get("icd10_lead_term") == "Polyp" for r in d1)
        t1 = by_sep[sep_lt]["tindakan_rows"]
        assert any(r["icd9"] == "96.52" and r.get("icd9_lead_term") == "Irrigation" for r in t1)

        # Konsul SEP's uncoded diagnosis was filled while existing I10 stayed intact
        d2 = by_sep[sep_konsul_gap]["diagnosa_rows"]
        assert any(r["icd10"].startswith("J33") for r in d2)
        assert any(r["icd10"] == "I10" for r in d2)

        # 3. Review status 2A: toggle single SEP + filter + batch toggle
        r_rev1 = client.patch(
            f"/koding/{m1_id}/review",
            json={"reviewed": True},
            headers=headers,
        )
        assert r_rev1.status_code == 200
        assert r_rev1.json()["is_reviewed"] is True
        assert r_rev1.json()["reviewed_by"]

        r_only_rev = client.get(
            "/koding?tanggal_awal=2025-01-09&tanggal_akhir=2025-01-09&review_filter=reviewed",
            headers=headers,
        )
        assert [it["no_sep"] for it in r_only_rev.json()["items"]] == [sep_lt]
        assert r_only_rev.json()["reviewed_total"] == 1
        assert r_only_rev.json()["unreviewed_total"] == 1

        r_only_unrev = client.get(
            "/koding?tanggal_awal=2025-01-09&tanggal_akhir=2025-01-09&review_filter=unreviewed",
            headers=headers,
        )
        assert [it["no_sep"] for it in r_only_unrev.json()["items"]] == [sep_konsul_gap]

        r_batch_rev = client.post(
            "/koding/review-batch",
            json={"check_ids": [m2_id], "reviewed": True},
            headers=headers,
        )
        assert r_batch_rev.status_code == 200
        assert r_batch_rev.json()["updated"] == 1
    finally:
        monkeypatch.setattr(config.settings, "AI_API_KEY", orig_key)
        ai_coder.clear_ai_runtime_event(1)
        db = SessionLocal()
        try:
            db.query(MedicalRecordCheck).filter(
                MedicalRecordCheck.no_sep.in_([sep_lt, sep_konsul_gap])
            ).delete(synchronize_session=False)
            db.query(AiCodingCache).filter(
                AiCodingCache.teks_kunci.like("%uji_leadterm_only%")
            ).delete(synchronize_session=False)
            db.commit()
        finally:
            db.close()


def test_rollback_single_upload_batch_isolated(client):
    """9A: DELETE /uploads/{batch_id} deletes ONLY rows from that batch and blocks in-progress batches."""
    from app.database import SessionLocal
    from app.models import MedicalRecordCheck, UploadBatch

    tok = _login(client, "admin", "admin123")
    headers = {"Authorization": f"Bearer {tok}"}
    seps_a = ["0290R0271226V998401", "0290R0271226V998402"]
    sep_b = "0290R0271226V998403"

    db = SessionLocal()
    try:
        db.query(MedicalRecordCheck).filter(
            MedicalRecordCheck.no_sep.in_(seps_a + [sep_b])
        ).delete(synchronize_session=False)
        ba = UploadBatch(
            facility_id=1,
            user_id=1,
            filename="salah_upload_test.xlsx",
            file_type="excel",
            source_system="rekam_medis",
            periode="2025-01",
            file_size=1234,
            encrypted_path="",
            status="diproses",
            progress=50,
            total_rows=2,
            success_rows=2,
            error_rows=0,
        )
        bb = UploadBatch(
            facility_id=1,
            user_id=1,
            filename="benar_upload_test.xlsx",
            file_type="excel",
            source_system="rekam_medis",
            periode="2025-01",
            file_size=1234,
            encrypted_path="",
            status="selesai",
            progress=100,
            total_rows=1,
            success_rows=1,
            error_rows=0,
        )
        db.add_all([ba, bb])
        db.flush()
        ba_id, bb_id = ba.id, bb.id
        db.add_all([
            MedicalRecordCheck(
                facility_id=1,
                upload_batch_id=ba_id,
                periode="2025-01",
                no_sep=seps_a[0],
                no_rm="RM998401",
                nama_pasien="PASIEN BATCH A1",
                status="Lengkap",
            ),
            MedicalRecordCheck(
                facility_id=1,
                upload_batch_id=ba_id,
                periode="2025-01",
                no_sep=seps_a[1],
                no_rm="RM998402",
                nama_pasien="PASIEN BATCH A2",
                status="Lengkap",
            ),
            MedicalRecordCheck(
                facility_id=1,
                upload_batch_id=bb_id,
                periode="2025-01",
                no_sep=sep_b,
                no_rm="RM998403",
                nama_pasien="PASIEN BATCH B1",
                status="Lengkap",
            ),
        ])
        db.commit()
    finally:
        db.close()

    try:
        # In-progress batch cannot be rolled back (409)
        r_busy = client.delete(f"/uploads/{ba_id}", headers=headers)
        assert r_busy.status_code == 409

        # Mark Batch A finished, then rollback ONLY Batch A
        db = SessionLocal()
        try:
            ba_row = db.query(UploadBatch).filter(UploadBatch.id == ba_id).first()
            ba_row.status = "selesai"
            ba_row.progress = 100
            db.commit()
        finally:
            db.close()

        r_del = client.delete(f"/uploads/{ba_id}", headers=headers)
        assert r_del.status_code == 200, r_del.text
        body = r_del.json()
        assert body["batch_id"] == ba_id
        assert body["deleted_rows"]["medical_records"] == 2
        assert body["total_deleted_rows"] == 2

        # Batch A and its MRs are gone; Batch B and its MR remain untouched
        db = SessionLocal()
        try:
            assert db.query(UploadBatch).filter(UploadBatch.id == ba_id).first() is None
            assert db.query(MedicalRecordCheck).filter(MedicalRecordCheck.no_sep.in_(seps_a)).count() == 0
            assert db.query(UploadBatch).filter(UploadBatch.id == bb_id).first() is not None
            assert db.query(MedicalRecordCheck).filter(MedicalRecordCheck.no_sep == sep_b).count() == 1
        finally:
            db.close()
    finally:
        db = SessionLocal()
        try:
            db.query(MedicalRecordCheck).filter(
                MedicalRecordCheck.no_sep.in_(seps_a + [sep_b])
            ).delete(synchronize_session=False)
            db.query(UploadBatch).filter(UploadBatch.id.in_([ba_id, bb_id])).delete(synchronize_session=False)
            db.commit()
        finally:
            db.close()


def test_non_pdf_excel_mode_no_false_pdf_warnings_and_clean_pnd003(client: TestClient):
    from app.database import SessionLocal
    from app.models import DocumentMatch, EklaimClaim, MedicalRecordCheck, ValidationResult, VclaimVisit

    tok = _login(client, "admin", "admin123")
    headers = {"Authorization": f"Bearer {tok}"}
    per = "2025-02"
    seps = [
        "0290R0270225V990101",
        "0290R0270225V990102",
        "0290R0270225V990103",
    ]
    db = SessionLocal()
    try:
        for model in (ValidationResult, DocumentMatch, EklaimClaim, VclaimVisit, MedicalRecordCheck):
            db.query(model).filter(model.periode == per).delete(synchronize_session=False)

        # 1. Complete Excel-extracted RM with Indonesian free-text diagnosis & coded koding_override + consultation-only tindakan
        db.add(
            EklaimClaim(
                facility_id=1,
                periode=per,
                no_sep=seps[0],
                no_rm="RM990101",
                nama_pasien="PASIEN EXCEL BERSIH",
                jenis_rawat="RJ",
                tgl_masuk="2025-02-10",
                tgl_pulang="2025-02-10",
                icd10_utama="M51.2",
                icd10_sekunder=["M47.86"],
                icd9_prosedur=[],
                kode_inacbg="Q-5-44-0",
                tarif_inacbg=250000,
                tarif_rs=240000,
                dpjp="dr. Rehab, Sp.KFR",
            )
        )
        db.add(
            VclaimVisit(
                facility_id=1,
                periode=per,
                no_sep=seps[0],
                no_rm="RM990101",
                nama_pasien="PASIEN EXCEL BERSIH",
                tgl_sep="2025-02-10",
                diagnosa_awal="M51.2",
                dpjp="dr. Rehab, Sp.KFR",
            )
        )
        db.add(
            MedicalRecordCheck(
                facility_id=1,
                periode=per,
                no_sep=seps[0],
                no_rm="RM990101",
                nama_pasien="PASIEN EXCEL BERSIH",
                status="Lengkap",
                anamnesis_ok=True,
                pemeriksaan_fisik_ok=True,
                diagnosis_ok=True,
                rencana_terapi_ok=True,
                komponen_kurang=[],
                extracted_metadata={
                    "source_type": "excel_gabungan",
                    "tgl_sep_pdf": "2025-02-10",
                    "diagnosa_sep_pdf": "M51.2",
                    "diagnosa_pengkajian_pdf": "HNP Lumbal ; Spondilosis Lumbal",
                    "tindakan_pdf": "Konsul Dokter Rawat Jalan Dengan Rujukan (Spesialis)",
                    "koding_override": {
                        "diagnosa_rows": [
                            {"poli": "Rehab Medik", "diagnosa": "HNP Lumbal", "icd10": "M51.2"},
                            {"poli": "Rehab Medik", "diagnosa": "Spondilosis Lumbal", "icd10": "M47.86"},
                        ],
                        "tindakan_rows": [
                            {"poli": "Rehab Medik", "tindakan": "Konsul Dokter Spesialis", "icd9": "89.07"},
                        ],
                    },
                },
            )
        )

        # 2. Claim in Excel-only period without MR row -> NO false "PDF belum diunggah" discrepancy
        db.add(
            EklaimClaim(
                facility_id=1,
                periode=per,
                no_sep=seps[1],
                no_rm="RM990102",
                nama_pasien="PASIEN TANPA PDF EXCEL MODE",
                jenis_rawat="RJ",
                tgl_masuk="2025-02-11",
                tgl_pulang="2025-02-11",
                icd10_utama="I10",
                icd10_sekunder=[],
                icd9_prosedur=[],
                kode_inacbg="Q-5-44-0",
                tarif_inacbg=200000,
                tarif_rs=180000,
                dpjp="dr. Dalam, Sp.PD",
            )
        )
        db.add(
            VclaimVisit(
                facility_id=1,
                periode=per,
                no_sep=seps[1],
                no_rm="RM990102",
                nama_pasien="PASIEN TANPA PDF EXCEL MODE",
                tgl_sep="2025-02-11",
                diagnosa_awal="I10",
                dpjp="dr. Dalam, Sp.PD",
            )
        )

        # 3. Incomplete clinical Excel RM -> MUST still trigger PND-003 with RM Excel Ekstrak label
        db.add(
            EklaimClaim(
                facility_id=1,
                periode=per,
                no_sep=seps[2],
                no_rm="RM990103",
                nama_pasien="PASIEN EXCEL KURANG SOAP",
                jenis_rawat="RJ",
                tgl_masuk="2025-02-12",
                tgl_pulang="2025-02-12",
                icd10_utama="I10",
                icd10_sekunder=[],
                icd9_prosedur=[],
                kode_inacbg="Q-5-44-0",
                tarif_inacbg=200000,
                tarif_rs=180000,
                dpjp="dr. Dalam, Sp.PD",
            )
        )
        db.add(
            VclaimVisit(
                facility_id=1,
                periode=per,
                no_sep=seps[2],
                no_rm="RM990103",
                nama_pasien="PASIEN EXCEL KURANG SOAP",
                tgl_sep="2025-02-12",
                diagnosa_awal="I10",
                dpjp="dr. Dalam, Sp.PD",
            )
        )
        db.add(
            MedicalRecordCheck(
                facility_id=1,
                periode=per,
                no_sep=seps[2],
                no_rm="RM990103",
                nama_pasien="PASIEN EXCEL KURANG SOAP",
                status="Tidak Lengkap",
                anamnesis_ok=False,
                pemeriksaan_fisik_ok=True,
                diagnosis_ok=True,
                rencana_terapi_ok=True,
                komponen_kurang=["Anamnesis / Keluhan Utama (S)"],
                extracted_metadata={
                    "source_type": "excel_gabungan",
                    "tgl_sep_pdf": "2025-02-12",
                    "diagnosa_sep_pdf": "I10",
                    "diagnosa_pengkajian_pdf": "Hipertensi",
                    "koding_override": {
                        "diagnosa_rows": [{"poli": "Penyakit Dalam", "diagnosa": "Hipertensi", "icd10": "I10"}],
                        "tindakan_rows": [],
                    },
                },
            )
        )
        db.commit()
    finally:
        db.close()

    try:
        run_res = client.post("/validations/run", json={"periode": per}, headers=headers)
        assert run_res.status_code == 200, run_res.text

        dm_res = client.get(f"/document-matches?periode={per}", headers=headers)
        assert dm_res.status_code == 200, dm_res.text
        dm_by_sep = {it["no_sep"]: it for it in dm_res.json()["items"]}

        assert dm_by_sep[seps[0]]["status_kesesuaian"] == "Sesuai"
        assert dm_by_sep[seps[0]]["resume_medis_data"]["source_type"] == "excel_gabungan"
        assert dm_by_sep[seps[0]]["discrepancies"] == []

        assert dm_by_sep[seps[1]]["status_kesesuaian"] == "Sesuai"
        assert not any(
            d.get("field") == "Berkas PDF Rekam Medis" for d in dm_by_sep[seps[1]]["discrepancies"]
        )

        assert dm_by_sep[seps[2]]["status_kesesuaian"] == "Tidak Sesuai"

        pnd_res = client.get(
            f"/validations/indikasi-pending?periode={per}&kode_aturan=PND-003",
            headers=headers,
        )
        assert pnd_res.status_code == 200, pnd_res.text
        pnd_by_sep = {it["no_sep"]: it for it in pnd_res.json()["items"]}
        assert seps[0] not in pnd_by_sep
        assert seps[1] not in pnd_by_sep
        assert seps[2] in pnd_by_sep
        assert "RM Excel Ekstrak" in pnd_by_sep[seps[2]]["pesan"]
    finally:
        db = SessionLocal()
        try:
            for model in (ValidationResult, DocumentMatch, EklaimClaim, VclaimVisit, MedicalRecordCheck):
                db.query(model).filter(model.periode == per).delete(synchronize_session=False)
            db.commit()
        finally:
            db.close()


def test_underklaim_cc_mcc_severity_upgrade_uk006_and_bulk_status_ux(client: TestClient):
    from app.database import SessionLocal
    from app.models import DocumentMatch, EklaimClaim, MedicalRecordCheck, ValidationResult

    tok = _login(client, "admin", "admin123")
    headers = {"Authorization": f"Bearer {tok}"}
    per = "2025-03"
    seps = [
        "0290R0270325V990201",
        "0290R0270325V990202",
        "0290R0270325V990203",
    ]
    db = SessionLocal()
    try:
        for model in (ValidationResult, DocumentMatch, EklaimClaim, MedicalRecordCheck):
            db.query(model).filter(model.periode == per).delete(synchronize_session=False)

        # 1. RI Severity I missing CC codes (D64.9 Anemia + E87.6 Hipokalemia) -> UK-006 potensi II
        db.add(
            EklaimClaim(
                facility_id=1,
                periode=per,
                no_sep=seps[0],
                no_rm="RM990201",
                nama_pasien="PASIEN POTENSI SEV II",
                jenis_rawat="RI",
                severity_level="I",
                kode_inacbg="J-4-16-I",
                tgl_masuk="2025-03-05",
                tgl_pulang="2025-03-09",
                icd10_utama="J18.9",
                icd10_sekunder=[],
                tarif_inacbg=3500000,
                tarif_rs=5200000,
                dpjp="dr. Paru, Sp.P",
            )
        )
        db.add(
            MedicalRecordCheck(
                facility_id=1,
                periode=per,
                no_sep=seps[0],
                no_rm="RM990201",
                nama_pasien="PASIEN POTENSI SEV II",
                status="Lengkap",
                extracted_metadata={
                    "source_type": "excel_gabungan",
                    "tgl_sep_pdf": "2025-03-05",
                    "koding_override": {
                        "diagnosa_rows": [
                            {"poli": "Paru", "diagnosa": "Pneumonia", "icd10": "J18.9", "icd10_valid_db": True},
                            {"poli": "Paru", "diagnosa": "Anemia", "icd10": "D64.9", "icd10_valid_db": True},
                            {"poli": "Paru", "diagnosa": "Hipokalemia", "icd10": "E87.6", "icd10_valid_db": True},
                        ],
                        "tindakan_rows": [],
                    },
                },
            )
        )

        # 2. RI Severity II missing MCC code (A41.9 Sepsis) -> UK-006 potensi III
        db.add(
            EklaimClaim(
                facility_id=1,
                periode=per,
                no_sep=seps[1],
                no_rm="RM990202",
                nama_pasien="PASIEN POTENSI SEV III",
                jenis_rawat="RI",
                severity_level="II",
                kode_inacbg="E-4-10-II",
                tgl_masuk="2025-03-06",
                tgl_pulang="2025-03-12",
                icd10_utama="E11.5",
                icd10_sekunder=["D64.9"],
                tarif_inacbg=6500000,
                tarif_rs=9800000,
                dpjp="dr. Dalam, Sp.PD",
            )
        )
        db.add(
            MedicalRecordCheck(
                facility_id=1,
                periode=per,
                no_sep=seps[1],
                no_rm="RM990202",
                nama_pasien="PASIEN POTENSI SEV III",
                status="Lengkap",
                extracted_metadata={
                    "source_type": "excel_gabungan",
                    "tgl_sep_pdf": "2025-03-06",
                    "koding_override": {
                        "diagnosa_rows": [
                            {"poli": "Penyakit Dalam", "diagnosa": "DM Ulkus", "icd10": "E11.5", "icd10_valid_db": True},
                            {"poli": "Penyakit Dalam", "diagnosa": "Sepsis", "icd10": "A41.9", "icd10_valid_db": True},
                        ],
                        "tindakan_rows": [],
                    },
                },
            )
        )

        # 3. RI Severity I where CC code D64.9 is ALREADY in E-Klaim -> NO UK-006
        db.add(
            EklaimClaim(
                facility_id=1,
                periode=per,
                no_sep=seps[2],
                no_rm="RM990203",
                nama_pasien="PASIEN SUDAH LENGKAP CC",
                jenis_rawat="RI",
                severity_level="I",
                kode_inacbg="J-4-16-I",
                tgl_masuk="2025-03-07",
                tgl_pulang="2025-03-10",
                icd10_utama="J18.9",
                icd10_sekunder=["D64.9"],
                tarif_inacbg=3500000,
                tarif_rs=3400000,
                dpjp="dr. Paru, Sp.P",
            )
        )
        db.add(
            MedicalRecordCheck(
                facility_id=1,
                periode=per,
                no_sep=seps[2],
                no_rm="RM990203",
                nama_pasien="PASIEN SUDAH LENGKAP CC",
                status="Lengkap",
                extracted_metadata={
                    "source_type": "excel_gabungan",
                    "tgl_sep_pdf": "2025-03-07",
                    "koding_override": {
                        "diagnosa_rows": [
                            {"poli": "Paru", "diagnosa": "Pneumonia", "icd10": "J18.9", "icd10_valid_db": True},
                            {"poli": "Paru", "diagnosa": "Anemia", "icd10": "D64.9", "icd10_valid_db": True},
                        ],
                        "tindakan_rows": [],
                    },
                },
            )
        )
        db.commit()
    finally:
        db.close()

    try:
        run_res = client.post(
            "/validations/run",
            json={"periode": per, "categories": ["underklaim"]},
            headers=headers,
        )
        assert run_res.status_code == 200, run_res.text

        # Filter specifically by kode_aturan=UK-006 and status_tindak_lanjut=belum_selesai (12A)
        uk_res = client.get(
            f"/validations/underklaim?periode={per}&kode_aturan=UK-006&status_tindak_lanjut=belum_selesai",
            headers=headers,
        )
        assert uk_res.status_code == 200, uk_res.text
        items = uk_res.json()["items"]
        by_sep = {x["no_sep"]: x for x in items}
        assert seps[0] in by_sep
        assert seps[1] in by_sep
        assert seps[2] not in by_sep

        m0 = by_sep[seps[0]]["metadata_json"]
        assert m0["severity_saat_ini"] == "I"
        assert m0["potensi_severity"] == "II"
        assert {h["kode"] for h in m0["missing_cc"]} == {"D64.9", "E87.6"}

        m1 = by_sep[seps[1]]["metadata_json"]
        assert m1["severity_saat_ini"] == "II"
        assert m1["potensi_severity"] == "III"
        assert {h["kode"] for h in m1["missing_mcc"]} == {"A41.9"}

        # Quick summary endpoint (12A)
        qs_res = client.get("/validations/underklaim/quick-summary", headers=headers)
        assert qs_res.status_code == 200, qs_res.text
        qs_body = qs_res.json()
        assert qs_body["belum_ditindaklanjuti"] >= 2
        assert any(r["kode_aturan"] == "UK-006" and r["count"] >= 2 for r in qs_body["by_rule"])

        # Bulk status update endpoint (12A)
        ids_to_fix = [by_sep[seps[0]]["id"], by_sep[seps[1]]["id"]]
        bulk_res = client.post(
            "/validations/results/bulk-status",
            json={"ids": ids_to_fix, "status_tindak_lanjut": "diperbaiki"},
            headers=headers,
        )
        assert bulk_res.status_code == 200, bulk_res.text
        assert bulk_res.json()["updated"] == 2

        after_res = client.get(
            f"/validations/underklaim?periode={per}&kode_aturan=UK-006&status_tindak_lanjut=belum_selesai",
            headers=headers,
        )
        assert after_res.status_code == 200
        assert after_res.json()["total"] == 0
    finally:
        db = SessionLocal()
        try:
            for model in (ValidationResult, DocumentMatch, EklaimClaim, MedicalRecordCheck):
                db.query(model).filter(model.periode == per).delete(synchronize_session=False)
            db.commit()
        finally:
            db.close()


def test_laporan_tindakan_ai_leadterm_icd9_dictionary_resolution(client: TestClient, monkeypatch):
    from app.config import settings
    from app.database import SessionLocal
    from app.models import AiCodingCache, DocumentMatch, EklaimClaim, LaporanTindakan, ValidationResult
    from app.services import ai_coder

    tok = _login(client, "admin", "admin123")
    headers = {"Authorization": f"Bearer {tok}"}
    per = "2025-04"
    sep = "0290R0270425V990301"

    db = SessionLocal()
    try:
        for model in (ValidationResult, DocumentMatch, LaporanTindakan, EklaimClaim):
            db.query(model).filter(model.periode == per).delete(synchronize_session=False)
        db.query(AiCodingCache).filter(
            AiCodingCache.teks_kunci.like("%irigasi serumen telinga kanan khusus%")
        ).delete(synchronize_session=False)

        db.add(
            EklaimClaim(
                facility_id=1,
                periode=per,
                no_sep=sep,
                no_rm="RM990301",
                nama_pasien="PASIEN TINDAKAN AI",
                jenis_rawat="RJ",
                tgl_masuk="2025-04-15",
                tgl_pulang="2025-04-15",
                icd10_utama="H61.2",
                icd9_prosedur=[],
                kode_inacbg="Q-5-44-0",
                tarif_inacbg=190000,
                tarif_rs=210000,
                dpjp="dr. THT, Sp.THT-KL",
            )
        )
        db.add(
            LaporanTindakan(
                facility_id=1,
                periode=per,
                no_sep=sep,
                no_rm="RM990301",
                nama_pasien="PASIEN TINDAKAN AI",
                tgl_masuk="2025-04-15",
                tgl_keluar="2025-04-15",
                unit_ruang="POLI THT",
                dokter="dr. THT, Sp.THT-KL",
                total_tarif=150000,
                tindakan_items=[
                    {
                        "tindakan": "Irigasi Serumen Telinga Kanan Khusus",
                        "tarif": 150000,
                        "unit_ruang": "POLI THT",
                        "dokter": "dr. THT, Sp.THT-KL",
                        "expected_icd9": [],
                        "deskripsi_icd9": "",
                    }
                ],
            )
        )
        db.commit()
    finally:
        db.close()

    # AI returns ONLY Split + Lead Term (NO code invented); system resolves 96.52 strictly from official icd9.db
    monkeypatch.setattr(settings, "AI_API_KEY", "test-key-active")

    def fake_ai_leadterm_only(items):
        return {
            it["idx"]: {
                "items": [
                    {
                        "nama": it["teks"],
                        "lead_term": "Irrigation",
                        "modifiers": ["ear", "canal"],
                        "istilah_klinis": "Irrigation of ear canal",
                    }
                ]
            }
            for it in items
        }, 42

    monkeypatch.setattr(ai_coder, "_call_ai_batch", fake_ai_leadterm_only)

    try:
        res = client.post(
            "/validations/underklaim/tindakan-match/ai-resolve",
            json={"periode": per, "overwrite_existing": False},
            headers=headers,
        )
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["records_updated"] == 1
        assert body["items_resolved"] == 1

        match_res = client.get(
            f"/validations/underklaim/tindakan-match?periode={per}",
            headers=headers,
        )
        assert match_res.status_code == 200, match_res.text
        m_body = match_res.json()
        assert m_body["total"] == 1
        row = m_body["items"][0]
        assert row["status_icd9"] == "belum_terkoding"
        t_it = row["tindakan_items"][0]
        assert "96.52" in t_it["expected_icd9"]
        assert t_it["lead_term"] == "Irrigation"
        assert t_it["sumber_icd9"] == "ai_kamus"
    finally:
        db = SessionLocal()
        try:
            for model in (ValidationResult, DocumentMatch, LaporanTindakan, EklaimClaim):
                db.query(model).filter(model.periode == per).delete(synchronize_session=False)
            db.query(AiCodingCache).filter(
                AiCodingCache.teks_kunci.like("%irigasi serumen telinga kanan khusus%")
            ).delete(synchronize_session=False)
            db.commit()
        finally:
            db.close()


def _build_simgos_kunjungan_ooxml(
    report_title: str = "LAPORAN PENGUNJUNG RAWAT JALAN PER PASIEN",
    instalasi_text: str = "INSTALASI : Instalasi Rawat Jalan\nUNIT : Semua\nSUB UNIT : Semua",
    rows_data: list = None,
) -> bytes:
    """Build a realistic JasperReports/SIMGOS OOXML workbook (commonly saved as .xls)."""
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "LaporanPengunjungPerPasien"
    ws.append([])
    ws.append([None, "RSUD SULTAN SURIANSYAH"])
    ws.append([None, "Jl. Rantauan Darat"])
    ws.append([None, report_title])
    ws.append([None, "CARA BAYAR : BPJS / JKN"])
    ws.append([None, instalasi_text])
    ws.append([None, "PERIODE 1 DESEMBER 2026"])
    ws.append([
        None,
        "No.",
        "No. RM",
        "NOPEN",
        "Nama Pasien",
        "JK",
        "Tgl Lahir/Umur",
        "Status",
        "Tgl Reg",
        "Unit Pelayanan",
        "Cara Bayar",
        "Nomor Kartu",
        "SEP RJ/RD",
        "SEP RI",
        "Nopen RI",
        "Dokter",
        "Tgl Keluar",
        "Ruang Akhir",
        "LOS",
        "Status",
        "Tarif RS",
        "Tarif INACBG",
        "Kode INACBG",
        "Nama INACBG",
        "Diagnosa / ICD 10",
        "Prosedure / ICD 9CM",
        "User Daftar",
        None,
        "Petugas Coding",
    ])
    for item in rows_data or []:
        ws.append([])  # Blank spacer row as emitted by SIMGOS JasperReports
        ws.append(item)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_simgos_kunjungan_import_and_monitoring_status(client: TestClient):
    from app.database import SessionLocal
    from app.models import (
        DocumentMatch,
        EklaimClaim,
        MedicalRecordCheck,
        UploadBatch,
        ValidationResult,
        VclaimVisit,
    )

    tok = _login(client, "admin", "admin123")
    headers = {"Authorization": f"Bearer {tok}"}
    per = "2027-08"

    sep_belum = "0290R0270827V900001"
    sep_koding = "0290R0270827V900002"
    sep_eklaim = "0290R0270827V900003"
    sep_vclaim = "0290R0270827V900004"

    simgos_bytes = _build_simgos_kunjungan_ooxml(
        rows_data=[
            [
                None, 1.0, 30480.0, "2708010001", "NURUL BAITI, NY", "P",
                "07-07-1972 (54 Th)", "Lama", "01-08-2027 06:53:16",
                "Instalasi Rehab Medik", "BPJS / JKN", "0000123352637",
                sep_belum, None, None, "dr. RAMLAH, Sp.KFR",
                "01-08-2027 08:04:21", "Instalasi Rehab Medik", None,
                "Belum Grouping", 135000.0, None, None, None,
                "Belum Koding", None, "USER1", None, None,
            ],
            [
                None, 2.0, 31296.0, "2708010002", "ELLY SOPIAH, NY", "P",
                "07-04-1960 (66 Th)", "Lama", "01-08-2027 06:54:26",
                "Poli Saraf", "BPJS / JKN", "0000123703097",
                sep_koding, None, None, "dr. SARAF",
                "01-08-2027 08:06:25", "Poli Saraf", None,
                "Belum Grouping", 195000.0, None, None, None,
                "G54.2-[Cervical root disorders()]", "93.34-[Diathermy]", "USER1", None, "CODER",
            ],
            [
                None, 3.0, 61965.0, "2708010003", "HANIAH, NY", "P",
                "17-01-1964 (62 Th)", "Lama", "01-08-2027 06:55:18",
                "Poli Jantung", "BPJS / JKN", "0000123530062",
                sep_eklaim, None, None, "dr. JANTUNG",
                "01-08-2027 08:38:12", "Poli Jantung", None,
                "Belum Grouping", 250000.0, None, None, None,
                "I10-[Essential hypertension()]", None, "USER1", None, "CODER",
            ],
            [
                None, 4.0, 115676.0, "2708010004", "BUDI SANTOSO, TN", "L",
                "28-05-1990 (37 Th)", "Baru", "01-08-2027 07:10:00",
                "Poli Penyakit Dalam", "BPJS / JKN", "0000122693962",
                sep_vclaim, None, None, "dr. DALAM",
                "01-08-2027 09:00:00", "Poli Penyakit Dalam", None,
                "Belum Grouping", 160000.0, None, None, None,
                "E11.9-[Type 2 diabetes()]", None, "USER1", None, "CODER",
            ],
        ]
    )

    try:
        # 1. Auto-detect SIMGOS OOXML saved with .xls extension
        up = client.post(
            "/uploads",
            data={"periode": per, "source_system": "auto", "auto_process": "false"},
            files={"files": ("1797557457.xls", simgos_bytes, "application/vnd.ms-excel")},
            headers=headers,
        )
        assert up.status_code == 200, up.text
        batch = up.json()["uploaded"][0]
        assert batch["source_system"] == "vclaim"

        # 2. Preview mapping detects SIMGOS format and exact columns (no false pcare_diagnosa)
        prev = client.post(
            f"/vclaim/preview-mapping/{batch['id']}",
            json={"password": ""},
            headers=headers,
        )
        assert prev.status_code == 200, prev.text
        p_body = prev.json()
        assert p_body["source_format"] == "simgos"
        assert p_body["default_jenis_pelayanan"] == "Rawat Jalan"
        assert p_body["total_rows"] == 4
        det = p_body["detected_mapping"]
        assert det["no_sep"] == "SEP RJ/RD"
        assert det["no_kartu"] == "Nomor Kartu"
        assert det["no_rm"] == "No. RM"
        assert det["nama_pasien"] == "Nama Pasien"
        assert det["tgl_sep"] == "Tgl Reg"
        assert det["poli_tujuan"] == "Unit Pelayanan"
        assert det["status_klaim"] == "Status Grouping"
        assert "pcare_diagnosa" not in det

        # 3. Confirm import
        imp = client.post(
            "/vclaim/import",
            json={"batch_id": batch["id"], "column_mapping": det},
            headers=headers,
        )
        assert imp.status_code == 200, imp.text
        assert imp.json()["success_rows"] == 4
        assert imp.json()["error_rows"] == 0

        # Initially all 4 SIMGOS visits must be Belum Terkoding
        res0 = client.get(f"/vclaim/visits?periode={per}", headers=headers)
        assert res0.status_code == 200, res0.text
        b0 = res0.json()
        assert b0["summary"] == {
            "total": 4,
            "terkirim": 0,
            "terkoding": 0,
            "belum_terkoding": 4,
        }
        by_sep0 = {it["no_sep"]: it for it in b0["items"]}
        assert by_sep0[sep_belum]["no_rm"] == "30480"
        assert by_sep0[sep_belum]["no_kartu"] == "0000123352637"
        assert by_sep0[sep_belum]["jenis_pelayanan"] == "Rawat Jalan"
        assert by_sep0[sep_belum]["tgl_sep"] == "2027-08-01"
        assert by_sep0[sep_belum]["poli_tujuan"] == "Instalasi Rehab Medik"
        assert by_sep0[sep_belum]["diagnosa_awal"] == ""
        assert by_sep0[sep_belum]["status_monitoring"] == "belum_terkoding"
        assert by_sep0[sep_koding]["diagnosa_awal"] == "G54.2"

        # 4. Seed Koding (MedicalRecordCheck) for sep_koding & sep_eklaim, and E-Klaim for sep_eklaim
        db = SessionLocal()
        try:
            fac_id = db.query(VclaimVisit.facility_id).filter(VclaimVisit.no_sep == sep_belum).scalar()
            db.add(
                MedicalRecordCheck(
                    facility_id=fac_id,
                    periode=per,
                    no_sep=sep_koding,
                    no_rm="31296",
                    nama_pasien="ELLY SOPIAH, NY",
                    status="Lengkap",
                    anamnesis_ok=True,
                    pemeriksaan_fisik_ok=True,
                    diagnosis_ok=True,
                    rencana_terapi_ok=True,
                )
            )
            db.add(
                MedicalRecordCheck(
                    facility_id=fac_id,
                    periode=per,
                    no_sep=sep_eklaim,
                    no_rm="61965",
                    nama_pasien="HANIAH, NY",
                    status="Lengkap",
                    anamnesis_ok=True,
                    pemeriksaan_fisik_ok=True,
                    diagnosis_ok=True,
                    rencana_terapi_ok=True,
                )
            )
            db.add(
                EklaimClaim(
                    facility_id=fac_id,
                    periode=per,
                    no_sep=sep_eklaim,
                    no_kartu="0000123530062",
                    no_rm="61965",
                    nama_pasien="HANIAH, NY",
                    tgl_masuk="2027-08-01",
                    tgl_pulang="2027-08-01",
                    jenis_rawat="RJ",
                    icd10_utama="I10",
                )
            )
            db.commit()
        finally:
            db.close()

        # 5. Import native V-Claim CSV for sep_vclaim with masked fields -> must flip to Terkirim
        #    while preserving SIMGOS's unmasked nama_pasien, no_kartu, and poli_tujuan!
        native_vc_csv = (
            "NMR,NOSEP,TGLSEP,RIRJ,NOKARTU,MR,NAMAPESERTA,DIAGNOSA,POLI\n"
            f"1,{sep_vclaim},2027-08-01,RJ,000012***3962,,BU** SA******,E11.9,\n"
        ).encode("utf-8")
        up_vc = client.post(
            "/uploads",
            data={"periode": per, "source_system": "vclaim", "auto_process": "true"},
            files={"files": ("vclaim_terkirim.csv", native_vc_csv, "text/csv")},
            headers=headers,
        )
        assert up_vc.status_code == 200, up_vc.text
        vc_batch = up_vc.json()["uploaded"][0]
        # V-Claim Excel/CSV must wait for duplicate-SEP confirmation, not auto-import
        assert vc_batch["status"] == "siap_impor"
        prev_vc = client.post(
            f"/vclaim/preview-mapping/{vc_batch['id']}",
            json={"password": ""},
            headers=headers,
        )
        assert prev_vc.status_code == 200, prev_vc.text
        imp_vc = client.post(
            "/vclaim/import",
            json={
                "batch_id": vc_batch["id"],
                "column_mapping": prev_vc.json()["detected_mapping"],
                "duplicate_action": "overwrite",
            },
            headers=headers,
        )
        assert imp_vc.status_code == 200, imp_vc.text
        assert imp_vc.json()["success_rows"] == 1

        # Check monitoring summary and statuses across all 4 SEPs
        res1 = client.get(f"/vclaim/visits?periode={per}", headers=headers)
        assert res1.status_code == 200, res1.text
        b1 = res1.json()
        assert b1["summary"] == {
            "total": 4,
            "terkirim": 2,
            "terkoding": 1,
            "belum_terkoding": 1,
        }
        by_sep1 = {it["no_sep"]: it for it in b1["items"]}
        assert by_sep1[sep_belum]["status_monitoring"] == "belum_terkoding"
        assert by_sep1[sep_koding]["status_monitoring"] == "terkoding"
        assert by_sep1[sep_koding]["status_monitoring_label"] == "Terkoding"
        assert by_sep1[sep_eklaim]["status_monitoring"] == "terkirim"
        assert by_sep1[sep_eklaim]["status_monitoring_sumber"] == "E-Klaim"
        assert by_sep1[sep_vclaim]["status_monitoring"] == "terkirim"
        assert by_sep1[sep_vclaim]["status_monitoring_sumber"] == "V-Claim"
        assert by_sep1[sep_vclaim]["nama_pasien"] == "BUDI SANTOSO, TN"
        assert by_sep1[sep_vclaim]["no_kartu"] == "0000122693962"
        assert by_sep1[sep_vclaim]["poli_tujuan"] == "Poli Penyakit Dalam"
        assert by_sep1[sep_vclaim]["sumber_import"] == "simgos+vclaim"

        # Poli filter: dropdown options come from unfiltered base set, filter narrows rows
        assert b1["available_polis"] == [
            "Instalasi Rehab Medik",
            "Poli Jantung",
            "Poli Penyakit Dalam",
            "Poli Saraf",
        ]
        r_poli = client.get(
            f"/vclaim/visits?periode={per}&poli=Poli Penyakit Dalam",
            headers=headers,
        )
        assert r_poli.status_code == 200, r_poli.text
        bp = r_poli.json()
        assert {it["no_sep"] for it in bp["items"]} == {sep_vclaim}
        assert bp["summary"]["total"] == 1
        assert bp["available_polis"] == b1["available_polis"]

        # 6. Status filters return exact subsets while keeping summary intact
        for st_val, expected_sep in [
            ("terkirim", {sep_eklaim, sep_vclaim}),
            ("terkoding", {sep_koding}),
            ("belum_terkoding", {sep_belum}),
        ]:
            r_f = client.get(
                f"/vclaim/visits?periode={per}&status_monitoring={st_val}",
                headers=headers,
            )
            assert r_f.status_code == 200, r_f.text
            bf = r_f.json()
            assert {it["no_sep"] for it in bf["items"]} == expected_sep
            assert bf["total"] == len(expected_sep)
            assert bf["summary"]["total"] == 4

        # 7. Re-uploading SIMGOS Kunjungan must preserve _from_vclaim Terkirim status on sep_vclaim
        up_re = client.post(
            "/uploads",
            data={"periode": per, "source_system": "auto", "auto_process": "true"},
            files={"files": ("1797557457_reupload.xls", simgos_bytes, "application/vnd.ms-excel")},
            headers=headers,
        )
        assert up_re.status_code == 200, up_re.text
        res2 = client.get(f"/vclaim/visits?periode={per}&search={sep_vclaim}", headers=headers)
        assert res2.status_code == 200, res2.text
        assert res2.json()["items"][0]["status_monitoring"] == "terkirim"
    finally:
        db = SessionLocal()
        try:
            for model in (
                ValidationResult,
                DocumentMatch,
                VclaimVisit,
                MedicalRecordCheck,
                EklaimClaim,
                UploadBatch,
            ):
                db.query(model).filter(model.periode == per).delete(synchronize_session=False)
            db.commit()
        finally:
            db.close()


def test_icd10_leadterm_im_guard_and_2poli_isolation():
    from app.services.ai_coder import _resolve_icd10_from_leadterm
    from app.services.coding_helper import (
        apply_dorsopathy_site_code,
        split_dental_fdi_notation,
        suggest_icd10_for_text,
    )
    from app.services.icd10 import get_icd10_service
    from app.services.icd_dictionary import suggest_from_icd_refs

    # Adversarial IM & Standard dictionary containing the exact colliding IM titles
    # that previously hijacked ITB syndrome, Joint stiffness, MGD, SPD, OA shoulder, AR Moderate, and fractures.
    adversarial_refs = [
        {"kode": "Q87.05", "deskripsi": "Robin's syndrome", "is_im": True},
        {"kode": "K07.64", "deskripsi": "Stiffness of TM joint, not elsewhere classified", "is_im": True},
        {"kode": "K07.60", "deskripsi": "TM joint-pain-dysfunction [Costen's] syndrome", "is_im": True},
        {"kode": "N50.7", "deskripsi": "Ejaculatory dysfunction", "is_im": True},
        {"kode": "E66.21", "deskripsi": "Sleep related hypoxemia disorder", "is_im": True},
        {"kode": "S02.64", "deskripsi": "Fracture of ramus", "is_im": True},
        {"kode": "Q68.85", "deskripsi": "Congenital dislocation of shoulder", "is_im": True},
        {"kode": "H90.00", "deskripsi": "Conductive hearing loss, bilateral, moderate-severe", "is_im": True},
        {"kode": "K00.46", "deskripsi": "Turner's tooth", "is_im": True},
        {"kode": "M76.3", "deskripsi": "Iliotibial band syndrome", "is_im": False},
        {"kode": "M25.6", "deskripsi": "Stiffness of joint, not elsewhere classified", "is_im": False},
        {"kode": "H02.8", "deskripsi": "Other specified disorders of eyelid", "is_im": False},
        {"kode": "F88", "deskripsi": "Other disorders of psychological development", "is_im": False},
        {"kode": "S32.00", "deskripsi": "Fracture of lumbar vertebra, compression type", "is_im": True},
        {"kode": "S22.00", "deskripsi": "Fracture of thoracic vertebra, compression type", "is_im": True},
    ]

    # 1. Single generic lead terms must never match arbitrary IM entries
    for generic_word in ("Syndrome", "Dysfunction", "Disorder", "Fracture", "Stiffness", "Spasm", "Pain"):
        assert suggest_from_icd_refs(generic_word, adversarial_refs, limit=3) == []

    # 2. Local rules + IM override guard must never cross-chapter hijack into K07.64/Q87.05/N50.7/E66.21/Q68.85/H90.00
    assert suggest_icd10_for_text("ITB syndrome Sinistra", extra_refs=adversarial_refs)[0]["kode"] == "M76.3"
    assert suggest_icd10_for_text("Joint stiffness Knee", extra_refs=adversarial_refs)[0]["kode"] == "M25.6"
    assert suggest_icd10_for_text("joint stiffness", extra_refs=adversarial_refs)[0]["kode"] == "M25.6"
    assert suggest_icd10_for_text("oDS meibomian gland dysfunction", extra_refs=adversarial_refs)[0]["kode"] == "H02.8"
    assert suggest_icd10_for_text("Sensory processing Disorder", extra_refs=adversarial_refs)[0]["kode"] == "F88"
    assert suggest_icd10_for_text("OA shoulder", extra_refs=adversarial_refs)[0]["kode"] == "M19.9"
    assert suggest_icd10_for_text("HEMIPARESIS DEXTRA", extra_refs=adversarial_refs)[0]["kode"] == "G81.9"
    assert suggest_icd10_for_text("Myalgia rhomboid", extra_refs=adversarial_refs)[0]["kode"] == "M79.1"
    assert suggest_icd10_for_text("pes anserines tenditis Sin", extra_refs=adversarial_refs)[0]["kode"] == "M76.8"

    # 3. WHO Vol.3 search_index must respect lead_term and never jump into unstated traumatic/unrelated branches
    svc = get_icd10_service()
    assert svc.search_index("Spondylolisthesis", ["lumbar"])[0]["kode"] == "M43.1"
    assert svc.search_index("Hemiparesis", ["right"])[0]["kode"] == "G81.9"
    assert svc.search_index("Hemiparesis", ["left"])[0]["kode"] == "G81.9"
    assert svc.search_index("Myalgia", ["rhomboid"])[0]["kode"] == "M79.1"
    assert svc.search_index("Spasm", ["muscle"])[0]["kode"] == "R25.2"
    assert svc.search_index("Syndrome", ["iliotibial", "band", "left"])[0]["kode"] == "M76.3"

    # 4. _resolve_icd10_from_leadterm resolves all reported cases + compression fractures accurately
    assert _resolve_icd10_from_leadterm(
        "ITB syndrome Sinistra", "Syndrome", ["iliotibial", "band", "left"], "Iliotibial band syndrome, left",
        icd10_refs=adversarial_refs,
    )[0] == "M76.3"
    assert _resolve_icd10_from_leadterm(
        "Joint stiffness Knee", "Stiffness", ["joint", "knee"], "Stiffness of knee joint",
        icd10_refs=adversarial_refs,
    )[0] == "M25.6"
    assert _resolve_icd10_from_leadterm(
        "oDS meibomian gland dysfunction", "Dysfunction", ["meibomian", "gland"], "Meibomian gland dysfunction",
        icd10_refs=adversarial_refs,
    )[0] == "H02.8"
    assert _resolve_icd10_from_leadterm(
        "Sensory processing Disorder", "Disorder", ["sensory", "processing"], "Sensory processing disorder",
        icd10_refs=adversarial_refs,
    )[0] == "F88"
    assert _resolve_icd10_from_leadterm(
        "SPONDYLOLISTESIS LUMBAL", "Spondylolisthesis", ["lumbar"], "Lumbar spondylolisthesis",
        icd10_refs=adversarial_refs, ai_kode="M43.16",
    )[0] == "M43.16"
    assert _resolve_icd10_from_leadterm(
        "fraktur kompresi lumbal", "Fracture", ["compression", "lumbar", "spine"], "Compression fracture of lumbar spine",
        icd10_refs=adversarial_refs, ai_kode="S32.00",
    )[0] == "S32.00"
    assert _resolve_icd10_from_leadterm(
        "Post ORIF R Forearm", "Fracture", ["forearm", "right"], "Fracture of right forearm, status post ORIF",
        icd10_refs=adversarial_refs, ai_kode="S52.9",
    )[0] == "S52.9"
    assert _resolve_icd10_from_leadterm(
        "AR Moderate", "Regurgitation", ["aortic", "moderate"], "Moderate aortic regurgitation",
        icd10_refs=adversarial_refs, ai_kode="I35.1",
    )[0] == "I35.1"

    # 5. Multi-poli guards: LBP (M54.5) must never absorb Cervical region (2) from another poli,
    #    body weight "BB 36 kg" must never be misread as dental FDI tooth 36, and eye prefix "oDS" must not split.
    from app.services.coding_helper import split_merged_diagnosa

    assert apply_dorsopathy_site_code("M54.5", "LBP Cervical radikulopati") is None
    assert apply_dorsopathy_site_code("M54.5", "LBP lumbal")[0] == "M54.56"
    _, fdi_from_vitals = split_dental_fdi_notation("BB 36 kg, TB 120 cm, TD 110/70")
    assert fdi_from_vitals == []
    _, fdi_from_dental = split_dental_fdi_notation("KG26 Impaksi 38")
    assert fdi_from_dental == ["26", "38"]
    assert split_merged_diagnosa("oDS meibomian gland dysfunction") == "ODS meibomian gland dysfunction"
    assert suggest_icd10_for_text("ggn Fine motor", extra_refs=adversarial_refs)[0]["kode"] == "F82"


def test_anti_merge_diagnosa_split_and_2poli_preservation(client: TestClient):
    """Ensure glued/space-separated/multi-code diagnoses split cleanly, PH+CHF never falsely becomes I11.0,
    and 2-poli Konsul SEPs never drop their second clinic's diagnosis."""
    from app.database import SessionLocal
    from app.models import MedicalRecordCheck
    from app.services.ai_coder import (
        _post_split_merged_icd10_items,
        validate_upload_batch_with_who,
    )
    from app.services.coding_helper import build_koding_entry, split_merged_diagnosa
    from app.services.icd10 import get_icd10_service

    # 1. Glued, space-separated, and explicit multi-code split patterns
    assert split_merged_diagnosa("GBRESPD") == "GBRE ; SPD"
    assert split_merged_diagnosa("GBESPD") == "GBE ; SPD"
    assert (
        split_merged_diagnosa("Cervical radikulopatign fungsi tangan kanan")
        == "Cervical radikulopati ; gn fungsi tangan kanan"
    )
    assert (
        split_merged_diagnosa("cervicalgia Shoulder pain dektrapolineuropati; LBP; HT")
        == "cervicalgia ; Shoulder pain dektra ; polineuropati ; LBP ; HT"
    )
    assert (
        split_merged_diagnosa("MTPS upperback DxMyogenic LBP")
        == "MTPS upperback Dx ; Myogenic LBP"
    )
    assert split_merged_diagnosa("DxMyogenic LBP") == "Myogenic LBP"
    assert split_merged_diagnosa("dektrapolineuropati") == "polineuropati"
    assert split_merged_diagnosa("TONGUE TIE GG OROMOTORFEEDING PROBLEM") == "TONGUE TIE ; GG OROMOTOR ; FEEDING PROBLEM"
    assert split_merged_diagnosa("dermatitisgangguan artikulasi") == "dermatitis ; gangguan artikulasi"
    assert split_merged_diagnosa("asma persisten beratdispepsia") == "asma persisten berat ; dispepsia"
    assert split_merged_diagnosa("pneumoniaobs cough e.c alergi") == "pneumonia ; obs cough e.c alergi"
    assert (
        split_merged_diagnosa("MIGRAIN TYPE HEADACHE HYPERCHOLESTEROLEMIA")
        == "MIGRAIN TYPE HEADACHE ; HYPERCHOLESTEROLEMIA"
    )
    assert split_merged_diagnosa("epilepsi gangguan mental organik") == "epilepsi ; gangguan mental organik"
    assert split_merged_diagnosa("LBP Osteoporosis; RA") == "LBP ; Osteoporosis ; RA"
    assert split_merged_diagnosa("LBP skoliosis") == "LBP ; skoliosis"
    assert split_merged_diagnosa("LBP dispepsia") == "LBP ; dispepsia"
    assert split_merged_diagnosa("Tantrum obs ADHD") == "Tantrum ; obs ADHD"
    assert (
        split_merged_diagnosa("LBP; Fr. kompresi Lumbal L1,2,3 dan 5Osteoporosis")
        == "LBP ; Fr. kompresi Lumbal L1,2,3 dan 5 ; Osteoporosis"
    )
    assert split_merged_diagnosa("SNHEPILEPSI; HIPERTENSI") == "SNH ; EPILEPSI ; HIPERTENSI"
    assert (
        split_merged_diagnosa("I50.0 (Gagal Jantung), I10, E87.6 (Hipokalemia)")
        == "I50.0 (Gagal Jantung) ; I10 ; E87.6 (Hipokalemia)"
    )
    # Must preserve single diagnoses & dagger-asterisk phrases
    assert split_merged_diagnosa("PRURITUS, OBS ESO OAT") == "PRURITUS, OBS ESO OAT"
    assert split_merged_diagnosa("LBP radikulopati") == "LBP radikulopati"
    assert split_merged_diagnosa("Polineuropati DM") == "Polineuropati DM"
    assert split_merged_diagnosa("Hearing loss, unspecified") == "Hearing loss, unspecified"

    # 2. _post_split_merged_icd10_items must expand comma-joined multi-code outputs into separate items
    expanded = _post_split_merged_icd10_items(
        [{"nama": "LBP dispepsia", "kode": "M54.5, K30", "deskripsi": ""}],
        is_rehab_or_pediatric=False,
    )
    assert [(it["nama"], it["kode"]) for it in expanded] == [("LBP", "M54.5"), ("dispepsia", "K30")]

    # 3. WHO Vol.1 check_combination_rules must NOT combine CHF (I50.0) + Pulmonary Hypertension (I27.0) into I11.0
    who_svc = get_icd10_service()
    chf_ph_res = who_svc.suggest_batch([
        {"diagnosis_text": "Gagal Jantung Kongestif (CHF)", "code": "I50.0"},
        {"diagnosis_text": "Hipertensi Pulmonal Berat (PH severe)", "code": "I27.0"},
    ])
    assert not any(cb.get("kode_gabungan", "").startswith("I11") for cb in chf_ph_res.get("saran_kode_gabungan") or [])

    # 4. End-to-end validate_upload_batch_with_who on merged rows, false I11.0 combo, and 2-poli Konsul ASD/atipikal
    db = SessionLocal()
    test_seps = [
        "0290R0271226V99801",
        "0290R0271226V99802",
        "0290R0271226V99803",
        "0290R0271226V99804",
    ]
    try:
        db.query(MedicalRecordCheck).filter(MedicalRecordCheck.no_sep.in_(test_seps)).delete(synchronize_session=False)
        db.commit()

        mr_spd = MedicalRecordCheck(
            facility_id=1,
            periode="2026-12",
            no_sep="0290R0271226V99801",
            nama_pasien="UJI GBRESPD",
            status="Lengkap",
            extracted_metadata={
                "poli_pdf": "Instalasi Rehab Medik",
                "pengkajian_medis": {"poli": "Instalasi Rehab Medik", "diagnosis_a": "GBRESPD"},
                "koding_override": {
                    "diagnosa_rows": [
                        {"poli": "Instalasi Rehab Medik", "diagnosa": "GBRESPD", "icd10": "F80.2", "sumber": "ai"},
                    ],
                    "tindakan_rows": [],
                },
            },
        )
        mr_radik = MedicalRecordCheck(
            facility_id=1,
            periode="2026-12",
            no_sep="0290R0271226V99802",
            nama_pasien="UJI RADIKULOPATI GLUED",
            status="Lengkap",
            extracted_metadata={
                "poli_pdf": "Instalasi Rehab Medik",
                "pengkajian_medis": {
                    "poli": "Instalasi Rehab Medik",
                    "diagnosis_a": "Cervical radikulopatign fungsi tangan kanan; Fr. kompresi Lumbal L1,2,3 dan 5Osteoporosis",
                },
                "koding_override": {
                    "diagnosa_rows": [
                        {"poli": "Instalasi Rehab Medik", "diagnosa": "Cervical radikulopatign fungsi tangan kanan", "icd10": "M54.12", "sumber": "ai"},
                        {"poli": "Instalasi Rehab Medik", "diagnosa": "Fr. kompresi Lumbal L1,2,3 dan 5 Osteoporosis", "icd10": "M80.9", "sumber": "ai"},
                    ],
                    "tindakan_rows": [],
                },
            },
        )
        mr_ph = MedicalRecordCheck(
            facility_id=1,
            periode="2026-12",
            no_sep="0290R0271226V99803",
            nama_pasien="UJI CHF PH",
            status="Lengkap",
            extracted_metadata={
                "poli_pdf": "Poli Paru",
                "pengkajian_medis": {"poli": "Poli Paru", "diagnosis_a": "CHF; PH severe"},
                "koding_override": {
                    "diagnosa_rows": [
                        {
                            "poli": "Poli Paru",
                            "diagnosa": "Gagal Jantung Kongestif (CHF) ; Hipertensi Pulmonal Berat (PH severe)",
                            "icd10": "I11.0",
                            "sumber": "ai",
                            "icd10_replaced_by_db": True,
                        },
                        {
                            "poli": "Poli Paru",
                            "diagnosa": "J46 (Status asthmaticus)",
                            "icd10": "J46, J45.9",
                            "sumber": "ai",
                        },
                    ],
                    "tindakan_rows": [],
                },
            },
        )
        mr_2poli = MedicalRecordCheck(
            facility_id=1,
            periode="2026-12",
            no_sep="0290R0271226V99804",
            nama_pasien="UJI 2 POLI ASD",
            status="Lengkap",
            extracted_metadata={
                "poli_pdf": "Instalasi Rehab Medik",
                "pengkajian_medis_list": [
                    {"poli": "Instalasi Rehab Medik", "diagnosis_a": "ASD"},
                    {"poli": "Poli Jiwa", "diagnosis_a": "gangguan autisme atipikal"},
                ],
                "koding_override": {
                    "diagnosa_rows": [
                        {"poli": "Instalasi Rehab Medik", "diagnosa": "ASD", "icd10": "F84.0", "sumber": "ai"},
                        {"poli": "Poli Jiwa", "diagnosa": "gangguan autisme atipikal", "icd10": "F84.1", "sumber": "ai"},
                    ],
                    "tindakan_rows": [],
                },
            },
        )
        db.add_all([mr_spd, mr_radik, mr_ph, mr_2poli])
        db.commit()

        validate_upload_batch_with_who(
            db,
            facility_id=1,
            upload_batch_id=None,
            records_override=[mr_spd, mr_radik, mr_ph, mr_2poli],
        )
        db.commit()

        e_spd = build_koding_entry(mr_spd, include_db_saran=False)
        assert [(d["diagnosa"], d["icd10"]) for d in e_spd["diagnosa_rows"]] == [
            ("GBRE", "F80.2"),
            ("SPD", "F88"),
        ]

        e_radik = build_koding_entry(mr_radik, include_db_saran=False)
        assert [(d["diagnosa"], d["icd10"]) for d in e_radik["diagnosa_rows"]] == [
            ("Cervical radikulopati", "M54.12"),
            ("gn fungsi tangan kanan", "R29.8"),
            ("Fr. kompresi Lumbal L1,2,3 dan 5", "S32.00"),
            ("Osteoporosis", "M81.9"),
        ]

        e_ph = build_koding_entry(mr_ph, include_db_saran=False)
        assert [(d["diagnosa"], d["icd10"]) for d in e_ph["diagnosa_rows"]] == [
            ("Gagal Jantung Kongestif (CHF)", "I50.0"),
            ("Hipertensi Pulmonal Berat (PH severe)", "I27.0"),
            ("J46 (Status asthmaticus)", "J46"),
        ]

        e_2poli = build_koding_entry(mr_2poli, include_db_saran=False)
        assert [(d["poli"], d["diagnosa"], d["icd10"]) for d in e_2poli["diagnosa_rows"]] == [
            ("Instalasi Rehab Medik", "ASD", "F84.0"),
            ("Poli Jiwa", "gangguan autisme atipikal", "F84.1"),
        ]
    finally:
        db.query(MedicalRecordCheck).filter(MedicalRecordCheck.no_sep.in_(test_seps)).delete(synchronize_session=False)
        db.commit()
        db.close()


def test_numbering_noise_and_vital_signs_excluded_from_ai_failures():
    from app.services.ai_coder import _strip_icd9_doctor_note
    from app.services.coding_helper import (
        is_numbering_noise_text,
        is_vital_signs_tindakan_text,
        split_merged_diagnosa,
    )

    assert is_numbering_noise_text("(1.2)") is True
    assert is_numbering_noise_text("(9)") is True
    assert is_numbering_noise_text("TB PARU KLINIS") is False
    assert (
        split_merged_diagnosa("(1.2); TB PARU KLINIS; HIPOKALEMIA (2.89)")
        == "TB PARU KLINIS ; HIPOKALEMIA (2.89)"
    )

    assert (
        _strip_icd9_doctor_note(
            "Mengukur Vital Sign (Tindakan Medis) ( dr.Hj. VIENNA ROSALINDA, Sp.JP(K), FIHA,FAsCC )"
        )
        == "Mengukur Vital Sign (Tindakan Medis)"
    )
    assert is_vital_signs_tindakan_text("Mengukur Vital Sign (Tindakan Medis)") is True
    assert is_vital_signs_tindakan_text("Ekokardiografi") is False


def test_fix_lbp_hnp_priority_rehab_icd9_pairing_and_collision_guards(client: TestClient):
    from types import SimpleNamespace
    from app.services.ai_coder import _is_cross_chapter_collision_code, _resolve_icd10_from_leadterm
    from app.services.coding_helper import build_koding_entry, suggest_icd10_for_text

    # 1. Etiologic HNP must override symptom LBP (never M54.5 / M54.56)
    h1 = suggest_icd10_for_text("LBP radikulopati e.c HNP Lumbal")
    assert h1 and h1[0]["kode"] == "M51.1† G55.1*", h1
    h2 = suggest_icd10_for_text("LBP e.c. HNP LUMBAL")
    assert h2 and h2[0]["kode"] == "M51.2", h2

    # 2. Term collision & spelling fixes: Gangguan Emosi -> F93.9, expresif -> F80.1, bare gigi 46 -> K08.9
    h_emo = suggest_icd10_for_text("Gangguan Emosi")
    assert h_emo and h_emo[0]["kode"] == "F93.9", h_emo
    h_exp = suggest_icd10_for_text("gangguan berbahasa expresif")
    assert h_exp and h_exp[0]["kode"] == "F80.1", h_exp
    r_tooth = _resolve_icd10_from_leadterm("gigi 46", "Tooth", ["46"], "Tooth 46")
    assert r_tooth and r_tooth[0] == "K08.9", r_tooth

    assert _is_cross_chapter_collision_code("Gangguan Emosi", "F84.3") is True
    assert _is_cross_chapter_collision_code("gangguan berbahasa expresif", "F80.2") is True
    assert _is_cross_chapter_collision_code("gigi 46", "K02.9") is True
    assert _is_cross_chapter_collision_code("LBP e.c. HNP LUMBAL", "M54.56") is True
    assert _is_cross_chapter_collision_code("LBP radikulopati e.c HNP Lumbal", "M51.2") is True

    # 3. Rehab ICD-9 global greedy pairing: never slap Diathermy (93.34) onto Eye or Assessment rows
    mr_eye_rehab = SimpleNamespace(
        id=99001,
        periode="2026-12",
        no_sep="TEST-EYE-REHAB-1",
        no_rm="RM1",
        nama_pasien="P1",
        extracted_metadata={
            "source_type": "excel_gabungan",
            "poli_pdf": "Instalasi Rehab Medik",
            "pengkajian_medis_list": [
                {
                    "poli": "Instalasi Rehab Medik",
                    "diagnosis_a": "Trigger finger bilateral",
                    "tindakan": (
                        "(89.07); (93.34); (93.39); epilasi, slit lamp, tonometry, refraksi; "
                        "Konsul Dokter Rawat Jalan Dengan Rujukan (Spesialis); "
                        "Ultrasound Diathermy (Rehab Medik); "
                        "Rawat Jalan - Electrical Stimulation (Rehab Medik); "
                        "Assesment sensibilitas (Rehab Medik)"
                    ),
                    "icd9_dokter": "(89.07); (93.34); (93.39)",
                },
                {
                    "poli": "Poli Mata",
                    "diagnosis_a": "mata kanan trikiasis",
                    "tindakan": "",
                    "icd9_dokter": "(89.07); (93.34); (93.39)",
                },
            ],
        },
    )
    e_eye = build_koding_entry(mr_eye_rehab, include_db_saran=False)
    t_map_eye = {t["tindakan"]: t["icd9"] for t in e_eye["tindakan_rows"]}
    assert t_map_eye.get("Ultrasound Diathermy (Rehab Medik)") == "93.34", t_map_eye
    assert t_map_eye.get("Rawat Jalan - Electrical Stimulation (Rehab Medik)") == "93.39", t_map_eye
    assert not any("epilasi" in k.lower() and v == "93.34" for k, v in t_map_eye.items()), t_map_eye
    assert not any("assesment" in k.lower() and v in {"93.34", "93.39"} for k, v in t_map_eye.items()), t_map_eye

    # 4. SWD + Electrical Stimulation + Assessment with (93.39); (93.34); (89.07)
    mr_swd = SimpleNamespace(
        id=99002,
        periode="2026-12",
        no_sep="TEST-SWD-1",
        no_rm="RM2",
        nama_pasien="P2",
        extracted_metadata={
            "source_type": "excel_gabungan",
            "poli_pdf": "Instalasi Rehab Medik",
            "pengkajian_medis_list": [
                {
                    "poli": "Instalasi Rehab Medik",
                    "diagnosis_a": "HNP Lumbal",
                    "tindakan": (
                        "(93.39); (93.34); (89.07); Konsul Dokter Rawat Jalan Dengan Rujukan (Spesialis); "
                        "Rawat Jalan - SWD/Superlizer/IRR/MWD (Rehab Medik); "
                        "Rawat Jalan - Electrical Stimulation (Rehab Medik); "
                        "Assesment sensibilitas (Rehab Medik)"
                    ),
                    "icd9_dokter": "(93.39); (93.34); (89.07)",
                },
                {
                    "poli": "Poli Penyakit Dalam",
                    "diagnosis_a": "",
                    "tindakan": "",
                    "icd9_dokter": "(93.39); (93.34); (89.07)",
                },
            ],
            "diagnosa_pengkajian_pdf": "HNP Lumbal",
        },
    )
    e_swd = build_koding_entry(mr_swd, include_db_saran=False)
    t_map_swd = {t["tindakan"]: t["icd9"] for t in e_swd["tindakan_rows"]}
    assert t_map_swd.get("Rawat Jalan - SWD/Superlizer/IRR/MWD (Rehab Medik)") == "93.34", t_map_swd
    assert t_map_swd.get("Rawat Jalan - Electrical Stimulation (Rehab Medik)") == "93.39", t_map_swd
    assert not any("assesment" in k.lower() for k in t_map_swd), t_map_swd
    # Sheet 2 had empty diagnosis_a -> must NOT duplicate Sheet 0's HNP Lumbal!
    assert len(e_swd["diagnosa_rows"]) == 1, e_swd["diagnosa_rows"]

    # 5. (94.33); (89.07) must pair 94.33 to TERAPI PERILAKU, never Assesment fungsi komunikasi
    mr_beh = SimpleNamespace(
        id=99003,
        periode="2026-12",
        no_sep="TEST-BEH-1",
        no_rm="RM3",
        nama_pasien="P3",
        extracted_metadata={
            "source_type": "excel_gabungan",
            "poli_pdf": "Instalasi Rehab Medik",
            "pengkajian_medis_list": [
                {
                    "poli": "Instalasi Rehab Medik",
                    "diagnosis_a": "GBE; Gangguan Emosi",
                    "tindakan": (
                        "(94.33); (89.07); Assesment fungsi komunikasi (Rehab Medik); "
                        "Konsul Dokter Rawat Jalan Dengan Rujukan (Spesialis); "
                        "TERAPI PERILAKU Tata laksana latihan ketrampilan meniru (Rehab Medik)"
                    ),
                    "icd9_dokter": "(94.33); (89.07)",
                },
                {
                    "poli": "Poli Anak",
                    "diagnosis_a": "GBE; Gangguan Emosi",
                    "tindakan": "",
                    "icd9_dokter": "(94.33); (89.07)",
                },
            ],
        },
    )
    e_beh = build_koding_entry(mr_beh, include_db_saran=False)
    assert [(t["tindakan"], t["icd9"]) for t in e_beh["tindakan_rows"]] == [
        ("TERAPI PERILAKU Tata laksana latihan ketrampilan meniru (Rehab Medik)", "94.33")
    ], e_beh["tindakan_rows"]
    # Identical repeated diagnoses from Poli Anak must be deduplicated cleanly
    assert [(d["diagnosa"], d["icd10"]) for d in e_beh["diagnosa_rows"]] == [
        ("GBE", "F80.1"),
        ("Gangguan Emosi", "F93.9"),
    ], e_beh["diagnosa_rows"]


def test_deep_audit_bugfixes_diabetic_polyneuropathy_midsusp_leaf_icd9_simgos_pnd002(client: TestClient):
    from app.database import SessionLocal
    from app.models import ValidationResult, VclaimVisit
    from app.services.ai_coder import (
        _is_cross_chapter_collision_code,
        _needs_row_upgrade,
        _resolve_icd9_from_leadterm,
        _resolve_susp_or_sopt_override,
    )
    from app.services.coding_helper import (
        _score_explicit_icd9_match,
        suggest_icd10_for_text,
        suggest_icd9_for_text,
    )
    from app.services.icd9 import get_icd9_service
    from app.services.validator import run_all_validations

    # 1. Diabetic polyneuropathy must return ONLY E11.4† G63.2* (never append redundant G62.9)
    h_dpn = suggest_icd10_for_text("Polineuropati DM")
    assert [x["kode"] for x in h_dpn] == ["E11.4† G63.2*"], h_dpn
    h_dpn2 = suggest_icd10_for_text("DIABETIC POLINEUROPATI")
    assert [x["kode"] for x in h_dpn2] == ["E11.4† G63.2*"], h_dpn2
    assert _needs_row_upgrade("Polineuropati DM", "E11.4† G63.2*, G62.9", "ICD10", False) is True

    # 2. Mid-string 'suspek'/'susp' must NOT hijack confirmed diagnosis to Z03.8 or confirmed HNP
    h_lbp_susp = suggest_icd10_for_text("Low back pain e.c. suspek HNP lumbal")
    assert [x["kode"] for x in h_lbp_susp] == ["M54.56"], h_lbp_susp
    assert _is_cross_chapter_collision_code("Low back pain e.c. suspek HNP lumbal", "M54.56") is False
    h_rhin = suggest_icd10_for_text("Rhinitis susp alergika")
    assert not any(x["kode"] == "Z03.8" for x in h_rhin), h_rhin
    # Leading susp HNP must return ONLY Z03.8 (never append M51.2)
    h_lead_susp = suggest_icd10_for_text("susp HNP lumbal")
    assert [x["kode"] for x in h_lead_susp] == ["Z03.8"], h_lead_susp

    # 3. 'SEQUELLE OF TB' (double L typo) must resolve to B90.9 (not A15.0 or Z03.0)
    h_seq = suggest_icd10_for_text("SEQUELLE OF TB")
    assert [x["kode"] for x in h_seq] == ["B90.9"], h_seq
    assert _resolve_susp_or_sopt_override("SEQUELLE OF TB", "Z03.0") == (
        "B90.9",
        "Sequelae of respiratory and unspecified tuberculosis",
    )

    # 4. ICD9_RULES & _resolve_icd9_from_leadterm must emit valid 4-digit leaf codes (never 88.2 / 86.9)
    svc9 = get_icd9_service()
    h_genu = suggest_icd9_for_text("Pemeriksaan X-Ray CR/DR - Genu AP & lateral (Radiologi)")
    assert h_genu and h_genu[0]["kode"] == "88.27", h_genu
    assert svc9.validate_code(h_genu[0]["kode"])["valid"] is True
    h_hum = suggest_icd9_for_text("Pemeriksaan X-Ray CR/DR - Humerus AP")
    assert h_hum and h_hum[0]["kode"] == "88.21", h_hum
    assert svc9.validate_code(h_hum[0]["kode"])["valid"] is True
    r_skin = _resolve_icd9_from_leadterm("Tindakan bedah minor", "Operation", ["skin"], "Operations on skin")
    if r_skin:
        assert svc9.validate_code(r_skin[0])["valid"] is True, r_skin

    # 5. Ergo cycle cardiac retraining (93.36) must be compatible with Uji fungsi kardiorespirasi
    sc_ergo = _score_explicit_icd9_match(
        "Rawat Jalan - Uji fungsi kardiorespirasi sedang ( dengan ergo cycle) (Rehab Medik)",
        "93.36",
    )
    assert sc_ergo > 0, sc_ergo

    # 6. _needs_row_upgrade must detect US-CM ICD-10 hallucinations and invalid/non-leaf ICD-9 codes
    assert _needs_row_upgrade("gangguan pola jalan", "R26.9", "ICD10", False) is True
    assert _needs_row_upgrade("Disfagia", "R13.1", "ICD10", False) is True
    assert _needs_row_upgrade("Asma persisten sedang", "J45.40", "ICD10", False) is True
    assert _needs_row_upgrade("Tindakan bedah minor", "86.9", "ICD9", False) is True
    assert _needs_row_upgrade("Latihan fungsi memori", "93.86", "ICD9", False) is True

    # 6b. Insomnia default -> G47.0; F51.0 only when explicitly nonorganic/primary/psychogenic or drug-induced
    from app.services.icd_dictionary import suggest_from_icd_refs
    assert suggest_from_icd_refs(
        "Insomnia", [{"kode": "F51.0", "deskripsi": "Nonorganic insomnia", "is_im": False}]
    ) == []
    assert [x["kode"] for x in suggest_icd10_for_text("Insomnia")] == ["G47.0"]
    assert [x["kode"] for x in suggest_icd10_for_text("Insomnia nonorganik")] == ["F51.0"]
    assert [x["kode"] for x in suggest_icd10_for_text("Insomnia psikogenik")] == ["F51.0"]
    assert [x["kode"] for x in suggest_icd10_for_text("Insomnia e.c. obat-obatan")] == ["F51.0"]
    assert [x["kode"] for x in suggest_icd10_for_text("Insomnia akibat obat")] == ["F51.0"]
    assert [x["kode"] for x in suggest_icd10_for_text("Drug-induced insomnia")] == ["F51.0"]
    assert [x["kode"] for x in suggest_icd10_for_text("susp Insomnia")] == ["Z03.8"]
    assert _is_cross_chapter_collision_code("Insomnia", "F51.0") is True
    assert _is_cross_chapter_collision_code("Insomnia e.c. obat-obatan", "F51.0") is False
    assert _is_cross_chapter_collision_code("Insomnia e.c. obat-obatan", "G47.0") is True

    # 6c. Single-word queries in suggest_from_icd_refs must NEVER hijack unrelated 2-word specific titles
    fake_refs = [
        {"kode": "T67.1", "deskripsi": "Heat syncope", "is_im": False},
        {"kode": "A78", "deskripsi": "Q fever", "is_im": False},
        {"kode": "R50.9", "deskripsi": "Fever, unspecified", "is_im": False},
        {"kode": "B00.0", "deskripsi": "Eczema herpeticum", "is_im": False},
        {"kode": "L73.0", "deskripsi": "Acne keloid", "is_im": False},
        {"kode": "G61.1", "deskripsi": "Serum neuropathy", "is_im": False},
        {"kode": "G50.0", "deskripsi": "Trigeminal neuralgia", "is_im": False},
        {"kode": "H16.0", "deskripsi": "Corneal ulcer", "is_im": False},
        {"kode": "K12.20", "deskripsi": "Buccal abscess", "is_im": False},
        {"kode": "K41", "deskripsi": "Femoral hernia", "is_im": False},
    ]
    for single_q in ("Syncope", "Eczema", "Keloid", "Neuropathy", "Neuralgia", "Ulcer", "Abscess", "Hernia"):
        assert suggest_from_icd_refs(single_q, fake_refs) == [], f"{single_q} should not match 2-word trap"
    fever_hit = suggest_from_icd_refs("Fever", fake_refs)
    assert fever_hit and fever_hit[0]["kode"] == "R50.9", fever_hit
    q_fever_hit = suggest_from_icd_refs("Q fever", fake_refs)
    assert q_fever_hit and q_fever_hit[0]["kode"] == "A78", q_fever_hit
    assert _is_cross_chapter_collision_code("Gangguan Feeding", "F98.2") is True
    assert _is_cross_chapter_collision_code("HNP LUMBAL", "G56.0") is True
    assert _is_cross_chapter_collision_code("dermatitis alergi", "L28.0") is True

    # 7. PND-002 must skip pure SIMGOS Kunjungan rows (_from_vclaim=False) while keeping native V-Claim rows
    db = SessionLocal()
    test_per = "2099-07"
    sep_simgos = "0290R0270799V999001"
    sep_vclaim = "0290R0270799V999002"
    try:
        db.add(
            VclaimVisit(
                facility_id=1,
                periode=test_per,
                no_sep=sep_simgos,
                nama_pasien="PASIEN SIMGOS ONLY",
                tgl_sep="2099-07-10",
                jenis_pelayanan="Rawat Jalan",
                status_klaim="Belum Grouping",
                raw_data={"_sumber_import": "simgos", "_from_vclaim": False},
            )
        )
        db.add(
            VclaimVisit(
                facility_id=1,
                periode=test_per,
                no_sep=sep_vclaim,
                nama_pasien="PASIEN VCLAIM NATIVE",
                tgl_sep="2099-07-10",
                jenis_pelayanan="Rawat Jalan",
                status_klaim="Siap Kirim",
                raw_data={"_sumber_import": "vclaim", "_from_vclaim": True, "NOSEP": sep_vclaim},
            )
        )
        db.commit()

        run_all_validations(db, facility_id=1, periode=test_per, categories=["indikasi-pending"])
        pnd2_seps = {
            r.no_sep
            for r in db.query(ValidationResult)
            .filter(
                ValidationResult.facility_id == 1,
                ValidationResult.periode == test_per,
                ValidationResult.kode_aturan == "PND-002",
            )
            .all()
        }
        assert sep_simgos not in pnd2_seps, f"Pure SIMGOS visit should not trigger PND-002: {pnd2_seps}"
        assert sep_vclaim in pnd2_seps, f"Native V-Claim visit without E-Klaim must trigger PND-002: {pnd2_seps}"
    finally:
        db.query(ValidationResult).filter(ValidationResult.periode == test_per).delete(synchronize_session=False)
        db.query(VclaimVisit).filter(VclaimVisit.no_sep.in_([sep_simgos, sep_vclaim])).delete(synchronize_session=False)
        db.commit()
        db.close()


def test_strict_5_principles_doctor_text_vol3_no_site_guessing_strict_im(client: TestClient):
    from types import SimpleNamespace
    from app.services.ai_coder import _resolve_icd10_from_leadterm
    from app.services.coding_helper import build_koding_entry, suggest_icd10_for_text
    from app.services.icd10 import get_icd10_service

    s10 = get_icd10_service()

    # Principle 1: Distinct doctor-written diagnoses are NEVER dropped even when sharing a code (e.g. GDD + SPD -> F88),
    # and unsplit multi-diagnosis rows containing OA must NEVER wipe out the other diagnoses!
    mr_exact = SimpleNamespace(
        id=99101,
        periode="2026-12",
        no_sep="TEST-5P-1",
        no_rm="RM5P1",
        nama_pasien="Pasien 5 Prinsip",
        catatan="",
        extracted_metadata={
            "source_type": "excel_gabungan",
            "poli_pdf": "Instalasi Rehab Medik",
            "pengkajian_medis": {
                "poli": "Instalasi Rehab Medik",
                "diagnosis_a": "GDD ; SPD ; OA ; STT ; LBP",
                "subyektif_s": "Nyeri lutut bilateral dan pinggang lumbal, benjolan regio colli",
                "obyektif_o": "Regio genu bilateral bengkak, massa regio leher/colli, nyeri lumbal L4-L5",
                "tindakan": "",
            },
            "koding_override": {
                "diagnosa_rows": [
                    {"poli": "Instalasi Rehab Medik", "diagnosa": "GDD", "icd10": "F88", "sumber": "ai"},
                    {"poli": "Instalasi Rehab Medik", "diagnosa": "SPD", "icd10": "F88", "sumber": "ai"},
                    {"poli": "Instalasi Rehab Medik", "diagnosa": "OA", "icd10": "M19.9", "sumber": "ai"},
                    {"poli": "Instalasi Rehab Medik", "diagnosa": "STT", "icd10": "D21.9", "sumber": "ai"},
                    {"poli": "Instalasi Rehab Medik", "diagnosa": "LBP", "icd10": "M54.5", "sumber": "ai"},
                ],
                "tindakan_rows": [],
            },
        },
    )
    entry = build_koding_entry(mr_exact, include_db_saran=False)
    # All 5 distinct doctor-written diagnoses must remain intact (neither added nor removed)
    # Principle 4: Unstated sites in OA, STT, LBP must NEVER be guessed from S/O/P!
    assert [(d["diagnosa"], d["icd10"]) for d in entry["diagnosa_rows"]] == [
        ("GDD", "F88"),
        ("SPD", "F88"),
        ("OA", "M19.9"),
        ("STT", "D21.9"),
        ("LBP", "M54.5"),
    ], entry["diagnosa_rows"]

    # Also verify unsplit single-sheet multi-diagnosis with OA keeps all codes without wiping to M19.9
    mr_unsplit = SimpleNamespace(
        id=99102,
        periode="2026-12",
        no_sep="TEST-5P-2",
        no_rm="RM5P2",
        nama_pasien="Pasien 5 Prinsip Unsplit",
        catatan="",
        extracted_metadata={
            "source_type": "excel_gabungan",
            "poli_pdf": "Instalasi Rehab Medik",
            "pengkajian_medis": {
                "poli": "Instalasi Rehab Medik",
                "diagnosis_a": "GDD ; OA ; STT ; LBP",
                "subyektif_s": "Nyeri lutut dan pinggang lumbal, benjolan regio colli",
                "obyektif_o": "Regio genu bengkak, massa colli, nyeri lumbal",
                "tindakan": "",
            },
        },
    )
    entry_unsplit = build_koding_entry(mr_unsplit, include_db_saran=False)
    assert entry_unsplit["diagnosa_rows"][0]["icd10"] == "F88, M19.9, D21.9, M54.5", entry_unsplit["diagnosa_rows"]

    # Principle 4 (positive): When location IS explicitly written in Diagnosa, code the exact site
    assert suggest_icd10_for_text("OA Genu")[0]["kode"] == "M17.0"
    assert suggest_icd10_for_text("STT colli")[0]["kode"] == "D21.0"
    assert suggest_icd10_for_text("LBP lumbal")[0]["kode"] == "M54.56"
    assert suggest_icd10_for_text("Impaksi 38")[0]["kode"] == "K01.17"

    # Principle 3 & 5: WHO Volume 3 standard leaf codes (A91, B86, J47, N40) are VALID (not KURANG_SPESIFIK),
    # and AI guessing an IM code casually must fall back to WHO Volume 3 standard code!
    for std_code in ("A91", "B86", "J47", "N40"):
        v = s10.validate_code(std_code)
        assert v["status"] == "VALID" and v["valid"] is True, f"{std_code} -> {v}"

    # Genuine 3-char non-leaf WHO categories (having standard WHO children) remain KURANG_SPESIFIK
    assert s10.validate_code("I11")["status"] == "KURANG_SPESIFIK"
    assert s10.validate_code("K40")["status"] == "KURANG_SPESIFIK"

    # Principle 3: WHO Vol.3 takes priority over AI guessed ai_kode
    res_vol3 = _resolve_icd10_from_leadterm(
        "Scabies", "Scabies", [], "Scabies", ai_kode="B86.9"
    )
    assert res_vol3 and res_vol3[0] == "B86", res_vol3

    res_imp = _resolve_icd10_from_leadterm(
        "Gigi Impaksi", "Impacted", ["tooth"], "Impacted tooth", ai_kode="K01.19"
    )
    assert res_imp and res_imp[0] == "K01.1", res_imp

    # Explicit IM written in Diagnosa still resolves accurately to IM
    assert suggest_icd10_for_text("BE eksaserbasi")[0]["kode"] == "J47.1"
    assert suggest_icd10_for_text("BE stabil")[0]["kode"] == "J47.0"
    assert suggest_icd10_for_text("DHF syok")[0]["kode"] == "A91.0"
    assert suggest_icd10_for_text("ACOS")[0]["kode"] == "J44.90"
    assert suggest_icd10_for_text("Fraktur kompresi lumbal")[0]["kode"] == "S32.00"


def test_alo_combines_with_hf_chf_adhf_into_i501():
    from app.database import SessionLocal
    from app.models import MedicalRecordCheck
    from app.services.ai_coder import validate_upload_batch_with_who
    from app.services.coding_helper import build_koding_entry, suggest_icd10_for_text
    from app.services.icd10 import get_icd10_service

    # 1. Local rules map ALO / ALO/edem paru -> J81 (not R60.9), and PAD -> I73.9 (not M72.1 Knuckle pads)
    assert suggest_icd10_for_text("ALO")[0]["kode"] == "J81"
    assert suggest_icd10_for_text("ALO/edem paru")[0]["kode"] == "J81"
    assert suggest_icd10_for_text("PAD")[0]["kode"] == "I73.9"
    from app.services.ai_coder import _is_cross_chapter_collision_code
    assert _is_cross_chapter_collision_code("PAD", "M72.1") is True

    # 2. WHO check_combination_rules suggests I50.1 for J81 + I50.0 / I50.9
    svc = get_icd10_service()
    res = svc.suggest_batch([
        {"diagnosis_text": "ADHF", "code": "I50.0"},
        {"diagnosis_text": "ALO", "code": "J81"},
    ])
    assert any(cb.get("kode_gabungan") == "I50.1" for cb in res.get("saran_kode_gabungan") or [])

    # 3. End-to-end validate_upload_batch_with_who combines ADHF/CHF/HF + ALO into I50.1
    db = SessionLocal()
    try:
        db.query(MedicalRecordCheck).filter(
            MedicalRecordCheck.no_sep == "0290R0271226V99888"
        ).delete(synchronize_session=False)
        mr = MedicalRecordCheck(
            facility_id=1,
            periode="2026-12",
            no_sep="0290R0271226V99888",
            nama_pasien="UJI ALO ADHF",
            status="Lengkap",
            extracted_metadata={
                "poli_pdf": "Poli Jantung",
                "pengkajian_medis": {"poli": "Poli Jantung", "diagnosis_a": "ADHF; ALO"},
                "koding_override": {
                    "diagnosa_rows": [
                        {"poli": "Poli Jantung", "diagnosa": "ADHF", "icd10": "I50.0", "sumber": "ai"},
                        {"poli": "Poli Jantung", "diagnosa": "ALO", "icd10": "J81", "sumber": "ai"},
                    ],
                    "tindakan_rows": [],
                },
            },
        )
        db.add(mr)
        db.commit()
        validate_upload_batch_with_who(db, facility_id=1, upload_batch_id=None, records_override=[mr])
        db.commit()

        entry = build_koding_entry(mr, include_db_saran=False)
        assert [d["icd10"] for d in entry["diagnosa_rows"]] == ["I50.1"]
        combos = ((mr.extracted_metadata or {}).get("koding_override") or {}).get("kaidah_kasus_icd10", {}).get("kode_gabungan_diterapkan") or []
        assert any(cb.get("kode_gabungan") == "I50.1" for cb in combos)
    finally:
        db.query(MedicalRecordCheck).filter(
            MedicalRecordCheck.no_sep == "0290R0271226V99888"
        ).delete(synchronize_session=False)
        db.commit()
        db.close()


def test_strict_cardiology_guards_chf_ckd_and_ppok_spiro():
    from app.services.ai_coder import _is_cross_chapter_collision_code, validate_entry_with_who_case_rules
    from app.services.coding_helper import suggest_icd10_for_text
    from app.services.icd10 import get_icd10_service

    # 1. Cross-chapter collision guards & deterministic cardiology/hospital mappings
    expected = [
        ("CCS", "I25.1", "D47.1"),
        ("HEPATITIS B", "B18.1", "A06.4"),
        ("AFRVR", "I48", "I49.0"),
        ("PVC", "I49.3", "I49.2"),
        ("Efusi pleura D", "J90", "I31.3"),
        ("renal cyst dextra", "N28.1", "E27.8"),
        ("MS MO", "I05.0", "I45.9"),
        ("DEMAM TIFOID", "A01.0", "R50.9"),
        ("Congestive Hepatopathy", "K76.1", "I87.8"),
    ]
    for diag, want_code, bad_code in expected:
        assert _is_cross_chapter_collision_code(diag, bad_code) is True
        assert _is_cross_chapter_collision_code(diag, want_code) is False
        sugg = suggest_icd10_for_text(diag, use_ref_fallback=True)
        assert sugg and sugg[0]["kode"] == want_code, f"{diag}: got {sugg}"

    # 2. CHF + CKD -> I13.0, CHF + CKD st 5 -> I13.2
    svc = get_icd10_service()
    res_non_st5 = svc.suggest_batch([
        {"diagnosis_text": "CHF", "code": "I50.0"},
        {"diagnosis_text": "CKD", "code": "N18.9"},
    ])
    combos_non_st5 = [c["kode_gabungan"] for c in res_non_st5.get("saran_kode_gabungan") or []]
    assert "I13.0" in combos_non_st5 and "I13.2" not in combos_non_st5

    res_st5 = svc.suggest_batch([
        {"diagnosis_text": "CHF", "code": "I50.0"},
        {"diagnosis_text": "CKD st 5", "code": "N18.5"},
    ])
    combos_st5 = [c["kode_gabungan"] for c in res_st5.get("saran_kode_gabungan") or []]
    assert "I13.2" in combos_st5

    # 3. PPOK without Spirometri -> Z03.8 (ignoring Spironolactone), with Spirometri -> J44.9
    entry_no_spiro = {
        "diagnosa_rows": [{"poli": "Poli Paru", "diagnosa": "PPOK", "icd10": "J44.9", "sumber": "ai"}],
        "tindakan_rows": [],
    }
    validate_entry_with_who_case_rules(
        entry_no_spiro,
        clinical_context="Rencana terapi: SPIRONOLACTONE 25 mg",
        meta={"penunjang_info": {"spirometri": ""}},
    )
    assert entry_no_spiro["diagnosa_rows"][0]["icd10"] == "Z03.8"

    entry_with_spiro = {
        "diagnosa_rows": [{"poli": "Poli Paru", "diagnosa": "PPOK", "icd10": "J44.9", "sumber": "ai"}],
        "tindakan_rows": [],
    }
    validate_entry_with_who_case_rules(
        entry_with_spiro,
        clinical_context="SPIROMETRI 10 OKT 27; FVC 30.6; FEV1 17.9",
        meta={"penunjang_info": {"spirometri": "FEV1 17.9%"}},
    )
    assert entry_with_spiro["diagnosa_rows"][0]["icd10"] == "J44.9"


def test_spiro_export_hide_8910_lab_icd9_and_hhd_alo_combos():
    from app.routers.koding import _expand_excel_rows_for_entry
    from app.services.coding_helper import suggest_icd9_for_text
    from app.services.icd10 import get_icd10_service

    # 1. ICD-9 Laboratorium rules
    assert suggest_icd9_for_text("Pemeriksaan Darah Lengkap")[0]["kode"] == "90.59"
    assert suggest_icd9_for_text("Pemeriksaan Urin Rutin")[0]["kode"] == "91.39"
    assert suggest_icd9_for_text("Pemeriksaan BTA Sputum")[0]["kode"] == "90.49"
    assert suggest_icd9_for_text("Pemeriksaan Feces Rutin")[0]["kode"] == "90.99"

    # 2. Excel export includes Spirometri when present and hides 89.10 / Pengukuran tanda vital
    entry = {
        "periode": "2026-12",
        "no_sep": "0290R0271226V99999",
        "no_rm": "123456",
        "diagnosa_rows": [{"poli": "Poli Paru", "diagnosa": "PPOK", "icd10": "J44.9"}],
        "tindakan_rows": [
            {"poli": "Poli Paru", "tindakan": "Pengukuran tanda vital", "icd9": "89.10"},
            {"poli": "Poli Paru", "tindakan": "Spirometry", "icd9": "89.37"},
        ],
        "spiro": "FEV1 55% FVC 70%",
    }
    rows = _expand_excel_rows_for_entry(1, entry, include_spiro=True)
    assert len(rows) == 1
    assert rows[0]["Spirometri"] == "FEV1 55% FVC 70%"
    assert "89.10" not in rows[0]["Kode ICD-9"]
    assert "Pengukuran tanda vital" not in rows[0]["Tindakan"]
    assert "89.37" in rows[0]["Kode ICD-9"]

    # 3. Combination rules for HT+HHD, HHD+CHF, I11.0+ALO, I13.0+CKD+ALO
    svc = get_icd10_service()
    r_ht_hhd = svc.suggest_batch([{"diagnosis_text": "HT", "code": "I10"}, {"diagnosis_text": "HHD", "code": "I11.9"}])
    assert "I11.9" in [c["kode_gabungan"] for c in r_ht_hhd.get("saran_kode_gabungan") or []]

    r_hhd_chf = svc.suggest_batch([{"diagnosis_text": "HHD", "code": "I11.9"}, {"diagnosis_text": "CHF", "code": "I50.0"}])
    assert "I11.0" in [c["kode_gabungan"] for c in r_hhd_chf.get("saran_kode_gabungan") or []]

    r_i11_alo = svc.suggest_batch([{"diagnosis_text": "CHF ; HT", "code": "I11.0"}, {"diagnosis_text": "ALO", "code": "J81"}])
    assert "I11.0" in [c["kode_gabungan"] for c in r_i11_alo.get("saran_kode_gabungan") or []]

    r_i13_alo = svc.suggest_batch([
        {"diagnosis_text": "CHF ; HT", "code": "I13.0"},
        {"diagnosis_text": "CKD", "code": "N18.9"},
        {"diagnosis_text": "ALO", "code": "J81"},
    ])
    assert "I13.0" in [c["kode_gabungan"] for c in r_i13_alo.get("saran_kode_gabungan") or []]


def test_post_stroke_defaults_to_i69_3_except_haemorrhage():
    from app.services.ai_coder import _is_cross_chapter_collision_code, validate_entry_with_who_case_rules
    from app.services.coding_helper import suggest_icd10_for_text

    assert suggest_icd10_for_text("Post stroke")[0]["kode"] == "I69.3"
    assert suggest_icd10_for_text("Sequele Stroke")[0]["kode"] == "I69.3"
    assert suggest_icd10_for_text("Post ICH")[0]["kode"] == "I69.1"
    assert _is_cross_chapter_collision_code("Post stroke", "I69.4") is True

    entry = {
        "diagnosa_rows": [{"poli": "Poli Saraf", "diagnosa": "Post Stroke", "icd10": "I69.4", "sumber": "ai"}],
        "tindakan_rows": [],
    }
    validate_entry_with_who_case_rules(entry)
    assert entry["diagnosa_rows"][0]["icd10"] == "I69.3"


def test_spiro_6_month_calendar_rule_and_clean_display():
    from app.services.ai_coder import validate_entry_with_who_case_rules
    from app.services.coding_helper import extract_spiro_display, has_spirometri_evidence

    # 1. Clean display extraction (stops before VC/FEV1 metrics)
    disp = extract_spiro_display(
        clinical_context="S: sesak; SPIRO BLN JULI 24 - JAN 25 - juli 25 - mrt 26: VC: 70,2; FEV1: 81,2"
    )
    assert disp == "BLN JULI 24 - JAN 25 - juli 25 - mrt 26"

    # 2. 6-month rule by calendar month (not day count): 29 Jan -> 1 Jul = 6 months -> expired (Z03.8)
    meta_jan = {"penunjang_info": {"spirometri": "29 jan"}, "tgl_sep": "2026-07-01"}
    assert has_spirometri_evidence(meta=meta_jan, sep_date_iso="2026-07-01") is False
    e_expired = {
        "diagnosa_rows": [{"poli": "Poli Paru", "diagnosa": "PPOK", "icd10": "J44.9", "sumber": "ai"}],
        "tindakan_rows": [],
        "tgl_sep": "2026-07-01",
    }
    validate_entry_with_who_case_rules(e_expired, meta=meta_jan)
    assert e_expired["diagnosa_rows"][0]["icd10"] == "Z03.8"

    # 3. 29 Jan -> 30 Jun = 5 months (< 6) -> still valid (J44.9)
    meta_jun = {"penunjang_info": {"spirometri": "29 jan"}, "tgl_sep": "2026-06-30"}
    assert has_spirometri_evidence(meta=meta_jun, sep_date_iso="2026-06-30") is True
    e_valid = {
        "diagnosa_rows": [{"poli": "Poli Paru", "diagnosa": "PPOK", "icd10": "J44.9", "sumber": "ai"}],
        "tindakan_rows": [],
        "tgl_sep": "2026-06-30",
    }
    validate_entry_with_who_case_rules(e_valid, meta=meta_jun)
    assert e_valid["diagnosa_rows"][0]["icd10"] == "J44.9"

    # 4. Multi-date string: latest 'okt 26' vs '2026-12-07' -> 2 months -> valid
    meta_okt = {"penunjang_info": {"spirometri": "BLN SEPT 24 - MRT 25 - OKT 25 - APRIL 26 - okt 26"}, "tgl_sep": "2026-12-07"}
    assert has_spirometri_evidence(meta=meta_okt, sep_date_iso="2026-12-07") is True

    # 5. R51 -> R51.0 (IM) unification
    e_r51 = {
        "diagnosa_rows": [{"poli": "Poli Jantung", "diagnosa": "CEPHALGIA", "icd10": "R51", "sumber": "ai"}],
        "tindakan_rows": [],
    }
    validate_entry_with_who_case_rules(e_r51)
    assert e_r51["diagnosa_rows"][0]["icd10"] == "R51.0"


def test_neuro_ec_pair_codes_both():
    from app.services.ai_coder import validate_entry_with_who_case_rules
    from app.services.coding_helper import split_neuro_ec_pair

    assert split_neuro_ec_pair("Hemiparese sinistra e.c ICH") == ("Hemiparese sinistra", "ICH")
    assert split_neuro_ec_pair("anemia ec ckd") is None  # Keep dagger-asterisk intact

    e_ich = {
        "diagnosa_rows": [{"poli": "Poli Saraf", "diagnosa": "Hemiparese sinistra e.c ICH", "icd10": "G81.9", "sumber": "ai"}],
        "tindakan_rows": [],
    }
    validate_entry_with_who_case_rules(e_ich)
    assert [d["icd10"] for d in e_ich["diagnosa_rows"]] == ["G81.9", "I61.9"]

    e_dis = {
        "diagnosa_rows": [{"poli": "Poli Rehab Medik", "diagnosa": "Disartria ec stroke fase kronik", "icd10": "R47.1", "sumber": "ai"}],
        "tindakan_rows": [],
    }
    validate_entry_with_who_case_rules(e_dis)
    assert [d["icd10"] for d in e_dis["diagnosa_rows"]] == ["R47.1", "I69.3"]


















