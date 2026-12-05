# PRD: Aplikasi Audit Klaim BPJS

**Versi:** 1.0 (Draft)
**Tanggal:** 3 Desember 2026
**Status:** Untuk review

---

## 1. Ringkasan

Aplikasi audit klaim BPJS membantu fasilitas kesehatan memeriksa data klaim **sebelum diajukan**, sehingga potensi pending, penolakan, dan pengurangan klaim dapat diperbaiki lebih awal. Aplikasi mengimpor data E-Klaim (TXT) dan V-Claim (Excel), menjalankan validasi otomatis, lalu mencocokkan kelengkapan rekam medis dan dokumen pendukung.

**Tujuan utama:** mengurangi pending klaim dan meningkatkan kualitas klaim.

## 2. Latar Belakang & Masalah

Tim klaim/casemix di rumah sakit atau klinik saat ini memeriksa berkas secara manual: membuka file E-Klaim, membandingkan dengan data kunjungan di V-Claim, lalu mencocokkan SEP, resume medis, dan bukti pelayanan satu per satu. Akibatnya:

- Pemeriksaan lambat dan bergantung pada ketelitian individu.
- Kesalahan koding, ketidaksesuaian dokumen, dan rekam medis tidak lengkap baru ketahuan setelah verifikator BPJS menolak atau mem-pending klaim.
- Siklus revisi berulang memperlambat pencairan klaim.

## 3. Persona

**Rina, petugas casemix/verifikator internal rumah sakit**
- Setiap bulan menyiapkan ratusan hingga ribuan klaim untuk diajukan ke BPJS.
- Sekarang: memeriksa manual lewat Excel, file TXT E-Klaim, dan berkas fisik/PDF.
- Frustrasi: klaim kembali dengan status pending atau ditolak karena hal yang sebenarnya bisa terdeteksi lebih awal.
- Kebutuhan: tahu klaim mana yang bermasalah, apa masalahnya, dan apa yang harus diperbaiki, sebelum klaim dikirim.

## 4. Tujuan & Metrik Keberhasilan

| Tujuan | Metrik | Target (awal) |
|---|---|---|
| Kurangi klaim ditolak | Persentase klaim ditolak/dikembalikan | Turun signifikan dibanding baseline sebelum pemakaian |
| Kurangi pending klaim | Jumlah klaim pending per periode | Turun dibanding baseline |
| Hemat waktu audit | Waktu dari upload sampai hasil validasi | Hitungan menit, bukan jam |
| Pemakaian berulang | Pengguna aktif mingguan/bulanan | Dipakai di setiap siklus pengajuan klaim |

> Target angka final ditetapkan setelah baseline data klaim pengguna pertama diketahui.

## 5. Pengalaman Pertama (First Success)

Pada sesi pertama, pengguna harus berhasil **melihat hasil validasi**. Alur minimal:

1. Upload file E-Klaim (TXT) dan/atau V-Claim (Excel).
2. Sistem memproses data.
3. Pengguna melihat ringkasan hasil validasi: jumlah klaim bermasalah per kategori dan daftar detailnya.

Pengalaman ini harus bisa dicapai tanpa konfigurasi rumit.

## 6. Nilai Pembeda

**Mengurangi klaim ditolak.** Masalah ditemukan sebelum klaim sampai ke verifikator BPJS, lengkap dengan alasan dan lokasi data yang perlu diperbaiki.

**Alasan pengguna kembali:** klaim berjalan lancar terus. Setiap siklus pengajuan, pengguna mengandalkan aplikasi sebagai pemeriksaan wajib sebelum kirim.

## 7. Ruang Lingkup Fitur

### 7.1 Fitur Wajib (MVP)

1. Upload TXT, Excel, PDF
2. Import E-Klaim
3. Import V-Claim
4. Validasi Data
5. Cocokkan Dokumen (Kesesuaian Dokumen Pendukung)
6. Cek Rekam Medis (Kelengkapan Rekam Medis)

### 7.2 Detail Fitur

#### F1. Upload File (TXT, Excel, PDF)
- Mendukung unggah file `.txt`, `.xls/.xlsx`, dan `.pdf`.
- Validasi format dan ukuran file, dengan pesan error yang jelas.
- Mendukung unggah lebih dari satu file sekaligus.
- Riwayat file yang sudah diunggah per periode.

#### F2. E-Klaim (menu dropdown)
- **Import E-Klaim:** impor dari format TXT.
- **Data Klaim:** tampilan tabel data klaim hasil impor (cari, filter, urutkan).
- Parsing otomatis ke field klaim (SEP, diagnosis, prosedur, tarif, dan lainnya).
- Laporan baris yang gagal diimpor beserta alasannya.

#### F3. V-Claim (menu dropdown)
- **Import V-Claim:** impor dari format Excel.
- **Data Kunjungan:** tampilan tabel data kunjungan hasil impor.
- Pemetaan kolom otomatis dengan opsi koreksi manual.

#### F4. Validasi Data (menu dropdown)
Hasil validasi dihasilkan dari data Excel (V-Claim) dan TXT (E-Klaim). Sub-menu:

| Sub-menu | Fungsi |
|---|---|
| **Kaidah Koding** | Memeriksa kesesuaian kode diagnosis (ICD-10) dan prosedur (ICD-9-CM) terhadap kaidah koding |
| **BA Kesepakatan** | Memeriksa klaim terhadap Berita Acara Kesepakatan yang berlaku |
| **Purifikasi** | Membersihkan dan menandai data tidak valid, ganda, atau tidak lengkap |
| **Indikasi Pending** | Mendeteksi klaim yang berpotensi di-pending verifikator |
| **Kunjungan Berulang** | Mendeteksi kunjungan pasien berulang yang berpotensi dipertanyakan |
| **Underklaim** | Mendeteksi klaim yang berpotensi ditagihkan lebih rendah dari seharusnya |

Setiap temuan menampilkan: kategori, tingkat keparahan, penjelasan, klaim terkait, dan saran perbaikan.

#### F5. Kelengkapan Rekam Medis
Area yang paling sering bermasalah. Aplikasi memeriksa apakah rekam medis pasien lengkap dan terbaca:
- Anamnesis
- Hasil pemeriksaan fisik
- Diagnosis
- Rencana terapi

Keluaran: status kelengkapan per klaim (Lengkap / Tidak Lengkap / Tidak Terbaca) dan daftar komponen yang kurang. Rekam medis yang tidak lengkap atau tidak terbaca berisiko membuat klaim ditolak atau dikurangi.

#### F6. Kesesuaian Dokumen Pendukung
Mencocokkan silang:
- Surat Eligibilitas Peserta (SEP)
- Resume medis
- Bukti pelayanan
- Data yang diinput ke PCare

Contoh temuan: tindakan yang diklaim tidak tercatat di rekam medis; diagnosis di SEP berbeda dengan resume medis; tanggal pelayanan tidak sinkron. Setiap ketidaksesuaian ditampilkan berdampingan agar mudah ditelusuri.

## 8. Alur Pengguna Utama

1. Pengguna masuk dan membuka dashboard.
2. Upload file E-Klaim (TXT) dan V-Claim (Excel), serta dokumen pendukung (PDF).
3. Sistem mengimpor dan memvalidasi data.
4. Pengguna melihat **ringkasan hasil validasi** (halaman pertama setelah proses).
5. Pengguna menelusuri temuan per kategori (koding, pending, kunjungan berulang, dan seterusnya).
6. Pengguna memeriksa kelengkapan rekam medis dan kesesuaian dokumen.
7. Pengguna memperbaiki data di sumber, lalu mengunggah ulang dan memvalidasi ulang.
8. Pengguna mengekspor laporan hasil audit.

## 9. Kebutuhan Non-Fungsional

- **Keamanan & privasi:** data klaim dan rekam medis adalah data pribadi kesehatan; wajib enkripsi saat transit dan penyimpanan, kontrol akses berbasis peran, dan log audit. Kepatuhan terhadap UU Pelindungan Data Pribadi.
- **Performa:** memproses ribuan klaim per file dalam hitungan menit; progres pemrosesan terlihat.
- **Keandalan:** impor yang gagal tidak merusak data yang sudah ada.
- **Kegunaan:** antarmuka berbahasa Indonesia, istilah mengikuti istilah BPJS/casemix.
- **Akurasi:** aturan validasi mudah diperbarui saat regulasi atau BA Kesepakatan berubah.

## 10. Asumsi & Pertanyaan Terbuka

- Format dan struktur file TXT E-Klaim serta Excel V-Claim yang dipakai perlu dikonfirmasi (contoh file nyata).
- Seberapa jauh pembacaan PDF memerlukan OCR untuk dokumen hasil scan?
- Sumber aturan kaidah koding dan BA Kesepakatan: dimasukkan manual, diunggah, atau dikelola tim produk?
- Apakah ada integrasi langsung ke SIMRS/PCare, atau cukup berbasis unggah file pada versi awal?
- Model pengguna: satu fasilitas kesehatan atau multi-fasilitas?

## 11. Di Luar Lingkup (Versi Awal)

- Pengiriman klaim langsung ke BPJS.
- Perbaikan data otomatis tanpa persetujuan pengguna.
- Integrasi langsung dengan SIMRS (dapat menyusul).

## 12. Rencana Rilis (Usulan)

| Tahap | Isi |
|---|---|
| **MVP** | Upload, Import E-Klaim, Import V-Claim, Validasi Data, Cek Rekam Medis, Cocokkan Dokumen |
| **Iterasi 2** | Dasbor tren, ekspor laporan, notifikasi, pengelolaan aturan validasi |
| **Iterasi 3** | Integrasi SIMRS/PCare, OCR lanjutan, multi-fasilitas |

## 13. Arsitektur & Teknologi

### 13.1 Gambaran Arsitektur

```
[Browser: Next.js]  <--HTTPS/JSON-->  [API: FastAPI]  -->  [PostgreSQL]
                                          |
                                          +--> [Redis + Celery Worker] (impor & validasi file besar)
                                          +--> [Penyimpanan file terenkripsi] (TXT, Excel, PDF asli)
```

Pemrosesan file besar berjalan di latar belakang agar antarmuka tidak macet. Frontend memantau progresnya lewat status proses.

### 13.2 Backend

| Lapisan | Pilihan | Alasan |
|---|---|---|
| **Bahasa & framework** | Python + FastAPI | Ekosistem terbaik untuk parsing TXT, Excel, PDF dan penulisan aturan validasi |
| **Pengolahan data** | pandas, openpyxl, pdfplumber | Membaca Excel V-Claim, TXT E-Klaim, dan teks PDF |
| **OCR (PDF hasil scan)** | Tesseract OCR | Gratis dan mendukung bahasa Indonesia |
| **Antrean proses** | Celery + Redis | Impor dan validasi ribuan klaim berjalan di latar belakang |
| **Database** | PostgreSQL | Relasional, kuat untuk mencocokkan data klaim, kunjungan, dan SEP; mendukung JSONB untuk hasil validasi |
| **ORM & migrasi** | SQLAlchemy + Alembic | Pengelolaan skema database yang terversi |
| **Penyimpanan file** | S3-compatible (MinIO atau cloud), terenkripsi | Menyimpan file asli yang diunggah |
| **Autentikasi** | JWT + RBAC (admin, verifikator, viewer) | Kontrol akses data kesehatan |
| **Deployment** | Docker; server lokal rumah sakit atau cloud di Indonesia | Data kesehatan sensitif, perlu kepatuhan UU PDP |

**Endpoint API utama (garis besar):**
- `POST /uploads`: unggah file TXT/Excel/PDF
- `POST /eklaim/import`, `GET /eklaim/claims`
- `POST /vclaim/import`, `GET /vclaim/visits`
- `POST /validations/run`, `GET /validations/summary`, `GET /validations/{kategori}` (kaidah-koding, ba-kesepakatan, purifikasi, indikasi-pending, kunjungan-berulang, underklaim)
- `GET /medical-records/checks`
- `GET /document-matches`
- `GET /reports/export`

**Model data inti (garis besar):**
- `facility`, `user`
- `upload_batch` (file, tipe, periode, status)
- `eklaim_claim` (hasil impor TXT)
- `vclaim_visit` (hasil impor Excel)
- `validation_result` (kategori, tingkat keparahan, pesan, saran)
- `medical_record_check`, `document_match`
- `audit_log`

### 13.3 Frontend

| Kebutuhan | Pilihan |
|---|---|
| **Framework** | Next.js (React) + TypeScript |
| **Styling** | Tailwind CSS |
| **Komponen UI (dropdown, dialog, tab)** | shadcn/ui |
| **Tabel data besar** | TanStack Table dengan virtualisasi untuk ribuan baris |
| **Upload file banyak dengan progres** | react-dropzone |
| **Grafik ringkasan hasil validasi** | Recharts |
| **Pengambilan data dari backend** | TanStack Query |
| **Pratinjau PDF** | react-pdf |

**Halaman utama:**
1. **Dashboard / Ringkasan Hasil Validasi:** halaman pertama yang dilihat setelah upload; jumlah klaim bermasalah per kategori, bisa diklik untuk detail.
2. **Upload:** unggah TXT, Excel, PDF dengan progres dan riwayat.
3. **E-Klaim (dropdown):** Import E-Klaim, Data Klaim.
4. **V-Claim (dropdown):** Import V-Claim, Data Kunjungan.
5. **Validasi Data (dropdown):** Kaidah Koding, BA Kesepakatan, Purifikasi, Indikasi Pending, Kunjungan Berulang, Underklaim.
6. **Kelengkapan Rekam Medis:** status per klaim dan komponen yang kurang.
7. **Kesesuaian Dokumen:** tampilan perbandingan berdampingan SEP, resume medis, bukti pelayanan, dan data PCare.

**Catatan desain:**
- Karena aplikasi internal di balik login, SEO tidak jadi pertimbangan; Next.js dipilih untuk ekosistem dan struktur proyek.
- Tampilan perbandingan berdampingan dirancang khusus karena menjadi inti fitur kesesuaian dokumen.
- Antarmuka berbahasa Indonesia dengan istilah casemix/BPJS.

### 13.4 Alternatif
- **Laravel + MySQL/PostgreSQL** (dengan Livewire atau Inertia): layak jika tim berpengalaman di PHP, dan umum di lingkungan rumah sakit.
- **Vue (Nuxt) dengan PrimeVue:** layak jika tim lebih mengenal Vue; PrimeVue punya komponen tabel data yang lengkap.

Pilihan akhir mengikuti kemampuan tim yang akan membangunnya.
