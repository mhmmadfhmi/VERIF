from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware

from app.config import settings
from app.database import Base, SessionLocal, engine, ensure_schema_columns
from app.routers import (
    auth,
    document_matches,
    eklaim,
    koding,
    medical_records,
    reports,
    uploads,
    validations,
    vclaim,
)
from app.services.seed_service import ensure_initial_seed
from app.services.batch_processor import resume_incomplete_upload_batches


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)
    ensure_schema_columns(engine)
    db = SessionLocal()
    try:
        ensure_initial_seed(db)
    finally:
        db.close()
    # A backend restart while a file was being processed leaves batches at
    # "diproses" forever. Resume them from their last saved stage.
    try:
        resume_incomplete_upload_batches()
    except Exception:
        pass
    yield


app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    description="API Audit Klaim BPJS (E-Klaim, V-Claim, Validasi Otomatis, Kelengkapan RM, Kesesuaian Dokumen)",
    lifespan=lifespan,
)

origins = [o.strip() for o in settings.CORS_ORIGINS.split(",") if o.strip() and o.strip() != "*"]
app.add_middleware(GZipMiddleware, minimum_size=1000)
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins or ["http://localhost:3000"],
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
    max_age=3600,
)


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault("Cache-Control", "no-store")
    return response

app.include_router(auth.router)
app.include_router(uploads.router)
app.include_router(eklaim.router)
app.include_router(vclaim.router)
app.include_router(validations.router)
app.include_router(medical_records.router)
app.include_router(koding.router)
app.include_router(document_matches.router)
app.include_router(reports.router)


@app.get("/health")
def health_check():
    return {"status": "ok", "app": settings.APP_NAME, "version": settings.APP_VERSION}
