# Aplikasi Audit Klaim BPJS

Aplikasi web internal fasilitas kesehatan untuk mengaudit klaim BPJS (E-Klaim TXT, V-Claim Excel, dan Rekam Medis/Dokumen PDF) sebelum diajukan ke verifikator BPJS.

## Menjalankan Secara Lokal (Tanpa Docker)

1. **Backend (FastAPI + Python 3.13):**
   ```powershell
   backend\.venv\Scripts\uvicorn.exe app.main:app --app-dir backend --reload --port 8000
   ```
2. **Frontend (Next.js):**
   ```powershell
   cd frontend
   npm run dev
   ```
   Buka `http://localhost:3000`.

## Menjalankan via Docker Compose (PostgreSQL + Redis + Celery + MinIO)

```powershell
docker compose up --build
```

## Akun Demo (RBAC)
- **Verifikator (Rina):** `rina` / `casemix123`
- **Admin (dr. Budi):** `admin` / `admin123`
- **Viewer (Siti):** `viewer` / `viewer123`
