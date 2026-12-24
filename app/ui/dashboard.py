"""داشبورد مطالعه با داده‌های واقعی دیتابیس."""
from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QListWidget,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .widgets import format_duration, set_role


class DashboardWidget(QWidget):
    openBookRequested = Signal(int)

    def __init__(self, repo, parent=None):
        super().__init__(parent)
        self.repo = repo
        self._card_values: dict[str, QLabel] = {}
        self._books: dict[int, dict[str, Any]] = {}

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(14)

        header = QHBoxLayout()
        title = QLabel("داشبورد مطالعه")
        set_role(title, "title")
        header.addWidget(title)
        header.addStretch(1)
        self.continueBtn = QPushButton("ادامه مطالعه")
        self.continueBtn.setProperty("role", "primary")
        self.continueBtn.clicked.connect(self._continue_latest)
        header.addWidget(self.continueBtn)
        root.addLayout(header)

        cards_row = QHBoxLayout()
        cards_row.setSpacing(10)
        cards = [
            ("books", "کتاب‌ها"),
            ("vocab", "واژگان ذخیره‌شده"),
            ("learned", "واژگان یادگرفته‌شده"),
            ("translations", "ترجمه‌های ذخیره‌شده"),
            ("notes", "یادداشت‌ها"),
            ("study_seconds", "زمان مطالعه"),
        ]
        for key, caption in cards:
            card = QFrame()
            card.setProperty("role", "card")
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

        books_label = QLabel("کتاب‌های من")
        set_role(books_label, "section")
        root.addWidget(books_label)
        self.booksTable = QTableWidget(0, 7)
        self.booksTable.setHorizontalHeaderLabels(
            ["عنوان", "پیشرفت", "صفحه آخر", "واژگان", "ترجمه‌ها", "یادداشت‌ها", "زمان مطالعه"]
        )
        self.booksTable.verticalHeader().setVisible(False)
        self.booksTable.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.booksTable.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.booksTable.setMinimumHeight(150)
        self.booksTable.setMaximumHeight(230)
        header_view = self.booksTable.horizontalHeader()
        header_view.setSectionResizeMode(0, QHeaderView.Stretch)
        for col in range(1, 7):
            header_view.setSectionResizeMode(col, QHeaderView.ResizeToContents)
        self.booksTable.cellDoubleClicked.connect(self._open_row)
        root.addWidget(self.booksTable)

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
        root.addLayout(bottom, 1)

    def refresh(self) -> None:
        summary = self.repo.dashboard_summary()
        totals = summary["totals"]
        for key, label in self._card_values.items():
            if key == "study_seconds":
                label.setText(format_duration(totals.get("study_seconds", 0)))
            else:
                label.setText(str(totals.get(key, 0)))
        books = summary["books"]
        self._books = {int(b["id"]): b for b in books}
        self.continueBtn.setEnabled(bool(books))
        table = self.booksTable
        table.setRowCount(len(books))
        for row, book in enumerate(books):
            page_count = int(book.get("page_count") or 0)
            last_page = int(book.get("last_page") or 1)
            percent = min(100, round(last_page / page_count * 100)) if page_count else 0
            values = [
                book.get("title") or "بدون عنوان",
                f"{percent}٪",
                f"{last_page} / {page_count}",
                str(book.get("vocab_count") or 0),
                str(book.get("translation_count") or 0),
                str(book.get("note_count") or 0),
                format_duration(book.get("study_seconds") or 0),
            ]
            for col, value in enumerate(values):
                item = QTableWidgetItem(str(value))
                if col == 0:
                    item.setData(Qt.UserRole, int(book["id"]))
                    item.setToolTip(str(book.get("file_path") or ""))
                if col != 0:
                    item.setTextAlignment(Qt.AlignCenter)
                table.setItem(row, col, item)
        if not books:
            table.setRowCount(1)
            item = QTableWidgetItem("هنوز کتابی باز نشده است. از نوار بالا «باز کردن PDF» را بزنید.")
            item.setForeground(QColor("#6b7280"))
            table.setItem(0, 0, item)
            for col in range(1, 7):
                table.setItem(0, col, QTableWidgetItem(""))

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

    def _open_row(self, row: int, _col: int) -> None:
        item = self.booksTable.item(row, 0)
        if item is None:
            return
        book_id = item.data(Qt.UserRole)
        if book_id is not None:
            self.openBookRequested.emit(int(book_id))

    def _continue_latest(self) -> None:
        if self._books:
            latest_id = next(iter(self._books))
            self.openBookRequested.emit(int(latest_id))
