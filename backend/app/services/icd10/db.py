"""SQLite schema and thread-safe connection helpers for the bundled WHO ICD-10 dictionary."""

from pathlib import Path
import sqlite3
import threading

DEFAULT_DB_PATH = Path(__file__).resolve().parents[3] / "data" / "icd10.db"

_THREAD_LOCAL = threading.local()

SCHEMA_SQL = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS dictionary_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS chapter (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nomor TEXT NOT NULL UNIQUE,
    judul TEXT NOT NULL,
    rentang_kode TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS block (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chapter_id INTEGER NOT NULL REFERENCES chapter(id) ON DELETE CASCADE,
    rentang TEXT NOT NULL UNIQUE,
    judul TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS category (
    kode_3 TEXT PRIMARY KEY,
    judul TEXT NOT NULL,
    block_id INTEGER NOT NULL REFERENCES block(id) ON DELETE CASCADE,
    halaman_pdf INTEGER
);

CREATE TABLE IF NOT EXISTS code (
    kode TEXT PRIMARY KEY,
    kategori_3 TEXT NOT NULL REFERENCES category(kode_3) ON DELETE CASCADE,
    judul TEXT NOT NULL,
    parent TEXT,
    includes_text TEXT DEFAULT '',
    excludes_text TEXT DEFAULT '',
    catatan TEXT DEFAULT '',
    dagger INTEGER NOT NULL DEFAULT 0,
    asterisk INTEGER NOT NULL DEFAULT 0,
    paired_code TEXT DEFAULT '',
    halaman_pdf INTEGER
);

CREATE TABLE IF NOT EXISTS code_excludes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kode_sumber TEXT NOT NULL REFERENCES code(kode) ON DELETE CASCADE,
    kode_atau_rentang_dikecualikan TEXT NOT NULL,
    teks_asli TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS index_term (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    main_term_id INTEGER,
    parent_id INTEGER REFERENCES index_term(id) ON DELETE CASCADE,
    level INTEGER NOT NULL DEFAULT 0,
    teks TEXT NOT NULL,
    kode_ref TEXT DEFAULT '',
    kode_alt_dagger TEXT DEFAULT '',
    see TEXT DEFAULT '',
    see_also TEXT DEFAULT '',
    halaman_pdf INTEGER
);

CREATE INDEX IF NOT EXISTS idx_index_term_parent ON index_term(parent_id);
CREATE INDEX IF NOT EXISTS idx_index_term_main ON index_term(main_term_id);

CREATE VIRTUAL TABLE IF NOT EXISTS index_term_fts USING fts5(
    teks,
    content='index_term',
    content_rowid='id',
    tokenize='unicode61'
);

CREATE TRIGGER IF NOT EXISTS index_term_ai AFTER INSERT ON index_term BEGIN
    INSERT INTO index_term_fts(rowid, teks) VALUES (new.id, new.teks);
END;

CREATE TRIGGER IF NOT EXISTS index_term_ad AFTER DELETE ON index_term BEGIN
    INSERT INTO index_term_fts(index_term_fts, rowid, teks) VALUES('delete', old.id, old.teks);
END;

CREATE TRIGGER IF NOT EXISTS index_term_au AFTER UPDATE ON index_term BEGIN
    INSERT INTO index_term_fts(index_term_fts, rowid, teks) VALUES('delete', old.id, old.teks);
    INSERT INTO index_term_fts(rowid, teks) VALUES (new.id, new.teks);
END;

CREATE TABLE IF NOT EXISTS ai_cache (
    text_hash TEXT PRIMARY KEY,
    raw_text TEXT NOT NULL,
    lead_term TEXT NOT NULL,
    modifiers_json TEXT NOT NULL,
    normalized_text TEXT NOT NULL,
    confidence REAL NOT NULL,
    provider TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""


def get_connection(db_path: Path = DEFAULT_DB_PATH) -> sqlite3.Connection:
    """Open a SQLite connection with row factory and busy timeout enabled."""
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=30.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=30000")
    return conn


def init_db(db_path: Path = DEFAULT_DB_PATH) -> sqlite3.Connection:
    """Initialize schema if missing and return the connection."""
    conn = get_connection(db_path)
    has_meta = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='dictionary_meta'"
    ).fetchone()
    if not has_meta:
        conn.executescript(SCHEMA_SQL)
        conn.commit()
    return conn


def get_thread_connection(db_path: Path = DEFAULT_DB_PATH) -> sqlite3.Connection:
    """Return a cached per-thread connection for FastAPI worker threads."""
    resolved = str(Path(db_path).resolve())
    cache = getattr(_THREAD_LOCAL, "conns", None)
    if cache is None:
        cache = {}
        _THREAD_LOCAL.conns = cache
    conn = cache.get(resolved)
    if conn is None:
        conn = init_db(Path(resolved))
        cache[resolved] = conn
    return conn


def reset_dictionary_tables(conn: sqlite3.Connection) -> None:
    """Clear dictionary tables before importing a new PDF or seed."""
    conn.execute("PRAGMA foreign_keys = OFF")
    conn.executescript(
        """
        DROP TRIGGER IF EXISTS index_term_ai;
        DROP TRIGGER IF EXISTS index_term_ad;
        DROP TRIGGER IF EXISTS index_term_au;
        DELETE FROM code_excludes;
        DELETE FROM index_term;
        DELETE FROM index_term_fts;
        DELETE FROM code;
        DELETE FROM category;
        DELETE FROM block;
        DELETE FROM chapter;
        DELETE FROM dictionary_meta;
        """
    )
    conn.executescript(SCHEMA_SQL)
    conn.commit()
