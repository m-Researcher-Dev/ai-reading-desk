"""تست رابط کاربری در حالت offscreen: دابل‌کلیک، انتخاب، جست‌وجو، نشان، یادداشت، خروجی و دیالوگ‌ها."""
from __future__ import annotations

import sys

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QInputDialog, QTabWidget

from app.core.context import AppContext
from app.dictionary.importer import import_dictionary
from app.ui.main_window import MainWindow
from conftest import make_english_pdf


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication(sys.argv[:1])
    # مثل app/main.py: رابط کاربری راست‌به‌چپ
    app.setLayoutDirection(Qt.RightToLeft)
    return app


@pytest.fixture
def small_dict(ctx, tmp_path):
    csv = tmp_path / "ui-dict.csv"
    csv.write_text(
        "word,definition,pos\n"
        "distill,تقطیر کردن؛ عصاره‌گیری کردن,verb\n"
        "attempt,تلاش کردن,verb\n"
        "gradient,گرادیان؛ شیب,noun\n",
        encoding="utf-8",
    )
    import_dictionary(csv, ctx.dict_dir, name="UI Test Dict", license="MIT")
    ctx.dictionary.sync_sources()


@pytest.fixture
def window(qapp, ctx, small_dict, tmp_path):
    win = MainWindow(ctx)
    win.show()
    qapp.processEvents()
    yield win
    try:
        win.close()
    except Exception:
        pass
    qapp.processEvents()


def _char_point(view, layout, index):
    ch = layout["chars"][index]
    return QPoint(
        int((ch["x0"] + ch["x1"]) / 2 * view.scale),
        int((ch["y0"] + ch["y1"]) / 2 * view.scale),
    )


def test_pdf_double_click_dictionary_popup_and_glossary(window, qapp, tmp_path):
    pdf = make_english_pdf(tmp_path / "book.pdf")
    window.open_book_path(str(pdf))
    qapp.processEvents()
    view = window.view
    assert window.pdf_doc is not None and window.book is not None
    layout = view._layout
    assert layout and len(layout["chars"]) > 100
    line = next(l for l in layout["lines"] if "distill" in l["text"])
    char_index = line["start"] + line["text"].index("distill") + 2
    QTest.mouseDClick(view, Qt.LeftButton, Qt.NoModifier, _char_point(view, layout, char_index))
    qapp.processEvents()

    tab = window.panel.dictionary_tab
    assert tab._word == "distill"
    assert "تقطیر کردن" in tab.resultBrowser.toPlainText()
    assert window.popup.isVisible() is True
    assert window.popup._word == "distill"
    window.popup.hide()
    assert tab._ipa, "تلفظ IPA باید از eng_to_ipa یا مدخل‌ها پر شود"
    assert "attempts to distill" in tab._sentence

    # ذخیره در واژه‌نامه کتاب
    tab.save_to_glossary()
    qapp.processEvents()
    book_id = int(window.book["id"])
    terms = window.ctx.repo.list_glossary(book_id)
    assert len(terms) == 1
    assert terms[0]["english_term"] == "distill"
    assert "تقطیر" in (terms[0]["persian_equivalent"] or "")
    assert window.panel.glossary_tab.table.rowCount() == 1

    # جست‌وجوی واژه از نوار دیکشنری
    tab.searchEdit.setText("attempts")
    tab.lookup_from_input()
    qapp.processEvents()
    assert tab._word == "attempts"
    assert "تلاش کردن" in tab.resultBrowser.toPlainText()


def test_drag_selection_search_and_bookmark(window, qapp, tmp_path):
    pdf = make_english_pdf(tmp_path / "book2.pdf")
    window.open_book_path(str(pdf))
    qapp.processEvents()
    view = window.view
    layout = view._layout
    line = next(l for l in layout["lines"] if "Machine learning attempts" in l["text"])
    start_i = line["start"]
    end_i = line["start"] + line["text"].index("patterns")
    QTest.mousePress(view, Qt.LeftButton, Qt.NoModifier, _char_point(view, layout, start_i))
    QTest.mouseMove(view, _char_point(view, layout, end_i))
    QTest.mouseRelease(view, Qt.LeftButton, Qt.NoModifier, _char_point(view, layout, end_i))
    qapp.processEvents()

    selection = window.selected_text()
    assert "Machine learning attempts" in selection
    assert "distill" in selection
    assert window.panel.translation_tab.sourceEdit.toPlainText().strip() == selection.strip()
    assert window.panel.my_translation_tab.sourceEdit.toPlainText().strip() == selection.strip()
    assert window.panel.assistant_tab.contextEdit.toPlainText().strip() == selection.strip()
    assert view.selected_word() == "Machine"

    # انتخاب با ماوس در کلیک ساده پاک می‌شود
    blank = QPoint(5, 5)
    QTest.mouseClick(view, Qt.LeftButton, Qt.NoModifier, blank)
    qapp.processEvents()
    assert window.selected_text() == ""

    # جست‌وجو
    window.searchEdit.setText("gradient")
    window.do_search()
    qapp.processEvents()
    hits = view._search_hits
    assert len(hits) >= 2
    assert "1" in window.hitLabel.text() and str(len(hits)) in window.hitLabel.text()
    assert view.page_number == hits[0]["page"]
    window.search_next()
    qapp.processEvents()
    assert view.hit_status()[0] == 2
    window.searchPrevBtn.click()
    qapp.processEvents()
    assert view.hit_status()[0] == 1
    window.searchEdit.setText("no-such-phrase-xyz")
    window.do_search()
    qapp.processEvents()
    assert view._search_hits == []
    assert window.hitLabel.text() in ("بدون نتیجه", "0", "")

    # نشان صفحه ۲
    window.pageEdit.setText("2")
    window._go_to_page_from_edit()
    qapp.processEvents()
    assert view.page_number == 2
    window.bookmarkBtn.click()
    qapp.processEvents()
    book_id = int(window.book["id"])
    assert window.ctx.repo.is_bookmarked(book_id, 2) is True
    assert window.bookmarkBtn.isChecked() is True
    window.bookmarkBtn.click()
    qapp.processEvents()
    assert window.ctx.repo.is_bookmarked(book_id, 2) is False


def test_progress_persist_and_reopen(qapp, tmp_path):
    data_dir = tmp_path / "data"
    export_dir = tmp_path / "exports"
    pdf = make_english_pdf(tmp_path / "persist.pdf")
    ctx = AppContext(data_dir=data_dir, export_dir=export_dir)
    win = MainWindow(ctx)
    win.show()
    qapp.processEvents()
    win.open_book_path(str(pdf))
    qapp.processEvents()
    book_id = int(win.book["id"])
    win.pageEdit.setText("2")
    win._go_to_page_from_edit()
    qapp.processEvents()
    assert win.view.page_number == 2
    win.bookmarkBtn.click()
    qapp.processEvents()
    win.flush_progress()
    win.flush_study_time()
    win.close()
    qapp.processEvents()

    ctx2 = AppContext(data_dir=data_dir, export_dir=export_dir)
    win2 = MainWindow(ctx2)
    win2.show()
    qapp.processEvents()
    progress = ctx2.repo.get_progress(book_id)
    assert progress["last_page"] == 2
    win2.open_book_by_id(book_id)
    qapp.processEvents()
    assert win2.book is not None and win2.book["title"] == "Test Book"
    assert win2.view.page_number == 2
    assert win2.bookmarkBtn.isChecked() is True
    assert "2" in win2.pageEdit.text()
    win2.close()
    qapp.processEvents()


def test_notes_export_and_ai_saves(window, qapp, tmp_path, monkeypatch):
    pdf = make_english_pdf(tmp_path / "notes.pdf")
    window.open_book_path(str(pdf))
    qapp.processEvents()
    book_id = int(window.book["id"])

    window.panel.select_tab(3)
    notes = window.panel.notes_tab
    notes.new_note()
    notes.titleEdit.setText("خلاصه فصل اول")
    notes.contentEdit.setPlainText("یادداشت آزمایشی\nخط دوم")
    notes.save()
    qapp.processEvents()
    saved = window.ctx.repo.list_notes(book_id)
    assert len(saved) == 1
    assert saved[0]["title"] == "خلاصه فصل اول"
    assert "خط دوم" in saved[0]["content"]
    assert window.ctx.repo.get_note(saved[0]["id"]) is not None
    assert window.ctx.repo.get_note(saved[0]["id"])["content"] == saved[0]["content"]

    # ذخیره یادداشت از نتیجه AI
    window.save_note_from_ai("توضیح پاراگراف — صفحه 1", "پاسخ آزمایشی", "note", 1)
    qapp.processEvents()
    assert len(window.ctx.repo.list_notes(book_id)) == 2

    # ذخیره فرمول (پنجره پرسش یادداشت با monkeypatch جایگزین می‌شود)
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("یادداشت فرمول آزمایشی", True))
    window.save_formula_from_ai("L(w) = ||Xw - y||^2", "خطای مربعی", "متن زمینه", 1)
    qapp.processEvents()
    formulas = window.ctx.repo.list_formulas(book_id)
    assert len(formulas) == 1
    assert formulas[0]["user_notes"] == "یادداشت فرمول آزمایشی"
    assert formulas[0]["latex"].startswith("L(w)")

    # خروجی Markdown سازگار با Obsidian
    exports = tmp_path / "exports"
    window.ctx.settings.set("export_dir", str(exports))
    base = window.ctx.exporter.export_book(book_id)
    assert (base / "Notes").is_dir()
    assert any((base / "Notes").glob("*.md"))
    assert (base / "Vocabulary" / "Glossary.md").exists()
    assert (base / "Review" / "Review-List.md").exists()
    assert (base / "Formulas").is_dir()
    assert any((base / "Formulas").glob("*.md"))
    assert any(base.glob("*.md"))


def test_dialogs_construct_and_tts_settings(window, qapp, tmp_path):
    from app.ui.dialogs import BatchTranslationDialog, FlashcardDialog, ImportWizard, SettingsDialog

    pdf = make_english_pdf(tmp_path / "dialogs.pdf")
    window.open_book_path(str(pdf))
    qapp.processEvents()
    book_id = int(window.book["id"])
    window.ctx.repo.add_glossary_term(
        book_id, "distill", persian_equivalent="تقطیر کردن", definition="عصاره‌گیری", page_number=1
    )

    wizard = ImportWizard(window.ctx, window)
    assert wizard.windowTitle()
    wizard.reject()

    settings = SettingsDialog(window, window)
    qapp.processEvents()
    tabs = settings.findChild(QTabWidget)
    labels = [tabs.tabText(i) for i in range(tabs.count())]
    assert "تلفظ (TTS)" in labels
    assert "هوش مصنوعی" in labels
    assert settings.ttsEngineCombo.count() == 3
    assert settings.ttsVoiceCombo.count() >= 5
    assert settings.ttsInfoLabel.text()
    # ذخیره تنظیمات TTS از طریق دیالوگ
    settings.ttsEngineCombo.setCurrentIndex(settings.ttsEngineCombo.findData("sapi"))
    settings.ttsVoiceCombo.setCurrentIndex(settings.ttsVoiceCombo.findData("en-gb-m"))
    settings._save()
    qapp.processEvents()
    assert window.ctx.settings.get("tts_engine") == "sapi"
    assert window.ctx.settings.get("tts_voice_en") == "en-gb-m"
    assert window.speaker.effective_engine() in ("sapi", "none")
    window.ctx.settings.set("tts_engine", "auto")
    settings.close()

    batch = BatchTranslationDialog(window, window)
    qapp.processEvents()
    batch.reject()

    cards = FlashcardDialog(window, window)
    qapp.processEvents()
    cards.reject()


def test_translation_engine_ui_settings_and_panel(window, qapp, tmp_path):
    from app.ui.dialogs import BatchTranslationDialog, SettingsDialog

    pdf = make_english_pdf(tmp_path / "engine.pdf")
    window.open_book_path(str(pdf))
    qapp.processEvents()

    assert window.panel.translation_tab.engineLabel.text().startswith("موتور ترجمه")
    settings = SettingsDialog(window, window)
    qapp.processEvents()
    assert settings.trModeCombo.count() == 3
    assert settings.trStyleCombo.count() == 3
    assert settings.trBackendCombo.count() == 3
    assert settings.trStatusLabel.text()
    assert "Hy-MT3" in settings.trStatusLabel.text()
    settings.trModeCombo.setCurrentIndex(settings.trModeCombo.findData("hy-mt3"))
    settings.trStyleCombo.setCurrentIndex(settings.trStyleCombo.findData("technical"))
    settings.trBackendCombo.setCurrentIndex(settings.trBackendCombo.findData("ollama"))
    settings.llamaUrlEdit.setText("http://127.0.0.1:9099")
    settings._save()
    qapp.processEvents()
    assert window.ctx.settings.get("translation_engine") == "hy-mt3"
    assert window.ctx.settings.get("translation_style") == "technical"
    assert window.ctx.settings.get("translation_backend") == "ollama"
    assert window.ctx.settings.get("llama_cpp_url") == "http://127.0.0.1:9099"
    assert window.panel.translation_tab.engineLabel.text().startswith("موتور ترجمه")
    window.ctx.settings.set("translation_engine", "auto")
    window.ctx.settings.set("translation_style", "scientific")
    window.ctx.settings.set("translation_backend", "auto")
    window.ctx.settings.set("llama_cpp_url", "http://127.0.0.1:8080")
    settings.close()

    batch = BatchTranslationDialog(window, window)
    qapp.processEvents()
    assert batch.engineLabel.text().startswith("موتور ترجمه")
    batch.reject()


def test_glossary_layers_ui_add_edit_delete_and_domain(window, qapp, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    pdf = make_english_pdf(tmp_path / "layers.pdf")
    window.open_book_path(str(pdf))
    qapp.processEvents()
    book_id = int(window.book["id"])
    tab = window.panel.glossary_tab
    assert tab.layerCombo.count() == 3
    assert tab.layerCombo.currentData() == "document"
    assert tab.domainCombo.isEnabled() is False
    assert tab.bookDomainCombo.count() >= 13

    # حوزه سند
    index = tab.bookDomainCombo.findData("ai_ml")
    tab.bookDomainCombo.setCurrentIndex(index)
    qapp.processEvents()
    assert window.ctx.repo.get_book(book_id)["domain"] == "ai_ml"

    # افزودن به واژه‌نامه سند (لایه پیش‌فرض)
    tab.englishEdit.setText("Gradient descent")
    tab.persianEdit.setText("گرادیان نزولی کتاب")
    tab.definitionEdit.setPlainText("توضیح آزمایشی")
    tab.addBtn.click()
    qapp.processEvents()
    assert tab.table.rowCount() == 1
    assert window.ctx.repo.glossary_map(book_id)["Gradient descent"] == "گرادیان نزولی کتاب"
    assert window.ctx.termbase.resolve(book_id, text="Gradient descent")["Gradient descent"] == "گرادیان نزولی کتاب"

    # انتخاب و ویرایش
    tab.table.selectRow(0)
    qapp.processEvents()
    assert tab.englishEdit.text() == "Gradient descent"
    tab.persianEdit.setText("گرادیان نزولی (ویرایش‌شده)")
    tab.saveEditBtn.click()
    qapp.processEvents()
    assert window.ctx.repo.glossary_map(book_id)["Gradient descent"] == "گرادیان نزولی (ویرایش‌شده)"

    # لایه حوزه: افزودن و حذف
    tab.layerCombo.setCurrentIndex(tab.layerCombo.findData("domain"))
    qapp.processEvents()
    assert tab.domainCombo.isEnabled() is True
    tab.domainCombo.setCurrentIndex(tab.domainCombo.findData("cs"))
    qapp.processEvents()
    before = tab.table.rowCount()
    assert before >= 10  # واژه‌نامه پیش‌فرض حوزه علوم کامپیوتر
    tab.englishEdit.setText("garbage collection")
    tab.persianEdit.setText("جمع‌آوری زباله")
    tab.addBtn.click()
    qapp.processEvents()
    assert tab.table.rowCount() == before + 1
    rows = window.ctx.repo.list_domain_terms("cs", search="garbage collection")
    assert rows and rows[0]["persian_equivalent"] == "جمع‌آوری زباله"
    target_row = next(
        i for i in range(tab.table.rowCount()) if tab.table.item(i, 0).text() == "garbage collection"
    )
    tab.table.selectRow(target_row)
    qapp.processEvents()
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Yes)
    tab.deleteBtn.click()
    qapp.processEvents()
    assert window.ctx.repo.list_domain_terms("cs", search="garbage collection") == []

    # لایه عمومی: افزودن
    tab.layerCombo.setCurrentIndex(tab.layerCombo.findData("global"))
    qapp.processEvents()
    tab.domainCombo.setEnabled(False)
    assert tab.termDomainCombo.isEnabled() is True
    tab.englishEdit.setText("AI Reading Desk")
    tab.persianEdit.setText("AI Reading Desk")
    tab.addBtn.click()
    qapp.processEvents()
    assert any(
        t["english_term"] == "AI Reading Desk" for t in window.ctx.repo.list_global_terms(search="AI Reading Desk")
    )
    # بازگشت به لایه سند: اصطلاح سند دوباره نمایش داده می‌شود
    tab.layerCombo.setCurrentIndex(tab.layerCombo.findData("document"))
    qapp.processEvents()
    assert tab.table.rowCount() == 1


def test_dark_theme_and_rtl(window, qapp, tmp_path):
    assert qapp.layoutDirection() == Qt.RightToLeft
    window.ctx.settings.set("theme", "dark")
    window.apply_settings()
    qapp.processEvents()
    assert window.ctx.settings.get("theme") == "dark"
    window.ctx.settings.set("theme", "light")
    window.apply_settings()
    qapp.processEvents()
    assert qapp.layoutDirection() == Qt.RightToLeft


def test_processing_center_navigation_and_three_themes(window, qapp, tmp_path):
    from app.ui.processing import PageStatusDialog

    pdf = make_english_pdf(tmp_path / "proc.pdf")
    window.open_book_path(str(pdf))
    qapp.processEvents()
    book_id = int(window.book["id"])
    job_id = window.ctx.repo.create_processing_job(
        book_id, str(pdf), 1, 2, [1, 2], model="hy-mt3:1.8b-q4_k_m"
    )
    window.ctx.repo.set_job_page_status(job_id, 1, "completed", chunks_total=2, chunks_done=2, translation_count=2)
    window.ctx.repo.set_job_page_status(job_id, 2, "failed", chunks_total=1, chunks_failed=1, error="خطا آزمایشی")
    window.ctx.repo.update_processing_job(job_id, status="failed", error="1 قطعه ناموفق")
    window.ctx.repo.add_translation(book_id, 1, "Source text", "متن ترجمه‌شده", scope="batch", model="hy-mt3")

    # مرکز پردازش
    window.show_processing_center(job_id)
    qapp.processEvents()
    center = window.processingCenter
    assert window.stack.currentIndex() == 3
    assert center.jobsTable.rowCount() >= 1
    assert center.pagesTable.rowCount() == 2
    assert center.selected_job_id() == job_id
    assert center.jobsTable.item(0, 3).text() == "دارای خطا"
    center.pagesTable.setCurrentCell(1, 0)
    qapp.processEvents()
    assert center.selected_page() == 2
    assert "خطا آزمایشی" in center.pagesTable.item(1, 5).text()

    # باز کردن صفحه ناموفق در Reader از مرکز پردازش
    window.open_book_page(book_id, 2)
    qapp.processEvents()
    assert window.stack.currentIndex() == 1
    assert window.view.page_number == 2
    assert window.pageStatusLabel.text() == "ناموفق"

    # دیالوگ وضعیت صفحات در Reader
    dialog = PageStatusDialog(window.ctx.repo, book_id, 2, 2, window)
    assert dialog.table.rowCount() == 2
    assert dialog.table.item(0, 1).text() == "تکمیل‌شده"
    assert dialog.table.item(1, 1).text() == "ناموفق"
    dialog.close()

    # تاریخچه ترجمه
    window.show_history()
    qapp.processEvents()
    assert window.stack.currentIndex() == 4
    assert window.history.table.rowCount() == 1
    assert "متن ترجمه‌شده" in window.history.translationView.toPlainText()

    # کتابخانه من و واژه‌نامه
    window.show_library()
    qapp.processEvents()
    assert window.stack.currentIndex() == 2
    assert window.library.table.rowCount() >= 1
    window.open_glossary()
    qapp.processEvents()
    assert window.stack.currentIndex() == 1
    assert window.panel.tabs.currentIndex() == 4

    # هر سه سبک ظاهری
    for theme in ("light", "dark", "warm"):
        window.ctx.settings.set("theme", theme)
        window.apply_settings()
        qapp.processEvents()
        assert window.ctx.settings.get("theme") == theme
        assert qapp.styleSheet()
    window.toggle_theme()
    qapp.processEvents()
    assert window.ctx.settings.get("theme") == "light"
    assert qapp.layoutDirection() == Qt.RightToLeft
