import calendar
import re
from datetime import date, datetime
from typing import Any, Dict, List, Optional, Tuple
from sqlalchemy.orm import Session

from app.models import (
    DocumentMatch,
    EklaimClaim,
    LaporanTindakan,
    MedicalRecordCheck,
    ValidationResult,
    ValidationRule,
    VclaimDeathRecord,
    VclaimVisit,
)
from app.services.coding_helper import (
    build_koding_entry,
    classify_excluded_tindakan,
    is_konsultasi_dokter_text,
    suggest_icd9_for_text,
)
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
        "kategori": "kaidah-koding",
        "kode_aturan": "KK-005",
        "nama_aturan": "Kode Gabungan (Combination Code) & Eksklusi ICD-10 Tidak Boleh Dipisah",
        "deskripsi": "Diagnosis yang sudah terwakili oleh kode gabungan atau saling mengecualikan (Apendisitis perforasi K35.2 + K63.1, Batu saluran kemih N20-N23 + ISK N39.0, Hidronefrosis + Batu/Stricture/Pyonephrosis, Periodic paralysis G72.3 + Myopathy G72.9, Cholelithiasis K80 + K83.0/K83.1) tidak boleh dikode terpisah.",
        "tingkat_keparahan": "tinggi",
        "saran_perbaikan": "Gunakan kode gabungan tunggal sesuai ICD-10 Tahun 2010 dan BA Kesepakatan 2023 (mis. K35.2, N13.2, N13.1, N13.6, G72.3, K80.3/K80.4) serta hapus kode sekunder yang sudah tercakup.",
    },
    {
        "kategori": "kaidah-koding",
        "kode_aturan": "KK-006",
        "nama_aturan": "Pengkodean DM (E10-E14) dengan Penyakit Jantung Iskemik (I20-I25) atau .8 Tanpa Pendukung",
        "deskripsi": "Berdasarkan BA Kesepakatan 2023 & Edisi 2 No. 1, jika Penyakit Jantung Iskemik merupakan komplikasi DM maka dikode E11.6 tanpa I20-I25 terpisah; jika tidak berhubungan dikode I20-I25 dan E11.9. Kode .8 (komplikasi tidak spesifik) tanpa pendukung komplikasi dikoreksi ke .9.",
        "tingkat_keparahan": "tinggi",
        "saran_perbaikan": "Pastikan hubungan klinis IHD terhadap DM pada resume medis: gunakan E11.6 saja bila komplikasi DM, atau I20-I25 + E11.9 bila tidak berhubungan; ubah .8 tanpa bukti komplikasi menjadi .9.",
    },
    {
        "kategori": "kaidah-koding",
        "kode_aturan": "KK-007",
        "nama_aturan": "Kode P03.4 (Bayi Terdampak Sectio Caesarea) Menjadi Diagnosis Utama",
        "deskripsi": "Sesuai BA Kesepakatan Edisi 2 Tahun 2023 No. 2, kode P03.4 tidak boleh menjadi diagnosis utama apabila terdapat kondisi sakit lain pada bayi.",
        "tingkat_keparahan": "tinggi",
        "saran_perbaikan": "Pindahkan kondisi sakit utama bayi menjadi diagnosis utama dan letakkan P03.4 sebagai diagnosis sekunder.",
    },
    {
        "kategori": "kaidah-koding",
        "kode_aturan": "KK-008",
        "nama_aturan": "Nonunion / Malunion Fraktur (M84.0) Dikode Bersamaan Fraktur Akut (Bab XIX)",
        "deskripsi": "Sesuai BA Kesepakatan 2023 No. 28, kode nonunion/malunion fracture (M84.0-) mengecualikan kode fraktur Bab XIX (S/T) pada episode perawatan malunion/nonunion.",
        "tingkat_keparahan": "tinggi",
        "saran_perbaikan": "Jika episode perawatan ditujukan untuk nonunion/malunion fraktur, cukup gunakan kode M84.0- tanpa mengode ulang kode fraktur S/T.",
    },
    {
        "kategori": "kaidah-koding",
        "kode_aturan": "KK-009",
        "nama_aturan": "Kaidah Koding Obstetri & Persalinan BA Kesepakatan (O75.7, O90.4, O75.1, O14.1)",
        "deskripsi": "Cek kesesuaian kode obstetri: persalinan normal pasca SC menggunakan O75.7 (bukan O34.2), gagal ginjal akut pasca persalinan O90.4 (bukan N17), syok persalinan/nifas O75.1 (bukan R57), dan impending eklamsia O14.1 (bukan O15.1).",
        "tingkat_keparahan": "tinggi",
        "saran_perbaikan": "Sesuaikan kode diagnosis obstetri ke kode spesifik Bab XV (O75.7, O90.4, O75.1, atau O14.1) sesuai kondisi klinis persalinan/nifas.",
    },
    {
        "kategori": "kaidah-koding",
        "kode_aturan": "KK-010",
        "nama_aturan": "Koding Neonatal: Respiratory Distress (P22.0) vs BBLR (P07.1) & Asfiksia Berat (P21.0)",
        "deskripsi": "Sesuai BA Kesepakatan 2023 No. 26 & 34: bila BBLR (P07.1) dan P22.0 hadir sejak masuk, pilih diagnosis utama berdasarkan sumber daya terbesar (ventilator/CPAP); kode P21.0 wajib didukung Apgar 0-3 (bila 4-7 gunakan P21.1).",
        "tingkat_keparahan": "sedang",
        "saran_perbaikan": "Evaluasi apakah P22.0 sudah muncul sejak masuk untuk dijadikan DU (bila memakai ventilator/CPAP) dan verifikasi skor Apgar pada resume neonatus.",
    },
    {
        "kategori": "kaidah-koding",
        "kode_aturan": "KK-011",
        "nama_aturan": "Kunjungan Kontrol Rawat Jalan (RJTL) Tanpa Kode Kontrol Z (atau Bayi < 7 Hari P96.8)",
        "deskripsi": "Sesuai BA Kesepakatan 2023 No. 24 & PMK 26/2021, pasien kontrol ulang di RJTL dengan diagnosis sama menggunakan kode Z (mis. Z09.8) sebagai diagnosis utama dan penyakitnya sebagai sekunder; bayi < 7 hari kontrol menggunakan P96.8.",
        "tingkat_keparahan": "sedang",
        "saran_perbaikan": "Tetapkan kode Z kontrol (mis. Z09.8) atau P96.8 (bayi usia < 7 hari) sebagai diagnosis utama pada kunjungan kontrol rawat jalan.",
    },
    {
        "kategori": "kaidah-koding",
        "kode_aturan": "KK-012",
        "nama_aturan": "Kode Amputasi Jari Tidak Spesifik (84.91)",
        "deskripsi": "Sesuai BA Kesepakatan Edisi 2 Tahun 2023 No. 4, tindakan amputasi jari tangan/kaki wajib memakai kode spesifik lokasi dan tidak boleh menggunakan 84.91 (Amputation, NOS).",
        "tingkat_keparahan": "tinggi",
        "saran_perbaikan": "Ubah kode 84.91 ke kode spesifik lokasi: 84.01 (jari tangan selain ibu jari), 84.02 (ibu jari tangan), atau 84.11 (jari kaki).",
    },
    {
        "kategori": "kaidah-koding",
        "kode_aturan": "KK-013",
        "nama_aturan": "Ketidaksesuaian Prosedur ICD-9-CM Menurut BA Kesepakatan 2023 & Edisi 2",
        "deskripsi": "Mendeteksi kode ICD-9-CM yang sering keliru menurut BA Kesepakatan (mis. 95.11 vs 16.21, 38.60 vs 86.3/86.4/38.94, 75.92 vs 75.69, 54.63/86.6x vs 86.59, 79.4 vs 79.0, 79.1x pada clubfoot, 76.39 vs 22.6, 92.01 vs 90.59, 81.12 vs 87.12, 56.2 vs 56.0, 73.1 vs 73.4, 39.52 vs 39.42, 76.6 vs 24.4, 66.51 vs 66.39).",
        "tingkat_keparahan": "tinggi",
        "saran_perbaikan": "Cocokkan kode prosedur ICD-9-CM dengan laporan operasi/tindakan sesuai acuan BA Kesepakatan Kemenkes-BPJS Tahun 2023.",
    },
    {
        "kategori": "kaidah-koding",
        "kode_aturan": "KK-014",
        "nama_aturan": "Pengkodean Klinis Klaim COVID-19 Masa Endemi (BA Edisi 2 No. 12)",
        "deskripsi": "Sesuai BA Kesepakatan Edisi 2 Tahun 2023 No. 12, pengajuan klaim COVID-19 masa endemi JKN menggunakan B34.2 (konfirmasi), Z03.8 (suspek/probable), P39.8 (neonatus konfirmasi), atau P96.8 (neonatus suspek/probable).",
        "tingkat_keparahan": "tinggi",
        "saran_perbaikan": "Sesuaikan kode U07.1/U07.2 ke kode masa endemi sesuai ketentuan: B34.2, Z03.8, P39.8 (bayi baru lahir positif), atau P96.8 (bayi baru lahir suspek).",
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
        "kategori": "purifikasi",
        "kode_aturan": "PUR-004",
        "nama_aturan": "Tanggal SEP Berbeda (E-Klaim vs V-Claim)",
        "deskripsi": "Tanggal masuk (MRS) / tanggal pelayanan pada data pengajuan E-Klaim berbeda dengan Tanggal SEP penerbitan master pada data V-Claim BPJS Kesehatan.",
        "tingkat_keparahan": "tinggi",
        "saran_perbaikan": "Cocokkan tanggal masuk (MRS) dan tanggal keluar (KRS) / tanggal pelayanan di E-Klaim dengan Tanggal SEP penerbitan di V-Claim BPJS Kesehatan, serta tinjau status rujukan atau kontrol pasien sebelum pengajuan ulang.",
    },
    {
        "kategori": "purifikasi",
        "kode_aturan": "PUR-005",
        "nama_aturan": "Status Pulang Tidak Sesuai (E-Klaim / RME vs V-Claim)",
        "deskripsi": "Di sistem rumah sakit/RME atau grouper tercatat meninggal, tetapi di SEP/V-Claim atau status kepesertaan/data klaim belum selaras (atau sebaliknya, discharge status di grouper belum diubah ke status meninggal).",
        "tingkat_keparahan": "kritis",
        "saran_perbaikan": "Sinkronkan status pulang meninggal (kode 4 / Meninggal) antara E-Klaim Grouper, RME rumah sakit, dan data V-Claim / kepesertaan BPJS Kesehatan sebelum pengajuan ulang.",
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
        "deskripsi": "Data Rekam Medis (Excel ekstrak / PDF) belum lengkap/tidak terbaca atau ada ketidaksesuaian antar dokumen SEP, Rekam Medis, E-Klaim, dan PCare.",
        "tingkat_keparahan": "kritis",
        "saran_perbaikan": "Lengkapi komponen klinis Rekam Medis yang kurang (SOAP, penunjang, rincian biaya) dan sinkronkan dokumen sebelum diajukan.",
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
        "kategori": "indikasi-pending",
        "kode_aturan": "PND-007",
        "nama_aturan": "Prosedur 95.01 + 89.11 Kurang dari 3 Bulan",
        "deskripsi": "Pasien menggunakan kombinasi prosedur ICD-9-CM 95.01 dan 89.11 (Tonometri) dalam rentang waktu kurang dari 3 bulan sejak penggunaan sebelumnya.",
        "tingkat_keparahan": "tinggi",
        "saran_perbaikan": "Periksa indikasi medis pengulangan pemeriksaan 95.01 + 89.11 kurang dari 3 bulan dan lampirkan keterangan klinis pada berkas klaim.",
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
    {
        "kategori": "underklaim",
        "kode_aturan": "UK-006",
        "nama_aturan": "Potensi Naik Severity Level (CC/MCC) — Diagnosis Komorbid/Komplikasi Belum Masuk E-Klaim",
        "deskripsi": "Pada klaim Rawat Inap Severity Level I/II, hasil koding Rekam Medis (/koding) mencatat diagnosis sekunder komorbid/komplikasi bermakna (CC/MCC seperti anemia, hipokalemia, hipoalbuminemia, malnutrisi, CKD, sepsis, gagal napas, gagal jantung, DM komplikasi, pneumonia) yang belum diinput ke E-Klaim.",
        "tingkat_keparahan": "tinggi",
        "saran_perbaikan": "Verifikasi bukti klinis/penunjang diagnosis komorbid/komplikasi (CC/MCC) pada Rekam Medis, lengkapi diagnosis sekunder yang terkonfirmasi di E-Klaim, lalu lakukan re-grouping untuk mengecek kenaikan Severity Level (I -> II/III).",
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
    "KK-005": "BA Kesepakatan 2023 (No. 3, 6-8, 29-33) & Edisi 2 (No. 3)",
    "KK-006": "BA Kesepakatan 2023 (No. 1) & Edisi 2 (No. 1)",
    "KK-007": "BA Kesepakatan Edisi 2 Tahun 2023 (No. 2)",
    "KK-008": "BA Kesepakatan Tahun 2023 (No. 28)",
    "KK-009": "BA Kesepakatan Tahun 2023 (No. 2, 4, 5, 25, 27)",
    "KK-010": "BA Kesepakatan Tahun 2023 (No. 26, 34)",
    "KK-011": "BA Kesepakatan Tahun 2023 (No. 24) & PMK 26/2021",
    "KK-012": "BA Kesepakatan Edisi 2 Tahun 2023 (No. 4)",
    "KK-013": "BA Kesepakatan 2023 (No. 9-23) & Edisi 2 (No. 5-11, 13)",
    "KK-014": "BA Kesepakatan Edisi 2 Tahun 2023 (No. 12)",
    "BA-001": "BA Kesepakatan BPJS",
    "BA-002": "BA Kesepakatan BPJS",
    "BA-003": "BA Kesepakatan BPJS",
    "BA-004": "BA Kesepakatan BPJS",
    "PUR-001": "PMK 28/2014 & Juknis V-Claim",
    "PUR-002": "PMK 28/2014 & Juknis V-Claim",
    "PUR-003": "PMK 3/2023 & Juknis E-Klaim",
    "PUR-004": "PMK 28/2014 & Juknis V-Claim / E-Klaim",
    "PUR-005": "PMK 26/2021 & PMK 3/2023 (Status Pulang / Purifikasi)",
    "PND-001": "PMK 26/2021 & BA Kesepakatan",
    "PND-002": "Juknis V-Claim & E-Klaim",
    "PND-003": "PMK 24/2022 (Rekam Medis)",
    "PND-004": "BA Kesepakatan & Manual Verifikasi BPJS (88.78)",
    "PND-005": "Juknis E-Klaim / ICD-10-IM & Manual Verifikasi BPJS",
    "PND-006": "PMK 26/2021 & BA Kesepakatan KFR",
    "PND-007": "BA Kesepakatan & Manual Verifikasi BPJS (95.01 + 89.11)",
    "KB-001": "PMK 26/2021 Bab III (Episode Pelayanan)",
    "KB-002": "PMK 26/2021 Bab III",
    "UK-001": "PMK 26/2021 & PMK 3/2023",
    "UK-002": "PMK 26/2021 Bab II",
    "UK-003": "PMK 3/2023 & Juknis E-Klaim (Special CMG)",
    "UK-004": "PMK 3/2023 (Tarif INA-CBG Z-3-23-0)",
    "UK-005": "PMK 3/2023 (Tarif INA-CBG Prosedur CT/MSCT)",
    "UK-006": "PMK 26/2021 Bab II & PMK 3/2023 (Severity Level INA-CBG CC/MCC)",
}


# Curated high-impact INA-CBG secondary diagnoses (Major CC -> Severity III, CC -> Severity II).
# Ordered from most specific prefix to 3-char prefix so exact subcodes match first.
MCC_SEVERITY_PREFIXES: List[Tuple[str, str]] = [
    ("A40", "Sepsis Streptokokus"),
    ("A41", "Sepsis"),
    ("J96", "Gagal Napas (Respiratory Failure)"),
    ("R57", "Syok (Kardiogenik/Hipovolemik/Septik)"),
    ("I46", "Henti Jantung (Cardiac Arrest)"),
    ("N17", "Gagal Ginjal Akut (AKI)"),
    ("N18.4", "CKD Stadium 4"),
    ("N18.5", "CKD Stadium 5 / ESRD"),
    ("E40", "Kwashiorkor / Malnutrisi Berat"),
    ("E41", "Marasmus / Malnutrisi Berat"),
    ("E43", "Malnutrisi Energi-Protein Berat"),
    ("D65", "Koagulasi Intravaskular Diseminata (DIC)"),
    ("K72", "Gagal Hati (Hepatic Failure)"),
    ("I50", "Gagal Jantung (CHF/ADHF)"),
    ("G93.4", "Ensefalopati"),
    ("G93.5", "Kompresi Otak / Herniasi"),
    ("G93.6", "Edema Serebri"),
    ("J81", "Edema Paru Akut"),
    ("E10.0", "Koma Diabetikum (DM Tipe 1)"),
    ("E10.1", "Ketoasidosis Diabetikum (DM Tipe 1)"),
    ("E11.0", "Koma / HHS Diabetikum (DM Tipe 2)"),
    ("E11.1", "Ketoasidosis Diabetikum (DM Tipe 2)"),
    ("E14.0", "Koma Diabetikum"),
    ("E14.1", "Ketoasidosis Diabetikum"),
    ("J15", "Pneumonia Bakterial"),
    ("J18", "Pneumonia"),
    ("J69", "Pneumonia Aspirasi"),
    ("I21", "Infark Miokard Akut (STEMI/NSTEMI)"),
    ("I22", "Infark Miokard Berulang"),
    ("I61", "Stroke Perdarahan Intraserebral (ICH)"),
    ("I63", "Stroke Infark Serebri"),
    ("K92.0", "Hematemesis"),
    ("K92.1", "Melena"),
    ("K92.2", "Perdarahan Saluran Cerna"),
    ("C77", "Metastasis Kelenjar Getah Bening"),
    ("C78", "Metastasis Organ Respirasi/Digesti"),
    ("C79", "Metastasis Organ Lain"),
]

CC_SEVERITY_PREFIXES: List[Tuple[str, str]] = [
    ("D50", "Anemia Defisiensi Besi"),
    ("D51", "Anemia Defisiensi B12"),
    ("D52", "Anemia Defisiensi Folat"),
    ("D53", "Anemia Nutrisional"),
    ("D62", "Anemia Pasca Perdarahan Akut"),
    ("D63", "Anemia pada Penyakit Kronis"),
    ("D64", "Anemia"),
    ("D69.5", "Trombositopenia Sekunder"),
    ("D69.6", "Trombositopenia"),
    ("D70", "Neutropenia / Agranulositosis"),
    ("E87.0", "Hiperosmolalitas / Hipernatremia"),
    ("E87.1", "Hiponatremia"),
    ("E87.2", "Asidosis Metabolik/Respiratorik"),
    ("E87.5", "Hiperkalemia"),
    ("E87.6", "Hipokalemia"),
    ("E86", "Dehidrasi / Deplesi Volume"),
    ("E88.0", "Hipoalbuminemia / Gangguan Protein Plasma"),
    ("E44", "Malnutrisi Energi-Protein Sedang/Ringan"),
    ("E45", "Retardasi Perkembangan akibat Malnutrisi"),
    ("E46", "Malnutrisi Energi-Protein"),
    ("N18.1", "CKD Stadium 1"),
    ("N18.2", "CKD Stadium 2"),
    ("N18.3", "CKD Stadium 3"),
    ("N18.9", "Penyakit Ginjal Kronis (CKD)"),
    ("N19", "Gagal Ginjal Tidak Spesifik"),
    ("N39.0", "Infeksi Saluran Kemih (ISK)"),
    ("E10.2", "DM Tipe 1 dengan Komplikasi Ginjal"),
    ("E10.3", "DM Tipe 1 dengan Komplikasi Mata"),
    ("E10.4", "DM Tipe 1 dengan Komplikasi Neurologis"),
    ("E10.5", "DM Tipe 1 dengan Komplikasi Sirkulasi Perifer"),
    ("E10.6", "DM Tipe 1 dengan Komplikasi Lain"),
    ("E10.7", "DM Tipe 1 dengan Komplikasi Multipel"),
    ("E11.2", "DM Tipe 2 dengan Komplikasi Ginjal"),
    ("E11.3", "DM Tipe 2 dengan Komplikasi Mata"),
    ("E11.4", "DM Tipe 2 dengan Komplikasi Neurologis"),
    ("E11.5", "DM Tipe 2 dengan Komplikasi Sirkulasi Perifer"),
    ("E11.6", "DM Tipe 2 dengan Komplikasi Lain"),
    ("E11.7", "DM Tipe 2 dengan Komplikasi Multipel"),
    ("I11", "Penyakit Jantung Hipertensif"),
    ("I12", "Penyakit Ginjal Hipertensif"),
    ("I13", "Penyakit Jantung & Ginjal Hipertensif"),
    ("I48", "Fibrilasi / Flutter Atrium"),
    ("J44", "PPOK / COPD"),
    ("J90", "Efusi Pleura"),
    ("R18", "Asites"),
    ("K74", "Sirosis / Fibrosis Hati"),
    ("K76", "Penyakit Hati Kronis"),
    ("L89", "Ulkus Dekubitus"),
    ("E16.2", "Hipoglikemia"),
]


def _classify_cc_mcc_code(code: str) -> Optional[Tuple[str, str]]:
    """Classify an ICD-10 code into ('MCC', label) or ('CC', label) if clinically significant for INA-CBG severity."""
    c = re.sub(r"[†*+]", "", (code or "").strip().upper())
    if not c:
        return None
    for pref, lbl in MCC_SEVERITY_PREFIXES:
        if c == pref or c.startswith(pref):
            return ("MCC", lbl)
    for pref, lbl in CC_SEVERITY_PREFIXES:
        if c == pref or c.startswith(pref):
            return ("CC", lbl)
    return None


def _resolve_claim_severity_level(claim: EklaimClaim) -> str:
    """Resolve normalized INA-CBG severity level ('I', 'II', 'III') from severity_level or kode_inacbg suffix."""
    raw = (claim.severity_level or "").strip().upper()
    if raw in {"I", "1"}:
        return "I"
    if raw in {"II", "2"}:
        return "II"
    if raw in {"III", "3"}:
        return "III"
    cbg = (claim.kode_inacbg or "").strip().upper()
    m = re.search(r"-(III|II|I)$", cbg)
    return m.group(1) if m else ""


def _extract_icd10_code_only(val: str) -> str:
    """Extract only a genuine ICD-10 / ICD-10-IM code token from text; return '' for plain prose."""
    if not val:
        return ""
    m = re.search(r"\b([A-TV-Z][0-9]{2}(?:\.[0-9A-Z]{1,3})?)\b", str(val).upper())
    return m.group(1) if m else ""


def _extract_koding_codes_from_mr(mr: Optional[MedicalRecordCheck]) -> Tuple[List[str], List[str]]:
    """Extract coded ICD-10 and non-excluded ICD-9 codes stored in MedicalRecordCheck.koding_override."""
    if not mr:
        return [], []
    meta = mr.extracted_metadata if isinstance(mr.extracted_metadata, dict) else {}
    ovr = meta.get("koding_override") if isinstance(meta.get("koding_override"), dict) else {}
    icd10_codes: List[str] = []
    icd9_codes: List[str] = []

    for dr in ovr.get("diagnosa_rows") or []:
        if not isinstance(dr, dict):
            continue
        if dr.get("icd10_valid_db") is False:
            continue
        raw_c = str(dr.get("icd10") or "").strip().upper()
        for tok in re.findall(r"[A-TV-Z][0-9]{2}(?:\.[0-9A-Z]{1,3})?", raw_c):
            if tok not in icd10_codes:
                icd10_codes.append(tok)

    for tr in ovr.get("tindakan_rows") or []:
        if not isinstance(tr, dict):
            continue
        t_name = str(tr.get("tindakan") or "").strip()
        if t_name and (classify_excluded_tindakan(t_name) or "vital sign" in t_name.lower()):
            continue
        raw_p = str(tr.get("icd9") or "").strip().upper()
        for tok in re.findall(r"[0-9]{2}(?:\.[0-9]{1,2})?", raw_p):
            if tok != "89.07" and tok not in icd9_codes:
                icd9_codes.append(tok)

    return icd10_codes, icd9_codes


def _has_non_excluded_tindakan_text(tindakan_text: str) -> bool:
    """Return True if tindakan text contains at least one active procedure (excluding Biaya Obat, Konsul, Vital Sign)."""
    if not tindakan_text:
        return False
    parts = [p.strip() for p in re.split(r"[;\n]+", tindakan_text) if p.strip()]
    for p in parts:
        if _is_empty_tindakan(p):
            continue
        if classify_excluded_tindakan(p):
            continue
        if "vital sign" in p.lower():
            continue
        return True
    return False


def ensure_default_rules(db: Session, facility_id: int) -> None:
    existing = {
        r.kode_aturan: r
        for r in db.query(ValidationRule).filter(ValidationRule.facility_id == facility_id).all()
    }
    changed = False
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
            changed = True
        elif not existing[rule["kode_aturan"]].referensi_regulasi and reg_ref:
            existing[rule["kode_aturan"]].referensi_regulasi = reg_ref
            changed = True
    if changed:
        db.commit()


def _parse_dt(s: str) -> Optional[datetime]:
    if not s:
        return None
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(s[:10], fmt)
        except ValueError:
            continue
    return None


def _dates_differ(d_a: str, d_b: str) -> bool:
    a = (d_a or "").strip()
    b = (d_b or "").strip()
    if not a or not b:
        return False
    dt_a = _parse_dt(a)
    dt_b = _parse_dt(b)
    if dt_a and dt_b:
        return dt_a.date() != dt_b.date()
    return a.lower() != b.lower()


def _date_diff_days(d_a: str, d_b: str) -> Optional[int]:
    dt_a = _parse_dt((d_a or "").strip())
    dt_b = _parse_dt((d_b or "").strip())
    if dt_a and dt_b:
        return abs((dt_a.date() - dt_b.date()).days)
    return None


def _add_months(d: date, months: int) -> date:
    month = d.month - 1 + months
    year = d.year + month // 12
    month = month % 12 + 1
    day = min(d.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def _extract_vclaim_rujukan_kontrol(visit: VclaimVisit) -> str:
    raw = visit.raw_data if isinstance(visit.raw_data, dict) else {}
    parts: List[str] = []
    rujukan_keys = (
        "status_rujukan",
        "jenis_kunjungan",
        "asal_rujukan",
        "no_rujukan",
        "status_kontrol",
        "no_surat_kontrol",
        "no_kontrol",
    )
    for k, val in raw.items():
        val_s = str(val or "").strip()
        if not val_s or val_s.lower() in {"-", "none", "nan", "null"}:
            continue
        norm_k = re.sub(r"[^a-z0-9]+", "_", str(k).strip().lower()).strip("_")
        if any(rk in norm_k for rk in rujukan_keys):
            parts.append(f"{k}: {val_s}")
    if (visit.faskes_perujuk or "").strip():
        perujuk_txt = f"Perujuk: {visit.faskes_perujuk.strip()}"
        if perujuk_txt.lower() not in " | ".join(parts).lower():
            parts.append(perujuk_txt)
    if (visit.status_klaim or "").strip():
        parts.append(f"Status V-Claim: {visit.status_klaim.strip()}")
    return " | ".join(parts) if parts else "Status rujukan / kontrol belum tercantum di file V-Claim"


def _is_meninggal_text(text: str) -> bool:
    s = re.sub(r"\s+", " ", (text or "").strip().lower())
    if not s:
        return False
    if s in {"4", "4.", "meninggal", "wafat", "mati", "doa", "death", "died", "expired"}:
        return True
    return bool(
        re.search(
            r"\b(?:meninggal(?:\s+dunia)?|wafat|death(?:\s+on\s+arrival)?|died|expired|doa)\b",
            s,
        )
    )


def _is_explicit_non_meninggal(text: str) -> bool:
    s = re.sub(r"\s+", " ", (text or "").strip().lower())
    if not s or _is_meninggal_text(s):
        return False
    if s in {"1", "2", "3", "5"}:
        return True
    return bool(
        re.search(
            r"\b(?:persetujuan\s+dokter|sembuh|dirujuk|rujuk|permintaan\s+sendiri|aps|pulang\s+paksa|hidup|aktif|rawat\s+jalan|kontrol)\b",
            s,
        )
    )


def _extract_vclaim_visit_status(visit: VclaimVisit) -> Tuple[Optional[bool], str, str]:
    """Return (is_meninggal | None, status_label, tgl_meninggal) from VclaimVisit fields & raw_data."""
    raw = visit.raw_data if isinstance(visit.raw_data, dict) else {}
    tgl_men = (visit.tgl_meninggal or "").strip()
    status_candidates: List[str] = []
    if (visit.status_pulang or "").strip():
        status_candidates.append(visit.status_pulang.strip())

    status_keys = (
        "status_pulang",
        "cara_pulang",
        "kondisi_pulang",
        "status_keluar",
        "discharge_status",
        "ket_pulang",
        "keterangan_pulang",
        "status_meninggal",
        "status_peserta",
        "status_kepesertaan",
    )
    tgl_men_keys = ("tgl_meninggal", "tanggal_meninggal", "tgl_wafat", "tanggal_wafat", "tgl_kematian")
    for k, val in raw.items():
        val_s = str(val or "").strip()
        if not val_s or val_s.lower() in {"-", "none", "nan", "null"}:
            continue
        norm_k = re.sub(r"[^a-z0-9]+", "_", str(k).strip().lower()).strip("_")
        if any(tk in norm_k for tk in tgl_men_keys) and not tgl_men:
            tgl_men = val_s[:20]
        if any(sk in norm_k for sk in status_keys):
            if val_s not in status_candidates:
                status_candidates.append(val_s)

    if (visit.status_klaim or "").strip() and _is_meninggal_text(visit.status_klaim):
        status_candidates.append(visit.status_klaim.strip())

    if tgl_men or any(_is_meninggal_text(s) for s in status_candidates):
        lbl = next((s for s in status_candidates if _is_meninggal_text(s)), "Meninggal")
        return True, lbl, tgl_men
    if any(_is_explicit_non_meninggal(s) for s in status_candidates):
        lbl = next((s for s in status_candidates if _is_explicit_non_meninggal(s)), status_candidates[0])
        return False, lbl, ""
    return None, (status_candidates[0] if status_candidates else ""), ""


def _extract_rme_meninggal(mr: Optional[MedicalRecordCheck]) -> Tuple[Optional[bool], str]:
    """Check MedicalRecordCheck metadata/preview for explicit Meninggal discharge status."""
    if not mr:
        return None, ""
    meta = mr.extracted_metadata if isinstance(mr.extracted_metadata, dict) else {}
    pm = meta.get("pengkajian_medis") if isinstance(meta.get("pengkajian_medis"), dict) else {}
    candidates = [
        meta.get("cara_pulang"),
        meta.get("status_pulang"),
        meta.get("kondisi_pulang"),
        pm.get("cara_pulang"),
        pm.get("status_pulang"),
        mr.catatan,
    ]
    for cand in candidates:
        c_s = str(cand or "").strip()
        if _is_meninggal_text(c_s):
            return True, c_s
    preview = (mr.extracted_text_preview or "")
    m_line = re.search(
        r"(?:cara|status|kondisi)\s*(?:pulang|keluar)\s*[:\-]\s*([^\n|]{1,60})",
        preview,
        re.IGNORECASE,
    )
    if m_line:
        val = m_line.group(1).strip()
        if _is_meninggal_text(val):
            return True, val
        if _is_explicit_non_meninggal(val):
            return False, val
    if re.search(r"\b(?:pasien\s+meninggal(?:\s+dunia)?|dinyatakan\s+meninggal|death\s+on\s+arrival)\b", preview, re.IGNORECASE):
        return True, "Tercatat Meninggal di RME"
    return None, ""


def _death_record_matches_claim(rec: VclaimDeathRecord, claim: EklaimClaim, latest_sep_for_key: Optional[str]) -> bool:
    if rec.no_sep and (rec.no_sep or "").strip().upper() == (claim.no_sep or "").strip().upper():
        return True
    d_str = (rec.tgl_meninggal or rec.tgl_pulang or "").strip()
    if d_str:
        dt_d = _parse_dt(d_str)
        dt_in = _parse_dt((claim.tgl_masuk or "").strip())
        dt_out = _parse_dt((claim.tgl_pulang or claim.tgl_masuk or "").strip())
        if dt_d and dt_in and dt_out:
            gap_in = (dt_d.date() - dt_in.date()).days
            gap_out = (dt_d.date() - dt_out.date()).days
            return gap_in >= -1 and gap_out <= 3
        return True
    return latest_sep_for_key is None or claim.no_sep == latest_sep_for_key


def _icd_prefix(code: str) -> str:
    return (code or "").strip().upper()[:3]


BA_COMBO_EXCLUSION_PAIRS: List[Tuple[Tuple[str, ...], Tuple[str, ...], str]] = [
    (
        ("K35.2", "K35.3", "K35.8"),
        ("K63.1",),
        "Apendisitis perforasi/akut (K35.-) sudah mewakili perforasi; K63.1 tidak dikode terpisah (BA Edisi 2 No. 3).",
    ),
    (
        ("N13.6",),
        ("N20", "N21", "N22", "N23"),
        "Pyonephrosis dengan batu ginjal/ureter (N20.-) cukup dikode tunggal N13.6 (BA 2023 No. 32).",
    ),
    (
        ("N13.0", "N13.1", "N13.2", "N13.3", "N13.8", "N13.9"),
        ("N20", "N21", "N22", "N23"),
        "Hidronefrosis dengan batu saluran kemih / kolik renal cukup dikode gabungan N13.2 (atau N13.3 bila penyebab belum diketahui) tanpa memisah N20-N23 (BA 2023 No. 6, 29).",
    ),
    (
        ("N13.3", "N13.8", "N13.9"),
        ("N13.5",),
        "Hidronefrosis dengan penyempitan ureter menggunakan kode tunggal N13.1 (BA 2023 No. 7).",
    ),
    (
        ("N20", "N21", "N22", "N23"),
        ("N39.0",),
        "Infeksi saluran kemih (N39.0) sudah termasuk dalam sub-bab batu saluran kemih (N20-N23) dan tidak dikode terpisah (BA 2023 No. 3, 33).",
    ),
    (
        ("G72.3",),
        ("G72.9",),
        "Kelemahan otot / myopathy (G72.9) sudah termasuk dalam G72.3 Periodic paralysis (BA 2023 No. 8).",
    ),
    (
        ("K80",),
        ("K83.1",),
        "K80.- (Cholelithiasis) mengecualikan K83.1 (Obstruction of bile duct); tidak dikode bersamaan (BA 2023 No. 30).",
    ),
    (
        ("K80",),
        ("K83.0",),
        "K80.- (Cholelithiasis) disertai K83.0 (Cholangitis) menggunakan kode gabungan K80.3 / K80.4 (BA 2023 No. 31).",
    ),
]

FRACTURE_CH19_PREFIXES = (
    "S02", "S12", "S22", "S32", "S42", "S52", "S62", "S72", "S82", "S92",
    "T02", "T10", "T12",
)


def _claim_context_text(
    claim: EklaimClaim,
    visit: Optional[VclaimVisit],
    mr: Optional[MedicalRecordCheck],
) -> str:
    """Gabungkan teks klinis klaim, V-Claim, dan Rekam Medis untuk pencocokan konteks koding."""
    parts = [claim.deskripsi_inacbg or "", claim.dpjp or ""]
    if visit:
        parts.extend([visit.poli_tujuan or "", visit.status_klaim or "", visit.diagnosa_awal or ""])
    if mr:
        meta = mr.extracted_metadata if isinstance(mr.extracted_metadata, dict) else {}
        pm = meta.get("pengkajian_medis") if isinstance(meta.get("pengkajian_medis"), dict) else {}
        parts.extend([
            mr.extracted_text_preview or "",
            mr.catatan or "",
            str(meta.get("tindakan_pdf") or ""),
            str(meta.get("diagnosa_pengkajian_pdf") or ""),
            str(pm.get("tindakan") or ""),
            str(pm.get("diagnosis_a") or ""),
        ])
    return " ".join(p for p in parts if p).lower()


def _eval_ba_combo_exclusions(all_diags: List[str]) -> List[Tuple[str, str]]:
    """Deteksi pasangan ICD-10 yang melanggar kode gabungan atau eksklusi BA Kesepakatan 2023."""
    hits: List[Tuple[str, str]] = []
    for left_p, right_p, msg in BA_COMBO_EXCLUSION_PAIRS:
        l_codes = list(dict.fromkeys(d for d in all_diags if d and d.startswith(left_p)))
        r_codes = list(dict.fromkeys(d for d in all_diags if d and d.startswith(right_p)))
        if l_codes and r_codes:
            hits.append((f"{', '.join(l_codes)} + {', '.join(r_codes)}", msg))
    return hits


def _eval_ba_icd9_rules(
    claim: EklaimClaim,
    all_diags: List[str],
    procs: List[str],
    ctx_low: str,
) -> List[Tuple[str, str]]:
    """Deteksi ketidaktepatan kode ICD-9-CM menurut BA Kesepakatan Tahun 2023 & Edisi 2."""
    if not procs:
        return []

    def has_diag(*prefixes: str) -> bool:
        return any(d.startswith(prefixes) for d in all_diags if d)

    def has_proc(*prefixes: str) -> bool:
        return any(p.startswith(prefixes) for p in procs if p)

    issues: List[Tuple[str, str]] = []
    checks = [
        (
            has_proc("95.11") and any(k in ctx_low for k in ("funduskopi", "oftalmoskop", "ophthalmoscop")) and not any(k in ctx_low for k in ("fundus photo", "foto fundus", "photography")),
            "95.11",
            "Funduskopi (ophthalmoscope) menggunakan 16.21, bukan 95.11 Fundus photography (BA Edisi 2 No. 5).",
        ),
        (
            has_proc("38.60") and (has_diag("D18") or "hemangioma" in ctx_low),
            "38.60",
            "Eksisi hemangioma kulit/subkutan menggunakan 86.3 / 86.4, bukan 38.60 eksisi pembuluh darah (BA Edisi 2 No. 6).",
        ),
        (
            has_proc("38.60") and any(k in ctx_low for k in ("vena seksi", "venous cutdown")),
            "38.60",
            "Tindakan vena seksi dikode 38.94 (Venous cutdown), bukan 38.60 (BA 2023 No. 20).",
        ),
        (
            has_proc("75.92") and (has_proc("75.69") or has_diag("O70", "O80", "O81", "O82", "O83", "O84")),
            "75.92",
            "Evakuasi bekuan darah manual pada repair laserasi persalinan sudah termasuk 75.69; pastikan tidak ditagih 75.92 kecuali operasi hematom vulva/vagina terpisah (BA Edisi 2 No. 7).",
        ),
        (
            has_proc("54.63") or (has_proc("86.6") and (has_proc("74.") or has_diag("O82") or any(k in ctx_low for k in ("rehecting", "hecting ulang")))),
            "54.63 / 86.6x",
            "Rehecting luka operasi superfisial (termasuk luka SC tanpa graft/tanpa membuka abdomen) menggunakan 86.59, bukan 54.63 atau skin graft 86.6x (BA Edisi 2 No. 8 & BA 2023 No. 11).",
        ),
        (
            has_proc("79.4") and (claim.umur_tahun or 0) >= 18 and "epifisis" not in ctx_low and "epiphyseal" not in ctx_low,
            "79.4",
            "Reduksi tertutup fraktur pada pasien dewasa (bukan lempeng epifisis terpisah) menggunakan 79.0-, bukan 79.4- (BA Edisi 2 No. 9).",
        ),
        (
            has_proc("79.1") and (has_diag("Q66") or "clubfoot" in ctx_low or "club foot" in ctx_low or "ctev" in ctx_low),
            "79.1x",
            "Penanganan clubfoot dengan pemasangan cast menggunakan 93.53 (atau release 83.84), bukan 79.1x close reduction internal fixation (BA Edisi 2 No. 10).",
        ),
        (
            has_proc("76.39") and (has_diag("C31", "D14.0") or "sinonasal" in ctx_low),
            "76.39",
            "Eksisi tumor sinonasal tanpa pengangkatan tulang wajah menggunakan 22.6, bukan 76.39 ostektomi tulang wajah (BA Edisi 2 No. 11).",
        ),
        (
            has_proc("92.01") and any(k in ctx_low for k in ("t3", "t4", "tsh")) and not any(k in ctx_low for k in ("gamma", "scintillation", "sidik tiroid")),
            "92.01",
            "Pemeriksaan darah T3, T4, TSH metode in-vitro/RIA tanpa pemindai Gamma Camera menggunakan 90.59, bukan 92.01 (BA Edisi 2 No. 13).",
        ),
        (
            has_proc("81.12") and (has_diag("K00", "K01", "K02", "K03", "K04", "K05", "K06", "K07", "K08", "K09", "K10", "K11", "K12", "K13", "K14") or any(k in ctx_low for k in ("dental", "gigi", "panoramik", "panorex"))),
            "81.12",
            "X-ray dental menggunakan 87.11/87.12, bukan 81.12 (Triple arthrodesis) (BA 2023 No. 12).",
        ),
        (
            has_proc("86.4") and has_proc("86.6"),
            "86.4 + 86.6x",
            "Kode 86.4 sudah termasuk flap closure; kode graft terpisah hanya ditambahkan jika donor diambil dari organ/regio lain (BA 2023 No. 10).",
        ),
        (
            has_proc("56.2") and any(k in ctx_low for k in ("litotripsi", "lithotripsy", "urs", "rirs", "eswl")),
            "56.2",
            "Litotripsi/URS/RIRS tanpa insisi menggunakan 56.0 (Transurethral removal of obstruction), bukan 56.2 Ureterotomy (BA 2023 No. 16).",
        ),
        (
            (has_proc("58.") and has_diag("N13.1", "N13.2", "N20.1") and not has_diag("N35", "N20.2")) or (has_proc("56.") and has_diag("N35") and not has_diag("N13", "N20.0", "N20.1")),
            ", ".join(p for p in procs if p.startswith(("56.", "58."))),
            "Periksa letak anatomi tindakan: ureter menggunakan 56.x sedangkan uretra menggunakan 58.x (BA 2023 No. 15).",
        ),
        (
            has_proc("73.1") and any(k in ctx_low for k in ("oksitosin", "oxytocin", "misoprostol", "obat", "medical induction")),
            "73.1",
            "Induksi persalinan dengan obat-obatan menggunakan 73.4 (Medical induction of labor), bukan 73.1 (BA 2023 No. 19).",
        ),
        (
            has_proc("39.52") and (has_diag("N18", "Z99.2") or has_proc("39.95") or any(k in ctx_low for k in ("av shunt", "cimino", "hemodialisis", "dialysis"))),
            "39.52",
            "Revisi AV shunt pada pasien hemodialisis menggunakan 39.42, bukan 39.52 repair of aneurysm (BA 2023 No. 21).",
        ),
        (
            has_proc("76.6") and (has_diag("K04", "K09") or any(k in ctx_low for k in ("kista radikuler", "kista gigi", "odontogenic", "dental cyst"))),
            "76.6",
            "Enukleasi kista radikuler gigi menggunakan 24.4 (Excision of dental lesion of jaw), bukan 76.6 osteoplasty of maxilla (BA 2023 No. 22).",
        ),
        (
            has_proc("66.51") and (has_proc("74.") or has_diag("O82", "Z30.2") or any(k in ctx_low for k in ("mow", "tubektomi", "sterilisasi"))),
            "66.51",
            "Tubektomi / MOW pada SC atau sterilisasi menggunakan kode kelompok 66.3- (mis. 66.39), bukan 66.51 (BA 2023 No. 23).",
        ),
    ]
    for cond, code_lbl, msg in checks:
        if cond:
            issues.append((code_lbl, msg))
    return issues


def _is_empty_tindakan(text: str) -> bool:
    low = re.sub(r"\s+", " ", (text or "").strip().lower())
    return low in {"", "-", "--", "tidak ada", "nihil", "kosong", "none", "null"}


def _is_konsultasi_dokter(text: str) -> bool:
    """Deteksi tindakan konsultasi/visite dokter agar dikecualikan dari validasi ICD-9."""
    return is_konsultasi_dokter_text(text)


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
    lt: Optional[LaporanTindakan] = None,
) -> List[str]:
    """Kumpulkan seluruh teks nama tindakan/penunjang dari Rekam Medis, Laporan Tindakan & E-Klaim."""
    texts: List[str] = []
    if koding:
        texts.extend(str(tr.get("tindakan") or "") for tr in koding.get("tindakan_rows", []))
    if lt:
        for it in lt.tindakan_items or []:
            t_name = str(it.get("tindakan") or "").strip()
            if t_name and not classify_excluded_tindakan(t_name):
                texts.append(t_name)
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

    # Detect non-PDF Excel-extracted RM mode (e.g., user uploads GABUNGAN.xlsx instead of raw PDFs)
    scope_excel_mrs = sum(
        1 for mr_obj in mrs.values()
        if isinstance(mr_obj.extracted_metadata, dict)
        and mr_obj.extracted_metadata.get("source_type") == "excel_gabungan"
    )
    scope_raw_pdf_mrs = len(mrs) - scope_excel_mrs
    if not mrs:
        fac_mr_metas = [
            row[0]
            for row in db.query(MedicalRecordCheck.extracted_metadata)
            .filter(MedicalRecordCheck.facility_id == facility_id)
            .all()
        ]
        fac_excel = sum(
            1 for mt in fac_mr_metas
            if isinstance(mt, dict) and mt.get("source_type") == "excel_gabungan"
        )
        fac_pdf = len(fac_mr_metas) - fac_excel
        non_pdf_excel_mode = fac_excel > 0 and (fac_pdf == 0 or fac_excel >= fac_pdf)
    else:
        non_pdf_excel_mode = scope_excel_mrs > 0 and (scope_raw_pdf_mrs == 0 or scope_excel_mrs >= scope_raw_pdf_mrs)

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

        # Extract structured RM metadata (supports both Excel-extracted RM and raw PDF)
        mr_preview = (m.extracted_text_preview or "") if m else ""
        mr_meta = (m.extracted_metadata or {}) if m else {}
        mr_sheets = (m.sheet_checks or {}) if m else {}
        is_excel_mr = bool(m and mr_meta.get("source_type") == "excel_gabungan")
        rm_source_label = "Rekam Medis (Excel Ekstrak)" if is_excel_mr else "Berkas PDF"

        koding_icds, koding_procs = _extract_koding_codes_from_mr(m)
        pdf_icds = mr_meta.get("icd_codes") or (re.findall(r"\b([A-TV-Z][0-9]{2}(?:\.[0-9A-Z]{1,2})?)\b", mr_preview.upper()) if mr_preview else [])
        pdf_procs = mr_meta.get("proc_codes") or (re.findall(r"\b([0-9]{2}\.[0-9]{1,2})\b", mr_preview) if mr_preview else [])
        rm_coded_icds = list(dict.fromkeys([*koding_icds, *[str(x).strip().upper() for x in pdf_icds if str(x).strip()]]))
        rm_coded_procs = list(
            dict.fromkeys(
                [p for p in [*koding_procs, *[str(x).strip().upper() for x in pdf_procs if str(x).strip()]] if p and p != "89.07"]
            )
        )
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

        diag_sep_pdf_tok = _extract_icd10_code_only(diag_sep_pdf)
        diag_pengkajian_tok = _extract_icd10_code_only(diag_pengkajian_pdf) or (koding_icds[0] if koding_icds else "")
        rm_icd10_prefixes = {_icd_prefix(code) for code in rm_coded_icds if _extract_icd10_code_only(code)}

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
            "source_type": "excel_gabungan" if is_excel_mr else ("pdf" if m else ("excel_gabungan" if non_pdf_excel_mode else "none")),
            "source_label": rm_source_label if m else ("Belum Ada di Excel RM" if non_pdf_excel_mode else "Belum Diunggah"),
            "non_pdf_mode": non_pdf_excel_mode or is_excel_mr,
            "status_rm": m.status if m else ("Belum Ada di Excel RM" if non_pdf_excel_mode else "Belum Diunggah"),
            "diagnosa_resume": diag_pengkajian_tok or (rm_coded_icds[0] if rm_coded_icds else (c.icd10_utama if c and m else "")),
            "diagnosa_pengkajian_pdf": diag_pengkajian_pdf,
            "diagnosa_tindakan_pdf": diag_tindakan_pdf,
            "diagnosa_rincian_pdf": diag_rincian_pdf,
            "diagnosa_sekunder_resume": rm_coded_icds[1:] if len(rm_coded_icds) > 1 else [],
            "koding_icd10_codes": rm_coded_icds,
            "tindakan_resume": rm_coded_procs if rm_coded_procs else ([tindakan_pdf] if tindakan_pdf and _has_non_excluded_tindakan_text(tindakan_pdf) else (c.icd9_prosedur if c and m else [])),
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

        # 1. Diagnosis V-Claim vs E-Klaim & Rekam Medis (hanya membandingkan token kode ICD-10 yang valid)
        diag_vclaim = _extract_icd10_code_only(v.diagnosa_awal if v else "")
        diag_sep = _extract_icd10_code_only(sep_data["diagnosa_sep"])
        diag_resume = _extract_icd10_code_only(resume_data["diagnosa_resume"])
        diag_klaim = _extract_icd10_code_only(bukti_data["icd10_klaim"])
        eklaim_prefixes = {
            _icd_prefix(tok)
            for tok in [diag_klaim] + [_extract_icd10_code_only(x) for x in (bukti_data["icd10_sekunder_klaim"] or [])]
            if tok
        }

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

        if (
            diag_sep_pdf_tok
            and diag_pengkajian_tok
            and _icd_prefix(diag_sep_pdf_tok) != _icd_prefix(diag_pengkajian_tok)
            and _icd_prefix(diag_sep_pdf_tok) not in rm_icd10_prefixes
        ):
            discrepancies.append({
                "field": f"Diagnosis SEP vs Pengkajian/Klinis ({rm_source_label})",
                "sumber_a": f"SEP ({rm_source_label})",
                "nilai_a": diag_sep_pdf or diag_sep_pdf_tok,
                "sumber_b": f"Pengkajian / Koding ({rm_source_label})",
                "nilai_b": (f"{diag_pengkajian_tok} ({diag_pengkajian_pdf})" if is_excel_mr and diag_pengkajian_pdf else (diag_pengkajian_pdf or diag_pengkajian_tok)),
                "tingkat": "tinggi",
                "penjelasan": f"Diagnosis pada lembar SEP ({diag_sep_pdf or diag_sep_pdf_tok}) berbeda dengan diagnosis klinis pada {rm_source_label} ({diag_pengkajian_tok}).",
            })
        elif (
            diag_sep
            and diag_resume
            and _icd_prefix(diag_sep) != _icd_prefix(diag_resume)
            and _icd_prefix(diag_sep) not in rm_icd10_prefixes
        ):
            discrepancies.append({
                "field": f"Diagnosis SEP vs {rm_source_label}",
                "sumber_a": "SEP / V-Claim",
                "nilai_a": diag_sep,
                "sumber_b": rm_source_label,
                "nilai_b": diag_resume,
                "tingkat": "tinggi",
                "penjelasan": f"Diagnosis pada SEP ({diag_sep}) tidak cocok dengan diagnosis pada {rm_source_label} ({diag_resume}).",
            })

        if (
            diag_klaim
            and diag_pengkajian_tok
            and _icd_prefix(diag_klaim) != _icd_prefix(diag_pengkajian_tok)
            and _icd_prefix(diag_klaim) not in rm_icd10_prefixes
            and not (rm_icd10_prefixes & eklaim_prefixes)
        ):
            discrepancies.append({
                "field": f"Diagnosis E-Klaim vs {rm_source_label}",
                "sumber_a": "E-Klaim",
                "nilai_a": diag_klaim,
                "sumber_b": rm_source_label,
                "nilai_b": (f"{', '.join(rm_coded_icds)} ({diag_pengkajian_pdf})" if is_excel_mr and rm_coded_icds else (diag_pengkajian_pdf or diag_pengkajian_tok)),
                "tingkat": "tinggi",
                "penjelasan": f"Diagnosis utama E-Klaim ({diag_klaim}) berbeda dengan diagnosis pada {rm_source_label} ({', '.join(rm_coded_icds) or diag_pengkajian_tok}).",
            })

        # 2. Tindakan diklaim vs Rekam Medis (abaikan Konsul Dokter & Biaya Obat)
        eklaim_procs_non_consult = [p.strip().upper() for p in (c.icd9_prosedur or []) if p and p.strip().upper() != "89.07"] if c else []
        if c and eklaim_procs_non_consult and m and rm_coded_procs:
            missing_in_resume = [p for p in eklaim_procs_non_consult if p not in rm_coded_procs]
            if missing_in_resume:
                discrepancies.append({
                    "field": "Tindakan / Prosedur",
                    "sumber_a": "Bukti Pelayanan / E-Klaim",
                    "nilai_a": ", ".join(missing_in_resume),
                    "sumber_b": rm_source_label,
                    "nilai_b": ", ".join(rm_coded_procs) or "-",
                    "tingkat": "kritis",
                    "penjelasan": f"Tindakan yang diklaim ({', '.join(missing_in_resume)}) tidak tercatat di {rm_source_label}.",
                })
        elif m and _has_non_excluded_tindakan_text(tindakan_pdf) and c and not eklaim_procs_non_consult:
            discrepancies.append({
                "field": f"Tindakan Medis ({rm_source_label}) vs E-Klaim",
                "sumber_a": rm_source_label,
                "nilai_a": tindakan_pdf,
                "sumber_b": "E-Klaim (Proclist)",
                "nilai_b": "Kosong (-)",
                "tingkat": "sedang",
                "penjelasan": f"{rm_source_label} mencatat tindakan aktif ({tindakan_pdf}), namun belum terkoding pada PROCLIST E-Klaim.",
            })

        # 3. Tarif RS Rincian Biaya RM vs E-Klaim
        if c and c.tarif_rs > 0 and total_biaya_pdf > 0 and abs(c.tarif_rs - total_biaya_pdf) > 1000:
            discrepancies.append({
                "field": f"Total Tarif RS (E-Klaim vs Rincian Biaya {rm_source_label})",
                "sumber_a": "E-Klaim (TARIF_RS)",
                "nilai_a": f"Rp {c.tarif_rs:,.0f}",
                "sumber_b": f"Rincian Biaya ({rm_source_label})",
                "nilai_b": f"Rp {total_biaya_pdf:,.0f}",
                "tingkat": "tinggi",
                "penjelasan": f"Total biaya RS di E-Klaim (Rp {c.tarif_rs:,.0f}) berbeda dengan Rincian Biaya Pelayanan Pasien pada {rm_source_label} (Rp {total_biaya_pdf:,.0f}).",
            })

        # 4. Tanggal pelayanan tidak sinkron (V-Claim vs E-Klaim vs RM)
        tgl_klaim = bukti_data["tgl_masuk"]
        if v and v.tgl_sep and tgl_klaim and _dates_differ(v.tgl_sep, tgl_klaim):
            discrepancies.append({
                "field": "Tanggal Pelayanan (V-Claim vs E-Klaim)",
                "sumber_a": "SEP / V-Claim",
                "nilai_a": v.tgl_sep,
                "sumber_b": "E-Klaim",
                "nilai_b": tgl_klaim,
                "tingkat": "tinggi",
                "penjelasan": f"Tanggal pelayanan di V-Claim ({v.tgl_sep}) tidak sinkron dengan tanggal masuk E-Klaim ({tgl_klaim}).",
            })
        if pdf_date and tgl_klaim and _dates_differ(pdf_date, tgl_klaim):
            discrepancies.append({
                "field": f"Tanggal Pelayanan ({rm_source_label} vs E-Klaim)",
                "sumber_a": rm_source_label,
                "nilai_a": pdf_date,
                "sumber_b": "E-Klaim",
                "nilai_b": tgl_klaim,
                "tingkat": "tinggi",
                "penjelasan": f"Tanggal pelayanan di {rm_source_label} ({pdf_date}) berbeda dengan tanggal masuk E-Klaim ({tgl_klaim}).",
            })

        # 5. DPJP sinkronisasi V-Claim / E-Klaim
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
        diag_pcare_tok = _extract_icd10_code_only(pcare_data["diagnosa_pcare"])
        if diag_pcare_tok and diag_sep and _icd_prefix(diag_pcare_tok) != _icd_prefix(diag_sep):
            discrepancies.append({
                "field": "Diagnosis Rujukan PCare",
                "sumber_a": "PCare (FKTP)",
                "nilai_a": pcare_data["diagnosa_pcare"],
                "sumber_b": "SEP (FKRTL)",
                "nilai_b": diag_sep,
                "tingkat": "sedang",
                "penjelasan": f"Diagnosis rujukan PCare ({pcare_data['diagnosa_pcare']}) berbeda dengan SEP ({diag_sep}).",
            })

        # 7. Kelengkapan Rekam Medis — pada mode Excel Ekstrak (non-PDF), jangan buat peringatan palsu "PDF belum diunggah"
        if not m:
            if not non_pdf_excel_mode:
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
            clean_missing = [
                str(k).strip()
                for k in (m.komponen_kurang or [])
                if str(k).strip()
                and not (is_excel_mr and "pdf" in str(k).lower() and "belum diunggah" in str(k).lower())
            ]
            if clean_missing or m.status == "Tidak Terbaca":
                discrepancies.append({
                    "field": f"Kelengkapan {rm_source_label}",
                    "sumber_a": rm_source_label,
                    "nilai_a": f"{m.status} ({', '.join(clean_missing) or '-'})",
                    "sumber_b": "Standar Verifikasi BPJS",
                    "nilai_b": "Wajib Lengkap & Terbaca",
                    "tingkat": "kritis",
                    "penjelasan": f"{rm_source_label} berstatus {m.status}: komponen kurang {', '.join(clean_missing) or '-'}.",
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
    q_lt = db.query(LaporanTindakan).filter(LaporanTindakan.facility_id == facility_id)
    if periode:
        q_claims = q_claims.filter(EklaimClaim.periode == periode)
        q_visits = q_visits.filter(VclaimVisit.periode == periode)
        q_mr = q_mr.filter(MedicalRecordCheck.periode == periode)
        q_dm = q_dm.filter(DocumentMatch.periode == periode)
        q_lt = q_lt.filter(LaporanTindakan.periode == periode)

    claims = q_claims.all()
    visits = q_visits.all()
    death_records = (
        db.query(VclaimDeathRecord)
        .filter(VclaimDeathRecord.facility_id == facility_id)
        .all()
    )
    mr_checks = {m.no_sep: m for m in q_mr.all()}
    doc_matches = {d.no_sep: d for d in q_dm.all()}
    laporan_tindakan_by_sep = {lt.no_sep: lt for lt in q_lt.all()}
    laporan_tindakan_by_sep_norm = {
        (lt.no_sep or "").strip().upper(): lt
        for lt in laporan_tindakan_by_sep.values()
        if (lt.no_sep or "").strip()
    }
    visit_by_sep = {v.no_sep: v for v in visits}
    visit_by_sep_norm = {(v.no_sep or "").strip().upper(): v for v in visits if (v.no_sep or "").strip()}
    claim_by_sep = {c.no_sep: c for c in claims}
    claim_by_sep_norm = {(c.no_sep or "").strip().upper(): c for c in claims if (c.no_sep or "").strip()}

    death_by_sep: Dict[str, VclaimDeathRecord] = {}
    death_by_noka: Dict[str, List[VclaimDeathRecord]] = {}
    death_by_rm: Dict[str, List[VclaimDeathRecord]] = {}
    death_periods: set = set()
    for dr in death_records:
        if (dr.periode or "").strip():
            death_periods.add(dr.periode.strip())
        if len((dr.tgl_meninggal or "").strip()) >= 7:
            death_periods.add(dr.tgl_meninggal.strip()[:7])
        d_sep = (dr.no_sep or "").strip().upper()
        if d_sep:
            death_by_sep[d_sep] = dr
        d_noka = re.sub(r"\s+", "", dr.no_kartu or "")
        if d_noka and "*" not in d_noka and len(d_noka) >= 8:
            death_by_noka.setdefault(d_noka, []).append(dr)
        d_rm = (dr.no_rm or "").strip().upper()
        if d_rm and d_rm not in {"-", "0"}:
            death_by_rm.setdefault(d_rm, []).append(dr)

    latest_sep_by_noka: Dict[str, str] = {}
    latest_sep_by_rm: Dict[str, str] = {}
    for c_item in sorted(claims, key=lambda x: ((x.tgl_pulang or x.tgl_masuk or ""), x.id)):
        ck_noka = re.sub(r"\s+", "", c_item.no_kartu or "")
        if ck_noka and "*" not in ck_noka and len(ck_noka) >= 8:
            latest_sep_by_noka[ck_noka] = c_item.no_sep
        ck_rm = (c_item.no_rm or "").strip().upper()
        if ck_rm and ck_rm not in {"-", "0"}:
            latest_sep_by_rm[ck_rm] = c_item.no_sep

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
        v = visit_by_sep.get(c.no_sep) or visit_by_sep_norm.get((c.no_sep or "").strip().upper())
        mr = mr_checks.get(c.no_sep)
        dm = doc_matches.get(c.no_sep)
        lt = laporan_tindakan_by_sep.get(c.no_sep) or laporan_tindakan_by_sep_norm.get(
            (c.no_sep or "").strip().upper()
        )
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

            all_diags_kk = [d for d in ([diag_u] + sek) if d]
            ctx_low = _claim_context_text(c, v, mr)

            if rule_on("KK-005") and all_diags_kk:
                combo_hits = _eval_ba_combo_exclusions(all_diags_kk)
                if combo_hits:
                    pairs_str = "; ".join(p for p, _ in combo_hits)
                    reasons_str = " ".join(m for _, m in combo_hits)
                    _add_finding(
                        findings, facility_id, eff_p, "kaidah-koding", rule_sev("KK-005", "tinggi"),
                        "KK-005",
                        f"Kode gabungan / eksklusi ICD-10 tidak boleh dipisah ({pairs_str})",
                        f"Klaim {c.no_sep} ({c.nama_pasien}): {reasons_str}",
                        active_rules["KK-005"].saran_perbaikan,
                        claim=c, visit=v,
                        metadata={"referensi_regulasi": DEFAULT_REG_REFS["KK-005"], "pairs": [p for p, _ in combo_hits]},
                    )

            if rule_on("KK-006") and all_diags_kk:
                dm_codes = [d for d in all_diags_kk if d.startswith(("E10", "E11", "E12", "E13", "E14"))]
                ihd_codes = [d for d in all_diags_kk if d.startswith(("I20", "I21", "I22", "I23", "I24", "I25"))]
                dm_unspec_comp = [d for d in dm_codes if d.endswith(".8")]
                if dm_codes and ihd_codes:
                    _add_finding(
                        findings, facility_id, eff_p, "kaidah-koding", rule_sev("KK-006", "tinggi"),
                        "KK-006",
                        f"Kombinasi DM ({', '.join(dm_codes)}) dan Penyakit Jantung Iskemik ({', '.join(ihd_codes)})",
                        f"Klaim {c.no_sep}: Jika Penyakit Jantung Iskemik adalah komplikasi DM maka gunakan E11.6 dan I20-I25 tidak dikode terpisah; jika tidak berhubungan maka gunakan I20-I25 dan E11.9 (BA 2023 No. 1).",
                        active_rules["KK-006"].saran_perbaikan,
                        claim=c, visit=v, metadata={"referensi_regulasi": DEFAULT_REG_REFS["KK-006"]},
                    )
                elif dm_unspec_comp:
                    has_comp_support = any(
                        d.startswith(("N18", "N08", "H36", "G63", "G59", "I79", "L97", "M14"))
                        for d in sek
                    ) or any(
                        k in ctx_low
                        for k in ("komplikasi", "nefropati", "neuropati", "retinopati", "ulkus", "gangren", "ketoasidosis")
                    )
                    if not has_comp_support:
                        _add_finding(
                            findings, facility_id, eff_p, "kaidah-koding", rule_sev("KK-006", "tinggi"),
                            "KK-006",
                            f"DM komplikasi tidak spesifik ({', '.join(dm_unspec_comp)}) tanpa pendukung komplikasi",
                            f"Klaim {c.no_sep}: Kode {', '.join(dm_unspec_comp)} tidak disertai diagnosis/penunjang komplikasi DM; sesuai BA Edisi 2 No. 1 dikoreksi ke .9 (E11.9).",
                            active_rules["KK-006"].saran_perbaikan,
                            claim=c, visit=v, metadata={"referensi_regulasi": DEFAULT_REG_REFS["KK-006"]},
                        )

            if rule_on("KK-007") and diag_u.startswith("P03.4") and sek:
                _add_finding(
                    findings, facility_id, eff_p, "kaidah-koding", rule_sev("KK-007", "tinggi"),
                    "KK-007",
                    "Kode P03.4 tidak boleh menjadi diagnosis utama",
                    f"Klaim {c.no_sep} ({c.nama_pasien}) menempatkan P03.4 sebagai diagnosis utama padahal terdapat kondisi lain pada bayi ({', '.join(sek)}).",
                    active_rules["KK-007"].saran_perbaikan,
                    claim=c, visit=v, metadata={"referensi_regulasi": DEFAULT_REG_REFS["KK-007"]},
                )

            if rule_on("KK-008") and any(d.startswith("M84.0") for d in all_diags_kk):
                fx_hits = [d for d in all_diags_kk if d.startswith(FRACTURE_CH19_PREFIXES)]
                if fx_hits:
                    _add_finding(
                        findings, facility_id, eff_p, "kaidah-koding", rule_sev("KK-008", "tinggi"),
                        "KK-008",
                        f"M84.0 (Nonunion/Malunion) dikode bersama fraktur Bab XIX ({', '.join(fx_hits)})",
                        f"Klaim {c.no_sep}: Kode M84.0- dan fraktur akut ({', '.join(fx_hits)}) saling mengecualikan pada ICD-10 (BA 2023 No. 28).",
                        active_rules["KK-008"].saran_perbaikan,
                        claim=c, visit=v, metadata={"referensi_regulasi": DEFAULT_REG_REFS["KK-008"]},
                    )

            if rule_on("KK-009") and all_diags_kk:
                has_obs = any(d.startswith(("O", "Z37")) for d in all_diags_kk)
                has_sc = any(p.startswith("74.") for p in procs) or any(d.startswith("O82") for d in all_diags_kk)
                obs_issues: List[str] = []
                if any(d.startswith("O34.2") for d in all_diags_kk) and not has_sc and (
                    any(p.startswith("73.5") for p in procs)
                    or any(d.startswith(("O80", "Z37")) for d in all_diags_kk)
                    or any(k in ctx_low for k in ("persalinan normal", "partus spontan", "pervaginam", "vaginal"))
                ):
                    obs_issues.append("Persalinan normal pasca SC harus dikode O75.7, bukan O34.2 (BA 2023 No. 2)")
                if has_obs and any(d.startswith("N17") for d in all_diags_kk):
                    obs_issues.append("Gagal ginjal akut paska persalinan harus dikode O90.4, bukan N17.- (BA 2023 No. 4)")
                if has_obs and any(d.startswith("R57") for d in all_diags_kk):
                    obs_issues.append("Syok pada/paska persalinan harus dikode O75.1, bukan R57.- (BA 2023 No. 5, 25)")
                if any(d.startswith("O15.1") for d in all_diags_kk) and "impending" in ctx_low:
                    obs_issues.append("Impending eklamsia menggunakan O14.1 (Severe pre-eclampsia), bukan O15.1 (BA 2023 No. 27)")
                if obs_issues:
                    _add_finding(
                        findings, facility_id, eff_p, "kaidah-koding", rule_sev("KK-009", "tinggi"),
                        "KK-009",
                        "Ketidaksesuaian kode diagnosis obstetri / persalinan (BA 2023)",
                        f"Klaim {c.no_sep}: {'; '.join(obs_issues)}.",
                        active_rules["KK-009"].saran_perbaikan,
                        claim=c, visit=v, metadata={"referensi_regulasi": DEFAULT_REG_REFS["KK-009"]},
                    )

            if rule_on("KK-010") and all_diags_kk:
                neo_issues: List[str] = []
                if diag_u.startswith("P07.1") and any(d.startswith("P22.0") for d in sek) and (
                    (c.ventilator_jam or 0) > 0 or any(p.startswith(("96.7", "93.90")) for p in procs)
                ):
                    neo_issues.append("P07.1 dikode sebagai DU dengan P22.0 di sekunder disertai ventilator/CPAP; jika P22.0 ada sejak masuk, P22.0 menjadi DU (sumber daya terbesar, BA 2023 No. 26)")
                if any(d.startswith("P21.0") for d in all_diags_kk) and re.search(r"apgar[^\d]{0,15}[4-7]\b", ctx_low):
                    neo_issues.append("Kode P21.0 (Asfiksia berat, Apgar 0-3) tidak sesuai dengan skor Apgar 4-7 pada catatan klinis (seharusnya P21.1, BA 2023 No. 34)")
                if neo_issues:
                    _add_finding(
                        findings, facility_id, eff_p, "kaidah-koding", rule_sev("KK-010", "sedang"),
                        "KK-010",
                        "Verifikasi kaidah koding neonatal (P22.0 / P21.0)",
                        f"Klaim {c.no_sep}: {'; '.join(neo_issues)}.",
                        active_rules["KK-010"].saran_perbaikan,
                        claim=c, visit=v, metadata={"referensi_regulasi": DEFAULT_REG_REFS["KK-010"]},
                    )

            if rule_on("KK-011") and c.jenis_rawat == "RJ" and "kontrol" in ctx_low:
                is_newborn_under7 = 0 < (c.umur_hari or 0) < 7
                if is_newborn_under7 and not diag_u.startswith("P96.8"):
                    _add_finding(
                        findings, facility_id, eff_p, "kaidah-koding", rule_sev("KK-011", "sedang"),
                        "KK-011",
                        f"Kontrol bayi usia < 7 hari memakai DU {diag_u} (seharusnya P96.8)",
                        f"Klaim RJ {c.no_sep}: Kunjungan kontrol neonatus < 7 hari menggunakan P96.8 sebagai diagnosis utama (BA 2023 No. 24).",
                        active_rules["KK-011"].saran_perbaikan,
                        claim=c, visit=v, metadata={"referensi_regulasi": DEFAULT_REG_REFS["KK-011"]},
                    )
                elif not is_newborn_under7 and diag_u and not diag_u.startswith("Z"):
                    _add_finding(
                        findings, facility_id, eff_p, "kaidah-koding", rule_sev("KK-011", "sedang"),
                        "KK-011",
                        f"Kunjungan kontrol RJTL tidak memakai kode Z ({diag_u})",
                        f"Klaim RJ {c.no_sep} ({c.nama_pasien}) terindikasi kunjungan kontrol ulang namun diagnosis utama masih {diag_u}, bukan kode Z (mis. Z09.8) (BA 2023 No. 24).",
                        active_rules["KK-011"].saran_perbaikan,
                        claim=c, visit=v, metadata={"referensi_regulasi": DEFAULT_REG_REFS["KK-011"]},
                    )

            if rule_on("KK-012") and any(p.startswith("84.91") for p in procs):
                _add_finding(
                    findings, facility_id, eff_p, "kaidah-koding", rule_sev("KK-012", "tinggi"),
                    "KK-012",
                    "Prosedur amputasi jari dikode 84.91 (tidak spesifik lokasi)",
                    f"Klaim {c.no_sep} menggunakan kode 84.91 (Amputation, NOS). Gunakan kode spesifik: 84.01 (jari tangan), 84.02 (ibu jari tangan), atau 84.11 (jari kaki) (BA Edisi 2 No. 4).",
                    active_rules["KK-012"].saran_perbaikan,
                    claim=c, visit=v, metadata={"referensi_regulasi": DEFAULT_REG_REFS["KK-012"]},
                )

            if rule_on("KK-013") and procs:
                proc_issues = _eval_ba_icd9_rules(c, all_diags_kk, procs, ctx_low)
                if proc_issues:
                    codes_hit = ", ".join(code for code, _ in proc_issues)
                    msgs_hit = " ".join(msg for _, msg in proc_issues)
                    _add_finding(
                        findings, facility_id, eff_p, "kaidah-koding", rule_sev("KK-013", "tinggi"),
                        "KK-013",
                        f"Prosedur ICD-9-CM ({codes_hit}) tidak sesuai BA Kesepakatan 2023",
                        f"Klaim {c.no_sep}: {msgs_hit}",
                        active_rules["KK-013"].saran_perbaikan,
                        claim=c, visit=v, metadata={"referensi_regulasi": DEFAULT_REG_REFS["KK-013"], "procs": [code for code, _ in proc_issues]},
                    )

            if rule_on("KK-014") and any(d.startswith(("U07.1", "U07.2")) for d in all_diags_kk):
                covid_codes = [d for d in all_diags_kk if d.startswith(("U07.1", "U07.2"))]
                _add_finding(
                    findings, facility_id, eff_p, "kaidah-koding", rule_sev("KK-014", "tinggi"),
                    "KK-014",
                    f"Kode COVID-19 {', '.join(covid_codes)} perlu disesuaikan aturan masa endemi",
                    f"Klaim {c.no_sep} masih memakai {', '.join(covid_codes)}. Pada masa endemi JKN, gunakan B34.2 (konfirmasi), Z03.8 (suspek/probable), P39.8 (bayi baru lahir positif), atau P96.8 (bayi baru lahir suspek) (BA Edisi 2 No. 12).",
                    active_rules["KK-014"].saran_perbaikan,
                    claim=c, visit=v, metadata={"referensi_regulasi": DEFAULT_REG_REFS["KK-014"]},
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

            if rule_on("PUR-004") and v and _dates_differ(c.tgl_masuk, v.tgl_sep):
                diff_days = _date_diff_days(c.tgl_masuk, v.tgl_sep)
                rujukan_kontrol = _extract_vclaim_rujukan_kontrol(v)
                noka_c = (c.no_kartu or "").strip()
                noka_v = (v.no_kartu or "").strip()
                diff_label = f" (selisih {diff_days} hari)" if diff_days is not None else ""
                _add_finding(
                    findings,
                    facility_id,
                    eff_p,
                    "purifikasi",
                    rule_sev("PUR-004", "tinggi"),
                    "PUR-004",
                    f"Tanggal SEP Berbeda (E-Klaim {c.tgl_masuk} vs V-Claim {v.tgl_sep})",
                    (
                        f"Pada SEP {c.no_sep}{diff_label}: Data E-Klaim (No. Kartu {noka_c or '-'}) mencatat "
                        f"Tanggal Masuk (MRS) {c.tgl_masuk or '-'} dan Tanggal Keluar (KRS) {c.tgl_pulang or '-'} ({c.jenis_rawat or '-'}), "
                        f"sedangkan Data V-Claim BPJS Kesehatan (No. Kartu {noka_v or '-'}) mencatat Tanggal SEP {v.tgl_sep or '-'} "
                        f"({rujukan_kontrol})."
                    ),
                    active_rules["PUR-004"].saran_perbaikan,
                    claim=c,
                    visit=v,
                    metadata={
                        "referensi_regulasi": DEFAULT_REG_REFS["PUR-004"],
                        "comparison": {
                            "eklaim": {
                                "no_sep": c.no_sep or "-",
                                "no_kartu": noka_c or "-",
                                "tgl_masuk": c.tgl_masuk or "-",
                                "tgl_pulang": c.tgl_pulang or "-",
                                "jenis_rawat": c.jenis_rawat or "-",
                            },
                            "vclaim": {
                                "no_sep": v.no_sep or "-",
                                "no_kartu": noka_v or "-",
                                "tgl_sep": v.tgl_sep or "-",
                                "tgl_pulang": v.tgl_pulang or "-",
                                "poli_tujuan": v.poli_tujuan or "-",
                                "status_rujukan_kontrol": rujukan_kontrol,
                            },
                            "selisih_hari": diff_days,
                            "no_kartu_sama": bool(noka_c and noka_v and noka_c == noka_v),
                        },
                    },
                )

            if rule_on("PUR-005"):
                c_sep_norm = (c.no_sep or "").strip().upper()
                c_noka_clean = re.sub(r"\s+", "", c.no_kartu or "")
                c_rm_norm = (c.no_rm or "").strip().upper()

                matched_death: Optional[VclaimDeathRecord] = death_by_sep.get(c_sep_norm)
                if not matched_death and c_noka_clean in death_by_noka:
                    latest_noka_sep = latest_sep_by_noka.get(c_noka_clean)
                    matched_death = next(
                        (
                            dr for dr in death_by_noka[c_noka_clean]
                            if _death_record_matches_claim(dr, c, latest_noka_sep)
                        ),
                        None,
                    )
                if not matched_death and c_rm_norm in death_by_rm:
                    latest_rm_sep = latest_sep_by_rm.get(c_rm_norm)
                    matched_death = next(
                        (
                            dr for dr in death_by_rm[c_rm_norm]
                            if _death_record_matches_claim(dr, c, latest_rm_sep)
                        ),
                        None,
                    )

                ek_raw_cara = ""
                if isinstance(c.raw_data, dict):
                    ek_raw_cara = str(
                        c.raw_data.get("DISCHARGE_STATUS")
                        or c.raw_data.get("cara_pulang")
                        or c.raw_data.get("status_pulang")
                        or ""
                    ).strip()
                ek_dead = _is_meninggal_text(c.cara_pulang or "") or _is_meninggal_text(ek_raw_cara)
                ek_cara_lbl = (c.cara_pulang or ek_raw_cara or "-").strip()

                vc_visit_dead, vc_visit_lbl, vc_visit_tgl_men = (
                    _extract_vclaim_visit_status(v) if v else (None, "", "")
                )
                vc_death_dead = False
                if matched_death:
                    md_stat = (matched_death.status_pulang or "Meninggal").strip()
                    vc_death_dead = _is_meninggal_text(md_stat) or bool((matched_death.tgl_meninggal or "").strip())

                vc_dead = (matched_death is not None and vc_death_dead) or (vc_visit_dead is True)
                claim_month = (c.tgl_masuk or "")[:7]
                has_death_dataset_for_claim = bool(death_records) and (
                    not periode
                    or eff_p in death_periods
                    or (claim_month and claim_month in death_periods)
                )
                vc_known_non_dead = (not vc_dead) and (
                    (vc_visit_dead is False) or has_death_dataset_for_claim
                )

                rme_dead, rme_lbl = _extract_rme_meninggal(mr)

                mismatch_reasons: List[str] = []
                if vc_dead and not ek_dead:
                    mismatch_reasons.append(
                        "V-Claim / Data Meninggal mencatat pasien meninggal, namun discharge status di E-Klaim/Grouper belum diubah ke Meninggal"
                    )
                if (ek_dead or rme_dead is True) and vc_known_non_dead:
                    sumber_rs = "E-Klaim & RME" if (ek_dead and rme_dead is True) else ("E-Klaim/Grouper" if ek_dead else "RME RS")
                    vc_ket = vc_visit_lbl or "tidak tercantum pada Data Meninggal V-Claim"
                    mismatch_reasons.append(
                        f"{sumber_rs} mencatat pasien meninggal, namun data V-Claim / kepesertaan belum selaras ({vc_ket})"
                    )
                if rme_dead is True and not ek_dead and not vc_dead:
                    mismatch_reasons.append(
                        "RME rumah sakit mencatat pasien meninggal, namun discharge status di E-Klaim/Grouper belum diubah ke Meninggal"
                    )

                if mismatch_reasons:
                    vc_sumber = (
                        "Data Meninggal V-Claim + Kunjungan V-Claim"
                        if (matched_death and v)
                        else ("Data Meninggal V-Claim" if matched_death else "V-Claim Kunjungan")
                    )
                    vc_status_show = (
                        (matched_death.status_pulang or "Meninggal")
                        if matched_death
                        else (vc_visit_lbl or ("Belum tercatat di Data Meninggal V-Claim" if has_death_dataset_for_claim else "-"))
                    )
                    vc_tgl_men_show = (
                        (matched_death.tgl_meninggal or matched_death.tgl_pulang or "-")
                        if matched_death
                        else (vc_visit_tgl_men or "-")
                    )
                    vc_kepesertaan_show = (
                        (matched_death.status_kepesertaan or matched_death.penyebab_atau_ket or "-")
                        if matched_death
                        else ((v.status_klaim if v else "") or "-")
                    )
                    _add_finding(
                        findings,
                        facility_id,
                        eff_p,
                        "purifikasi",
                        rule_sev("PUR-005", "kritis"),
                        "PUR-005",
                        f"Status Pulang Tidak Sesuai ({c.no_sep})",
                        (
                            f"SEP {c.no_sep} ({c.nama_pasien}): {'; '.join(mismatch_reasons)}. "
                            f"E-Klaim Cara Pulang: {ek_cara_lbl}"
                            f"{' | RME: ' + rme_lbl if rme_lbl else ''} | "
                            f"V-Claim: {vc_status_show}"
                            f"{' (Tgl Meninggal: ' + vc_tgl_men_show + ')' if vc_tgl_men_show != '-' else ''}."
                        ),
                        active_rules["PUR-005"].saran_perbaikan,
                        claim=c,
                        visit=v,
                        metadata={
                            "referensi_regulasi": DEFAULT_REG_REFS["PUR-005"],
                            "comparison": {
                                "mismatch_label": "Status Pulang Tidak Selaras",
                                "eklaim": {
                                    "no_sep": c.no_sep or "-",
                                    "no_kartu": c.no_kartu or "-",
                                    "cara_pulang": ek_cara_lbl,
                                    "tgl_masuk": c.tgl_masuk or "-",
                                    "tgl_pulang": c.tgl_pulang or "-",
                                    "status_rme": rme_lbl or ("Meninggal" if rme_dead else "Tidak terdeteksi keterangan meninggal di RME"),
                                },
                                "vclaim": {
                                    "no_sep": (matched_death.no_sep if matched_death and matched_death.no_sep else (v.no_sep if v else "-")),
                                    "no_kartu": (matched_death.no_kartu if matched_death and matched_death.no_kartu else (v.no_kartu if v else "-")),
                                    "status_pulang": vc_status_show,
                                    "tgl_meninggal": vc_tgl_men_show,
                                    "status_kepesertaan": vc_kepesertaan_show,
                                    "sumber_data": vc_sumber,
                                },
                            },
                        },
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
                is_excel_mr = bool(
                    mr
                    and isinstance(mr.extracted_metadata, dict)
                    and mr.extracted_metadata.get("source_type") == "excel_gabungan"
                )
                mr_missing_clean = [
                    str(k).strip()
                    for k in (mr.komponen_kurang or [])
                    if str(k).strip()
                    and not (is_excel_mr and "pdf" in str(k).lower() and "belum diunggah" in str(k).lower())
                ] if mr else []
                mr_incomplete = bool(
                    mr and mr.status != "Lengkap" and (mr_missing_clean or mr.status == "Tidak Terbaca")
                )
                dm_discs = [
                    d for d in (dm.discrepancies or [])
                    if not (
                        (is_excel_mr or bool((dm.resume_medis_data or {}).get("non_pdf_mode")))
                        and str(d.get("field") or "") == "Berkas PDF Rekam Medis"
                    )
                ] if dm else []
                dm_mismatch = bool(
                    dm
                    and dm.status_kesesuaian == "Tidak Sesuai"
                    and any(str(d.get("tingkat") or "") in {"kritis", "tinggi"} for d in dm_discs)
                )
                if mr_incomplete or dm_mismatch:
                    reasons = []
                    rm_lbl = "RM Excel Ekstrak" if is_excel_mr else "RM"
                    if mr_incomplete:
                        reasons.append(f"{rm_lbl} {mr.status} (kurang: {', '.join(mr_missing_clean) or '-'})")
                    disc_fields = list(dict.fromkeys(str(d.get("field") or "").strip() for d in dm_discs if d.get("field")))
                    if dm_mismatch:
                        fld_txt = f" [{', '.join(disc_fields[:3])}]" if disc_fields else ""
                        reasons.append(f"{len(dm_discs)} ketidaksesuaian dokumen{fld_txt}")
                    _add_finding(
                        findings, facility_id, eff_p, "indikasi-pending", rule_sev("PND-003", "kritis"),
                        "PND-003",
                        "Risiko tinggi pending akibat rekam medis / dokumen tidak sinkron",
                        f"SEP {c.no_sep}: {'; '.join(reasons)}.",
                        active_rules["PND-003"].saran_perbaikan,
                        claim=c, visit=v,
                        metadata={
                            "source_type": "excel_gabungan" if is_excel_mr else ("pdf" if mr else "none"),
                            "komponen_kurang": mr_missing_clean,
                            "discrepancy_fields": disc_fields,
                        },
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

            if rule_on("UK-002") and (mr or dm or lt):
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
                        if _is_empty_tindakan(t_name) or classify_excluded_tindakan(t_name):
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
                            if _is_empty_tindakan(xs) or classify_excluded_tindakan(xs):
                                continue
                            x_up = xs.upper()
                            if x_up != "89.07" and x_up not in eklaim_icd9_set:
                                if xs not in seen_tind_labels:
                                    seen_tind_labels.add(xs)
                                    missing_tindakan_labels.append(xs)

                if lt:
                    for it in lt.tindakan_items or []:
                        t_name = (it.get("tindakan") or "").strip()
                        if _is_empty_tindakan(t_name) or classify_excluded_tindakan(t_name):
                            continue
                        if "vital sign" in t_name.lower():
                            continue
                        t_codes = [
                            str(code).strip().upper()
                            for code in (it.get("expected_icd9") or [])
                            if str(code).strip() and str(code).strip().upper() != "89.07"
                        ]
                        if not t_codes:
                            clean_proc = re.sub(
                                r"\s*\((?![0-9]{2}\.[0-9]{1,3}(?:\.[0-9A-Z]{1,2})?\))[^()]*\)",
                                " ",
                                t_name,
                            ).strip() or t_name
                            s9 = suggest_icd9_for_text(clean_proc, extra_refs=icd9_refs)
                            if not s9 and clean_proc != t_name:
                                s9 = suggest_icd9_for_text(t_name, extra_refs=icd9_refs)
                            t_codes = [
                                s["kode"].strip().upper()
                                for s in s9
                                if s.get("kode") and s["kode"].strip().upper() != "89.07"
                            ]
                        if t_codes:
                            if not any(tc in eklaim_icd9_set for tc in t_codes):
                                label = f"{t_name} ({', '.join(t_codes)})"
                                if label not in seen_tind_labels:
                                    seen_tind_labels.add(label)
                                    missing_tindakan_labels.append(label)
                                for tc in t_codes:
                                    if tc not in missing_icd9_codes:
                                        missing_icd9_codes.append(tc)
                        elif not eklaim_icd9_set:
                            if t_name not in seen_tind_labels:
                                seen_tind_labels.add(t_name)
                                missing_tindakan_labels.append(t_name)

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

            if rule_on("UK-006") and c.jenis_rawat == "RI" and mr:
                sev_norm = _resolve_claim_severity_level(c)
                if sev_norm in {"I", "II"}:
                    eklaim_icd10_all_6 = {x for x in [diag_u] + sek if x}
                    eklaim_icd10_pref_6 = {_icd_prefix(x) for x in eklaim_icd10_all_6}

                    coded_rm_pairs: List[Tuple[str, str]] = []
                    seen_rm_codes_6: set = set()
                    for dr in (koding_cache or {}).get("diagnosa_rows", []):
                        if not isinstance(dr, dict):
                            continue
                        if dr.get("icd10_valid_db") is False:
                            continue
                        d_label = str(dr.get("diagnosa") or "").strip()
                        raw_icd = str(dr.get("icd10") or "").strip().upper()
                        for tok in re.findall(r"[A-TV-Z][0-9]{2}(?:\.[0-9A-Z]{1,3})?", raw_icd):
                            if tok not in seen_rm_codes_6:
                                seen_rm_codes_6.add(tok)
                                coded_rm_pairs.append((tok, d_label))
                    for tok in (mr.extracted_metadata or {}).get("icd_codes") or []:
                        tok_u = _extract_icd10_code_only(str(tok))
                        if tok_u and tok_u not in seen_rm_codes_6:
                            seen_rm_codes_6.add(tok_u)
                            coded_rm_pairs.append((tok_u, ""))

                    mcc_hits: List[Dict[str, str]] = []
                    cc_hits: List[Dict[str, str]] = []
                    for code_rm, diag_rm_txt in coded_rm_pairs:
                        if code_rm in eklaim_icd10_all_6 or _icd_prefix(code_rm) in eklaim_icd10_pref_6:
                            continue
                        cls_res = _classify_cc_mcc_code(code_rm)
                        if not cls_res:
                            continue
                        lvl_tag, klinis_lbl = cls_res
                        entry_hit = {
                            "kode": code_rm,
                            "diagnosa_rm": diag_rm_txt or klinis_lbl,
                            "kategori": lvl_tag,
                            "label": klinis_lbl,
                        }
                        if lvl_tag == "MCC":
                            mcc_hits.append(entry_hit)
                        elif sev_norm == "I":
                            cc_hits.append(entry_hit)

                    if mcc_hits or cc_hits:
                        target_sev = "III" if mcc_hits else "II"
                        all_hits = mcc_hits + cc_hits
                        hit_summary = ", ".join(
                            f"{h['kode']} [{h['kategori']}: {h['label']}]" for h in all_hits[:5]
                        )
                        if len(all_hits) > 5:
                            hit_summary += f" (+{len(all_hits) - 5} lainnya)"
                        gap_rs_cbg = max(0.0, float(c.tarif_rs or 0) - float(c.tarif_inacbg or 0))
                        gap_txt = (
                            f" Tarif RS Rp {c.tarif_rs:,.0f} vs INA-CBG Rp {c.tarif_inacbg:,.0f} (selisih Rp {gap_rs_cbg:,.0f})."
                            if gap_rs_cbg > 0
                            else ""
                        )
                        _add_finding(
                            findings,
                            facility_id,
                            eff_p,
                            "underklaim",
                            rule_sev("UK-006", "tinggi"),
                            "UK-006",
                            f"Potensi naik Severity {sev_norm} → {target_sev} ({len(all_hits)} diagnosis CC/MCC belum masuk E-Klaim)",
                            (
                                f"Klaim Rawat Inap {c.no_sep} (INA-CBG {c.kode_inacbg or '-'}, Severity {sev_norm}) "
                                f"memiliki diagnosis komorbid/komplikasi di /koding yang belum diinput ke E-Klaim: "
                                f"{hit_summary}.{gap_txt}"
                            ),
                            active_rules["UK-006"].saran_perbaikan,
                            claim=c,
                            visit=v,
                            metadata={
                                "referensi_regulasi": DEFAULT_REG_REFS["UK-006"],
                                "severity_saat_ini": sev_norm,
                                "potensi_severity": target_sev,
                                "kode_inacbg": c.kode_inacbg or "",
                                "tarif_inacbg": float(c.tarif_inacbg or 0),
                                "tarif_rs": float(c.tarif_rs or 0),
                                "selisih_tarif_rs": gap_rs_cbg,
                                "missing_mcc": mcc_hits,
                                "missing_cc": cc_hits,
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

            tind_texts = _collect_claim_tindakan_texts(c, mr, koding_cache, lt=lt)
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

    # Check V-Claim visits without E-Klaim (skip pure SIMGOS Kunjungan rows that are not yet in V-Claim;
    # those are monitored on /vclaim/visits as Belum Terkoding / Terkoding / Terkirim).
    if "indikasi-pending" in allowed_cats and rule_on("PND-002"):
        for v in visits:
            raw_v = v.raw_data if isinstance(v.raw_data, dict) else {}
            if raw_v.get("_sumber_import") == "simgos" and not raw_v.get("_from_vclaim"):
                continue
            if v.no_sep not in claim_by_sep and (v.no_sep or "").strip().upper() not in claim_by_sep_norm:
                _add_finding(
                    findings, facility_id, v.periode, "indikasi-pending", rule_sev("PND-002", "sedang"),
                    "PND-002",
                    "Kunjungan V-Claim belum memiliki klaim E-Klaim",
                    f"Kunjungan SEP {v.no_sep} ({v.nama_pasien}) tercatat di V-Claim tetapi belum ada pada impor E-Klaim.",
                    "Pastikan klaim sudah digrouping di aplikasi E-Klaim dan diimpor ke audit.",
                    visit=v,
                )

    # Cross-visit Indikasi Pending checks: PND-004 (88.78 same month), PND-005 (ICD-10 IM > 5x), PND-007 (95.01+89.11 < 3 months)
    if "indikasi-pending" in allowed_cats and (rule_on("PND-004") or rule_on("PND-005") or rule_on("PND-007")):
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

        if rule_on("PND-007"):
            eye_combo_by_patient: Dict[str, List[EklaimClaim]] = {}
            for fc in all_fac_claims:
                pkey = _patient_key(fc)
                if not pkey:
                    continue
                fc_procs = {p.strip().upper() for p in (fc.icd9_prosedur or []) if p}
                if {"95.01", "89.11"}.issubset(fc_procs):
                    eye_combo_by_patient.setdefault(pkey, []).append(fc)

            for pkey, grp in eye_combo_by_patient.items():
                if len(grp) < 2:
                    continue
                grp_sorted = sorted(grp, key=lambda x: (x.tgl_masuk or x.periode or "", x.id))
                for i in range(1, len(grp_sorted)):
                    prev_c = grp_sorted[i - 1]
                    curr_c = grp_sorted[i]
                    if curr_c.id not in scope_claim_ids:
                        continue
                    d1 = _parse_dt(prev_c.tgl_masuk or prev_c.tgl_pulang or (f"{prev_c.periode}-01" if prev_c.periode else ""))
                    d2 = _parse_dt(curr_c.tgl_masuk or curr_c.tgl_pulang or (f"{curr_c.periode}-01" if curr_c.periode else ""))
                    if not d1 or not d2:
                        continue
                    if d2.date() < _add_months(d1.date(), 3):
                        gap_days = (d2.date() - d1.date()).days
                        _add_finding(
                            findings,
                            facility_id,
                            curr_c.periode,
                            "indikasi-pending",
                            rule_sev("PND-007", "tinggi"),
                            "PND-007",
                            "Penggunaan prosedur 95.01 + 89.11 kurang dari 3 bulan",
                            (
                                f"Pasien {curr_c.nama_pasien} ({pkey}) menggunakan kombinasi prosedur 95.01 + 89.11 "
                                f"pada SEP {curr_c.no_sep} ({curr_c.tgl_masuk or curr_c.periode}) berjarak {gap_days} hari "
                                f"(< 3 bulan) dari SEP {prev_c.no_sep} ({prev_c.tgl_masuk or prev_c.periode})."
                            ),
                            active_rules["PND-007"].saran_perbaikan,
                            claim=curr_c,
                            visit=visit_by_sep.get(curr_c.no_sep),
                            metadata={
                                "prev_sep": prev_c.no_sep,
                                "prev_tgl": prev_c.tgl_masuk or prev_c.periode,
                                "gap_days": gap_days,
                                "kode_prosedur": ["95.01", "89.11"],
                            },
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
        check_tgl_sep_mismatch = bool(cond.get("check_tgl_sep_mismatch"))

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
            check_billing_completeness, check_nokartu_nik, check_missing_dpjp, check_zero_tarif, check_tgl_sep_mismatch,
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
                if check_tgl_sep_mismatch and v and _dates_differ(c.tgl_masuk, v.tgl_sep):
                    pur_issues.append(f"Tanggal Masuk E-Klaim ({c.tgl_masuk}) berbeda dengan Tanggal SEP V-Claim ({v.tgl_sep})")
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
