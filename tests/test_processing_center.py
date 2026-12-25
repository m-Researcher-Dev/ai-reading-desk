"""تست‌های مرکز پردازش: ثبت Job، وضعیت تک‌تک صفحات، ادامه پس از قطع، Retry و ماندگاری."""
from __future__ import annotations

from app.ai_engine.ollama import AIError
from app.core.context import AppContext
from app.translation.engine import HY_MT3, TranslationEngine
from app.translation.service import TranslationService

MODEL = HY_MT3["ollama_model"]


class FakeBackend:
    def __init__(self, reply="ترجمه آزمایشی.", online=True, model=MODEL):
        self.kind = "ollama"
        self.is_online = online
        self.model = model
        self.reply = reply
        self.calls: list[dict] = []
        self.aborted = False

    def online(self):
        return self.is_online

    def find_model(self):
        return self.model

    def chat(self, model, messages, *, options, num_ctx, timeout, cancel_event, on_token):
        self.calls.append({"model": model, "messages": messages})
        if self.reply:
            content = self.reply(messages) if callable(self.reply) else self.reply
        else:
            content = "x"
        if on_token is not None:
            on_token(content)
        return content, model

    def abort(self):
        self.aborted = True

    def pull(self, model, *, on_progress=None, cancel_event=None):
        pass


def make_service(ctx, backend):
    offline = FakeBackend(online=False, model=None)
    engine = TranslationEngine(ctx.settings, ollama=backend, llama=offline)
    return TranslationService(ctx.ai, ctx.repo, ctx.settings, engine=engine)


def test_job_tracks_each_page_and_retry_does_not_retranslate_done(ctx):
    book_id = ctx.repo.upsert_book("Job Book", None, "/tmp/job.pdf", 3)

    def reply(messages):
        text = messages[0]["content"]
        if "FAIL" in text:
            raise AIError("مدل موقتاً در دسترس نیست")
        return "ترجمه صفحه."

    backend = FakeBackend(reply=reply)
    service = make_service(ctx, backend)
    job_id = ctx.repo.create_processing_job(
        book_id, "/tmp/job.pdf", 1, 3, [1, 2, 3], model=MODEL, output_dir="/tmp/exports"
    )
    assert ctx.repo.get_processing_job(job_id)["status"] == "queued"

    pages = [
        (1, "First good page about learning systems and models."),
        (2, "This middle page should FAIL once in the engine."),
        (3, "Third good page about optimization and gradients."),
    ]
    summary = service.batch_translate(book_id, pages, job_id=job_id)
    assert summary["failed"] == 1 and summary["done"] == 2

    job = ctx.repo.get_processing_job(job_id)
    assert job["status"] == "failed"
    assert job["pages_completed"] == 2
    assert job["pages_failed"] == 1
    statuses = {p["page_number"]: p["status"] for p in ctx.repo.list_job_pages(job_id)}
    assert statuses == {1: "completed", 2: "failed", 3: "completed"}
    failed_page = next(p for p in ctx.repo.list_job_pages(job_id) if p["page_number"] == 2)
    assert "FAIL" in failed_page["error"] or "دسترس" in failed_page["error"]
    assert ctx.repo.latest_job_page_statuses(book_id)[2] == "failed"
    assert len(ctx.repo.list_translations(book_id, limit=50)) == 2

    # تلاش مجدد: فقط صفحه ناموفق ترجمه می‌شود و صفحه‌های تکمیل‌شده دست نمی‌خورند
    backend.reply = "ترجمه صفحه دوم."
    before_calls = len(backend.calls)
    retry = service.batch_translate(book_id, pages, job_id=job_id)
    assert retry["done"] == 1 and retry["skipped"] == 2 and retry["failed"] == 0
    assert len(backend.calls) - before_calls == 1
    assert len(ctx.repo.list_translations(book_id, limit=50)) == 3  # بدون خروجی تکراری
    job = ctx.repo.get_processing_job(job_id)
    assert job["status"] == "completed"
    assert job["pages_failed"] == 0
    assert job["pages_completed"] == 3
    assert job["pages_skipped"] == 0


def test_interrupted_job_is_recovered_and_resumable(tmp_path):
    data_dir = tmp_path / "data"
    export_dir = tmp_path / "exports"
    ctx = AppContext(data_dir=data_dir, export_dir=export_dir)
    book_id = ctx.repo.upsert_book("Crash Book", None, "/tmp/crash.pdf", 4)
    job_id = ctx.repo.create_processing_job(book_id, "/tmp/crash.pdf", 1, 4, [1, 2, 3, 4], model=MODEL)
    ctx.repo.update_processing_job(job_id, status="running")
    ctx.repo.set_job_page_status(job_id, 1, "completed", chunks_total=2, chunks_done=2, translation_count=2)
    ctx.repo.set_job_page_status(job_id, 2, "processing", chunks_total=2, chunks_done=1)
    ctx.repo.set_job_page_status(job_id, 3, "failed", chunks_total=1, chunks_failed=1, error="خطا")
    ctx.repo.set_job_page_status(job_id, 4, "queued")
    ctx.close()

    # اجرای مجدد برنامه: تاریخچه حفظ می‌شود و کار نیمه‌تمام قابل ادامه است
    ctx2 = AppContext(data_dir=data_dir, export_dir=export_dir)
    try:
        job = ctx2.repo.get_processing_job(job_id)
        assert job is not None
        assert job["status"] == "interrupted"
        assert job["finished_at"] is not None
        pages = {p["page_number"]: p["status"] for p in ctx2.repo.list_job_pages(job_id)}
        assert pages == {1: "completed", 2: "pending", 3: "failed", 4: "pending"}
        assert job["pages_completed"] == 1 and job["pages_failed"] == 1 and job["pages_pending"] == 2
        assert ctx2.repo.latest_job_page_statuses(book_id) == {1: "completed", 2: "pending", 3: "failed", 4: "pending"}

        # ادامه: فقط صفحات 2، 3 و 4 پردازش می‌شوند
        backend = FakeBackend(reply="ادامه ترجمه.")
        service = make_service(ctx2, backend)
        resumable = [(2, "Page two text."), (3, "Page three text."), (4, "Page four text.")]
        summary = service.batch_translate(book_id, resumable, job_id=job_id)
        assert summary["done"] == 3 and summary["failed"] == 0
        job = ctx2.repo.get_processing_job(job_id)
        assert job["status"] == "completed"
        pages = {p["page_number"]: p["status"] for p in ctx2.repo.list_job_pages(job_id)}
        assert pages == {1: "completed", 2: "completed", 3: "completed", 4: "completed"}
        # صفحه 1 دوباره ترجمه نشده است
        assert len(ctx2.repo.list_translations(book_id, limit=50)) == 3
    finally:
        ctx2.close()


def test_cancelled_job_keeps_finished_pages_and_marks_rest_pending(ctx):
    book_id = ctx.repo.upsert_book("Cancel Book", None, "/tmp/cancel.pdf", 2)
    job_id = ctx.repo.create_processing_job(book_id, "/tmp/cancel.pdf", 1, 2, [1, 2], model=MODEL)
    backend = FakeBackend(reply="ترجمه.")
    service = make_service(ctx, backend)
    cancel = __import__("threading").Event()
    progress_calls = {"n": 0}

    def progress(i, total, info):
        progress_calls["n"] += 1
        if progress_calls["n"] >= 1:
            cancel.set()

    summary = service.batch_translate(
        book_id,
        [(1, "First page text that is translated."), (2, "Second page text not reached.")],
        job_id=job_id,
        progress=progress,
        cancel_event=cancel,
    )
    assert summary["cancelled"] is True
    job = ctx.repo.get_processing_job(job_id)
    assert job["status"] == "cancelled"
    pages = {p["page_number"]: p["status"] for p in ctx.repo.list_job_pages(job_id)}
    assert pages == {1: "completed", 2: "pending"}
    assert job["pages_completed"] == 1 and job["pages_pending"] == 1


def test_theme_setting_persists_across_restart(tmp_path):
    from app.ui.theme import TOKENS, build_stylesheet, normalize_theme

    data_dir = tmp_path / "data"
    ctx = AppContext(data_dir=data_dir, export_dir=tmp_path / "exports")
    ctx.settings.set("theme", "warm")
    ctx.close()
    ctx2 = AppContext(data_dir=data_dir, export_dir=tmp_path / "exports")
    try:
        assert ctx2.settings.get("theme") == "warm"
    finally:
        ctx2.close()

    # هر سه سبک مجموعه Token کامل و مشترک دارند و QSS بدون جای‌نگهدار @ ساخته می‌شود
    required = {
        "bg", "surface", "elevated", "primary", "secondary", "accent", "text", "text_muted",
        "border", "success", "warning", "error", "info",
    }
    for name in ("light", "dark", "warm"):
        assert name in TOKENS
        assert required <= set(TOKENS[name])
        qss = build_stylesheet(name)
        assert "@" not in qss.split("QMainWindow")[0]
        assert "#" in qss
    assert normalize_theme("midnight") == "dark"
    assert normalize_theme("paper") == "warm"
