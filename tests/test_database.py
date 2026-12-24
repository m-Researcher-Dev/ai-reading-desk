"""تست‌های پایگاه داده SQLite، Migration، Foreign Key، پشتیبان‌گیری و بازیابی."""
from __future__ import annotations

import sqlite3
import sys

import pytest

from app.core import secrets
from app.database.db import Database, DatabaseError


def test_schema_foreign_keys_and_cascade(ctx):
    repo = ctx.repo
    assert ctx.db.schema_version() >= 1
    book_id = repo.upsert_book("Book", "Author", "/tmp/book.pdf", 100)
    note_id = repo.add_note(book_id, "Note", "content")
    term_id = repo.add_glossary_term(book_id, "gradient", persian_equivalent="گرادیان")
    repo.add_vocabulary_review(term_id, "good")
    conn = ctx.db.conn
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO notes(book_id, title) VALUES(99999, 'bad')")
    repo.delete_book(book_id)
    assert repo.get_note(note_id) is None
    assert conn.execute("SELECT COUNT(*) FROM glossary_terms").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM vocabulary_reviews").fetchone()[0] == 0


def test_books_progress_bookmarks_and_stats(ctx):
    repo = ctx.repo
    book_id = repo.upsert_book("ML Book", "Author", "/tmp/ml.pdf", 200)
    second = repo.upsert_book("ML Book", "Author", "/tmp/ml.pdf", 200)
    assert book_id == second  # upsert بر اساس مسیر فایل
    repo.save_progress(book_id, last_page=12, zoom=1.5, scroll=0.25)
    repo.add_study_seconds(book_id, 125)
    progress = repo.get_progress(book_id)
    assert progress["last_page"] == 12
    assert abs(progress["zoom"] - 1.5) < 1e-6
    assert progress["study_seconds"] == 125
    assert repo.toggle_bookmark(book_id, 12) is True
    assert repo.is_bookmarked(book_id, 12) is True
    assert len(repo.list_bookmarks(book_id)) == 1
    assert repo.toggle_bookmark(book_id, 12) is False
    assert repo.is_bookmarked(book_id, 12) is False
    repo.save_page_text(book_id, 1, "hello world", True)
    assert repo.get_page_text(book_id, 1) == "hello world"
    repo.save_page_text(book_id, 1, "updated", True)
    assert repo.get_page_text(book_id, 1) == "updated"
    books = repo.list_books()
    assert books[0]["title"] == "ML Book"
    assert books[0]["last_page"] == 12


def test_glossary_translations_notes_formulas(ctx):
    repo = ctx.repo
    book_id = repo.upsert_book("Book", None, "/tmp/b.pdf", 10)
    term_id = repo.add_glossary_term(
        book_id,
        "Generalization",
        persian_equivalent="تعمیم‌پذیری",
        definition="توانایی مدل روی داده جدید",
        page_number=3,
    )
    again = repo.add_glossary_term(book_id, "Generalization", definition="تعریف دوم")
    assert term_id == again
    term = repo.get_glossary_term(term_id)
    assert term["persian_equivalent"] == "تعمیم‌پذیری"
    assert term["definition"] == "تعریف دوم"
    repo.update_glossary_term(term_id, learning_status="learned", user_notes="مهم است")
    assert repo.get_glossary_term(term_id)["learning_status"] == "learned"
    assert repo.glossary_map(book_id) == {"Generalization": "تعمیم‌پذیری"}
    assert len(repo.list_glossary(book_id, search="تعمیم")) == 1
    assert len(repo.list_glossary(book_id, search="چیزی-نامربوط")) == 0

    translation_id = repo.add_translation(
        book_id, 3, "Generalization matters.", "تعمیم‌پذیری مهم است.", notes="توضیح", scope="selection", model="m"
    )
    assert repo.find_translation(book_id, 3, "Generalization matters.")["id"] == translation_id
    repo.update_translation(translation_id, translation="ویرایش‌شده")
    assert repo.get_translation(translation_id)["translation"] == "ویرایش‌شده"

    user_id = repo.add_user_translation(book_id, 3, "Source", "ترجمه اولیه")
    repo.update_user_translation(user_id, revised_translation="ترجمه اصلاح‌شده", status="reviewed")
    assert repo.get_user_translation(user_id)["revised_translation"] == "ترجمه اصلاح‌شده"
    repo.add_translation_review(user_id, "incomplete", "{}", "model")
    assert len(repo.list_reviews(user_id)) == 1

    note_id = repo.add_note(book_id, "مفهوم", "متن یادداشت", "concept", 3)
    repo.update_note(note_id, content="متن ویرایش‌شده")
    assert repo.get_note(note_id)["content"] == "متن ویرایش‌شده"
    assert len(repo.list_notes(book_id, search="ویرایش")) == 1
    repo.delete_note(note_id)
    assert repo.get_note(note_id) is None

    repo.add_summary(book_id, "خلاصه", title="فصل ۱", page_from=1, page_to=5, model="m")
    assert len(repo.list_summaries(book_id)) == 1
    formula_id = repo.add_formula(book_id, 3, "L(w) = ||Xw - y||^2", description="خطا")
    repo.update_formula(formula_id, user_notes="یادداشت فرمول")
    assert repo.list_formulas(book_id)[0]["user_notes"] == "یادداشت فرمول"

    repo.delete_glossary_term(term_id)
    assert repo.get_glossary_term(term_id) is None
    repo.delete_translation(translation_id)
    assert repo.get_translation(translation_id) is None


def test_dashboard_summary(ctx):
    repo = ctx.repo
    book_id = repo.upsert_book("Book", None, "/tmp/b.pdf", 100)
    repo.add_study_seconds(book_id, 300)
    repo.add_glossary_term(book_id, "a", persian_equivalent="الف", learning_status="learned")
    repo.add_glossary_term(book_id, "b", persian_equivalent="ب")
    repo.add_translation(book_id, 1, "x", "ی")
    repo.add_note(book_id, "n", "c")
    repo.add_summary(book_id, "s")
    repo.add_formula(book_id, 1, "x^2")
    summary = repo.dashboard_summary()
    totals = summary["totals"]
    assert totals["books"] == 1
    assert totals["vocab"] == 2
    assert totals["learned"] == 1
    assert totals["translations"] == 1
    assert totals["notes"] == 1
    assert totals["study_seconds"] == 300
    assert totals["summaries"] == 1
    assert totals["formulas"] == 1
    assert len(summary["recent_notes"]) == 1
    assert summary["recent_translations"][0]["book_title"] == "Book"


def test_settings_cache_and_cloud_usage(ctx):
    ctx.settings.set("theme", "dark")
    ctx.settings.set("default_model", "model-x")
    assert ctx.settings.get("theme") == "dark"
    assert ctx.settings.get("default_model") == "model-x"
    assert ctx.settings.get("unknown_key", "fallback") == "fallback"
    ctx.repo.cache_put("key", "translate", "m", "result")
    assert ctx.repo.cache_get("key")["result"] == "result"
    assert ctx.repo.cache_stats()["count"] == 1
    ctx.repo.cache_clear()
    assert ctx.repo.cache_get("key") is None
    ctx.repo.log_cloud_usage("cloud", "gpt", "translate", 100, 50)
    stats = ctx.repo.cloud_usage_stats()
    assert stats == {"requests": 1, "prompt_chars": 100, "response_chars": 50}


def test_backup_and_restore(ctx, tmp_path):
    repo = ctx.repo
    book_id = repo.upsert_book("Backup Book", None, "/tmp/backup.pdf", 5)
    repo.add_note(book_id, "Original", "before backup")
    backup_file = ctx.db.backup(tmp_path / "backup.db")
    assert backup_file.exists()
    repo.add_note(book_id, "After", "after backup")
    assert len(repo.list_notes(book_id)) == 2

    ctx.db.restore(backup_file)
    notes = repo.list_notes(book_id)
    assert len(notes) == 1
    assert notes[0]["title"] == "Original"
    repo.add_note(book_id, "New", "after restore")
    assert len(repo.list_notes(book_id)) == 2


def test_restore_rejects_invalid_file(ctx, tmp_path):
    bad = tmp_path / "bad.db"
    bad.write_text("this is not a database", encoding="utf-8")
    with pytest.raises(DatabaseError):
        ctx.db.restore(bad)
    empty = tmp_path / "empty.db"
    conn = sqlite3.connect(empty)
    conn.execute("CREATE TABLE other(x)")
    conn.commit()
    conn.close()
    with pytest.raises(DatabaseError):
        ctx.db.restore(empty)
    with pytest.raises(DatabaseError):
        ctx.db.restore(tmp_path / "missing.db")
    ctx.repo.upsert_book("Still Works", None, "/tmp/still.pdf", 1)
    assert len(ctx.repo.list_books()) == 1


def test_corrupted_database_message(tmp_path):
    path = tmp_path / "corrupt.db"
    path.write_bytes(b"SQLite format 3\x00" + b"\x00" * 100 + b"garbage" * 50)
    with pytest.raises(DatabaseError):
        Database(path)


@pytest.mark.skipif(sys.platform != "win32", reason="DPAPI فقط در ویندوز")
def test_dpapi_secret_roundtrip():
    secret = "sk-test-1234567890-کلید"
    protected = secrets.protect(secret)
    assert protected.startswith("dpapi:")
    assert secret not in protected
    assert secrets.unprotect(protected) == secret
    assert secrets.protect("") == ""
    assert secrets.unprotect("") == ""
