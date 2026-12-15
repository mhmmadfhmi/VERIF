from datetime import datetime, timezone
from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
)
from sqlalchemy.orm import relationship

from app.database import Base


def utcnow():
    return datetime.now(timezone.utc)


class Facility(Base):
    __tablename__ = "facility"

    id = Column(Integer, primary_key=True, index=True)
    kode_faskes = Column(String(32), unique=True, nullable=False, index=True)
    nama = Column(String(200), nullable=False)
    tipe = Column(String(50), default="Rumah Sakit")
    kelas = Column(String(20), default="Kelas B")
    alamat = Column(Text, default="")
    created_at = Column(DateTime(timezone=True), default=utcnow)


class User(Base):
    __tablename__ = "user"

    id = Column(Integer, primary_key=True, index=True)
    facility_id = Column(Integer, ForeignKey("facility.id"), nullable=False)
    username = Column(String(64), unique=True, nullable=False, index=True)
    email = Column(String(120), unique=True, nullable=False)
    nama_lengkap = Column(String(150), nullable=False)
    jabatan = Column(String(100), default="Petugas Casemix")
    hashed_password = Column(String(255), nullable=False)
    role = Column(String(32), default="viewer", nullable=False)  # admin, viewer
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime(timezone=True), default=utcnow)

    facility = relationship("Facility")


class UploadBatch(Base):
    __tablename__ = "upload_batch"

    id = Column(Integer, primary_key=True, index=True)
    facility_id = Column(Integer, ForeignKey("facility.id"), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("user.id"), nullable=False)
    filename = Column(String(255), nullable=False)
    file_type = Column(String(20), nullable=False)  # txt, excel, pdf
    source_system = Column(String(30), nullable=False)  # eklaim, vclaim, rekam_medis, dokumen
    periode = Column(String(20), nullable=False, index=True)  # YYYY-MM
    file_size = Column(Integer, default=0)
    encrypted_path = Column(String(500), nullable=False)
    status = Column(String(30), default="antrean")  # antrean, diproses, selesai, gagal
    progress = Column(Integer, default=0)
    total_rows = Column(Integer, default=0)
    success_rows = Column(Integer, default=0)
    error_rows = Column(Integer, default=0)
    error_report = Column(JSON, default=list)
    column_mapping = Column(JSON, default=dict)
    created_at = Column(DateTime(timezone=True), default=utcnow)
    completed_at = Column(DateTime(timezone=True), nullable=True)


class EklaimClaim(Base):
    __tablename__ = "eklaim_claim"

    id = Column(Integer, primary_key=True, index=True)
    facility_id = Column(Integer, ForeignKey("facility.id"), nullable=False, index=True)
    upload_batch_id = Column(Integer, ForeignKey("upload_batch.id"), nullable=True, index=True)
    periode = Column(String(20), nullable=False, index=True)
    no_sep = Column(String(64), nullable=False, index=True)
    no_kartu = Column(String(32), default="", index=True)
    no_rm = Column(String(32), default="", index=True)
    nama_pasien = Column(String(150), default="")
    tgl_lahir = Column(String(20), default="")
    jenis_kelamin = Column(String(10), default="L")  # L / P
    tgl_masuk = Column(String(20), default="")
    tgl_pulang = Column(String(20), default="")
    los_hari = Column(Integer, default=1)
    jenis_rawat = Column(String(20), default="RI")  # RI / RJ
    kelas_rawat = Column(String(20), default="3")
    cara_pulang = Column(String(50), default="Atas Persetujuan Dokter")
    dpjp = Column(String(150), default="")
    icd10_utama = Column(String(20), default="", index=True)
    icd10_sekunder = Column(JSON, default=list)
    icd9_prosedur = Column(JSON, default=list)
    kode_inacbg = Column(String(30), default="")
    deskripsi_inacbg = Column(String(255), default="")
    severity_level = Column(String(10), default="I")
    tarif_inacbg = Column(Float, default=0.0)
    tarif_rs = Column(Float, default=0.0)
    ventilator_jam = Column(Integer, default=0)
    icu_hari = Column(Integer, default=0)
    # Full E-Klaim TXT 78-column parity fields
    kode_rs = Column(String(32), default="")
    kelas_rs = Column(String(20), default="")
    kode_tarif = Column(String(32), default="")
    ptd = Column(String(10), default="")
    birth_weight = Column(Float, default=0.0)
    diaglist_raw = Column(Text, default="")
    proclist_raw = Column(Text, default="")
    adl1 = Column(Integer, default=0)
    adl2 = Column(Integer, default=0)
    in_sp = Column(String(50), default="")
    in_sr = Column(String(50), default="")
    in_si = Column(String(50), default="")
    in_sd = Column(String(50), default="")
    subacute = Column(String(50), default="")
    chronic = Column(String(50), default="")
    sp = Column(String(50), default="")
    sr = Column(String(50), default="")
    si = Column(String(50), default="")
    sd = Column(String(50), default="")
    tarif_subacute = Column(Float, default=0.0)
    tarif_chronic = Column(Float, default=0.0)
    deskripsi_sp = Column(String(255), default="")
    tarif_sp = Column(Float, default=0.0)
    deskripsi_sr = Column(String(255), default="")
    tarif_sr = Column(Float, default=0.0)
    deskripsi_si = Column(String(255), default="")
    tarif_si = Column(Float, default=0.0)
    deskripsi_sd = Column(String(255), default="")
    tarif_sd = Column(Float, default=0.0)
    total_tarif = Column(Float, default=0.0)
    tarif_poli_eks = Column(Float, default=0.0)
    icu_indikator = Column(Integer, default=0)
    umur_tahun = Column(Integer, default=0)
    umur_hari = Column(Integer, default=0)
    payor_id = Column(String(32), default="")
    coder_id = Column(String(64), default="")
    versi_inacbg = Column(String(32), default="")
    versi_grouper = Column(String(32), default="")
    c1 = Column(String(64), default="")
    c2 = Column(String(64), default="")
    c3 = Column(String(64), default="")
    c4 = Column(Text, default="")
    prosedur_non_bedah = Column(Float, default=0.0)
    prosedur_bedah = Column(Float, default=0.0)
    konsultasi = Column(Float, default=0.0)
    tenaga_ahli = Column(Float, default=0.0)
    keperawatan = Column(Float, default=0.0)
    penunjang = Column(Float, default=0.0)
    radiologi = Column(Float, default=0.0)
    laboratorium = Column(Float, default=0.0)
    pelayanan_darah = Column(Float, default=0.0)
    rehabilitasi = Column(Float, default=0.0)
    kamar_akomodasi = Column(Float, default=0.0)
    rawat_intensif = Column(Float, default=0.0)
    obat = Column(Float, default=0.0)
    alkes = Column(Float, default=0.0)
    bmhp = Column(Float, default=0.0)
    sewa_alat = Column(Float, default=0.0)
    obat_kronis = Column(Float, default=0.0)
    obat_kemo = Column(Float, default=0.0)
    raw_data = Column(JSON, default=dict)
    is_valid = Column(Boolean, default=True)
    parse_errors = Column(JSON, default=list)
    created_at = Column(DateTime(timezone=True), default=utcnow)


class VclaimVisit(Base):
    __tablename__ = "vclaim_visit"

    id = Column(Integer, primary_key=True, index=True)
    facility_id = Column(Integer, ForeignKey("facility.id"), nullable=False, index=True)
    upload_batch_id = Column(Integer, ForeignKey("upload_batch.id"), nullable=True, index=True)
    periode = Column(String(20), nullable=False, index=True)
    no_sep = Column(String(64), nullable=False, index=True)
    no_kartu = Column(String(32), default="", index=True)
    no_rm = Column(String(32), default="", index=True)
    nama_pasien = Column(String(150), default="")
    tgl_sep = Column(String(20), default="")
    tgl_pulang = Column(String(20), default="")
    poli_tujuan = Column(String(100), default="")
    jenis_pelayanan = Column(String(30), default="Rawat Inap")
    kelas_rawat = Column(String(20), default="3")
    diagnosa_awal = Column(String(20), default="")
    faskes_perujuk = Column(String(150), default="")
    dpjp = Column(String(150), default="")
    status_klaim = Column(String(50), default="Siap Kirim")
    status_pulang = Column(String(100), default="")
    tgl_meninggal = Column(String(20), default="")
    biaya_diajukan = Column(Float, default=0.0)
    biaya_disetujui = Column(Float, default=0.0)
    pcare_kode_faskes = Column(String(32), default="")
    pcare_diagnosa = Column(String(20), default="")
    raw_data = Column(JSON, default=dict)
    created_at = Column(DateTime(timezone=True), default=utcnow)


class VclaimDeathRecord(Base):
    __tablename__ = "vclaim_death_record"

    id = Column(Integer, primary_key=True, index=True)
    facility_id = Column(Integer, ForeignKey("facility.id"), nullable=False, index=True)
    upload_batch_id = Column(Integer, ForeignKey("upload_batch.id"), nullable=True, index=True)
    periode = Column(String(20), nullable=False, index=True)
    no_sep = Column(String(64), default="", index=True)
    no_kartu = Column(String(32), default="", index=True)
    nik = Column(String(32), default="", index=True)
    no_rm = Column(String(32), default="", index=True)
    nama_pasien = Column(String(150), default="")
    tgl_meninggal = Column(String(20), default="")
    tgl_pulang = Column(String(20), default="")
    status_pulang = Column(String(100), default="Meninggal")
    status_kepesertaan = Column(String(100), default="")
    penyebab_atau_ket = Column(String(255), default="")
    raw_data = Column(JSON, default=dict)
    created_at = Column(DateTime(timezone=True), default=utcnow)


class ValidationResult(Base):
    __tablename__ = "validation_result"

    id = Column(Integer, primary_key=True, index=True)
    facility_id = Column(Integer, ForeignKey("facility.id"), nullable=False, index=True)
    periode = Column(String(20), nullable=False, index=True)
    kategori = Column(String(50), nullable=False, index=True)
    tingkat_keparahan = Column(String(20), nullable=False, index=True)  # kritis, tinggi, sedang, rendah
    kode_aturan = Column(String(50), nullable=False)
    judul = Column(String(200), nullable=False)
    pesan = Column(Text, nullable=False)
    saran_perbaikan = Column(Text, nullable=False)
    no_sep = Column(String(64), default="", index=True)
    no_rm = Column(String(32), default="")
    nama_pasien = Column(String(150), default="")
    claim_id = Column(Integer, ForeignKey("eklaim_claim.id"), nullable=True)
    visit_id = Column(Integer, ForeignKey("vclaim_visit.id"), nullable=True)
    status_tindak_lanjut = Column(String(30), default="baru")  # baru, ditinjau, diperbaiki, diabaikan
    catatan_tindak_lanjut = Column(Text, default="")
    metadata_json = Column(JSON, default=dict)
    created_at = Column(DateTime(timezone=True), default=utcnow)


class MedicalRecordCheck(Base):
    __tablename__ = "medical_record_check"

    id = Column(Integer, primary_key=True, index=True)
    facility_id = Column(Integer, ForeignKey("facility.id"), nullable=False, index=True)
    upload_batch_id = Column(Integer, ForeignKey("upload_batch.id"), nullable=True)
    periode = Column(String(20), nullable=False, index=True)
    no_sep = Column(String(64), nullable=False, index=True)
    no_rm = Column(String(32), default="")
    nama_pasien = Column(String(150), default="")
    status = Column(String(30), nullable=False)  # Lengkap, Tidak Lengkap, Tidak Terbaca
    anamnesis_ok = Column(Boolean, default=False)
    pemeriksaan_fisik_ok = Column(Boolean, default=False)
    diagnosis_ok = Column(Boolean, default=False)
    rencana_terapi_ok = Column(Boolean, default=False)
    komponen_kurang = Column(JSON, default=list)
    sheet_checks = Column(JSON, default=dict)
    extracted_metadata = Column(JSON, default=dict)
    confidence_score = Column(Float, default=1.0)
    ocr_used = Column(Boolean, default=False)
    extracted_text_preview = Column(Text, default="")
    catatan = Column(Text, default="")
    created_at = Column(DateTime(timezone=True), default=utcnow)


class DocumentMatch(Base):
    __tablename__ = "document_match"

    id = Column(Integer, primary_key=True, index=True)
    facility_id = Column(Integer, ForeignKey("facility.id"), nullable=False, index=True)
    periode = Column(String(20), nullable=False, index=True)
    no_sep = Column(String(64), nullable=False, index=True)
    nama_pasien = Column(String(150), default="")
    status_kesesuaian = Column(String(30), nullable=False)  # Sesuai, Tidak Sesuai, Parsial
    sep_data = Column(JSON, default=dict)
    resume_medis_data = Column(JSON, default=dict)
    bukti_pelayanan_data = Column(JSON, default=dict)
    pcare_data = Column(JSON, default=dict)
    discrepancies = Column(JSON, default=list)
    source_pdf_batch_id = Column(Integer, ForeignKey("upload_batch.id"), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow)


class ValidationRule(Base):
    __tablename__ = "validation_rule"

    id = Column(Integer, primary_key=True, index=True)
    facility_id = Column(Integer, ForeignKey("facility.id"), nullable=False)
    kategori = Column(String(50), nullable=False, index=True)
    kode_aturan = Column(String(50), unique=True, nullable=False)
    nama_aturan = Column(String(200), nullable=False)
    deskripsi = Column(Text, nullable=False)
    kondisi_json = Column(JSON, default=dict)
    referensi_regulasi = Column(String(200), default="")
    tanggal_berlaku = Column(String(20), default="")
    tingkat_keparahan = Column(String(20), default="tinggi")
    saran_perbaikan = Column(Text, default="")
    is_active = Column(Boolean, default=True)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class AuditLog(Base):
    __tablename__ = "audit_log"

    id = Column(Integer, primary_key=True, index=True)
    facility_id = Column(Integer, ForeignKey("facility.id"), nullable=False)
    user_id = Column(Integer, ForeignKey("user.id"), nullable=True)
    username = Column(String(64), default="system")
    action = Column(String(100), nullable=False)
    resource_type = Column(String(60), nullable=False)
    resource_id = Column(String(64), default="")
    detail = Column(Text, default="")
    ip_address = Column(String(64), default="")
    created_at = Column(DateTime(timezone=True), default=utcnow)


class IcdReference(Base):
    __tablename__ = "icd_reference"

    id = Column(Integer, primary_key=True, index=True)
    facility_id = Column(Integer, ForeignKey("facility.id"), nullable=False, index=True)
    sistem = Column(String(16), nullable=False, index=True)  # ICD10, ICD9
    kode = Column(String(32), nullable=False, index=True)
    deskripsi = Column(Text, nullable=False)
    is_im = Column(Boolean, default=False)
    sumber_file = Column(String(255), default="")
    created_at = Column(DateTime(timezone=True), default=utcnow)


class AiCodingCache(Base):
    __tablename__ = "ai_coding_cache"

    id = Column(Integer, primary_key=True, index=True)
    facility_id = Column(Integer, ForeignKey("facility.id"), nullable=False, index=True)
    sistem = Column(String(16), nullable=False, index=True)  # ICD10, ICD9
    teks_kunci = Column(String(500), nullable=False, index=True)
    kode = Column(String(64), nullable=False)
    deskripsi = Column(Text, default="")
    model = Column(String(64), default="")
    created_at = Column(DateTime(timezone=True), default=utcnow)


class LaporanTindakan(Base):
    __tablename__ = "laporan_tindakan"

    id = Column(Integer, primary_key=True, index=True)
    facility_id = Column(Integer, ForeignKey("facility.id"), nullable=False, index=True)
    upload_batch_id = Column(Integer, ForeignKey("upload_batch.id"), nullable=True)
    periode = Column(String(20), nullable=False, index=True)
    no_sep = Column(String(64), nullable=False, index=True)
    no_rm = Column(String(32), default="")
    nama_pasien = Column(String(150), default="")
    no_pendaftaran = Column(String(64), default="")
    asal_order = Column(String(120), default="")
    unit_ruang = Column(String(150), default="")
    dokter = Column(String(150), default="")
    tgl_masuk = Column(String(20), default="")
    tgl_keluar = Column(String(20), default="")
    tindakan_items = Column(JSON, default=list)
    total_tarif = Column(Float, default=0.0)
    excluded_obat_count = Column(Integer, default=0)
    excluded_konsul_count = Column(Integer, default=0)
    created_at = Column(DateTime(timezone=True), default=utcnow)


class SitbRecord(Base):
    __tablename__ = "sitb_record"

    id = Column(Integer, primary_key=True, index=True)
    facility_id = Column(Integer, ForeignKey("facility.id"), nullable=False, index=True)
    upload_batch_id = Column(Integer, ForeignKey("upload_batch.id"), nullable=True, index=True)
    periode = Column(String(20), nullable=False, index=True)
    no_sitb = Column(String(80), nullable=False, index=True)
    no_sep = Column(String(64), default="", index=True)
    no_rm = Column(String(32), default="", index=True)
    no_kartu = Column(String(32), default="", index=True)
    nik = Column(String(32), default="", index=True)
    nama_pasien = Column(String(150), default="", index=True)
    tgl_lahir = Column(String(20), default="")
    diagnosis_tb = Column(String(255), default="")
    status_pengobatan = Column(String(100), default="")
    raw_data = Column(JSON, default=dict)
    created_at = Column(DateTime(timezone=True), default=utcnow)
