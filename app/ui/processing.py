"""مرکز پردازش: صف و تاریخچه پردازش‌های دسته‌ای، وضعیت تک‌تک صفحات و تاریخچه ترجمه."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.pdf_reader.document import PDFDocument, PDFError

from .widgets import format_duration, set_role, update_badge

JOB_STATUS: dict[str, tuple[str, str]] = {
    "queued": ("در صف", "info"),
    "running": ("در حال اجرا", "warning"),
    "completed": ("تکمیل‌شده", "success"),
    "failed": ("دارای خطا", "error"),
    "cancelled": ("متوقف‌شده", "muted"),
    "interrupted": ("نیمه‌تمام (قطع‌شده)", "warning"),
}

PAGE_STATUS: dict[str, tuple[str, str]] = {
    "pending": ("در انتظار", "muted"),
    "queued": ("در صف", "info"),
    "processing": ("در حال پردازش", "warning"),
    "completed": ("تکمیل‌شده", "success"),
    "failed": ("ناموفق", "error"),
    "skipped": ("از قبل ترجمه‌شده", "info"),
}

PAGE_MARK_COLOR = {
    "completed": "#1f9d61",
    "skipped": "#2a7fc4",
    "processing": "#d69a1c",
    "queued": "#8a94a3",
    "pending": "#9aa3b0",
    "failed": "#d0483c",
}


def job_status_text(status: str) -> tuple[str, str]:
    return JOB_STATUS.get(status, (status or "نامشخص", "muted"))


def page_status_text(status: str) -> tuple[str, str]:
    return PAGE_STATUS.get(status, (status or "نامشخص", "muted"))


def _parse_ts(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.strptime(str(value)[:19], "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None


def job_duration(job: dict) -> str:
    start = _parse_ts(job.get("started_at") or job.get("created_at"))
    end = _parse_ts(job.get("finished_at"))
    if start is None:
        return "—"
    if end is None:
        end = datetime.now()
    seconds = max(0, int((end - start).total_seconds()))
    return format_duration(seconds)


def job_progress(job: dict) -> tuple[int, int, int]:
    """(درصد، تعداد صفحات انجام‌شده، تعداد کل صفحات)"""
    total = int(job.get("pages_total") or 0)
    completed = int(job.get("pages_completed") or 0)
    skipped = int(job.get("pages_skipped") or 0)
    failed = int(job.get("pages_failed") or 0)
    done = completed + skipped + failed
    percent = int(round(done * 100 / total)) if total else 0
    return min(100, percent), done, total


def _table_item(text: str, *, center: bool = False) -> QTableWidgetItem:
    item = QTableWidgetItem(str(text))
    item.setFlags(item.flags() & ~Qt.ItemIsEditable)
    if center:
        item.setTextAlignment(Qt.AlignCenter)
    return item


# ============================================================================
# Processing Center
# ============================================================================
class ProcessingCenterWidget(QWidget):
    openPageRequested = Signal(int, int)  # (book_id, page_number)
    jobFinished = Signal(int)

    def __init__(self, host, parent=None):
        super().__init__(parent)
        self.host = host
        self.repo = host.ctx.repo
        self._jobs: dict[int, dict] = {}
        self._pages: list[dict] = []
        self._worker = None
        self._timer = QTimer(self)
        self._timer.setInterval(2500)
        self._timer.timeout.connect(self._live_refresh)

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(12)

        header = QHBoxLayout()
        title_box = QVBoxLayout()
        title = QLabel("مرکز پردازش")
        set_role(title, "title")
        subtitle = QLabel("همه پردازش‌های دسته‌ای، وضعیت تک‌تک صفحات و محل ذخیره خروجی‌ها")
        set_role(subtitle, "hint")
        title_box.addWidget(title)
        title_box.addWidget(subtitle)
        header.addLayout(title_box, 1)
        self.refreshBtn = QPushButton("به‌روزرسانی")
        self.refreshBtn.clicked.connect(self.refresh)
        header.addWidget(self.refreshBtn)
        root.addLayout(header)

        jobs_panel = QFrame()
        jobs_panel.setProperty("role", "panel")
        jobs_layout = QVBoxLayout(jobs_panel)
        jobs_layout.setContentsMargins(12, 12, 12, 12)
        jobs_layout.setSpacing(8)
        self.jobsEmpty = QLabel(
            "هنوز پردازش دسته‌ای انجام نشده است. از Reader یا دکمه «پردازش دسته‌ای صفحات» یک محدوده صفحه را شروع کنید."
        )
        self.jobsEmpty.setWordWrap(True)
        set_role(self.jobsEmpty, "hint")
        self.jobsEmpty.setAlignment(Qt.AlignCenter)
        self.jobsTable = QTableWidget(0, 9)
        self.jobsTable.setHorizontalHeaderLabels(
            ["شناسه", "سند", "محدوده صفحات", "وضعیت", "پیشرفت", "موفق", "ناموفق", "باقی‌مانده", "مدت"]
        )
        self.jobsTable.verticalHeader().setVisible(False)
        self.jobsTable.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.jobsTable.setSelectionMode(QAbstractItemView.SingleSelection)
        self.jobsTable.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.jobsTable.setAlternatingRowColors(True)
        self.jobsTable.setMinimumHeight(170)
        hh = self.jobsTable.horizontalHeader()
        hh.setSectionResizeMode(1, QHeaderView.Stretch)
        for col in (0, 2, 3, 4, 5, 6, 7, 8):
            hh.setSectionResizeMode(col, QHeaderView.ResizeToContents)
        self.jobsTable.itemSelectionChanged.connect(self._on_job_selected)
        jobs_layout.addWidget(self.jobsTable)
        jobs_layout.addWidget(self.jobsEmpty)
        root.addWidget(jobs_panel, 1)

        detail = QFrame()
        detail.setProperty("role", "panel")
        detail_layout = QVBoxLayout(detail)
        detail_layout.setContentsMargins(14, 12, 14, 12)
        detail_layout.setSpacing(8)

        top = QHBoxLayout()
        self.jobTitleLabel = QLabel("جزئیات پردازش")
        set_role(self.jobTitleLabel, "section")
        top.addWidget(self.jobTitleLabel)
        self.jobStatusBadge = QLabel("—")
        self.jobStatusBadge.setProperty("role", "badge")
        top.addWidget(self.jobStatusBadge)
        top.addStretch(1)
        self.resumeBtn = QPushButton("ادامه / تلاش مجدد ناموفق‌ها")
        self.resumeBtn.setProperty("role", "primary")
        self.resumeBtn.clicked.connect(self.resume_selected)
        self.openPageBtn = QPushButton("باز کردن صفحه در Reader")
        self.openPageBtn.clicked.connect(self._open_selected_page)
        self.openOutputBtn = QPushButton("باز کردن پوشه خروجی")
        self.openOutputBtn.clicked.connect(self._open_output)
        self.viewTranslationsBtn = QPushButton("مشاهده ترجمه صفحه")
        self.viewTranslationsBtn.clicked.connect(self._show_selected_translation)
        for btn in (self.resumeBtn, self.openPageBtn, self.openOutputBtn, self.viewTranslationsBtn):
            top.addWidget(btn)
        detail_layout.addLayout(top)

        self.jobMetaLabel = QLabel("")
        self.jobMetaLabel.setWordWrap(True)
        self.jobMetaLabel.setTextInteractionFlags(Qt.TextSelectableByMouse)
        set_role(self.jobMetaLabel, "hint")
        detail_layout.addWidget(self.jobMetaLabel)
        self.jobErrorLabel = QLabel("")
        self.jobErrorLabel.setWordWrap(True)
        set_role(self.jobErrorLabel, "error")
        self.jobErrorLabel.setVisible(False)
        detail_layout.addWidget(self.jobErrorLabel)

        self.jobProgressBar = QProgressBar()
        self.jobProgressBar.setRange(0, 100)
        self.jobProgressBar.setValue(0)
        detail_layout.addWidget(self.jobProgressBar)

        lower = QHBoxLayout()
        lower.setSpacing(10)
        self.pagesTable = QTableWidget(0, 6)
        self.pagesTable.setHorizontalHeaderLabels(["صفحه", "وضعیت", "قطعات", "موفق", "ناموفق", "خطا"])
        self.pagesTable.verticalHeader().setVisible(False)
        self.pagesTable.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.pagesTable.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.pagesTable.setAlternatingRowColors(True)
        ph = self.pagesTable.horizontalHeader()
        ph.setSectionResizeMode(5, QHeaderView.Stretch)
        for col in range(5):
            ph.setSectionResizeMode(col, QHeaderView.ResizeToContents)
        self.pagesTable.itemDoubleClicked.connect(lambda *_: self._open_selected_page())
        self.pagesTable.itemSelectionChanged.connect(self._on_page_selected)
        lower.addWidget(self.pagesTable, 3)

        preview_col = QVBoxLayout()
        preview_hint = QLabel("پیش‌نمایش ترجمه صفحه انتخاب‌شده")
        set_role(preview_hint, "hint")
        preview_col.addWidget(preview_hint)
        self.translationPreview = QPlainTextEdit()
        self.translationPreview.setReadOnly(True)
        self.translationPreview.setPlaceholderText("یک صفحه را انتخاب کنید تا ترجمه ذخیره‌شده آن نمایش داده شود.")
        preview_col.addWidget(self.translationPreview)
        lower.addLayout(preview_col, 2)
        detail_layout.addLayout(lower, 1)
        root.addWidget(detail, 2)

        self._update_actions()

    # ------------------------------------------------------------------ data
    def refresh(self) -> None:
        selected = self.selected_job_id()
        try:
            jobs = self.repo.list_processing_jobs(100)
        except Exception:
            jobs = []
        self._jobs = {int(j["id"]): j for j in jobs}
        table = self.jobsTable
        table.blockSignals(True)
        table.setRowCount(len(jobs))
        for row, job in enumerate(jobs):
            percent, done, total = job_progress(job)
            status_text, _tone = job_status_text(str(job.get("status")))
            failed = int(job.get("pages_failed") or 0)
            remaining = max(0, total - done)
            values = [
                str(job["id"]),
                job.get("book_title") or "بدون عنوان",
                f"{job.get('page_start')} – {job.get('page_end')}",
                status_text,
                f"{percent}٪ ({done}/{total})",
                str(int(job.get("pages_completed") or 0) + int(job.get("pages_skipped") or 0)),
                str(failed),
                str(remaining),
                job_duration(job),
            ]
            for col, value in enumerate(values):
                item = _table_item(value, center=col != 1)
                if col == 0:
                    item.setData(Qt.UserRole, int(job["id"]))
                if col == 3:
                    item.setForeground(QColor(_job_status_qcolor(str(job.get("status")))))
                table.setItem(row, col, item)
        table.blockSignals(False)
        self.jobsEmpty.setVisible(not jobs)
        table.setVisible(bool(jobs))
        if jobs:
            target = selected if selected in self._jobs else int(jobs[0]["id"])
            self.select_job(target)
        else:
            self._pages = []
            self.pagesTable.setRowCount(0)
            self._reset_detail()
        self._sync_timer()

    def _sync_timer(self) -> None:
        active = any(str(j.get("status")) in ("running", "queued") for j in self._jobs.values())
        if active and not self._timer.isActive():
            self._timer.start()
        elif not active and self._timer.isActive():
            self._timer.stop()

    def _live_refresh(self) -> None:
        # هنگام اجرا فقط جدول و جزئیات همان کار به‌روز می‌شود
        if self._worker is not None and self._worker.isRunning():
            self.refresh()

    def selected_job_id(self) -> int | None:
        rows = self.jobsTable.selectionModel().selectedRows() if self.jobsTable.selectionModel() else []
        if rows:
            item = self.jobsTable.item(rows[0].row(), 0)
            if item is not None:
                return int(item.data(Qt.UserRole))
        return None

    def selected_page(self) -> int | None:
        rows = self.pagesTable.selectionModel().selectedRows() if self.pagesTable.selectionModel() else []
        if rows:
            item = self.pagesTable.item(rows[0].row(), 0)
            if item is not None:
                return int(item.data(Qt.UserRole) or item.text())
        return None

    def select_job(self, job_id: int) -> None:
        if job_id not in self._jobs:
            return
        for row in range(self.jobsTable.rowCount()):
            item = self.jobsTable.item(row, 0)
            if item is not None and int(item.data(Qt.UserRole)) == int(job_id):
                self.jobsTable.setCurrentCell(row, 0)
                break
        self._load_job(job_id)

    def _on_job_selected(self) -> None:
        job_id = self.selected_job_id()
        if job_id is not None:
            self._load_job(job_id)

    def _reset_detail(self) -> None:
        self.jobTitleLabel.setText("جزئیات پردازش")
        update_badge(self.jobStatusBadge, "—", None)
        self.jobMetaLabel.setText("")
        self.jobErrorLabel.setVisible(False)
        self.jobProgressBar.setValue(0)
        self.translationPreview.clear()
        self._update_actions()

    def _load_job(self, job_id: int) -> None:
        job = self.repo.get_processing_job(job_id)
        if not job:
            return
        self._jobs[int(job_id)] = job
        self.jobTitleLabel.setText(f"پردازش #{job_id} — {job.get('book_title') or 'بدون عنوان'}")
        status_text, tone = job_status_text(str(job.get("status")))
        update_badge(self.jobStatusBadge, status_text, tone)
        percent, done, total = job_progress(job)
        self.jobProgressBar.setValue(percent)
        self.jobProgressBar.setFormat(f"{percent}%  —  {done} از {total} صفحه")
        completed = int(job.get("pages_completed") or 0)
        skipped = int(job.get("pages_skipped") or 0)
        failed = int(job.get("pages_failed") or 0)
        pending = int(job.get("pages_pending") or 0) + int(job.get("pages_processing") or 0)
        output_dir = job.get("output_dir") or self.host.ctx.settings.export_dir()
        meta_lines = [
            f"سند: {job.get('book_title') or '—'}  |  فایل: {job.get('source_file') or '—'}",
            f"محدوده: صفحه {job.get('page_start')} تا {job.get('page_end')}  |  "
            f"تکمیل‌شده: {completed}  |  از قبل ترجمه‌شده: {skipped}  |  ناموفق: {failed}  |  باقی‌مانده: {pending}",
            f"مدل: {job.get('model') or '—'}  |  شروع: {job.get('started_at') or job.get('created_at') or '—'}  |  "
            f"پایان: {job.get('finished_at') or '—'}  |  مدت: {job_duration(job)}",
            f"محل ذخیره ترجمه‌ها: پایگاه داده برنامه (جدول ترجمه‌ها)  |  پوشه خروجی Markdown: {output_dir}",
        ]
        self.jobMetaLabel.setText("\n".join(meta_lines))
        error_text = str(job.get("error") or "").strip()
        self.jobErrorLabel.setText(f"خطا: {error_text}" if error_text else "")
        self.jobErrorLabel.setVisible(bool(error_text))

        self._pages = self.repo.list_job_pages(job_id)
        table = self.pagesTable
        table.setRowCount(len(self._pages))
        for row, page in enumerate(self._pages):
            st_text, _tone = page_status_text(str(page.get("status")))
            chunks_total = int(page.get("chunks_total") or 0)
            chunks_done = int(page.get("chunks_done") or 0)
            values = [
                str(page.get("page_number")),
                st_text,
                f"{chunks_done}/{chunks_total}" if chunks_total else "—",
                str(page.get("chunks_done") or 0),
                str(page.get("chunks_failed") or 0),
                page.get("error") or "",
            ]
            for col, value in enumerate(values):
                item = _table_item(value, center=col != 5)
                if col == 0:
                    item.setData(Qt.UserRole, int(page.get("page_number") or 0))
                if col == 1:
                    item.setForeground(QColor(_page_status_qcolor(str(page.get("status")))))
                if col == 5 and value:
                    item.setToolTip(str(value))
                table.setItem(row, col, item)
        self.translationPreview.clear()
        self._update_actions()

    def _update_actions(self) -> None:
        job_id = self.selected_job_id()
        job = self._jobs.get(job_id) if job_id is not None else None
        has_job = job is not None
        running = self._worker is not None and self._worker.isRunning()
        self.openOutputBtn.setEnabled(has_job or True)
        self.openPageBtn.setEnabled(has_job and self.selected_page() is not None)
        self.viewTranslationsBtn.setEnabled(has_job and self.selected_page() is not None)
        self.resumeBtn.setEnabled(has_job and not running)
        if has_job:
            failed = int(job.get("pages_failed") or 0)
            pending = int(job.get("pages_pending") or 0) + int(job.get("pages_processing") or 0)
            status = str(job.get("status"))
            self.resumeBtn.setText("ادامه پردازش" if status == "interrupted" else ("تلاش مجدد ناموفق‌ها" if failed and not pending else "ادامه / تلاش مجدد"))
            self.resumeBtn.setToolTip(
                f"{pending} صفحه باقی‌مانده و {failed} صفحه ناموفق. صفحات تکمیل‌شده دوباره ترجمه نمی‌شوند."
            )

    def _on_page_selected(self) -> None:
        self._update_actions()
        self._show_selected_translation()

    def _show_selected_translation(self) -> None:
        job = self._current_job()
        page = self.selected_page()
        if not job or page is None:
            self.translationPreview.clear()
            return
        try:
            rows = self.repo.list_all_translations(limit=500, book_id=int(job["book_id"]))
        except Exception as exc:
            self.translationPreview.setPlainText(f"خواندن ترجمه‌ها ناموفق بود: {exc}")
            return
        parts: list[str] = []
        for row in rows:
            if int(row.get("page_number") or 0) != page:
                continue
            parts.append(f"— {row.get('created_at') or ''}\n{row.get('translation') or ''}\n")
        if not parts:
            self.translationPreview.setPlainText("برای این صفحه ترجمه ذخیره‌شده‌ای پیدا نشد.")
        else:
            self.translationPreview.setPlainText("\n".join(parts))

    def _open_selected_page(self) -> None:
        job = self._current_job()
        page = self.selected_page()
        if job and page is not None:
            self.openPageRequested.emit(int(job["book_id"]), int(page))

    def _current_job(self) -> dict | None:
        job_id = self.selected_job_id()
        return self._jobs.get(job_id) if job_id is not None else None

    def _open_output(self) -> None:
        job = self._current_job()
        target = str((job or {}).get("output_dir") or self.host.ctx.settings.export_dir())
        self.host.open_path_in_explorer(target, job=job)

    def resume_selected(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        job = self._current_job()
        if not job:
            return
        job_id = int(job["id"])
        pages = [
            p
            for p in self._pages
            if str(p.get("status")) in ("failed", "pending", "queued", "processing")
        ]
        if not pages:
            QMessageBox.information(self, "مرکز پردازش", "همه صفحات این پردازش تکمیل شده‌اند؛ کاری برای ادامه نیست.")
            return
        path = str(job.get("book_path") or job.get("source_file") or "")
        if not Path(path).exists():
            QMessageBox.warning(self, "مرکز پردازش", f"فایل PDF در مسیر زیر پیدا نشد:\n{path}")
            return
        try:
            doc = PDFDocument(path)
        except (PDFError, Exception) as exc:
            QMessageBox.warning(self, "مرکز پردازش", f"باز کردن PDF ناموفق بود: {exc}")
            return
        try:
            page_numbers = sorted(int(p["page_number"]) for p in pages)
            page_texts = [(n, doc.page_text(n)) for n in page_numbers]
        finally:
            doc.close()
        if not any(text.strip() for _n, text in page_texts):
            QMessageBox.information(self, "مرکز پردازش", "در صفحات باقی‌مانده متن قابل استخراجی پیدا نشد.")
            return
        ctx = self.host.ctx
        for page in pages:
            self.repo.set_job_page_status(
                job_id, int(page["page_number"]), "queued", chunks_total=0, chunks_done=0, chunks_failed=0, translation_count=0, error=None
            )
        self.repo.update_processing_job(job_id, error=None)
        allow_cloud = self.host.allow_cloud_use(silent=True)

        def fn(worker):
            return ctx.translations.batch_translate(
                int(job["book_id"]),
                page_texts,
                progress=lambda i, t, info: worker.progress.emit({"i": i, "total": t, "info": info}),
                cancel_event=worker.cancel_event,
                allow_cloud=allow_cloud,
                job_id=job_id,
            )

        def on_progress(_data):
            self._load_job(job_id)

        def on_success(_summary):
            self._worker = None
            self.refresh()
            self.select_job(job_id)
            self.jobFinished.emit(job_id)
            self._sync_timer()

        def on_error(message):
            self._worker = None
            try:
                self.repo.update_processing_job(job_id, status="failed", error=str(message))
            except Exception:
                pass
            self.refresh()
            self.select_job(job_id)
            QMessageBox.warning(self, "مرکز پردازش", f"ادامه پردازش ناموفق بود: {message}")

        def on_cancelled():
            self._worker = None
            self.refresh()

        self._worker = self.host.run_worker(
            fn,
            on_success=on_success,
            on_error=on_error,
            on_cancelled=on_cancelled,
            on_progress=on_progress,
            on_cancel=ctx.ai.cancel,
        )
        self._update_actions()
        self._sync_timer()


def _job_status_qcolor(status: str) -> str:
    tones = {"completed": "#1f7a4d", "failed": "#b3261e", "running": "#9a6400", "interrupted": "#9a6400", "cancelled": "#6a7079"}
    return tones.get(status, "#6a7079")


def _page_status_qcolor(status: str) -> str:
    return {
        "completed": "#1f7a4d",
        "skipped": "#2a5f9e",
        "processing": "#9a6400",
        "failed": "#b3261e",
    }.get(status, "#6a7079")


# ============================================================================
# Page status dialog ( از Reader باز می‌شود )
# ============================================================================
class PageStatusDialog(QDialog):
    pageSelected = Signal(int)

    def __init__(self, repo, book_id: int, page_count: int, current_page: int = 1, parent=None):
        super().__init__(parent)
        self.repo = repo
        self.book_id = int(book_id)
        self.page_count = max(0, int(page_count or 0))
        self.setWindowTitle("وضعیت صفحات پردازش‌شده")
        self.resize(420, 520)

        root = QVBoxLayout(self)
        hint = QLabel(
            "رنگ هر صفحه وضعیت آن را در جدیدترین پردازش نشان می‌دهد: سبز تکمیل‌شده، آبی از قبل ترجمه‌شده، "
            "زرد در حال پردازش، قرمز ناموفق، خاکستری در انتظار. روی صفحه دوبار کلیک کنید تا در Reader باز شود."
        )
        hint.setWordWrap(True)
        set_role(hint, "hint")
        root.addWidget(hint)

        legend = QHBoxLayout()
        legend.setSpacing(10)
        for key in ("completed", "skipped", "processing", "queued", "failed", "pending"):
            dot = QLabel("●")
            dot.setStyleSheet(f"color: {PAGE_MARK_COLOR.get(key, '#9aa3b0')}; font-size: 16px;")
            text = QLabel(page_status_text(key)[0])
            set_role(text, "hint")
            legend.addWidget(dot)
            legend.addWidget(text)
        legend.addStretch(1)
        root.addLayout(legend)

        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["صفحه", "وضعیت", "توضیح"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.itemDoubleClicked.connect(self._accept_row)
        root.addWidget(self.table, 1)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.openBtn = QPushButton("باز کردن صفحه")
        self.openBtn.setProperty("role", "primary")
        self.openBtn.clicked.connect(self._accept_current)
        close = QPushButton("بستن")
        close.clicked.connect(self.reject)
        buttons.addWidget(self.openBtn)
        buttons.addWidget(close)
        root.addLayout(buttons)

        try:
            statuses = self.repo.latest_job_page_statuses(self.book_id)
        except Exception:
            statuses = {}
        numbers = sorted(set(range(1, self.page_count + 1)) | set(statuses))
        self.table.setRowCount(len(numbers))
        selected_row = 0
        for row, number in enumerate(numbers):
            status = statuses.get(number, "pending")
            st_text, tone = page_status_text(status)
            item = _table_item(str(number), center=True)
            item.setData(Qt.UserRole, number)
            color = PAGE_MARK_COLOR.get(status, "#9aa3b0")
            item.setForeground(QColor(color))
            item.setToolTip("این صفحه در پردازش‌های اخیر این کتاب وضعیتی ندارد." if number not in statuses else "")
            self.table.setItem(row, 0, item)
            status_item = _table_item(st_text, center=True)
            status_item.setForeground(QColor(color))
            self.table.setItem(row, 1, status_item)
            note = "—" if number in statuses else "هنوز پردازش نشده"
            self.table.setItem(row, 2, _table_item(note))
            if number == current_page:
                selected_row = row
        if numbers:
            self.table.setCurrentCell(selected_row, 0)

    def _row_page(self, row: int) -> int | None:
        item = self.table.item(row, 0)
        return int(item.data(Qt.UserRole)) if item is not None else None

    def _accept_row(self, item: QTableWidgetItem) -> None:
        page = self._row_page(item.row())
        if page is not None:
            self.pageSelected.emit(page)
            self.accept()

    def _accept_current(self) -> None:
        rows = self.table.selectionModel().selectedRows() if self.table.selectionModel() else []
        if rows:
            page = self._row_page(rows[0].row())
            if page is not None:
                self.pageSelected.emit(page)
                self.accept()


# ============================================================================
# Translation History
# ============================================================================
class HistoryWidget(QWidget):
    openPageRequested = Signal(int, int)  # (book_id, page_number)

    def __init__(self, host, parent=None):
        super().__init__(parent)
        self.host = host
        self.repo = host.ctx.repo
        self._rows: list[dict] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(12)

        header = QHBoxLayout()
        title_box = QVBoxLayout()
        title = QLabel("تاریخچه ترجمه")
        set_role(title, "title")
        subtitle = QLabel("همه ترجمه‌های ذخیره‌شده (انتخاب متن، ترجمه صفحه و پردازش دسته‌ای)")
        set_role(subtitle, "hint")
        title_box.addWidget(title)
        title_box.addWidget(subtitle)
        header.addLayout(title_box, 1)
        self.searchEdit = QLineEdit()
        self.searchEdit.setPlaceholderText("جست‌وجو در متن یا نام کتاب...")
        self.searchEdit.setClearButtonEnabled(True)
        self.searchEdit.setMinimumWidth(220)
        self.searchEdit.textChanged.connect(self._apply_filter)
        header.addWidget(self.searchEdit)
        self.refreshBtn = QPushButton("به‌روزرسانی")
        self.refreshBtn.clicked.connect(self.refresh)
        header.addWidget(self.refreshBtn)
        root.addLayout(header)

        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(["شناسه", "کتاب", "صفحه", "نوع", "مدل", "زمان", "متن ترجمه"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(6, QHeaderView.Stretch)
        for col in range(6):
            hh.setSectionResizeMode(col, QHeaderView.ResizeToContents)
        self.table.itemSelectionChanged.connect(self._show_detail)
        self.table.itemDoubleClicked.connect(lambda *_: self._open_selected())
        root.addWidget(self.table, 2)

        lower = QFrame()
        lower.setProperty("role", "panel")
        lower_layout = QVBoxLayout(lower)
        lower_layout.setContentsMargins(12, 10, 12, 10)
        row = QHBoxLayout()
        self.detailTitle = QLabel("ترجمه انتخاب‌شده")
        set_role(self.detailTitle, "section")
        row.addWidget(self.detailTitle, 1)
        self.openBtn = QPushButton("باز کردن صفحه در Reader")
        self.openBtn.setProperty("role", "primary")
        self.openBtn.clicked.connect(self._open_selected)
        self.openBtn.setEnabled(False)
        row.addWidget(self.openBtn)
        lower_layout.addLayout(row)
        self.sourceView = QPlainTextEdit()
        self.sourceView.setReadOnly(True)
        self.sourceView.setPlaceholderText("متن مبدأ انگلیسی اینجا نمایش داده می‌شود.")
        self.sourceView.setMaximumHeight(96)
        lower_layout.addWidget(self.sourceView)
        self.translationView = QPlainTextEdit()
        self.translationView.setReadOnly(True)
        self.translationView.setPlaceholderText("ترجمه فارسی اینجا نمایش داده می‌شود.")
        lower_layout.addWidget(self.translationView, 1)
        root.addWidget(lower, 2)

    SCOPE_LABELS = {"selection": "انتخاب متن", "page": "صفحه", "batch": "پردازش دسته‌ای", "paragraph": "پاراگراف"}

    def refresh(self) -> None:
        try:
            self._rows = self.repo.list_all_translations(300)
        except Exception:
            self._rows = []
        self._apply_filter()

    def _apply_filter(self) -> None:
        query = self.searchEdit.text().strip().lower()
        rows = self._rows
        if query:
            rows = [
                r
                for r in rows
                if query in str(r.get("source_text") or "").lower()
                or query in str(r.get("translation") or "").lower()
                or query in str(r.get("book_title") or "").lower()
            ]
        self._filtered = rows
        selected_id = self.selected_row()["id"] if self.selected_row() else None
        self.table.setRowCount(len(rows))
        for row_index, item in enumerate(rows):
            preview = " ".join(str(item.get("translation") or "").split())[:90]
            values = [
                str(item["id"]),
                item.get("book_title") or "—",
                str(item.get("page_number") or "—"),
                self.SCOPE_LABELS.get(str(item.get("scope")), str(item.get("scope") or "—")),
                item.get("model") or "—",
                str(item.get("created_at") or ""),
                preview,
            ]
            for col, value in enumerate(values):
                cell = _table_item(value, center=col in (0, 2, 3))
                if col == 0:
                    cell.setData(Qt.UserRole, int(item["id"]))
                self.table.setItem(row_index, col, cell)
        self.openBtn.setEnabled(False)
        if selected_id is not None:
            for row_index, item in enumerate(rows):
                if int(item["id"]) == selected_id:
                    self.table.setCurrentCell(row_index, 0)
                    break
        elif rows:
            self.table.setCurrentCell(0, 0)

    def selected_row(self) -> dict | None:
        rows = self.table.selectionModel().selectedRows() if self.table.selectionModel() else []
        if not rows:
            return None
        cell = self.table.item(rows[0].row(), 0)
        if cell is None:
            return None
        target = int(cell.data(Qt.UserRole))
        return next((r for r in getattr(self, "_filtered", []) if int(r["id"]) == target), None)

    def _show_detail(self) -> None:
        row = self.selected_row()
        self.openBtn.setEnabled(bool(row and row.get("page_number")))
        if not row:
            self.sourceView.clear()
            self.translationView.clear()
            return
        self.detailTitle.setText(
            f"ترجمه #{row['id']} — {row.get('book_title') or ''} — صفحه {row.get('page_number') or '—'}"
        )
        self.sourceView.setPlainText(str(row.get("source_text") or ""))
        self.translationView.setPlainText(str(row.get("translation") or ""))

    def _open_selected(self) -> None:
        row = self.selected_row()
        if row and row.get("page_number"):
            self.openPageRequested.emit(int(row["book_id"]), int(row["page_number"]))
