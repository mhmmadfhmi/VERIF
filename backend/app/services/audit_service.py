from sqlalchemy.orm import Session
from app.models import AuditLog


def log_audit(
    db: Session,
    facility_id: int,
    action: str,
    resource_type: str,
    resource_id: str = "",
    detail: str = "",
    user_id: int | None = None,
    username: str = "system",
    ip_address: str = "",
) -> None:
    entry = AuditLog(
        facility_id=facility_id,
        user_id=user_id,
        username=username,
        action=action,
        resource_type=resource_type,
        resource_id=str(resource_id),
        detail=detail,
        ip_address=ip_address,
    )
    db.add(entry)
    db.commit()
