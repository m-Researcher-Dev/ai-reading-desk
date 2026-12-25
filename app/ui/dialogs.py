"""پنجره‌های گفت‌وگو: تنظیمات، ورود دیکشنری، پردازش دسته‌ای و فلش‌کارت."""
from __future__ import annotations

import random
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from app.core import paths
from app.dictionary.importer import DictionaryImportError, detect_format, import_dictionary
from app.dictionary.package import BUNDLED_PACKAGE, DownloadError, download_package
from app.dictionary.tts import (
    POKKA_EN_VOICES,
    POKKA_MODEL,
    download_pokka_model,
    pokka_status,
)
from app.learning.glossary import STATUS_LABELS
from app.translation.engine import HY_MT3, STYLE_LABELS, llama_serve_command

from .widgets import esc, rtl, set_role
from .workers import Worker


# ============================================================================
# Import Wizard
# ============================================================================
class ImportWizard(QDialog):
    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.setWindowTitle("ورود دیکشنری جدید")
        self.resize(600, 470)
        self._worker: Worker | None = None
        self.imported: dict | None = None

        root = QVBoxLayout(self)
        intro = QLabel(
            "فایل دیکشنری را انتخاب کنید. فرمت‌های پشتیبانی‌شده: StarDict (فایل .ifo یا بسته .zip)، "
            "CSV/TSV با ستون‌های word و definition، و JSON (آرایه‌ای از مدخل‌ها یا شیء word→معنی)."
        )
        intro.setWordWrap(True)
        set_role(intro, "hint")
        root.addWidget(intro)

        row = QHBoxLayout()
        self.pathEdit = QLineEdit()
        self.pathEdit.setPlaceholderText("مسیر فایل دیکشنری...")
        self.pathEdit.textChanged.connect(self._on_path_changed)
        self.browseBtn = QPushButton("انتخاب فایل...")
        self.browseBtn.clicked.connect(self._browse)
        row.addWidget(self.pathEdit, 1)
        row.addWidget(self.browseBtn)
        root.addLayout(row)

        self.formatLabel = QLabel("فرمت: —")
        set_role(self.formatLabel, "hint")
        root.addWidget(self.formatLabel)

        form = QFormLayout()
        self.nameEdit = QLineEdit()
        self.nameEdit.setPlaceholderText("نام دیکشنری (مثلاً English-Persian Dictionary)")
        self.versionEdit = QLineEdit()
        self.versionEdit.setPlaceholderText("نسخه (مثلاً 1.0)")
        self.licenseEdit = QLineEdit()
        self.licenseEdit.setPlaceholderText("مجوز استفاده (مثلاً MIT، CC BY-SA 4.0 یا «نامشخص»)")
        self.sourceUrlEdit = QLineEdit()
        self.sourceUrlEdit.setPlaceholderText("نشانی منبع (اختیاری)")
        form.addRow("نام:", self.nameEdit)
        form.addRow("نسخه:", self.versionEdit)
        form.addRow("مجوز:", self.licenseEdit)
        form.addRow("منبع:", self.sourceUrlEdit)
        root.addLayout(form)

        warning = QLabel(
            "فقط دیکشنری‌هایی را وارد کنید که مجوز استفاده و توزیع آن‌ها را دارید. "
            "اطلاعات منبع و مجوز همراه دیکشنری ذخیره می‌شود. برنامه معنی خودکار یا ساختگی نمی‌سازد."
        )
        warning.setWordWrap(True)
        set_role(warning, "hint")
        root.addWidget(warning)

        self.progressBar = QProgressBar()
        self.progressBar.setRange(0, 0)
        self.progressBar.setVisible(False)
        root.addWidget(self.progressBar)

        self.statusLabel = QLabel("")
        self.statusLabel.setWordWrap(True)
        set_role(self.statusLabel, "hint")
        root.addWidget(self.statusLabel)
        root.addStretch(1)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.importBtn = QPushButton("ورود دیکشنری")
        self.importBtn.setProperty("role", "primary")
        self.importBtn.clicked.connect(self.start_import)
        self.closeBtn = QPushButton("بستن")
        self.closeBtn.clicked.connect(self.reject)
        buttons.addWidget(self.importBtn)
        buttons.addWidget(self.closeBtn)
        root.addLayout(buttons)

    def _browse(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "انتخاب فایل دیکشنری",
            "",
            "فایل‌های دیکشنری (*.zip *.ifo *.csv *.tsv *.json);;همه فایل‌ها (*)",
        )
        if path:
            self.pathEdit.setText(path)

    def _on_path_changed(self, text: str) -> None:
        text = text.strip()
        if not text:
            self.formatLabel.setText("فرمت: —")
            return
        path = Path(text)
        try:
            fmt = detect_format(path)
            self.formatLabel.setText(f"فرمت تشخیص‌داده‌شده: {fmt}")
            if path.exists() and not self.nameEdit.text().strip():
                self.nameEdit.setText(path.stem)
        except DictionaryImportError as exc:
            self.formatLabel.setText(f"فرمت: نامشخص — {exc}")

    def start_import(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        path_text = self.pathEdit.text().strip()
        if not path_text:
            self._set_status("ابتدا فایل دیکشنری را انتخاب کنید.", "error")
            return
        path = Path(path_text)
        if not path.exists():
            self._set_status("فایل انتخاب‌شده وجود ندارد.", "error")
            return
        name = self.nameEdit.text().strip()
        license_name = self.licenseEdit.text().strip()
        if not name:
            self._set_status("نام دیکشنری را وارد کنید.", "error")
            return
        if not license_name:
            self._set_status("مجوز استفاده را وارد کنید (اگر مشخص نیست بنویسید: نامشخص).", "error")
            self.licenseEdit.setFocus()
            return
        try:
            detect_format(path)
        except DictionaryImportError as exc:
            self._set_status(str(exc), "error")
            return

        version = self.versionEdit.text().strip()
        source_url = self.sourceUrlEdit.text().strip()
        ctx = self.ctx
        dict_dir = ctx.dict_dir

        def fn(_worker):
            meta = import_dictionary(
                path,
                dict_dir,
                name=name,
                version=version,
                license=license_name,
                source_url=source_url,
            )
            ctx.dictionary.sync_sources()
            return meta

        def on_success(meta):
            self.imported = meta
            self._set_busy(False)
            self._set_status(
                f"دیکشنری «{meta['name']}» با {meta['entry_count']} مدخل وارد شد.", "success"
            )
            self.accept()

        def on_error(message):
            self._set_busy(False)
            self._set_status(f"ورود دیکشنری ناموفق بود: {message}", "error")

        def on_cancelled():
            self._set_busy(False)
            self._set_status("عملیات لغو شد.", "hint")

        self._set_busy(True)
        self._set_status(f"در حال خواندن و تبدیل «{path.name}» به دیتابیس محلی...", "hint")
        self._worker = Worker(fn, self)
        self._worker.succeeded.connect(on_success)
        self._worker.failed.connect(on_error)
        self._worker.cancelled.connect(on_cancelled)
        self._worker.start()

    def _set_busy(self, busy: bool) -> None:
        self.progressBar.setVisible(busy)
        self.importBtn.setEnabled(not busy)
        self.browseBtn.setEnabled(not busy)
        self.pathEdit.setEnabled(not busy)

    def _set_status(self, text: str, role: str = "hint") -> None:
        self.statusLabel.setText(text)
        set_role(self.statusLabel, role)

    def reject(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            QMessageBox.information(self, "در حال ورود", "عملیات ورود دیکشنری هنوز تمام نشده است. لطفاً صبر کنید.")
            return
        super().reject()


# ============================================================================
# Settings
# ============================================================================
class SettingsDialog(QDialog):
    def __init__(self, host, parent=None):
        super().__init__(parent)
        self.host = host
        self.ctx = host.ctx
        self.settings = host.ctx.settings
        self._workers: list[Worker] = []
        self._sources_loading = False
        self.setWindowTitle("تنظیمات")
        self.resize(680, 660)

        root = QVBoxLayout(self)
        tabs = QTabWidget()
        tabs.addTab(self._build_general(), "عمومی")
        tabs.addTab(self._build_tts(), "تلفظ (TTS)")
        tabs.addTab(self._build_ai(), "هوش مصنوعی")
        tabs.addTab(self._build_dictionary(), "دیکشنری‌ها")
        tabs.addTab(self._build_backup(), "پشتیبان‌گیری")
        root.addWidget(tabs, 1)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.saveBtn = QPushButton("ذخیره تنظیمات")
        self.saveBtn.setProperty("role", "primary")
        self.saveBtn.clicked.connect(self._save)
        cancel = QPushButton("بستن")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(self.saveBtn)
        buttons.addWidget(cancel)
        root.addLayout(buttons)

        self._load_values()
        self._refresh_tts_info()
        self._refresh_models()
        self._refresh_translation_engine()
        self._refresh_sources()
        self._refresh_backup_info()

    # ---------------------------------------------------------------- general
    def _build_general(self) -> QWidget:
        page = QWidget()
        form = QFormLayout(page)
        self.themeCombo = QComboBox()
        self.themeCombo.addItem("روشن — Editorial Light", "light")
        self.themeCombo.addItem("شبانه — Midnight Research", "dark")
        self.themeCombo.addItem("کاغذی — Warm Paper", "warm")
        self.themeCombo.setToolTip("هر سه سبک یک ساختار و چیدمان مشترک دارند و رنگ، سطح و شخصیت بصری را عوض می‌کنند.")
        form.addRow("سبک ظاهری برنامه:", self.themeCombo)
        self.fontSpin = QSpinBox()
        self.fontSpin.setRange(10, 20)
        self.fontSpin.setSuffix(" px")
        form.addRow("اندازه قلم رابط:", self.fontSpin)

        export_row = QHBoxLayout()
        self.exportEdit = QLineEdit()
        self.exportEdit.setPlaceholderText("پوشه خروجی Markdown / Obsidian")
        browse = QPushButton("انتخاب پوشه...")
        browse.clicked.connect(self._browse_export)
        export_row.addWidget(self.exportEdit, 1)
        export_row.addWidget(browse)
        form.addRow("پوشه خروجی Markdown:", export_row)

        note = QLabel(
            "خروجی Markdown در ساختار Books/<نام کتاب>/Notes, Vocabulary, Translations, Summaries, Formulas, Review "
            "ذخیره می‌شود و برای Obsidian آماده است."
        )
        note.setWordWrap(True)
        set_role(note, "hint")
        form.addRow("", note)
        return page

    def _browse_export(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "انتخاب پوشه خروجی", self.exportEdit.text().strip() or "")
        if folder:
            self.exportEdit.setText(folder)

    # -------------------------------------------------------------------- TTS
    def _build_tts(self) -> QWidget:
        page = QWidget()
        root = QVBoxLayout(page)

        box = QGroupBox("موتور تلفظ (Text-to-Speech)")
        form = QFormLayout(box)
        self.ttsEngineCombo = QComboBox()
        self.ttsEngineCombo.addItem("خودکار — Pokka Mini در صورت نصب، وگرنه SAPI ویندوز", "auto")
        self.ttsEngineCombo.addItem("Pokka Mini 1.0 — آفلاین و محلی (توصیه‌شده)", "pokka")
        self.ttsEngineCombo.addItem("موتور صوتی ویندوز SAPI (پشتیبان)", "sapi")
        form.addRow("موتور تلفظ:", self.ttsEngineCombo)

        self.ttsVoiceCombo = QComboBox()
        for voice_id, label in POKKA_EN_VOICES:
            self.ttsVoiceCombo.addItem(label, voice_id)
        form.addRow("صدای انگلیسی (Pokka Mini):", self.ttsVoiceCombo)

        self.ttsInfoLabel = QLabel("")
        self.ttsInfoLabel.setWordWrap(True)
        set_role(self.ttsInfoLabel, "hint")
        form.addRow("وضعیت:", self.ttsInfoLabel)

        self.ttsDownloadBtn = QPushButton(
            f"دانلود مدل Pokka Mini ({POKKA_MODEL['size_mb']} مگابایت، مجوز {POKKA_MODEL['license']})..."
        )
        self.ttsDownloadBtn.clicked.connect(self._download_pokka)
        form.addRow("", self.ttsDownloadBtn)

        self.ttsProgressBar = QProgressBar()
        self.ttsProgressBar.setRange(0, 0)
        self.ttsProgressBar.setVisible(False)
        form.addRow("", self.ttsProgressBar)

        self.ttsStatusLabel = QLabel("")
        self.ttsStatusLabel.setWordWrap(True)
        set_role(self.ttsStatusLabel, "hint")
        form.addRow("", self.ttsStatusLabel)

        provenance = QLabel(
            f"منبع: {POKKA_MODEL['source_url']} — مدل: {POKKA_MODEL['hf_url']}\n"
            f"{POKKA_MODEL['provenance']}\n\n"
            "برنامه مدل را بدون اجازه شما دانلود نمی‌کند. مدل فقط در اولین تلفظ بارگذاری می‌شود. "
            "بعد از نصب، تلفظ کاملاً آفلاین است و متن برای تلفظ به هیچ سروری فرستاده نمی‌شود. "
            "اگر مدل نصب نباشد، موتور SAPI ویندوز (برای انگلیسی) استفاده می‌شود."
        )
        provenance.setWordWrap(True)
        set_role(provenance, "hint")
        form.addRow("", provenance)
        root.addWidget(box)
        root.addStretch(1)
        return page

    def _refresh_tts_info(self) -> None:
        status = pokka_status()
        try:
            sapi_ok = self.host.speaker.sapi_available()
        except Exception:
            sapi_ok = False
        lines: list[str] = []
        if status["package_installed"]:
            lines.append(f"بسته pokka-tts: نصب است (نسخه {status['package_version'] or '?'})")
        else:
            lines.append("بسته pokka-tts: نصب نیست (install.bat را اجرا کنید)")
        if status["model_installed"]:
            lines.append(
                f"مدل محلی Pokka Mini: نصب است ({status['size_mb']:.0f} مگابایت، مجوز {status['license']})\n"
                f"مسیر مدل: {status['bundle_dir']}"
            )
        else:
            lines.append("مدل محلی Pokka Mini: نصب نیست")
        lines.append("موتور SAPI ویندوز: در دسترس است" if sapi_ok else "موتور SAPI ویندوز: در دسترس نیست")
        lines.append(f"موتور مؤثر الان: {self.host.speaker.describe()}")
        self.ttsInfoLabel.setText("\n".join(lines))
        self.ttsDownloadBtn.setEnabled(bool(status["package_installed"]) and not status["model_installed"])
        if not status["package_installed"]:
            self.ttsDownloadBtn.setToolTip("بسته pokka-tts نصب نیست؛ با اجرای install.bat نصب می‌شود.")
        elif status["model_installed"]:
            self.ttsDownloadBtn.setToolTip("مدل Pokka Mini از قبل نصب شده است.")
        else:
            self.ttsDownloadBtn.setToolTip("دانلود مدل از HuggingFace پس از تأیید شما")

    def _download_pokka(self) -> None:
        status = pokka_status()
        if status["model_installed"]:
            QMessageBox.information(self, "Pokka Mini", "مدل Pokka Mini از قبل نصب شده است.")
            self._refresh_tts_info()
            return
        details = (
            f"مدل: {POKKA_MODEL['name']} (variant: {POKKA_MODEL['variant']})\n"
            f"منبع: {POKKA_MODEL['source_url']}\n"
            f"مدل در HuggingFace: {POKKA_MODEL['hf_url']}\n"
            f"مجوز: {POKKA_MODEL['license']}\n"
            f"حجم دانلود: حدود {POKKA_MODEL['size_mb']} مگابایت\n"
            f"زبان‌ها: {POKKA_MODEL['languages']} زبان (از جمله انگلیسی و فارسی)\n\n"
            f"{POKKA_MODEL['provenance']}\n\n"
            "مدل در پوشه data/tts/pokka-mini ذخیره می‌شود و بعد از آن تلفظ آفلاین کار می‌کند. ادامه می‌دهید؟"
        )
        answer = QMessageBox.question(self, "دانلود مدل Pokka Mini", details)
        if answer != QMessageBox.Yes:
            return
        ctx = self.ctx
        model_dir = self.ctx.data_dir / "tts" / "pokka-mini"

        def fn(worker):
            return download_pokka_model(
                model_dir,
                progress=lambda message: worker.progress.emit(message),
                cancel_event=worker.cancel_event,
            )

        def on_progress(message):
            self.ttsStatusLabel.setText(str(message))
            set_role(self.ttsStatusLabel, "hint")

        def on_success(_bundle):
            self._set_tts_busy(False)
            self._refresh_tts_info()
            self.ttsStatusLabel.setText("مدل Pokka Mini دانلود و نصب شد. حالا تلفظ آفلاین با Pokka Mini فعال است.")
            set_role(self.ttsStatusLabel, "success")
            self.host.apply_settings()
            self.host.status_message("مدل Pokka Mini نصب شد؛ موتور اصلی تلفظ فعال است.", 5000)

        def on_error(message):
            self._set_tts_busy(False)
            self.ttsStatusLabel.setText(f"دانلود یا نصب مدل ناموفق بود: {message}")
            set_role(self.ttsStatusLabel, "error")
            QMessageBox.warning(self, "خطا", f"دانلود یا نصب مدل Pokka Mini ناموفق بود:\n{message}")

        def on_cancelled():
            self._set_tts_busy(False)
            self.ttsStatusLabel.setText("دانلود لغو شد.")
            set_role(self.ttsStatusLabel, "hint")

        self._set_tts_busy(True)
        self.ttsStatusLabel.setText("در حال شروع دانلود مدل Pokka Mini...")
        set_role(self.ttsStatusLabel, "hint")
        worker = Worker(fn, self)
        worker.progress.connect(on_progress)
        worker.succeeded.connect(on_success)
        worker.failed.connect(on_error)
        worker.cancelled.connect(on_cancelled)
        worker.finished.connect(lambda: self._workers.remove(worker) if worker in self._workers else None)
        self._workers.append(worker)
        worker.start()

    def _set_tts_busy(self, busy: bool) -> None:
        self.ttsProgressBar.setVisible(busy)
        self.ttsDownloadBtn.setEnabled(not busy)
        self.ttsEngineCombo.setEnabled(not busy)

    # --------------------------------------------------------------------- AI
    def _build_ai(self) -> QWidget:
        page = QWidget()
        root = QVBoxLayout(page)

        tr_box = QGroupBox("موتور اصلی ترجمه: Tencent Hy-MT3-1.8B-GGUF (Q4_K_M، مجوز Apache 2.0)")
        tr_form = QFormLayout(tr_box)
        self.trStatusLabel = QLabel("")
        self.trStatusLabel.setWordWrap(True)
        tr_form.addRow("وضعیت:", self.trStatusLabel)

        self.trModeCombo = QComboBox()
        self.trModeCombo.addItem("خودکار — Hy-MT3 در صورت نصب، وگرنه مدل عمومی Ollama", "auto")
        self.trModeCombo.addItem("فقط Hy-MT3 (اگر نصب نباشد ترجمه انجام نمی‌شود)", "hy-mt3")
        self.trModeCombo.addItem("مدل عمومی Ollama (Hy-MT3 غیرفعال)", "general")
        tr_form.addRow("حالت ترجمه:", self.trModeCombo)

        self.trStyleCombo = QComboBox()
        for style_id, label in STYLE_LABELS.items():
            self.trStyleCombo.addItem(label, style_id)
        tr_form.addRow("سبک ترجمه:", self.trStyleCombo)

        self.trBackendCombo = QComboBox()
        self.trBackendCombo.addItem("خودکار — اول Ollama، سپس llama.cpp", "auto")
        self.trBackendCombo.addItem("فقط Ollama", "ollama")
        self.trBackendCombo.addItem("فقط llama.cpp (سرور سازگار با OpenAI)", "llama_cpp")
        tr_form.addRow("موتور اجرا:", self.trBackendCombo)

        self.llamaUrlEdit = QLineEdit()
        self.llamaUrlEdit.setLayoutDirection(Qt.LeftToRight)
        self.llamaUrlEdit.setPlaceholderText("http://127.0.0.1:8080")
        tr_form.addRow("نشانی سرور llama.cpp:", self.llamaUrlEdit)

        self.trDownloadBtn = QPushButton(
            f"دانلود مدل Hy-MT3-1.8B Q4_K_M (حدود {HY_MT3['size_bytes'] / (1024 ** 3):.2f} گیگابایت)..."
        )
        self.trDownloadBtn.clicked.connect(self._download_hy_mt3)
        tr_form.addRow("", self.trDownloadBtn)

        self.trProgressBar = QProgressBar()
        self.trProgressBar.setRange(0, 100)
        self.trProgressBar.setVisible(False)
        tr_form.addRow("", self.trProgressBar)

        self.trStatusMsgLabel = QLabel("")
        self.trStatusMsgLabel.setWordWrap(True)
        set_role(self.trStatusMsgLabel, "hint")
        tr_form.addRow("", self.trStatusMsgLabel)

        tr_note = QLabel(
            f"مدل: {HY_MT3['name']} — مخزن: {HY_MT3['model_page']}\n"
            f"حجم: {HY_MT3['size_bytes']:,} بایت — مجوز: {HY_MT3['license']} — محدوده متن: {HY_MT3['num_ctx']} توکن\n"
            "برنامه مدل را بدون اجازه شما دانلود نمی‌کند. دانلود از Hugging Face از طریق Ollama انجام می‌شود "
            "و بعد از نصب، ترجمه کاملاً آفلاین است. اگر Ollama نبود، می‌توانید همان فایل GGUF را دستی دانلود "
            "و با llama.cpp در پوشه data/models اجرا کنید:\n"
            f"{llama_serve_command()}\n"
            "فرمول‌ها، کدها، ارجاع‌ها و لینک‌ها پیش از ترجمه جای‌نگهدار می‌شوند و پس از ترجمه بازگردانده می‌شوند. "
            "واژه‌نامه هر کتاب (فقط اصطلاحات موجود در بخش فعلی) به مدل داده می‌شود."
        )
        tr_note.setWordWrap(True)
        tr_note.setTextInteractionFlags(Qt.TextSelectableByMouse)
        set_role(tr_note, "hint")
        tr_form.addRow("", tr_note)
        root.addWidget(tr_box)

        local_box = QGroupBox("موتور هوش مصنوعی")
        form = QFormLayout(local_box)
        self.providerCombo = QComboBox()
        self.providerCombo.addItem("Ollama محلی (پیش‌فرض و آفلاین)", "ollama")
        self.providerCombo.addItem("API ابری سازگار با OpenAI (اختیاری)", "cloud")
        form.addRow("ارائه‌دهنده:", self.providerCombo)

        host_row = QHBoxLayout()
        self.ollamaHostEdit = QLineEdit()
        self.ollamaHostEdit.setPlaceholderText("http://127.0.0.1:11434")
        self.ollamaHostEdit.setLayoutDirection(Qt.LeftToRight)
        refresh_btn = QPushButton("بررسی مجدد")
        refresh_btn.clicked.connect(self._refresh_models)
        host_row.addWidget(self.ollamaHostEdit, 1)
        host_row.addWidget(refresh_btn)
        form.addRow("نشانی Ollama:", host_row)

        self.aiStatusLabel = QLabel("")
        self.aiStatusLabel.setWordWrap(True)
        form.addRow("وضعیت:", self.aiStatusLabel)

        self.modelCombo = QComboBox()
        form.addRow("مدل پیش‌فرض:", self.modelCombo)

        self.timeoutSpin = QSpinBox()
        self.timeoutSpin.setRange(30, 900)
        self.timeoutSpin.setSingleStep(30)
        self.timeoutSpin.setSuffix(" ثانیه")
        form.addRow("حداکثر زمان پاسخ:", self.timeoutSpin)

        self.autoDictCheck = QCheckBox("پس از یافتن واژه در دیکشنری، معنی در بافت متن را خودکار با AI بگیر")
        form.addRow("", self.autoDictCheck)

        note = QLabel(
            "برنامه هیچ مدلی دانلود نمی‌کند و در شروع کار مدل را بارگذاری نمی‌کند. مدل فقط هنگام اولین درخواست "
            "شما به Ollama بارگذاری می‌شود. نام واقعی مدل‌های نصب‌شده در Ollama نمایش داده می‌شود."
        )
        note.setWordWrap(True)
        set_role(note, "hint")
        form.addRow("", note)
        root.addWidget(local_box)

        cloud_box = QGroupBox("API ابری (پیش‌فرض خاموش — ارسال متن فقط با تأیید شما)")
        cform = QFormLayout(cloud_box)
        self.cloudEnabledCheck = QCheckBox("فعال‌سازی ارسال به سرور ابری")
        self.cloudEnabledCheck.toggled.connect(self._cloud_toggled)
        cform.addRow("", self.cloudEnabledCheck)
        self.cloudBaseUrlEdit = QLineEdit()
        self.cloudBaseUrlEdit.setLayoutDirection(Qt.LeftToRight)
        self.cloudBaseUrlEdit.setPlaceholderText("https://api.openai.com/v1")
        cform.addRow("نشانی سرویس:", self.cloudBaseUrlEdit)
        self.cloudModelEdit = QLineEdit()
        self.cloudModelEdit.setLayoutDirection(Qt.LeftToRight)
        self.cloudModelEdit.setPlaceholderText("نام مدل، مثلاً gpt-4o-mini")
        cform.addRow("نام مدل:", self.cloudModelEdit)
        self.apiKeyEdit = QLineEdit()
        self.apiKeyEdit.setEchoMode(QLineEdit.Password)
        self.apiKeyEdit.setLayoutDirection(Qt.LeftToRight)
        self.apiKeyEdit.setPlaceholderText("کلید API (خالی = حفظ کلید قبلی)")
        cform.addRow("کلید API:", self.apiKeyEdit)
        key_note = QLabel(
            "کلید API با رمزنگاری Windows DPAPI ذخیره می‌شود و در کد یا دیتابیس به صورت متن ساده نیست. "
            "در حالت ابری، متن انتخاب‌شده پیش از هر ارسال با تأیید شما به سرور خارجی فرستاده می‌شود و "
            "در جدول مصرف ثبت می‌شود. پاسخ‌های تکراری از Cache استفاده می‌شوند."
        )
        key_note.setWordWrap(True)
        set_role(key_note, "hint")
        cform.addRow("", key_note)
        self.cloudUsageLabel = QLabel("")
        set_role(self.cloudUsageLabel, "hint")
        cform.addRow("مصرف ابری:", self.cloudUsageLabel)
        clear_cache_btn = QPushButton("پاک‌کردن Cache هوش مصنوعی")
        clear_cache_btn.clicked.connect(self._clear_cache)
        cform.addRow("", clear_cache_btn)
        root.addWidget(cloud_box)
        root.addStretch(1)
        return page

    def _refresh_translation_engine(self) -> None:
        try:
            status = self.ctx.translation_engine.status()
        except Exception as exc:
            self.trStatusLabel.setText(f"وضعیت موتور ترجمه قابل خواندن نیست: {exc}")
            set_role(self.trStatusLabel, "error")
            self.trDownloadBtn.setEnabled(False)
            return
        lines = [
            f"{HY_MT3['name']} ({HY_MT3['quant']}) — وضعیت: {status['state_fa']}",
            f"Ollama: {'متصل' if status['ollama_online'] else 'در دسترس نیست'} — "
            f"مدل Hy-MT3 در Ollama: {'نصب است' if status['ollama_model'] else 'نصب نیست'}",
            f"سرور llama.cpp: {'متصل' if status['llama_online'] else 'در دسترس نیست'} — "
            f"فایل GGUF در data/models: {'موجود است' if status['gguf_present'] else 'موجود نیست'}",
            f"پیام: {status['message']}",
        ]
        if status.get("last_error"):
            lines.append(f"آخرین خطا: {status['last_error']}")
        self.trStatusLabel.setText("\n".join(lines))
        installed = bool(status["installed"])
        can_download = (not installed) and bool(status["ollama_online"])
        self.trDownloadBtn.setEnabled(can_download)
        if installed:
            self.trDownloadBtn.setToolTip("مدل Hy-MT3 از قبل نصب است.")
        elif not status["ollama_online"]:
            self.trDownloadBtn.setToolTip("برای دانلود، ابتدا Ollama را اجرا کنید (ollama serve).")
        else:
            self.trDownloadBtn.setToolTip("دانلود ۱٫۳۵ گیگابایت از Hugging Face فقط پس از تأیید شما")
        if status["state"] == "failed":
            set_role(self.trStatusLabel, "error")
        elif installed:
            set_role(self.trStatusLabel, "success")
        else:
            set_role(self.trStatusLabel, "hint")

    def _set_translation_busy(self, busy: bool) -> None:
        self.trProgressBar.setVisible(busy)
        self.trDownloadBtn.setEnabled(not busy and self.trDownloadBtn.isEnabled())

    def _download_hy_mt3(self) -> None:
        status = self.ctx.translation_engine.status()
        if status["installed"]:
            QMessageBox.information(self, "Hy-MT3", "مدل Hy-MT3-1.8B از قبل نصب است.")
            self._refresh_translation_engine()
            return
        details = (
            f"مدل: {HY_MT3['name']} — کوآنت‌سازی: {HY_MT3['quant']}\n"
            f"مخزن: {HY_MT3['model_page']}\n"
            f"فایل: {HY_MT3['gguf_file']} ({HY_MT3['size_bytes']:,} بایت، حدود {status['size_gb']:.2f} گیگابایت)\n"
            f"مجوز: {HY_MT3['license']}\n"
            f"SHA-256 فایل: {HY_MT3['sha256']}\n\n"
            "دانلود از طریق Ollama انجام می‌شود و مدل در حافظه محلی Ollama ذخیره می‌شود. "
            "بعد از نصب، ترجمه آفلاین است. ادامه می‌دهید؟"
        )
        answer = QMessageBox.question(self, "دانلود مدل ترجمه Hy-MT3", details)
        if answer != QMessageBox.Yes:
            return
        engine = self.ctx.translation_engine

        def fn(worker):
            engine.pull(
                on_progress=lambda chunk: worker.progress.emit(chunk),
                cancel_event=worker.cancel_event,
            )
            return True

        def on_progress(chunk):
            if not isinstance(chunk, dict):
                return
            status_text = str(chunk.get("status") or "").strip()
            completed = int(chunk.get("completed") or 0)
            total = int(chunk.get("total") or 0)
            if total > 0:
                percent = max(0, min(100, int(completed * 100 / total)))
                self.trProgressBar.setValue(percent)
                self.trStatusMsgLabel.setText(
                    f"{status_text}: {completed / (1024 ** 2):.1f} از {total / (1024 ** 2):.1f} مگابایت ({percent}٪)"
                )
            elif status_text:
                self.trStatusMsgLabel.setText(status_text)
            set_role(self.trStatusMsgLabel, "hint")

        def on_success(_result):
            self._set_translation_busy(False)
            self.trStatusMsgLabel.setText("مدل Hy-MT3-1.8B دانلود و نصب شد. ترجمه الان با Hy-MT3 انجام می‌شود.")
            set_role(self.trStatusMsgLabel, "success")
            self._refresh_translation_engine()
            self._refresh_models()
            self.host.apply_settings()
            self.host.status_message("موتور ترجمه Hy-MT3-1.8B نصب شد.", 5000)

        def on_error(message):
            self._set_translation_busy(False)
            self.trStatusMsgLabel.setText(f"دانلود مدل ناموفق بود: {message}")
            set_role(self.trStatusMsgLabel, "error")
            self._refresh_translation_engine()

        def on_cancelled():
            self._set_translation_busy(False)
            self.trStatusMsgLabel.setText("دانلود لغو شد.")
            set_role(self.trStatusMsgLabel, "hint")

        self.trProgressBar.setValue(0)
        self._set_translation_busy(True)
        self.trStatusMsgLabel.setText("در حال شروع دانلود مدل Hy-MT3-1.8B از Hugging Face...")
        set_role(self.trStatusMsgLabel, "hint")
        worker = Worker(fn, self)
        worker.progress.connect(on_progress)
        worker.succeeded.connect(on_success)
        worker.failed.connect(on_error)
        worker.cancelled.connect(on_cancelled)
        worker.set_cancel_hook(engine.abort)
        worker.finished.connect(lambda: self._workers.remove(worker) if worker in self._workers else None)
        self._workers.append(worker)
        worker.start()

    def _cloud_toggled(self, checked: bool) -> None:
        if checked:
            answer = QMessageBox.question(
                self,
                "فعال‌سازی API ابری",
                "با فعال‌سازی، متن‌های انتخاب‌شده فقط پس از تأیید جداگانه شما به سرور خارجی ارسال می‌شوند. "
                "کتاب‌ها به صورت خودکار ارسال نمی‌شوند. موافقید؟",
            )
            if answer != QMessageBox.Yes:
                self.cloudEnabledCheck.blockSignals(True)
                self.cloudEnabledCheck.setChecked(False)
                self.cloudEnabledCheck.blockSignals(False)

    def _refresh_models(self) -> None:
        current = self.modelCombo.currentData() if self.modelCombo.count() else self.settings.get("default_model") or ""
        self.aiStatusLabel.setText("در حال بررسی وضعیت Ollama...")
        self.aiStatusLabel.setProperty("role", "hint")
        QApplication_process_events()
        previous_host = self.settings.get("ollama_host")
        host_value = self.ollamaHostEdit.text().strip()
        if host_value and host_value != previous_host:
            # بررسی با نشانی واردشده، بدون تغییر ذخیره‌شده تا زمان ذخیره تنظیمات
            from app.ai_engine.ollama import AIError, OllamaProvider

            provider = OllamaProvider(host_value)
            try:
                online = provider.health(timeout=1.5)
                models = provider.list_models(timeout=2.0) if online else []
            except AIError:
                online = False
                models = []
        else:
            status = self.ctx.ai.status()
            online = status.get("ollama_online")
            models = status.get("models") or []
        self.modelCombo.clear()
        self.modelCombo.addItem("خودکار (سبک‌ترین مدل متنی نصب‌شده)", "")
        for model in models:
            name = str(model.get("name") or model.get("model") or "")
            if not name:
                continue
            size_gb = float(model.get("size") or 0) / (1024 ** 3)
            self.modelCombo.addItem(f"{name}  ({size_gb:.1f} GB)", name)
        index = self.modelCombo.findData(current)
        self.modelCombo.setCurrentIndex(index if index >= 0 else 0)
        if online:
            self.aiStatusLabel.setText(f"Ollama متصل است — {len(models)} مدل نصب‌شده پیدا شد.")
            set_role(self.aiStatusLabel, "success")
        else:
            self.aiStatusLabel.setText(
                "Ollama در دسترس نیست. مطمئن شوید Ollama اجرا می‌شود (ollama serve). "
                "قابلیت‌های آفلاین برنامه بدون آن کار می‌کنند."
            )
            set_role(self.aiStatusLabel, "error")

    def _clear_cache(self) -> None:
        self.ctx.repo.cache_clear()
        self._refresh_backup_info()
        QMessageBox.information(self, "Cache", "Cache پاسخ‌های هوش مصنوعی پاک شد.")

    # -------------------------------------------------------------- dictionary
    def _build_dictionary(self) -> QWidget:
        page = QWidget()
        root = QVBoxLayout(page)
        intro = QLabel(
            "دیکشنری‌های محلی انگلیسی به فارسی. برای هر منبع، نام، نسخه، مجوز و تعداد مدخل ثبت می‌شود. "
            "برنامه بدون دیکشنری هم کار می‌کند و در آن حالت پیام واضح نشان می‌دهد و می‌تواند از AI محلی کمک بگیرد."
        )
        intro.setWordWrap(True)
        set_role(intro, "hint")
        root.addWidget(intro)

        self.sourcesTable = QTableWidget(0, 6)
        self.sourcesTable.setHorizontalHeaderLabels(["فعال", "نام", "نسخه", "مجوز", "مدخل‌ها", "فرمت"])
        self.sourcesTable.verticalHeader().setVisible(False)
        self.sourcesTable.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.sourcesTable.setSelectionMode(QAbstractItemView.SingleSelection)
        self.sourcesTable.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.sourcesTable.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        for col in (0, 2, 3, 4, 5):
            self.sourcesTable.horizontalHeader().setSectionResizeMode(col, QHeaderView.ResizeToContents)
        self.sourcesTable.itemChanged.connect(self._source_item_changed)
        root.addWidget(self.sourcesTable, 1)

        buttons = QHBoxLayout()
        self.importBtn = QPushButton("ورود دیکشنری جدید (StarDict / CSV / JSON)...")
        self.importBtn.clicked.connect(self._open_import_wizard)
        self.downloadBtn = QPushButton("دانلود بسته آزاد (۵٫۷ مگابایت، MIT)...")
        self.downloadBtn.clicked.connect(self._download_bundled)
        self.removeBtn = QPushButton("حذف منبع انتخاب‌شده")
        self.removeBtn.setProperty("role", "danger")
        self.removeBtn.clicked.connect(self._remove_source)
        buttons.addWidget(self.importBtn)
        buttons.addWidget(self.downloadBtn)
        buttons.addWidget(self.removeBtn)
        root.addLayout(buttons)

        self.dictStatusLabel = QLabel("")
        self.dictStatusLabel.setWordWrap(True)
        set_role(self.dictStatusLabel, "hint")
        root.addWidget(self.dictStatusLabel)
        return page

    def _refresh_sources(self) -> None:
        self._sources_loading = True
        sources = self.ctx.dictionary.repo.list_dictionary_sources()
        self.sourcesTable.setRowCount(len(sources))
        for row, source in enumerate(sources):
            check = QTableWidgetItem("")
            check.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            check.setCheckState(Qt.Checked if source.get("enabled") else Qt.Unchecked)
            check.setData(Qt.UserRole, int(source["id"]))
            self.sourcesTable.setItem(row, 0, check)
            values = [
                source.get("name") or "",
                source.get("version") or "—",
                source.get("license") or "—",
                f"{int(source.get('entry_count') or 0):,}",
                source.get("format") or "—",
            ]
            for col, value in enumerate(values, start=1):
                item = QTableWidgetItem(str(value))
                if col == 1:
                    item.setToolTip(source.get("source_url") or source.get("file_name") or "")
                self.sourcesTable.setItem(row, col, item)
        self._sources_loading = False
        total = sum(int(s.get("entry_count") or 0) for s in sources if s.get("enabled"))
        if sources:
            self.dictStatusLabel.setText(f"{len(sources)} منبع ثبت‌شده — مجموع مداخل فعال: {total:,}")
            set_role(self.dictStatusLabel, "hint")
        else:
            self.dictStatusLabel.setText(
                "هیچ دیکشنری محلی نصب نشده است. می‌توانید دیکشنری خود را وارد کنید یا بسته آزاد MIT را دانلود کنید."
            )
            set_role(self.dictStatusLabel, "error")

    def _source_item_changed(self, item: QTableWidgetItem) -> None:
        if self._sources_loading or item.column() != 0:
            return
        source_id = item.data(Qt.UserRole)
        if source_id is None:
            return
        enabled = item.checkState() == Qt.Checked
        self.ctx.repo.set_dictionary_source_enabled(int(source_id), enabled)
        self.host.status_message("وضعیت منبع دیکشنری تغییر کرد.")
        self._refresh_sources()

    def _open_import_wizard(self) -> None:
        wizard = ImportWizard(self.ctx, self)
        if wizard.exec() == QDialog.Accepted:
            self._refresh_sources()
            self.dictStatusLabel.setText("دیکشنری جدید وارد شد و در دسترس است.")
            set_role(self.dictStatusLabel, "success")
            self.host.after_dictionary_changed()

    def _download_bundled(self) -> None:
        pkg = BUNDLED_PACKAGE
        existing = self.ctx.dictionary.repo.list_dictionary_sources()
        for source in existing:
            if (source.get("name") or "").strip() == pkg["name"] and (self.ctx.dict_dir / (source.get("db_file") or "")).exists():
                QMessageBox.information(self, "دیکشنری نصب‌شده", "بسته آزاد از قبل نصب شده است.")
                self._refresh_sources()
                return
        details = (
            f"نام: {pkg['name']}\n"
            f"منبع: {pkg['source_url']}\n"
            f"مجوز: {pkg['license']}\n"
            f"فرمت: {pkg['format']}\n"
            f"حجم دانلود: {pkg['size_bytes'] / 1_000_000:.1f} مگابایت\n"
            f"تعداد مدخل: {pkg['entry_count']:,}\n\n"
            f"توضیح منبع: {pkg['provenance']}\n\n"
            "فایل از GitHub دانلود و به دیتابیس محلی تبدیل می‌شود. ادامه می‌دهید؟"
        )
        answer = QMessageBox.question(self, "دانلود بسته دیکشنری آزاد", details)
        if answer != QMessageBox.Yes:
            return
        zip_path = self.ctx.dict_dir / "English-Persian-v3.1-stardict.zip"
        ctx = self.ctx

        def fn(worker):
            worker.progress.emit((0, pkg["size_bytes"], "در حال آماده‌سازی..."))
            if not zip_path.exists():
                downloaded = download_package(
                    zip_path,
                    progress=lambda done, total: worker.progress.emit((done, total, "دانلود")),
                    cancel_event=worker.cancel_event,
                )
                del downloaded
            worker.progress.emit((0, 0, "در حال تبدیل StarDict به دیتابیس محلی (ممکن است نیم دقیقه طول بکشد)..."))
            meta = import_dictionary(
                zip_path,
                ctx.dict_dir,
                name=pkg["name"],
                version=pkg["version"],
                license=pkg["license"],
                source_url=pkg["source_url"],
                db_name="en-fa-v3.1",
            )
            ctx.dictionary.sync_sources()
            return meta

        def on_progress(data):
            done, total, stage = data
            if stage == "دانلود" and total:
                percent = int(done / total * 100)
                self.dictStatusLabel.setText(
                    f"در حال دانلود دیکشنری: {done / 1_000_000:.1f} از {total / 1_000_000:.1f} مگابایت ({percent}٪)"
                )
            else:
                self.dictStatusLabel.setText(str(stage))
            set_role(self.dictStatusLabel, "hint")

        def on_success(meta):
            self.downloadBtn.setEnabled(True)
            self._set_dict_busy(False)
            self._refresh_sources()
            self.dictStatusLabel.setText(
                f"دیکشنری «{meta['name']}» با {meta['entry_count']:,} مدخل نصب و فعال شد."
            )
            set_role(self.dictStatusLabel, "success")
            self.host.after_dictionary_changed()

        def on_error(message):
            self._set_dict_busy(False)
            self.dictStatusLabel.setText(f"دانلود یا نصب ناموفق بود: {message}")
            set_role(self.dictStatusLabel, "error")
            QMessageBox.warning(self, "خطا", f"دانلود یا نصب دیکشنری ناموفق بود:\n{message}")

        def on_cancelled():
            self._set_dict_busy(False)
            self.dictStatusLabel.setText("دانلود لغو شد.")
            set_role(self.dictStatusLabel, "hint")

        self._set_dict_busy(True)
        worker = Worker(fn, self)
        worker.progress.connect(on_progress)
        worker.succeeded.connect(on_success)
        worker.failed.connect(on_error)
        worker.cancelled.connect(on_cancelled)
        worker.set_cancel_hook(ctx.ai.cancel)
        worker.finished.connect(lambda: self._workers.remove(worker) if worker in self._workers else None)
        self._workers.append(worker)
        worker.start()

    def _set_dict_busy(self, busy: bool) -> None:
        self.downloadBtn.setEnabled(not busy)
        self.importBtn.setEnabled(not busy)
        self.removeBtn.setEnabled(not busy)

    def _remove_source(self) -> None:
        row = self.sourcesTable.currentRow()
        if row < 0:
            QMessageBox.information(self, "حذف منبع", "ابتدا یک منبع را در جدول انتخاب کنید.")
            return
        check_item = self.sourcesTable.item(row, 0)
        if check_item is None:
            return
        source_id = int(check_item.data(Qt.UserRole))
        source = next(
            (s for s in self.ctx.repo.list_dictionary_sources() if int(s["id"]) == source_id), None
        )
        if not source:
            return
        answer = QMessageBox.question(
            self,
            "حذف منبع دیکشنری",
            f"منبع «{source.get('name')}» حذف شود؟\nفایل دیتابیس این دیکشنری از پوشه data/dictionaries پاک می‌شود. "
            "اگر بعداً لازم شد، می‌توانید دوباره آن را وارد کنید.",
        )
        if answer != QMessageBox.Yes:
            return
        try:
            db_file = source.get("db_file") or ""
            db_path = self.ctx.dict_dir / db_file
            meta_path = self.ctx.dict_dir / f"{Path(db_file).stem}.meta.json"
            if db_path.exists() and db_path.parent == self.ctx.dict_dir:
                db_path.unlink()
            if meta_path.exists():
                meta_path.unlink()
            self.ctx.repo.delete_dictionary_source(source_id)
        except Exception as exc:
            self.dictStatusLabel.setText(f"حذف ناموفق بود: {exc}")
            set_role(self.dictStatusLabel, "error")
            return
        self._refresh_sources()
        self.host.after_dictionary_changed()

    # ----------------------------------------------------------------- backup
    def _build_backup(self) -> QWidget:
        page = QWidget()
        root = QVBoxLayout(page)
        self.dbPathLabel = QLabel("")
        self.dbPathLabel.setWordWrap(True)
        self.dbPathLabel.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.dbPathLabel.setLayoutDirection(Qt.LeftToRight)
        root.addWidget(self.dbPathLabel)

        self.backupInfoLabel = QLabel("")
        self.backupInfoLabel.setWordWrap(True)
        set_role(self.backupInfoLabel, "hint")
        root.addWidget(self.backupInfoLabel)

        note = QLabel(
            "پشتیبان‌گیری یک فایل SQLite کامل می‌سازد که شامل کتاب‌های ثبت‌شده، واژگان، ترجمه‌ها، نسخه‌های ترجمه شخصی، "
            "یادداشت‌ها، خلاصه‌ها، فرمول‌ها، نشان‌گذاری‌ها و Cache هوش مصنوعی است. "
            "فایل‌های PDF اصلی و دیکشنری‌ها در پشتیبان نیستند و باید جداگانه نگهداری شوند."
        )
        note.setWordWrap(True)
        set_role(note, "hint")
        root.addWidget(note)

        row = QHBoxLayout()
        self.backupBtn = QPushButton("پشتیبان‌گیری از دیتابیس...")
        self.backupBtn.setProperty("role", "primary")
        self.backupBtn.clicked.connect(self._backup)
        self.restoreBtn = QPushButton("بازیابی از فایل پشتیبان...")
        self.restoreBtn.setProperty("role", "danger")
        self.restoreBtn.clicked.connect(self._restore)
        row.addWidget(self.backupBtn)
        row.addWidget(self.restoreBtn)
        row.addStretch(1)
        root.addLayout(row)

        self.backupStatusLabel = QLabel("")
        self.backupStatusLabel.setWordWrap(True)
        set_role(self.backupStatusLabel, "hint")
        root.addWidget(self.backupStatusLabel)
        root.addStretch(1)
        return page

    def _refresh_backup_info(self) -> None:
        self.dbPathLabel.setText(f"مسیر دیتابیس: {self.ctx.db_path}")
        cache = self.ctx.repo.cache_stats()["count"]
        cloud = self.ctx.repo.cloud_usage_stats()
        self.backupInfoLabel.setText(
            f"Cache هوش مصنوعی: {cache} پاسخ — درخواست‌های ابری: {cloud['requests']} "
            f"(مجموع کاراکتر ارسالی: {cloud['prompt_chars']:,}، دریافتی: {cloud['response_chars']:,})"
        )

    def _backup(self) -> None:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        default_dir = paths.project_root() / "backups"
        default_dir.mkdir(parents=True, exist_ok=True)
        default_name = str(default_dir / f"reading-desk-{stamp}.db")
        path, _ = QFileDialog.getSaveFileName(self, "ذخیره فایل پشتیبان", default_name, "SQLite Backup (*.db)")
        if not path:
            return
        try:
            dest = self.ctx.db.backup(path)
        except Exception as exc:
            self.backupStatusLabel.setText(f"پشتیبان‌گیری ناموفق بود: {exc}")
            set_role(self.backupStatusLabel, "error")
            return
        size_kb = dest.stat().st_size / 1024
        self.backupStatusLabel.setText(f"پشتیبان ذخیره شد: {dest} ({size_kb:.0f} کیلوبایت)")
        set_role(self.backupStatusLabel, "success")

    def _restore(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "انتخاب فایل پشتیبان", "", "SQLite Backup (*.db);;همه فایل‌ها (*)")
        if not path:
            return
        answer = QMessageBox.warning(
            self,
            "بازیابی پشتیبان",
            "همه داده‌های فعلی (کتاب‌ها، واژگان، ترجمه‌ها، یادداشت‌ها، تنظیمات و Cache) با محتوای فایل پشتیبان "
            "جایگزین می‌شود. از داده‌های فعلی پشتیبان گرفته‌اید؟",
            QMessageBox.Yes | QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return
        try:
            self.ctx.db.restore(path)
            self.ctx.dictionary.sync_sources()
        except Exception as exc:
            self.backupStatusLabel.setText(f"بازیابی ناموفق بود: {exc}")
            set_role(self.backupStatusLabel, "error")
            QMessageBox.warning(self, "خطا", f"بازیابی ناموفق بود:\n{exc}")
            return
        self.backupStatusLabel.setText("بازیابی انجام شد. داده‌ها از فایل پشتیبان بارگذاری شدند.")
        set_role(self.backupStatusLabel, "success")
        self._load_values()
        self._refresh_tts_info()
        self._refresh_models()
        self._refresh_sources()
        self._refresh_backup_info()
        self.host.on_database_restored()

    # ------------------------------------------------------------------- load
    def _load_values(self) -> None:
        s = self.settings
        index = self.themeCombo.findData(s.get("theme"))
        self.themeCombo.setCurrentIndex(max(0, index))
        self.fontSpin.setValue(int(s.get("font_size") or 13))
        self.exportEdit.setText(s.export_dir())
        index = self.providerCombo.findData(s.get("ai_provider"))
        self.providerCombo.setCurrentIndex(max(0, index))
        index = self.trModeCombo.findData(s.get("translation_engine") or "auto")
        self.trModeCombo.setCurrentIndex(max(0, index))
        index = self.trStyleCombo.findData(s.get("translation_style") or "scientific")
        self.trStyleCombo.setCurrentIndex(max(0, index))
        index = self.trBackendCombo.findData(s.get("translation_backend") or "auto")
        self.trBackendCombo.setCurrentIndex(max(0, index))
        self.llamaUrlEdit.setText(str(s.get("llama_cpp_url") or "http://127.0.0.1:8080"))
        self.ollamaHostEdit.setText(str(s.get("ollama_host") or "http://127.0.0.1:11434"))
        self.timeoutSpin.setValue(int(s.get("ai_timeout") or 300))
        self.autoDictCheck.setChecked(bool(s.get("auto_ai_dictionary")))
        self.cloudEnabledCheck.blockSignals(True)
        self.cloudEnabledCheck.setChecked(bool(s.get("cloud_enabled")))
        self.cloudEnabledCheck.blockSignals(False)
        self.cloudBaseUrlEdit.setText(str(s.get("cloud_base_url") or "https://api.openai.com/v1"))
        self.cloudModelEdit.setText(str(s.get("cloud_model") or ""))
        self.apiKeyEdit.clear()
        self.apiKeyEdit.setPlaceholderText(
            "کلید ذخیره شده است (برای تغییر، کلید جدید بنویسید)" if s.cloud_api_key() else "کلید API"
        )
        cloud = self.ctx.repo.cloud_usage_stats()
        self.cloudUsageLabel.setText(
            f"{cloud['requests']} درخواست — {cloud['prompt_chars']:,} کاراکتر ارسالی — {cloud['response_chars']:,} کاراکتر دریافتی"
        )
        index = self.ttsEngineCombo.findData(s.get("tts_engine") or "auto")
        self.ttsEngineCombo.setCurrentIndex(max(0, index))
        index = self.ttsVoiceCombo.findData(s.get("tts_voice_en") or "en-us-f")
        self.ttsVoiceCombo.setCurrentIndex(max(0, index))

    def _save(self) -> None:
        s = self.settings
        export_dir = self.exportEdit.text().strip()
        if export_dir:
            try:
                Path(export_dir).mkdir(parents=True, exist_ok=True)
            except Exception as exc:
                QMessageBox.warning(self, "پوشه خروجی", f"ساخت پوشه خروجی ناموفق بود:\n{exc}")
                return
        host_value = self.ollamaHostEdit.text().strip() or "http://127.0.0.1:11434"
        s.set("theme", self.themeCombo.currentData() or "light")
        s.set("font_size", int(self.fontSpin.value()))
        s.set("export_dir", export_dir)
        s.set("ai_provider", self.providerCombo.currentData() or "ollama")
        s.set("ollama_host", host_value)
        s.set("default_model", self.modelCombo.currentData() or "")
        s.set("translation_engine", self.trModeCombo.currentData() or "auto")
        s.set("translation_style", self.trStyleCombo.currentData() or "scientific")
        s.set("translation_backend", self.trBackendCombo.currentData() or "auto")
        s.set("llama_cpp_url", self.llamaUrlEdit.text().strip() or "http://127.0.0.1:8080")
        s.set("ai_timeout", int(self.timeoutSpin.value()))
        s.set("auto_ai_dictionary", bool(self.autoDictCheck.isChecked()))
        s.set("cloud_enabled", bool(self.cloudEnabledCheck.isChecked()))
        s.set("cloud_base_url", self.cloudBaseUrlEdit.text().strip())
        s.set("cloud_model", self.cloudModelEdit.text().strip())
        key = self.apiKeyEdit.text().strip()
        if key:
            try:
                s.set_cloud_api_key(key)
            except Exception as exc:
                QMessageBox.warning(self, "کلید API", f"ذخیره امن کلید ناموفق بود:\n{exc}")
                return
        s.set("tts_engine", self.ttsEngineCombo.currentData() or "auto")
        s.set("tts_voice_en", self.ttsVoiceCombo.currentData() or "en-us-f")
        self.host.apply_settings()
        self.accept()

    def reject(self) -> None:
        running = [w for w in self._workers if w.isRunning()]
        if running:
            for worker in running:
                worker.cancel()
        super().reject()


def QApplication_process_events() -> None:
    from PySide6.QtWidgets import QApplication

    QApplication.processEvents()


# ============================================================================
# Batch translation
# ============================================================================
class BatchTranslationDialog(QDialog):
    batch_finished = Signal(bool)
    openProcessingRequested = Signal(int)

    def __init__(self, host, parent=None):
        super().__init__(parent)
        self.host = host
        self.ctx = host.ctx
        self.doc = host.pdf_doc
        self.book_id = host.current_book_id()
        self._worker: Worker | None = None
        self._chunks_total = 0
        self.job_id: int | None = None
        self.setWindowTitle("پردازش دسته‌ای صفحات")
        self.resize(600, 520)

        root = QVBoxLayout(self)

        if self.doc is None or not self.book_id:
            msg = QLabel("برای پردازش دسته‌ای ابتدا یک کتاب PDF باز کنید.")
            root.addWidget(msg)
            close = QPushButton("بستن")
            close.clicked.connect(self.reject)
            root.addWidget(close, alignment=Qt.AlignLeft)
            return

        intro = QLabel(
            "محدوده صفحات را انتخاب کنید. متن هر صفحه به قطعات منطقی کوچک تقسیم می‌شود و هر قطعه جداگانه ترجمه و ذخیره "
            "می‌شود. قطعات ذخیره‌شده قبلی دوباره پردازش نمی‌شوند. فرمول‌ها، کدها و نام متغیرها در ترجمه حفظ می‌شوند و "
            "فایل PDF اصلی هرگز تغییر نمی‌کند."
        )
        intro.setWordWrap(True)
        set_role(intro, "hint")
        root.addWidget(intro)

        self.engineLabel = QLabel("")
        self.engineLabel.setWordWrap(True)
        set_role(self.engineLabel, "hint")
        root.addWidget(self.engineLabel)
        self._refresh_engine_label()

        range_row = QHBoxLayout()
        range_row.addWidget(QLabel("از صفحه:"))
        self.fromSpin = QSpinBox()
        self.fromSpin.setRange(1, self.doc.page_count)
        self.fromSpin.setValue(max(1, int(host.current_page() or 1)))
        range_row.addWidget(self.fromSpin)
        range_row.addWidget(QLabel("تا صفحه:"))
        self.toSpin = QSpinBox()
        self.toSpin.setRange(1, self.doc.page_count)
        self.toSpin.setValue(min(self.doc.page_count, int(host.current_page() or 1) + 2))
        range_row.addWidget(self.toSpin)
        range_row.addStretch(1)
        self.chunkLabel = QLabel("")
        set_role(self.chunkLabel, "hint")
        range_row.addWidget(self.chunkLabel)
        root.addLayout(range_row)
        self.fromSpin.valueChanged.connect(self._estimate)
        self.toSpin.valueChanged.connect(self._estimate)
        self._estimate()

        buttons = QHBoxLayout()
        self.startBtn = QPushButton("شروع / ادامه (تلاش مجدد ناموفق‌ها)")
        self.startBtn.setProperty("role", "primary")
        self.startBtn.setToolTip("قطعات ترجمه‌شده ذخیره‌شده‌اند و دوباره ترجمه نمی‌شوند؛ با زدن دوباره فقط باقی‌مانده‌ها و ناموفق‌ها پردازش می‌شوند.")
        self.startBtn.clicked.connect(self._start)
        self.stopBtn = QPushButton("توقف")
        self.stopBtn.setEnabled(False)
        self.stopBtn.clicked.connect(self._stop)
        buttons.addWidget(self.startBtn, 1)
        buttons.addWidget(self.stopBtn)
        root.addLayout(buttons)

        self.progressBar = QProgressBar()
        self.progressBar.setRange(0, 1)
        self.progressBar.setValue(0)
        root.addWidget(self.progressBar)

        self.summaryLabel = QLabel("آماده شروع.")
        self.summaryLabel.setWordWrap(True)
        set_role(self.summaryLabel, "hint")
        root.addWidget(self.summaryLabel)

        self.outputLabel = QLabel("")
        self.outputLabel.setWordWrap(True)
        self.outputLabel.setTextInteractionFlags(Qt.TextSelectableByMouse)
        set_role(self.outputLabel, "hint")
        self.outputLabel.setVisible(False)
        root.addWidget(self.outputLabel)

        self.resultButtons = QHBoxLayout()
        self.historyBtn = QPushButton("رفتن به مرکز پردازش")
        self.historyBtn.setToolTip("دیدن وضعیت تک‌تک صفحات، ادامه پردازش نیمه‌تمام و تلاش مجدد ناموفق‌ها")
        self.historyBtn.setVisible(False)
        self.historyBtn.clicked.connect(self._open_processing)
        self.outputBtn = QPushButton("باز کردن پوشه خروجی")
        self.outputBtn.setVisible(False)
        self.outputBtn.clicked.connect(self._open_output)
        self.resultButtons.addWidget(self.historyBtn)
        self.resultButtons.addWidget(self.outputBtn)
        self.resultButtons.addStretch(1)
        root.addLayout(self.resultButtons)

        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setLayoutDirection(Qt.RightToLeft)
        root.addWidget(self.log, 1)

        close_row = QHBoxLayout()
        close_row.addStretch(1)
        self.closeBtn = QPushButton("بستن")
        self.closeBtn.clicked.connect(self.reject)
        close_row.addWidget(self.closeBtn)
        root.addLayout(close_row)

    def _refresh_engine_label(self) -> None:
        engine = getattr(self.ctx, "translation_engine", None)
        if engine is None:
            self.engineLabel.setText("")
            return
        try:
            self.engineLabel.setText(engine.describe())
        except Exception as exc:
            self.engineLabel.setText(f"وضعیت موتور ترجمه قابل خواندن نیست: {exc}")

    def _estimate(self) -> None:
        if self.doc is None:
            return
        start = min(self.fromSpin.value(), self.toSpin.value())
        end = max(self.fromSpin.value(), self.toSpin.value())
        if end - start > 40:
            self.chunkLabel.setText("بیش از ۴۰ صفحه — تعداد قطعات هنگام شروع محاسبه می‌شود")
            return
        try:
            pages = [(n, self.doc.page_text(n)) for n in range(start, end + 1)]
            chunks = self.ctx.translations.build_chunks(pages)
            self._chunks_total = len(chunks)
            self.chunkLabel.setText(f"تعداد قطعات: {len(chunks)}")
        except Exception:
            self.chunkLabel.setText("")

    def _set_busy(self, busy: bool) -> None:
        self.startBtn.setEnabled(not busy)
        self.stopBtn.setEnabled(busy)
        self.fromSpin.setEnabled(not busy)
        self.toSpin.setEnabled(not busy)
        self.closeBtn.setEnabled(not busy)

    def _start(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        if not self.book_id or self.doc is None:
            return
        start = min(self.fromSpin.value(), self.toSpin.value())
        end = max(self.fromSpin.value(), self.toSpin.value())
        try:
            pages = [(n, self.doc.page_text(n)) for n in range(start, end + 1)]
        except Exception as exc:
            self.summaryLabel.setText(f"استخراج متن ناموفق بود: {exc}")
            set_role(self.summaryLabel, "error")
            return
        chunks = self.ctx.translations.build_chunks(pages)
        total = len(chunks)
        if total == 0:
            self.summaryLabel.setText("در این محدوده متن قابل استخراجی پیدا نشد. ممکن است این صفحات اسکن‌شده باشند (OCR پشتیبانی نمی‌شود).")
            set_role(self.summaryLabel, "error")
            return
        if not self.host.allow_cloud_use():
            return
        allow_cloud = self.host.allow_cloud_use(silent=True)
        if total > 20:
            answer = QMessageBox.question(
                self,
                "پردازش دسته‌ای",
                f"این محدوده {total} قطعه دارد و پردازش مرحله‌به‌مرحله ممکن است زمان‌بر باشد. شروع شود؟",
            )
            if answer != QMessageBox.Yes:
                return

        book_id = self.book_id
        ctx = self.ctx
        output_dir = ctx.settings.export_dir()
        page_numbers = [int(p) for p in range(start, end + 1)]
        model_label = None
        try:
            status = ctx.translation_engine.status()
            model_label = str(status.get("model") or "") or None
        except Exception:
            model_label = None
        source_file = str((self.host.book or {}).get("file_path") or "")
        try:
            self.job_id = ctx.repo.create_processing_job(
                int(book_id), source_file, start, end, page_numbers, model=model_label, output_dir=output_dir
            )
        except Exception as exc:
            self.summaryLabel.setText(f"ثبت پردازش در تاریخچه ناموفق بود: {exc}")
            set_role(self.summaryLabel, "error")
            return

        def fn(worker):
            return ctx.translations.batch_translate(
                book_id,
                pages,
                progress=lambda i, t, info: worker.progress.emit({"i": i, "total": t, "info": info}),
                cancel_event=worker.cancel_event,
                allow_cloud=allow_cloud,
                job_id=self.job_id,
            )

        def on_progress(data):
            self.progressBar.setRange(0, data["total"])
            self.progressBar.setValue(data["i"])
            info = data["info"]
            status = info.get("status")
            if status == "done":
                text = "ترجمه و ذخیره شد" + (" (از Cache)" if info.get("cached") else "")
            elif status == "skipped":
                text = "قبلاً ذخیره شده بود — رد شد"
            else:
                text = f"ناموفق: {info.get('error') or 'خطای نامشخص'}"
            self.log.appendPlainText(f"[{data['i']}/{data['total']}] صفحه {info.get('page')} — {text}")

        def on_success(summary):
            self._set_busy(False)
            self.progressBar.setRange(0, max(1, summary["total"]))
            self.progressBar.setValue(summary["processed"])
            page_rows = summary.get("pages") or []
            completed_pages = [int(p["page_number"]) for p in page_rows if p.get("status") in ("completed", "skipped")]
            failed_pages = [int(p["page_number"]) for p in page_rows if p.get("status") == "failed"]
            pending_pages = [
                int(p["page_number"]) for p in page_rows if p.get("status") not in ("completed", "skipped", "failed")
            ]
            line = (
                f"پایان: {summary['done']} ترجمه جدید، {summary['skipped']} ذخیره‌شده قبلی، "
                f"{summary['failed']} ناموفق، از {summary['total']} قطعه — "
                f"صفحات تکمیل‌شده: {len(completed_pages)}، ناموفق: {len(failed_pages)}، باقی‌مانده: {len(pending_pages)}"
            )
            if summary.get("cancelled"):
                line += " — پردازش متوقف شد. با دکمه شروع/ادامه یا از مرکز پردازش می‌توانید ادامه دهید."
                set_role(self.summaryLabel, "hint")
            elif failed_pages:
                set_role(self.summaryLabel, "warning")
            else:
                set_role(self.summaryLabel, "success")
            self.summaryLabel.setText(line)
            detail_lines = []
            if completed_pages:
                detail_lines.append("صفحات تکمیل‌شده: " + "، ".join(str(p) for p in completed_pages))
            if failed_pages:
                detail_lines.append("صفحات ناموفق: " + "، ".join(str(p) for p in failed_pages) + " (در مرکز پردازش قابل تلاش مجدد است)")
            if pending_pages:
                detail_lines.append("صفحات باقی‌مانده: " + "، ".join(str(p) for p in pending_pages))
            self.log.appendPlainText("— " + line)
            for extra in detail_lines:
                self.log.appendPlainText("  " + extra)
            self.outputLabel.setText(
                "ترجمه‌ها در پایگاه داده برنامه ذخیره شدند. خروجی Markdown در این پوشه ساخته می‌شود: "
                f"{output_dir}"
            )
            self.outputLabel.setVisible(True)
            self.historyBtn.setVisible(True)
            self.outputBtn.setVisible(True)
            self.batch_finished.emit(True)

        def on_error(message):
            self._set_busy(False)
            self.summaryLabel.setText(f"خطا: {message}")
            set_role(self.summaryLabel, "error")
            self.log.appendPlainText(f"خطا: {message}")
            self.batch_finished.emit(False)

        def on_cancelled():
            self._set_busy(False)
            self.summaryLabel.setText("پردازش متوقف شد. با دکمه شروع/ادامه می‌توانید ادامه دهید.")
            set_role(self.summaryLabel, "hint")
            self.batch_finished.emit(True)

        self._set_busy(True)
        self._refresh_engine_label()
        self.historyBtn.setVisible(False)
        self.outputBtn.setVisible(False)
        self.outputLabel.setVisible(False)
        self.log.clear()
        self.log.appendPlainText(f"شروع پردازش {start} تا {end} — {total} قطعه")
        self.summaryLabel.setText("در حال پردازش... (حداکثر یک درخواست در هر لحظه به مدل محلی)")
        set_role(self.summaryLabel, "hint")
        self.progressBar.setRange(0, total)
        self.progressBar.setValue(0)
        self._worker = Worker(fn, self)
        self._worker.progress.connect(on_progress)
        self._worker.succeeded.connect(on_success)
        self._worker.failed.connect(on_error)
        self._worker.cancelled.connect(on_cancelled)
        self._worker.set_cancel_hook(self.ctx.ai.cancel)
        self._worker.start()

    def _open_processing(self) -> None:
        if self.job_id is not None:
            self.openProcessingRequested.emit(int(self.job_id))

    def _open_output(self) -> None:
        job = None
        if self.job_id is not None:
            try:
                job = self.ctx.repo.get_processing_job(int(self.job_id))
            except Exception:
                job = None
        if hasattr(self.host, "open_path_in_explorer"):
            self.host.open_path_in_explorer(self.ctx.settings.export_dir(), job=job)
        else:
            self.ctx.exporter.export_book(int(self.book_id))

    def _stop(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            self._worker.cancel()
            self.summaryLabel.setText("در حال توقف پس از قطعه جاری...")
            self.stopBtn.setEnabled(False)

    def reject(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            answer = QMessageBox.question(self, "پردازش در حال اجرا", "پردازش در حال اجراست. متوقف شود و پنجره بسته شود؟")
            if answer != QMessageBox.Yes:
                return
            self._worker.cancel()
            self._worker.wait(8000)
        super().reject()


# ============================================================================
# Flashcards
# ============================================================================
class FlashcardDialog(QDialog):
    def __init__(self, host, parent=None):
        super().__init__(parent)
        self.host = host
        self.repo = host.ctx.repo
        self.book_id = host.current_book_id()
        self.setWindowTitle("مرور فلش‌کارت واژگان")
        self.resize(500, 400)
        self._cards: list[dict] = []
        self._index = 0
        self._counts = {"again": 0, "good": 0, "easy": 0}
        self._revealed = False

        root = QVBoxLayout(self)
        self.progressLabel = QLabel("")
        set_role(self.progressLabel, "hint")
        root.addWidget(self.progressLabel)

        self.cardFrame = QFrame()
        self.cardFrame.setProperty("role", "card")
        card_layout = QVBoxLayout(self.cardFrame)
        card_layout.setContentsMargins(18, 18, 18, 18)
        self.frontLabel = QLabel("")
        self.frontLabel.setLayoutDirection(Qt.LeftToRight)
        self.frontLabel.setAlignment(Qt.AlignCenter)
        self.frontLabel.setWordWrap(True)
        self.frontLabel.setStyleSheet("font-size: 26px; font-weight: 700;")
        card_layout.addWidget(self.frontLabel)
        self.metaLabel = QLabel("")
        self.metaLabel.setAlignment(Qt.AlignCenter)
        set_role(self.metaLabel, "hint")
        card_layout.addWidget(self.metaLabel)
        self.answerBrowser = QTextBrowser()
        self.answerBrowser.setLayoutDirection(Qt.RightToLeft)
        self.answerBrowser.setMinimumHeight(120)
        self.answerBrowser.setFrameShape(QFrame.NoFrame)
        self.answerBrowser.setStyleSheet("QTextBrowser { border: none; background: transparent; }")
        card_layout.addWidget(self.answerBrowser)
        root.addWidget(self.cardFrame, 1)

        self.revealBtn = QPushButton("نمایش پاسخ")
        self.revealBtn.setProperty("role", "primary")
        self.revealBtn.clicked.connect(self._reveal)
        root.addWidget(self.revealBtn)

        rate_row = QHBoxLayout()
        self.againBtn = QPushButton("دوباره")
        self.goodBtn = QPushButton("خوب")
        self.easyBtn = QPushButton("آسان (یادگرفته شد)")
        self.againBtn.clicked.connect(lambda: self._rate("again"))
        self.goodBtn.clicked.connect(lambda: self._rate("good"))
        self.easyBtn.clicked.connect(lambda: self._rate("easy"))
        for button in (self.againBtn, self.goodBtn, self.easyBtn):
            button.setEnabled(False)
            rate_row.addWidget(button)
        root.addLayout(rate_row)

        close_row = QHBoxLayout()
        close_row.addStretch(1)
        close = QPushButton("بستن")
        close.clicked.connect(self.accept)
        close_row.addWidget(close)
        root.addLayout(close_row)

        self._load_cards()

    def _load_cards(self) -> None:
        if not self.book_id:
            self._show_empty("ابتدا یک کتاب باز کنید.")
            return
        terms = [
            t for t in self.repo.list_glossary(self.book_id) if (t.get("persian_equivalent") or "").strip()
        ]
        if not terms:
            self._show_empty("برای مرور فلش‌کارت، ابتدا چند واژه با معادل فارسی در واژه‌نامه کتاب ذخیره کنید.")
            return
        random.shuffle(terms)
        self._cards = terms
        self._index = 0
        self._show_card()

    def _show_empty(self, message: str) -> None:
        self.frontLabel.setText("")
        self.metaLabel.setText("")
        self.answerBrowser.setHtml(rtl(esc(message)))
        self.revealBtn.setEnabled(False)
        self.againBtn.setEnabled(False)
        self.goodBtn.setEnabled(False)
        self.easyBtn.setEnabled(False)
        self.progressLabel.setText("")

    def _show_card(self) -> None:
        card = self._cards[self._index]
        self._revealed = False
        self.progressLabel.setText(f"کارت {self._index + 1} از {len(self._cards)}")
        self.frontLabel.setText(card.get("english_term") or "")
        meta_bits = []
        if card.get("part_of_speech"):
            meta_bits.append(card["part_of_speech"])
        if card.get("ipa"):
            meta_bits.append(card["ipa"])
        if card.get("lemma") and (card.get("lemma") or "").lower() != (card.get("english_term") or "").lower():
            meta_bits.append("شکل پایه: " + card["lemma"])
        self.metaLabel.setText("  |  ".join(meta_bits))
        self.answerBrowser.clear()
        self.revealBtn.setEnabled(True)
        self.againBtn.setEnabled(False)
        self.goodBtn.setEnabled(False)
        self.easyBtn.setEnabled(False)

    def _reveal(self) -> None:
        if not self._cards or self._revealed:
            return
        card = self._cards[self._index]
        self._revealed = True
        parts = [rtl(f"<div style='font-size:18px;font-weight:700'>{esc(card.get('persian_equivalent'))}</div>")]
        if card.get("definition"):
            parts.append(rtl(f"<p style='font-size:13px'>{esc(card.get('definition')).replace(chr(10), '<br>')}</p>"))
        if card.get("example"):
            parts.append(f"<div dir='ltr' style='text-align:left;font-size:12px'>{esc(card.get('example'))}</div>")
        if card.get("context"):
            parts.append(rtl("<span style='font-size:11px;color:#6b7280'>بافت کتاب:</span>"))
            parts.append(f"<div dir='ltr' style='text-align:left;font-size:11px;color:#6b7280'>{esc(card.get('context'))}</div>")
        self.answerBrowser.setHtml("".join(parts))
        self.revealBtn.setEnabled(False)
        self.againBtn.setEnabled(True)
        self.goodBtn.setEnabled(True)
        self.easyBtn.setEnabled(True)

    def _rate(self, result: str) -> None:
        if not self._cards or not self._revealed:
            return
        card = self._cards[self._index]
        self.repo.add_vocabulary_review(int(card["id"]), result)
        self._counts[result] += 1
        self._index += 1
        if self._index >= len(self._cards):
            self.progressLabel.setText("مرور تمام شد")
            self.frontLabel.setText("✓ پایان مرور")
            self.frontLabel.setStyleSheet("font-size: 20px; font-weight: 700;")
            self.metaLabel.setText(
                f"دوباره: {self._counts['again']} — خوب: {self._counts['good']} — آسان: {self._counts['easy']}"
            )
            self.answerBrowser.setHtml(rtl("لغات با وضعیت «آسان» به صورت یادگرفته‌شده علامت خوردند."))
            self.revealBtn.setEnabled(False)
            self.againBtn.setEnabled(False)
            self.goodBtn.setEnabled(False)
            self.easyBtn.setEnabled(False)
            return
        self._show_card()
