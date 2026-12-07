import base64
import hashlib
import json
import os
import re
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

import bcrypt
import jwt
from cryptography.fernet import Fernet, InvalidToken
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.config import BASE_DIR, DEFAULT_INSECURE_JWT_SECRET, settings
from app.database import get_db

bearer_scheme = HTTPBearer(auto_error=False)
_RUNTIME_SECRETS: Optional[dict] = None


def _get_runtime_secrets() -> dict:
    """Load or generate per-installation random secrets instead of predictable defaults."""
    global _RUNTIME_SECRETS
    if _RUNTIME_SECRETS is not None:
        return _RUNTIME_SECRETS

    secrets_path = BASE_DIR / "data" / ".secrets.json"
    data: dict = {}
    if secrets_path.exists():
        try:
            data = json.loads(secrets_path.read_text(encoding="utf-8"))
        except Exception:
            data = {}

    changed = False
    if not data.get("jwt_secret"):
        data["jwt_secret"] = secrets.token_urlsafe(48)
        changed = True
    if not data.get("file_encryption_key"):
        data["file_encryption_key"] = Fernet.generate_key().decode("utf-8")
        changed = True

    if changed:
        secrets_path.parent.mkdir(parents=True, exist_ok=True)
        secrets_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        try:
            os.chmod(secrets_path, 0o600)
        except Exception:
            pass

    _RUNTIME_SECRETS = data
    return data


def get_jwt_secret() -> str:
    if settings.JWT_SECRET and settings.JWT_SECRET != DEFAULT_INSECURE_JWT_SECRET:
        return settings.JWT_SECRET
    return _get_runtime_secrets()["jwt_secret"]


def sanitize_filename(name: str, fallback: str = "file") -> str:
    """Strip path segments, quotes, and control characters from HTTP/storage filenames."""
    base = Path(str(name or "")).name
    cleaned = re.sub(r'[\x00-\x1f\x7f"\\/;<>:|?*]+', "_", base).strip(" ._")
    return (cleaned or fallback)[:150]


def sanitize_excel_cell(val: Any) -> Any:
    """Neutralize spreadsheet formula injection payloads (=, +, -, @, tab, CR)."""
    if not isinstance(val, str) or not val:
        return val
    first = val[0]
    if first in ("=", "+", "@", "\t", "\r"):
        return f"'{val}"
    if first == "-" and not re.fullmatch(r"-\d+(?:[.,]\d+)?", val.strip()):
        return f"'{val}"
    return val


def sanitize_excel_rows(rows: list[dict]) -> list[dict]:
    return [{k: sanitize_excel_cell(v) for k, v in r.items()} for r in rows]


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(plain_password: str, hashed_password: str) -> bool:
    try:
        return bcrypt.checkpw(plain_password.encode("utf-8"), hashed_password.encode("utf-8"))
    except Exception:
        return False


def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    to_encode = data.copy()
    expire = datetime.now(timezone.utc) + (
        expires_delta or timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    )
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, get_jwt_secret(), algorithm=settings.JWT_ALGORITHM)


def decode_access_token(token: str) -> dict:
    try:
        return jwt.decode(token, get_jwt_secret(), algorithms=[settings.JWT_ALGORITHM])
    except jwt.PyJWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token autentikasi tidak valid atau sudah kedaluwarsa.",
        ) from exc


def get_fernet() -> Fernet:
    if settings.FILE_ENCRYPTION_KEY:
        key_bytes = settings.FILE_ENCRYPTION_KEY.encode("utf-8")
    else:
        key_bytes = _get_runtime_secrets()["file_encryption_key"].encode("utf-8")
    return Fernet(key_bytes)


def _get_legacy_fernet() -> Fernet:
    digest = hashlib.sha256(settings.JWT_SECRET.encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt_and_save_file(raw_bytes: bytes, dest_path: Path) -> Path:
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    fernet = get_fernet()
    encrypted = fernet.encrypt(raw_bytes)
    dest_path.write_bytes(encrypted)
    return dest_path


def decrypt_file(src_path: Path) -> bytes:
    encrypted = src_path.read_bytes()
    try:
        return get_fernet().decrypt(encrypted)
    except InvalidToken:
        if not settings.FILE_ENCRYPTION_KEY:
            return _get_legacy_fernet().decrypt(encrypted)
        raise


def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    db: Session = Depends(get_db),
):
    from app.models import User

    token = credentials.credentials if credentials and credentials.credentials else None
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Autentikasi diperlukan. Silakan masuk terlebih dahulu.",
        )

    payload = decode_access_token(token)
    try:
        user_id = int(payload.get("sub"))
    except (TypeError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Payload token tidak valid.",
        ) from exc

    user = db.query(User).filter(User.id == user_id, User.is_active == True).first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Pengguna tidak ditemukan atau tidak aktif.",
        )
    return user


def require_roles(*allowed_roles: str):
    def _checker(current_user=Depends(get_current_user)):
        if current_user.role not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Akses ditolak. Peran '{current_user.role}' tidak memiliki izin untuk aksi ini.",
            )
        return current_user

    return _checker
