"""صفحه اصلی (Home): داده‌های واقعی مطالعه، پردازش‌ها و وضعیت موتور ترجمه."""
from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .processing import job_progress, job_status_text, _job_status_qcolor
from .widgets import format_duration, set_role, update_badge


def _fmt_time(value) -> str:
    text = str(value or "—").strip()
    if "T" in text:
        text = text.replace("T", " ")
    return text[:19] if text and text != "—" else "—"


class DashboardWidget(QWidget):
    openBookRequested = Signal(int)
    openProcessingRequested = Signal(int)
    openProcessingCenterRequested = Signal()
    openPdfRequested = Signal()

    def __init__(self, repo, parent=None, ctx=None):
        super().__init__(parent)
        self.repo = repo
        self.ctx = ctx
        self._card_values: dict[str, QLabel] = {}
        self._books: list[dict[str, Any]] = []
        self._jobs: list[dict[str, Any]] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(14)

        # ------------------------------------------------------------ header
        header = QHBoxLayout()
        title_box = QVBoxLayout()
        title = QLabel("میز مطالعه")
        set_role(title, "title")
        self.subtitleLabel = QLabel("خلاصه واقعی کتاب‌ها، پردازش‌ها و وضعیت موتور ترجمه")
        set_role(self.subtitleLabel, "hint")
        title_box.addWidget(title)
        title_box.addWidget(self.subtitleLabel)
        header.addLayout(title_box, 1)
        self.engineBadge = QLabel("موتور ترجمه: —")
        self.engineBadge.setProperty("role", "badge")
        header.addWidget(self.engineBadge)
        header.addSpacing(8)
        self.openPdfBtn = QPushButton("باز کردن PDF")
        self.openPdfBtn.clicked.connect(self.openPdfRequested.emit)
        header.addWidget(self.openPdfBtn)
        self.continueBtn = QPushButton("ادامه مطالعه")
        self.continueBtn.setProperty("role", "primary")
        self.continueBtn.clicked.connect(self._continue_latest)
        header.addWidget(self.continueBtn)
        root.addLayout(header)

        # ------------------------------------------------------- hero: continue
        self.hero = QFrame()
        self.hero.setProperty("role", "hero")
        hero_layout = QHBoxLayout(self.hero)
        hero_layout.setContentsMargins(18, 14, 18, 14)
        hero_text = QVBoxLayout()
        self.heroTitle = QLabel("آماده شروع")
        set_role(self.heroTitle, "section")
        self.heroDetail = QLabel("هنوز کتابی باز نشده است. با «باز کردن PDF» شروع کنید.")
        set_role(self.heroDetail, "hint")
        self.heroDetail.setWordWrap(True)
        hero_text.addWidget(self.heroTitle)
        hero_text.addWidget(self.heroDetail)
        hero_layout.addLayout(hero_text, 1)
        self.heroBtn = QPushButton("باز کردن کتاب")
        self.heroBtn.setProperty("role", "primary")
        self.heroBtn.clicked.connect(self._continue_latest)
        hero_layout.addWidget(self.heroBtn)
        root.addWidget(self.hero)

        # -------------------------------------------------------------- stats
        cards_row = QHBoxLayout()
        cards_row.setSpacing(10)
        cards = [
            ("books", "کتاب‌ها"),
            ("translations", "ترجمه‌های ذخیره‌شده"),
            ("vocab", "واژگان ذخیره‌شده"),
            ("learned", "واژگان یادگرفته‌شده"),
            ("notes", "یادداشت‌ها"),
            ("study_seconds", "زمان مطالعه"),
        ]
        for key, caption in cards:
            card = QFrame()
            card.setProperty("role", "stat")
            lay = QVBoxLayout(card)
            lay.setContentsMargins(14, 10, 14, 10)
            lay.setSpacing(2)
            value_label = QLabel("0")
            set_role(value_label, "card")
            cap_label = QLabel(caption)
            set_role(cap_label, "hint")
            lay.addWidget(value_label)
            lay.addWidget(cap_label)
            cards_row.addWidget(card, 1)
            self._card_values[key] = value_label
        root.addLayout(cards_row)

        # --------------------------------------------------------- main columns
        columns = QHBoxLayout()
        columns.setSpacing(14)

        # recent books
        books_col = QVBoxLayout()
        books_header = QHBoxLayout()
        books_label = QLabel("کتاب‌های اخیر")
        set_role(books_label, "section")
        books_header.addWidget(books_label)
        books_header.addStretch(1)
        books_col.addLayout(books_header)
        self.booksTable = QListWidget()
        self.booksTable.setAlternatingRowColors(True)
        self.booksTable.setWordWrap(True)
        self.booksTable.itemDoubleClicked.connect(self._open_book_item)
        self.booksTable.itemActivated.connect(self._open_book_item)
        books_col.addWidget(self.booksTable, 1)
        columns.addLayout(books_col, 3)

        # processing jobs
        jobs_col = QVBoxLayout()
        jobs_header = QHBoxLayout()
        jobs_label = QLabel("پردازش‌های اخیر")
        set_role(jobs_label, "section")
        jobs_header.addWidget(jobs_label)
        jobs_header.addStretch(1)
        all_jobs = QPushButton("مرکز پردازش")
        all_jobs.setProperty("role", "ghost")
        all_jobs.clicked.connect(self.openProcessingCenterRequested.emit)
        jobs_header.addWidget(all_jobs)
        jobs_col.addLayout(jobs_header)
        self.jobsList = QListWidget()
        self.jobsList.setAlternatingRowColors(True)
        self.jobsList.setWordWrap(True)
        self.jobsList.itemDoubleClicked.connect(self._open_job_item)
        self.jobsList.itemActivated.connect(self._open_job_item)
        jobs_col.addWidget(self.jobsList, 1)
        columns.addLayout(jobs_col, 2)

        root.addLayout(columns, 3)

        # --------------------------------------------------- recent notes/trans
        bottom = QHBoxLayout()
        bottom.setSpacing(14)
        notes_col = QVBoxLayout()
        notes_label = QLabel("یادداشت‌های اخیر")
        set_role(notes_label, "section")
        notes_col.addWidget(notes_label)
        self.notesList = QListWidget()
        self.notesList.setWordWrap(True)
        notes_col.addWidget(self.notesList)
        bottom.addLayout(notes_col, 1)

        trans_col = QVBoxLayout()
        trans_label = QLabel("ترجمه‌های اخیر")
        set_role(trans_label, "section")
        trans_col.addWidget(trans_label)
        self.translationsList = QListWidget()
        self.translationsList.setWordWrap(True)
        trans_col.addWidget(self.translationsList)
        bottom.addLayout(trans_col, 1)
        root.addLayout(bottom, 2)

    # ------------------------------------------------------------------ data
    def refresh(self) -> None:
        try:
            summary = self.repo.dashboard_summary()
        except Exception:
            summary = {"totals": {}, "books": [], "recent_notes": [], "recent_translations": []}
        totals = summary["totals"]
        for key, label in self._card_values.items():
            if key == "study_seconds":
                label.setText(format_duration(totals.get("study_seconds", 0)))
            else:
                label.setText(str(totals.get(key, 0)))
        books = summary["books"]
        self._books = books
        self.continueBtn.setEnabled(bool(books))
        self.heroBtn.setEnabled(bool(books))

        # hero = آخرین کتاب بازشده
        if books:
            latest = books[0]
            page_count = int(latest.get("page_count") or 0)
            last_page = int(latest.get("last_page") or 1)
            percent = min(100, round(last_page / page_count * 100)) if page_count else 0
            self.heroTitle.setText(f"ادامه: {latest.get('title') or 'بدون عنوان'}")
            self.heroDetail.setText(
                f"صفحه {last_page} از {page_count} — {percent}٪ پیشرفت — "
                f"{latest.get('translation_count') or 0} ترجمه ذخیره‌شده — "
                f"آخرین باز کردن: ‎{_fmt_time(latest.get('last_opened_at'))}‎"
            )
            self.heroBtn.setText("ادامه مطالعه")
        else:
            self.heroTitle.setText("آماده شروع")
            self.heroDetail.setText("هنوز کتابی باز نشده است. با «باز کردن PDF» شروع کنید.")
            self.heroBtn.setText("باز کردن PDF")

        self.booksTable.clear()
        for book in books[:8]:
            item = QListWidgetItem(self._book_line(book))
            item.setData(Qt.UserRole, int(book["id"]))
            item.setToolTip(str(book.get("file_path") or ""))
            self.booksTable.addItem(item)
        if not books:
            placeholder = QListWidgetItem("هنوز کتابی باز نشده است. از نوار بالا «باز کردن PDF» را بزنید.")
            placeholder.setFlags(Qt.NoItemFlags)
            placeholder.setForeground(QColor("#8a94a3"))
            self.booksTable.addItem(placeholder)

        try:
            self._jobs = self.repo.list_processing_jobs(8)
        except Exception:
            self._jobs = []
        self.jobsList.clear()
        for job in self._jobs:
            percent, done, total = job_progress(job)
            st_text, _tone = job_status_text(str(job.get("status")))
            failed = int(job.get("pages_failed") or 0)
            line = (
                f"#{job['id']} — {job.get('book_title') or 'بدون عنوان'} — صفحات {job.get('page_start')}–{job.get('page_end')}\n"
                f"{st_text} — {percent}٪ ({done}/{total} صفحه)"
                + (f" — {failed} ناموفق" if failed else "")
            )
            item = QListWidgetItem(line)
            item.setData(Qt.UserRole, int(job["id"]))
            item.setForeground(QColor(_job_status_qcolor(str(job.get("status")))))
            self.jobsList.addItem(item)
        if not self._jobs:
            placeholder = QListWidgetItem("هنوز پردازش دسته‌ای انجام نشده است.")
            placeholder.setFlags(Qt.NoItemFlags)
            placeholder.setForeground(QColor("#8a94a3"))
            self.jobsList.addItem(placeholder)

        self.notesList.clear()
        for note in summary["recent_notes"]:
            page = f" — صفحه {note['page_number']}" if note.get("page_number") is not None else ""
            self.notesList.addItem(f"{note.get('title')}  [{note.get('book_title')}{page}]")
        if not summary["recent_notes"]:
            self.notesList.addItem("هنوز یادداشتی ثبت نشده است.")

        self.translationsList.clear()
        for item in summary["recent_translations"]:
            source = " ".join((item.get("source_text") or "").split())[:70]
            self.translationsList.addItem(f"[{item.get('book_title')}] {source}…")
        if not summary["recent_translations"]:
            self.translationsList.addItem("هنوز ترجمه‌ای ذخیره نشده است.")

        self.refresh_engine_status()

    def refresh_engine_status(self) -> None:
        text = "موتور ترجمه: —"
        tone = None
        ctx = self.ctx
        if ctx is not None:
            engine = getattr(ctx, "translation_engine", None)
            try:
                status = engine.status() if engine is not None else None
            except Exception:
                status = None
            if status:
                installed = bool(status.get("installed"))
                text = f"موتور ترجمه: {'Hy-MT3 آماده' if installed else 'Hy-MT3 نصب نیست'}"
                if installed:
                    backend = "Ollama" if status.get("backend") == "ollama" else "llama.cpp"
                    text += f" — {backend}"
                tone = "success" if installed else "warning"
            else:
                text = "موتور ترجمه: مدل عمومی Ollama"
        update_badge(self.engineBadge, text, tone)

    @staticmethod
    def _book_line(book: dict) -> str:
        page_count = int(book.get("page_count") or 0)
        last_page = int(book.get("last_page") or 1)
        percent = min(100, round(last_page / page_count * 100)) if page_count else 0
        return (
            f"{book.get('title') or 'بدون عنوان'}  —  صفحه {last_page} از {page_count} ({percent}٪)\n"
            f"{book.get('translation_count') or 0} ترجمه  |  {book.get('vocab_count') or 0} واژه  |  "
            f"{book.get('note_count') or 0} یادداشت  |  زمان مطالعه: {format_duration(book.get('study_seconds') or 0)}"
        )

    # --------------------------------------------------------------- actions
    def _open_book_item(self, item: QListWidgetItem) -> None:
        book_id = item.data(Qt.UserRole)
        if book_id is not None:
            self.openBookRequested.emit(int(book_id))

    def _open_job_item(self, item: QListWidgetItem) -> None:
        job_id = item.data(Qt.UserRole)
        if job_id is not None:
            self.openProcessingRequested.emit(int(job_id))

    def _continue_latest(self) -> None:
        if self._books:
            self.openBookRequested.emit(int(self._books[0]["id"]))
        else:
            self.openPdfRequested.emit()
