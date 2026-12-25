"""لایه دسترسی به داده. همه کوئری‌های SQL در همین فایل متمرکز است."""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from .db import Database

GLOSSARY_FIELDS = (
    "english_term",
    "lemma",
    "persian_equivalent",
    "definition",
    "ipa",
    "part_of_speech",
    "example",
    "context",
        "page_number",
    "learning_status",
    "user_notes",
    "domain",
)

TERM_LAYER_FIELDS = ("english_term", "persian_equivalent", "definition", "user_notes", "domain")

def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _row(row) -> dict[str, Any] | None:
    return dict(row) if row is not None else None


class Repository:
    def __init__(self, db: Database):
        self.db = db

    # ------------------------------------------------------------------ settings
    def get_setting(self, key: str, default: Any = None) -> Any:
        row = self.db.conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        if row is None:
            return default
        try:
            return json.loads(row["value"])
        except (TypeError, ValueError):
            return row["value"]

    def set_setting(self, key: str, value: Any) -> None:
        with self.db.conn:
            self.db.conn.execute(
                "INSERT INTO settings(key, value) VALUES(?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, json.dumps(value, ensure_ascii=False)),
            )

    # --------------------------------------------------------------------- books
    def upsert_book(self, title: str, author: str | None, file_path: str, page_count: int) -> int:
        conn = self.db.conn
        row = conn.execute("SELECT id FROM books WHERE file_path = ?", (file_path,)).fetchone()
        now = _now()
        with conn:
            if row:
                book_id = int(row["id"])
                conn.execute(
                    "UPDATE books SET title = ?, author = ?, page_count = ?, last_opened_at = ? WHERE id = ?",
                    (title, author, page_count, now, book_id),
                )
            else:
                cur = conn.execute(
                    "INSERT INTO books(title, author, file_path, page_count, last_opened_at) "
                    "VALUES(?, ?, ?, ?, ?)",
                    (title, author, file_path, page_count, now),
                )
                book_id = int(cur.lastrowid)
            conn.execute(
                "INSERT OR IGNORE INTO reading_progress(book_id, last_page) VALUES(?, 1)",
                (book_id,),
            )
        return book_id

    def get_book(self, book_id: int) -> dict[str, Any] | None:
        return _row(self.db.conn.execute("SELECT * FROM books WHERE id = ?", (book_id,)).fetchone())

    def get_book_by_path(self, file_path: str) -> dict[str, Any] | None:
        return _row(
            self.db.conn.execute("SELECT * FROM books WHERE file_path = ?", (file_path,)).fetchone()
        )

    def list_books(self) -> list[dict[str, Any]]:
        rows = self.db.conn.execute(
            """
            SELECT b.*, p.last_page, p.study_seconds, p.current_chapter,
                   p.updated_at AS progress_updated_at,
                   (SELECT COUNT(*) FROM glossary_terms g WHERE g.book_id = b.id) AS vocab_count,
                   (SELECT COUNT(*) FROM translations t WHERE t.book_id = b.id) AS translation_count,
                   (SELECT COUNT(*) FROM notes n WHERE n.book_id = b.id) AS note_count
            FROM books b
            LEFT JOIN reading_progress p ON p.book_id = b.id
            ORDER BY COALESCE(b.last_opened_at, b.created_at) DESC, b.id DESC
            """
        ).fetchall()
        return [dict(r) for r in rows]

    def delete_book(self, book_id: int) -> None:
        with self.db.conn:
            self.db.conn.execute("DELETE FROM books WHERE id = ?", (book_id,))

    def touch_book(self, book_id: int) -> None:
        with self.db.conn:
            self.db.conn.execute("UPDATE books SET last_opened_at = ? WHERE id = ?", (_now(), book_id))

    # --------------------------------------------------------------------- pages
    def save_page_text(
        self, book_id: int, page_number: int, text: str, has_text: bool = True
    ) -> None:
        with self.db.conn:
            self.db.conn.execute(
                """
                INSERT INTO book_pages(book_id, page_number, text, has_text, updated_at)
                VALUES(?, ?, ?, ?, ?)
                ON CONFLICT(book_id, page_number) DO UPDATE SET
                    text = excluded.text, has_text = excluded.has_text, updated_at = excluded.updated_at
                """,
                (book_id, page_number, text, 1 if has_text else 0, _now()),
            )

    def get_page_text(self, book_id: int, page_number: int) -> str | None:
        row = self.db.conn.execute(
            "SELECT text FROM book_pages WHERE book_id = ? AND page_number = ?",
            (book_id, page_number),
        ).fetchone()
        return row["text"] if row else None

    # ------------------------------------------------------------------ progress
    def get_progress(self, book_id: int) -> dict[str, Any]:
        row = self.db.conn.execute(
            "SELECT * FROM reading_progress WHERE book_id = ?", (book_id,)
        ).fetchone()
        if row is None:
            return {"book_id": book_id, "last_page": 1, "zoom": 1.0, "scroll": 0.0, "current_chapter": None, "study_seconds": 0}
        return dict(row)

    def save_progress(
        self,
        book_id: int,
        last_page: int,
        zoom: float = 1.0,
        scroll: float = 0.0,
        current_chapter: str | None = None,
    ) -> None:
        with self.db.conn:
            self.db.conn.execute(
                """
                INSERT INTO reading_progress(book_id, last_page, zoom, scroll, current_chapter, updated_at)
                VALUES(?, ?, ?, ?, ?, ?)
                ON CONFLICT(book_id) DO UPDATE SET
                    last_page = excluded.last_page,
                    zoom = excluded.zoom,
                    scroll = excluded.scroll,
                    current_chapter = COALESCE(excluded.current_chapter, reading_progress.current_chapter),
                    updated_at = excluded.updated_at
                """,
                (book_id, last_page, zoom, scroll, current_chapter, _now()),
            )

    def add_study_seconds(self, book_id: int, seconds: int) -> None:
        if seconds <= 0:
            return
        with self.db.conn:
            self.db.conn.execute(
                "UPDATE reading_progress SET study_seconds = study_seconds + ? WHERE book_id = ?",
                (int(seconds), book_id),
            )
            self.db.conn.execute(
                "UPDATE reading_progress SET updated_at = ? WHERE book_id = ?", (_now(), book_id)
            )

    # ----------------------------------------------------------------- bookmarks
    def toggle_bookmark(self, book_id: int, page_number: int, label: str | None = None) -> bool:
        conn = self.db.conn
        row = conn.execute(
            "SELECT id FROM bookmarks WHERE book_id = ? AND page_number = ?",
            (book_id, page_number),
        ).fetchone()
        with conn:
            if row:
                conn.execute("DELETE FROM bookmarks WHERE id = ?", (row["id"],))
                return False
            conn.execute(
                "INSERT INTO bookmarks(book_id, page_number, label) VALUES(?, ?, ?)",
                (book_id, page_number, label),
            )
            return True

    def is_bookmarked(self, book_id: int, page_number: int) -> bool:
        row = self.db.conn.execute(
            "SELECT 1 FROM bookmarks WHERE book_id = ? AND page_number = ?",
            (book_id, page_number),
        ).fetchone()
        return row is not None

    def list_bookmarks(self, book_id: int) -> list[dict[str, Any]]:
        rows = self.db.conn.execute(
            "SELECT * FROM bookmarks WHERE book_id = ? ORDER BY page_number", (book_id,)
        ).fetchall()
        return [dict(r) for r in rows]

    # -------------------------------------------------------- dictionary sources
    def add_dictionary_source(
        self,
        name: str,
        db_file: str,
        entry_count: int,
        version: str | None = None,
        license: str | None = None,
        source_url: str | None = None,
        file_name: str | None = None,
        fmt: str | None = None,
    ) -> int:
        with self.db.conn:
            cur = self.db.conn.execute(
                """
                INSERT INTO dictionary_sources(name, version, license, source_url, file_name, db_file,
                                               entry_count, format, enabled)
                VALUES(?, ?, ?, ?, ?, ?, ?, ?, 1)
                ON CONFLICT(db_file) DO UPDATE SET
                    name = excluded.name, version = excluded.version, license = excluded.license,
                    source_url = excluded.source_url, file_name = excluded.file_name,
                    entry_count = excluded.entry_count, format = excluded.format
                """,
                (name, version, license, source_url, file_name, db_file, entry_count, fmt),
            )
            return int(cur.lastrowid or 0)

    def list_dictionary_sources(self, enabled_only: bool = False) -> list[dict[str, Any]]:
        sql = "SELECT * FROM dictionary_sources"
        if enabled_only:
            sql += " WHERE enabled = 1"
        sql += " ORDER BY id"
        return [dict(r) for r in self.db.conn.execute(sql).fetchall()]

    def get_dictionary_source_by_file(self, db_file: str) -> dict[str, Any] | None:
        return _row(
            self.db.conn.execute(
                "SELECT * FROM dictionary_sources WHERE db_file = ?", (db_file,)
            ).fetchone()
        )

    def set_dictionary_source_enabled(self, source_id: int, enabled: bool) -> None:
        with self.db.conn:
            self.db.conn.execute(
                "UPDATE dictionary_sources SET enabled = ? WHERE id = ?",
                (1 if enabled else 0, source_id),
            )

    def delete_dictionary_source(self, source_id: int) -> None:
        with self.db.conn:
            self.db.conn.execute("DELETE FROM dictionary_sources WHERE id = ?", (source_id,))

    def add_lookup_history(self, word: str) -> None:
        with self.db.conn:
            self.db.conn.execute("INSERT INTO dictionary_history(word) VALUES(?)", (word,))

    def recent_lookups(self, limit: int = 20) -> list[str]:
        rows = self.db.conn.execute(
            """
            SELECT word FROM dictionary_history
            GROUP BY lower(word)
            ORDER BY MAX(id) DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [r["word"] for r in rows]

    # ------------------------------------------------------------------ glossary
    def add_glossary_term(self, book_id: int, english_term: str, **fields: Any) -> int:
        data = {k: fields.get(k) for k in GLOSSARY_FIELDS}
        data["english_term"] = english_term
        data["learning_status"] = fields.get("learning_status") or "new"
        with self.db.conn:
            cur = self.db.conn.execute(
                """
                INSERT INTO glossary_terms(book_id, english_term, lemma, persian_equivalent, definition,
                    ipa, part_of_speech, example, context, page_number, learning_status, user_notes, domain)
                VALUES(:book_id, :english_term, :lemma, :persian_equivalent, :definition, :ipa,
                    :part_of_speech, :example, :context, :page_number, :learning_status, :user_notes, :domain)
                ON CONFLICT(book_id, english_term) DO UPDATE SET
                    lemma = COALESCE(excluded.lemma, glossary_terms.lemma),
                    persian_equivalent = COALESCE(excluded.persian_equivalent, glossary_terms.persian_equivalent),
                    definition = COALESCE(excluded.definition, glossary_terms.definition),
                    ipa = COALESCE(excluded.ipa, glossary_terms.ipa),
                    part_of_speech = COALESCE(excluded.part_of_speech, glossary_terms.part_of_speech),
                    example = COALESCE(excluded.example, glossary_terms.example),
                    context = COALESCE(excluded.context, glossary_terms.context),
                    page_number = COALESCE(excluded.page_number, glossary_terms.page_number),
                    domain = COALESCE(excluded.domain, glossary_terms.domain),
                    updated_at = excluded.updated_at
                """,
                {"book_id": book_id, **data, "updated_at": _now()},
            )
            return int(cur.lastrowid or 0)

    def update_glossary_term(self, term_id: int, **fields: Any) -> None:
        updates = {k: v for k, v in fields.items() if k in GLOSSARY_FIELDS}
        if not updates:
            return
        updates["updated_at"] = _now()
        assignments = ", ".join(f"{k} = :{k}" for k in updates)
        with self.db.conn:
            self.db.conn.execute(
                f"UPDATE glossary_terms SET {assignments} WHERE id = :id",
                {**updates, "id": term_id},
            )

    def delete_glossary_term(self, term_id: int) -> None:
        with self.db.conn:
            self.db.conn.execute("DELETE FROM glossary_terms WHERE id = ?", (term_id,))

    def get_glossary_term(self, term_id: int) -> dict[str, Any] | None:
        return _row(
            self.db.conn.execute("SELECT * FROM glossary_terms WHERE id = ?", (term_id,)).fetchone()
        )

    def get_glossary_term_by_word(self, book_id: int, english_term: str) -> dict[str, Any] | None:
        return _row(
            self.db.conn.execute(
                "SELECT * FROM glossary_terms WHERE book_id = ? AND lower(english_term) = lower(?)",
                (book_id, english_term),
            ).fetchone()
        )

    def list_glossary(
        self, book_id: int, search: str = "", sort: str = "alpha"
    ) -> list[dict[str, Any]]:
        order = {
            "recent": "updated_at DESC, id DESC",
            "status": "CASE learning_status WHEN 'new' THEN 0 WHEN 'learning' THEN 1 ELSE 2 END, lower(english_term)",
            "page": "COALESCE(page_number, 999999), lower(english_term)",
        }.get(sort, "lower(english_term)")
        sql = "SELECT * FROM glossary_terms WHERE book_id = ?"
        params: list[Any] = [book_id]
        if search.strip():
            sql += " AND (lower(english_term) LIKE ? OR lower(COALESCE(persian_equivalent,'')) LIKE ? OR lower(COALESCE(definition,'')) LIKE ?)"
            like = f"%{search.strip().lower()}%"
            params += [like, like, like]
        sql += f" ORDER BY {order}"
        return [dict(r) for r in self.db.conn.execute(sql, params).fetchall()]

    def glossary_map(self, book_id: int, limit: int = 60) -> dict[str, str]:
        rows = self.db.conn.execute(
            """
            SELECT english_term, persian_equivalent FROM glossary_terms
            WHERE book_id = ? AND persian_equivalent IS NOT NULL AND trim(persian_equivalent) != ''
            ORDER BY updated_at DESC LIMIT ?
            """,
            (book_id, limit),
        ).fetchall()
        return {r["english_term"]: r["persian_equivalent"] for r in rows}

    def set_book_domain(self, book_id: int, domain: str | None) -> None:
        with self.db.conn:
            self.db.conn.execute(
                "UPDATE books SET domain = ? WHERE id = ?", (domain or None, book_id)
            )

    # ------------------------------------------------- glossary layers (v2)
    def _layer_upsert(
        self,
        table: str,
        conflict_keys: tuple[str, ...],
        key_values: dict[str, Any],
        english_term: str,
        fields: dict[str, Any],
    ) -> int:
        existing = self.db.conn.execute(
            f"SELECT id FROM {table} WHERE " + " AND ".join(f"{k} = :{k}" for k in conflict_keys),
            {**key_values, "english_term": english_term},
        ).fetchone()
        if existing is not None:
            updates = {k: fields.get(k) for k in TERM_LAYER_FIELDS if k != "english_term"}
            if any(v is not None for v in updates.values()):
                assignments = ", ".join(f"{k} = COALESCE(:{k}, {k})" for k in updates)
                with self.db.conn:
                    self.db.conn.execute(
                        f"UPDATE {table} SET {assignments}, updated_at = :updated_at WHERE id = :id",
                        {**updates, "updated_at": _now(), "id": int(existing["id"])},
                    )
            return int(existing["id"])
        data = {k: fields.get(k) for k in TERM_LAYER_FIELDS}
        data["english_term"] = english_term
        columns = [*key_values.keys(), *TERM_LAYER_FIELDS, "created_at", "updated_at"]
        values = {**data, **key_values, "created_at": _now(), "updated_at": _now()}
        with self.db.conn:
            cur = self.db.conn.execute(
                f"INSERT INTO {table}({', '.join(columns)}) VALUES({', '.join(':' + c for c in columns)})",
                values,
            )
            return int(cur.lastrowid or 0)

    def _layer_update(self, table: str, term_id: int, **fields: Any) -> None:
        updates = {k: v for k, v in fields.items() if k in TERM_LAYER_FIELDS}
        if not updates:
            return
        updates["updated_at"] = _now()
        assignments = ", ".join(f"{k} = :{k}" for k in updates)
        with self.db.conn:
            self.db.conn.execute(
                f"UPDATE {table} SET {assignments} WHERE id = :id", {**updates, "id": term_id}
            )

    def _layer_list(
        self, table: str, where: str = "", params: tuple[Any, ...] = (), search: str = ""
    ) -> list[dict[str, Any]]:
        sql = f"SELECT * FROM {table}"
        clauses: list[str] = []
        if where:
            clauses.append(where)
        query_params: list[Any] = list(params)
        if search.strip():
            like = f"%{search.strip().lower()}%"
            clauses.append(
                "(lower(english_term) LIKE ? OR lower(COALESCE(persian_equivalent,'')) LIKE ? "
                "OR lower(COALESCE(definition,'')) LIKE ?)"
            )
            query_params += [like, like, like]
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY lower(english_term)"
        return [dict(r) for r in self.db.conn.execute(sql, query_params).fetchall()]

    def add_global_term(self, english_term: str, **fields: Any) -> int:
        return self._layer_upsert("global_glossary", ("english_term",), {}, english_term, fields)

    def update_global_term(self, term_id: int, **fields: Any) -> None:
        self._layer_update("global_glossary", term_id, **fields)

    def delete_global_term(self, term_id: int) -> None:
        with self.db.conn:
            self.db.conn.execute("DELETE FROM global_glossary WHERE id = ?", (term_id,))

    def list_global_terms(self, search: str = "") -> list[dict[str, Any]]:
        return self._layer_list("global_glossary", search=search)

    def add_domain_term(self, domain: str, english_term: str, **fields: Any) -> int:
        return self._layer_upsert(
            "domain_glossary", ("domain", "english_term"), {"domain": domain}, english_term, fields
        )

    def update_domain_term(self, term_id: int, **fields: Any) -> None:
        self._layer_update("domain_glossary", term_id, **fields)

    def delete_domain_term(self, term_id: int) -> None:
        with self.db.conn:
            self.db.conn.execute("DELETE FROM domain_glossary WHERE id = ?", (term_id,))

    def list_domain_terms(self, domain: str | None = None, search: str = "") -> list[dict[str, Any]]:
        if domain:
            return self._layer_list("domain_glossary", "domain = ?", (domain,), search)
        return self._layer_list("domain_glossary", search=search)

    def get_domain_term(self, term_id: int) -> dict[str, Any] | None:
        return _row(
            self.db.conn.execute("SELECT * FROM domain_glossary WHERE id = ?", (term_id,)).fetchone()
        )

    def get_global_term(self, term_id: int) -> dict[str, Any] | None:
        return _row(
            self.db.conn.execute("SELECT * FROM global_glossary WHERE id = ?", (term_id,)).fetchone()
        )

    def _layer_map(self, sql: str, params: tuple[Any, ...]) -> list[tuple[str, str]]:
        rows = self.db.conn.execute(sql, params).fetchall()
        return [
            (str(r["english_term"]).strip(), str(r["persian_equivalent"]).strip())
            for r in rows
            if (r["persian_equivalent"] or "").strip() and (r["english_term"] or "").strip()
        ]

    def layered_glossary_map(self, book_id: int | None, domain: str | None = None) -> dict[str, str]:
        """واژه‌نامه مؤثر با اولویت Document > Domain > Global. کلیدها از نظر حروف بزرگ/کوچک یکسان‌اند."""
        layers: list[list[tuple[str, str]]] = []
        layers.append(
            self._layer_map(
                "SELECT english_term, persian_equivalent FROM global_glossary ORDER BY lower(english_term)",
                (),
            )
        )
        effective_domain = domain
        if book_id is not None and not effective_domain:
            book = self.db.conn.execute("SELECT domain FROM books WHERE id = ?", (book_id,)).fetchone()
            effective_domain = (book["domain"] if book is not None else None) or None
        if effective_domain:
            layers.append(
                self._layer_map(
                    "SELECT english_term, persian_equivalent FROM domain_glossary WHERE domain = ? ORDER BY lower(english_term)",
                    (effective_domain,),
                )
            )
        if book_id is not None:
            layers.append(
                self._layer_map(
                    "SELECT english_term, persian_equivalent FROM glossary_terms WHERE book_id = ? ORDER BY updated_at DESC",
                    (book_id,),
                )
            )
        resolved: dict[str, str] = {}
        display: dict[str, str] = {}
        layer_names = ("global", "domain", "document")
        for layer_name, layer in zip(layer_names, layers):
            del layer_name  # ترتیب لایه‌ها همان اولویت است: بعدی روی قبلی را می‌نویسد
            for english, persian in layer:
                key = english.lower()
                resolved[key] = persian
                display[key] = english
        return {display[key]: value for key, value in resolved.items()}

    def add_vocabulary_review(self, term_id: int, result: str = "ok") -> None:
        with self.db.conn:
            self.db.conn.execute(
                "INSERT INTO vocabulary_reviews(term_id, result) VALUES(?, ?)", (term_id, result)
            )
            if result == "easy":
                self.db.conn.execute(
                    "UPDATE glossary_terms SET learning_status = 'learned', updated_at = ? WHERE id = ?",
                    (_now(), term_id),
                )
            elif result in ("again", "good"):
                self.db.conn.execute(
                    "UPDATE glossary_terms SET learning_status = 'learning', updated_at = ? WHERE id = ?",
                    (_now(), term_id),
                )

    def vocab_review_stats(self, term_id: int) -> dict[str, int]:
        rows = self.db.conn.execute(
            "SELECT result, COUNT(*) AS c FROM vocabulary_reviews WHERE term_id = ? GROUP BY result",
            (term_id,),
        ).fetchall()
        return {r["result"]: int(r["c"]) for r in rows}

    # -------------------------------------------------------------- translations
    def add_translation(
        self,
        book_id: int,
        page_number: int | None,
        source_text: str,
        translation: str,
        terms_json: str | None = None,
        notes: str | None = None,
        scope: str = "selection",
        chapter: str | None = None,
        model: str | None = None,
    ) -> int:
        with self.db.conn:
            cur = self.db.conn.execute(
                """
                INSERT INTO translations(book_id, page_number, source_text, translation, terms_json,
                                         notes, scope, chapter, model)
                VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (book_id, page_number, source_text, translation, terms_json, notes, scope, chapter, model),
            )
            return int(cur.lastrowid)

    def update_translation(
        self, translation_id: int, translation: str | None = None, notes: str | None = None
    ) -> None:
        updates: dict[str, Any] = {"updated_at": _now()}
        if translation is not None:
            updates["translation"] = translation
        if notes is not None:
            updates["notes"] = notes
        assignments = ", ".join(f"{k} = :{k}" for k in updates)
        with self.db.conn:
            self.db.conn.execute(
                f"UPDATE translations SET {assignments} WHERE id = :id",
                {**updates, "id": translation_id},
            )

    def get_translation(self, translation_id: int) -> dict[str, Any] | None:
        return _row(
            self.db.conn.execute("SELECT * FROM translations WHERE id = ?", (translation_id,)).fetchone()
        )

    def list_translations(self, book_id: int, limit: int = 100) -> list[dict[str, Any]]:
        rows = self.db.conn.execute(
            "SELECT * FROM translations WHERE book_id = ? ORDER BY id DESC LIMIT ?",
            (book_id, limit),
        ).fetchall()
        return [dict(r) for r in rows]

    def find_translation(
        self, book_id: int, page_number: int | None, source_text: str
    ) -> dict[str, Any] | None:
        if page_number is None:
            row = self.db.conn.execute(
                "SELECT * FROM translations WHERE book_id = ? AND page_number IS NULL AND source_text = ? ORDER BY id DESC LIMIT 1",
                (book_id, source_text),
            ).fetchone()
        else:
            row = self.db.conn.execute(
                "SELECT * FROM translations WHERE book_id = ? AND page_number = ? AND source_text = ? ORDER BY id DESC LIMIT 1",
                (book_id, page_number, source_text),
            ).fetchone()
        return _row(row)

    def delete_translation(self, translation_id: int) -> None:
        with self.db.conn:
            self.db.conn.execute("DELETE FROM translations WHERE id = ?", (translation_id,))

    # --------------------------------------------------------- user translations
    def add_user_translation(
        self, book_id: int, page_number: int | None, source_text: str, original_translation: str
    ) -> int:
        with self.db.conn:
            cur = self.db.conn.execute(
                """
                INSERT INTO user_translations(book_id, page_number, source_text, original_translation)
                VALUES(?, ?, ?, ?)
                """,
                (book_id, page_number, source_text, original_translation),
            )
            return int(cur.lastrowid)

    def update_user_translation(
        self,
        user_translation_id: int,
        original_translation: str | None = None,
        revised_translation: str | None = None,
        status: str | None = None,
    ) -> None:
        updates: dict[str, Any] = {"updated_at": _now()}
        if original_translation is not None:
            updates["original_translation"] = original_translation
        if revised_translation is not None:
            updates["revised_translation"] = revised_translation
        if status is not None:
            updates["status"] = status
        assignments = ", ".join(f"{k} = :{k}" for k in updates)
        with self.db.conn:
            self.db.conn.execute(
                f"UPDATE user_translations SET {assignments} WHERE id = :id",
                {**updates, "id": user_translation_id},
            )

    def get_user_translation(self, user_translation_id: int) -> dict[str, Any] | None:
        return _row(
            self.db.conn.execute(
                "SELECT * FROM user_translations WHERE id = ?", (user_translation_id,)
            ).fetchone()
        )

    def list_user_translations(self, book_id: int, limit: int = 50) -> list[dict[str, Any]]:
        rows = self.db.conn.execute(
            "SELECT * FROM user_translations WHERE book_id = ? ORDER BY id DESC LIMIT ?",
            (book_id, limit),
        ).fetchall()
        return [dict(r) for r in rows]

    def add_translation_review(
        self, user_translation_id: int, verdict: str | None, review_json: str, model: str | None = None
    ) -> int:
        with self.db.conn:
            cur = self.db.conn.execute(
                """
                INSERT INTO translation_reviews(user_translation_id, verdict, review_json, model)
                VALUES(?, ?, ?, ?)
                """,
                (user_translation_id, verdict, review_json, model),
            )
            return int(cur.lastrowid)

    def list_reviews(self, user_translation_id: int) -> list[dict[str, Any]]:
        rows = self.db.conn.execute(
            "SELECT * FROM translation_reviews WHERE user_translation_id = ? ORDER BY id DESC",
            (user_translation_id,),
        ).fetchall()
        return [dict(r) for r in rows]

    # --------------------------------------------------------------------- notes
    def add_note(
        self,
        book_id: int,
        title: str,
        content: str = "",
        note_type: str = "note",
        page_number: int | None = None,
    ) -> int:
        with self.db.conn:
            cur = self.db.conn.execute(
                "INSERT INTO notes(book_id, title, content, note_type, page_number) VALUES(?, ?, ?, ?, ?)",
                (book_id, title, content, note_type, page_number),
            )
            return int(cur.lastrowid)

    def update_note(
        self, note_id: int, title: str | None = None, content: str | None = None, page_number: int | None = None
    ) -> None:
        updates: dict[str, Any] = {"updated_at": _now()}
        if title is not None:
            updates["title"] = title
        if content is not None:
            updates["content"] = content
        if page_number is not None:
            updates["page_number"] = page_number
        assignments = ", ".join(f"{k} = :{k}" for k in updates)
        with self.db.conn:
            self.db.conn.execute(
                f"UPDATE notes SET {assignments} WHERE id = :id", {**updates, "id": note_id}
            )

    def delete_note(self, note_id: int) -> None:
        with self.db.conn:
            self.db.conn.execute("DELETE FROM notes WHERE id = ?", (note_id,))

    def get_note(self, note_id: int) -> dict[str, Any] | None:
        return _row(self.db.conn.execute("SELECT * FROM notes WHERE id = ?", (note_id,)).fetchone())

    def list_notes(self, book_id: int, search: str = "") -> list[dict[str, Any]]:
        sql = "SELECT * FROM notes WHERE book_id = ?"
        params: list[Any] = [book_id]
        if search.strip():
            sql += " AND (lower(title) LIKE ? OR lower(content) LIKE ?)"
            like = f"%{search.strip().lower()}%"
            params += [like, like]
        sql += " ORDER BY updated_at DESC, id DESC"
        return [dict(r) for r in self.db.conn.execute(sql, params).fetchall()]

    def recent_notes(self, limit: int = 10) -> list[dict[str, Any]]:
        rows = self.db.conn.execute(
            """
            SELECT n.*, b.title AS book_title FROM notes n
            JOIN books b ON b.id = n.book_id
            ORDER BY n.updated_at DESC, n.id DESC LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]

    # ----------------------------------------------------------------- summaries
    def add_summary(
        self,
        book_id: int,
        content: str,
        title: str | None = None,
        page_from: int | None = None,
        page_to: int | None = None,
        model: str | None = None,
    ) -> int:
        with self.db.conn:
            cur = self.db.conn.execute(
                "INSERT INTO summaries(book_id, title, page_from, page_to, content, model) VALUES(?, ?, ?, ?, ?, ?)",
                (book_id, title, page_from, page_to, content, model),
            )
            return int(cur.lastrowid)

    def list_summaries(self, book_id: int) -> list[dict[str, Any]]:
        rows = self.db.conn.execute(
            "SELECT * FROM summaries WHERE book_id = ? ORDER BY id DESC", (book_id,)
        ).fetchall()
        return [dict(r) for r in rows]

    def delete_summary(self, summary_id: int) -> None:
        with self.db.conn:
            self.db.conn.execute("DELETE FROM summaries WHERE id = ?", (summary_id,))

    # ------------------------------------------------------------------ formulas
    def add_formula(
        self,
        book_id: int,
        page_number: int | None,
        latex: str,
        description: str | None = None,
        context: str | None = None,
        user_notes: str | None = None,
    ) -> int:
        with self.db.conn:
            cur = self.db.conn.execute(
                "INSERT INTO formulas(book_id, page_number, latex, description, context, user_notes) VALUES(?, ?, ?, ?, ?, ?)",
                (book_id, page_number, latex, description, context, user_notes),
            )
            return int(cur.lastrowid)

    def list_formulas(self, book_id: int) -> list[dict[str, Any]]:
        rows = self.db.conn.execute(
            "SELECT * FROM formulas WHERE book_id = ? ORDER BY page_number, id", (book_id,)
        ).fetchall()
        return [dict(r) for r in rows]

    def update_formula(
        self, formula_id: int, description: str | None = None, user_notes: str | None = None
    ) -> None:
        updates: dict[str, Any] = {}
        if description is not None:
            updates["description"] = description
        if user_notes is not None:
            updates["user_notes"] = user_notes
        if not updates:
            return
        assignments = ", ".join(f"{k} = :{k}" for k in updates)
        with self.db.conn:
            self.db.conn.execute(
                f"UPDATE formulas SET {assignments} WHERE id = :id", {**updates, "id": formula_id}
            )

    def delete_formula(self, formula_id: int) -> None:
        with self.db.conn:
            self.db.conn.execute("DELETE FROM formulas WHERE id = ?", (formula_id,))

    # ------------------------------------------------------------------- AI cache
    def cache_get(self, cache_key: str) -> dict[str, Any] | None:
        row = self.db.conn.execute(
            "SELECT * FROM ai_cache WHERE cache_key = ?", (cache_key,)
        ).fetchone()
        return _row(row)

    def cache_put(self, cache_key: str, task: str, model: str | None, result: str) -> None:
        with self.db.conn:
            self.db.conn.execute(
                "INSERT OR REPLACE INTO ai_cache(cache_key, task, model, result, created_at) VALUES(?, ?, ?, ?, ?)",
                (cache_key, task, model, result, _now()),
            )

    def cache_stats(self) -> dict[str, int]:
        row = self.db.conn.execute("SELECT COUNT(*) AS c FROM ai_cache").fetchone()
        return {"count": int(row["c"])}

    def cache_clear(self) -> None:
        with self.db.conn:
            self.db.conn.execute("DELETE FROM ai_cache")

    # -------------------------------------------------------------- cloud usage
    def log_cloud_usage(
        self,
        provider: str,
        model: str,
        task: str,
        prompt_chars: int,
        response_chars: int,
        tokens: int | None = None,
    ) -> None:
        with self.db.conn:
            self.db.conn.execute(
                "INSERT INTO cloud_usage(provider, model, task, prompt_chars, response_chars) VALUES(?, ?, ?, ?, ?)",
                (provider, model, task, prompt_chars, response_chars),
            )

    def cloud_usage_stats(self) -> dict[str, int]:
        row = self.db.conn.execute(
            "SELECT COUNT(*) AS c, COALESCE(SUM(prompt_chars), 0) AS p, COALESCE(SUM(response_chars), 0) AS r FROM cloud_usage"
        ).fetchone()
        return {"requests": int(row["c"]), "prompt_chars": int(row["p"]), "response_chars": int(row["r"])}

    # ------------------------------------------------------------ processing center
    def create_processing_job(
        self,
        book_id: int,
        source_file: str | None,
        page_start: int,
        page_end: int,
        pages: list[int],
        *,
        model: str | None = None,
        output_dir: str | None = None,
        job_kind: str = "batch_translate",
    ) -> int:
        now = _now()
        with self.db.conn:
            cur = self.db.conn.execute(
                """
                INSERT INTO processing_jobs(book_id, source_file, page_start, page_end, job_kind,
                                            status, model, output_dir, created_at)
                VALUES(?, ?, ?, ?, ?, 'queued', ?, ?, ?)
                """,
                (book_id, source_file, page_start, page_end, job_kind, model, output_dir, now),
            )
            job_id = int(cur.lastrowid)
            self.db.conn.executemany(
                "INSERT OR IGNORE INTO processing_job_pages(job_id, page_number, status, updated_at) VALUES(?, ?, 'queued', ?)",
                [(job_id, int(p), now) for p in pages],
            )
        return job_id

    def update_processing_job(self, job_id: int, **fields: Any) -> None:
        allowed = {"status", "started_at", "finished_at", "error", "model", "output_dir", "page_start", "page_end"}
        updates = {k: v for k, v in fields.items() if k in allowed}
        if not updates:
            return
        assignments = ", ".join(f"{k} = :{k}" for k in updates)
        with self.db.conn:
            self.db.conn.execute(
                f"UPDATE processing_jobs SET {assignments} WHERE id = :id", {**updates, "id": job_id}
            )

    def set_job_page_status(self, job_id: int, page_number: int, status: str, **fields: Any) -> None:
        allowed = {"chunks_total", "chunks_done", "chunks_failed", "translation_count", "error"}
        updates = {k: v for k, v in fields.items() if k in allowed}
        updates["status"] = status
        updates["updated_at"] = _now()
        assignments = ", ".join(f"{k} = :{k}" for k in updates)
        with self.db.conn:
            cur = self.db.conn.execute(
                f"UPDATE processing_job_pages SET {assignments} WHERE job_id = :job_id AND page_number = :page_number",
                {**updates, "job_id": job_id, "page_number": int(page_number)},
            )
            if cur.rowcount == 0:
                self.db.conn.execute(
                    "INSERT INTO processing_job_pages(job_id, page_number, status, updated_at) VALUES(?, ?, ?, ?)",
                    (job_id, int(page_number), status, updates["updated_at"]),
                )

    def _job_select(self) -> str:
        return """
            SELECT j.*, b.title AS book_title, b.file_path AS book_path,
                   (SELECT COUNT(*) FROM processing_job_pages p WHERE p.job_id = j.id) AS pages_total,
                   (SELECT COUNT(*) FROM processing_job_pages p WHERE p.job_id = j.id AND p.status = 'completed') AS pages_completed,
                   (SELECT COUNT(*) FROM processing_job_pages p WHERE p.job_id = j.id AND p.status = 'skipped') AS pages_skipped,
                   (SELECT COUNT(*) FROM processing_job_pages p WHERE p.job_id = j.id AND p.status = 'failed') AS pages_failed,
                   (SELECT COUNT(*) FROM processing_job_pages p WHERE p.job_id = j.id AND p.status IN ('pending', 'queued')) AS pages_pending,
                   (SELECT COUNT(*) FROM processing_job_pages p WHERE p.job_id = j.id AND p.status = 'processing') AS pages_processing,
                   (SELECT COALESCE(SUM(p.chunks_total), 0) FROM processing_job_pages p WHERE p.job_id = j.id) AS chunks_total,
                   (SELECT COALESCE(SUM(p.chunks_done), 0) FROM processing_job_pages p WHERE p.job_id = j.id) AS chunks_done,
                   (SELECT COALESCE(SUM(p.chunks_failed), 0) FROM processing_job_pages p WHERE p.job_id = j.id) AS chunks_failed
            FROM processing_jobs j
            JOIN books b ON b.id = j.book_id
        """

    def get_processing_job(self, job_id: int) -> dict[str, Any] | None:
        row = self.db.conn.execute(self._job_select() + " WHERE j.id = ?", (int(job_id),)).fetchone()
        return _row(row)

    def list_processing_jobs(self, limit: int = 100) -> list[dict[str, Any]]:
        rows = self.db.conn.execute(
            self._job_select() + " ORDER BY j.id DESC LIMIT ?", (int(limit),)
        ).fetchall()
        return [dict(r) for r in rows]

    def list_job_pages(self, job_id: int) -> list[dict[str, Any]]:
        rows = self.db.conn.execute(
            "SELECT * FROM processing_job_pages WHERE job_id = ? ORDER BY page_number", (int(job_id),)
        ).fetchall()
        return [dict(r) for r in rows]

    def recover_interrupted_jobs(self) -> int:
        """پس از بسته‌شدن ناگهانی برنامه: کارهای در حال اجرا را «متوقف‌شده» و صفحه جاری را «در انتظار» می‌کند."""
        now = _now()
        with self.db.conn:
            cur = self.db.conn.execute(
                "UPDATE processing_jobs SET status = 'interrupted', finished_at = ? "
                "WHERE status IN ('running', 'queued')",
                (now,),
            )
            self.db.conn.execute(
                "UPDATE processing_job_pages SET status = 'pending', updated_at = ? "
                "WHERE status IN ('processing', 'queued') AND job_id IN "
                "(SELECT id FROM processing_jobs WHERE status = 'interrupted')",
                (now,),
            )
            return int(cur.rowcount or 0)

    def latest_job_page_statuses(self, book_id: int) -> dict[int, str]:
        """وضعیت صفحات در جدیدترین عملیات پردازش این کتاب (برای نمایش در Reader)."""
        row = self.db.conn.execute(
            "SELECT id FROM processing_jobs WHERE book_id = ? ORDER BY id DESC LIMIT 1", (int(book_id),)
        ).fetchone()
        if not row:
            return {}
        rows = self.db.conn.execute(
            "SELECT page_number, status FROM processing_job_pages WHERE job_id = ?", (int(row["id"]),)
        ).fetchall()
        return {int(r["page_number"]): str(r["status"]) for r in rows}

    def list_all_translations(self, limit: int = 200, book_id: int | None = None) -> list[dict[str, Any]]:
        sql = """
            SELECT t.*, b.title AS book_title FROM translations t
            JOIN books b ON b.id = t.book_id
        """
        params: list[Any] = []
        if book_id is not None:
            sql += " WHERE t.book_id = ?"
            params.append(int(book_id))
        sql += " ORDER BY t.id DESC LIMIT ?"
        params.append(int(limit))
        return [dict(r) for r in self.db.conn.execute(sql, params).fetchall()]

    # ----------------------------------------------------------------- dashboard
    def dashboard_summary(self) -> dict[str, Any]:
        conn = self.db.conn
        books = self.list_books()
        totals = {
            "books": len(books),
            "vocab": int(conn.execute("SELECT COUNT(*) FROM glossary_terms").fetchone()[0]),
            "translations": int(conn.execute("SELECT COUNT(*) FROM translations").fetchone()[0]),
            "notes": int(conn.execute("SELECT COUNT(*) FROM notes").fetchone()[0]),
            "learned": int(
                conn.execute("SELECT COUNT(*) FROM glossary_terms WHERE learning_status = 'learned'").fetchone()[0]
            ),
            "study_seconds": int(
                conn.execute("SELECT COALESCE(SUM(study_seconds), 0) FROM reading_progress").fetchone()[0]
            ),
            "summaries": int(conn.execute("SELECT COUNT(*) FROM summaries").fetchone()[0]),
            "formulas": int(conn.execute("SELECT COUNT(*) FROM formulas").fetchone()[0]),
        }
        recent_notes = self.recent_notes(8)
        recent_translations = [
            dict(r)
            for r in conn.execute(
                """
                SELECT t.*, b.title AS book_title FROM translations t
                JOIN books b ON b.id = t.book_id
                ORDER BY t.id DESC LIMIT 6
                """
            ).fetchall()
        ]
        return {
            "books": books,
            "totals": totals,
            "recent_notes": recent_notes,
            "recent_translations": recent_translations,
        }
