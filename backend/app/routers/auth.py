import time
from collections import defaultdict, deque
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Facility, User
from app.schemas import LoginRequest, TokenResponse, UserCreateIn, UserOut, UserUpdateIn
from app.security import create_access_token, get_current_user, hash_password, require_roles, verify_password
from app.services.audit_service import log_audit

router = APIRouter(prefix="/auth", tags=["Autentikasi"])
ALLOWED_ROLES = {"admin", "viewer"}
_FAILED_LOGINS: dict[str, deque] = defaultdict(deque)
_MAX_LOGIN_ATTEMPTS = 10
_LOGIN_WINDOW_SECONDS = 300


def _check_login_rate_limit(key: str) -> None:
    now = time.monotonic()
    q = _FAILED_LOGINS.get(key)
    if not q:
        return
    while q and now - q[0] > _LOGIN_WINDOW_SECONDS:
        q.popleft()
    if not q:
        _FAILED_LOGINS.pop(key, None)
        return
    if len(q) >= _MAX_LOGIN_ATTEMPTS:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Terlalu banyak percobaan login gagal. Coba lagi dalam beberapa menit.",
        )


@router.post("/login", response_model=TokenResponse)
def login(payload: LoginRequest, request: Request, db: Session = Depends(get_db)):
    client_ip = request.client.host if request.client else "unknown"
    clean_username = (payload.username or "").strip()
    rate_key = f"{client_ip}:{clean_username.lower()}"
    _check_login_rate_limit(rate_key)

    user = db.query(User).filter(User.username == clean_username, User.is_active == True).first()
    if not user or not verify_password(payload.password, user.hashed_password):
        _FAILED_LOGINS[rate_key].append(time.monotonic())
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Username atau kata sandi salah.",
        )

    _FAILED_LOGINS.pop(rate_key, None)

    facility = db.query(Facility).filter(Facility.id == user.facility_id).first()
    token = create_access_token({"sub": str(user.id), "role": user.role, "facility_id": user.facility_id})
    log_audit(
        db,
        facility_id=user.facility_id,
        action="LOGIN",
        resource_type="user",
        resource_id=str(user.id),
        detail=f"Pengguna {user.username} ({user.role}) masuk ke sistem",
        user_id=user.id,
        username=user.username,
        ip_address=request.client.host if request.client else "",
    )
    return TokenResponse(
        access_token=token,
        user=UserOut(
            id=user.id,
            username=user.username,
            email=user.email,
            nama_lengkap=user.nama_lengkap,
            jabatan=user.jabatan,
            role=user.role,
            facility_id=user.facility_id,
            facility_nama=facility.nama if facility else "",
        ),
    )


@router.get("/me", response_model=UserOut)
def get_me(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    facility = db.query(Facility).filter(Facility.id == current_user.facility_id).first()
    return UserOut(
        id=current_user.id,
        username=current_user.username,
        email=current_user.email,
        nama_lengkap=current_user.nama_lengkap,
        jabatan=current_user.jabatan,
        role=current_user.role,
        facility_id=current_user.facility_id,
        facility_nama=facility.nama if facility else "",
    )


@router.get("/users")
def list_users(
    current_user: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
):
    users = (
        db.query(User)
        .filter(User.facility_id == current_user.facility_id, User.role.in_(list(ALLOWED_ROLES)))
        .order_by(User.id.asc())
        .all()
    )
    return [
        {
            "id": u.id,
            "username": u.username,
            "email": u.email,
            "nama_lengkap": u.nama_lengkap,
            "jabatan": u.jabatan,
            "role": u.role,
            "is_active": u.is_active,
            "created_at": u.created_at.isoformat() if u.created_at else None,
        }
        for u in users
    ]


@router.post("/users", status_code=status.HTTP_201_CREATED)
def create_user(
    payload: UserCreateIn,
    request: Request,
    current_user: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
):
    role = (payload.role or "viewer").strip().lower()
    if role not in ALLOWED_ROLES:
        raise HTTPException(status_code=400, detail="Jenis user hanya boleh 'admin' atau 'viewer'.")

    username = payload.username.strip()
    email = payload.email.strip()
    if not username or not email or len(payload.password) < 8:
        raise HTTPException(status_code=400, detail="Username, email, dan kata sandi (minimal 8 karakter) wajib diisi.")

    if db.query(User).filter(User.username == username).first():
        raise HTTPException(status_code=400, detail=f"Username '{username}' sudah terdaftar.")
    if db.query(User).filter(User.email == email).first():
        raise HTTPException(status_code=400, detail=f"Email '{email}' sudah terdaftar.")

    new_user = User(
        facility_id=current_user.facility_id,
        username=username,
        email=email,
        nama_lengkap=payload.nama_lengkap.strip(),
        jabatan=payload.jabatan.strip() or ("Administrator" if role == "admin" else "Viewer"),
        hashed_password=hash_password(payload.password),
        role=role,
        is_active=True,
    )
    db.add(new_user)
    db.commit()
    db.refresh(new_user)

    log_audit(
        db,
        facility_id=current_user.facility_id,
        action="CREATE_USER",
        resource_type="user",
        resource_id=str(new_user.id),
        detail=f"Menambahkan user {new_user.username} dengan peran {new_user.role}",
        user_id=current_user.id,
        username=current_user.username,
        ip_address=request.client.host if request.client else "",
    )

    return {
        "id": new_user.id,
        "username": new_user.username,
        "email": new_user.email,
        "nama_lengkap": new_user.nama_lengkap,
        "jabatan": new_user.jabatan,
        "role": new_user.role,
        "is_active": new_user.is_active,
    }


@router.patch("/users/{user_id}")
def update_user(
    user_id: int,
    payload: UserUpdateIn,
    request: Request,
    current_user: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
):
    target = db.query(User).filter(
        User.id == user_id, User.facility_id == current_user.facility_id
    ).first()
    if not target:
        raise HTTPException(status_code=404, detail="Pengguna tidak ditemukan.")

    if payload.role is not None:
        role = payload.role.strip().lower()
        if role not in ALLOWED_ROLES:
            raise HTTPException(status_code=400, detail="Jenis user hanya boleh 'admin' atau 'viewer'.")
        if target.id == current_user.id and role != "admin":
            raise HTTPException(status_code=400, detail="Tidak dapat menurunkan peran akun sendiri.")
        target.role = role

    if payload.is_active is not None:
        if target.id == current_user.id and not payload.is_active:
            raise HTTPException(status_code=400, detail="Tidak dapat menonaktifkan akun yang sedang login.")
        target.is_active = payload.is_active

    if payload.nama_lengkap is not None and payload.nama_lengkap.strip():
        target.nama_lengkap = payload.nama_lengkap.strip()
    if payload.jabatan is not None:
        target.jabatan = payload.jabatan.strip()
    if payload.password:
        if len(payload.password) < 8:
            raise HTTPException(status_code=400, detail="Kata sandi minimal 8 karakter.")
        target.hashed_password = hash_password(payload.password)

    db.commit()
    log_audit(
        db,
        facility_id=current_user.facility_id,
        action="UPDATE_USER",
        resource_type="user",
        resource_id=str(target.id),
        detail=f"Memperbarui user {target.username} (role={target.role}, aktif={target.is_active})",
        user_id=current_user.id,
        username=current_user.username,
        ip_address=request.client.host if request.client else "",
    )
    return {
        "id": target.id,
        "username": target.username,
        "email": target.email,
        "nama_lengkap": target.nama_lengkap,
        "jabatan": target.jabatan,
        "role": target.role,
        "is_active": target.is_active,
    }


@router.delete("/users/{user_id}")
def delete_user(
    user_id: int,
    request: Request,
    current_user: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
):
    if user_id == current_user.id:
        raise HTTPException(status_code=400, detail="Tidak dapat menghapus akun yang sedang digunakan.")
    target = db.query(User).filter(
        User.id == user_id, User.facility_id == current_user.facility_id
    ).first()
    if not target:
        raise HTTPException(status_code=404, detail="Pengguna tidak ditemukan.")
    uname = target.username
    db.delete(target)
    db.commit()
    log_audit(
        db,
        facility_id=current_user.facility_id,
        action="DELETE_USER",
        resource_type="user",
        resource_id=str(user_id),
        detail=f"Menghapus user {uname}",
        user_id=current_user.id,
        username=current_user.username,
        ip_address=request.client.host if request.client else "",
    )
    return {"deleted": True, "id": user_id}
