from datetime import datetime, timezone
import io
import pandas as pd
from sqlalchemy.orm import Session

from app.models import (
    EklaimClaim,
    Facility,
    MedicalRecordCheck,
    User,
    VclaimVisit,
)
from app.security import hash_password
from app.services.validator import ensure_default_rules, run_all_validations


def ensure_initial_seed(db: Session) -> None:
    facility = db.query(Facility).first()
    if not facility:
        facility = Facility(
            kode_faskes="0290R027",
            nama="RSUD Sultan Suriansyah",
            tipe="Rumah Sakit",
            kelas="Kelas C",
            alamat="Jl. Rantauan Darat RT.04 RW.01, Banjarmasin",
        )
        db.add(facility)
        db.commit()
        db.refresh(facility)
    elif facility.nama == "RSUD Harapan Nusantara":
        facility.nama = "RSUD Sultan Suriansyah"
        db.commit()

    # Strictly 2 roles: admin and viewer. Remove any legacy verifikator user.
    db.query(User).filter(User.role == "verifikator").delete(synchronize_session=False)
    db.commit()

    users_spec = [
        ("admin", "admin@rsud-harapan.id", "dr. Budi Santoso, MARS", "Administrator & Verifikator Casemix", "admin", "admin123"),
        ("viewer", "manajemen@rsud-harapan.id", "Siti Rahma, SE", "Viewer Manajemen & Keuangan", "viewer", "viewer123"),
    ]
    if db.query(User).count() == 0:
        for uname, email, nama, jabatan, role, pwd in users_spec:
            db.add(
                User(
                    facility_id=facility.id,
                    username=uname,
                    email=email,
                    nama_lengkap=nama,
                    jabatan=jabatan,
                    hashed_password=hash_password(pwd),
                    role=role,
                )
            )
    db.commit()
    ensure_default_rules(db, facility.id)
    backfill_medical_record_metadata(db)


def backfill_medical_record_metadata(db: Session) -> None:
    """Re-parse existing uploaded PDF MedicalRecordCheck rows missing pengkajian_medis."""
    from pathlib import Path
    from sqlalchemy.orm.attributes import flag_modified
    from app.models import UploadBatch
    from app.security import decrypt_file
    from app.services.parsers import extract_pdf_text_and_analyze

    rows = db.query(MedicalRecordCheck).filter(MedicalRecordCheck.upload_batch_id.isnot(None)).all()
    changed = False
    for m in rows:
        meta = m.extracted_metadata or {}
        pen_info = meta.get("penunjang_info") or {}
        if (
            "pengkajian_medis" in meta
            and "pengkajian_medis_list" in meta
            and "hasil_list" in pen_info
            and "rincian_items" in meta
        ):
            continue
        batch = db.query(UploadBatch).filter(UploadBatch.id == m.upload_batch_id).first()
        if not batch or not Path(batch.encrypted_path).exists():
            continue
        try:
            raw = decrypt_file(Path(batch.encrypted_path))
            res = extract_pdf_text_and_analyze(raw, batch.filename)
            if res.get("no_rm"):
                m.no_rm = res["no_rm"]
            if res.get("nama_pasien"):
                m.nama_pasien = res["nama_pasien"]
            m.status = res.get("status_rm", m.status)
            m.komponen_kurang = res.get("komponen_kurang", [])
            m.sheet_checks = res.get("sheet_checks", {})
            new_meta = dict(res.get("extracted_metadata", {}) or {})
            for preserve_key in ("koding_override", "koding_manual", "matched_no_sitb"):
                if preserve_key in meta:
                    new_meta[preserve_key] = meta[preserve_key]
            m.extracted_metadata = new_meta
            flag_modified(m, "extracted_metadata")
            changed = True
        except Exception:
            continue
    if changed:
        db.commit()


def load_sample_dataset(db: Session, facility_id: int, periode: str = "2026-12") -> dict:
    """
    Loads a realistic Indonesian BPJS claim audit dataset (E-Klaim, V-Claim, Medical Record Checks)
    covering all 6 validation categories, incomplete/unreadable medical records, and document mismatches.
    """
    # Avoid duplicating sample SEP if already loaded
    sample_seps = [
        "0112R0011226V000101",
        "0112R0011226V000102",
        "0112R0011226V000103",
        "0112R0011226V000104",
        "0112R0011226V000105",
        "0112R0011226V000106",
        "0112R0011226V000107",
        "0112R0011226V000108",
        "0112R0011226V000109",
    ]
    db.query(EklaimClaim).filter(
        EklaimClaim.facility_id == facility_id, EklaimClaim.no_sep.in_(sample_seps)
    ).delete(synchronize_session=False)
    db.query(VclaimVisit).filter(
        VclaimVisit.facility_id == facility_id, VclaimVisit.no_sep.in_(sample_seps + ["0112R0011226V000110"])
    ).delete(synchronize_session=False)
    db.query(MedicalRecordCheck).filter(
        MedicalRecordCheck.facility_id == facility_id, MedicalRecordCheck.no_sep.in_(sample_seps)
    ).delete(synchronize_session=False)
    db.commit()

    claims_data = [
        {
            "no_sep": "0112R0011226V000101",
            "no_kartu": "0001234567891",
            "no_rm": "RM-10021",
            "nama_pasien": "Ahmad Fauzi",
            "tgl_lahir": "1968-04-12",
            "jenis_kelamin": "L",
            "tgl_masuk": f"{periode}-01",
            "tgl_pulang": f"{periode}-05",
            "los_hari": 5,
            "jenis_rawat": "RI",
            "kelas_rawat": "2",
            "cara_pulang": "Atas Persetujuan Dokter",
            "dpjp": "dr. Hendra Wijaya, Sp.PD",
            "icd10_utama": "E11.9",
            "icd10_sekunder": ["N18.3", "I10"],
            "icd9_prosedur": ["39.95"],
            "kode_inacbg": "E-4-10-II",
            "deskripsi_inacbg": "Diabetes Mellitus Ringan/Sedang",
            "severity_level": "II",
            "tarif_inacbg": 5420000,
            "tarif_rs": 8150000,
        },
        {
            "no_sep": "0112R0011226V000102",
            "no_kartu": "0001234567892",
            "no_rm": "RM-10022",
            "nama_pasien": "Siti Nurhaliza",
            "tgl_lahir": "1989-08-21",
            "jenis_kelamin": "P",
            "tgl_masuk": f"{periode}-02",
            "tgl_pulang": f"{periode}-02",
            "los_hari": 1,
            "jenis_rawat": "RI",
            "kelas_rawat": "3",
            "cara_pulang": "Atas Persetujuan Dokter",
            "dpjp": "dr. Ratna Dewi, Sp.OG",
            "icd10_utama": "R10.4",
            "icd10_sekunder": ["K35.8"],
            "icd9_prosedur": [],
            "kode_inacbg": "K-4-17-I",
            "deskripsi_inacbg": "Gangguan Saluran Cerna Lain",
            "severity_level": "I",
            "tarif_inacbg": 2150000,
            "tarif_rs": 1850000,
        },
        {
            "no_sep": "0112R0011226V000103",
            "no_kartu": "0001234567893",
            "no_rm": "RM-10023",
            "nama_pasien": "Bambang Supriyadi",
            "tgl_lahir": "1972-11-05",
            "jenis_kelamin": "L",
            "tgl_masuk": f"{periode}-03",
            "tgl_pulang": f"{periode}-08",
            "los_hari": 6,
            "jenis_rawat": "RI",
            "kelas_rawat": "1",
            "cara_pulang": "Atas Persetujuan Dokter",
            "dpjp": "dr. Antonius, Sp.P",
            "icd10_utama": "J18.9",
            "icd10_sekunder": ["A41.9"],
            "icd9_prosedur": ["96.72"],
            "kode_inacbg": "J-4-16-III",
            "deskripsi_inacbg": "Pneumonia Berat dengan Ventilator",
            "severity_level": "III",
            "tarif_inacbg": 14200000,
            "tarif_rs": 15100000,
            "ventilator_jam": 48,
            "icu_hari": 3,
        },
        {
            "no_sep": "0112R0011226V000104",
            "no_kartu": "0001234567894",
            "no_rm": "RM-10024",
            "nama_pasien": "Dewi Lestari",
            "tgl_lahir": "1980-02-14",
            "jenis_kelamin": "P",
            "tgl_masuk": f"{periode}-04",
            "tgl_pulang": f"{periode}-07",
            "los_hari": 4,
            "jenis_rawat": "RI",
            "kelas_rawat": "2",
            "cara_pulang": "Atas Persetujuan Dokter",
            "dpjp": "dr. Hendra Wijaya, Sp.PD",
            "icd10_utama": "N40",
            "icd10_sekunder": [],
            "icd9_prosedur": ["60.29"],
            "kode_inacbg": "N-1-10-I",
            "deskripsi_inacbg": "Prosedur Prostat Transuretral",
            "severity_level": "I",
            "tarif_inacbg": 4800000,
            "tarif_rs": 4650000,
        },
        {
            "no_sep": "0112R0011226V000105",
            "no_kartu": "0001234567895",
            "no_rm": "RM-10025",
            "nama_pasien": "Agus Salim",
            "tgl_lahir": "1960-07-30",
            "jenis_kelamin": "L",
            "tgl_masuk": f"{periode}-01",
            "tgl_pulang": f"{periode}-04",
            "los_hari": 4,
            "jenis_rawat": "RI",
            "kelas_rawat": "3",
            "cara_pulang": "Atas Persetujuan Dokter",
            "dpjp": "dr. Yusuf, Sp.JP",
            "icd10_utama": "I50.0",
            "icd10_sekunder": ["I10"],
            "icd9_prosedur": [],
            "kode_inacbg": "I-4-12-I",
            "deskripsi_inacbg": "Gagal Jantung Ringan",
            "severity_level": "I",
            "tarif_inacbg": 4100000,
            "tarif_rs": 6900000,
        },
        {
            "no_sep": "0112R0011226V000106",
            "no_kartu": "0001234567895",
            "no_rm": "RM-10025",
            "nama_pasien": "Agus Salim",
            "tgl_lahir": "1960-07-30",
            "jenis_kelamin": "L",
            "tgl_masuk": f"{periode}-12",
            "tgl_pulang": f"{periode}-15",
            "los_hari": 4,
            "jenis_rawat": "RI",
            "kelas_rawat": "3",
            "cara_pulang": "Atas Persetujuan Dokter",
            "dpjp": "dr. Yusuf, Sp.JP",
            "icd10_utama": "I50.0",
            "icd10_sekunder": ["I10", "J81"],
            "icd9_prosedur": [],
            "kode_inacbg": "I-4-12-II",
            "deskripsi_inacbg": "Gagal Jantung Sedang",
            "severity_level": "II",
            "tarif_inacbg": 5300000,
            "tarif_rs": 5100000,
        },
        {
            "no_sep": "0112R0011226V000107",
            "no_kartu": "000123456789",  # 12 digit invalid
            "no_rm": "RM-10027",
            "nama_pasien": "Rudi Hartono",
            "tgl_lahir": "1995-03-19",
            "jenis_kelamin": "L",
            "tgl_masuk": f"{periode}-06",
            "tgl_pulang": f"{periode}-06",
            "los_hari": 1,
            "jenis_rawat": "RJ",
            "kelas_rawat": "3",
            "cara_pulang": "Atas Persetujuan Dokter",
            "dpjp": "dr. Maya, Sp.M",
            "icd10_utama": "H25.9",
            "icd10_sekunder": [],
            "icd9_prosedur": ["13.41"],
            "kode_inacbg": "H-2-10-0",
            "deskripsi_inacbg": "Prosedur Lensa / Katarak RJ",
            "severity_level": "I",
            "tarif_inacbg": 3200000,
            "tarif_rs": 3100000,
        },
        {
            "no_sep": "0112R0011226V000108",
            "no_kartu": "0001234567898",
            "no_rm": "RM-10028",
            "nama_pasien": "Sri Wahyuni",
            "tgl_lahir": "1976-09-09",
            "jenis_kelamin": "P",
            "tgl_masuk": f"{periode}-07",
            "tgl_pulang": f"{periode}-10",
            "los_hari": 4,
            "jenis_rawat": "RI",
            "kelas_rawat": "2",
            "cara_pulang": "Atas Persetujuan Dokter",
            "dpjp": "dr. Hendra Wijaya, Sp.PD",
            "icd10_utama": "K29.7",
            "icd10_sekunder": ["D64.9"],
            "icd9_prosedur": [],
            "kode_inacbg": "K-4-16-I",
            "deskripsi_inacbg": "Gastritis & Gangguan Lambung",
            "severity_level": "I",
            "tarif_inacbg": 3400000,
            "tarif_rs": 3250000,
        },
        # Duplicate SEP to showcase Purifikasi PUR-001
        {
            "no_sep": "0112R0011226V000108",
            "no_kartu": "0001234567898",
            "no_rm": "RM-10028",
            "nama_pasien": "Sri Wahyuni",
            "tgl_lahir": "1976-09-09",
            "jenis_kelamin": "P",
            "tgl_masuk": f"{periode}-07",
            "tgl_pulang": f"{periode}-10",
            "los_hari": 4,
            "jenis_rawat": "RI",
            "kelas_rawat": "2",
            "cara_pulang": "Atas Persetujuan Dokter",
            "dpjp": "dr. Hendra Wijaya, Sp.PD",
            "icd10_utama": "K29.7",
            "icd10_sekunder": ["D64.9"],
            "icd9_prosedur": [],
            "kode_inacbg": "K-4-16-I",
            "deskripsi_inacbg": "Gastritis & Gangguan Lambung",
            "severity_level": "I",
            "tarif_inacbg": 3400000,
            "tarif_rs": 3250000,
        },
        # Clean claim
        {
            "no_sep": "0112R0011226V000109",
            "no_kartu": "0001234567899",
            "no_rm": "RM-10029",
            "nama_pasien": "Hendra Gunawan",
            "tgl_lahir": "1984-01-25",
            "jenis_kelamin": "L",
            "tgl_masuk": f"{periode}-08",
            "tgl_pulang": f"{periode}-11",
            "los_hari": 4,
            "jenis_rawat": "RI",
            "kelas_rawat": "3",
            "cara_pulang": "Atas Persetujuan Dokter",
            "dpjp": "dr. Hendra Wijaya, Sp.PD",
            "icd10_utama": "A91",
            "icd10_sekunder": [],
            "icd9_prosedur": [],
            "kode_inacbg": "A-4-14-I",
            "deskripsi_inacbg": "Demam Berdarah Dengue Ringan",
            "severity_level": "I",
            "tarif_inacbg": 3100000,
            "tarif_rs": 2950000,
        },
    ]

    for cd in claims_data:
        db.add(EklaimClaim(facility_id=facility_id, periode=periode, **cd))

    visits_data = [
        {
            "no_sep": "0112R0011226V000101",
            "no_kartu": "0001234567891",
            "no_rm": "RM-10021",
            "nama_pasien": "Ahmad Fauzi",
            "tgl_sep": f"{periode}-01",
            "tgl_pulang": f"{periode}-05",
            "poli_tujuan": "Penyakit Dalam",
            "jenis_pelayanan": "Rawat Inap",
            "kelas_rawat": "2",
            "diagnosa_awal": "E11.2",
            "faskes_perujuk": "Puskesmas Melati",
            "dpjp": "dr. Hendra Wijaya, Sp.PD",
            "status_klaim": "Siap Kirim",
            "biaya_diajukan": 8150000,
            "biaya_disetujui": 5420000,
            "pcare_kode_faskes": "01120012",
            "pcare_diagnosa": "E11.9",
        },
        {
            "no_sep": "0112R0011226V000102",
            "no_kartu": "0001234567892",
            "no_rm": "RM-10022",
            "nama_pasien": "Siti Nurhaliza",
            "tgl_sep": f"{periode}-02",
            "tgl_pulang": f"{periode}-02",
            "poli_tujuan": "Bedah / IGD",
            "jenis_pelayanan": "Rawat Inap",
            "kelas_rawat": "3",
            "diagnosa_awal": "K35.8",
            "faskes_perujuk": "IGD RSUD",
            "dpjp": "dr. Ratna Dewi, Sp.OG",
            "status_klaim": "Siap Kirim",
            "biaya_diajukan": 1850000,
            "biaya_disetujui": 2150000,
            "pcare_kode_faskes": "01120015",
            "pcare_diagnosa": "K35.8",
        },
        {
            "no_sep": "0112R0011226V000103",
            "no_kartu": "0001234567893",
            "no_rm": "RM-10023",
            "nama_pasien": "Bambang Supriyadi",
            "tgl_sep": f"{periode}-02",  # Mismatch with E-Klaim 03
            "tgl_pulang": f"{periode}-08",
            "poli_tujuan": "Paru",
            "jenis_pelayanan": "Rawat Inap",
            "kelas_rawat": "1",
            "diagnosa_awal": "J18.9",
            "faskes_perujuk": "Klinik Sehat Sentosa",
            "dpjp": "dr. Antonius, Sp.P",
            "status_klaim": "Proses Verifikasi",
            "biaya_diajukan": 15100000,
            "biaya_disetujui": 14200000,
            "pcare_kode_faskes": "01120021",
            "pcare_diagnosa": "J18.9",
        },
        {
            "no_sep": "0112R0011226V000105",
            "no_kartu": "0001234567895",
            "no_rm": "RM-10025",
            "nama_pasien": "Agus Salim",
            "tgl_sep": f"{periode}-01",
            "tgl_pulang": f"{periode}-04",
            "poli_tujuan": "Jantung",
            "jenis_pelayanan": "Rawat Inap",
            "kelas_rawat": "3",
            "diagnosa_awal": "I50.0",
            "faskes_perujuk": "Puskesmas Mawar",
            "dpjp": "dr. Yusuf, Sp.JP",
            "status_klaim": "Siap Kirim",
            "biaya_diajukan": 6900000,
            "biaya_disetujui": 4100000,
            "pcare_kode_faskes": "01120009",
            "pcare_diagnosa": "I50.0",
        },
        {
            "no_sep": "0112R0011226V000106",
            "no_kartu": "0001234567895",
            "no_rm": "RM-10025",
            "nama_pasien": "Agus Salim",
            "tgl_sep": f"{periode}-12",
            "tgl_pulang": f"{periode}-15",
            "poli_tujuan": "Jantung",
            "jenis_pelayanan": "Rawat Inap",
            "kelas_rawat": "3",
            "diagnosa_awal": "I50.0",
            "faskes_perujuk": "IGD RSUD",
            "dpjp": "dr. Yusuf, Sp.JP",
            "status_klaim": "Siap Kirim",
            "biaya_diajukan": 5100000,
            "biaya_disetujui": 5300000,
            "pcare_kode_faskes": "01120009",
            "pcare_diagnosa": "I50.0",
        },
        {
            "no_sep": "0112R0011226V000109",
            "no_kartu": "0001234567899",
            "no_rm": "RM-10029",
            "nama_pasien": "Hendra Gunawan",
            "tgl_sep": f"{periode}-08",
            "tgl_pulang": f"{periode}-11",
            "poli_tujuan": "Penyakit Dalam",
            "jenis_pelayanan": "Rawat Inap",
            "kelas_rawat": "3",
            "diagnosa_awal": "A91",
            "faskes_perujuk": "Puskesmas Kenanga",
            "dpjp": "dr. Hendra Wijaya, Sp.PD",
            "status_klaim": "Siap Kirim",
            "biaya_diajukan": 2950000,
            "biaya_disetujui": 3100000,
            "pcare_kode_faskes": "01120003",
            "pcare_diagnosa": "A91",
        },
        {
            "no_sep": "0112R0011226V000110",
            "no_kartu": "0001234567800",
            "no_rm": "RM-10030",
            "nama_pasien": "Nadia Putri",
            "tgl_sep": f"{periode}-09",
            "tgl_pulang": f"{periode}-09",
            "poli_tujuan": "Anak",
            "jenis_pelayanan": "Rawat Jalan",
            "kelas_rawat": "3",
            "diagnosa_awal": "J06.9",
            "faskes_perujuk": "Klinik Pratama",
            "dpjp": "dr. Rina, Sp.A",
            "status_klaim": "Belum Grouping E-Klaim",
            "biaya_diajukan": 350000,
            "biaya_disetujui": 0,
            "pcare_kode_faskes": "01120033",
            "pcare_diagnosa": "J06.9",
        },
    ]

    for vd in visits_data:
        db.add(VclaimVisit(facility_id=facility_id, periode=periode, **vd))

    mr_data = [
        {
            "no_sep": "0112R0011226V000101",
            "no_rm": "RM-10021",
            "nama_pasien": "Ahmad Fauzi",
            "status": "Lengkap",
            "anamnesis_ok": True,
            "pemeriksaan_fisik_ok": True,
            "diagnosis_ok": True,
            "rencana_terapi_ok": True,
            "komponen_kurang": [],
            "sheet_checks": {"sep": True, "pengkajian": True, "konsultasi": False, "penunjang": True, "rincian_biaya": True, "tindakan": True, "resep": True},
            "extracted_metadata": {
                "dokter_pdf": "dr. Hendra Wijaya, Sp.PD",
                "diagnosa_sep_pdf": "E11.9",
                "diagnosa_pengkajian_pdf": "E11.2, N18.3, I10",
                "diagnosa_rincian_pdf": "E11.9",
                "tindakan_pdf": "39.95 Hemodialisis",
                "no_tagihan_pdf": "2612010101",
                "total_biaya_pdf": 8150000,
                "rincian_items": [
                    {"unit": "Poli Penyakit Dalam", "nama_item": "Konsul Dokter Rawat Jalan Dengan Rujukan (Spesialis) ( dr. Hendra Wijaya, Sp.PD )", "total": "60.000"},
                    {"unit": "Instalasi Hemodialisa", "nama_item": "Hemodialisis Rutin (39.95)", "total": "850.000"},
                    {"unit": "Laboratorium Klinis", "nama_item": "Pemeriksaan Laboratorium Darah Rutin", "total": "350.000"},
                ],
                "rincian_items_summary": "Konsul Dokter Rawat Jalan Dengan Rujukan (Spesialis) ( dr. Hendra Wijaya, Sp.PD ) ; Hemodialisis Rutin (39.95)",
                "tgl_sep_pdf": f"{periode}-01",
                "poli_pdf": "Poli Penyakit Dalam",
                "pengkajian_medis": {
                    "diagnosis_a": "E11.2 (DM Tipe 2 dengan Nefropati), N18.3, I10",
                    "subyektif_s": "Lemas, mual sejak 3 hari sebelum masuk RS",
                    "obyektif_o": "TD 150/90 mmHg, Nadi 88 x/mnt, Edema tungkai (+)",
                    "rencana_terapi_p": "Regulasi gula darah & jadwal Hemodialisis rutin",
                    "instruksi_i": "Insulin basal bolus, HD 2x/minggu",
                    "tindakan": "39.95 Hemodialisis",
                },
                "konsultasi_info": {"ada": False, "wajib": False},
                "penunjang_info": {
                    "ada": True,
                    "wajib": True,
                    "jenis": "Hasil Laboratorium (Ur/Cr, GDS)",
                    "ket_klinis": "Nefropati Diabetik",
                    "hasil_list": [
                        {"parameter": "Glukosa Darah Sewaktu (GDS)", "hasil": "248", "satuan": "mg/dL", "nilai_normal": "70 - 140"},
                        {"parameter": "Ureum", "hasil": "92", "satuan": "mg/dL", "nilai_normal": "15 - 45"},
                        {"parameter": "Kreatinin", "hasil": "3.4", "satuan": "mg/dL", "nilai_normal": "0.7 - 1.3"},
                    ],
                },
                "anti_pending_notes": ["Pastikan kode SEP E11.9 diselaraskan dengan diagnosa komplikasi E11.2 pada Pengkajian Medis."],
                "icd_codes": ["E11.2", "N18.3", "I10"],
                "proc_codes": ["39.95"],
            },
            "confidence_score": 0.98,
            "extracted_text_preview": f"SURAT ELEGIBILITAS PESERTA & PENGKAJIAN HARIAN PASIEN SEP 0112R0011226V000101 Tanggal {periode}-01. Anamnesis: Lemas, mual sejak 3 hari. Pemeriksaan Fisik: TD 150/90 mmHg. Diagnosis: E11.2, N18.3, I10. Tindakan: 39.95 Hemodialisis. Rencana Terapi: Insulin, Hemodialisis rutin. RINCIAN BIAYA PELAYANAN PASIEN Total RS: Rp. 8.150.000",
            "catatan": "Seluruh lembar (SEP s.d. Rincian Biaya) dan 4 komponen klinis terbaca lengkap.",
        },
        {
            "no_sep": "0112R0011226V000102",
            "no_rm": "RM-10022",
            "nama_pasien": "Siti Nurhaliza",
            "status": "Tidak Lengkap",
            "anamnesis_ok": True,
            "pemeriksaan_fisik_ok": False,
            "diagnosis_ok": True,
            "rencana_terapi_ok": False,
            "komponen_kurang": [
                "Pengkajian Medis: Obyektif (O) / Pemeriksaan Fisik kosong",
                "Pengkajian Medis: Rencana Terapi (P) & Instruksi (I) kosong",
                "3. Lembar Konsultasi (rujukan konsul tercatat namun lampiran tidak ditemukan)",
                "4. Hasil Penunjang (Lab/Radiologi diorder namun lampiran hasil tidak ditemukan)",
            ],
            "sheet_checks": {"sep": True, "pengkajian": True, "konsultasi": False, "penunjang": False, "rincian_biaya": True},
            "extracted_metadata": {
                "dokter_pdf": "dr. Ratna Dewi, Sp.OG",
                "diagnosa_sep_pdf": "R10.4",
                "diagnosa_pengkajian_pdf": "K35.8",
                "diagnosa_rincian_pdf": "R10.4",
                "total_biaya_pdf": 1850000,
                "rincian_items": [
                    {"unit": "Poli Obgyn", "nama_item": "Konsul Dokter Rawat Jalan Dengan Rujukan (Spesialis) ( dr. Ratna Dewi, Sp.OG )", "total": "60.000"},
                    {"unit": "Laboratorium Klinis", "nama_item": "Pemeriksaan Darah Lengkap", "total": "250.000"},
                    {"unit": "Radiologi", "nama_item": "Pemeriksaan Ultrasonografi - USG Abdomen (Radiologi)", "total": "400.000"},
                ],
                "tgl_sep_pdf": f"{periode}-02",
                "pengkajian_medis": {
                    "diagnosis_a": "K35.8 (Acute Appendicitis)",
                    "subyektif_s": "Nyeri perut kanan bawah sejak 1 hari",
                    "obyektif_o": "",
                    "rencana_terapi_p": "",
                    "instruksi_i": "",
                    "tindakan": "Konsul Bedah & Cek Lab",
                },
                "konsultasi_info": {"ada": False, "wajib": True},
                "penunjang_info": {"ada": False, "wajib": True},
                "anti_pending_notes": ["Lengkapi Obyektif (O), Rencana Terapi (P), Instruksi (I), Lembar Konsultasi, dan Hasil Penunjang Lab/USG sebelum pengajuan klaim."],
                "icd_codes": ["K35.8"],
                "proc_codes": [],
            },
            "confidence_score": 0.85,
            "extracted_text_preview": f"SURAT ELEGIBILITAS PESERTA & PENGKAJIAN HARIAN PASIEN SEP 0112R0011226V000102 Tanggal {periode}-02. Anamnesis: Nyeri perut kanan bawah. Diagnosis: K35.8. RINCIAN BIAYA PELAYANAN PASIEN",
            "catatan": "Lembar Tindakan Medis, Resep, Pemeriksaan Fisik, dan Rencana Terapi tidak tercantum di PDF.",
        },
        {
            "no_sep": "0112R0011226V000103",
            "no_rm": "RM-10023",
            "nama_pasien": "Bambang Supriyadi",
            "status": "Lengkap",
            "anamnesis_ok": True,
            "pemeriksaan_fisik_ok": True,
            "diagnosis_ok": True,
            "rencana_terapi_ok": True,
            "komponen_kurang": [],
            "sheet_checks": {"sep": True, "pengkajian": True, "konsultasi": False, "penunjang": True, "rincian_biaya": True, "tindakan": True, "resep": True},
            "extracted_metadata": {
                "dokter_pdf": "dr. Antonius, Sp.P",
                "diagnosa_sep_pdf": "J18.9",
                "diagnosa_pengkajian_pdf": "J18.9 (Pneumonia Berat), A41.9 (Sepsis)",
                "diagnosa_rincian_pdf": "J18.9",
                "tindakan_pdf": "Ventilator ICU 48 jam",
                "no_tagihan_pdf": "2612030103",
                "total_biaya_pdf": 15100000,
                "rincian_items": [
                    {"unit": "Poli Paru", "nama_item": "Konsul Dokter Rawat Jalan Dengan Rujukan (Spesialis) ( dr. Antonius, Sp.P )", "total": "60.000"},
                    {"unit": "ICU", "nama_item": "Ventilator Mekanik 48 jam", "total": "3.500.000"},
                    {"unit": "Radiologi", "nama_item": "Foto Thorax", "total": "150.000"},
                    {"unit": "Laboratorium Klinis", "nama_item": "Kultur Darah", "total": "450.000"},
                ],
                "tgl_sep_pdf": f"{periode}-03",
                "pengkajian_medis": {
                    "diagnosis_a": "J18.9 (Pneumonia Berat), A41.9 (Sepsis)",
                    "subyektif_s": "Sesak napas berat sejak 2 hari, demam tinggi",
                    "obyektif_o": "TD 100/65 mmHg, Nadi 112 x/mnt, RR 30 x/mnt, SpO2 84%",
                    "rencana_terapi_p": "Antibiotik IV spektrum luas, rawat ICU dengan ventilator",
                    "instruksi_i": "Monitoring AGD & saturasi oksigen per jam",
                    "tindakan": "Intubasi & Ventilator Mekanik 48 jam",
                },
                "konsultasi_info": {"ada": False, "wajib": False},
                "penunjang_info": {"ada": True, "wajib": True, "jenis": "Foto Thorax & Kultur Darah", "ket_klinis": "Pneumonia Berat / Sepsis"},
                "anti_pending_notes": ["Pastikan jam pemasangan ventilator (48 jam) sinkron dengan kode ICD-9 96.71 (<96 jam) agar tidak pending BA Kesepakatan."],
                "icd_codes": ["J18.9", "A41.9"],
                "proc_codes": [],
            },
            "confidence_score": 0.96,
            "extracted_text_preview": f"SURAT ELEGIBILITAS PESERTA & PENGKAJIAN HARIAN PASIEN SEP 0112R0011226V000103 Tanggal {periode}-03. Anamnesis: Sesak napas berat. Pemeriksaan Fisik: SpO2 84%. Diagnosis: J18.9, A41.9. Rencana Terapi: Antibiotik IV, Ventilator ICU 48 jam. RINCIAN BIAYA PELAYANAN PASIEN",
            "catatan": "Lengkap, catatan ventilator menunjukkan 48 jam.",
        },
        {
            "no_sep": "0112R0011226V000105",
            "no_rm": "RM-10025",
            "nama_pasien": "Agus Salim",
            "status": "Lengkap",
            "anamnesis_ok": True,
            "pemeriksaan_fisik_ok": True,
            "diagnosis_ok": True,
            "rencana_terapi_ok": True,
            "komponen_kurang": [],
            "sheet_checks": {"sep": True, "pengkajian": True, "konsultasi": False, "penunjang": True, "rincian_biaya": True, "tindakan": True, "resep": True},
            "extracted_metadata": {
                "dokter_pdf": "dr. Yusuf, Sp.JP",
                "diagnosa_sep_pdf": "I50.0",
                "diagnosa_pengkajian_pdf": "I50.0, I10, E87.6, J81",
                "diagnosa_rincian_pdf": "I50.0",
                "tindakan_pdf": "88.72 Ekokardiografi",
                "no_tagihan_pdf": "2612010105",
                "total_biaya_pdf": 6900000,
                "rincian_items": [
                    {"unit": "Poli Jantung", "nama_item": "Konsul Dokter Rawat Jalan Dengan Rujukan (Spesialis) ( dr. Yusuf, Sp.JP )", "total": "60.000"},
                    {"unit": "Radiologi", "nama_item": "Ekokardiografi (88.72)", "total": "600.000"},
                    {"unit": "Laboratorium Klinis", "nama_item": "Elektrolit Darah", "total": "280.000"},
                ],
                "tgl_sep_pdf": f"{periode}-01",
                "pengkajian_medis": {
                    "diagnosis_a": "I50.0 (Gagal Jantung), I10, E87.6 (Hipokalemia), J81 (Edema Paru)",
                    "subyektif_s": "Sesak napas saat aktivitas ringan, orthopnea (+)",
                    "obyektif_o": "TD 160/95 mmHg, Ronki basah basal (+/+)",
                    "rencana_terapi_p": "Diuretik IV, koreksi kalium, Ekokardiografi",
                    "instruksi_i": "Furosemid IV 2x20 mg, KSR 2x1 tab, Balance cairan ketat",
                    "tindakan": "88.72 Ekokardiografi",
                },
                "konsultasi_info": {"ada": False, "wajib": False},
                "penunjang_info": {"ada": True, "wajib": True, "jenis": "Ekokardiografi & Elektrolit Darah", "ket_klinis": "CHF / Edema Paru"},
                "anti_pending_notes": ["Diagnosis sekunder E87.6 & J81 serta prosedur 88.72 ada di Pengkajian namun belum terinput di E-Klaim (potensi underklaim)."],
                "icd_codes": ["I50.0", "I10", "E87.6", "J81"],
                "proc_codes": ["88.72"],
            },
            "confidence_score": 0.94,
            "extracted_text_preview": f"SURAT ELEGIBILITAS PESERTA & PENGKAJIAN HARIAN PASIEN SEP 0112R0011226V000105 Tanggal {periode}-01. Anamnesis: Sesak saat aktivitas. Pemeriksaan Fisik: Ronki basah basal. Diagnosis: I50.0, I10, E87.6, J81. Tindakan: 88.72 Ekokardiografi. Rencana Terapi: Furosemid IV. RINCIAN BIAYA PELAYANAN PASIEN",
            "catatan": "Resume memuat diagnosis sekunder E87.6 & J81 serta prosedur 88.72 yang belum masuk E-Klaim.",
        },
        {
            "no_sep": "0112R0011226V000107",
            "no_rm": "RM-10027",
            "nama_pasien": "Rudi Hartono",
            "status": "Tidak Terbaca",
            "anamnesis_ok": False,
            "pemeriksaan_fisik_ok": False,
            "diagnosis_ok": False,
            "rencana_terapi_ok": False,
            "komponen_kurang": ["Dokumen PDF hasil scan buram / tidak terbaca"],
            "sheet_checks": {"sep": False, "pengkajian": False, "konsultasi": False, "penunjang": False, "rincian_biaya": False},
            "extracted_metadata": {},
            "confidence_score": 0.18,
            "ocr_used": True,
            "extracted_text_preview": "",
            "catatan": "Hasil scan terlalu buram untuk diekstrak; perlu scan ulang resolusi >= 200 DPI.",
        },
        {
            "no_sep": "0112R0011226V000109",
            "no_rm": "RM-10029",
            "nama_pasien": "Hendra Gunawan",
            "status": "Lengkap",
            "anamnesis_ok": True,
            "pemeriksaan_fisik_ok": True,
            "diagnosis_ok": True,
            "rencana_terapi_ok": True,
            "komponen_kurang": [],
            "sheet_checks": {"sep": True, "pengkajian": True, "konsultasi": False, "penunjang": True, "rincian_biaya": True, "tindakan": True, "resep": True},
            "extracted_metadata": {
                "dokter_pdf": "dr. Hendra Wijaya, Sp.PD",
                "diagnosa_sep_pdf": "A91",
                "diagnosa_pengkajian_pdf": "A91 (Dengue Hemorrhagic Fever)",
                "diagnosa_rincian_pdf": "A91",
                "tindakan_pdf": "Observasi Trombosit & Rehidrasi",
                "no_tagihan_pdf": "2612080109",
                "total_biaya_pdf": 2950000,
                "rincian_items": [
                    {"unit": "Poli Penyakit Dalam", "nama_item": "Perawatan Rawat Inap Penyakit Dalam", "total": "1.500.000"},
                    {"unit": "Laboratorium Klinis", "nama_item": "Pemeriksaan Laboratorium Darah Rutin", "total": "350.000"},
                    {"unit": "Poli Penyakit Dalam", "nama_item": "Konsul Dokter Rawat Jalan Dengan Rujukan (Spesialis) ( dr. Hendra Wijaya, Sp.PD )", "total": "60.000"},
                ],
                "rincian_items_summary": "Perawatan Rawat Inap Penyakit Dalam ; Pemeriksaan Laboratorium Darah Rutin",
                "tgl_sep_pdf": f"{periode}-08",
                "poli_pdf": "Poli Penyakit Dalam",
                "pengkajian_medis": {
                    "diagnosis_a": "A91 (Dengue Hemorrhagic Fever)",
                    "subyektif_s": "Demam tinggi mendadak 4 hari, nyeri kepala, mual",
                    "obyektif_o": "TD 110/70 mmHg, Suhu 38.6 C, Trombosit 68.000, Uji Tourniquet (+)",
                    "rencana_terapi_p": "Rehidrasi cairan RL & observasi trombosit serial",
                    "instruksi_i": "Infus RL 20 tpm, Parasetamol 500 mg jika demam, Cek Darah Rutin /12 jam",
                    "tindakan": "Observasi Trombosit & Rehidrasi Cairan",
                },
                "konsultasi_info": {"ada": False, "wajib": False},
                "penunjang_info": {"ada": True, "wajib": True, "jenis": "Hasil Laboratorium Darah Rutin", "ket_klinis": "Suspek DHF / Trombositopenia"},
                "anti_pending_notes": [],
                "icd_codes": ["A91"],
                "proc_codes": [],
            },
            "confidence_score": 0.99,
            "extracted_text_preview": f"SURAT ELEGIBILITAS PESERTA & PENGKAJIAN HARIAN PASIEN SEP 0112R0011226V000109 Tanggal {periode}-08. Anamnesis: Demam tinggi 4 hari. Pemeriksaan Fisik: Trombosit 68.000, Uji Tourniquet (+). Diagnosis: A91. Rencana Terapi: Rehidrasi RL, observasi trombosit. RINCIAN BIAYA PELAYANAN PASIEN",
            "catatan": "Berkas lengkap dari SEP hingga Rincian Biaya dan sesuai.",
        },
    ]

    for m in mr_data:
        db.add(MedicalRecordCheck(facility_id=facility_id, periode=periode, **m))

    db.commit()
    summary = run_all_validations(db, facility_id, periode=periode)
    return {"periode": periode, "claims": len(claims_data), "visits": len(visits_data), "validation": summary}


def build_sample_eklaim_txt(periode: str = "2026-12") -> bytes:
    lines = [
        "no_sep\tno_kartu\tno_rm\tnama_pasien\ttgl_lahir\tjenis_kelamin\ttgl_masuk\ttgl_pulang\tjenis_rawat\tkelas_rawat\tcara_pulang\tdpjp\ticd10_utama\ticd10_sekunder\ticd9_prosedur\tkode_inacbg\tdeskripsi_inacbg\tseverity_level\ttarif_inacbg\ttarif_rs",
        f"0112R0011226V000201\t0009988776651\tRM-2001\tSlamet Riyadi\t1970-05-11\tL\t{periode}-10\t{periode}-14\t1\t2\tAtas Persetujuan Dokter\tdr. Hendra, Sp.PD\tE11.9\tN18.4;I10\t39.95\tE-4-10-II\tDiabetes Mellitus Sedang\tII\t5400000\t8600000",
        f"0112R0011226V000202\t0009988776652\tRM-2002\tRina Kartika\t1991-01-19\tP\t{periode}-11\t{periode}-11\t1\t3\tAtas Persetujuan Dokter\tdr. Ratna, Sp.OG\tR50.9\tA09\t\tA-4-15-I\tDemam Tidak Spesifik\tI\t2200000\t1900000",
        f"0112R0011226V000203\t0009988776653\tRM-2003\tBudi Hartono\t1965-12-01\tL\t{periode}-12\t{periode}-16\t1\t1\tAtas Persetujuan Dokter\tdr. Yusuf, Sp.JP\tI21.9\tI50.0;I10\t88.72\tI-4-10-II\tInfark Miokard Akut\tII\t7800000\t7500000",
    ]
    return ("\n".join(lines)).encode("utf-8")


def build_sample_vclaim_xlsx(periode: str = "2026-12") -> bytes:
    rows = [
        {
            "No. SEP": "0112R0011226V000201",
            "No. Kartu": "0009988776651",
            "No. RM": "RM-2001",
            "Nama Peserta": "Slamet Riyadi",
            "Tgl. SEP": f"{periode}-10",
            "Tgl. Pulang": f"{periode}-14",
            "Poli Tujuan": "Penyakit Dalam",
            "Jenis Pelayanan": "Rawat Inap",
            "Kelas Rawat": "2",
            "Diagnosa Awal": "E11.2",
            "Faskes Perujuk": "Puskesmas Cempaka",
            "DPJP": "dr. Hendra, Sp.PD",
            "Status Klaim": "Siap Kirim",
            "Tarif RS": 8600000,
            "Tarif INACBG": 5400000,
            "Kode PCare": "01120041",
            "Diagnosa PCare": "E11.2",
        },
        {
            "No. SEP": "0112R0011226V000202",
            "No. Kartu": "0009988776652",
            "No. RM": "RM-2002",
            "Nama Peserta": "Rina Kartika",
            "Tgl. SEP": f"{periode}-11",
            "Tgl. Pulang": f"{periode}-11",
            "Poli Tujuan": "IGD / Penyakit Dalam",
            "Jenis Pelayanan": "Rawat Inap",
            "Kelas Rawat": "3",
            "Diagnosa Awal": "A09",
            "Faskes Perujuk": "IGD RSUD",
            "DPJP": "dr. Ratna, Sp.OG",
            "Status Klaim": "Siap Kirim",
            "Tarif RS": 1900000,
            "Tarif INACBG": 2200000,
            "Kode PCare": "01120042",
            "Diagnosa PCare": "A09",
        },
    ]
    buf = io.BytesIO()
    pd.DataFrame(rows).to_excel(buf, index=False, engine="openpyxl")
    return buf.getvalue()
