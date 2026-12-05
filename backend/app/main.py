from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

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


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)
    ensure_schema_columns(engine)
    db = SessionLocal()
    try:
        ensure_initial_seed(db)
    finally:
        db.close()
    yield


app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    description="API Audit Klaim BPJS (E-Klaim, V-Claim, Validasi Otomatis, Kelengkapan RM, Kesesuaian Dokumen)",
    lifespan=lifespan,
)

origins = [o.strip() for o in settings.CORS_ORIGINS.split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins or ["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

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
