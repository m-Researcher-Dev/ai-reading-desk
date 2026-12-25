"""پنجره اصلی برنامه: نوار ابزار، PDF Reader، پنل مطالعه، داشبورد و اتصال سرویس‌ها."""
from __future__ import annotations

import time
from pathlib import Path

from PySide6.QtCore import QEvent, QPoint, QRect, QSize, Qt, QTimer
from PySide6.QtGui import QAction, QKeySequence, QShortcut
from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

from app.dictionary.ipa import lookup_ipa
from app.pdf_reader.document import PDFDocument, PDFError

from .dashboard import DashboardWidget
from .dialogs import BatchTranslationDialog, FlashcardDialog, SettingsDialog
from .dictionary_popup import DictionaryPopup
from .library import LibraryWidget
from .pdf_view import PdfView
from .processing import HistoryWidget, PageStatusDialog, ProcessingCenterWidget, page_status_text
from .study_panel import StudyPanel
from .theme import THEME_ORDER, apply_theme, normalize_theme
from .widgets import update_badge
from .workers import Worker

HOME_PAGE = 0
READER_PAGE = 1
LIBRARY_PAGE = 2
PROCESSING_PAGE = 3
HISTORY_PAGE = 4


class MainWindow(QMainWindow):
    def __init__(self, ctx):
        super().__init__()
        self.ctx = ctx
        self.pdf_doc: PDFDocument | None = None
        self.book: dict | None = None
        self._workers: set[Worker] = set()
        self._page_statuses: dict[int, str] = {}
        self._cloud_confirmed = False
        self._study_started = time.monotonic()
        self._shortcuts: list[QShortcut] = []

        self._progress_timer = QTimer(self)
        self._progress_timer.setSingleShot(True)
        self._progress_timer.timeout.connect(self._save_progress)
        self._resize_timer = QTimer(self)
        self._resize_timer.setSingleShot(True)
        self._resize_timer.timeout.connect(self._save_progress)

        from app.dictionary.tts import Speaker

        self.speaker = Speaker(ctx.settings, self)
        self.speaker.error.connect(self._on_speaker_error)
        self.speaker.status.connect(self._on_speaker_status)

        self.setWindowTitle("AI Reading Desk — میز مطالعه هوشمند")
        self.resize(1380, 840)
        self.setMinimumSize(1024, 660)

        self._build_ui()
        self._connect_signals()
        self._create_shortcuts()
        self.apply_settings(initial=True)
        self.show_dashboard()
        QTimer.singleShot(250, self.refresh_ai_status)

    # ------------------------------------------------------------------ build
    def _build_sidebar(self) -> QFrame:
        frame = QFrame()
        frame.setObjectName("sidebar")
        frame.setFixedWidth(212)
        lay = QVBoxLayout(frame)
        lay.setContentsMargins(10, 14, 10, 12)
        lay.setSpacing(2)

        brand = QLabel("AI Reading Desk")
        brand.setObjectName("brandTitle")
        brand.setAlignment(Qt.AlignRight)
        brand_sub = QLabel("میز مطالعه هوشمند")
        brand_sub.setObjectName("brandSub")
        brand_sub.setAlignment(Qt.AlignRight)
        lay.addWidget(brand)
        lay.addWidget(brand_sub)
        lay.addSpacing(6)

        self._nav_buttons: dict[str, QPushButton] = {}

        def add_section(title: str) -> None:
            label = QLabel(title)
            label.setProperty("role", "navSection")
            label.setAlignment(Qt.AlignRight)
            lay.addWidget(label)

        def add_nav(key: str, text: str, slot) -> None:
            btn = QPushButton(text)
            btn.setObjectName("navButton")
            btn.setCheckable(True)
            btn.setAutoExclusive(True)
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda _checked=False, fn=slot: fn())
            lay.addWidget(btn)
            self._nav_buttons[key] = btn

        add_section("مطالعه")
        add_nav("home", "خانه", self.show_dashboard)
        add_nav("library", "کتابخانه من", self.show_library)
        add_nav("reader", "خواننده", self.show_reader)
        add_section("کار و ابزار")
        add_nav("processing", "مرکز پردازش", lambda: self.show_processing_center())
        add_nav("history", "تاریخچه ترجمه", self.show_history)
        add_nav("glossary", "واژه‌نامه", self.open_glossary)

        lay.addStretch(1)
        self.navEngineLabel = QLabel("")
        self.navEngineLabel.setObjectName("navBadge")
        self.navEngineLabel.setWordWrap(True)
        self.navEngineLabel.setAlignment(Qt.AlignRight)
        lay.addWidget(self.navEngineLabel)
        settings_btn = QPushButton("تنظیمات")
        settings_btn.setObjectName("navButton")
        settings_btn.setCursor(Qt.PointingHandCursor)
        settings_btn.clicked.connect(self.open_settings)
        lay.addWidget(settings_btn)
        return frame

    def _build_ui(self) -> None:
        container = QWidget()
        outer = QHBoxLayout(container)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.sidebar = self._build_sidebar()
        outer.addWidget(self.sidebar)
        self.stack = QStackedWidget()
        outer.addWidget(self.stack, 1)
        self.setCentralWidget(container)

        # داشبورد
        self.dashboard = DashboardWidget(self.ctx.repo, ctx=self.ctx)
        self.stack.addWidget(self.dashboard)

        # صفحه مطالعه
        reader = QWidget()
        reader_layout = QVBoxLayout(reader)
        reader_layout.setContentsMargins(0, 0, 0, 0)
        reader_layout.setSpacing(0)

        bar = QWidget()
        bar_layout = QHBoxLayout(bar)
        bar_layout.setContentsMargins(8, 5, 8, 5)
        bar_layout.setSpacing(4)

        self.prevBtn = QPushButton("قبلی")
        self.prevBtn.setToolTip("صفحه قبلی")
        self.pageEdit = QLineEdit("1")
        self.pageEdit.setFixedWidth(44)
        self.pageEdit.setAlignment(Qt.AlignCenter)
        self.pageEdit.setToolTip("شماره صفحه را بنویسید و Enter بزنید")
        self.totalLabel = QLabel("/ 0")
        self.nextBtn = QPushButton("بعدی")
        self.nextBtn.setToolTip("صفحه بعدی")
        bar_layout.addWidget(self.prevBtn)
        bar_layout.addWidget(self.pageEdit)
        bar_layout.addWidget(self.totalLabel)
        bar_layout.addWidget(self.nextBtn)

        self.zoomOutBtn = QPushButton("−")
        self.zoomOutBtn.setFixedWidth(28)
        self.zoomOutBtn.setToolTip("کوچک‌نمایی (Ctrl+-)")
        self.zoomLabel = QLabel("100%")
        self.zoomLabel.setFixedWidth(48)
        self.zoomLabel.setAlignment(Qt.AlignCenter)
        self.zoomLabel.setToolTip("مقیاس نمایش صفحه (بر حسب پیکسل بر نقطه)")
        self.zoomInBtn = QPushButton("+")
        self.zoomInBtn.setFixedWidth(28)
        self.zoomInBtn.setToolTip("بزرگ‌نمایی (Ctrl+=)")
        self.fitBtn = QPushButton("تنظیم عرض")
        self.fitBtn.setToolTip("تنظیم صفحه بر عرض پنجره (Ctrl+0)")
        bar_layout.addWidget(self.zoomOutBtn)
        bar_layout.addWidget(self.zoomLabel)
        bar_layout.addWidget(self.zoomInBtn)
        bar_layout.addWidget(self.fitBtn)

        self.bookmarkBtn = QPushButton("نشان")
        self.bookmarkBtn.setCheckable(True)
        self.bookmarkBtn.setToolTip("نشان‌گذاری این صفحه (Ctrl+B)")
        bar_layout.addWidget(self.bookmarkBtn)
        self.pageStatusLabel = QLabel("")
        self.pageStatusLabel.setProperty("role", "badge")
        self.pageStatusLabel.setToolTip("وضعیت این صفحه در جدیدترین پردازش دسته‌ای")
        bar_layout.addWidget(self.pageStatusLabel)
        self.pagesStatusBtn = QPushButton("وضعیت صفحات")
        self.pagesStatusBtn.setToolTip("فهرست صفحات پردازش‌شده و وضعیت هر صفحه")
        bar_layout.addWidget(self.pagesStatusBtn)
        bar_layout.addStretch(1)

        self.searchEdit = QLineEdit()
        self.searchEdit.setPlaceholderText("جست‌وجو در کتاب...")
        self.searchEdit.setClearButtonEnabled(True)
        self.searchEdit.setMinimumWidth(130)
        self.searchEdit.setMaximumWidth(210)
        self.searchEdit.setToolTip("عبارت را بنویسید و Enter بزنید (Ctrl+F)")
        self.searchPrevBtn = QPushButton("یافته قبل")
        self.searchPrevBtn.setToolTip("نتیجه قبلی جست‌وجو")
        self.searchNextBtn = QPushButton("یافته بعد")
        self.searchNextBtn.setToolTip("نتیجه بعدی جست‌وجو")
        self.hitLabel = QLabel("")
        self.hitLabel.setMinimumWidth(44)
        bar_layout.addWidget(self.searchEdit)
        bar_layout.addWidget(self.searchPrevBtn)
        bar_layout.addWidget(self.searchNextBtn)
        bar_layout.addWidget(self.hitLabel)
        reader_layout.addWidget(bar)

        self.splitter = QSplitter(Qt.Horizontal)
        self.splitter.setLayoutDirection(Qt.LeftToRight)
        self.splitter.setChildrenCollapsible(False)

        self.scrollArea = QScrollArea()
        self.scrollArea.setWidgetResizable(False)
        self.scrollArea.setAlignment(Qt.AlignCenter)
        self.scrollArea.setFrameShape(QScrollArea.NoFrame)
        self.view = PdfView()
        self.scrollArea.setWidget(self.view)
        self.scrollArea.viewport().installEventFilter(self)

        self.panel = StudyPanel(self)
        self.splitter.addWidget(self.scrollArea)
        self.splitter.addWidget(self.panel)
        self.splitter.setStretchFactor(0, 1)
        self.splitter.setStretchFactor(1, 0)
        panel_width = int(self.ctx.settings.get("panel_width") or 400)
        self.splitter.setSizes([max(500, 1380 - panel_width), panel_width])
        self.splitter.setCollapsible(0, False)
        self.splitter.setCollapsible(1, True)
        reader_layout.addWidget(self.splitter, 1)
        self.stack.addWidget(reader)

        # کتابخانه من
        self.library = LibraryWidget(self.ctx.repo)
        self.stack.addWidget(self.library)

        # مرکز پردازش و تاریخچه ترجمه
        self.processingCenter = ProcessingCenterWidget(self)
        self.stack.addWidget(self.processingCenter)
        self.history = HistoryWidget(self)
        self.stack.addWidget(self.history)

        # نوار ابزار بالا
        toolbar = QToolBar("ابزارها", self)
        toolbar.setMovable(False)
        toolbar.setFloatable(False)
        toolbar.setToolButtonStyle(Qt.ToolButtonTextOnly)
        toolbar.setIconSize(QSize(16, 16))
        self.addToolBar(Qt.TopToolBarArea, toolbar)

        def add_action(text: str, slot, shortcut: str | None = None, checkable: bool = False, checked: bool = False, tooltip: str | None = None) -> QAction:
            action = QAction(text, self)
            if shortcut:
                action.setShortcut(QKeySequence(shortcut))
            if tooltip:
                action.setToolTip(tooltip)
            if checkable:
                action.setCheckable(True)
                action.setChecked(checked)
                action.toggled.connect(slot)
            else:
                action.triggered.connect(lambda _checked=False, fn=slot: fn())
            toolbar.addAction(action)
            return action

        self.act_open = add_action("باز کردن PDF", self.open_pdf_dialog, "Ctrl+O", tooltip="باز کردن فایل PDF از سیستم")
        self.act_dashboard = add_action("داشبورد", self.show_dashboard)
        self.act_export = add_action("خروجی Markdown", self.export_markdown, tooltip="خروجی کامل سازگار با Obsidian")
        self.act_settings = add_action("تنظیمات", self.open_settings, "Ctrl+,", tooltip="تنظیمات، دیکشنری‌ها، Ollama و پشتیبان‌گیری")
        self.act_theme = add_action("تغییر تم", self.toggle_theme, tooltip="جابه‌جایی بین سه سبک بصری: روشن، شبانه، کاغذی")
        self.act_panel = add_action("پنل مطالعه", self.toggle_panel, checkable=True, checked=True, tooltip="نمایش یا پنهان‌کردن پنل کناری")

        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        toolbar.addWidget(spacer)
        self.aiStatusBtn = QPushButton("وضعیت AI")
        self.aiStatusBtn.setFlat(True)
        self.aiStatusBtn.setToolTip("وضعیت Ollama و مدل انتخاب‌شده — برای تغییر تنظیمات کلیک کنید")
        self.aiStatusBtn.clicked.connect(self.open_settings)
        toolbar.addWidget(self.aiStatusBtn)

        self.statusBar().showMessage("آماده است.")

    # --------------------------------------------------------------- signals
    def _connect_signals(self) -> None:
        self.dashboard.openBookRequested.connect(self.open_book_by_id)
        self.dashboard.openProcessingRequested.connect(self.show_processing_center)
        self.dashboard.openProcessingCenterRequested.connect(lambda: self.show_processing_center())
        self.dashboard.openPdfRequested.connect(self.open_pdf_dialog)
        self.library.openBookRequested.connect(self.open_book_by_id)
        self.library.openPdfRequested.connect(self.open_pdf_dialog)
        self.processingCenter.openPageRequested.connect(self.open_book_page)
        self.processingCenter.jobFinished.connect(self._on_processing_finished)
        self.history.openPageRequested.connect(self.open_book_page)
        self.pagesStatusBtn.clicked.connect(self.show_page_status_dialog)
        self.prevBtn.clicked.connect(lambda: self._go_page_relative(-1))
        self.nextBtn.clicked.connect(lambda: self._go_page_relative(1))
        self.pageEdit.returnPressed.connect(self._go_to_page_from_edit)
        self.zoomInBtn.clicked.connect(self._zoom_in)
        self.zoomOutBtn.clicked.connect(self._zoom_out)
        self.fitBtn.clicked.connect(self._fit_width)
        self.bookmarkBtn.clicked.connect(lambda _checked=False: self.toggle_bookmark())
        self.searchEdit.returnPressed.connect(self.do_search)
        self.searchNextBtn.clicked.connect(self.search_next)
        self.searchPrevBtn.clicked.connect(self.search_prev)

        self.view.wordActivated.connect(self._on_word_activated)
        self.view.contextMenuRequested.connect(self._show_context_menu)
        self.view.selectionChanged.connect(self._on_selection_changed)
        self.view.pageChanged.connect(self._on_page_changed)
        self.view.navigateRequested.connect(self._go_page_relative)
        self.view.errorOccurred.connect(lambda message: self.statusBar().showMessage(message, 6000))

        self.popup = DictionaryPopup(self)
        self.popup.playRequested.connect(self.speak)
        self.popup.saveRequested.connect(self._popup_save)
        self.popup.aiRequested.connect(self._popup_ai)
        self.popup.detailsRequested.connect(self._popup_details)

    def _create_shortcuts(self) -> None:
        def add(sequence: str, slot) -> None:
            shortcut = QShortcut(QKeySequence(sequence), self)
            shortcut.setContext(Qt.WindowShortcut)
            shortcut.activated.connect(slot)
            self._shortcuts.append(shortcut)

        add("Ctrl+F", self._focus_search)
        add("Ctrl+D", self._shortcut_lookup)
        add("Ctrl+T", self._shortcut_translate)
        add("Ctrl+M", self._shortcut_my_translation)
        add("Ctrl+B", lambda: self.toggle_bookmark())
        add("Ctrl+0", self._fit_width)
        add("Ctrl+=", self._zoom_in)
        add("Ctrl++", self._zoom_in)
        add("Ctrl+-", self._zoom_out)

    # ------------------------------------------------------------- host API
    def current_book_id(self) -> int | None:
        return int(self.book["id"]) if self.book else None

    def current_page(self) -> int | None:
        if self.pdf_doc is None:
            return None
        return self.view.page_number

    def current_page_text(self) -> str:
        if self.pdf_doc is None:
            return ""
        try:
            return self.pdf_doc.page_text(self.view.page_number)
        except Exception:
            return ""

    def selected_text(self) -> str:
        return self.view.selected_text()

    def status_message(self, text: str, timeout: int = 4000) -> None:
        self.statusBar().showMessage(text, timeout)

    def run_worker(self, fn, *, on_success=None, on_error=None, on_cancelled=None, on_progress=None, on_token=None, on_cancel=None) -> Worker:
        worker = Worker(fn, self)
        if on_success is not None:
            worker.succeeded.connect(on_success)
        if on_error is not None:
            worker.failed.connect(on_error)
        if on_cancelled is not None:
            worker.cancelled.connect(on_cancelled)
        if on_progress is not None:
            worker.progress.connect(on_progress)
        if on_token is not None:
            worker.token.connect(on_token)
        if on_cancel is not None:
            worker.set_cancel_hook(on_cancel)
        worker.finished.connect(lambda w=worker: self._workers.discard(w))
        self._workers.add(worker)
        worker.start()
        return worker

    def allow_cloud_use(self, silent: bool = False) -> bool:
        if self.ctx.ai.provider_name() != "cloud":
            return True
        if not self.ctx.settings.get("cloud_enabled"):
            if not silent:
                QMessageBox.information(
                    self,
                    "اتصال ابری خاموش است",
                    "استفاده از API ابری در تنظیمات خاموش است. برنامه به صورت محلی کار می‌کند.",
                )
            return False
        if self._cloud_confirmed:
            return True
        if silent:
            return False
        answer = QMessageBox.question(
            self,
            "تأیید ارسال به سرور ابری",
            "متن انتخاب‌شده برای این درخواست به یک سرور خارجی (API ابری) ارسال می‌شود. "
            "فایل PDF و بقیه کتاب ارسال نمی‌شود. موافقید؟",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if answer == QMessageBox.Yes:
            self._cloud_confirmed = True
            return True
        return False

    # -------------------------------------------------------------- settings
    def apply_settings(self, initial: bool = False) -> None:
        app = QApplication.instance()
        theme = normalize_theme(str(self.ctx.settings.get("theme") or "light"))
        if app is not None:
            apply_theme(app, theme, int(self.ctx.settings.get("font_size") or 13))
        self.refresh_ai_status()
        try:
            self.panel.translation_tab.refresh_engine_status()
        except Exception:
            pass
        try:
            self.dashboard.refresh_engine_status()
        except Exception:
            pass
        if self.pdf_doc is not None:
            self._update_page_status_badge(self.view.page_number)
        if not initial:
            self.status_message("تنظیمات ذخیره شد.", 4000)

    def refresh_ai_status(self) -> None:
        try:
            status = self.ctx.ai.status()
        except Exception:
            status = {"provider": "ollama", "ollama_online": False, "selected_model": None, "cloud_enabled": False, "cloud_model": ""}
        if status.get("provider") == "cloud":
            if status.get("cloud_enabled"):
                self.aiStatusBtn.setText(f"AI: ابری — {status.get('cloud_model') or 'بدون مدل'}")
            else:
                self.aiStatusBtn.setText("AI: ابری (خاموش)")
        elif status.get("ollama_online"):
            self.aiStatusBtn.setText(f"Ollama متصل — {status.get('selected_model') or 'بدون مدل متنی'}")
        else:
            self.aiStatusBtn.setText("Ollama قطع — حالت آفلاین")
        engine_text = ""
        try:
            engine_status = self.ctx.translation_engine.status()
            if engine_status.get("installed"):
                engine_text = "Hy-MT3 آماده" if engine_status.get("state") in ("ready", "ok") else str(engine_status.get("state_fa") or "Hy-MT3")
            else:
                engine_text = "Hy-MT3 نصب نیست"
        except Exception:
            engine_text = ""
        try:
            self.navEngineLabel.setText(f"موتور ترجمه: {engine_text}" if engine_text else "")
        except Exception:
            pass

    def toggle_theme(self) -> None:
        current = normalize_theme(str(self.ctx.settings.get("theme") or "light"))
        try:
            new_theme = THEME_ORDER[(THEME_ORDER.index(current) + 1) % len(THEME_ORDER)]
        except ValueError:
            new_theme = "light"
        self.ctx.settings.set("theme", new_theme)
        self.apply_settings()
        labels = {"light": "روشن — Editorial Light", "dark": "شبانه — Midnight Research", "warm": "کاغذی — Warm Paper"}
        self.status_message(f"سبک ظاهری فعال شد: {labels.get(new_theme, new_theme)}", 3000)

    def toggle_panel(self, visible: bool) -> None:
        self.panel.setVisible(bool(visible))
        if visible:
            self.splitter.setSizes([max(500, self.width() - int(self.ctx.settings.get("panel_width") or 400)), int(self.ctx.settings.get("panel_width") or 400)])

    def open_settings(self) -> None:
        dialog = SettingsDialog(self, self)
        dialog.exec()
        self.refresh_ai_status()
        try:
            self.panel.translation_tab.refresh_engine_status()
        except Exception:
            pass

    def after_dictionary_changed(self) -> None:
        self.status_message("فهرست دیکشنری‌ها به‌روزرسانی شد.", 3000)
        if self.ctx.dictionary.available():
            QMessageBox.information(self, "دیکشنری", "دیکشنری محلی آماده استفاده است. روی هر واژه دوبار کلیک کنید.")
        else:
            QMessageBox.information(self, "دیکشنری", "هیچ دیکشنری فعالی وجود ندارد.")

    def on_database_restored(self) -> None:
        self.flush_progress()
        if self.pdf_doc is not None:
            self.pdf_doc.close()
            self.pdf_doc = None
        self.book = None
        self.view.set_document(None)
        self.panel.set_book(None)
        self.apply_settings()
        self.show_dashboard()
        self.status_message("پایگاه داده از فایل پشتیبان بازیابی شد.", 6000)

    # ------------------------------------------------------------- navigation
    def _set_page(self, index: int, nav_key: str | None = None) -> None:
        self.stack.setCurrentIndex(index)
        if nav_key and nav_key in self._nav_buttons:
            self._nav_buttons[nav_key].setChecked(True)

    def show_dashboard(self) -> None:
        try:
            self.dashboard.refresh()
        except Exception as exc:
            self.status_message(f"بارگذاری داشبورد ناموفق بود: {exc}", 6000)
        self._set_page(HOME_PAGE, "home")

    def show_library(self) -> None:
        try:
            self.library.refresh()
        except Exception as exc:
            self.status_message(f"بارگذاری کتابخانه ناموفق بود: {exc}", 6000)
        self._set_page(LIBRARY_PAGE, "library")

    def show_reader(self) -> None:
        if self.pdf_doc is None:
            self.status_message("برای خواندن، ابتدا یک کتاب PDF باز کنید.", 4000)
            self.show_library()
            return
        self._set_page(READER_PAGE, "reader")

    def show_processing_center(self, job_id: int | None = None) -> None:
        try:
            self.processingCenter.refresh()
            if job_id is not None:
                self.processingCenter.select_job(int(job_id))
        except Exception as exc:
            self.status_message(f"بارگذاری مرکز پردازش ناموفق بود: {exc}", 6000)
        self._set_page(PROCESSING_PAGE, "processing")

    def show_history(self) -> None:
        try:
            self.history.refresh()
        except Exception as exc:
            self.status_message(f"بارگذاری تاریخچه ترجمه ناموفق بود: {exc}", 6000)
        self._set_page(HISTORY_PAGE, "history")

    def open_glossary(self) -> None:
        if self.pdf_doc is None:
            self.status_message("واژه‌نامه سند پس از باز کردن یک کتاب در دسترس است؛ واژه‌نامه عمومی و حوزه‌ها هم از همان‌جا قابل مدیریت‌اند.", 5000)
            self.show_library()
            return
        self._set_page(READER_PAGE, "reader")
        self.panel.select_tab(4)

    def open_book_page(self, book_id: int, page_number: int) -> None:
        self.open_book_by_id(int(book_id))
        if self.pdf_doc is None or self.book is None or int(self.book["id"]) != int(book_id):
            return
        target = max(1, min(self.pdf_doc.page_count, int(page_number)))
        self.view.go_to_page(target)
        self.scrollArea.verticalScrollBar().setValue(0)
        self._on_page_changed(target)
        self._set_page(READER_PAGE, "reader")

    def _on_processing_finished(self, job_id: int) -> None:
        self._page_statuses = {}
        if self.book and self.pdf_doc is not None:
            try:
                self._page_statuses = self.ctx.repo.latest_job_page_statuses(int(self.book["id"]))
            except Exception:
                pass
            self._update_page_status_badge(self.view.page_number)
        try:
            self.dashboard.refresh()
        except Exception:
            pass
        self.status_message(f"پردازش #{job_id} به‌روزرسانی شد. نتیجه را در «مرکز پردازش» ببینید.", 5000)

    def _update_page_status_badge(self, page_number: int) -> None:
        status = self._page_statuses.get(int(page_number))
        if not status:
            update_badge(self.pageStatusLabel, "پردازش‌نشده", None)
            return
        text, tone = page_status_text(status)
        update_badge(self.pageStatusLabel, text, tone)

    def show_page_status_dialog(self) -> None:
        if self.pdf_doc is None or self.book is None:
            self.status_message("ابتدا یک کتاب باز کنید.", 3000)
            return
        dialog = PageStatusDialog(
            self.ctx.repo, int(self.book["id"]), self.pdf_doc.page_count, self.view.page_number, self
        )
        dialog.pageSelected.connect(self._jump_to_page)
        dialog.exec()

    def _jump_to_page(self, page_number: int) -> None:
        if self.pdf_doc is None:
            return
        target = max(1, min(self.pdf_doc.page_count, int(page_number)))
        self.view.go_to_page(target)
        self.scrollArea.verticalScrollBar().setValue(0)
        self._on_page_changed(target)

    def open_path_in_explorer(self, target: str | None, job: dict | None = None) -> None:
        """ساخت خروجی Markdown کتاب (در صورت وجود) و باز کردن پوشه خروجی در File Manager."""
        path_text = str(target or self.ctx.settings.export_dir())
        folder = Path(path_text)
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            self.status_message(f"ساخت پوشه خروجی ناموفق بود: {exc}", 5000)
            return
        if job is not None:
            try:
                exported = self.ctx.exporter.export_book(int(job["book_id"]))
                folder = Path(exported)
                self.status_message(f"خروجی Markdown ساخته شد: {folder}", 5000)
            except Exception as exc:
                self.status_message(f"ساخت خروجی Markdown ناموفق بود: {exc}", 5000)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder.resolve())))

    # -------------------------------------------------------------------- PDF
    def eventFilter(self, obj, event) -> bool:
        if obj is self.scrollArea.viewport() and event.type() == QEvent.Resize:
            width = event.size().width()
            if self.pdf_doc is not None:
                self.view.on_viewport_resized(width)
                self._update_zoom_label()
                self._resize_timer.start(600)
            return False
        return super().eventFilter(obj, event)

    def open_pdf_dialog(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "باز کردن فایل PDF", "", "PDF Files (*.pdf);;همه فایل‌ها (*)")
        if path:
            self.open_book_path(path)

    def open_book_by_id(self, book_id: int) -> None:
        book = self.ctx.repo.get_book(int(book_id))
        if not book:
            return
        path = book.get("file_path") or ""
        if not Path(path).exists():
            QMessageBox.warning(
                self,
                "فایل پیدا نشد",
                f"فایل PDF این کتاب در مسیر قبلی پیدا نشد:\n{path}\n\n"
                "اگر فایل را جابه‌جا کرده‌اید، آن را با «باز کردن PDF» از مسیر جدید باز کنید.",
            )
            return
        self.open_book_path(path)

    def open_book_path(self, path: str) -> None:
        try:
            doc = PDFDocument(path)
        except PDFError as exc:
            QMessageBox.warning(self, "خطا در باز کردن PDF", str(exc))
            return
        except Exception as exc:
            QMessageBox.warning(self, "خطا در باز کردن PDF", f"خواندن فایل ناموفق بود: {exc}")
            return

        self.flush_progress()
        self.flush_study_time()
        if self.pdf_doc is not None:
            self.pdf_doc.close()
        self.pdf_doc = doc
        meta = doc.metadata
        resolved = str(Path(path).resolve())
        title = meta.get("title") or Path(path).stem
        author = meta.get("author") or None
        try:
            book_id = self.ctx.repo.upsert_book(title, author, resolved, doc.page_count)
        except Exception as exc:
            doc.close()
            self.pdf_doc = None
            QMessageBox.warning(self, "خطای پایگاه داده", f"ثبت کتاب ناموفق بود: {exc}")
            return
        self.book = self.ctx.repo.get_book(book_id)
        progress = self.ctx.repo.get_progress(book_id)
        try:
            self._page_statuses = self.ctx.repo.latest_job_page_statuses(book_id)
        except Exception:
            self._page_statuses = {}

        self._set_page(READER_PAGE, "reader")
        self.searchEdit.clear()
        self.hitLabel.setText("")
        self.view.clear_search()
        self.view.set_document(doc)

        available = max(300, self.scrollArea.viewport().width() - 4)
        self.view.on_viewport_resized(available)
        saved_zoom = float(progress.get("zoom") or 0.0)
        if 0.4 <= saved_zoom <= 4.0:
            self.view.set_zoom(saved_zoom, fit_mode=False)
        else:
            self.view.fit_width(available)

        page = max(1, min(doc.page_count, int(progress.get("last_page") or 1)))
        self.view.go_to_page(page)
        self.panel.set_book(book_id)
        self._on_page_changed(self.view.page_number)
        self._update_zoom_label()
        fraction = float(progress.get("scroll") or 0.0)
        QTimer.singleShot(80, lambda: self._restore_scroll(fraction))
        self._study_started = time.monotonic()
        self.status_message(f"«{title}» باز شد — {doc.page_count} صفحه", 5000)
        if doc.is_scanned():
            QMessageBox.information(
                self,
                "PDF اسکن‌شده",
                "این فایل PDF متن قابل استخراج ندارد (احتمالاً اسکن‌شده است). "
                "صفحات به صورت تصویر نمایش داده می‌شوند، اما انتخاب متن و دیکشنری روی آن‌ها کار نمی‌کند. "
                "OCR در نسخه فعلی پشتیبانی نمی‌شود.",
            )

    def _restore_scroll(self, fraction: float) -> None:
        bar = self.scrollArea.verticalScrollBar()
        if bar.maximum() > 0:
            bar.setValue(int(max(0.0, min(1.0, fraction)) * bar.maximum()))
        else:
            bar.setValue(0)

    def _go_page_relative(self, delta: int) -> None:
        if self.pdf_doc is None:
            return
        target = max(1, min(self.pdf_doc.page_count, self.view.page_number + int(delta)))
        if target == self.view.page_number:
            return
        self.view.go_to_page(target)
        self.scrollArea.verticalScrollBar().setValue(0)

    def _go_to_page_from_edit(self) -> None:
        if self.pdf_doc is None:
            return
        text = self.pageEdit.text().strip()
        try:
            page = int(text)
        except ValueError:
            self.pageEdit.setText(str(self.view.page_number))
            self.status_message("شماره صفحه باید عدد باشد.", 3000)
            return
        if page < 1 or page > self.pdf_doc.page_count:
            self.status_message(f"شماره صفحه باید بین ۱ و {self.pdf_doc.page_count} باشد.", 3000)
            self.pageEdit.setText(str(self.view.page_number))
            return
        self.view.go_to_page(page)
        self.scrollArea.verticalScrollBar().setValue(0)

    def _on_page_changed(self, page_number: int) -> None:
        self.pageEdit.setText(str(page_number))
        total = self.pdf_doc.page_count if self.pdf_doc is not None else 0
        self.totalLabel.setText(f"/ {total}")
        self._update_page_status_badge(page_number)
        if self.book and self.pdf_doc is not None:
            book_id = int(self.book["id"])
            try:
                text = self.pdf_doc.page_text(page_number)
                self.ctx.repo.save_page_text(book_id, page_number, text, len(text.strip()) >= 20)
                bookmarked = self.ctx.repo.is_bookmarked(book_id, page_number)
                self.bookmarkBtn.setChecked(bookmarked)
                self.view.set_bookmarked(bookmarked)
            except Exception:
                pass
            self._schedule_progress_save()

    def _zoom_in(self) -> None:
        if self.pdf_doc is None:
            return
        self.view.zoom_in()
        self._update_zoom_label()
        self._schedule_progress_save()

    def _zoom_out(self) -> None:
        if self.pdf_doc is None:
            return
        self.view.zoom_out()
        self._update_zoom_label()
        self._schedule_progress_save()

    def _fit_width(self) -> None:
        if self.pdf_doc is None:
            return
        self.view.fit_width(max(300, self.scrollArea.viewport().width() - 4))
        self._update_zoom_label()
        self._schedule_progress_save()

    def _update_zoom_label(self) -> None:
        self.zoomLabel.setText(f"{self.view.zoom_percent()}%")

    def toggle_bookmark(self) -> None:
        if not self.book or self.pdf_doc is None:
            return
        book_id = int(self.book["id"])
        page = self.view.page_number
        try:
            added = self.ctx.repo.toggle_bookmark(book_id, page)
        except Exception as exc:
            self.status_message(f"نشان‌گذاری ناموفق بود: {exc}", 4000)
            return
        self.bookmarkBtn.setChecked(added)
        self.view.set_bookmarked(added)
        self.status_message("صفحه نشان‌گذاری شد." if added else "نشان‌گذاری صفحه حذف شد.", 3000)

    def _schedule_progress_save(self) -> None:
        self._progress_timer.start(450)

    def _save_progress(self) -> None:
        if not self.book or self.pdf_doc is None:
            return
        bar = self.scrollArea.verticalScrollBar()
        fraction = bar.value() / bar.maximum() if bar.maximum() > 0 else 0.0
        try:
            self.ctx.repo.save_progress(
                int(self.book["id"]), self.view.page_number, zoom=self.view.scale, scroll=fraction
            )
        except Exception:
            pass

    def flush_progress(self) -> None:
        if self._progress_timer.isActive():
            self._progress_timer.stop()
        self._save_progress()

    def flush_study_time(self) -> None:
        now = time.monotonic()
        elapsed = int(now - self._study_started)
        self._study_started = now
        if self.book and elapsed > 0:
            try:
                self.ctx.repo.add_study_seconds(int(self.book["id"]), elapsed)
            except Exception:
                pass

    # ----------------------------------------------------------------- search
    def _focus_search(self) -> None:
        if self.stack.currentIndex() != READER_PAGE and self.pdf_doc is not None:
            self._set_page(READER_PAGE, "reader")
        self.searchEdit.setFocus()
        self.searchEdit.selectAll()

    def do_search(self) -> None:
        if self.pdf_doc is None:
            self.status_message("ابتدا یک کتاب PDF باز کنید.", 3000)
            return
        query = self.searchEdit.text().strip()
        if not query:
            self.view.clear_search()
            self.hitLabel.setText("")
            return
        count = self.view.search(query)
        self._update_hit_status()
        if count == 0:
            self.status_message(f"عبارت «{query}» در این کتاب پیدا نشد.", 4000)
        else:
            self.status_message(f"{count} نتیجه برای «{query}» پیدا شد.", 3000)

    def _update_hit_status(self) -> None:
        index, total = self.view.hit_status()
        self.hitLabel.setText(f"{index} از {total}" if total else "")

    def search_next(self) -> None:
        if self.pdf_doc is None or not self.view._search_hits:
            return
        self.view.next_hit()
        self._update_hit_status()
        self.scrollArea.verticalScrollBar().setValue(0)

    def search_prev(self) -> None:
        if self.pdf_doc is None or not self.view._search_hits:
            return
        self.view.prev_hit()
        self._update_hit_status()
        self.scrollArea.verticalScrollBar().setValue(0)

    # ----------------------------------------------------- dictionary and TTS
    def _on_word_activated(self, word: str, sentence: str, global_pos, rect) -> None:
        self.lookup_word(word, sentence=sentence, global_pos=global_pos, anchor_rect=rect, show_popup=True)

    def lookup_from_panel(self, word: str) -> None:
        if not self.book:
            self.status_message("برای استفاده از دیکشنری ابتدا یک کتاب باز کنید.", 4000)
            return
        sentence = ""
        selected = self.view.selected_word()
        if selected and selected.lower() == word.strip().lower():
            sentence = self.view.selected_sentence()
        self.lookup_word(word, sentence=sentence, show_popup=False)

    def lookup_word(self, word: str, *, sentence: str = "", global_pos=None, anchor_rect: QRect | None = None, show_popup: bool = False) -> None:
        if not self.book:
            self.status_message("ابتدا یک کتاب PDF باز کنید.", 4000)
            return
        try:
            result = self.ctx.dictionary.lookup(word)
        except Exception as exc:
            self.status_message(f"جست‌وجوی دیکشنری ناموفق بود: {exc}", 5000)
            return
        lemma = result.get("lemma") or result.get("word") or ""
        ipa_list = lookup_ipa(lemma) or lookup_ipa(result.get("word") or "")
        if not ipa_list:
            for entry in result.get("entries") or []:
                if entry.get("ipa"):
                    ipa_list = [entry["ipa"]]
                    break
        self.panel.dictionary_tab.set_result(
            result.get("word") or word, sentence, result, ipa_list, self.view.page_number
        )
        if show_popup and global_pos is not None:
            self.popup.show_info(result, ipa_list, sentence, anchor_rect, global_pos)

    def _popup_save(self) -> None:
        self.popup.hide()
        self.panel.select_tab(0)
        self.panel.dictionary_tab.save_to_glossary()

    def _popup_ai(self) -> None:
        self.panel.select_tab(0)
        word = self.popup._word
        if word and self.panel.dictionary_tab._word != word:
            self.lookup_word(word, show_popup=False)
        self.panel.dictionary_tab.run_ai()

    def _popup_details(self) -> None:
        self.panel.select_tab(0)
        word = self.popup._word
        if word and self.panel.dictionary_tab._word != word:
            self.lookup_word(word, show_popup=False)

    def _on_selection_changed(self, text: str) -> None:
        if text.strip():
            self.panel.set_selection(text)
            self.status_message(f"{len(text.strip())} کاراکتر انتخاب شد.", 2500)

    def speak(self, word: str) -> None:
        self.speaker.speak(word)

    def _on_speaker_error(self, message: str) -> None:
        self.status_message(message, 7000)

    def _on_speaker_status(self, message: str) -> None:
        self.status_message(message, 4000)

    def _shortcut_lookup(self) -> None:
        word = self.view.selected_word()
        if not word:
            self.status_message("برای جست‌وجوی دیکشنری، ابتدا واژه‌ای را انتخاب کنید.", 3000)
            return
        rect = self.view.selection_rect_global()
        center = rect.center() if rect is not None else self.mapToGlobal(QPoint(self.width() // 2, self.height() // 3))
        self.lookup_word(word, sentence=self.view.selected_sentence(), global_pos=center, anchor_rect=rect, show_popup=True)

    def _shortcut_translate(self) -> None:
        if not self.view.selected_text().strip():
            self.status_message("برای ترجمه، ابتدا متن یا پاراگرافی را انتخاب کنید.", 3000)
            return
        self.panel.select_tab(1)
        self.panel.translation_tab.use_selection_and_translate()

    def _shortcut_my_translation(self) -> None:
        if not self.view.selected_text().strip():
            self.status_message("برای بررسی ترجمه، ابتدا متن انگلیسی را انتخاب کنید.", 3000)
            return
        self.panel.select_tab(2)
        self.panel.my_translation_tab.userEdit.setFocus()

    # ------------------------------------------------------------ context menu
    def _show_context_menu(self, global_pos) -> None:
        selection = self.view.selected_text().strip()
        if not selection:
            return
        word = self.view.selected_word()
        sentence = self.view.selected_sentence()
        menu = QMenu(self)
        act_dict = menu.addAction(f"معنی «{word}» در دیکشنری")
        act_translate = menu.addAction("ترجمه این متن با هوش مصنوعی")
        act_review = menu.addAction("ترجمه من (بررسی با هوش مصنوعی)")
        act_explain = menu.addAction("توضیح این پاراگراف با هوش مصنوعی")
        act_note = menu.addAction("ذخیره در یادداشت‌ها")
        act_copy = menu.addAction("کپی")
        menu.addSeparator()
        act_clear = menu.addAction("لغو انتخاب")
        chosen = menu.exec(global_pos)
        if chosen is None:
            return
        if chosen is act_dict:
            self.lookup_word(word, sentence=sentence, global_pos=global_pos, anchor_rect=None, show_popup=True)
        elif chosen is act_translate:
            self.panel.select_tab(1)
            self.panel.translation_tab.sourceEdit.setPlainText(selection)
            self.panel.translation_tab.translate()
        elif chosen is act_review:
            self.panel.select_tab(2)
            self.panel.my_translation_tab.sourceEdit.setPlainText(selection)
            self.panel.my_translation_tab.userEdit.setFocus()
        elif chosen is act_explain:
            self.panel.select_tab(5)
            self.panel.assistant_tab.contextEdit.setPlainText(selection)
            self.panel.assistant_tab.run_action("explain_paragraph")
        elif chosen is act_note:
            self._save_selection_note(selection)
        elif chosen is act_copy:
            QApplication.clipboard().setText(selection)
            self.status_message("متن کپی شد.", 2000)
        elif chosen is act_clear:
            self.view.clear_selection()

    def _save_selection_note(self, text: str) -> None:
        book_id = self.current_book_id()
        if not book_id:
            return
        page = self.current_page()
        title = f"نقل‌قول صفحه {page}" if page else "نقل‌قول از کتاب"
        content = f"> {text}\n\nمنبع: صفحه {page if page is not None else '-'}"
        try:
            note_id = self.ctx.notes.create(book_id, title, content, "quote", page)
        except Exception as exc:
            self.status_message(f"ذخیره یادداشت ناموفق بود: {exc}", 5000)
            return
        self.panel.notes_tab.refresh()
        self.panel.notes_tab._current_id = note_id
        self.panel.notes_tab.load_note(note_id)
        self.status_message("متن انتخاب‌شده در یادداشت‌ها ذخیره شد.", 4000)

    # --------------------------------------------------- host actions for tabs
    def save_glossary_from_dictionary(self, fields: dict) -> None:
        book_id = self.current_book_id()
        if not book_id:
            self.status_message("ابتدا یک کتاب باز کنید.", 3000)
            return
        data = dict(fields)
        word = data.pop("english_term", "")
        try:
            self.ctx.glossary.add_from_dictionary(book_id, word, **data)
        except Exception as exc:
            self.status_message(f"ذخیره در واژه‌نامه ناموفق بود: {exc}", 5000)
            return
        self.panel.glossary_tab.refresh()
        self.status_message(f"«{word}» در واژه‌نامه کتاب ذخیره شد.", 4000)

    def save_note_from_ai(self, title: str, content: str, note_type: str, page: int | None) -> None:
        book_id = self.current_book_id()
        if not book_id:
            QMessageBox.information(self, "ذخیره یادداشت", "برای ذخیره یادداشت ابتدا یک کتاب باز کنید.")
            return
        try:
            note_id = self.ctx.notes.create(book_id, title, content, note_type, page)
        except Exception as exc:
            self.status_message(f"ذخیره یادداشت ناموفق بود: {exc}", 5000)
            return
        self.panel.notes_tab.refresh()
        self.panel.notes_tab.refresh_after_ai(note_id)
        self.status_message("یادداشت ذخیره شد.", 4000)

    def save_formula_from_ai(self, latex: str, description: str, context: str, page: int | None) -> None:
        book_id = self.current_book_id()
        if not book_id:
            QMessageBox.information(self, "ذخیره فرمول", "برای ذخیره فرمول ابتدا یک کتاب باز کنید.")
            return
        try:
            formula_id = self.ctx.repo.add_formula(book_id, page, latex, description=description, context=context)
        except Exception as exc:
            self.status_message(f"ذخیره فرمول ناموفق بود: {exc}", 5000)
            return
        note, ok = QInputDialog.getText(self, "یادداشت فرمول", "یادداشت شما درباره این فرمول (اختیاری):")
        if ok and note.strip():
            try:
                self.ctx.repo.update_formula(formula_id, user_notes=note.strip())
            except Exception:
                pass
        self.status_message(
            f"فرمول ذخیره شد (شماره {formula_id}). در خروجی Markdown در پوشه Formulas می‌آید.", 5000
        )

    def open_batch_dialog(self) -> None:
        if self.pdf_doc is None or self.book is None:
            QMessageBox.information(self, "پردازش دسته‌ای", "ابتدا یک کتاب PDF باز کنید.")
            return
        dialog = BatchTranslationDialog(self, self)

        def on_batch_finished(ok: bool) -> None:
            self.panel.translation_tab.refresh_history()
            self._on_processing_finished(getattr(dialog, "job_id", 0) or 0)
            try:
                self.processingCenter.refresh()
            except Exception:
                pass

        dialog.batch_finished.connect(on_batch_finished)
        dialog.openProcessingRequested.connect(self.show_processing_center)
        dialog.exec()

    def open_flashcard_dialog(self) -> None:
        if self.book is None:
            QMessageBox.information(self, "فلش‌کارت", "ابتدا یک کتاب باز کنید.")
            return
        dialog = FlashcardDialog(self, self)
        dialog.exec()
        self.panel.glossary_tab.refresh()

    def export_markdown(self) -> None:
        book_id = self.current_book_id()
        if not book_id:
            QMessageBox.information(self, "خروجی Markdown", "ابتدا یک کتاب را باز کنید.")
            return
        try:
            path = self.ctx.exporter.export_book(book_id)
        except Exception as exc:
            QMessageBox.warning(self, "خروجی Markdown", f"ساخت خروجی ناموفق بود:\n{exc}")
            return
        QMessageBox.information(
            self,
            "خروجی Markdown",
            "خروجی سازگار با Obsidian ساخته شد:\n\n" + str(path),
        )

    # ------------------------------------------------------------------ close
    def closeEvent(self, event) -> None:
        try:
            self.flush_progress()
            self.flush_study_time()
            sizes = self.splitter.sizes()
            if len(sizes) > 1 and sizes[1] > 0:
                self.ctx.settings.set("panel_width", int(sizes[1]))
            for worker in list(self._workers):
                try:
                    worker.cancel()
                    worker.wait(1500)
                except Exception:
                    pass
            self.speaker.stop()
            if self.pdf_doc is not None:
                self.pdf_doc.close()
                self.pdf_doc = None
            self.ctx.close()
        finally:
            event.accept()
