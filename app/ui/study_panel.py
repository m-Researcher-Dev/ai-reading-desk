"""پنل مطالعه کنار PDF با شش زبانه: دیکشنری، ترجمه، ترجمه من، یادداشت‌ها، واژه‌نامه، دستیار مطالعه."""
from __future__ import annotations

import json
from functools import partial

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from app.ai_engine.prompts import extract_json
from app.dictionary.ai_utils import normalize_dictionary_ai
from app.dictionary.ipa import lookup_ipa
from app.learning.glossary import STATUS_LABELS
from app.learning.termbase import DOMAINS, SCOPE_LABELS, domain_label
from app.pdf_reader.document import extract_formula_candidates

from .widgets import (
    esc,
    render_dictionary_ai_html,
    render_review_html,
    render_translation_html,
    render_word_html,
    rtl,
    set_role,
)


def _set_status(label: QLabel, text: str, role: str = "hint") -> None:
    label.setText(text)
    set_role(label, role)


def _ltr_widget(widget) -> None:
    widget.setLayoutDirection(Qt.LeftToRight)


# ============================================================================
# Dictionary
# ============================================================================
class DictionaryTab(QWidget):
    def __init__(self, host):
        super().__init__()
        self.host = host
        self._word = ""
        self._sentence = ""
        self._lookup: dict | None = None
        self._ipa: list[str] = []
        self._page: int | None = None
        self._ai_data: dict | None = None
        self._worker = None

        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(6)

        row = QHBoxLayout()
        self.searchEdit = QLineEdit()
        self.searchEdit.setPlaceholderText("واژه انگلیسی (مثلاً distill)...")
        _ltr_widget(self.searchEdit)
        self.searchEdit.returnPressed.connect(self.lookup_from_input)
        self.lookupBtn = QPushButton("معنی")
        self.lookupBtn.setProperty("role", "primary")
        self.lookupBtn.clicked.connect(self.lookup_from_input)
        row.addWidget(self.searchEdit, 1)
        row.addWidget(self.lookupBtn)
        root.addLayout(row)

        self.historyCombo = QComboBox()
        self.historyCombo.setToolTip("واژه‌های اخیر")
        self.historyCombo.activated.connect(self._on_history)
        root.addWidget(self.historyCombo)

        self.resultBrowser = QTextBrowser()
        self.resultBrowser.setLayoutDirection(Qt.RightToLeft)
        self.resultBrowser.setOpenExternalLinks(False)
        self.resultBrowser.setMinimumHeight(110)
        root.addWidget(self.resultBrowser, 3)

        self.aiBrowser = QTextBrowser()
        self.aiBrowser.setLayoutDirection(Qt.RightToLeft)
        self.aiBrowser.setOpenExternalLinks(False)
        self.aiBrowser.setMinimumHeight(80)
        self.aiBrowser.setHtml(rtl("برای دریافت معنی در بافت متن، تعریف انگلیسی و مثال، دکمه «توضیح با هوش مصنوعی» را بزنید."))
        root.addWidget(self.aiBrowser, 2)

        self.statusLabel = QLabel("")
        self.statusLabel.setWordWrap(True)
        set_role(self.statusLabel, "hint")
        root.addWidget(self.statusLabel)

        buttons1 = QHBoxLayout()
        self.playBtn = QPushButton("تلفظ")
        self.playBtn.setToolTip("پخش تلفظ با موتور صوتی محلی ویندوز")
        self.playBtn.clicked.connect(self._play)
        self.aiBtn = QPushButton("توضیح با هوش مصنوعی")
        self.aiBtn.setProperty("role", "primary")
        self.aiBtn.clicked.connect(self.run_ai)
        self.cancelBtn = QPushButton("لغو")
        self.cancelBtn.setEnabled(False)
        self.cancelBtn.clicked.connect(self._cancel)
        buttons1.addWidget(self.playBtn)
        buttons1.addWidget(self.aiBtn, 1)
        buttons1.addWidget(self.cancelBtn)
        root.addLayout(buttons1)

        buttons2 = QHBoxLayout()
        self.saveBtn = QPushButton("ذخیره در واژه‌نامه کتاب")
        self.saveBtn.setEnabled(False)
        self.saveBtn.clicked.connect(self.save_to_glossary)
        buttons2.addWidget(self.saveBtn, 1)
        root.addLayout(buttons2)
        self.refresh_history()

    # ---------------------------------------------------------------- actions
    def refresh_history(self) -> None:
        self.historyCombo.blockSignals(True)
        self.historyCombo.clear()
        try:
            words = self.host.ctx.repo.recent_lookups(20)
        except Exception:
            words = []
        self.historyCombo.addItem("واژه‌های اخیر...", None)
        for word in words:
            self.historyCombo.addItem(word, word)
        self.historyCombo.setCurrentIndex(0)
        self.historyCombo.blockSignals(False)

    def _on_history(self, index: int) -> None:
        word = self.historyCombo.itemData(index)
        if word:
            self.searchEdit.setText(word)
            self.lookup_from_input()

    def lookup_from_input(self) -> None:
        word = self.searchEdit.text().strip()
        if not word:
            _set_status(self.statusLabel, "یک واژه انگلیسی وارد کنید.", "error")
            return
        self.host.lookup_from_panel(word)

    def set_result(self, word: str, sentence: str, lookup: dict, ipa_list: list[str], page: int | None) -> None:
        self._word = word
        self._sentence = sentence or ""
        self._lookup = lookup
        self._ipa = ipa_list or []
        self._page = page
        self._ai_data = None
        self.resultBrowser.setHtml(render_word_html(lookup, self._ipa, self._sentence))
        self.aiBrowser.setHtml(
            rtl("برای دریافت معنی در بافت متن، تعریف انگلیسی و مثال، دکمه «توضیح با هوش مصنوعی» را بزنید.")
        )
        self.playBtn.setEnabled(bool(word))
        self.saveBtn.setEnabled(bool(lookup.get("found")))
        self.aiBtn.setEnabled(bool(word))
        if lookup.get("found"):
            count = len(lookup.get("entries") or [])
            _set_status(self.statusLabel, f"{count} مدخل در دیکشنری محلی پیدا شد.", "success")
        elif lookup.get("sources"):
            _set_status(self.statusLabel, "در دیکشنری محلی پیدا نشد؛ می‌توانید از هوش مصنوعی استفاده کنید.", "hint")
        else:
            _set_status(self.statusLabel, "هیچ دیکشنری محلی نصب نشده است.", "error")
        self.refresh_history()
        if self.host.ctx.settings.get("auto_ai_dictionary") and lookup.get("found"):
            self.run_ai()

    def _play(self) -> None:
        if self._word:
            self.host.speak(self._word)

    def _cancel(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            self._worker.cancel()
            _set_status(self.statusLabel, "در حال لغو درخواست...", "hint")

    def _set_busy(self, busy: bool) -> None:
        self.aiBtn.setEnabled(not busy and bool(self._word))
        self.cancelBtn.setEnabled(busy)

    def run_ai(self) -> None:
        if not self._word:
            _set_status(self.statusLabel, "ابتدا یک واژه را جست‌وجو کنید.", "error")
            return
        if self._worker is not None and self._worker.isRunning():
            return
        if not self.host.allow_cloud_use():
            return
        word = self._word
        sentence = self._sentence
        allow_cloud = self.host.allow_cloud_use(silent=True)

        def fn(worker):
            return self.host.ctx.ai.run(
                "dictionary",
                {"word": word, "sentence": sentence},
                cancel_event=worker.cancel_event,
                allow_cloud=allow_cloud,
            )

        def on_success(result):
            if word != self._word:
                return
            data = normalize_dictionary_ai(extract_json(result.text), word)
            if data.get("known") and not data.get("ipa"):
                candidates = lookup_ipa(data.get("lemma") or word)
                if candidates:
                    data["ipa"] = candidates[0]
            self._ai_data = data
            self.aiBrowser.setHtml(render_dictionary_ai_html(data, sentence))
            self._set_busy(False)
            if data.get("known"):
                self.saveBtn.setEnabled(True)
                cache_note = " — از Cache" if result.cached else ""
                _set_status(self.statusLabel, f"تحلیل هوش مصنوعی آماده شد (مدل: {result.model}{cache_note}).", "success")
            else:
                _set_status(self.statusLabel, "مدل واژه را معتبر ندانست و معنی نساخت.", "error")

        def on_error(message):
            self.aiBrowser.setHtml(rtl(f"<span style='color:#b91c1c'>{esc(message)}</span>"))
            self._set_busy(False)
            _set_status(self.statusLabel, message, "error")

        def on_cancelled():
            self.aiBrowser.setHtml(rtl("درخواست لغو شد."))
            self._set_busy(False)
            _set_status(self.statusLabel, "درخواست لغو شد.", "hint")

        self._set_busy(True)
        self.aiBrowser.setHtml(rtl("در حال تحلیل واژه با هوش مصنوعی محلی... (بارگذاری مدل ممکن است چند ثانیه طول بکشد)"))
        _set_status(self.statusLabel, "در حال ارسال درخواست به هوش مصنوعی...", "hint")
        self._worker = self.host.run_worker(
            fn,
            on_success=on_success,
            on_error=on_error,
            on_cancelled=on_cancelled,
            on_cancel=self.host.ctx.ai.cancel,
        )

    def save_to_glossary(self) -> None:
        if not self._lookup or not self.host.current_book_id():
            return
        word = self._word
        fields: dict = {
            "english_term": word,
            "lemma": self._lookup.get("lemma") or "",
            "context": self._sentence,
            "page_number": self._page,
        }
        ai = self._ai_data if self._ai_data and self._ai_data.get("known") else None
        if ai:
            fields.update(
                {
                    "persian_equivalent": "، ".join((ai.get("meanings_fa") or [])[:2]),
                    "definition": ai.get("contextual_meaning") or ai.get("definition_en") or "",
                    "ipa": ai.get("ipa") or (self._ipa[0] if self._ipa else ""),
                    "part_of_speech": ai.get("part_of_speech") or "",
                    "example": ai.get("example_en") or "",
                    "lemma": ai.get("lemma") or fields["lemma"],
                }
            )
        else:
            entries = self._lookup.get("entries") or []
            first = entries[0] if entries else {}
            definition_lines = [e.get("definition") or "" for e in entries[:4] if e.get("definition")]
            first_line = (first.get("definition") or "").splitlines()[0].strip() if first else ""
            fields.update(
                {
                    "persian_equivalent": first_line[:180],
                    "definition": "\n---\n".join(definition_lines)[:1500],
                    "ipa": (first.get("ipa") or "") or (self._ipa[0] if self._ipa else ""),
                    "part_of_speech": first.get("pos") or "",
                    "example": first.get("example") or "",
                }
            )
        self.host.save_glossary_from_dictionary(fields)


# ============================================================================
# Translation
# ============================================================================
class TranslationTab(QWidget):
    def __init__(self, host):
        super().__init__()
        self.host = host
        self._result: dict | None = None
        self._worker = None
        self._history: dict[int, dict] = {}

        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(6)

        hint = QLabel("متن انتخاب‌شده (انگلیسی) — قابل ویرایش:")
        set_role(hint, "hint")
        root.addWidget(hint)
        self.sourceEdit = QPlainTextEdit()
        _ltr_widget(self.sourceEdit)
        self.sourceEdit.setPlaceholderText("متن انگلیسی را در PDF انتخاب کنید یا اینجا بنویسید...")
        self.sourceEdit.setFixedHeight(84)
        root.addWidget(self.sourceEdit)

        buttons = QHBoxLayout()
        self.translateBtn = QPushButton("ترجمه کن")
        self.translateBtn.setProperty("role", "primary")
        self.translateBtn.clicked.connect(self.translate)
        self.cancelBtn = QPushButton("لغو")
        self.cancelBtn.setEnabled(False)
        self.cancelBtn.clicked.connect(self._cancel)
        buttons.addWidget(self.translateBtn, 1)
        buttons.addWidget(self.cancelBtn)
        root.addLayout(buttons)

        row = QHBoxLayout()
        self.batchBtn = QPushButton("پردازش دسته‌ای صفحات...")
        self.batchBtn.clicked.connect(self.host.open_batch_dialog)
        row.addWidget(self.batchBtn)
        self.historyCombo = QComboBox()
        self.historyCombo.setToolTip("ترجمه‌های ذخیره‌شده این کتاب")
        self.historyCombo.activated.connect(self._on_history)
        row.addWidget(self.historyCombo, 1)
        root.addLayout(row)

        engine_row = QHBoxLayout()
        self.engineLabel = QLabel("")
        self.engineLabel.setWordWrap(True)
        set_role(self.engineLabel, "hint")
        engine_row.addWidget(self.engineLabel, 1)
        self.engineBtn = QPushButton("موتور ترجمه")
        self.engineBtn.setToolTip("تنظیمات موتور ترجمه و دانلود مدل Hy-MT3")
        self.engineBtn.clicked.connect(self._open_engine_settings)
        engine_row.addWidget(self.engineBtn)
        root.addLayout(engine_row)
        self.refresh_engine_status()

        self.statusLabel = QLabel("")
        self.statusLabel.setWordWrap(True)
        set_role(self.statusLabel, "hint")
        root.addWidget(self.statusLabel)

        self.resultBrowser = QTextBrowser()
        self.resultBrowser.setLayoutDirection(Qt.RightToLeft)
        self.resultBrowser.setOpenExternalLinks(False)
        self.resultBrowser.setMinimumHeight(110)
        root.addWidget(self.resultBrowser, 3)

        edit_hint = QLabel("ویرایش ترجمه پیش از ذخیره:")
        set_role(edit_hint, "hint")
        root.addWidget(edit_hint)
        self.editBox = QPlainTextEdit()
        self.editBox.setFixedHeight(66)
        root.addWidget(self.editBox)

        save_row = QHBoxLayout()
        self.saveBtn = QPushButton("ذخیره ترجمه")
        self.saveBtn.setEnabled(False)
        self.saveBtn.clicked.connect(self.save)
        save_row.addWidget(self.saveBtn)
        save_row.addStretch(1)
        root.addLayout(save_row)
        self.refresh_history()

    def on_book_changed(self) -> None:
        self._result = None
        self.sourceEdit.clear()
        self.editBox.clear()
        self.resultBrowser.clear()
        self.saveBtn.setEnabled(False)
        _set_status(self.statusLabel, "", "hint")
        self.refresh_history()
        self.refresh_engine_status()

    def refresh_engine_status(self) -> None:
        getter = getattr(self.host.ctx, "translation_engine", None)
        if getter is None:
            self.engineLabel.setText("موتور ترجمه: -")
            return
        try:
            text = getter.describe()
        except Exception as exc:
            text = f"موتور ترجمه: وضعیت قابل خواندن نیست ({exc})"
        self.engineLabel.setText(text)

    def _open_engine_settings(self) -> None:
        opener = getattr(self.host, "open_settings", None)
        if callable(opener):
            opener()
        self.refresh_engine_status()

    def refresh_history(self) -> None:
        self.historyCombo.blockSignals(True)
        self.historyCombo.clear()
        self._history = {}
        book_id = self.host.current_book_id()
        self.historyCombo.addItem("ترجمه‌های ذخیره‌شده...", None)
        if book_id:
            try:
                rows = self.host.ctx.repo.list_translations(book_id, 50)
            except Exception:
                rows = []
            for row in rows:
                snippet = " ".join((row.get("source_text") or "").split())[:42]
                label = f"صفحه {row.get('page_number') or '?'} — {snippet}…"
                self.historyCombo.addItem(label, int(row["id"]))
                self._history[int(row["id"])] = row
        self.historyCombo.setCurrentIndex(0)
        self.historyCombo.blockSignals(False)

    def _on_history(self, index: int) -> None:
        translation_id = self.historyCombo.itemData(index)
        if translation_id is None:
            return
        row = self._history.get(int(translation_id))
        if not row:
            return
        try:
            terms = json.loads(row.get("terms_json") or "[]")
        except ValueError:
            terms = []
        data = {
            "source_text": row.get("source_text") or "",
            "translation": row.get("translation") or "",
            "terms": terms,
            "notes": row.get("notes") or "",
            "model": row.get("model") or "",
            "cached": False,
        }
        self._result = None
        self.sourceEdit.setPlainText(data["source_text"])
        self.editBox.setPlainText(data["translation"])
        self.resultBrowser.setHtml(render_translation_html(data))
        self.saveBtn.setEnabled(False)
        _set_status(self.statusLabel, f"ترجمه ذخیره‌شده بارگذاری شد (صفحه {row.get('page_number') or '?'}).", "hint")

    def set_source(self, text: str) -> None:
        if text.strip():
            self.sourceEdit.setPlainText(text.strip())

    def use_selection_and_translate(self) -> None:
        text = self.host.selected_text().strip()
        if text:
            self.sourceEdit.setPlainText(text)
        self.translate()

    def _cancel(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            self._worker.cancel()
            _set_status(self.statusLabel, "در حال لغو ترجمه...", "hint")

    def _set_busy(self, busy: bool) -> None:
        self.translateBtn.setEnabled(not busy)
        self.cancelBtn.setEnabled(busy)

    def translate(self) -> None:
        text = self.sourceEdit.toPlainText().strip()
        if not text:
            _set_status(self.statusLabel, "متنی برای ترجمه وجود ندارد. ابتدا متن را در PDF انتخاب کنید.", "error")
            return
        book_id = self.host.current_book_id()
        if not book_id:
            _set_status(self.statusLabel, "ابتدا یک کتاب PDF باز کنید.", "error")
            return
        if self._worker is not None and self._worker.isRunning():
            return
        if not self.host.allow_cloud_use():
            return
        allow_cloud = self.host.allow_cloud_use(silent=True)
        page = self.host.current_page()

        def fn(worker):
            return self.host.ctx.translations.translate_selection(
                book_id,
                page,
                text,
                cancel_event=worker.cancel_event,
                allow_cloud=allow_cloud,
            )

        def on_success(data):
            if self.host.current_book_id() != book_id:
                return
            self._result = data
            self.resultBrowser.setHtml(render_translation_html(data))
            self.editBox.setPlainText(data.get("translation") or "")
            self.saveBtn.setEnabled(bool((data.get("translation") or "").strip()))
            self._set_busy(False)
            self.refresh_engine_status()
            cache_note = " — از Cache" if data.get("cached") else ""
            engine_note = " — Hy-MT3" if data.get("engine") == "hy-mt3" else ""
            _set_status(
                self.statusLabel,
                f"ترجمه آماده شد (مدل: {data.get('model') or '-'}{engine_note}{cache_note}). می‌توانید ویرایش و ذخیره کنید.",
                "success",
            )

        def on_error(message):
            self.resultBrowser.setHtml(rtl(f"<span style='color:#b91c1c'>{esc(message)}</span>"))
            self._set_busy(False)
            self.refresh_engine_status()
            _set_status(self.statusLabel, message, "error")

        def on_cancelled():
            self.resultBrowser.setHtml(rtl("ترجمه لغو شد."))
            self._set_busy(False)
            self.refresh_engine_status()
            _set_status(self.statusLabel, "ترجمه لغو شد.", "hint")

        self._result = None
        self.saveBtn.setEnabled(False)
        self._set_busy(True)
        self.refresh_engine_status()
        self.resultBrowser.setHtml(rtl("در حال ترجمه متن با هوش مصنوعی... (در صورت نیاز به بارگذاری مدل، ممکن است چند ثانیه طول بکشد)"))
        _set_status(self.statusLabel, "در حال پردازش...", "hint")
        self._worker = self.host.run_worker(
            fn,
            on_success=on_success,
            on_error=on_error,
            on_cancelled=on_cancelled,
            on_cancel=self.host.ctx.ai.cancel,
        )

    def save(self) -> None:
        if not self._result:
            return
        book_id = self.host.current_book_id()
        if not book_id:
            return
        data = dict(self._result)
        edited = self.editBox.toPlainText().strip()
        if edited:
            data["translation"] = edited
        try:
            translation_id = self.host.ctx.translations.save(
                book_id, data.get("page_number"), data, scope="selection"
            )
        except Exception as exc:
            _set_status(self.statusLabel, f"ذخیره ترجمه ناموفق بود: {exc}", "error")
            return
        self._result["translation"] = data["translation"]
        self.refresh_history()
        self.saveBtn.setEnabled(False)
        _set_status(self.statusLabel, f"ترجمه با موفقیت ذخیره شد (شماره {translation_id}).", "success")


# ============================================================================
# My Translation
# ============================================================================
class MyTranslationTab(QWidget):
    def __init__(self, host):
        super().__init__()
        self.host = host
        self._review: dict | None = None
        self._submitted_text = ""
        self._worker = None

        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(6)

        hint1 = QLabel("متن اصلی (انگلیسی):")
        set_role(hint1, "hint")
        root.addWidget(hint1)
        self.sourceEdit = QPlainTextEdit()
        _ltr_widget(self.sourceEdit)
        self.sourceEdit.setPlaceholderText("متن انگلیسی را در PDF انتخاب کنید یا اینجا بنویسید...")
        self.sourceEdit.setFixedHeight(68)
        root.addWidget(self.sourceEdit)

        hint2 = QLabel("ترجمه من (فارسی) — ابتدا خودتان ترجمه کنید:")
        set_role(hint2, "hint")
        root.addWidget(hint2)
        self.userEdit = QPlainTextEdit()
        self.userEdit.setPlaceholderText("ترجمه خودتان را اینجا بنویسید...")
        self.userEdit.setFixedHeight(80)
        root.addWidget(self.userEdit)

        buttons = QHBoxLayout()
        self.checkBtn = QPushButton("بررسی ترجمه من")
        self.checkBtn.setProperty("role", "primary")
        self.checkBtn.clicked.connect(self.check)
        self.cancelBtn = QPushButton("لغو")
        self.cancelBtn.setEnabled(False)
        self.cancelBtn.clicked.connect(self._cancel)
        buttons.addWidget(self.checkBtn, 1)
        buttons.addWidget(self.cancelBtn)
        root.addLayout(buttons)

        row = QHBoxLayout()
        self.saveBtn = QPushButton("ذخیره نسخه‌ها")
        self.saveBtn.setEnabled(False)
        self.saveBtn.clicked.connect(self.save)
        row.addWidget(self.saveBtn)
        self.historyCombo = QComboBox()
        self.historyCombo.setToolTip("ترجمه‌های شخصی ذخیره‌شده این کتاب")
        self.historyCombo.activated.connect(self._on_history)
        row.addWidget(self.historyCombo, 1)
        root.addLayout(row)

        self.statusLabel = QLabel("")
        self.statusLabel.setWordWrap(True)
        set_role(self.statusLabel, "hint")
        root.addWidget(self.statusLabel)

        self.resultBrowser = QTextBrowser()
        self.resultBrowser.setLayoutDirection(Qt.RightToLeft)
        self.resultBrowser.setOpenExternalLinks(False)
        self.resultBrowser.setMinimumHeight(130)
        root.addWidget(self.resultBrowser, 1)
        self.refresh_history()

    def on_book_changed(self) -> None:
        self._review = None
        self._submitted_text = ""
        self.sourceEdit.clear()
        self.userEdit.clear()
        self.resultBrowser.clear()
        self.saveBtn.setEnabled(False)
        _set_status(self.statusLabel, "", "hint")
        self.refresh_history()

    def set_source(self, text: str) -> None:
        if text.strip():
            self.sourceEdit.setPlainText(text.strip())

    def refresh_history(self) -> None:
        self.historyCombo.blockSignals(True)
        self.historyCombo.clear()
        self.historyCombo.addItem("ترجمه‌های شخصی ذخیره‌شده...", None)
        book_id = self.host.current_book_id()
        if book_id:
            try:
                rows = self.host.ctx.repo.list_user_translations(book_id, 40)
            except Exception:
                rows = []
            for row in rows:
                snippet = " ".join((row.get("source_text") or "").split())[:40]
                verdict = row.get("status") or ""
                self.historyCombo.addItem(f"صفحه {row.get('page_number') or '?'} — {snippet}… ({verdict})", int(row["id"]))
        self.historyCombo.setCurrentIndex(0)
        self.historyCombo.blockSignals(False)

    def _on_history(self, index: int) -> None:
        translation_id = self.historyCombo.itemData(index)
        if translation_id is None:
            return
        row = self.host.ctx.repo.get_user_translation(int(translation_id))
        if not row:
            return
        self._review = None
        self.saveBtn.setEnabled(False)
        self.sourceEdit.setPlainText(row.get("source_text") or "")
        self.userEdit.setPlainText(row.get("original_translation") or "")
        reviews = self.host.ctx.repo.list_reviews(int(translation_id))
        if reviews:
            try:
                review = json.loads(reviews[0].get("review_json") or "{}")
            except ValueError:
                review = {}
            if isinstance(review, dict) and review:
                review.setdefault("source_text", row.get("source_text") or "")
                review.setdefault("user_translation", row.get("original_translation") or "")
                self.resultBrowser.setHtml(render_review_html(review))
                _set_status(self.statusLabel, "بررسی ذخیره‌شده بارگذاری شد.", "hint")
                return
        revised = row.get("revised_translation") or ""
        html = rtl(f"<b>ترجمه اولیه شما:</b><br>{esc(row.get('original_translation') or '').replace(chr(10), '<br>')}")
        if revised:
            html += "<hr style='border:none;border-top:1px solid #e5e7eb;margin:8px 0'>"
            html += rtl(f"<b>نسخه اصلاح‌شده:</b><br>{esc(revised).replace(chr(10), '<br>')}")
        self.resultBrowser.setHtml(html)
        _set_status(self.statusLabel, "نسخه‌های ذخیره‌شده بارگذاری شد.", "hint")

    def _cancel(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            self._worker.cancel()
            _set_status(self.statusLabel, "در حال لغو بررسی...", "hint")

    def _set_busy(self, busy: bool) -> None:
        self.checkBtn.setEnabled(not busy)
        self.cancelBtn.setEnabled(busy)

    def check(self) -> None:
        source = self.sourceEdit.toPlainText().strip()
        user_text = self.userEdit.toPlainText().strip()
        if not source:
            _set_status(self.statusLabel, "متن انگلیسی وجود ندارد. ابتدا متن را در PDF انتخاب کنید.", "error")
            return
        if not user_text:
            _set_status(self.statusLabel, "ابتدا ترجمه خودتان را بنویسید.", "error")
            self.userEdit.setFocus()
            return
        book_id = self.host.current_book_id()
        if not book_id:
            _set_status(self.statusLabel, "ابتدا یک کتاب PDF باز کنید.", "error")
            return
        if self._worker is not None and self._worker.isRunning():
            return
        if not self.host.allow_cloud_use():
            return
        allow_cloud = self.host.allow_cloud_use(silent=True)

        def fn(worker):
            return self.host.ctx.reviews.review_for_book(
                book_id, source, user_text, cancel_event=worker.cancel_event, allow_cloud=allow_cloud
            )

        def on_success(data):
            if self.host.current_book_id() != book_id:
                return
            self._review = data
            self._submitted_text = user_text
            self.resultBrowser.setHtml(render_review_html(data))
            self.saveBtn.setEnabled(True)
            self._set_busy(False)
            cache_note = " — از Cache" if data.get("cached") else ""
            _set_status(
                self.statusLabel,
                f"بررسی آماده شد (مدل: {data.get('model') or '-'}{cache_note}). می‌توانید نسخه‌ها را ذخیره کنید.",
                "success",
            )

        def on_error(message):
            self.resultBrowser.setHtml(rtl(f"<span style='color:#b91c1c'>{esc(message)}</span>"))
            self._set_busy(False)
            _set_status(self.statusLabel, message, "error")

        def on_cancelled():
            self.resultBrowser.setHtml(rtl("بررسی لغو شد."))
            self._set_busy(False)
            _set_status(self.statusLabel, "بررسی لغو شد.", "hint")

        self._review = None
        self.saveBtn.setEnabled(False)
        self._set_busy(True)
        self.resultBrowser.setHtml(rtl("در حال مقایسه ترجمه شما با متن اصلی... (ممکن است چند ثانیه طول بکشد)"))
        _set_status(self.statusLabel, "در حال پردازش...", "hint")
        self._worker = self.host.run_worker(
            fn,
            on_success=on_success,
            on_error=on_error,
            on_cancelled=on_cancelled,
            on_cancel=self.host.ctx.ai.cancel,
        )

    def save(self) -> None:
        if not self._review:
            return
        book_id = self.host.current_book_id()
        if not book_id:
            return
        source = self.sourceEdit.toPlainText().strip()
        try:
            user_translation_id = self.host.ctx.reviews.save(
                book_id, self.host.current_page(), source, self._submitted_text, self._review
            )
        except Exception as exc:
            _set_status(self.statusLabel, f"ذخیره ناموفق بود: {exc}", "error")
            return
        self.refresh_history()
        self.saveBtn.setEnabled(False)
        _set_status(
            self.statusLabel,
            f"نسخه اولیه، نسخه اصلاح‌شده و نتیجه بررسی ذخیره شد (شماره {user_translation_id}).",
            "success",
        )


# ============================================================================
# Notes
# ============================================================================
class NotesTab(QWidget):
    def __init__(self, host):
        super().__init__()
        self.host = host
        self._notes: dict[int, dict] = {}
        self._current_id: int | None = None
        self._loading = False

        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(6)

        row = QHBoxLayout()
        self.searchEdit = QLineEdit()
        self.searchEdit.setPlaceholderText("جست‌وجو در یادداشت‌ها...")
        self.searchEdit.textChanged.connect(self.refresh)
        self.newBtn = QPushButton("یادداشت جدید")
        self.newBtn.clicked.connect(self.new_note)
        row.addWidget(self.searchEdit, 1)
        row.addWidget(self.newBtn)
        root.addLayout(row)

        self.listWidget = QListWidget()
        self.listWidget.setFixedHeight(120)
        self.listWidget.currentItemChanged.connect(self._on_select)
        root.addWidget(self.listWidget)

        self.pageInfo = QLabel("")
        set_role(self.pageInfo, "hint")
        root.addWidget(self.pageInfo)

        self.titleEdit = QLineEdit()
        self.titleEdit.setPlaceholderText("عنوان یادداشت")
        root.addWidget(self.titleEdit)

        self.contentEdit = QPlainTextEdit()
        self.contentEdit.setPlaceholderText("متن یادداشت، تعریف مفهوم، فرمول، سؤال یا خلاصه...")
        root.addWidget(self.contentEdit, 1)

        buttons = QHBoxLayout()
        self.saveBtn = QPushButton("ذخیره یادداشت")
        self.saveBtn.setProperty("role", "primary")
        self.saveBtn.clicked.connect(self.save)
        self.deleteBtn = QPushButton("حذف")
        self.deleteBtn.setProperty("role", "danger")
        self.deleteBtn.clicked.connect(self.delete)
        self.exportBtn = QPushButton("خروجی Markdown کتاب")
        self.exportBtn.clicked.connect(self.host.export_markdown)
        buttons.addWidget(self.saveBtn)
        buttons.addWidget(self.deleteBtn)
        buttons.addWidget(self.exportBtn)
        root.addLayout(buttons)

        self.statusLabel = QLabel("")
        self.statusLabel.setWordWrap(True)
        set_role(self.statusLabel, "hint")
        root.addWidget(self.statusLabel)

    def on_book_changed(self) -> None:
        self._current_id = None
        self.titleEdit.clear()
        self.contentEdit.clear()
        self.searchEdit.blockSignals(True)
        self.searchEdit.clear()
        self.searchEdit.blockSignals(False)
        self.pageInfo.setText("")
        _set_status(self.statusLabel, "", "hint")
        self.refresh()

    def refresh(self) -> None:
        book_id = self.host.current_book_id()
        self._loading = True
        self.listWidget.clear()
        self._notes = {}
        if book_id:
            try:
                notes = self.host.ctx.notes.list(book_id, self.searchEdit.text().strip())
            except Exception:
                notes = []
            selected_row = -1
            for index, note in enumerate(notes):
                self._notes[int(note["id"])] = note
                page = f" — ص {note['page_number']}" if note.get("page_number") is not None else ""
                item = QListWidgetItem(f"{note.get('title')}{page}")
                item.setData(Qt.UserRole, int(note["id"]))
                self.listWidget.addItem(item)
                if self._current_id == int(note["id"]):
                    selected_row = index
            if selected_row >= 0:
                self.listWidget.setCurrentRow(selected_row)
        self._loading = False

    def _on_select(self, current: QListWidgetItem | None, _previous) -> None:
        if self._loading or current is None:
            return
        note_id = current.data(Qt.UserRole)
        self.load_note(int(note_id))

    def load_note(self, note_id: int) -> None:
        note = self._notes.get(note_id) or self.host.ctx.notes.get(note_id)
        if not note:
            return
        self._current_id = int(note["id"])
        self.titleEdit.setText(note.get("title") or "")
        self.contentEdit.setPlainText(note.get("content") or "")
        page = note.get("page_number")
        self.pageInfo.setText(
            f"شماره {note['id']} — صفحه {page if page is not None else '-'} — آخرین ویرایش: {note.get('updated_at') or '-'}"
        )

    def new_note(self) -> None:
        self._current_id = None
        self._loading = True
        self.listWidget.clearSelection()
        self.listWidget.setCurrentItem(None)
        self._loading = False
        page = self.host.current_page()
        self.titleEdit.clear()
        self.contentEdit.clear()
        self.titleEdit.setPlaceholderText(f"یادداشت صفحه {page or ''}".strip())
        self.pageInfo.setText(f"یادداشت جدید — صفحه {page if page is not None else '-'}")
        self.titleEdit.setFocus()
        _set_status(self.statusLabel, "یادداشت جدید. عنوان و متن را بنویسید و ذخیره کنید.", "hint")

    def save(self) -> None:
        book_id = self.host.current_book_id()
        if not book_id:
            _set_status(self.statusLabel, "ابتدا یک کتاب باز کنید.", "error")
            return
        title = self.titleEdit.text().strip()
        content = self.contentEdit.toPlainText()
        page = self.host.current_page()
        if not title:
            title = f"یادداشت صفحه {page}" if page else "یادداشت بدون عنوان"
            self.titleEdit.setText(title)
        try:
            if self._current_id:
                self.host.ctx.notes.update(self._current_id, title=title, content=content)
                note_id = self._current_id
                message = "یادداشت به‌روزرسانی شد."
            else:
                if not content.strip():
                    _set_status(self.statusLabel, "متن یادداشت خالی است.", "error")
                    return
                note_id = self.host.ctx.notes.create(book_id, title, content, "note", page)
                self._current_id = note_id
                message = "یادداشت ذخیره شد."
        except Exception as exc:
            _set_status(self.statusLabel, f"ذخیره ناموفق بود: {exc}", "error")
            return
        self.refresh()
        self.load_note(note_id)
        _set_status(self.statusLabel, message, "success")
        self.host.status_message(message)

    def delete(self) -> None:
        if not self._current_id:
            return
        answer = QMessageBox.question(self, "حذف یادداشت", "این یادداشت حذف شود؟ این کار برگشت‌پذیر نیست.")
        if answer != QMessageBox.Yes:
            return
        note_id = self._current_id
        self.host.ctx.notes.delete(note_id)
        self._current_id = None
        self.titleEdit.clear()
        self.contentEdit.clear()
        self.pageInfo.setText("")
        self.refresh()
        _set_status(self.statusLabel, "یادداشت حذف شد.", "hint")
        self.host.status_message("یادداشت حذف شد.")

    def refresh_after_ai(self, note_id: int | None = None) -> None:
        self.refresh()
        if note_id:
            self._current_id = note_id
            self.load_note(note_id)


# ============================================================================
# Glossary
# ============================================================================
class GlossaryTab(QWidget):
    def __init__(self, host):
        super().__init__()
        self.host = host
        self._book_id: int | None = None
        self._terms: dict[int, dict] = {}
        self._selected_id: int | None = None
        self._loading = False

        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(6)

        row = QHBoxLayout()
        self.searchEdit = QLineEdit()
        self.searchEdit.setPlaceholderText("جست‌وجو در واژه‌نامه کتاب...")
        self.searchEdit.textChanged.connect(self.refresh)
        self.sortCombo = QComboBox()
        self.sortCombo.addItem("الفبا", "alpha")
        self.sortCombo.addItem("اخیر", "recent")
        self.sortCombo.addItem("وضعیت", "status")
        self.sortCombo.addItem("صفحه", "page")
        self.sortCombo.currentIndexChanged.connect(self.refresh)
        row.addWidget(self.searchEdit, 1)
        row.addWidget(self.sortCombo)
        root.addLayout(row)

        layer_row = QHBoxLayout()
        layer_row.addWidget(QLabel("لایه:"))
        self.layerCombo = QComboBox()
        for scope in ("document", "domain", "global"):
            self.layerCombo.addItem(SCOPE_LABELS[scope], scope)
        self.layerCombo.currentIndexChanged.connect(self._on_layer_changed)
        layer_row.addWidget(self.layerCombo, 1)
        layer_row.addWidget(QLabel("حوزه:"))
        self.domainCombo = QComboBox()
        for code, label in DOMAINS.items():
            if code != "general":
                self.domainCombo.addItem(label, code)
        self.domainCombo.currentIndexChanged.connect(self.refresh)
        layer_row.addWidget(self.domainCombo, 1)
        root.addLayout(layer_row)

        bookmark_row = QHBoxLayout()
        bookmark_row.addWidget(QLabel("حوزه این سند:"))
        self.bookDomainCombo = QComboBox()
        self.bookDomainCombo.addItem("بدون حوزه", "")
        for code, label in DOMAINS.items():
            if code != "general":
                self.bookDomainCombo.addItem(label, code)
        self.bookDomainCombo.currentIndexChanged.connect(self._on_book_domain_changed)
        bookmark_row.addWidget(self.bookDomainCombo, 1)
        root.addLayout(bookmark_row)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["واژه انگلیسی", "معادل فارسی", "حوزه / لایه", "وضعیت", "صفحه"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.horizontalHeader().setStretchLastSection(False)
        self.table.setColumnWidth(0, 100)
        self.table.setColumnWidth(1, 110)
        self.table.setColumnWidth(2, 90)
        self.table.setColumnWidth(3, 70)
        self.table.setColumnWidth(4, 40)
        self.table.setFixedHeight(140)
        self.table.itemSelectionChanged.connect(self._on_select)
        root.addWidget(self.table)

        form = QGridLayout()
        form.setHorizontalSpacing(6)
        form.setVerticalSpacing(4)
        form.addWidget(QLabel("واژه انگلیسی:"), 0, 0)
        self.englishEdit = QLineEdit()
        self.englishEdit.setLayoutDirection(Qt.LeftToRight)
        self.englishEdit.setPlaceholderText("مثلاً gradient descent")
        form.addWidget(self.englishEdit, 0, 1, 1, 3)
        form.addWidget(QLabel("معادل فارسی:"), 1, 0)
        self.persianEdit = QLineEdit()
        form.addWidget(self.persianEdit, 1, 1)
        form.addWidget(QLabel("وضعیت:"), 1, 2)
        self.statusCombo = QComboBox()
        for code, label in STATUS_LABELS.items():
            self.statusCombo.addItem(label, code)
        form.addWidget(self.statusCombo, 1, 3)
        form.addWidget(QLabel("حوزه اصطلاح:"), 2, 0)
        self.termDomainCombo = QComboBox()
        self.termDomainCombo.addItem("بدون حوزه", "")
        for code, label in DOMAINS.items():
            if code != "general":
                self.termDomainCombo.addItem(label, code)
        form.addWidget(self.termDomainCombo, 2, 1)
        self.layerHint = QLabel("")
        set_role(self.layerHint, "hint")
        form.addWidget(self.layerHint, 2, 2, 1, 2)
        root.addLayout(form)

        self.definitionEdit = QPlainTextEdit()
        self.definitionEdit.setPlaceholderText("تعریف / توضیح اصطلاح...")
        self.definitionEdit.setFixedHeight(70)
        root.addWidget(self.definitionEdit)

        self.notesEdit = QLineEdit()
        self.notesEdit.setPlaceholderText("یادداشت شخصی شما درباره این اصطلاح...")
        root.addWidget(self.notesEdit)

        grid = QGridLayout()
        grid.setHorizontalSpacing(6)
        grid.setVerticalSpacing(6)
        self.saveEditBtn = QPushButton("ذخیره ویرایش")
        self.saveEditBtn.setProperty("role", "primary")
        self.saveEditBtn.clicked.connect(self.save_edit)
        self.deleteBtn = QPushButton("حذف")
        self.deleteBtn.setProperty("role", "danger")
        self.deleteBtn.clicked.connect(self.delete_term)
        self.flashcardsBtn = QPushButton("مرور فلش‌کارت")
        self.flashcardsBtn.clicked.connect(self.host.open_flashcard_dialog)
        self.exportCsvBtn = QPushButton("خروجی CSV")
        self.exportCsvBtn.clicked.connect(partial(self.export, "csv"))
        self.exportMdBtn = QPushButton("خروجی Markdown")
        self.exportMdBtn.clicked.connect(partial(self.export, "md"))
        self.addBtn = QPushButton("افزودن / ثبت اصطلاح")
        self.addBtn.clicked.connect(self.add_term)
        grid.addWidget(self.addBtn, 0, 0, 1, 2)
        grid.addWidget(self.saveEditBtn, 1, 0)
        grid.addWidget(self.deleteBtn, 1, 1)
        grid.addWidget(self.exportCsvBtn, 2, 0)
        grid.addWidget(self.exportMdBtn, 2, 1)
        grid.addWidget(self.flashcardsBtn, 3, 0, 1, 2)
        root.addLayout(grid)

        self.statusLabel = QLabel("")
        self.statusLabel.setWordWrap(True)
        set_role(self.statusLabel, "hint")
        root.addWidget(self.statusLabel)
        root.addStretch(1)
        self.domainCombo.setEnabled(False)
        self._set_editor_enabled(False)

    def _set_editor_enabled(self, enabled: bool) -> None:
        for widget in (
            self.englishEdit,
            self.persianEdit,
            self.definitionEdit,
            self.notesEdit,
            self.statusCombo,
            self.termDomainCombo,
            self.saveEditBtn,
            self.deleteBtn,
        ):
            widget.setEnabled(enabled)

    def _current_scope(self) -> str:
        return str(self.layerCombo.currentData() or "document")

    def _current_domain(self) -> str:
        return str(self.domainCombo.currentData() or "math")

    def _terms_from_repo(self, book_id: int | None, search: str, sort: str) -> list[dict]:
        scope = self._current_scope()
        termbase = self.host.ctx.termbase
        if scope == "global":
            return termbase.list("global", search=search)
        if scope == "domain":
            return termbase.list("domain", domain=self._current_domain(), search=search)
        if not book_id:
            return []
        rows = termbase.list("document", book_id=book_id, search=search)
        order = {
            "recent": lambda t: str(t.get("updated_at") or ""),
            "status": lambda t: {"new": 0, "learning": 1, "learned": 2}.get(str(t.get("learning_status") or "new"), 0),
            "page": lambda t: int(t.get("page_number") or 999999),
        }.get(sort)
        if order is not None:
            rows = sorted(rows, key=lambda t: (order(t), str(t.get("english_term") or "").lower()), reverse=sort == "recent")
        return rows

    def _domain_display(self, term: dict) -> str:
        scope = self._current_scope()
        if scope == "domain":
            return domain_label(self._current_domain())
        if scope == "global":
            return "عمومی" + (f" / {domain_label(term.get('domain'))}" if term.get("domain") else "")
        return "سند" + (f" / {domain_label(term.get('domain'))}" if term.get("domain") else "")

    def _on_layer_changed(self) -> None:
        self._selected_id = None
        self._set_editor_enabled(False)
        self.englishEdit.clear()
        self.persianEdit.clear()
        self.definitionEdit.clear()
        self.notesEdit.clear()
        self.domainCombo.setEnabled(self._current_scope() == "domain")
        self.termDomainCombo.setEnabled(self._current_scope() != "domain")
        if self._current_scope() == "domain":
            self.layerHint.setText("حوزه از انتخاب بالا تعیین می‌شود.")
        elif self._current_scope() == "global":
            self.layerHint.setText("واژه‌نامه عمومی؛ در صورت تداخل، حوزه و سند اولویت دارند.")
        else:
            self.layerHint.setText("اولویت اول: واژه‌نامه همین سند.")
        self.refresh()

    def on_book_changed(self) -> None:
        self._selected_id = None
        self._loading = True
        self.searchEdit.clear()
        self.bookDomainCombo.blockSignals(True)
        book_id = self.host.current_book_id()
        domain = self.host.ctx.termbase.document_domain(book_id) or ""
        index = self.bookDomainCombo.findData(domain)
        self.bookDomainCombo.setCurrentIndex(max(0, index))
        self.bookDomainCombo.setEnabled(book_id is not None)
        self.bookDomainCombo.blockSignals(False)
        self._loading = False
        self.refresh()

    def _on_book_domain_changed(self) -> None:
        if self._loading:
            return
        book_id = self.host.current_book_id()
        if not book_id:
            return
        self.host.ctx.termbase.set_document_domain(book_id, str(self.bookDomainCombo.currentData() or "") or None)
        self.host.status_message("حوزه این سند ذخیره شد.")
        self.refresh()

    def refresh(self) -> None:
        book_id = self.host.current_book_id()
        self._book_id = book_id
        scope = self._current_scope()
        self._loading = True
        self.table.setRowCount(0)
        self._terms = {}
        terms = self._terms_from_repo(book_id, self.searchEdit.text().strip(), self.sortCombo.currentData() or "alpha")
        if scope == "document" and book_id is None:
            terms = []
        self.table.setRowCount(len(terms))
        selected_row = -1
        for row_index, term in enumerate(terms):
            term_id = int(term["id"])
            self._terms[term_id] = term
            values = [
                term.get("english_term") or "",
                term.get("persian_equivalent") or "",
                self._domain_display(term),
                STATUS_LABELS.get(term.get("learning_status") or "new", "") if scope == "document" else "",
                str(term.get("page_number")) if term.get("page_number") is not None else "",
            ]
            for col, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setData(Qt.UserRole, term_id)
                if col == 0:
                    item.setToolTip(term.get("definition") or term.get("user_notes") or "")
                self.table.setItem(row_index, col, item)
            if term_id == self._selected_id:
                selected_row = row_index
        if selected_row >= 0:
            self.table.selectRow(selected_row)
        elif self._selected_id is not None:
            self._selected_id = None
            self._set_editor_enabled(False)
            self.englishEdit.clear()
            self.persianEdit.clear()
            self.definitionEdit.clear()
            self.notesEdit.clear()
        self._loading = False
        count = len(self._terms)
        scope_text = {
            "document": "واژه‌نامه این سند",
            "domain": f"واژه‌نامه حوزه {domain_label(self._current_domain())}",
            "global": "واژه‌نامه عمومی",
        }[scope]
        if scope == "document" and book_id is None:
            _set_status(self.statusLabel, "ابتدا یک کتاب باز کنید.", "hint")
        else:
            _set_status(
                self.statusLabel,
                f"{count} اصطلاح در {scope_text}. اولویت اعمال: سند > حوزه > عمومی.",
                "hint",
            )

    def _on_select(self) -> None:
        if self._loading:
            return
        items = self.table.selectedItems()
        if not items:
            return
        term_id = items[0].data(Qt.UserRole)
        if term_id is None:
            return
        term = self._terms.get(int(term_id))
        if not term:
            return
        self._selected_id = int(term_id)
        self._set_editor_enabled(True)
        self.englishEdit.setText(term.get("english_term") or "")
        self.persianEdit.setText(term.get("persian_equivalent") or "")
        self.definitionEdit.setPlainText(term.get("definition") or "")
        self.notesEdit.setText(term.get("user_notes") or "")
        index = self.statusCombo.findData(term.get("learning_status") or "new")
        self.statusCombo.setCurrentIndex(max(0, index))
        index = self.termDomainCombo.findData(term.get("domain") or "")
        self.termDomainCombo.setCurrentIndex(max(0, index))

    def add_term(self) -> None:
        scope = self._current_scope()
        english = self.englishEdit.text().strip()
        persian = self.persianEdit.text().strip()
        if not english:
            _set_status(self.statusLabel, "واژه انگلیسی را بنویسید.", "error")
            return
        if not persian:
            _set_status(self.statusLabel, "معادل فارسی را بنویسید.", "error")
            return
        book_id = self.host.current_book_id()
        domain = self.termDomainCombo.currentData() or None
        try:
            self.host.ctx.termbase.add(
                scope,
                english,
                persian,
                definition=self.definitionEdit.toPlainText().strip(),
                user_notes=self.notesEdit.text().strip(),
                domain=self._current_domain() if scope == "domain" else domain,
                book_id=book_id,
            )
        except Exception as exc:
            _set_status(self.statusLabel, f"ثبت اصطلاح ناموفق بود: {exc}", "error")
            return
        self._selected_id = None
        self.englishEdit.clear()
        self.persianEdit.clear()
        self.definitionEdit.clear()
        self.notesEdit.clear()
        self._set_editor_enabled(False)
        self.refresh()
        _set_status(self.statusLabel, "اصطلاح ثبت شد.", "success")
        self.host.status_message("اصطلاح به واژه‌نامه اضافه شد.")

    def save_edit(self) -> None:
        if not self._selected_id:
            return
        scope = self._current_scope()
        fields = {
            "english_term": self.englishEdit.text().strip(),
            "persian_equivalent": self.persianEdit.text().strip(),
            "definition": self.definitionEdit.toPlainText().strip(),
            "user_notes": self.notesEdit.text().strip(),
        }
        if scope == "document":
            fields["learning_status"] = self.statusCombo.currentData() or "new"
        if not fields["english_term"]:
            _set_status(self.statusLabel, "واژه انگلیسی نمی‌تواند خالی باشد.", "error")
            return
        if scope == "global":
            fields["domain"] = self.termDomainCombo.currentData() or None
        elif scope == "document":
            fields["domain"] = self.termDomainCombo.currentData() or None
        try:
            self.host.ctx.termbase.update(scope, self._selected_id, **fields)
        except Exception as exc:
            _set_status(self.statusLabel, f"ذخیره ناموفق بود: {exc}", "error")
            return
        _set_status(self.statusLabel, "تغییرات واژه‌نامه ذخیره شد.", "success")
        self.host.status_message("تغییرات واژه‌نامه ذخیره شد.")
        self.refresh()

    def delete_term(self) -> None:
        if not self._selected_id:
            return
        term = self._terms.get(self._selected_id) or {}
        answer = QMessageBox.question(
            self, "حذف اصطلاح", f"اصطلاح «{term.get('english_term') or ''}» از واژه‌نامه حذف شود؟"
        )
        if answer != QMessageBox.Yes:
            return
        try:
            self.host.ctx.termbase.delete(self._current_scope(), self._selected_id)
        except Exception as exc:
            _set_status(self.statusLabel, f"حذف ناموفق بود: {exc}", "error")
            return
        self._selected_id = None
        self.englishEdit.clear()
        self.persianEdit.clear()
        self.definitionEdit.clear()
        self.notesEdit.clear()
        self._set_editor_enabled(False)
        self.refresh()
        self.host.status_message("اصطلاح حذف شد.")

    def export(self, fmt: str) -> None:
        book_id = self.host.current_book_id()
        if not book_id:
            _set_status(self.statusLabel, "ابتدا یک کتاب باز کنید.", "error")
            return
        book = self.host.ctx.repo.get_book(book_id) or {}
        stem = "glossary-" + "".join(ch if ch.isalnum() else "-" for ch in (book.get("title") or "book")).strip("-")[:40]
        default_dir = self.host.ctx.settings.export_dir()
        if fmt == "csv":
            default_name = f"{default_dir}/{stem}.csv"
            path, _ = QFileDialog.getSaveFileName(self, "ذخیره خروجی CSV", default_name, "CSV Files (*.csv)")
            if path:
                try:
                    self.host.ctx.glossary.export_csv(book_id, path)
                    _set_status(self.statusLabel, f"خروجی CSV ذخیره شد: {path}", "success")
                except Exception as exc:
                    _set_status(self.statusLabel, f"خروجی CSV ناموفق بود: {exc}", "error")
        else:
            default_name = f"{default_dir}/{stem}.md"
            path, _ = QFileDialog.getSaveFileName(self, "ذخیره خروجی Markdown", default_name, "Markdown Files (*.md)")
            if path:
                try:
                    self.host.ctx.glossary.export_markdown(book_id, path)
                    _set_status(self.statusLabel, f"خروجی Markdown ذخیره شد: {path}", "success")
                except Exception as exc:
                    _set_status(self.statusLabel, f"خروجی Markdown ناموفق بود: {exc}", "error")


# ============================================================================
# AI Assistant
# ============================================================================
ASSISTANT_ACTIONS = [
    ("توضیح پاراگراف", "explain_paragraph"),
    ("توضیح فرمول", "explain_formula"),
    ("خلاصه بخش", "summarize"),
    ("مفاهیم کلیدی", "key_concepts"),
    ("اصطلاحات فنی", "technical_terms"),
    ("سوالات مطالعه", "study_questions"),
    ("مقایسه درک من", "compare_understanding"),
]
ACTION_LABELS = {task: label for label, task in ASSISTANT_ACTIONS}
ACTION_LABELS["ask"] = "پرسش"


class AssistantTab(QWidget):
    def __init__(self, host):
        super().__init__()
        self.host = host
        self._worker = None
        self._action_buttons: list[QPushButton] = []
        self._last_task = ""
        self._last_result = ""
        self._last_context = ""
        self._last_formula = ""
        self._last_page: int | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(6)

        top = QHBoxLayout()
        hint = QLabel("متن زمینه (فقط همین متن ارسال می‌شود):")
        set_role(hint, "hint")
        top.addWidget(hint, 1)
        self.useSelectionBtn = QPushButton("انتخاب فعلی")
        self.useSelectionBtn.clicked.connect(self.use_current_selection)
        self.usePageBtn = QPushButton("کل صفحه فعلی")
        self.usePageBtn.clicked.connect(self.use_current_page)
        top.addWidget(self.useSelectionBtn)
        top.addWidget(self.usePageBtn)
        root.addLayout(top)

        self.contextEdit = QPlainTextEdit()
        _ltr_widget(self.contextEdit)
        self.contextEdit.setPlaceholderText("متن انتخاب‌شده از کتاب را اینجا ببینید یا محدوده دلخواه را بچسبانید...")
        self.contextEdit.setFixedHeight(76)
        root.addWidget(self.contextEdit)

        grid = QGridLayout()
        grid.setHorizontalSpacing(6)
        grid.setVerticalSpacing(6)
        for index, (label, task) in enumerate(ASSISTANT_ACTIONS):
            button = QPushButton(label)
            button.clicked.connect(partial(self.run_action, task))
            self._action_buttons.append(button)
            grid.addWidget(button, index // 2, index % 2)
        root.addLayout(grid)

        qrow = QHBoxLayout()
        self.questionEdit = QLineEdit()
        self.questionEdit.setPlaceholderText("پرسش شما درباره این متن... (برای «مقایسه درک من» توضیح خود را اینجا بنویسید)")
        self.questionEdit.returnPressed.connect(self.ask_free)
        self.askBtn = QPushButton("بپرس")
        self.askBtn.setProperty("role", "primary")
        self.askBtn.clicked.connect(self.ask_free)
        qrow.addWidget(self.questionEdit, 1)
        qrow.addWidget(self.askBtn)
        root.addLayout(qrow)

        controls = QHBoxLayout()
        self.cancelBtn = QPushButton("لغو")
        self.cancelBtn.setEnabled(False)
        self.cancelBtn.clicked.connect(self._cancel)
        self.saveNoteBtn = QPushButton("ذخیره به عنوان یادداشت")
        self.saveNoteBtn.setEnabled(False)
        self.saveNoteBtn.clicked.connect(self.save_note)
        self.saveFormulaBtn = QPushButton("ذخیره فرمول")
        self.saveFormulaBtn.setEnabled(False)
        self.saveFormulaBtn.clicked.connect(self.save_formula)
        controls.addWidget(self.cancelBtn)
        controls.addStretch(1)
        controls.addWidget(self.saveFormulaBtn)
        controls.addWidget(self.saveNoteBtn)
        root.addLayout(controls)

        self.statusLabel = QLabel("")
        self.statusLabel.setWordWrap(True)
        set_role(self.statusLabel, "hint")
        root.addWidget(self.statusLabel)

        self.outputBrowser = QTextBrowser()
        self.outputBrowser.setLayoutDirection(Qt.RightToLeft)
        self.outputBrowser.setOpenExternalLinks(False)
        self.outputBrowser.setMinimumHeight(170)
        self.outputBrowser.setPlaceholderText("پاسخ دستیار مطالعه اینجا نمایش داده می‌شود.")
        root.addWidget(self.outputBrowser, 1)

    # ----------------------------------------------------------------- helpers
    def set_context(self, text: str) -> None:
        if text.strip():
            self.contextEdit.setPlainText(text.strip())

    def use_current_selection(self) -> None:
        text = self.host.selected_text().strip()
        if text:
            self.contextEdit.setPlainText(text)
            _set_status(self.statusLabel, "متن انتخاب‌شده به عنوان زمینه قرار گرفت.", "hint")
        else:
            _set_status(self.statusLabel, "متنی در PDF انتخاب نشده است.", "error")

    def use_current_page(self) -> None:
        text = self.host.current_page_text().strip()
        if text:
            self.contextEdit.setPlainText(text)
            _set_status(self.statusLabel, "متن کل صفحه فعلی به عنوان زمینه قرار گرفت.", "hint")
        else:
            _set_status(self.statusLabel, "متن قابل استخراجی در این صفحه وجود ندارد.", "error")

    def _set_busy(self, busy: bool) -> None:
        for button in self._action_buttons:
            button.setEnabled(not busy)
        self.askBtn.setEnabled(not busy)
        self.cancelBtn.setEnabled(busy)
        if busy:
            self.saveNoteBtn.setEnabled(False)
            self.saveFormulaBtn.setEnabled(False)

    def _cancel(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            self._worker.cancel()
            _set_status(self.statusLabel, "در حال لغو درخواست...", "hint")

    # ------------------------------------------------------------------ actions
    def run_action(self, task: str) -> None:
        context = self.contextEdit.toPlainText().strip()
        if not context:
            _set_status(self.statusLabel, "متن زمینه خالی است. ابتدا متنی از PDF انتخاب کنید.", "error")
            return
        book_id = self.host.current_book_id()
        glossary = self.host.ctx.repo.glossary_map(book_id) if book_id else {}
        formula = ""
        if task == "explain_formula":
            candidates = extract_formula_candidates(context)
            formula = candidates[0] if candidates else context[:1500]
            payload = {"formula": formula, "context": context}
        elif task == "compare_understanding":
            user_text = self.questionEdit.text().strip()
            if not user_text:
                _set_status(
                    self.statusLabel,
                    "برای «مقایسه درک من»، توضیح یا ترجمه خود را در کادر پرسش بنویسید و دوباره بزنید.",
                    "error",
                )
                self.questionEdit.setFocus()
                return
            payload = {"source_text": context, "user_text": user_text}
        else:
            payload = {"text": context, "glossary": glossary}
        self._start(task, payload, context, formula)

    def ask_free(self) -> None:
        question = self.questionEdit.text().strip()
        if not question:
            _set_status(self.statusLabel, "پرسش خود را در کادر پایین بنویسید.", "error")
            self.questionEdit.setFocus()
            return
        context = self.contextEdit.toPlainText().strip()
        self._start("ask", {"context": context, "question": question}, context, "")

    def _start(self, task: str, payload: dict, context: str, formula: str) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        if not self.host.allow_cloud_use():
            return
        allow_cloud = self.host.allow_cloud_use(silent=True)
        page = self.host.current_page()
        label = ACTION_LABELS.get(task, task)

        def fn(worker):
            return self.host.ctx.ai.run(
                task,
                payload,
                cancel_event=worker.cancel_event,
                allow_cloud=allow_cloud,
            )

        def on_success(result):
            self._last_task = task
            self._last_result = result.text
            self._last_context = context
            self._last_formula = formula
            self._last_page = page
            self.outputBrowser.setMarkdown(result.text)
            self._set_busy(False)
            self.saveNoteBtn.setEnabled(True)
            self.saveFormulaBtn.setEnabled(task == "explain_formula")
            cache_note = " — از Cache" if result.cached else ""
            _set_status(
                self.statusLabel,
                f"«{label}» آماده شد (مدل: {result.model}{cache_note}).",
                "success",
            )

        def on_error(message):
            self.outputBrowser.setHtml(rtl(f"<span style='color:#b91c1c'>{esc(message)}</span>"))
            self._set_busy(False)
            _set_status(self.statusLabel, message, "error")

        def on_cancelled():
            self.outputBrowser.setHtml(rtl("درخواست لغو شد."))
            self._set_busy(False)
            _set_status(self.statusLabel, "درخواست لغو شد.", "hint")

        self._set_busy(True)
        self.outputBrowser.setHtml(rtl(f"در حال اجرای «{esc(label)}»... (بارگذاری مدل ممکن است چند ثانیه طول بکشد)"))
        _set_status(self.statusLabel, "در حال پردازش با هوش مصنوعی...", "hint")
        self._worker = self.host.run_worker(
            fn,
            on_success=on_success,
            on_error=on_error,
            on_cancelled=on_cancelled,
            on_cancel=self.host.ctx.ai.cancel,
        )

    def save_note(self) -> None:
        if not self._last_result:
            return
        label = ACTION_LABELS.get(self._last_task, self._last_task or "دستیار")
        page = self._last_page if self._last_page is not None else self.host.current_page()
        title = f"{label} — صفحه {page}" if page else label
        note_type = "formula" if self._last_task == "explain_formula" else (
            "summary" if self._last_task == "summarize" else "note"
        )
        context_excerpt = " ".join(self._last_context.split())[:500]
        content = self._last_result.strip()
        if context_excerpt:
            content += f"\n\n---\n\n**متن زمینه (صفحه {page if page is not None else '-'}):**\n\n> {context_excerpt}"
        self.host.save_note_from_ai(title, content, note_type, page)

    def save_formula(self) -> None:
        if not self._last_formula:
            return
        page = self._last_page if self._last_page is not None else self.host.current_page()
        self.host.save_formula_from_ai(self._last_formula, self._last_result, self._last_context, page)


# ============================================================================
# Study panel
# ============================================================================
class StudyPanel(QWidget):
    def __init__(self, host, parent=None):
        super().__init__(parent)
        self.host = host
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.dictionary_tab = DictionaryTab(host)
        self.translation_tab = TranslationTab(host)
        self.my_translation_tab = MyTranslationTab(host)
        self.notes_tab = NotesTab(host)
        self.glossary_tab = GlossaryTab(host)
        self.assistant_tab = AssistantTab(host)
        self.tabs.addTab(self.dictionary_tab, "دیکشنری")
        self.tabs.addTab(self.translation_tab, "ترجمه")
        self.tabs.addTab(self.my_translation_tab, "ترجمه من")
        self.tabs.addTab(self.notes_tab, "یادداشت‌ها")
        self.tabs.addTab(self.glossary_tab, "واژه‌نامه")
        self.tabs.addTab(self.assistant_tab, "دستیار")
        root.addWidget(self.tabs)
        self.setMinimumWidth(340)

    def set_book(self, book_id: int | None) -> None:
        self.translation_tab.on_book_changed()
        self.my_translation_tab.on_book_changed()
        self.notes_tab.on_book_changed()
        self.glossary_tab.on_book_changed()
        self.dictionary_tab.refresh_history()

    def set_selection(self, text: str) -> None:
        if not text.strip():
            return
        self.translation_tab.set_source(text)
        self.my_translation_tab.set_source(text)
        self.assistant_tab.set_context(text)

    def select_tab(self, index: int) -> None:
        self.tabs.setCurrentIndex(max(0, min(self.tabs.count() - 1, index)))
