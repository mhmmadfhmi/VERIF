import re
from datetime import datetime
from typing import Any, Dict, List, Optional
from sqlalchemy.orm import Session

from app.models import (
    DocumentMatch,
    EklaimClaim,
    MedicalRecordCheck,
    ValidationResult,
    ValidationRule,
    VclaimVisit,
)
from app.services.coding_helper import build_koding_entry, suggest_icd9_for_text
from app.services.icd_dictionary import get_cached_icd_refs

DEFAULT_RULES = [
    {
        "kategori": "kaidah-koding",
        "kode_aturan": "KK-001",
        "nama_aturan": "Diagnosis Utama Tidak Spesifik (Kode R/Z) pada Rawat Inap",
        "deskripsi": "Pada Rawat Inap, kode gejala (R00-R99) atau faktor status (Z00-Z99) tidak disarankan menjadi diagnosis utama bila tersedia diagnosis definitif di diagnosis sekunder.",
        "tingkat_keparahan": "tinggi",
        "saran_perbaikan": "Tinjau resume medis dan pindahkan diagnosis definitif ke diagnosis utama sesuai kaidah koding INA-CBG.",
    },
    {
        "kategori": "kaidah-koding",
        "kode_aturan": "KK-002",
        "nama_aturan": "Kesesuaian Diagnosis dengan Jenis Kelamin Pasien",
        "deskripsi": "Kode diagnosis obstetri/ginekologi (O00-O99, N70-N98) hanya untuk perempuan, dan gangguan prostat/testis (N40-N51) hanya untuk laki-laki.",
        "tingkat_keparahan": "kritis",
        "saran_perbaikan": "Periksa kembali jenis kelamin pasien pada master pasien/SEP atau koreksi kode ICD-10 yang diinput.",
    },
    {
        "kategori": "kaidah-koding",
        "kode_aturan": "KK-003",
        "nama_aturan": "Duplikasi Kode Diagnosis atau Prosedur",
        "deskripsi": "Kode ICD-10 utama terulang di daftar sekunder atau terdapat kode ICD-9-CM duplikat dalam satu episode klaim.",
        "tingkat_keparahan": "sedang",
        "saran_perbaikan": "Hapus kode ICD yang terduplikasi di E-Klaim sebelum finalisasi grouping.",
    },
    {
        "kategori": "kaidah-koding",
        "kode_aturan": "KK-004",
        "nama_aturan": "Kombinasi Diabetes Mellitus dengan Komplikasi Tanpa Subkode Spesifik",
        "deskripsi": "Pasien Diabetes Mellitus (E10-E14) dengan komplikasi ginjal/mata/saraf (N18, H36, G63) menggunakan kode .9 (tanpa komplikasi) sehingga menyalahi kaidah kode kombinasi ICD-10.",
        "tingkat_keparahan": "tinggi",
        "saran_perbaikan": "Ubah kode DM menjadi subkategori komplikasi yang sesuai (misalnya E11.2 untuk nefropati diabetik).",
    },
    {
        "kategori": "ba-kesepakatan",
        "kode_aturan": "BA-001",
        "nama_aturan": "Rawat Inap Durasi <= 1 Hari (Indikasi One Day Care / RJ)",
        "deskripsi": "Berdasarkan BA Kesepakatan, rawat inap dengan LOS <= 1 hari dan pulang atas persetujuan dokter sering ditinjau sebagai rawat jalan/ODC kecuali kasus gawat darurat atau tindakan khusus.",
        "tingkat_keparahan": "tinggi",
        "saran_perbaikan": "Lampirkan bukti indikasi rawat inap gawat darurat pada resume medis atau evaluasi pengalihan ke klaim rawat jalan.",
    },
    {
        "kategori": "ba-kesepakatan",
        "kode_aturan": "BA-002",
        "nama_aturan": "Kesesuaian Durasi Ventilasi Mekanik (ICD-9 96.71 vs 96.72)",
        "deskripsi": "Kode 96.72 wajib untuk ventilasi >= 96 jam berturut-turut, sedangkan 96.71 untuk < 96 jam. Ketidaksesuaian jam ventilator berisiko koreksi BA Kesepakatan.",
        "tingkat_keparahan": "kritis",
        "saran_perbaikan": "Cocokkan catatan jam pemasangan ventilator di lembar ICU dengan kode 96.71 (<96 jam) atau 96.72 (>=96 jam).",
    },
    {
        "kategori": "ba-kesepakatan",
        "kode_aturan": "BA-003",
        "nama_aturan": "Prosedur Hemodialisis (39.95) Tanpa Diagnosis Gagal Ginjal",
        "deskripsi": "Sesuai BA Kesepakatan, klaim tindakan hemodialisis (39.95) harus didukung diagnosis gagal ginjal akut/kronis (N17-N19) serta catatan HD.",
        "tingkat_keparahan": "tinggi",
        "saran_perbaikan": "Tambahkan kode diagnosis gagal ginjal yang terkonfirmasi di rekam medis dan lampirkan laporan HD.",
    },
    {
        "kategori": "ba-kesepakatan",
        "kode_aturan": "BA-004",
        "nama_aturan": "Verifikasi Kriteria Sepsis / Pneumonia / Malnutrisi",
        "deskripsi": "Diagnosis Sepsis (A41), Pneumonia berat (J18), atau Malnutrisi (E40-E46) termasuk fokus audit BA Kesepakatan dan memerlukan bukti penunjang (kultur/SOFA/rontgen/antropometri).",
        "tingkat_keparahan": "sedang",
        "saran_perbaikan": "Pastikan hasil laboratorium, radiologi, atau asesmen klinis pendukung terlampir pada berkas klaim.",
    },
    {
        "kategori": "purifikasi",
        "kode_aturan": "PUR-001",
        "nama_aturan": "Duplikasi Nomor SEP pada Periode Klaim",
        "deskripsi": "Ditemukan lebih dari satu entri klaim dengan Nomor SEP yang sama.",
        "tingkat_keparahan": "kritis",
        "saran_perbaikan": "Hapus entri klaim ganda atau gabungkan menjadi satu SEP yang valid.",
    },
    {
        "kategori": "purifikasi",
        "kode_aturan": "PUR-002",
        "nama_aturan": "Format Nomor Kartu BPJS / Nomor SEP Tidak Standar",
        "deskripsi": "Nomor Kartu BPJS standar terdiri dari 13 digit numerik dan Nomor SEP minimal 15 karakter.",
        "tingkat_keparahan": "sedang",
        "saran_perbaikan": "Validasi ulang nomor kartu peserta dan nomor SEP terhadap data V-Claim.",
    },
    {
        "kategori": "purifikasi",
        "kode_aturan": "PUR-003",
        "nama_aturan": "Tanggal Pulang Lebih Awal dari Tanggal Masuk atau Data Wajib Kosong",
        "deskripsi": "Tanggal pulang < tanggal masuk atau field wajib (ICD-10 utama, kode INA-CBG, DPJP, tarif) tidak lengkap.",
        "tingkat_keparahan": "kritis",
        "saran_perbaikan": "Perbaiki tanggal pelayanan, lengkapi DPJP, kode diagnosis, serta lakukan grouping ulang di E-Klaim.",
    },
    {
        "kategori": "indikasi-pending",
        "kode_aturan": "PND-001",
        "nama_aturan": "Perbedaan Diagnosis E-Klaim vs V-Claim",
        "deskripsi": "Kode diagnosis utama E-Klaim tidak selaras dengan diagnosa awal di V-Claim tanpa penjelasan perubahan diagnosis klinis.",
        "tingkat_keparahan": "tinggi",
        "saran_perbaikan": "Pastikan resume medis menjelaskan penegakan diagnosis akhir atau selaraskan dengan V-Claim.",
    },
    {
        "kategori": "indikasi-pending",
        "kode_aturan": "PND-002",
        "nama_aturan": "Klaim E-Klaim Belum Padan dengan Kunjungan V-Claim",
        "deskripsi": "Nomor SEP pada E-Klaim tidak ditemukan pada data kunjungan V-Claim yang diunggah (atau sebaliknya).",
        "tingkat_keparahan": "tinggi",
        "saran_perbaikan": "Unggah data V-Claim periode terkait atau cek status penerbitan SEP di aplikasi V-Claim.",
    },
    {
        "kategori": "indikasi-pending",
        "kode_aturan": "PND-003",
        "nama_aturan": "Rekam Medis Tidak Lengkap / Dokumen Tidak Sesuai",
        "deskripsi": "Hasil pemeriksaan PDF menunjukkan rekam medis belum lengkap/tidak terbaca atau ada ketidaksesuaian antar dokumen SEP, Resume, dan PCare.",
        "tingkat_keparahan": "kritis",
        "saran_perbaikan": "Lengkapi komponen rekam medis yang kurang dan sinkronkan dokumen sebelum diajukan.",
    },
    {
        "kategori": "indikasi-pending",
        "kode_aturan": "PND-004",
        "nama_aturan": "Prosedur 88.78 Berulang pada Bulan yang Sama",
        "deskripsi": "Pasien menggunakan prosedur ICD-9-CM 88.78 (USG Kebidanan/Kehamilan) lebih dari 1 kali kunjungan pada bulan yang sama.",
        "tingkat_keparahan": "tinggi",
        "saran_perbaikan": "Periksa indikasi medis pengulangan USG (88.78) di bulan yang sama dan lampirkan keterangan klinis pada berkas klaim.",
    },
    {
        "kategori": "indikasi-pending",
        "kode_aturan": "PND-005",
        "nama_aturan": "Kode ICD-10 IM Sama Lebih dari 5x Kunjungan",
        "deskripsi": "Pasien menggunakan kode diagnosis ICD-10 IM (Indonesian Modification, seperti KG18) yang sama lebih dari 5 kali kunjungan.",
        "tingkat_keparahan": "tinggi",
        "saran_perbaikan": "Evaluasi kelanjutan terapi/episode pelayanan untuk kode ICD-10 IM yang melebihi 5x kunjungan dan pastikan dokumentasi klinis lengkap.",
    },
    {
        "kategori": "indikasi-pending",
        "kode_aturan": "PND-006",
        "nama_aturan": "DPJP KFR Tanpa Tindakan Terapi Terkoding (Hanya Konsultasi 89.01/89.07)",
        "deskripsi": "Klaim dengan DPJP Kedokteran Fisik & Rehabilitasi (KFR) tidak memiliki tindakan terapi ICD-9-CM terkoding, hanya konsultasi (89.01/89.07) atau kosong.",
        "tingkat_keparahan": "tinggi",
        "saran_perbaikan": "Pastikan tindakan terapi rehabilitasi medik (misal 93.xx) yang dilakukan telah dikoding di ICD-9-CM E-Klaim, bukan hanya konsultasi 89.01/89.07.",
    },
    {
        "kategori": "kunjungan-berulang",
        "kode_aturan": "KB-001",
        "nama_aturan": "Potensi Readmisi Rawat Inap <= 30 Hari",
        "deskripsi": "Pasien yang sama dirawat inap kembali dalam rentang <= 30 hari dengan kelompok diagnosis serupa.",
        "tingkat_keparahan": "tinggi",
        "saran_perbaikan": "Siapkan resume medis kedua periode untuk membuktikan episode klinis baru atau pertimbangkan aturan readmisi.",
    },
    {
        "kategori": "kunjungan-berulang",
        "kode_aturan": "KB-002",
        "nama_aturan": "Kunjungan Berulang Rawat Jalan <= 7 Hari di Poli Sama",
        "deskripsi": "Pasien melakukan kunjungan ulang ke poli yang sama dalam <= 7 hari, berpotensi dipertanyakan sebagai fragmented service.",
        "tingkat_keparahan": "sedang",
        "saran_perbaikan": "Lampirkan keterangan kontrol medis/hasil penunjang yang mengharuskan kunjungan ulang.",
    },
    {
        "kategori": "underklaim",
        "kode_aturan": "UK-001",
        "nama_aturan": "Selisih Tarif RS Jauh Lebih Tinggi dari Tarif INA-CBG (Potensi Underklaim)",
        "deskripsi": "Tarif RS melebihi Tarif INA-CBG lebih dari 35% pada klaim Severity Level I/II, berpotensi ada komorbiditas atau tindakan yang belum dikoding.",
        "tingkat_keparahan": "sedang",
        "saran_perbaikan": "Review ulang resume medis, hasil lab, dan laporan tindakan untuk memastikan seluruh diagnosis sekunder dan prosedur ICD-9-CM sudah dikoding.",
    },
    {
        "kategori": "underklaim",
        "kode_aturan": "UK-002",
        "nama_aturan": "Diagnosis / Tindakan Kelengkapan Rekam Medis Belum Terisi ICD-10 / ICD-9 di E-Klaim",
        "deskripsi": "Data diagnosis atau tindakan dari Kelengkapan Rekam Medis belum terisi pada ICD-10 maupun ICD-9-CM di E-Klaim (tindakan konsultasi dokter dikecualikan dari validasi ICD-9).",
        "tingkat_keparahan": "tinggi",
        "saran_perbaikan": "Lengkapi kode ICD-10 dan/atau prosedur ICD-9-CM yang terlewat di E-Klaim berdasarkan Kelengkapan Rekam Medis lalu lakukan re-grouping INA-CBG.",
    },
    {
        "kategori": "underklaim",
        "kode_aturan": "UK-003",
        "nama_aturan": "Special Procedure Belum Dipilih pada Grouper Khusus (H-2-36-0 / U-3-16-0)",
        "deskripsi": "Klaim dengan kode grouper H-2-36-0 (Prosedur Operasi Katarak) atau U-3-16-0 (Prosedur Pada Gigi) tidak memilih Special Procedure (Phacoemulsification / Odontektomi) di E-Klaim.",
        "tingkat_keparahan": "tinggi",
        "saran_perbaikan": "Pilih opsi Special Procedure yang sesuai (Phacoemulsification / YY-10-III untuk H-2-36-0, atau Odontektomi / YY-16-III untuk U-3-16-0) lalu lakukan Grouping ulang di E-Klaim.",
    },
    {
        "kategori": "underklaim",
        "kode_aturan": "UK-004",
        "nama_aturan": "Nilai Klaim Pemeriksaan Ultrasonografi (USG) Kurang dari Rp 566.200",
        "deskripsi": "Klaim dengan tindakan Pemeriksaan Ultrasonografi (USG) memiliki nilai klaim INA-CBG di bawah Rp 566.200 (tarif acuan grup Z-3-23-0).",
        "tingkat_keparahan": "tinggi",
        "saran_perbaikan": "Pastikan prosedur Ultrasonografi (ICD-9-CM 88.7x) telah dikoding dan di-grouping ulang di E-Klaim sehingga nilai klaim mencapai >= Rp 566.200.",
    },
    {
        "kategori": "underklaim",
        "kode_aturan": "UK-005",
        "nama_aturan": "Nilai Klaim Pemeriksaan MSCT Scan Kurang dari Rp 1.000.000",
        "deskripsi": "Klaim dengan tindakan Pemeriksaan MSCT Scan memiliki nilai klaim INA-CBG di bawah Rp 1.000.000.",
        "tingkat_keparahan": "tinggi",
        "saran_perbaikan": "Pastikan prosedur MSCT Scan / CT Scan telah dikoding pada ICD-9-CM dan di-grouping ulang di E-Klaim sehingga nilai klaim > Rp 1.000.000.",
    },
]


TINDAKAN_MIN_TARIF_RULES = [
    {
        "kode_aturan": "UK-004",
        "label": "Pemeriksaan Ultrasonografi",
        "min_tarif": 566200.0,
        "text_pattern": re.compile(r"\b(?:usg|ultrasonografi|ultrasound)\b", re.IGNORECASE),
        "icd9_prefixes": ("88.7",),
    },
    {
        "kode_aturan": "UK-005",
        "label": "Pemeriksaan MSCT Scan",
        "min_tarif": 1000000.0,
        "text_pattern": re.compile(r"\b(?:msct(?:\s*scan)?|ct[\s\-]*scan)\b", re.IGNORECASE),
        "icd9_prefixes": ("87.03", "87.41", "87.71", "88.01", "88.38"),
    },
]


SPECIAL_PROCEDURE_GROUPERS: Dict[str, Dict[str, str]] = {
    "H-2-36-0": {
        "group": "PROSEDUR OPERASI KATARAK",
        "special_procedure": "Phacoemulsification",
        "kode_sp": "YY-10-III",
    },
    "U-3-16-0": {
        "group": "PROSEDUR PADA GIGI",
        "special_procedure": "Odontektomi",
        "kode_sp": "YY-16-III",
    },
}


DEFAULT_REG_REFS = {
    "KK-001": "PMK 26/2021 Bab II",
    "KK-002": "PMK 26/2021 Bab II & ICD-10 Vol. 2",
    "KK-003": "PMK 26/2021 Bab II",
    "KK-004": "PMK 26/2021 Bab II (Combination Code)",
    "BA-001": "BA Kesepakatan BPJS",
    "BA-002": "BA Kesepakatan BPJS",
    "BA-003": "BA Kesepakatan BPJS",
    "BA-004": "BA Kesepakatan BPJS",
    "PUR-001": "PMK 28/2014 & Juknis V-Claim",
    "PUR-002": "PMK 28/2014 & Juknis V-Claim",
    "PUR-003": "PMK 3/2023 & Juknis E-Klaim",
    "PND-001": "PMK 26/2021 & BA Kesepakatan",
    "PND-002": "Juknis V-Claim & E-Klaim",
    "PND-003": "PMK 24/2022 (Rekam Medis)",
    "PND-004": "BA Kesepakatan & Manual Verifikasi BPJS (88.78)",
    "PND-005": "Juknis E-Klaim / ICD-10-IM & Manual Verifikasi BPJS",
    "PND-006": "PMK 26/2021 & BA Kesepakatan KFR",
    "KB-001": "PMK 26/2021 Bab III (Episode Pelayanan)",
    "KB-002": "PMK 26/2021 Bab III",
    "UK-001": "PMK 26/2021 & PMK 3/2023",
    "UK-002": "PMK 26/2021 Bab II",
    "UK-003": "PMK 3/2023 & Juknis E-Klaim (Special CMG)",
    "UK-004": "PMK 3/2023 (Tarif INA-CBG Z-3-23-0)",
    "UK-005": "PMK 3/2023 (Tarif INA-CBG Prosedur CT/MSCT)",
}


def ensure_default_rules(db: Session, facility_id: int) -> None:
    existing = {
        r.kode_aturan: r
        for r in db.query(ValidationRule).filter(ValidationRule.facility_id == facility_id).all()
    }
    for rule in DEFAULT_RULES:
        reg_ref = rule.get("referensi_regulasi") or DEFAULT_REG_REFS.get(rule["kode_aturan"], "")
        if rule["kode_aturan"] not in existing:
            db.add(
                ValidationRule(
                    facility_id=facility_id,
                    kategori=rule["kategori"],
                    kode_aturan=rule["kode_aturan"],
                    nama_aturan=rule["nama_aturan"],
                    deskripsi=rule["deskripsi"],
                    referensi_regulasi=reg_ref,
                    tingkat_keparahan=rule["tingkat_keparahan"],
                    saran_perbaikan=rule["saran_perbaikan"],
                    is_active=True,
                )
            )
        elif not existing[rule["kode_aturan"]].referensi_regulasi and reg_ref:
            existing[rule["kode_aturan"]].referensi_regulasi = reg_ref
    db.commit()


def _parse_dt(s: str) -> Optional[datetime]:
    if not s:
        return None
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(s[:10], fmt)
        except ValueError:
            continue
    return None


def _icd_prefix(code: str) -> str:
    return (code or "").strip().upper()[:3]


def _is_empty_tindakan(text: str) -> bool:
    low = re.sub(r"\s+", " ", (text or "").strip().lower())
    return low in {"", "-", "--", "tidak ada", "nihil", "kosong", "none", "null"}


def _is_konsultasi_dokter(text: str) -> bool:
    """Deteksi tindakan konsultasi/visite dokter agar dikecualikan dari validasi ICD-9."""
    low = re.sub(r"\s+", " ", (text or "").strip().lower())
    if not low:
        return False
    if low in {"konsul", "konsultasi"}:
        return True
    return bool(
        re.search(
            r"\b(?:konsul(?:tasi)?\s*(?:dokter|spesialis|rawat\s*jalan|poli|medis)|visite\s*dokter|pemeriksaan\s*dokter)\b",
            low,
        )
        or re.search(r"\bkonsul(?:tasi)?\s*(?:\(|dr\.?|sp\.?)", low)
    )


def _has_special_procedure(claim: EklaimClaim) -> bool:
    """Cek apakah Special Procedure (CMG SP) sudah dipilih/terisi pada klaim E-Klaim."""
    empty_tokens = {"", "-", "--", "NONE", "NULL", "0"}
    for val in (claim.sp, claim.in_sp, claim.deskripsi_sp):
        if str(val or "").strip().upper() not in empty_tokens:
            return True
    return float(claim.tarif_sp or 0) > 0


def _is_icd10_im(code: str) -> bool:
    """Deteksi kode ICD-10 Indonesian Modification (IM) seperti KG18, kode awalan >=2 huruf, atau ekstensi lokal."""
    c = (code or "").strip().upper()
    if not c:
        return False
    if re.match(r"^[A-Z]{2,}[0-9]", c) or c.endswith("IM"):
        return True
    if "." in c and len(c.split(".", 1)[1]) >= 3:
        return True
    return False


def _is_dpjp_kfr(
    claim: EklaimClaim,
    visit: Optional[VclaimVisit],
    mr: Optional[MedicalRecordCheck],
) -> bool:
    """Deteksi apakah DPJP berasal dari spesialis Kedokteran Fisik & Rehabilitasi (KFR)."""
    candidates = [
        claim.dpjp or "",
        visit.dpjp if visit else "",
        ((mr.extracted_metadata or {}).get("dokter_pdf") or "") if mr else "",
    ]
    return any(
        re.search(r"\b(?:sp\.?\s*kfr|kfr)\b", cand, re.IGNORECASE)
        for cand in candidates
        if cand
    )


def _patient_key(claim: EklaimClaim) -> str:
    return (claim.no_kartu or claim.no_rm or claim.nama_pasien or "").strip().lower()


def _visit_month(claim: EklaimClaim) -> str:
    tgl = (claim.tgl_masuk or "").strip()
    if len(tgl) >= 7 and tgl[4] == "-":
        return tgl[:7]
    return (claim.periode or "").strip()


def _collect_claim_tindakan_texts(
    claim: EklaimClaim,
    mr: Optional[MedicalRecordCheck],
    koding: Optional[Dict[str, Any]],
) -> List[str]:
    """Kumpulkan seluruh teks nama tindakan/penunjang dari Rekam Medis & E-Klaim."""
    texts: List[str] = []
    if koding:
        texts.extend(str(tr.get("tindakan") or "") for tr in koding.get("tindakan_rows", []))
    if mr:
        meta = mr.extracted_metadata or {}
        texts.append(str(meta.get("tindakan_pdf") or ""))
        texts.append(str((meta.get("pengkajian_medis") or {}).get("tindakan") or ""))
        for sheet in meta.get("pengkajian_medis_list") or []:
            texts.append(str(sheet.get("tindakan") or ""))
        for rit in meta.get("rincian_items") or []:
            texts.append(str(rit.get("nama_item") or ""))
        pen = meta.get("penunjang_info") or {}
        texts.append(str(pen.get("jenis") or ""))
        for rtp in pen.get("rincian_tagihan_penunjang") or []:
            texts.append(str(rtp or ""))
    texts.append(str(claim.deskripsi_inacbg or ""))
    return [t.strip() for t in texts if t and t.strip()]


def _add_finding(
    findings: List[ValidationResult],
    facility_id: int,
    periode: str,
    kategori: str,
    severity: str,
    kode_aturan: str,
    judul: str,
    pesan: str,
    saran: str,
    claim: Optional[EklaimClaim] = None,
    visit: Optional[VclaimVisit] = None,
    metadata: Optional[Dict[str, Any]] = None,
) -> None:
    findings.append(
        ValidationResult(
            facility_id=facility_id,
            periode=periode,
            kategori=kategori,
            tingkat_keparahan=severity,
            kode_aturan=kode_aturan,
            judul=judul,
            pesan=pesan,
            saran_perbaikan=saran,
            no_sep=(claim.no_sep if claim else (visit.no_sep if visit else "")),
            no_rm=(claim.no_rm if claim else (visit.no_rm if visit else "")),
            nama_pasien=(claim.nama_pasien if claim else (visit.nama_pasien if visit else "")),
            claim_id=claim.id if claim else None,
            visit_id=visit.id if visit else None,
            status_tindak_lanjut="baru",
            metadata_json=metadata or {},
        )
    )


def rebuild_document_matches(db: Session, facility_id: int, periode: Optional[str] = None) -> int:
    q_claims = db.query(EklaimClaim).filter(EklaimClaim.facility_id == facility_id)
    q_visits = db.query(VclaimVisit).filter(VclaimVisit.facility_id == facility_id)
    q_mr = db.query(MedicalRecordCheck).filter(MedicalRecordCheck.facility_id == facility_id)
    if periode:
        q_claims = q_claims.filter(EklaimClaim.periode == periode)
        q_visits = q_visits.filter(VclaimVisit.periode == periode)
        q_mr = q_mr.filter(MedicalRecordCheck.periode == periode)

    claims = {c.no_sep: c for c in q_claims.all()}
    visits = {v.no_sep: v for v in q_visits.all()}
    mrs = {m.no_sep: m for m in q_mr.all()}

    # Clear existing matches for scope
    del_q = db.query(DocumentMatch).filter(DocumentMatch.facility_id == facility_id)
    if periode:
        del_q = del_q.filter(DocumentMatch.periode == periode)
    del_q.delete(synchronize_session=False)

    all_seps = sorted(set(claims.keys()) | set(visits.keys()) | set(mrs.keys()))
    created = 0
    for sep in all_seps:
        c = claims.get(sep)
        v = visits.get(sep)
        m = mrs.get(sep)
        eff_periode = (c.periode if c else (v.periode if v else (m.periode if m else (periode or "2026-12"))))
        nama = (c.nama_pasien if c else (v.nama_pasien if v else (m.nama_pasien if m else "")))

        # Extract structured PDF metadata (fallback to regex on preview if legacy seeded row)
        mr_preview = (m.extracted_text_preview or "") if m else ""
        mr_meta = (m.extracted_metadata or {}) if m else {}
        mr_sheets = (m.sheet_checks or {}) if m else {}
        import re
        pdf_icds = mr_meta.get("icd_codes") or (re.findall(r"\b([A-TV-Z][0-9]{2}(?:\.[0-9A-Z]{1,2})?)\b", mr_preview.upper()) if mr_preview else [])
        pdf_procs = mr_meta.get("proc_codes") or (re.findall(r"\b([0-9]{2}\.[0-9]{1,2})\b", mr_preview) if mr_preview else [])
        pdf_date_match = re.search(r"([0-9]{4}-[0-9]{2}-[0-9]{2})", mr_preview)
        pdf_date = mr_meta.get("tgl_sep_pdf") or (pdf_date_match.group(1) if pdf_date_match else "")

        diag_sep_pdf = (mr_meta.get("diagnosa_sep_pdf") or "").strip()
        diag_pengkajian_pdf = (mr_meta.get("diagnosa_pengkajian_pdf") or "").strip()
        diag_tindakan_pdf = (mr_meta.get("diagnosa_tindakan_pdf") or "").strip()
        diag_rincian_pdf = (mr_meta.get("diagnosa_rincian_pdf") or "").strip()
        total_biaya_pdf = float(mr_meta.get("total_biaya_pdf") or 0.0)
        dokter_pdf = (mr_meta.get("dokter_pdf") or "").strip()
        poli_pdf = (mr_meta.get("poli_pdf") or "").strip()
        tindakan_pdf = (mr_meta.get("tindakan_pdf") or "").strip()

        def _extract_code_token(val: str) -> str:
            if not val:
                return ""
            m_icd = re.search(r"\b([A-TV-Z][0-9]{2}(?:\.[0-9A-Z]{1,2})?)\b", val.upper())
            return m_icd.group(1) if m_icd else val.strip().upper()

        diag_sep_pdf_tok = _extract_code_token(diag_sep_pdf)
        diag_pengkajian_tok = _extract_code_token(diag_pengkajian_pdf)

        sep_data = {
            "tersedia": bool(v or c or (m and mr_sheets.get("sep"))),
            "no_sep": sep,
            "tgl_pelayanan": (v.tgl_sep if v and v.tgl_sep else (pdf_date or (c.tgl_masuk if c else ""))),
            "tgl_sep_pdf": pdf_date,
            "diagnosa_sep": (v.diagnosa_awal if v and v.diagnosa_awal else (diag_sep_pdf_tok or (c.icd10_utama if c else ""))),
            "diagnosa_sep_pdf": diag_sep_pdf,
            "poli_atau_kelas": (v.poli_tujuan if v and v.poli_tujuan else (poli_pdf or (f"Kelas {c.kelas_rawat}" if c else ""))),
            "dpjp": (v.dpjp if v and v.dpjp else (dokter_pdf or (c.dpjp if c else ""))),
        }
        resume_data = {
            "tersedia": bool(m),
            "status_rm": m.status if m else "Belum Diunggah",
            "diagnosa_resume": diag_pengkajian_tok or (pdf_icds[0] if pdf_icds else (c.icd10_utama if c and m else "")),
            "diagnosa_pengkajian_pdf": diag_pengkajian_pdf,
            "diagnosa_tindakan_pdf": diag_tindakan_pdf,
            "diagnosa_rincian_pdf": diag_rincian_pdf,
            "diagnosa_sekunder_resume": pdf_icds[1:] if len(pdf_icds) > 1 else [],
            "tindakan_resume": pdf_procs if pdf_procs else ([tindakan_pdf] if tindakan_pdf else (c.icd9_prosedur if c and m else [])),
            "tindakan_pdf": tindakan_pdf,
            "resep_items": mr_meta.get("resep_items", []),
            "total_biaya_pdf": total_biaya_pdf,
            "dokter_pdf": dokter_pdf,
            "tgl_pelayanan_resume": pdf_date or (c.tgl_masuk if c and m else ""),
            "sheet_checks": mr_sheets,
            "sheets_found": mr_meta.get("sheets_found", []),
        }
        bukti_data = {
            "tersedia": bool(c),
            "icd10_klaim": c.icd10_utama if c else "",
            "icd10_sekunder_klaim": c.icd10_sekunder if c else [],
            "tindakan_diklaim": c.icd9_prosedur if c else [],
            "tgl_masuk": c.tgl_masuk if c else "",
            "tgl_pulang": c.tgl_pulang if c else "",
            "tarif_inacbg": c.tarif_inacbg if c else 0,
            "tarif_rs": c.tarif_rs if c else 0,
            "dpjp": c.dpjp if c else "",
        }
        pcare_data = {
            "tersedia": bool((v and (v.pcare_kode_faskes or v.pcare_diagnosa or v.faskes_perujuk)) or mr_meta.get("faskes_perujuk_pdf")),
            "kode_faskes": v.pcare_kode_faskes if v else "",
            "faskes_perujuk": (v.faskes_perujuk if v and v.faskes_perujuk else (mr_meta.get("faskes_perujuk_pdf") or "")),
            "diagnosa_pcare": v.pcare_diagnosa if v else "",
        }

        discrepancies: List[Dict[str, str]] = []

        # 1. Diagnosis V-Claim vs E-Klaim & PDF (SEP vs Pengkajian/Resume)
        diag_vclaim = (v.diagnosa_awal if v else "").upper()
        diag_sep = sep_data["diagnosa_sep"].upper()
        diag_resume = resume_data["diagnosa_resume"].upper()
        diag_klaim = bukti_data["icd10_klaim"].upper()

        if diag_vclaim and diag_klaim and _icd_prefix(diag_vclaim) != _icd_prefix(diag_klaim):
            discrepancies.append({
                "field": "Diagnosis Utama (V-Claim vs E-Klaim)",
                "sumber_a": "V-Claim",
                "nilai_a": diag_vclaim,
                "sumber_b": "E-Klaim",
                "nilai_b": diag_klaim,
                "tingkat": "tinggi",
                "penjelasan": f"Diagnosis awal di V-Claim ({diag_vclaim}) berbeda dengan diagnosis utama di E-Klaim ({diag_klaim}).",
            })

        if diag_sep_pdf_tok and diag_pengkajian_tok and _icd_prefix(diag_sep_pdf_tok) != _icd_prefix(diag_pengkajian_tok):
            discrepancies.append({
                "field": "Diagnosis SEP PDF vs Pengkajian/Klinis PDF",
                "sumber_a": "PDF SEP & Rincian Biaya",
                "nilai_a": diag_sep_pdf or diag_sep_pdf_tok,
                "sumber_b": "PDF Pengkajian / Tindakan",
                "nilai_b": diag_pengkajian_pdf or diag_pengkajian_tok,
                "tingkat": "tinggi",
                "penjelasan": f"Diagnosis pada lembar SEP PDF ({diag_sep_pdf}) berbeda dengan diagnosis klinis pada Pengkajian Harian/Tindakan PDF ({diag_pengkajian_pdf}).",
            })
        elif diag_sep and diag_resume and _icd_prefix(diag_sep) != _icd_prefix(diag_resume):
            discrepancies.append({
                "field": "Diagnosis SEP vs Resume Medis (PDF)",
                "sumber_a": "SEP / V-Claim",
                "nilai_a": diag_sep,
                "sumber_b": "Berkas PDF (Pengkajian/Resume)",
                "nilai_b": diag_resume,
                "tingkat": "tinggi",
                "penjelasan": f"Diagnosis pada SEP ({diag_sep}) tidak cocok dengan diagnosis pada Berkas PDF ({diag_resume}).",
            })

        if diag_klaim and diag_pengkajian_tok and _icd_prefix(diag_klaim) != _icd_prefix(diag_pengkajian_tok):
            # Ignore when E-Klaim already encodes BPH as N40 and PDF says BPH
            if not (diag_pengkajian_tok == "BPH" and _icd_prefix(diag_klaim) == "N40"):
                discrepancies.append({
                    "field": "Diagnosis E-Klaim vs Pengkajian PDF",
                    "sumber_a": "E-Klaim",
                    "nilai_a": diag_klaim,
                    "sumber_b": "Berkas PDF",
                    "nilai_b": diag_pengkajian_pdf or diag_pengkajian_tok,
                    "tingkat": "tinggi",
                    "penjelasan": f"Diagnosis utama E-Klaim ({diag_klaim}) berbeda dengan Pengkajian/Resume PDF ({diag_pengkajian_pdf or diag_pengkajian_tok}).",
                })

        # 2. Tindakan diklaim vs Berkas PDF
        if c and c.icd9_prosedur and m and pdf_procs:
            missing_in_resume = [p for p in c.icd9_prosedur if p not in pdf_procs]
            if missing_in_resume:
                discrepancies.append({
                    "field": "Tindakan / Prosedur",
                    "sumber_a": "Bukti Pelayanan / E-Klaim",
                    "nilai_a": ", ".join(missing_in_resume),
                    "sumber_b": "Berkas PDF (Tindakan/Resume)",
                    "nilai_b": ", ".join(pdf_procs) or "-",
                    "tingkat": "kritis",
                    "penjelasan": f"Tindakan yang diklaim ({', '.join(missing_in_resume)}) tidak tercatat di berkas PDF.",
                })
        elif m and tindakan_pdf and c and not c.icd9_prosedur:
            discrepancies.append({
                "field": "Tindakan Medis PDF vs E-Klaim",
                "sumber_a": "Berkas PDF (Tindakan Medis)",
                "nilai_a": tindakan_pdf,
                "sumber_b": "E-Klaim (Proclist)",
                "nilai_b": "Kosong (-)",
                "tingkat": "sedang",
                "penjelasan": f"Berkas PDF mencatat tindakan ({tindakan_pdf}), namun belum terkoding pada PROCLIST E-Klaim.",
            })

        # 3. Tarif RS Rincian Biaya PDF vs E-Klaim
        if c and c.tarif_rs > 0 and total_biaya_pdf > 0 and abs(c.tarif_rs - total_biaya_pdf) > 1000:
            discrepancies.append({
                "field": "Total Tarif RS (E-Klaim vs PDF Rincian Biaya)",
                "sumber_a": "E-Klaim (TARIF_RS)",
                "nilai_a": f"Rp {c.tarif_rs:,.0f}",
                "sumber_b": "PDF Rincian Biaya",
                "nilai_b": f"Rp {total_biaya_pdf:,.0f}",
                "tingkat": "tinggi",
                "penjelasan": f"Total biaya RS di E-Klaim (Rp {c.tarif_rs:,.0f}) berbeda dengan Rincian Biaya Pelayanan Pasien PDF (Rp {total_biaya_pdf:,.0f}).",
            })

        # 4. Tanggal pelayanan tidak sinkron (V-Claim vs E-Klaim vs PDF)
        tgl_sep = sep_data["tgl_pelayanan"]
        tgl_klaim = bukti_data["tgl_masuk"]
        if v and v.tgl_sep and tgl_klaim and v.tgl_sep != tgl_klaim:
            discrepancies.append({
                "field": "Tanggal Pelayanan (V-Claim vs E-Klaim)",
                "sumber_a": "SEP / V-Claim",
                "nilai_a": v.tgl_sep,
                "sumber_b": "E-Klaim",
                "nilai_b": tgl_klaim,
                "tingkat": "tinggi",
                "penjelasan": f"Tanggal pelayanan di V-Claim ({v.tgl_sep}) tidak sinkron dengan tanggal masuk E-Klaim ({tgl_klaim}).",
            })
        if pdf_date and tgl_klaim and pdf_date != tgl_klaim:
            discrepancies.append({
                "field": "Tanggal Pelayanan (PDF vs E-Klaim)",
                "sumber_a": "Berkas PDF",
                "nilai_a": pdf_date,
                "sumber_b": "E-Klaim",
                "nilai_b": tgl_klaim,
                "tingkat": "tinggi",
                "penjelasan": f"Tanggal pelayanan di Berkas PDF ({pdf_date}) berbeda dengan tanggal masuk E-Klaim ({tgl_klaim}).",
            })

        # 5. DPJP sinkronisasi V-Claim / E-Klaim / PDF
        dpjp_v = (v.dpjp if v else "").strip().lower()
        dpjp_c = (c.dpjp if c else "").strip().lower()
        if dpjp_v and dpjp_c and dpjp_v.split(",")[0] != dpjp_c.split(",")[0] and dpjp_v not in dpjp_c and dpjp_c not in dpjp_v:
            discrepancies.append({
                "field": "Nama DPJP (V-Claim vs E-Klaim)",
                "sumber_a": "V-Claim",
                "nilai_a": v.dpjp,
                "sumber_b": "E-Klaim",
                "nilai_b": c.dpjp,
                "tingkat": "sedang",
                "penjelasan": f"Nama DPJP V-Claim ({v.dpjp}) berbeda dengan DPJP E-Klaim ({c.dpjp}).",
            })

        # 6. Data PCare vs SEP / Klaim
        if pcare_data["diagnosa_pcare"] and diag_sep and _icd_prefix(pcare_data["diagnosa_pcare"]) != _icd_prefix(diag_sep):
            discrepancies.append({
                "field": "Diagnosis Rujukan PCare",
                "sumber_a": "PCare (FKTP)",
                "nilai_a": pcare_data["diagnosa_pcare"],
                "sumber_b": "SEP (FKRTL)",
                "nilai_b": diag_sep,
                "tingkat": "sedang",
                "penjelasan": f"Diagnosis rujukan PCare ({pcare_data['diagnosa_pcare']}) berbeda dengan SEP ({diag_sep}).",
            })

        if not m:
            discrepancies.append({
                "field": "Berkas PDF Rekam Medis",
                "sumber_a": "Berkas PDF (SEP - Rincian Biaya)",
                "nilai_a": "Belum Diunggah",
                "sumber_b": "Klaim E-Klaim / V-Claim",
                "nilai_b": sep,
                "tingkat": "sedang",
                "penjelasan": "PDF Rekam Medis (SEP sampai Rincian Biaya) untuk SEP ini belum diunggah untuk pencocokan silang.",
            })
        elif m.status != "Lengkap":
            discrepancies.append({
                "field": "Kelengkapan Rekam Medis (PDF)",
                "sumber_a": "Berkas PDF",
                "nilai_a": f"{m.status} ({', '.join(m.komponen_kurang or [])})",
                "sumber_b": "Standar Verifikasi BPJS",
                "nilai_b": "Wajib Lengkap & Terbaca",
                "tingkat": "kritis",
                "penjelasan": f"Rekam medis berstatus {m.status}: komponen kurang {', '.join(m.komponen_kurang or [])}.",
            })

        has_critical_or_high = any(d["tingkat"] in {"kritis", "tinggi"} for d in discrepancies)
        if not discrepancies:
            status_kesesuaian = "Sesuai"
        elif has_critical_or_high:
            status_kesesuaian = "Tidak Sesuai"
        else:
            status_kesesuaian = "Parsial"

        db.add(
            DocumentMatch(
                facility_id=facility_id,
                periode=eff_periode,
                no_sep=sep,
                nama_pasien=nama,
                status_kesesuaian=status_kesesuaian,
                sep_data=sep_data,
                resume_medis_data=resume_data,
                bukti_pelayanan_data=bukti_data,
                pcare_data=pcare_data,
                discrepancies=discrepancies,
                source_pdf_batch_id=m.upload_batch_id if m else None,
            )
        )
        created += 1

    db.commit()
    return created


def run_all_validations(
    db: Session,
    facility_id: int,
    periode: Optional[str] = None,
    categories: Optional[List[str]] = None,
) -> Dict[str, Any]:
    ensure_default_rules(db, facility_id)
    active_rules = {
        r.kode_aturan: r
        for r in db.query(ValidationRule)
        .filter(ValidationRule.facility_id == facility_id, ValidationRule.is_active == True)
        .all()
    }

    # First rebuild document cross-matches so PND-003 & UK-002 use latest state
    rebuild_document_matches(db, facility_id, periode)

    q_claims = db.query(EklaimClaim).filter(EklaimClaim.facility_id == facility_id)
    q_visits = db.query(VclaimVisit).filter(VclaimVisit.facility_id == facility_id)
    q_mr = db.query(MedicalRecordCheck).filter(MedicalRecordCheck.facility_id == facility_id)
    q_dm = db.query(DocumentMatch).filter(DocumentMatch.facility_id == facility_id)
    if periode:
        q_claims = q_claims.filter(EklaimClaim.periode == periode)
        q_visits = q_visits.filter(VclaimVisit.periode == periode)
        q_mr = q_mr.filter(MedicalRecordCheck.periode == periode)
        q_dm = q_dm.filter(DocumentMatch.periode == periode)

    claims = q_claims.all()
    visits = q_visits.all()
    mr_checks = {m.no_sep: m for m in q_mr.all()}
    doc_matches = {d.no_sep: d for d in q_dm.all()}
    visit_by_sep = {v.no_sep: v for v in visits}
    claim_by_sep = {c.no_sep: c for c in claims}

    # Clear old validation results for target scope
    del_q = db.query(ValidationResult).filter(ValidationResult.facility_id == facility_id)
    if periode:
        del_q = del_q.filter(ValidationResult.periode == periode)
    if categories:
        del_q = del_q.filter(ValidationResult.kategori.in_(categories))
    del_q.delete(synchronize_session=False)
    db.commit()

    allowed_cats = set(categories) if categories else {
        "kaidah-koding", "ba-kesepakatan", "purifikasi",
        "indikasi-pending", "kunjungan-berulang", "underklaim",
    }

    findings: List[ValidationResult] = []
    sep_counts: Dict[str, List[EklaimClaim]] = {}
    for c in claims:
        sep_counts.setdefault(c.no_sep, []).append(c)

    def rule_on(code: str) -> bool:
        return code in active_rules

    def rule_sev(code: str, fallback: str) -> str:
        return active_rules[code].tingkat_keparahan if code in active_rules else fallback

    for c in claims:
        eff_p = c.periode
        v = visit_by_sep.get(c.no_sep)
        mr = mr_checks.get(c.no_sep)
        dm = doc_matches.get(c.no_sep)
        diag_u = (c.icd10_utama or "").upper()
        sek = [s.upper() for s in (c.icd10_sekunder or [])]
        procs = [p.upper() for p in (c.icd9_prosedur or [])]

        # 1. KAIDAH KODING
        if "kaidah-koding" in allowed_cats:
            if rule_on("KK-001") and c.jenis_rawat == "RI" and diag_u and diag_u[0] in {"R", "Z"} and sek:
                _add_finding(
                    findings, facility_id, eff_p, "kaidah-koding", rule_sev("KK-001", "tinggi"),
                    "KK-001",
                    f"Diagnosis utama tidak spesifik ({diag_u}) pada Rawat Inap",
                    f"Klaim {c.no_sep} ({c.nama_pasien}) menggunakan kode {diag_u} sebagai diagnosis utama padahal terdapat diagnosis sekunder ({', '.join(sek)}).",
                    active_rules["KK-001"].saran_perbaikan,
                    claim=c, visit=v, metadata={"icd10_utama": diag_u, "icd10_sekunder": sek},
                )

            if rule_on("KK-002") and diag_u:
                male_only = any(diag_u.startswith(f"N{n}") for n in range(40, 52))
                female_only = diag_u.startswith("O") or any(diag_u.startswith(f"N{n}") for n in range(70, 99))
                if (c.jenis_kelamin == "L" and female_only) or (c.jenis_kelamin == "P" and male_only):
                    _add_finding(
                        findings, facility_id, eff_p, "kaidah-koding", rule_sev("KK-002", "kritis"),
                        "KK-002",
                        f"Ketidaksesuaian kode {diag_u} dengan jenis kelamin ({c.jenis_kelamin})",
                        f"Pasien {c.nama_pasien} berjenis kelamin '{c.jenis_kelamin}' tetapi dikoding dengan diagnosis {diag_u}.",
                        active_rules["KK-002"].saran_perbaikan,
                        claim=c, visit=v,
                    )

            if rule_on("KK-003"):
                dup_diag = [s for s in sek if s == diag_u] or len(sek) != len(set(sek))
                dup_proc = len(procs) != len(set(procs))
                if dup_diag or dup_proc:
                    _add_finding(
                        findings, facility_id, eff_p, "kaidah-koding", rule_sev("KK-003", "sedang"),
                        "KK-003",
                        "Duplikasi kode ICD-10 atau ICD-9-CM dalam satu klaim",
                        f"Ditemukan pengulangan kode pada klaim {c.no_sep} (utama: {diag_u}, sekunder: {sek}, prosedur: {procs}).",
                        active_rules["KK-003"].saran_perbaikan,
                        claim=c, visit=v,
                    )

            if rule_on("KK-004") and diag_u.startswith(("E10.9", "E11.9", "E13.9", "E14.9")):
                comp_codes = [s for s in sek if s.startswith(("N18", "H36", "G63", "I79", "L97"))]
                if comp_codes:
                    _add_finding(
                        findings, facility_id, eff_p, "kaidah-koding", rule_sev("KK-004", "tinggi"),
                        "KK-004",
                        f"Kode DM {diag_u} harus memakai subkategori komplikasi",
                        f"Terdapat komplikasi ({', '.join(comp_codes)}) bersama kode DM tanpa komplikasi ({diag_u}).",
                        active_rules["KK-004"].saran_perbaikan,
                        claim=c, visit=v,
                    )

        # 2. BA KESEPAKATAN
        if "ba-kesepakatan" in allowed_cats:
            if rule_on("BA-001") and c.jenis_rawat == "RI" and c.los_hari <= 1 and "persetujuan" in (c.cara_pulang or "").lower():
                _add_finding(
                    findings, facility_id, eff_p, "ba-kesepakatan", rule_sev("BA-001", "tinggi"),
                    "BA-001",
                    f"Rawat Inap LOS {c.los_hari} hari berisiko dikoreksi ke Rawat Jalan",
                    f"Klaim {c.no_sep} berstatus Rawat Inap dengan lama rawat {c.los_hari} hari dan pulang atas persetujuan dokter.",
                    active_rules["BA-001"].saran_perbaikan,
                    claim=c, visit=v,
                )

            if rule_on("BA-002"):
                if ("96.72" in procs and 0 < c.ventilator_jam < 96) or ("96.71" in procs and c.ventilator_jam >= 96):
                    _add_finding(
                        findings, facility_id, eff_p, "ba-kesepakatan", rule_sev("BA-002", "kritis"),
                        "BA-002",
                        "Durasi ventilator tidak cocok dengan kode ICD-9-CM (96.71 vs 96.72)",
                        f"Klaim {c.no_sep} mencatat durasi ventilator {c.ventilator_jam} jam dengan kode prosedur {', '.join(procs)}.",
                        active_rules["BA-002"].saran_perbaikan,
                        claim=c, visit=v,
                    )

            if rule_on("BA-003") and "39.95" in procs:
                all_diags = [diag_u] + sek
                if not any(d.startswith(("N17", "N18", "N19")) for d in all_diags):
                    _add_finding(
                        findings, facility_id, eff_p, "ba-kesepakatan", rule_sev("BA-003", "tinggi"),
                        "BA-003",
                        "Hemodialisis (39.95) tanpa kode diagnosis gagal ginjal",
                        f"Prosedur 39.95 diklaim pada {c.no_sep} tanpa diagnosis N17/N18/N19.",
                        active_rules["BA-003"].saran_perbaikan,
                        claim=c, visit=v,
                    )

            if rule_on("BA-004") and any(d.startswith(("A41", "J18", "E40", "E41", "E43", "E44")) for d in [diag_u] + sek):
                if not mr or mr.status != "Lengkap":
                    _add_finding(
                        findings, facility_id, eff_p, "ba-kesepakatan", rule_sev("BA-004", "sedang"),
                        "BA-004",
                        f"Diagnosis fokus BA Kesepakatan ({diag_u}) belum disertai bukti RM lengkap",
                        f"Diagnosis {diag_u} memerlukan bukti penunjang klinis lengkap agar memenuhi BA Kesepakatan.",
                        active_rules["BA-004"].saran_perbaikan,
                        claim=c, visit=v,
                    )

        # 3. PURIFIKASI
        if "purifikasi" in allowed_cats:
            if rule_on("PUR-001") and len(sep_counts.get(c.no_sep, [])) > 1:
                _add_finding(
                    findings, facility_id, eff_p, "purifikasi", rule_sev("PUR-001", "kritis"),
                    "PUR-001",
                    f"Nomor SEP ganda terdeteksi ({c.no_sep})",
                    f"Terdapat {len(sep_counts[c.no_sep])} baris klaim menggunakan No. SEP {c.no_sep}.",
                    active_rules["PUR-001"].saran_perbaikan,
                    claim=c, visit=v,
                )

            if rule_on("PUR-002"):
                noka = (c.no_kartu or "").strip()
                if (noka and (not noka.isdigit() or len(noka) != 13)) or len(c.no_sep or "") < 12:
                    _add_finding(
                        findings, facility_id, eff_p, "purifikasi", rule_sev("PUR-002", "sedang"),
                        "PUR-002",
                        "Format No. Kartu BPJS / No. SEP tidak valid",
                        f"No. Kartu '{noka or '-'}' (harus 13 digit) atau No. SEP '{c.no_sep}' tidak memenuhi standar panjang.",
                        active_rules["PUR-002"].saran_perbaikan,
                        claim=c, visit=v,
                    )

            if rule_on("PUR-003"):
                missing_fields = []
                if not diag_u:
                    missing_fields.append("ICD-10 Utama")
                if not c.kode_inacbg:
                    missing_fields.append("Kode INA-CBG")
                if not c.dpjp:
                    missing_fields.append("DPJP")
                if c.tarif_inacbg <= 0:
                    missing_fields.append("Tarif INA-CBG <= 0")
                if c.los_hari < 0:
                    missing_fields.append("Tanggal pulang < tanggal masuk")
                if missing_fields:
                    _add_finding(
                        findings, facility_id, eff_p, "purifikasi", rule_sev("PUR-003", "kritis"),
                        "PUR-003",
                        "Data klaim tidak lengkap / tanggal pelayanan tidak valid",
                        f"Klaim {c.no_sep} memiliki masalah purifikasi: {', '.join(missing_fields)}.",
                        active_rules["PUR-003"].saran_perbaikan,
                        claim=c, visit=v,
                    )

        # 4. INDIKASI PENDING
        if "indikasi-pending" in allowed_cats:
            if rule_on("PND-001") and v and v.diagnosa_awal and diag_u and _icd_prefix(v.diagnosa_awal) != _icd_prefix(diag_u):
                _add_finding(
                    findings, facility_id, eff_p, "indikasi-pending", rule_sev("PND-001", "tinggi"),
                    "PND-001",
                    f"Ketidakcocokan diagnosis V-Claim ({v.diagnosa_awal}) vs E-Klaim ({diag_u})",
                    f"Pada SEP {c.no_sep}, diagnosa awal V-Claim adalah {v.diagnosa_awal} sedangkan diagnosis utama E-Klaim adalah {diag_u}.",
                    active_rules["PND-001"].saran_perbaikan,
                    claim=c, visit=v,
                )

            if rule_on("PND-002") and not v:
                _add_finding(
                    findings, facility_id, eff_p, "indikasi-pending", rule_sev("PND-002", "tinggi"),
                    "PND-002",
                    "Data SEP E-Klaim tidak ditemukan di data V-Claim",
                    f"No. SEP {c.no_sep} ({c.nama_pasien}) ada di impor E-Klaim tetapi belum ditemukan pada data kunjungan V-Claim.",
                    active_rules["PND-002"].saran_perbaikan,
                    claim=c,
                )

            if rule_on("PND-003"):
                if (mr and mr.status != "Lengkap") or (dm and dm.status_kesesuaian == "Tidak Sesuai"):
                    reasons = []
                    if mr and mr.status != "Lengkap":
                        reasons.append(f"RM {mr.status} (kurang: {', '.join(mr.komponen_kurang or [])})")
                    if dm and dm.status_kesesuaian == "Tidak Sesuai":
                        reasons.append(f"{len(dm.discrepancies or [])} ketidaksesuaian dokumen")
                    _add_finding(
                        findings, facility_id, eff_p, "indikasi-pending", rule_sev("PND-003", "kritis"),
                        "PND-003",
                        "Risiko tinggi pending akibat rekam medis / dokumen tidak sinkron",
                        f"SEP {c.no_sep}: {'; '.join(reasons)}.",
                        active_rules["PND-003"].saran_perbaikan,
                        claim=c, visit=v,
                    )

            if rule_on("PND-006") and _is_dpjp_kfr(c, v, mr):
                therapy_procs = [p for p in procs if not p.startswith("89.0")]
                if not therapy_procs:
                    consult_only = [p for p in procs if p.startswith("89.0")]
                    ket_proc = (
                        f"hanya terkoding tindakan konsultasi ({', '.join(consult_only)})"
                        if consult_only
                        else "tidak ada tindakan terapi ICD-9 terkoding"
                    )
                    _add_finding(
                        findings,
                        facility_id,
                        eff_p,
                        "indikasi-pending",
                        rule_sev("PND-006", "tinggi"),
                        "PND-006",
                        "DPJP KFR tanpa tindakan terapi terkoding",
                        f"Klaim {c.no_sep} dengan DPJP KFR ({c.dpjp or '-'}) {ket_proc}.",
                        active_rules["PND-006"].saran_perbaikan,
                        claim=c,
                        visit=v,
                        metadata={"dpjp": c.dpjp, "icd9_prosedur": procs},
                    )

        # 5. UNDERKLAIM
        if "underklaim" in allowed_cats:
            icd10_refs = get_cached_icd_refs(db, facility_id, "ICD10")
            icd9_refs = get_cached_icd_refs(db, facility_id, "ICD9")
            koding_cache = (
                build_koding_entry(mr, icd10_refs=icd10_refs, icd9_refs=icd9_refs)
                if mr
                else None
            )
            if rule_on("UK-001") and c.tarif_inacbg > 0 and c.tarif_rs > c.tarif_inacbg * 1.35 and c.severity_level in {"I", "II"}:
                selisih = c.tarif_rs - c.tarif_inacbg
                _add_finding(
                    findings, facility_id, eff_p, "underklaim", rule_sev("UK-001", "sedang"),
                    "UK-001",
                    f"Tarif RS melebihi Tarif INA-CBG sebesar Rp {selisih:,.0f}",
                    f"Klaim {c.no_sep} (Severity {c.severity_level}) memiliki Tarif RS Rp {c.tarif_rs:,.0f} vs INA-CBG Rp {c.tarif_inacbg:,.0f}.",
                    active_rules["UK-001"].saran_perbaikan,
                    claim=c, visit=v, metadata={"selisih": selisih},
                )

            if rule_on("UK-002") and (mr or dm):
                eklaim_icd10_all = [x for x in [diag_u] + sek if x]
                eklaim_icd10_prefixes = {_icd_prefix(x) for x in eklaim_icd10_all}
                eklaim_icd9_set = set(procs)

                rm_diag_texts: List[str] = []
                rm_icd10_candidates: List[str] = []
                missing_tindakan_labels: List[str] = []
                missing_icd9_codes: List[str] = []
                seen_tind_labels = set()

                if mr:
                    koding = koding_cache or {}
                    for dr in koding.get("diagnosa_rows", []):
                        d_txt = (dr.get("diagnosa") or "").strip()
                        if d_txt and d_txt not in {"-", ""}:
                            rm_diag_texts.append(d_txt)
                        for tok in (dr.get("icd10") or "").split(","):
                            tok_u = tok.strip().upper()
                            if tok_u:
                                rm_icd10_candidates.append(tok_u)

                    mr_meta = mr.extracted_metadata or {}
                    for tok in mr_meta.get("icd_codes") or []:
                        tok_u = str(tok).strip().upper()
                        if tok_u:
                            rm_icd10_candidates.append(tok_u)

                    has_tind_override = bool((mr_meta.get("koding_override") or {}).get("tindakan_rows"))
                    for tr in koding.get("tindakan_rows", []):
                        t_name = (tr.get("tindakan") or "").strip()
                        if _is_empty_tindakan(t_name) or _is_konsultasi_dokter(t_name):
                            continue
                        if has_tind_override:
                            t_codes = [
                                x.strip().upper()
                                for x in (tr.get("icd9") or "").split(",")
                                if x.strip()
                            ]
                        else:
                            t_codes = [
                                s["kode"].strip().upper()
                                for s in suggest_icd9_for_text(t_name, extra_refs=icd9_refs)
                                if s.get("kode")
                            ]
                        # Abaikan kode 89.07 jika berasal dari konsultasi
                        t_codes = [tc for tc in t_codes if tc != "89.07"]
                        if t_codes:
                            unmatched = [tc for tc in t_codes if tc not in eklaim_icd9_set]
                            if unmatched:
                                label = f"{t_name} ({', '.join(unmatched)})"
                                if label not in seen_tind_labels:
                                    seen_tind_labels.add(label)
                                    missing_tindakan_labels.append(label)
                                for tc in unmatched:
                                    if tc not in missing_icd9_codes:
                                        missing_icd9_codes.append(tc)
                        elif not eklaim_icd9_set:
                            if t_name not in seen_tind_labels:
                                seen_tind_labels.add(t_name)
                                missing_tindakan_labels.append(t_name)

                    for pcode in mr_meta.get("proc_codes") or []:
                        p_up = str(pcode).strip().upper()
                        if p_up and p_up != "89.07" and p_up not in eklaim_icd9_set:
                            if p_up not in missing_icd9_codes:
                                missing_icd9_codes.append(p_up)
                            if not any(p_up in lbl for lbl in missing_tindakan_labels):
                                missing_tindakan_labels.append(p_up)

                if dm:
                    res_data = dm.resume_medis_data or {}
                    for x in res_data.get("diagnosa_sekunder_resume", []):
                        xu = str(x).strip().upper()
                        if xu:
                            rm_icd10_candidates.append(xu)
                    if not mr:
                        for x in res_data.get("tindakan_resume", []):
                            xs = str(x).strip()
                            if _is_empty_tindakan(xs) or _is_konsultasi_dokter(xs):
                                continue
                            x_up = xs.upper()
                            if x_up != "89.07" and x_up not in eklaim_icd9_set:
                                if xs not in seen_tind_labels:
                                    seen_tind_labels.add(xs)
                                    missing_tindakan_labels.append(xs)

                missing_icd10_codes: List[str] = []
                for code in dict.fromkeys(rm_icd10_candidates):
                    if code not in eklaim_icd10_all and _icd_prefix(code) not in eklaim_icd10_prefixes:
                        missing_icd10_codes.append(code)

                icd10_empty_with_rm = (len(eklaim_icd10_all) == 0) and bool(rm_diag_texts or rm_icd10_candidates)
                has_icd10_gap = icd10_empty_with_rm or bool(missing_icd10_codes)
                has_icd9_gap = bool(missing_tindakan_labels)

                if has_icd10_gap or has_icd9_gap:
                    parts = []
                    if icd10_empty_with_rm:
                        parts.append(
                            f"ICD-10 E-Klaim kosong padahal Rekam Medis mencatat diagnosis ({', '.join(rm_diag_texts[:2]) or ', '.join(missing_icd10_codes)})"
                        )
                    elif missing_icd10_codes:
                        parts.append(f"ICD-10 dari Rekam Medis belum masuk E-Klaim: {', '.join(missing_icd10_codes)}")
                    if has_icd9_gap:
                        parts.append(
                            f"Tindakan Rekam Medis belum terisi ICD-9 di E-Klaim: {', '.join(missing_tindakan_labels)}"
                        )
                    _add_finding(
                        findings,
                        facility_id,
                        eff_p,
                        "underklaim",
                        rule_sev("UK-002", "tinggi"),
                        "UK-002",
                        "Diagnosis / tindakan Rekam Medis belum terisi ICD-10 / ICD-9 di E-Klaim",
                        f"Pada SEP {c.no_sep}: {'; '.join(parts)}.",
                        active_rules["UK-002"].saran_perbaikan,
                        claim=c,
                        visit=v,
                        metadata={
                            "missing_icd10": missing_icd10_codes,
                            "missing_icd9": missing_icd9_codes,
                            "missing_tindakan": missing_tindakan_labels,
                        },
                    )

            if rule_on("UK-003"):
                cbg_code = (c.kode_inacbg or "").strip().upper()
                sp_info = SPECIAL_PROCEDURE_GROUPERS.get(cbg_code)
                if sp_info and not _has_special_procedure(c):
                    _add_finding(
                        findings,
                        facility_id,
                        eff_p,
                        "underklaim",
                        rule_sev("UK-003", "tinggi"),
                        "UK-003",
                        f"Special Procedure belum dipilih pada grouper {cbg_code} ({sp_info['special_procedure']})",
                        (
                            f"Klaim {c.no_sep} memiliki kode grouper {cbg_code} ({sp_info['group']})"
                            f"{' dengan ICD-9 ' + ', '.join(procs) if procs else ''}, "
                            f"namun Special Procedure ({sp_info['special_procedure']} / {sp_info['kode_sp']}) belum dipilih di E-Klaim."
                        ),
                        active_rules["UK-003"].saran_perbaikan,
                        claim=c,
                        visit=v,
                        metadata={
                            "kode_inacbg": cbg_code,
                            "expected_special_procedure": sp_info["special_procedure"],
                            "expected_kode_sp": sp_info["kode_sp"],
                            "icd9_prosedur": procs,
                        },
                    )

            tind_texts = _collect_claim_tindakan_texts(c, mr, koding_cache)
            nilai_klaim = max(float(c.tarif_inacbg or 0), float(c.total_tarif or 0))
            for trule in TINDAKAN_MIN_TARIF_RULES:
                kode_r = trule["kode_aturan"]
                if not rule_on(kode_r):
                    continue
                matched_text = next(
                    (t for t in tind_texts if trule["text_pattern"].search(t)),
                    None,
                )
                matched_proc = any(
                    p.startswith(trule["icd9_prefixes"]) for p in procs
                )
                if (matched_text or matched_proc) and nilai_klaim < trule["min_tarif"]:
                    selisih_min = trule["min_tarif"] - nilai_klaim
                    _add_finding(
                        findings,
                        facility_id,
                        eff_p,
                        "underklaim",
                        rule_sev(kode_r, "tinggi"),
                        kode_r,
                        f"Nilai klaim {trule['label']} di bawah batas minimal (Rp {trule['min_tarif']:,.0f})",
                        (
                            f"Klaim {c.no_sep} mencatat {trule['label']} ({matched_text or ', '.join(procs)}), "
                            f"namun nilai klaim INA-CBG hanya Rp {nilai_klaim:,.0f} "
                            f"(kurang dari Rp {trule['min_tarif']:,.0f}, selisih Rp {selisih_min:,.0f})."
                        ),
                        active_rules[kode_r].saran_perbaikan,
                        claim=c,
                        visit=v,
                        metadata={
                            "tindakan": matched_text or "",
                            "nilai_klaim": nilai_klaim,
                            "min_tarif": trule["min_tarif"],
                            "selisih": selisih_min,
                        },
                    )

    # Check V-Claim visits without E-Klaim
    if "indikasi-pending" in allowed_cats and rule_on("PND-002"):
        for v in visits:
            if v.no_sep not in claim_by_sep:
                _add_finding(
                    findings, facility_id, v.periode, "indikasi-pending", rule_sev("PND-002", "sedang"),
                    "PND-002",
                    "Kunjungan V-Claim belum memiliki klaim E-Klaim",
                    f"Kunjungan SEP {v.no_sep} ({v.nama_pasien}) tercatat di V-Claim tetapi belum ada pada impor E-Klaim.",
                    "Pastikan klaim sudah digrouping di aplikasi E-Klaim dan diimpor ke audit.",
                    visit=v,
                )

    # Cross-visit Indikasi Pending checks: PND-004 (88.78 same month) & PND-005 (ICD-10 IM > 5x visits)
    if "indikasi-pending" in allowed_cats and (rule_on("PND-004") or rule_on("PND-005")):
        scope_claim_ids = {c.id for c in claims}
        all_fac_claims = (
            claims
            if not periode
            else db.query(EklaimClaim).filter(EklaimClaim.facility_id == facility_id).all()
        )

        if rule_on("PND-004"):
            usg_by_patient_month: Dict[tuple, List[EklaimClaim]] = {}
            for fc in all_fac_claims:
                pkey = _patient_key(fc)
                mkey = _visit_month(fc)
                fc_procs = {p.strip().upper() for p in (fc.icd9_prosedur or []) if p}
                if pkey and mkey and "88.78" in fc_procs:
                    usg_by_patient_month.setdefault((pkey, mkey), []).append(fc)

            for (pkey, mkey), grp in usg_by_patient_month.items():
                if len(grp) <= 1:
                    continue
                grp_sorted = sorted(grp, key=lambda x: (x.tgl_masuk or "", x.id))
                for idx, curr_c in enumerate(grp_sorted[1:], start=2):
                    if curr_c.id not in scope_claim_ids:
                        continue
                    prev_seps = [x.no_sep for x in grp_sorted[: idx - 1]]
                    _add_finding(
                        findings,
                        facility_id,
                        curr_c.periode,
                        "indikasi-pending",
                        rule_sev("PND-004", "tinggi"),
                        "PND-004",
                        f"Penggunaan prosedur 88.78 berulang pada bulan {mkey}",
                        (
                            f"Pasien {curr_c.nama_pasien} ({pkey}) menggunakan prosedur 88.78 "
                            f"sebanyak {len(grp_sorted)} kali pada bulan {mkey} "
                            f"(kunjungan ke-{idx} pada SEP {curr_c.no_sep}; sebelumnya: {', '.join(prev_seps)})."
                        ),
                        active_rules["PND-004"].saran_perbaikan,
                        claim=curr_c,
                        visit=visit_by_sep.get(curr_c.no_sep),
                        metadata={"bulan": mkey, "count": len(grp_sorted), "prev_seps": prev_seps},
                    )

        if rule_on("PND-005"):
            im_by_patient_code: Dict[tuple, List[EklaimClaim]] = {}
            for fc in all_fac_claims:
                pkey = _patient_key(fc)
                if not pkey:
                    continue
                fc_codes = list(
                    dict.fromkeys(
                        code.strip().upper()
                        for code in [fc.icd10_utama or ""] + list(fc.icd10_sekunder or [])
                        if code and _is_icd10_im(code)
                    )
                )
                for im_code in fc_codes:
                    im_by_patient_code.setdefault((pkey, im_code), []).append(fc)

            for (pkey, im_code), grp in im_by_patient_code.items():
                if len(grp) <= 5:
                    continue
                grp_sorted = sorted(grp, key=lambda x: (x.tgl_masuk or "", x.id))
                for idx, curr_c in enumerate(grp_sorted[5:], start=6):
                    if curr_c.id not in scope_claim_ids:
                        continue
                    _add_finding(
                        findings,
                        facility_id,
                        curr_c.periode,
                        "indikasi-pending",
                        rule_sev("PND-005", "tinggi"),
                        "PND-005",
                        f"Kode ICD-10 IM {im_code} digunakan lebih dari 5x kunjungan ({len(grp_sorted)}x)",
                        (
                            f"Pasien {curr_c.nama_pasien} ({pkey}) menggunakan kode ICD-10 IM {im_code} "
                            f"sebanyak {len(grp_sorted)} kali kunjungan (kunjungan ke-{idx} pada SEP {curr_c.no_sep})."
                        ),
                        active_rules["PND-005"].saran_perbaikan,
                        claim=curr_c,
                        visit=visit_by_sep.get(curr_c.no_sep),
                        metadata={"kode_icd10_im": im_code, "visit_number": idx, "total_visits": len(grp_sorted)},
                    )

    # 6. KUNJUNGAN BERULANG
    if "kunjungan-berulang" in allowed_cats:
        by_patient: Dict[str, List[EklaimClaim]] = {}
        for c in claims:
            key = (c.no_kartu or c.no_rm or c.nama_pasien).strip()
            if key:
                by_patient.setdefault(key, []).append(c)

        for key, plist in by_patient.items():
            if len(plist) < 2:
                continue
            plist_sorted = sorted(plist, key=lambda x: x.tgl_masuk or "")
            for i in range(1, len(plist_sorted)):
                prev_c = plist_sorted[i - 1]
                curr_c = plist_sorted[i]
                d1 = _parse_dt(prev_c.tgl_pulang or prev_c.tgl_masuk)
                d2 = _parse_dt(curr_c.tgl_masuk)
                if not d1 or not d2:
                    continue
                gap_days = (d2 - d1).days
                if prev_c.jenis_rawat == "RI" and curr_c.jenis_rawat == "RI" and 0 <= gap_days <= 30 and rule_on("KB-001"):
                    _add_finding(
                        findings, facility_id, curr_c.periode, "kunjungan-berulang", rule_sev("KB-001", "tinggi"),
                        "KB-001",
                        f"Readmisi Rawat Inap dalam {gap_days} hari (Pasien {curr_c.nama_pasien})",
                        f"Pasien {curr_c.nama_pasien} ({key}) dirawat inap kembali pada SEP {curr_c.no_sep} ({curr_c.tgl_masuk}) hanya {gap_days} hari setelah pulang dari SEP {prev_c.no_sep}.",
                        active_rules["KB-001"].saran_perbaikan,
                        claim=curr_c, metadata={"prev_sep": prev_c.no_sep, "gap_days": gap_days},
                    )
                elif prev_c.jenis_rawat == "RJ" and curr_c.jenis_rawat == "RJ" and 0 <= gap_days <= 7 and rule_on("KB-002"):
                    v_prev = visit_by_sep.get(prev_c.no_sep)
                    v_curr = visit_by_sep.get(curr_c.no_sep)
                    same_poli = v_prev and v_curr and v_prev.poli_tujuan and v_prev.poli_tujuan == v_curr.poli_tujuan
                    if same_poli or _icd_prefix(prev_c.icd10_utama) == _icd_prefix(curr_c.icd10_utama):
                        _add_finding(
                            findings, facility_id, curr_c.periode, "kunjungan-berulang", rule_sev("KB-002", "sedang"),
                            "KB-002",
                            f"Kunjungan berulang Rawat Jalan dalam {gap_days} hari",
                            f"Pasien {curr_c.nama_pasien} berkunjung ulang ({curr_c.no_sep}) {gap_days} hari setelah {prev_c.no_sep} dengan diagnosis/poli serupa.",
                            active_rules["KB-002"].saran_perbaikan,
                            claim=curr_c, visit=v_curr, metadata={"prev_sep": prev_c.no_sep, "gap_days": gap_days},
                        )

    # Evaluate custom admin-defined validation rules per category (rules with kondisi_json criteria)
    builtin_codes = {r["kode_aturan"] for r in DEFAULT_RULES}
    custom_rules = [r for code, r in active_rules.items() if code not in builtin_codes and r.kategori in allowed_cats]

    def _claim_age(claim_obj: EklaimClaim, unit: str) -> Optional[int]:
        if unit == "hari":
            if (claim_obj.umur_hari or 0) > 0:
                return claim_obj.umur_hari
            if (claim_obj.umur_tahun or 0) > 0:
                return claim_obj.umur_tahun * 365
            d1 = _parse_dt(claim_obj.tgl_lahir)
            d2 = _parse_dt(claim_obj.tgl_masuk)
            if d1 and d2:
                return max(0, (d2 - d1).days)
            return None
        if (claim_obj.umur_tahun or 0) > 0:
            return claim_obj.umur_tahun
        d1 = _parse_dt(claim_obj.tgl_lahir)
        d2 = _parse_dt(claim_obj.tgl_masuk)
        if d1 and d2:
            return max(0, (d2 - d1).days // 365)
        return None

    def _billing_sum(claim_obj: EklaimClaim) -> float:
        return sum(
            float(getattr(claim_obj, fld, 0) or 0)
            for fld in [
                "prosedur_non_bedah", "prosedur_bedah", "konsultasi", "tenaga_ahli",
                "keperawatan", "penunjang", "radiologi", "laboratorium",
                "pelayanan_darah", "rehabilitasi", "kamar_akomodasi", "rawat_intensif",
                "obat", "alkes", "bmhp", "sewa_alat", "obat_kronis", "obat_kemo",
            ]
        )

    for rule in custom_rules:
        cond = rule.kondisi_json or {}
        if not isinstance(cond, dict):
            cond = {}

        effective_date = (rule.tanggal_berlaku or "").strip()
        reg_ref = (rule.referensi_regulasi or "").strip()

        target_icd = str(cond.get("icd10_prefix", "")).strip().upper()
        target_sek = str(cond.get("icd10_sekunder_prefix", "")).strip().upper()
        target_proc = str(cond.get("icd9_code", "")).strip().upper()
        target_rawat = str(cond.get("jenis_rawat", "")).strip().upper()
        target_gender = str(cond.get("jenis_kelamin", "")).strip().upper()
        logic_op = str(cond.get("logic_operator", "")).strip()
        age_unit = str(cond.get("age_unit", "tahun")).strip().lower()
        age_mode = str(cond.get("age_mode", "wajib_dalam_rentang")).strip()
        min_age = cond.get("min_age")
        max_age = cond.get("max_age")
        special_cmg = str(cond.get("special_cmg", "")).strip().upper()

        # BA Kesepakatan specific
        min_los = cond.get("min_los")
        max_los = cond.get("max_los")
        min_icu_days = cond.get("min_icu_days")
        jenis_ruang_intensif = str(cond.get("jenis_ruang_intensif", "")).strip().upper()
        min_vent_hours = cond.get("min_vent_hours")
        cara_pulang_filter = str(cond.get("cara_pulang", "")).strip()
        keyword = str(cond.get("keyword", "")).strip().lower()

        # Purifikasi specific
        exact_sep_len = cond.get("exact_sep_len")
        validate_sep_prefix = bool(cond.get("validate_sep_prefix"))
        check_hak_kelas_mismatch = bool(cond.get("check_hak_kelas_mismatch"))
        check_billing_completeness = bool(cond.get("check_billing_completeness"))
        check_nokartu_nik = bool(cond.get("check_nokartu_nik"))
        check_missing_dpjp = bool(cond.get("check_missing_dpjp"))
        check_zero_tarif = bool(cond.get("check_zero_tarif"))

        # Indikasi Pending specific
        require_vclaim = bool(cond.get("require_vclaim"))
        require_pdf_complete = bool(cond.get("require_pdf_complete"))
        check_diag_mismatch = bool(cond.get("check_diag_mismatch"))
        check_date_mismatch = bool(cond.get("check_date_mismatch"))
        check_dpjp_signature = bool(cond.get("check_dpjp_signature"))
        check_kll_kak = bool(cond.get("check_kll_kak"))
        required_rm_docs = cond.get("required_rm_docs") or []

        # Kunjungan Berulang specific
        readmission_days = cond.get("readmission_days")
        diag_match_criteria = str(cond.get("diag_match_criteria", "same_chapter")).strip()
        same_poli_only = bool(cond.get("same_poli_only"))
        exclude_serial_codes = [str(x).strip().upper() for x in (cond.get("exclude_serial_codes") or []) if str(x).strip()]

        # Underklaim specific
        min_tarif_ratio = float(cond.get("min_tarif_ratio") or 0)
        min_tarif_rs = float(cond.get("min_tarif_rs") or 0)
        target_sev = str(cond.get("severity_level", "")).strip().upper()
        require_empty_secondary = bool(cond.get("require_empty_secondary"))
        check_missing_special_cmg = bool(cond.get("check_missing_special_cmg"))
        kelas_rawat_filter = str(cond.get("kelas_rawat_filter", "")).strip()

        has_any_cond = any([
            target_icd, target_sek, target_proc, target_rawat, target_gender,
            logic_op, min_age is not None, max_age is not None, special_cmg,
            min_los is not None, max_los is not None, min_icu_days is not None,
            jenis_ruang_intensif, min_vent_hours is not None, cara_pulang_filter, keyword,
            exact_sep_len is not None, validate_sep_prefix, check_hak_kelas_mismatch,
            check_billing_completeness, check_nokartu_nik, check_missing_dpjp, check_zero_tarif,
            require_vclaim, require_pdf_complete, check_diag_mismatch, check_date_mismatch,
            check_dpjp_signature, check_kll_kak, bool(required_rm_docs),
            readmission_days is not None, min_tarif_ratio > 0, min_tarif_rs > 0,
            target_sev, require_empty_secondary, check_missing_special_cmg, kelas_rawat_filter,
        ])
        if not has_any_cond:
            continue

        # Special handling for kunjungan-berulang custom rule
        if rule.kategori == "kunjungan-berulang" and readmission_days is not None:
            max_gap = int(readmission_days)
            by_pat: Dict[str, List[EklaimClaim]] = {}
            for c in claims:
                if effective_date and c.tgl_masuk and c.tgl_masuk < effective_date:
                    continue
                if target_rawat and (c.jenis_rawat or "").upper() != target_rawat:
                    continue
                all_pat_codes = [c.icd10_utama or ""] + list(c.icd10_sekunder or []) + list(c.icd9_prosedur or [])
                if exclude_serial_codes and any(
                    any(cd.upper().startswith(ex) for ex in exclude_serial_codes)
                    for cd in all_pat_codes if cd
                ):
                    continue
                k = (c.no_kartu or c.no_rm or c.nama_pasien).strip()
                if k:
                    by_pat.setdefault(k, []).append(c)

            for plist in by_pat.values():
                if len(plist) < 2:
                    continue
                plist_sorted = sorted(plist, key=lambda x: x.tgl_masuk or "")
                for i in range(1, len(plist_sorted)):
                    prev_c, curr_c = plist_sorted[i - 1], plist_sorted[i]
                    d1 = _parse_dt(prev_c.tgl_pulang or prev_c.tgl_masuk)
                    d2 = _parse_dt(curr_c.tgl_masuk)
                    if not d1 or not d2:
                        continue
                    gap = (d2 - d1).days
                    if not (0 <= gap <= max_gap):
                        continue
                    if diag_match_criteria == "same_diag" and (prev_c.icd10_utama or "").upper() != (curr_c.icd10_utama or "").upper():
                        continue
                    if diag_match_criteria == "same_chapter" and _icd_prefix(prev_c.icd10_utama) != _icd_prefix(curr_c.icd10_utama):
                        continue
                    v_prev = visit_by_sep.get(prev_c.no_sep)
                    v_curr = visit_by_sep.get(curr_c.no_sep)
                    if same_poli_only:
                        if not (v_prev and v_curr and v_prev.poli_tujuan and v_prev.poli_tujuan == v_curr.poli_tujuan):
                            continue
                    _add_finding(
                        findings, facility_id, curr_c.periode, rule.kategori,
                        rule.tingkat_keparahan or "tinggi", rule.kode_aturan, rule.nama_aturan,
                        f"SEP {curr_c.no_sep} ({curr_c.nama_pasien}) kembali dalam {gap} hari (batas <= {max_gap} hari): {rule.deskripsi}",
                        rule.saran_perbaikan or "Evaluasi klaim kunjungan berulang.",
                        claim=curr_c, visit=v_curr,
                        metadata={"custom_rule": True, "gap_days": gap, "referensi_regulasi": reg_ref, "kondisi": cond},
                    )
            continue

        for c in claims:
            if effective_date and c.tgl_masuk and c.tgl_masuk < effective_date:
                continue
            v = visit_by_sep.get(c.no_sep)
            mr = mr_checks.get(c.no_sep)
            diag_u_c = (c.icd10_utama or "").upper()
            sek_c = [s.upper() for s in (c.icd10_sekunder or [])]
            proc_c = [p.upper() for p in (c.icd9_prosedur or [])]

            if target_rawat and (c.jenis_rawat or "").upper() != target_rawat:
                continue
            if target_gender and (c.jenis_kelamin or "").upper() != target_gender:
                continue

            # Category-specific matching
            if rule.kategori == "kaidah-koding":
                if logic_op == "wajib_bersama":
                    if target_icd and not diag_u_c.startswith(target_icd):
                        continue
                    has_sek = (not target_sek) or any(s.startswith(target_sek) for s in sek_c)
                    has_proc = (not target_proc) or (target_proc in proc_c)
                    if has_sek and has_proc:
                        continue  # Both present -> valid, do not flag
                elif logic_op == "dilarang_bersamaan":
                    has_u = (not target_icd) or diag_u_c.startswith(target_icd)
                    has_sek = (not target_sek) or any(s.startswith(target_sek) for s in sek_c)
                    has_proc = (not target_proc) or (target_proc in proc_c)
                    if not (has_u and has_sek and has_proc):
                        continue
                elif logic_op == "wajib_digabung":
                    if not (target_icd and diag_u_c.startswith(target_icd) and target_sek and any(s.startswith(target_sek) for s in sek_c)):
                        continue
                else:
                    if target_icd and not diag_u_c.startswith(target_icd):
                        continue
                    if target_sek and not any(s.startswith(target_sek) for s in sek_c):
                        continue
                    if target_proc and target_proc not in proc_c:
                        continue

                if min_age is not None or max_age is not None:
                    c_age = _claim_age(c, age_unit)
                    if c_age is None:
                        continue
                    in_range = True
                    if min_age is not None and c_age < int(min_age):
                        in_range = False
                    if max_age is not None and c_age > int(max_age):
                        in_range = False
                    if age_mode == "wajib_dalam_rentang" and in_range:
                        continue  # Age is valid -> skip
                    if age_mode == "target_dalam_rentang" and not in_range:
                        continue

                if special_cmg:
                    cmg_val = {"SD": c.sd, "SP": c.sp, "SR": c.sr, "SI": c.si}.get(special_cmg, "")
                    if not (cmg_val and cmg_val not in {"-", "NONE"}):
                        continue

            elif rule.kategori == "ba-kesepakatan":
                if target_icd and not diag_u_c.startswith(target_icd):
                    continue
                if target_proc and target_proc not in proc_c:
                    continue
                if max_los is not None and (c.los_hari or 0) > int(max_los):
                    continue
                if min_los is not None and (c.los_hari or 0) < int(min_los):
                    continue
                if min_icu_days is not None and (c.icu_hari or 0) < int(min_icu_days):
                    continue
                if jenis_ruang_intensif and (c.icu_hari or 0) <= 0 and (c.icu_indikator or 0) <= 0:
                    continue
                if min_vent_hours is not None and (c.ventilator_jam or 0) < int(min_vent_hours):
                    continue
                if cara_pulang_filter:
                    cp = (c.cara_pulang or "").lower()
                    if cara_pulang_filter == "NOT_MENINGGAL_DIRUJUK":
                        if "meninggal" in cp or "rujuk" in cp:
                            continue
                    elif cara_pulang_filter.lower() not in cp:
                        continue
                if keyword:
                    haystack = f"{c.deskripsi_inacbg or ''} {c.diaglist_raw or ''} {c.proclist_raw or ''}".lower()
                    if keyword not in haystack:
                        continue

            elif rule.kategori == "purifikasi":
                pur_issues = []
                sep_str = (c.no_sep or "").strip()
                if exact_sep_len is not None and len(sep_str) != int(exact_sep_len):
                    pur_issues.append(f"Panjang No. SEP {len(sep_str)} karakter (wajib eksak {int(exact_sep_len)})")
                if validate_sep_prefix and c.kode_rs and not sep_str.startswith(c.kode_rs[:4]):
                    pur_issues.append(f"Prefix SEP {sep_str[:4]} tidak cocok dengan Kode RS {c.kode_rs}")
                if check_hak_kelas_mismatch and v and v.kelas_rawat and c.kelas_rawat and str(v.kelas_rawat).strip() != str(c.kelas_rawat).strip():
                    pur_issues.append(f"Kelas rawat V-Claim ({v.kelas_rawat}) berbeda dengan E-Klaim ({c.kelas_rawat})")
                if check_billing_completeness and (c.tarif_rs or 0) > 0 and _billing_sum(c) <= 0:
                    pur_issues.append("Total Tarif RS > 0 tetapi seluruh komponen rincian billing kosong")
                if check_nokartu_nik:
                    noka = (c.no_kartu or "").strip()
                    if not (len(noka) == 13 and noka.isdigit()):
                        pur_issues.append(f"No. Kartu BPJS tidak valid 13 digit ({noka or '-'})")
                if check_missing_dpjp and not (c.dpjp or "").strip():
                    pur_issues.append("Nama DPJP kosong")
                if check_zero_tarif and ((c.tarif_inacbg or 0) <= 0 or (c.tarif_rs or 0) <= 0):
                    pur_issues.append("Tarif INA-CBG / Tarif RS bernilai 0")
                if not pur_issues:
                    continue

            elif rule.kategori == "indikasi-pending":
                if target_icd and not diag_u_c.startswith(target_icd):
                    continue
                pnd_issues = []
                if require_vclaim and v is None:
                    pnd_issues.append("Belum ada data padanan di V-Claim")
                if require_pdf_complete and (mr is None or mr.status != "Lengkap"):
                    pnd_issues.append("PDF Rekam Medis belum lengkap / belum diunggah")
                if check_diag_mismatch and v and v.diagnosa_awal and _icd_prefix(v.diagnosa_awal) != _icd_prefix(c.icd10_utama):
                    pnd_issues.append(f"Diagnosa V-Claim ({v.diagnosa_awal}) != E-Klaim ({c.icd10_utama})")
                if check_date_mismatch and v and ((v.tgl_sep and c.tgl_masuk and v.tgl_sep != c.tgl_masuk) or (v.tgl_pulang and c.tgl_pulang and v.tgl_pulang != c.tgl_pulang)):
                    pnd_issues.append(f"Tanggal V-Claim ({v.tgl_sep} s/d {v.tgl_pulang}) != E-Klaim ({c.tgl_masuk} s/d {c.tgl_pulang})")
                if check_dpjp_signature:
                    pm_doc = ((mr.extracted_metadata or {}).get("pengkajian_medis") or {}) if mr else {}
                    if not mr or not (pm_doc.get("dokter_pengkajian") or (mr.extracted_metadata or {}).get("dokter_pdf")):
                        pnd_issues.append("TTE / Pengesahan DPJP pada PDF Rekam Medis belum terdeteksi")
                if check_kll_kak:
                    all_icd = " ".join([diag_u_c] + sek_c)
                    is_trauma = bool(re.search(r"\b[STVWXY][0-9]{2}", all_icd)) or any(k in (c.deskripsi_inacbg or "").lower() for k in ["kecelakaan", "trauma", "fraktur"])
                    if is_trauma and (not mr or "jasa raharja" not in (mr.extracted_text_preview or "").lower()):
                        pnd_issues.append("Kasus trauma/KLL/KAK tanpa keterangan penjamin pertama / laporan polisi")
                if required_rm_docs:
                    sheets = (mr.sheet_checks or {}) if mr else {}
                    for req_doc in required_rm_docs:
                        if req_doc == "laporan_operasi" and proc_c and not sheets.get("tindakan"):
                            pnd_issues.append("Tindakan/bedah ada di E-Klaim namun Laporan Tindakan/Operasi PDF kosong")
                        elif req_doc in {"pengkajian", "penunjang", "rincian_biaya", "konsultasi"} and not sheets.get(req_doc):
                            pnd_issues.append(f"Dokumen wajib PDF '{req_doc}' belum ditemukan")
                if not pnd_issues:
                    continue

            elif rule.kategori == "underklaim":
                if target_icd and not diag_u_c.startswith(target_icd):
                    continue
                if target_sev and (c.severity_level or "").upper() != target_sev:
                    continue
                if kelas_rawat_filter and str(c.kelas_rawat or "").strip() != kelas_rawat_filter:
                    continue
                if min_los is not None and (c.los_hari or 0) < int(min_los):
                    continue
                if min_tarif_rs > 0 and (c.tarif_rs or 0) < min_tarif_rs:
                    continue
                if min_tarif_ratio > 0:
                    if not c.tarif_inacbg or (c.tarif_rs or 0) < c.tarif_inacbg * min_tarif_ratio:
                        continue
                if require_empty_secondary and len(sek_c) > 0:
                    continue
                if check_missing_special_cmg:
                    has_topup_indication = (
                        (c.obat_kemo or 0) > 0
                        or (c.obat_kronis or 0) > 0
                        or (c.alkes or 0) > 0
                        or any(p.startswith(("99.25", "81.5")) for p in proc_c)
                    )
                    has_cmg_filled = any(v_cmg and v_cmg not in {"-", "NONE"} for v_cmg in [c.sp, c.sr, c.si, c.sd])
                    if not (has_topup_indication and not has_cmg_filled):
                        continue

            _add_finding(
                findings,
                facility_id,
                c.periode,
                rule.kategori,
                rule.tingkat_keparahan or "tinggi",
                rule.kode_aturan,
                rule.nama_aturan,
                f"SEP {c.no_sep} ({c.nama_pasien}): {rule.deskripsi}",
                rule.saran_perbaikan or "Tinjau dan sesuaikan berkas klaim sesuai aturan validasi rumah sakit.",
                claim=c,
                visit=v,
                metadata={
                    "custom_rule": True,
                    "referensi_regulasi": reg_ref,
                    "tanggal_berlaku": effective_date,
                    "kondisi": cond,
                },
            )

    if findings:
        db.add_all(findings)
        db.commit()

    summary: Dict[str, int] = {}
    for f in findings:
        summary[f.kategori] = summary.get(f.kategori, 0) + 1

    return {
        "total_findings": len(findings),
        "by_category": summary,
        "claims_checked": len(claims),
        "visits_checked": len(visits),
    }
