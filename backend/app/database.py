from pathlib import Path
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import declarative_base, sessionmaker

from app.config import settings


def _prepare_sqlite_dir(url: str) -> None:
    if url.startswith("sqlite:///"):
        db_path = Path(url.replace("sqlite:///", "", 1))
        db_path.parent.mkdir(parents=True, exist_ok=True)


_prepare_sqlite_dir(settings.DATABASE_URL)

connect_args = (
    {"check_same_thread": False, "timeout": 30}
    if settings.DATABASE_URL.startswith("sqlite")
    else {}
)

engine = create_engine(
    settings.DATABASE_URL,
    connect_args=connect_args,
    pool_pre_ping=True,
)
if settings.DATABASE_URL.startswith("sqlite"):
    from sqlalchemy import event

    @event.listens_for(engine, "connect")
    def _set_sqlite_pragma(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA synchronous=NORMAL")
        cursor.execute("PRAGMA busy_timeout=30000")
        cursor.close()
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def ensure_schema_columns(target_engine=engine) -> None:
    """Safely add newly introduced columns to existing tables without losing data."""
    inspector = inspect(target_engine)
    existing_tables = set(inspector.get_table_names())
    dialect = target_engine.dialect.name

    def _sql_col_type(col) -> str:
        col_type_name = col.type.__class__.__name__.upper()
        if col_type_name in ("INTEGER", "BIGINTEGER", "SMALLINTEGER"):
            return "INTEGER"
        if col_type_name in ("FLOAT", "NUMERIC", "REAL"):
            return "FLOAT"
        if col_type_name == "BOOLEAN":
            return "BOOLEAN"
        if col_type_name == "JSON":
            return "TEXT" if dialect == "sqlite" else "JSON"
        if col_type_name == "TEXT":
            return "TEXT"
        length = getattr(col.type, "length", None) or 255
        return f"VARCHAR({length})"

    with target_engine.begin() as conn:
        for table_name, table in Base.metadata.tables.items():
            if table_name not in existing_tables:
                continue
            existing_cols = {c["name"] for c in inspector.get_columns(table_name)}
            for col in table.columns:
                if col.name not in existing_cols:
                    sql_type = _sql_col_type(col)
                    conn.execute(text(f"ALTER TABLE {table_name} ADD COLUMN {col.name} {sql_type}"))

        perf_indexes = [
            "CREATE INDEX IF NOT EXISTS ix_eklaim_fac_per ON eklaim_claim (facility_id, periode)",
            "CREATE INDEX IF NOT EXISTS ix_eklaim_fac_sep ON eklaim_claim (facility_id, no_sep)",
            "CREATE INDEX IF NOT EXISTS ix_vclaim_fac_per ON vclaim_visit (facility_id, periode)",
            "CREATE INDEX IF NOT EXISTS ix_vclaim_fac_sep ON vclaim_visit (facility_id, no_sep)",
            "CREATE INDEX IF NOT EXISTS ix_vclaim_fac_tgl ON vclaim_visit (facility_id, tgl_sep)",
            "CREATE INDEX IF NOT EXISTS ix_valres_fac_kat_per ON validation_result (facility_id, kategori, periode)",
            "CREATE INDEX IF NOT EXISTS ix_valres_fac_sep ON validation_result (facility_id, no_sep)",
            "CREATE INDEX IF NOT EXISTS ix_docmatch_fac_per ON document_match (facility_id, periode)",
            "CREATE INDEX IF NOT EXISTS ix_docmatch_fac_sep ON document_match (facility_id, no_sep)",
            "CREATE INDEX IF NOT EXISTS ix_mrcheck_fac_per ON medical_record_check (facility_id, periode)",
            "CREATE INDEX IF NOT EXISTS ix_mrcheck_fac_sep ON medical_record_check (facility_id, no_sep)",
        ]
        for idx_sql in perf_indexes:
            conn.execute(text(idx_sql))


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
