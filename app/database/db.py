"""مدیریت اتصال SQLite و Migrationها."""
from __future__ import annotations

import shutil
import sqlite3
from pathlib import Path


class DatabaseError(Exception):
    pass


MIGRATIONS: list[tuple[int, str]] = [
    (
        1,
        """
CREATE TABLE books (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    author TEXT,
    file_path TEXT NOT NULL UNIQUE,
    page_count INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    last_opened_at TEXT
);

CREATE TABLE book_pages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    book_id INTEGER NOT NULL REFERENCES books(id) ON DELETE CASCADE,
    page_number INTEGER NOT NULL,
    text TEXT NOT NULL DEFAULT '',
    has_text INTEGER NOT NULL DEFAULT 1,
    updated_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    UNIQUE(book_id, page_number)
);

CREATE TABLE reading_progress (
    book_id INTEGER PRIMARY KEY REFERENCES books(id) ON DELETE CASCADE,
    last_page INTEGER NOT NULL DEFAULT 1,
    zoom REAL NOT NULL DEFAULT 1.0,
    scroll REAL NOT NULL DEFAULT 0,
    current_chapter TEXT,
    study_seconds INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);

CREATE TABLE dictionary_sources (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    version TEXT,
    license TEXT,
    source_url TEXT,
    file_name TEXT,
    db_file TEXT NOT NULL UNIQUE,
    entry_count INTEGER NOT NULL DEFAULT 0,
    format TEXT,
    enabled INTEGER NOT NULL DEFAULT 1,
    imported_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);

CREATE TABLE dictionary_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    word TEXT NOT NULL,
    looked_up_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);

CREATE TABLE glossary_terms (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    book_id INTEGER NOT NULL REFERENCES books(id) ON DELETE CASCADE,
    english_term TEXT NOT NULL,
    lemma TEXT,
    persian_equivalent TEXT,
    definition TEXT,
    ipa TEXT,
    part_of_speech TEXT,
    example TEXT,
    context TEXT,
    page_number INTEGER,
    learning_status TEXT NOT NULL DEFAULT 'new',
    user_notes TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    UNIQUE(book_id, english_term)
);

CREATE TABLE translations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    book_id INTEGER NOT NULL REFERENCES books(id) ON DELETE CASCADE,
    page_number INTEGER,
    source_text TEXT NOT NULL,
    translation TEXT NOT NULL,
    terms_json TEXT,
    notes TEXT,
    scope TEXT NOT NULL DEFAULT 'selection',
    chapter TEXT,
    model TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);

CREATE TABLE user_translations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    book_id INTEGER NOT NULL REFERENCES books(id) ON DELETE CASCADE,
    page_number INTEGER,
    source_text TEXT NOT NULL,
    original_translation TEXT NOT NULL,
    revised_translation TEXT,
    status TEXT NOT NULL DEFAULT 'draft',
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);

CREATE TABLE translation_reviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_translation_id INTEGER NOT NULL REFERENCES user_translations(id) ON DELETE CASCADE,
    verdict TEXT,
    review_json TEXT NOT NULL,
    model TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);

CREATE TABLE notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    book_id INTEGER NOT NULL REFERENCES books(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    content TEXT NOT NULL DEFAULT '',
    note_type TEXT NOT NULL DEFAULT 'note',
    page_number INTEGER,
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);

CREATE TABLE summaries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    book_id INTEGER NOT NULL REFERENCES books(id) ON DELETE CASCADE,
    title TEXT,
    page_from INTEGER,
    page_to INTEGER,
    content TEXT NOT NULL,
    model TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);

CREATE TABLE formulas (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    book_id INTEGER NOT NULL REFERENCES books(id) ON DELETE CASCADE,
    page_number INTEGER,
    latex TEXT NOT NULL,
    description TEXT,
    context TEXT,
    user_notes TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);

CREATE TABLE ai_cache (
    cache_key TEXT PRIMARY KEY,
    task TEXT NOT NULL,
    model TEXT,
    result TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);

CREATE TABLE settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE bookmarks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    book_id INTEGER NOT NULL REFERENCES books(id) ON DELETE CASCADE,
    page_number INTEGER NOT NULL,
    label TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    UNIQUE(book_id, page_number)
);

CREATE TABLE vocabulary_reviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    term_id INTEGER NOT NULL REFERENCES glossary_terms(id) ON DELETE CASCADE,
    reviewed_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    result TEXT NOT NULL DEFAULT 'ok'
);

CREATE TABLE cloud_usage (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    provider TEXT,
    model TEXT,
    task TEXT,
    prompt_chars INTEGER NOT NULL DEFAULT 0,
    response_chars INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);

CREATE INDEX idx_glossary_book ON glossary_terms(book_id);
CREATE INDEX idx_translations_book ON translations(book_id);
CREATE INDEX idx_notes_book ON notes(book_id);
CREATE INDEX idx_formulas_book ON formulas(book_id);
CREATE INDEX idx_user_translations_book ON user_translations(book_id);
CREATE INDEX idx_dictionary_history_word ON dictionary_history(word);
""",
    ),
    (
        2,
        """
-- واژه‌نامه سه‌لایه: Global < Domain < Document
ALTER TABLE glossary_terms ADD COLUMN domain TEXT;
ALTER TABLE books ADD COLUMN domain TEXT;

CREATE TABLE domain_glossary (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    domain TEXT NOT NULL,
    english_term TEXT NOT NULL,
    persian_equivalent TEXT,
    definition TEXT,
    user_notes TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    UNIQUE(domain, english_term)
);

CREATE TABLE global_glossary (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    english_term TEXT NOT NULL UNIQUE,
    persian_equivalent TEXT,
    definition TEXT,
    domain TEXT,
    user_notes TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);

CREATE INDEX idx_domain_glossary_domain ON domain_glossary(domain);
""",
    ),
    (
        3,
        """
-- مرکز پردازش: هر عملیات دسته‌ای و وضعیت تک‌تک صفحات آن
CREATE TABLE processing_jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    book_id INTEGER NOT NULL REFERENCES books(id) ON DELETE CASCADE,
    source_file TEXT,
    page_start INTEGER NOT NULL,
    page_end INTEGER NOT NULL,
    job_kind TEXT NOT NULL DEFAULT 'batch_translate',
    status TEXT NOT NULL DEFAULT 'queued',
    model TEXT,
    output_dir TEXT,
    error TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    started_at TEXT,
    finished_at TEXT
);

CREATE TABLE processing_job_pages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id INTEGER NOT NULL REFERENCES processing_jobs(id) ON DELETE CASCADE,
    page_number INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'queued',
    chunks_total INTEGER NOT NULL DEFAULT 0,
    chunks_done INTEGER NOT NULL DEFAULT 0,
    chunks_failed INTEGER NOT NULL DEFAULT 0,
    translation_count INTEGER NOT NULL DEFAULT 0,
    error TEXT,
    updated_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    UNIQUE(job_id, page_number)
);

CREATE INDEX idx_processing_jobs_book ON processing_jobs(book_id);
CREATE INDEX idx_processing_job_pages_job ON processing_job_pages(job_id);
""",
    ),
]


class Database:
    """اتصال SQLite با Foreign Key فعال، WAL، Migration و پشتیبان‌گیری."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._conn: sqlite3.Connection | None = None
        try:
            self._connect()
        except sqlite3.DatabaseError as exc:
            raise DatabaseError(
                f"پایگاه داده قابل باز شدن نیست یا خراب است: {self.path} ({exc})"
            ) from exc

    @property
    def conn(self) -> sqlite3.Connection:
        if self._conn is None:
            raise DatabaseError("پایگاه داده بسته است")
        return self._conn

    def _connect(self) -> None:
        conn = sqlite3.connect(str(self.path), check_same_thread=False, timeout=15)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA journal_mode = WAL")
        self._conn = conn
        self._migrate()

    def _migrate(self) -> None:
        conn = self.conn
        conn.execute("CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL)")
        row = conn.execute("SELECT version FROM schema_version").fetchone()
        if row is None:
            conn.execute("INSERT INTO schema_version(version) VALUES (0)")
            conn.commit()
            current = 0
        else:
            current = int(row[0])
        for version, sql in MIGRATIONS:
            if version > current:
                script = f"BEGIN;\n{sql}\nUPDATE schema_version SET version = {version};\nCOMMIT;"
                try:
                    conn.executescript(script)
                except sqlite3.Error as exc:
                    conn.rollback()
                    raise DatabaseError(f"Migration نسخه {version} ناموفق بود: {exc}") from exc

    def schema_version(self) -> int:
        row = self.conn.execute("SELECT version FROM schema_version").fetchone()
        return int(row[0]) if row else 0

    def close(self) -> None:
        if self._conn is not None:
            try:
                self._conn.commit()
                self._conn.close()
            finally:
                self._conn = None

    def backup(self, destination: str | Path) -> Path:
        """پشتیبان‌گیری سازگار از دیتابیس با sqlite3 backup API."""
        dest = Path(destination)
        dest.parent.mkdir(parents=True, exist_ok=True)
        target = sqlite3.connect(str(dest))
        try:
            self.conn.backup(target)
        finally:
            target.close()
        return dest

    def restore(self, source: str | Path) -> None:
        """بازیابی از فایل پشتیبان. قبل از جایگزینی سلامت فایل بررسی می‌شود."""
        src = Path(source)
        if not src.exists():
            raise DatabaseError(f"فایل پشتیبان پیدا نشد: {src}")
        try:
            check = sqlite3.connect(str(src))
            try:
                result = check.execute("PRAGMA integrity_check").fetchone()
                tables = {
                    r[0]
                    for r in check.execute("SELECT name FROM sqlite_master WHERE type='table'")
                }
            finally:
                check.close()
        except sqlite3.DatabaseError as exc:
            raise DatabaseError(f"فایل پشتیبان معتبر نیست: {exc}") from exc
        if not result or result[0] != "ok":
            raise DatabaseError("فایل پشتیبان سالم نیست")
        if "books" not in tables:
            raise DatabaseError("فایل انتخاب‌شده دیتابیس این برنامه نیست")

        self.close()
        try:
            for suffix in ("-wal", "-shm"):
                side = Path(str(self.path) + suffix)
                if side.exists():
                    side.unlink()
            shutil.copyfile(src, self.path)
            self._connect()
        except (OSError, sqlite3.DatabaseError) as exc:
            raise DatabaseError(f"بازیابی ناموفق بود: {exc}") from exc
