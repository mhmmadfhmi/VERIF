from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_INSECURE_JWT_SECRET = "dev-secret-key-audit-klaim-bpjs-2026-change-in-prod"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(str(BASE_DIR / ".env"), ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_NAME: str = "Aplikasi Audit Klaim BPJS"
    APP_VERSION: str = "1.0.0"
    DATABASE_URL: str = f"sqlite:///{(BASE_DIR / 'data' / 'bpjs_audit.db').as_posix()}"
    UPLOAD_DIR: str = str(BASE_DIR / "data" / "encrypted_uploads")
    MAX_UPLOAD_SIZE_MB: int = 50
    JWT_SECRET: str = DEFAULT_INSECURE_JWT_SECRET
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 720
    FILE_ENCRYPTION_KEY: str = ""
    USE_CELERY: bool = False
    CELERY_BROKER_URL: str = "redis://localhost:6379/0"
    CELERY_RESULT_BACKEND: str = "redis://localhost:6379/1"
    CORS_ORIGINS: str = "http://localhost:3000,http://127.0.0.1:3000"
    AI_API_KEY: str = ""
    AI_BASE_URL: str = "https://router.ariaseta.com/v1"
    AI_MODEL: str = "deepseek-v4.1-flash-1017"
    AI_TIMEOUT_SECONDS: int = 90
    AI_BATCH_SIZE: int = 12


settings = Settings()
