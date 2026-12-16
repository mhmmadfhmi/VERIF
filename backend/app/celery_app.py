from celery import Celery
from app.config import settings

celery_app = Celery(
    "bpjs_audit",
    broker=settings.CELERY_BROKER_URL,
    backend=settings.CELERY_RESULT_BACKEND,
)

celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="Asia/Jakarta",
)


@celery_app.task(name="process_upload_batch_task")
def process_upload_batch_task(
    batch_id: int,
    custom_mapping: dict | None = None,
    auto_validate: bool = True,
    excel_password: str = "",
):
    from app.database import SessionLocal
    from app.services.batch_processor import process_upload_batch

    db = SessionLocal()
    try:
        return process_upload_batch(
            db,
            batch_id,
            custom_mapping=custom_mapping,
            auto_validate=auto_validate,
            excel_password=excel_password,
        )
    finally:
        db.close()
