# DESIGN.md — Sistem Identitas Visual Aplikasi Audit Klaim BPJS

**Produk:** Aplikasi Audit Klaim BPJS (Pra-Pengajuan)  
**Institusi:** RSUD Sultan Suriansyah (Casemix Internal & Manajemen Faskes)  
**Design Read:** Aplikasi kerja verifikasi data klaim JKN dan rekam medis klinis untuk petugas casemix dan manajemen rumah sakit, dalam gaya workbench klinis-institusional yang tenang, presisi, dan mudah dipindai.  
**Dial:** `ENERGY 1 / RHYTHM 2 / MOTION 1`

> **Alasan Dial (R-31):**
> - **ENERGY 1 (Tenang & Otoritatif):** Verifikator casemix membaca ratusan baris SEP, kode ICD-10/ICD-9-CM, dan angka rupiah setiap hari; antarmuka harus menenangkan mata dan menonjolkan penyimpangan data, bukan bersaing mencari perhatian.
> - **RHYTHM 2 (Terstruktur dengan Variasi Fungsional):** Halaman data menggunakan grid workbench yang konsisten, dengan variasi komposisi yang disengaja antara ringkasan KPI, area dropzone unggah, dan panel perbandingan berdampingan pada halaman kesesuaian dokumen.
> - **MOTION 1 (Minimal & Fungsional):** Hanya transisi hover, focus, dan status aktif/loading yang nyata; tanpa animasi dekoratif atau loop tak berujung yang mengganggu konsentrasi audit.

---

## 1. Identitas & Motif Visual

- **Karakter Produk:** Meja kerja (*workbench*) verifikasi klaim kesehatan internal rumah sakit. Menggabungkan ketegasan dokumen resmi JKN/BPJS dengan keterbacaan tabel berdensitas tinggi.
- **Motif Identitas (*Identity Motif*):** **Pasangan Kode-ke-Nilai (*Code-to-Value Pairing*)** — nomor identitas klinis (`No. SEP`, `No. RM`, `ICD-10`, `ICD-9-CM`, `INA-CBG`) selalu disajikan dalam huruf monospace `tabular-nums` berlabel jelas, dipasangkan langsung dengan status verifikasi yang tegas (ikon + teks, tidak pernah warna saja).
- **Tema Bawaan:** Light Mode sebagai tema utama (R-21). Petugas casemix bekerja di ruang administrasi rumah sakit bersama dokumen cetak/PDF rekam medis putih dan spreadsheet Excel; latar terang meminimalkan silau dan kontras kejut saat berpindah antara pratinjau PDF dan tabel audit.

---

## 2. Palet Warna (Core + Semantic Tokens)

Mengacu pada aturan batas palet aktif (R-29: maksimal 2-3 warna inti + 1 aksen di luar netral) dan standar kontras WCAG AA (R-25: minimal `4.5:1` teks normal, `3:1` teks besar 18px+ & batas komponen UI).

### A. Warna Inti & Permukaan Netral

| Token | Hex | Peran | Rasio Kontras & Catatan (R-25 / R-31) |
|---|---|---|---|
| `bg-canvas` (`slate-50`) | `#F8FAFC` | Latar utama kanvas kerja | Memisahkan kartu putih dari kanvas tanpa garis berat. |
| `bg-surface` (`white`) | `#FFFFFF` | Permukaan kartu, tabel, modal, sidebar | Permukaan kerja bersih agar teks klinis dan PDF terbaca tajam. |
| `bg-subtle` (`slate-100`) | `#F1F5F9` | Header tabel, hover baris, area info pasif | Membedakan kepala tabel dan baris zebra/hover secara halus. |
| `border-default` (`slate-200`) | `#E2E8F0` | Garis pemisah kartu, tabel, dan sekat | Batas struktural tenang untuk kepadatan informasi tinggi. |
| `border-input` (`slate-300`) | `#CBD5E1` | Batas input form, select, tombol sekunder | Menjamin tepi kontrol form terlihat jelas di atas permukaan putih. |
| `text-primary` (`slate-900`) | `#0F172A` | Judul halaman, nilai utama, No. SEP, angka KPI | Kontras ~17.8:1 di atas putih untuk pembacaan cepat bebas lelah. |
| `text-body` (`slate-700`) | `#334155` | Teks isi tabel, label form, deskripsi | Kontras >9:1 di atas putih dan `slate-50`. |
| `text-muted` (`slate-600` / `slate-500`) | `#475569` / `#64748B` | Subjudul, metadata pendukung, keterangan kolom | `#64748B` (4.76:1 di putih, 4.55:1 di `slate-50`) adalah **batas paling terang** untuk teks normal di atas putih/slate-50. **Dilarang** memakai `slate-400` (`#94A3B8`, 2.56:1) untuk teks atau label yang harus dibaca. |

### B. Warna Brand & Aksen Tunggal (Institutional BPJS Emerald-Teal)

Digunakan sebagai identitas institusional layanan JKN dan penanda aksi primer/fokus aktif (bukan warna biru-ungu generik AI):

| Token | Hex | Peran | Catatan Kontras |
|---|---|---|---|
| `bpjs-600` (Aksen Utama) | `#0A7854` | Tombol CTA primer, item navigasi aktif, focus ring, highlight rentang tanggal | Teks putih di atas `#0A7854` = **5.49:1** (Lulus WCAG AA normal). |
| `bpjs-700` (Aksen Gelap) | `#085F43` | Hover CTA primer, panel merek login, teks kode ICD-10 utama | Teks putih = **7.70:1**; di atas `#FFFFFF` = **7.70:1**; di atas `#EEFAF6` = **7.20:1**. |
| `bpjs-900` (Aksen Pekat) | `#063B2A` | Teks di atas banner informasi `bpjs-50` | Menjaga keterbacaan maksimum pada alert/banner bernuansa hijau. |
| `bpjs-100` / `bpjs-50` | `#D6F2E8` / `#EEFAF6` | Latar aktif sub-menu, baris terpilih, badge peran | Latar lembut penanda seleksi tanpa mengganggu teks utama. |

> **Aturan Konsistensi Palet:** Komponen seperti `DateRangePicker`, tombol `Export Excel`, dan tautan aksi primer **wajib** memakai skala `bpjs-*` atau netral `slate-*`. **Hindari** mencampur warna sekunder acak seperti `blue-600` atau `emerald-600` (`#059669`, rasio putih hanya 3.77:1 -> gagal AA teks normal) pada tombol primer.

### C. Warna Semantik Status Audit (Hanya untuk Makna Klinis/Validasi)

Warna semantik dicadangkan **eksklusif** untuk tingkat keparahan temuan dan status kelengkapan dokumen, selalu dipasangkan dengan label teks/ikon:

- **Kritis / Gagal / Tidak Sesuai:** `rose-700` (`#BE123C`) di atas `rose-50` (`#FFF1F2`) / border `rose-300`.
- **Tinggi / Peringatan:** `orange-800` (`#9A3412`) di atas `orange-50` (`#FFF7ED`) / border `orange-300`.
- **Sedang / Tidak Lengkap / Parsial:** `amber-800` (`#92400E`) di atas `amber-50` (`#FFFBEB`) / border `amber-300`.
- **Sesuai / Lengkap / Selesai:** `emerald-800` (`#065F46`) atau `bpjs-700` (`#085F43`) di atas `emerald-50` / `bpjs-50`.
- **Ditinjau / Proses / Info:** `sky-800` (`#075985`) di atas `sky-50` (`#F0F9FF`) / border `sky-200`.
- **Baru / Netral / Diabaikan:** `slate-700` (`#334155`) di atas `slate-100` (`#F1F5F9`) — jangan gunakan `text-slate-500` di atas `bg-slate-100` (rasio 4.34:1 < 4.5:1).

---

## 3. Tipografi

- **Jenis Huruf Antarmuka (Sans):** `Inter`, `ui-sans-serif`, `system-ui`, `sans-serif`.  
  *Alasan (R-06):* `Inter` memiliki tinggi-x besar, pemisahan karakter yang jelas untuk bahasa Indonesia formal, dan keterbacaan tinggi pada ukuran tabel `12px-14px`.
- **Jenis Huruf Data Teknis (Mono):** `ui-monospace`, `SFMono-Regular`, `Menlo`, `Consolas`, `monospace` disertai `tabular-nums`.  
  *Alasan (R-06):* Wajib untuk kolom yang membutuhkan pemindaian vertikal karakter demi karakter (`No. SEP` 19 digit, `No. Kartu` 13 digit, `No. RM`, `ICD-10`, `ICD-9-CM`, `INA-CBG`, dan nominal Rupiah). Dilarang memakai monospace untuk judul halaman atau teks naratif.

### Skala Tipografi Fungsional

| Peran | Ukuran & Berat | Penggunaan |
|---|---|---|
| Judul Halaman (`h1`) | `22px-24px` (`text-xl sm:text-2xl`), `font-bold`, `tracking-tight`, `slate-900` | Judul utama per halaman kerja (1 `<h1>` per halaman). |
| Judul Seksi / Panel (`h2`) | `16px-18px` (`text-base sm:text-lg`), `font-bold`, `slate-900` | Header modal/drawer, bagian ringkasan, judul panel perbandingan. |
| Judul Kartu / Sub-seksi (`h3`) | `14px` (`text-sm`), `font-bold`, `slate-900` | Judul grafik, judul kartu temuan validasi, blok detail RM. |
| Teks Tabel & Form (`body`) | `13px-14px` (`text-sm`), `font-normal`/`medium`, `slate-700` | Input form, sel tabel utama, pesan penjelasan temuan. |
| Label Kolom & Metadata (`meta`) | `12px` (`text-xs`), `font-semibold`, `slate-600` | Header tabel (`<th>`), label `<dt>` detail klaim, tanggal, keterangan. |
| Angka KPI & Nominal Utama | `20px-30px` (`text-xl`–`text-3xl`), `font-bold`, `tabular-nums` | Nilai klaim INA-CBG, jumlah temuan, total klaim. |

> **Aturan Keterbacaan:** Hindari ukuran teks di bawah `11px` (`text-[10px]` terlalu kecil untuk audit berjam-jam), dan hindari `uppercase` dengan `tracking-widest` yang lebar pada judul seksi; gunakan `uppercase` sebatas pada header kolom tabel atau label kategori mikro (`text-xs tracking-wide`).

---

## 4. Gaya Tabel, Kartu & Elevasi

### A. Kartu (*Cards*)
- **Permukaan Datar Matte (R-12):** Gunakan `rounded-xl` (`12px`), `border border-slate-200`, `bg-white`, dan `shadow-sm` tipis atau tanpa bayangan. Bayangan besar (`shadow-xl`, `shadow-2xl`) dicadangkan **hanya** untuk elemen mengambang di atas konten: popover `DateRangePicker`, panel drawer geser kanan, dan modal dialog.
- **Hierarki Kartu (R-14):**
  1. **Kartu KPI / Metrik:** Ringkas, angka besar `tabular-nums` di kiri, ikon relevan di kanan, maksimal 2 baris konteks di bawahnya.
  2. **Kartu Kontrol / Filter:** Padding lebih padat (`p-3.5 sm:p-4`), satu baris fleksibel pada desktop dan tersusun rapi pada mobile.
  3. **Kartu Temuan / Kasus Audit:** Menempatkan status + kode aturan + SEP di baris atas, judul dan penjelasan klinis di tengah, serta kotak saran perbaikan dan tombol tindak lanjut terpisah jelas.

### B. Tabel Data Kerja (*Workbench Tables*)
- **Header Lengket (*Sticky Header*):** `bg-slate-50`, `border-b border-slate-200`, teks `text-xs font-semibold uppercase tracking-wide text-slate-600`. Kolom yang bisa diurutkan wajib memiliki `<button>` di dalam `<th>` dengan indikator `aria-sort`.
- **Baris & Sel:** Pemisah `divide-y divide-slate-100`, padding `px-4 py-2.5` hingga `py-3` (kepadatan tinggi namun lega dipindai), perataan vertikal `align-top` untuk sel multi-baris (kode ICD + deskripsi).
- **Perataan Kolom:** Teks rata kiri; kode/tanggal rata kiri dalam `font-mono tabular-nums`; angka kuantitas dan nominal Rupiah **rata kanan** (`text-right tabular-nums`); kolom aksi rata kanan.
- **Interaksi Baris:** Jika baris dapat diklik untuk membuka panel detail, baris atau sel utamanya harus dapat diakses melalui keyboard (`Enter`/`Space` atau tombol eksplisit `"Detail"`) dan memiliki hover `hover:bg-bpjs-50/60`.
- **Responsivitas Tabel (R-03):** Kontainer tabel memakai `overflow-x-auto` agar tidak memicu horizontal scroll pada seluruh halaman, serta tetap nyaman pada layar tablet/mobile.

### C. Konsistensi Radius (R-11)
- **Kontainer/Kartu/Modal:** `rounded-xl` (`12px`) atau `rounded-2xl` (`16px` khusus modal utama).
- **Tombol, Input, Select, Item Sidebar:** `rounded-lg` (`8px`).
- **Tag Kode Teknis (`ICD-10`, `ICD-9`, `No. RM`, `Kode Aturan`):** `rounded-md` (`6px`).
- **Badge Status & Keparahan:** `rounded-full` (dicadangkan khusus untuk status/keparahan agar tidak tertukar dengan tombol atau tag kode).

---

## 5. Hierarki Tombol & Affordance Interaktif

1. **Primary CTA (`bg-bpjs-600 text-white hover:bg-bpjs-700`):** Maksimal 1 aksi utama per layar atau per grup aksi (mis. `Masuk`, `Validasi Ulang`, `Cari`, `Simpan Aturan`, `Unggah & Validasi`).
2. **Secondary Action (`border border-slate-300 bg-white text-slate-700 hover:bg-slate-50`):** Aksi pendukung seperti `Ekspor Laporan`, `Refresh`, `Batal`, `Impor / Cari Kamus ICD`.
3. **Contextual / Accent Secondary (`border border-bpjs-600 bg-white text-bpjs-700 hover:bg-bpjs-50`):** Aksi alur alternatif yang penting (mis. `Muat Data Simulasi`, buka kamus).
4. **Ghost / Tertiary (`text-slate-600 hover:bg-slate-100 hover:text-slate-900`):** Tombol tutup (`X`), tombol reset ringan, atau navigasi collapse sidebar.
5. **Destructive Action (`border border-rose-300 bg-rose-50 text-rose-700 hover:bg-rose-100`):** Hapus user, hapus aturan, bersihkan riwayat unggahan.

### Aturan Aksesibilitas & Target Sentuh (R-03, R-32, R-39)
- **Cursor:** Aturan CSS global di `@layer base` wajib menetapkan `cursor: pointer` untuk semua elemen interaktif aktif dan `cursor: not-allowed` untuk `:disabled`.
- **Focus Indicator:** Dilarang `focus:outline-none` tanpa pengganti. Gunakan `focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-bpjs-600 focus-visible:ring-offset-1` (kontras >= 3:1).
- **Touch Target:** Pada breakpoint mobile (`< 768px`), setiap tombol/tautan interaktif minimal `min-h-[44px]` (atau area sentuh >= 44x44px) dengan jarak antar tombol minimal `8px` (`gap-2`).
- **Accessible Name & Label:** Setiap tombol ikon wajib memiliki `aria-label`; setiap `<input>`/`<select>`/`<textarea>` wajib terhubung ke `<label htmlFor>` atau `aria-label`.

---

## 6. Kepadatan Informasi & Kelengkapan State

- **Prinsip Kepadatan (*Information Density*):**
  - **Tampilan Tabel / Daftar:** Maksimal 2 baris data per sel (baris 1: identitas/nilai primer bold; baris 2: metadata sekunder `text-xs text-slate-600`).
  - **Panel Detail & Perbandingan (`Kesesuaian Dokumen`, `Rekam Medis`, Drawer `E-Klaim`/`V-Claim`):** Gunakan grid `dl/dt/dd` 2 hingga 4 kolom dengan label `dt` kontras >= 4.5:1 (`text-slate-600`) dan nilai `dd` tegas (`text-slate-900 font-semibold`).
  - **Sinyal Tanpa Em Dash (R-02):** Gunakan titik tengah (`•`), titik dua (`:`), koma, atau kurung sebagai pemisah metadata—jangan gunakan karakter em dash (`—`).
  - **Tanpa Ikon AI Generik & Emoji (R-04):** Hindari ikon dekoratif `Sparkles` untuk onboarding atau fitur medis; gunakan ikon klinis/dokumen yang relevan (`ClipboardCheck`, `FileCheck2`, `Cpu`/`Wand2` atau ikon teks/kode yang jelas bila merujuk pemrosesan otomatis).
- **Tiga State Wajib pada Setiap Tampilan Data (R-27):**
  1. **Loading State:** Indikator memuat yang menyebutkan data apa yang sedang diambil (skeleton atau teks status terpusat).
  2. **Empty State:** Menjelaskan penyebab kosong (belum ada filter vs data memang kosong) dan 1 langkah lanjutan yang jelas.
  3. **Error State:** Menangkap `isError` pada seluruh `useQuery` dan kegagalan `fetch` (termasuk ekspor file), menampilkan pesan penyebab yang terbaca serta tombol `Coba Lagi`.
