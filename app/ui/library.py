"""کتابخانه من: فهرست کامل PDFهای ثبت‌شده با پیشرفت واقعی مطالعه."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .widgets import format_duration, set_role


class LibraryWidget(QWidget):
    openBookRequested = Signal(int)
    openPdfRequested = Signal()

    def __init__(self, repo, parent=None):
        super().__init__(parent)
        self.repo = repo
        self._books: dict[int, dict] = {}

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(12)

        header = QHBoxLayout()
        title_box = QVBoxLayout()
        title = QLabel("کتابخانه من")
        set_role(title, "title")
        subtitle = QLabel("همه کتاب‌هایی که در AI Reading Desk باز کرده‌اید؛ روی هر ردیف دوبار کلیک کنید تا باز شود.")
        set_role(subtitle, "hint")
        title_box.addWidget(title)
        title_box.addWidget(subtitle)
        header.addLayout(title_box, 1)
        self.searchEdit = QLineEdit()
        self.searchEdit.setPlaceholderText("جست‌وجوی عنوان یا مسیر فایل...")
        self.searchEdit.setClearButtonEnabled(True)
        self.searchEdit.setMinimumWidth(240)
        self.searchEdit.textChanged.connect(self._fill_table)
        header.addWidget(self.searchEdit)
        self.refreshBtn = QPushButton("به‌روزرسانی")
        self.refreshBtn.clicked.connect(self.refresh)
        header.addWidget(self.refreshBtn)
        self.openPdfBtn = QPushButton("باز کردن PDF")
        self.openPdfBtn.setProperty("role", "primary")
        self.openPdfBtn.clicked.connect(self.openPdfRequested.emit)
        header.addWidget(self.openPdfBtn)
        root.addLayout(header)

        self.table = QTableWidget(0, 8)
        self.table.setHorizontalHeaderLabels(
            ["عنوان", "نویسنده", "صفحه", "پیشرفت", "ترجمه‌ها", "واژگان", "زمان مطالعه", "آخرین باز کردن"]
        )
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.Stretch)
        for col in range(1, 8):
            hh.setSectionResizeMode(col, QHeaderView.ResizeToContents)
        self.table.cellDoubleClicked.connect(self._open_row)
        root.addWidget(self.table, 2)

        detail = QHBoxLayout()
        detail.addWidget(QLabel("مسیر فایل:"))
        self.pathLabel = QLabel("—")
        self.pathLabel.setTextInteractionFlags(Qt.TextSelectableByMouse)
        set_role(self.pathLabel, "hint")
        detail.addWidget(self.pathLabel, 1)
        self.openBtn = QPushButton("باز کردن کتاب انتخاب‌شده")
        self.openBtn.setProperty("role", "primary")
        self.openBtn.clicked.connect(self._open_selected)
        self.openBtn.setEnabled(False)
        detail.addWidget(self.openBtn)
        root.addLayout(detail)

        header2 = QLabel("یادداشت‌های اخیر کتاب‌ها")
        set_role(header2, "section")
        root.addWidget(header2)
        self.notesList = QListWidget()
        self.notesList.setWordWrap(True)
        root.addWidget(self.notesList, 1)

        self.table.itemSelectionChanged.connect(self._on_selected)

    def refresh(self) -> None:
        try:
            books = self.repo.list_books()
        except Exception:
            books = []
        self._books = {int(b["id"]): b for b in books}
        self._fill_table()
        self.notesList.clear()
        try:
            notes = self.repo.recent_notes(8)
        except Exception:
            notes = []
        for note in notes:
            page = f" — صفحه {note['page_number']}" if note.get("page_number") is not None else ""
            self.notesList.addItem(f"{note.get('title')}  [{note.get('book_title')}{page}]")
        if not notes:
            self.notesList.addItem("هنوز یادداشتی ثبت نشده است.")

    def _fill_table(self) -> None:
        query = self.searchEdit.text().strip().lower()
        books = list(self._books.values())
        if query:
            books = [
                b
                for b in books
                if query in str(b.get("title") or "").lower() or query in str(b.get("file_path") or "").lower()
            ]
        self.table.setRowCount(len(books))
        for row, book in enumerate(books):
            page_count = int(book.get("page_count") or 0)
            last_page = int(book.get("last_page") or 1)
            percent = min(100, round(last_page / page_count * 100)) if page_count else 0
            values = [
                book.get("title") or "بدون عنوان",
                book.get("author") or "—",
                f"{last_page} / {page_count}",
                f"{percent}٪",
                str(book.get("translation_count") or 0),
                str(book.get("vocab_count") or 0),
                format_duration(book.get("study_seconds") or 0),
                "‎" + str(book.get("last_opened_at") or "—").replace("T", " ")[:16] + "‎",
            ]
            for col, value in enumerate(values):
                item = QTableWidgetItem(str(value))
                if col == 0:
                    item.setData(Qt.UserRole, int(book["id"]))
                    item.setToolTip(str(book.get("file_path") or ""))
                if col != 0 and col != 1:
                    item.setTextAlignment(Qt.AlignCenter)
                self.table.setItem(row, col, item)
        self.openBtn.setEnabled(False)
        self.pathLabel.setText("—")

    def _selected_book(self) -> dict | None:
        rows = self.table.selectionModel().selectedRows() if self.table.selectionModel() else []
        if not rows:
            return None
        cell = self.table.item(rows[0].row(), 0)
        if cell is None:
            return None
        return self._books.get(int(cell.data(Qt.UserRole)))

    def _on_selected(self) -> None:
        book = self._selected_book()
        self.openBtn.setEnabled(book is not None)
        self.pathLabel.setText(str(book.get("file_path") or "—") if book else "—")

    def _open_row(self, row: int, _col: int) -> None:
        cell = self.table.item(row, 0)
        if cell is not None:
            self.openBookRequested.emit(int(cell.data(Qt.UserRole)))

    def _open_selected(self) -> None:
        book = self._selected_book()
        if book:
            self.openBookRequested.emit(int(book["id"]))
