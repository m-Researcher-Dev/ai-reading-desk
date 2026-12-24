"""تست‌های موتور AI (Cache، مدل، خطا، لغو)، ترجمه، ترجمه شخصی، واژه‌نامه و خروجی Markdown."""
from __future__ import annotations

import json
import threading

import pytest

from app.ai_engine.manager import AIManager, choose_model
from app.ai_engine.ollama import AIError, CancelledError
from app.ai_engine.prompts import PROMPT_VERSION, build_messages, extract_json
from app.learning.glossary import GlossaryService
from app.learning.review import VERDICT_LABELS, ReviewService, normalize_review
from app.translation.service import (
    TranslationService,
    normalize_translation,
    split_text_into_chunks,
)
from conftest import FakeAI

MODEL_4B = "hf.co/NuevaTechLLC/Qwen3-4B-abliterated-v2-GGUF:Q4_K_M"
MODEL_9B = "qwen3.5:9b-q4_K_M"
MODEL_ASR = "frozenlab/qwen3-asr:1.7b"


class FakeOllama:
    def __init__(self):
        self.models = [
            {"name": MODEL_ASR, "size": 2_520_000_000, "capabilities": ["completion", "audio"]},
            {"name": MODEL_9B, "size": 6_550_000_000, "capabilities": ["completion", "vision"]},
            {"name": MODEL_4B, "size": 2_497_000_000, "capabilities": ["completion", "tools"]},
        ]
        self.chat_calls = 0
        self.fail: str | None = None
        self.content = json.dumps(
            {"translation": "تقطیر کردن", "terms": [{"english": "distill", "persian": "تقطیر", "note": ""}], "notes": ""},
            ensure_ascii=False,
        )

    def health(self, timeout=2.0):
        return True

    def list_models(self, timeout=3.0):
        return self.models

    def chat(self, model, messages, **kwargs):
        self.chat_calls += 1
        if self.fail:
            raise AIError(self.fail)
        cancel = kwargs.get("cancel_event")
        if cancel is not None and cancel.is_set():
            raise CancelledError()
        on_token = kwargs.get("on_token")
        if on_token is not None:
            on_token(self.content)
        return {"content": self.content, "thinking": "", "model": model, "done_reason": "stop"}

    def abort(self):
        pass


def make_manager(ctx, fake: FakeOllama) -> AIManager:
    manager = AIManager(ctx.settings, ctx.repo)
    manager._ollama = fake
    manager._ollama_host = str(ctx.settings.get("ollama_host"))
    return manager


def test_choose_model():
    fake = FakeOllama()
    assert choose_model(fake.models) == MODEL_4B
    assert choose_model(fake.models, MODEL_9B) == MODEL_9B
    assert choose_model(fake.models, "not-installed") == MODEL_4B
    assert choose_model([{"name": MODEL_ASR, "size": 1}]) is None
    assert choose_model([]) is None


def test_prompts_are_task_specific_and_json_parsing():
    messages, json_mode, temperature = build_messages(
        "translate", {"text": "Hello world", "glossary": {"distill": "تقطیر"}}
    )
    assert json_mode is True and temperature <= 0.3
    assert "ترجمه" in messages[0]["content"]
    assert "distill" in messages[1]["content"]
    review_msgs, review_json, _ = build_messages(
        "review_translation", {"source_text": "A", "user_translation": "ب"}
    )
    assert review_json is True and "verdict" in review_msgs[0]["content"]
    assert messages[0]["content"] != review_msgs[0]["content"]
    assert PROMPT_VERSION

    assert extract_json('```json\n{"a": 1}\n```') == {"a": 1}
    assert extract_json('prefix text {"a": {"b": 2}} suffix') == {"a": {"b": 2}}
    assert extract_json("[1, 2, 3]") == [1, 2, 3]
    assert extract_json("not json at all") is None
    assert extract_json("") is None


def test_ai_manager_cache_model_and_token(ctx):
    fake = FakeOllama()
    manager = make_manager(ctx, fake)
    tokens: list[str] = []
    first = manager.run("translate", {"text": "Hello"}, on_token=tokens.append)
    assert first.model == MODEL_4B
    assert first.cached is False
    assert "تقطیر" in first.text
    assert tokens
    assert fake.chat_calls == 1

    second = manager.run("translate", {"text": "Hello"})
    assert second.cached is True
    assert fake.chat_calls == 1

    third = manager.run("translate", {"text": "Different text"})
    assert third.cached is False
    assert fake.chat_calls == 2

    # تغییر مدل، Cache را عوض می‌کند
    manager.run("translate", {"text": "Hello"}, model=MODEL_9B)
    assert fake.chat_calls == 3


def test_ai_manager_errors_cancel_and_cloud_gate(ctx):
    fake = FakeOllama()
    manager = make_manager(ctx, fake)
    fake.fail = "مدل پاسخ نداد"
    with pytest.raises(AIError):
        manager.run("translate", {"text": "Hello"})
    fake.fail = None
    result = manager.run("translate", {"text": "Hello"})
    assert result.text
    assert len(ctx.repo.list_books()) == 0  # خطای AI برنامه را خراب نکرد

    cancel = threading.Event()
    cancel.set()
    with pytest.raises(CancelledError):
        manager.run("translate", {"text": "Cancelled"}, cancel_event=cancel)

    ctx.settings.set("ai_provider", "cloud")
    ctx.settings.set("cloud_enabled", False)
    with pytest.raises(AIError) as exc:
        manager.run("translate", {"text": "Hello"})
    assert "خاموش" in str(exc.value)

    ctx.settings.set("cloud_enabled", True)
    with pytest.raises(AIError) as exc:
        manager.run("translate", {"text": "Hello"}, allow_cloud=False)
    assert "تأیید" in str(exc.value)


def test_normalize_translation_and_chunks():
    data = normalize_translation(
        {"translation": "ترجمه", "terms": [{"english": "distill", "persian": "تقطیر"}], "notes": "نکته"}, ""
    )
    assert data["translation"] == "ترجمه"
    assert data["terms"][0]["english"] == "distill"
    assert data["notes"] == "نکته"
    fallback = normalize_translation(None, "متن خام مدل")
    assert fallback["translation"] == "متن خام مدل"

    short = "First paragraph.\n\nSecond paragraph."
    chunks = split_text_into_chunks(short, 100)
    assert len(chunks) == 1
    long_text = " ".join(f"Sentence number {i} is here." for i in range(60))
    chunks = split_text_into_chunks(long_text, 300)
    assert len(chunks) > 1
    assert all(len(c) <= 320 for c in chunks)
    assert "".join(chunks).count("Sentence") == 60


def test_translation_service_with_fake_ai(ctx):
    response = json.dumps(
        {
            "translation": "یادگیری ماشین الگوها را استخراج می‌کند.",
            "terms": [{"english": "distill", "persian": "استخراج و فشرده‌سازی", "note": "در متون علمی"}],
            "notes": "فعل distill به معنای استخراج بخش اصلی است.",
        },
        ensure_ascii=False,
    )
    ai = FakeAI({"translate": response})
    service = TranslationService(ai, ctx.repo, ctx.settings)
    book_id = ctx.repo.upsert_book("Book", None, "/tmp/t.pdf", 10)
    ctx.repo.add_glossary_term(book_id, "Generalization", persian_equivalent="تعمیم‌پذیری")

    data = service.translate_selection(book_id, 3, "Machine learning attempts to distill patterns from data.")
    assert data["translation"].startswith("یادگیری ماشین")
    assert data["terms"][0]["english"] == "distill"
    assert data["model"] == "fake-model"
    assert data["glossary_used"] == 1
    assert ai.calls[0]["payload"]["glossary"]["Generalization"] == "تعمیم‌پذیری"

    translation_id = service.save(book_id, 3, data, scope="selection")
    saved = ctx.repo.get_translation(translation_id)
    assert saved["source_text"].startswith("Machine learning")
    assert json.loads(saved["terms_json"])[0]["persian"].startswith("استخراج")

    # پاسخ غیر JSON نباید از بین برود
    plain_ai = FakeAI({"translate": "ترجمه خام"})
    plain_service = TranslationService(plain_ai, ctx.repo, ctx.settings)
    plain = plain_service.translate_text("Some text")
    assert plain["translation"] == "ترجمه خام"

    with pytest.raises(ValueError):
        service.translate_text("   ")


def test_batch_translation_skips_saved_and_retries_failed(ctx):
    ai = FakeAI({"translate": lambda payload: json.dumps({"translation": "ترجمه: " + payload["text"][:10], "terms": [], "notes": ""}, ensure_ascii=False)})
    service = TranslationService(ai, ctx.repo, ctx.settings)
    book_id = ctx.repo.upsert_book("Book", None, "/tmp/batch.pdf", 10)
    pages = [(1, "First paragraph about machine learning.\n\nSecond paragraph about gradients.")]
    first = service.batch_translate(book_id, pages)
    assert first["failed"] == 0 and first["cancelled"] is False
    assert first["done"] == first["total"] >= 1
    saved = ctx.repo.list_translations(book_id)
    assert all(t["scope"] == "batch" for t in saved)
    calls_after_first = len(ai.calls)

    second = service.batch_translate(book_id, pages)
    assert second["skipped"] == second["total"]
    assert second["done"] == 0
    assert len(ai.calls) == calls_after_first  # هیچ درخواست جدیدی ارسال نشد

    cancel = threading.Event()
    cancel.set()
    cancelled = service.batch_translate(book_id, [(2, "New page text that is not saved.")], cancel_event=cancel)
    assert cancelled["cancelled"] is True and cancelled["processed"] == 0

    class FailingAI(FakeAI):
        def run(self, task, payload, **kwargs):
            self.calls.append({"task": task, "payload": payload, "kwargs": kwargs})
            raise AIError("اتصال قطع شد")

    failing = FailingAI({})
    failing_service = TranslationService(failing, ctx.repo, ctx.settings)
    result = failing_service.batch_translate(book_id, [(3, "Some text on page three.")])
    assert result["failed"] == result["total"] >= 1
    assert result["results"][0]["status"] == "failed"
    assert "اتصال قطع شد" in result["results"][0]["error"]


def test_review_normalization_service_and_save(ctx):
    raw = {
        "verdict": "incomplete",
        "verdict_fa": "ناقص",
        "overall_feedback": "بخش دوم حذف شده است.",
        "correct_parts": ["یادگیری ماشین"],
        "errors": [
            {
                "type": "omission",
                "source": "from data",
                "user_text": "",
                "suggested_text": "از داده‌ها",
                "explanation": "عبارت from data ترجمه نشده است.",
            },
            {
                "type": "terminology",
                "source": "generalization",
                "user_text": "عمومیت",
                "suggested_text": "تعمیم‌پذیری",
                "explanation": "معادل واژه‌نامه کتاب استفاده شود.",
            },
        ],
        "suggested_translation": "یادگیری ماشین تلاش می‌کند الگوها را از داده‌ها استخراج کند.",
        "encouragement": "خوب بود، بخش حذف‌شده را دوباره بخوانید.",
    }
    normalized = normalize_review(raw, "")
    assert normalized["verdict"] == "incomplete"
    assert normalized["errors"][0]["type_fa"] == "بخش حذف‌شده"
    assert normalized["raw"] is False

    unknown = normalize_review({"verdict": "something-else"}, "")
    assert unknown["verdict"] == "incomplete"
    assert unknown["verdict_fa"] == VERDICT_LABELS["incomplete"]
    fallback = normalize_review(None, "پاسخ خام")
    assert fallback["raw"] is True and fallback["overall_feedback"] == "پاسخ خام"
    assert set(VERDICT_LABELS) == {
        "correct",
        "correct_different_wording",
        "acceptable_unnatural",
        "incomplete",
        "wrong",
    }

    ai = FakeAI({"review_translation": json.dumps(raw, ensure_ascii=False)})
    service = ReviewService(ai, ctx.repo, ctx.settings)
    book_id = ctx.repo.upsert_book("Book", None, "/tmp/r.pdf", 10)
    result = service.review_for_book(book_id, "Machine learning attempts to distill patterns from data.", "یادگیری ماشین")
    assert result["verdict"] == "incomplete"
    assert result["model"] == "fake-model"

    user_translation_id = service.save(book_id, 4, result["source_text"], "یادگیری ماشین", result)
    row = ctx.repo.get_user_translation(user_translation_id)
    assert row["original_translation"] == "یادگیری ماشین"
    assert row["revised_translation"] == raw["suggested_translation"]
    assert row["status"] == "reviewed"
    reviews = ctx.repo.list_reviews(user_translation_id)
    assert len(reviews) == 1 and reviews[0]["verdict"] == "incomplete"

    with pytest.raises(ValueError):
        service.check("Some source", "   ")
    with pytest.raises(ValueError):
        service.check("", "ترجمه")


def test_glossary_service_ai_save_and_exports(ctx, tmp_path):
    ai = FakeAI(
        {
            "glossary": json.dumps(
                {
                    "english_term": "distill",
                    "lemma": "distill",
                    "part_of_speech": "verb",
                    "ipa": "",
                    "persian_equivalent": "استخراج و فشرده‌سازی کردن",
                    "definition": "استخراج بخش اصلی اطلاعات",
                    "example": "We distill patterns from data.",
                },
                ensure_ascii=False,
            )
        }
    )
    service = GlossaryService(ctx.repo)
    book_id = ctx.repo.upsert_book("ML Book", None, "/tmp/g.pdf", 20)
    data = service.define_with_ai(ai, book_id, "distill", "Machine learning attempts to distill patterns.")
    assert data["persian_equivalent"] == "استخراج و فشرده‌سازی کردن"
    assert data["ipa"]  # از eng_to_ipa پر شد
    assert ai.calls[0]["task"] == "glossary"

    service.add_from_dictionary(
        book_id,
        "distill",
        persian_equivalent="تقطیر؛ استخراج",
        definition="عصاره‌گیری کردن",
        context="attempts to distill patterns",
        page_number=2,
        part_of_speech="verb",
    )
    service.add_from_dictionary(book_id, "gradient", persian_equivalent="گرادیان", lemma="gradient")
    term = ctx.repo.get_glossary_term_by_word(book_id, "distill")
    assert term["ipa"]
    assert term["page_number"] == 2

    csv_path = service.export_csv(book_id, tmp_path / "glossary.csv")
    csv_text = csv_path.read_text(encoding="utf-8-sig")
    assert "English Term" in csv_text and "distill" in csv_text and "تقطیر" in csv_text
    md_path = service.export_markdown(book_id, tmp_path / "glossary.md")
    md_text = md_path.read_text(encoding="utf-8")
    assert "| distill |" in md_text and "## Definitions" in md_text


def test_obsidian_export_structure_and_content(ctx, tmp_path):
    from app.notes.exporter import ObsidianExporter

    repo = ctx.repo
    ctx.settings.set("export_dir", str(tmp_path / "exports"))
    book_id = repo.upsert_book("Mathematics for Machine Learning", "Deisenroth", "/tmp/mml.pdf", 400)
    repo.save_progress(book_id, last_page=40, zoom=1.2, scroll=0.0)
    repo.add_study_seconds(book_id, 3600)
    repo.add_note(book_id, "نکته گرادیان", "گرادیان جهت افزایش بیشترین نرخ است.", "concept", 12)
    repo.add_glossary_term(
        book_id,
        "Generalization",
        persian_equivalent="تعمیم‌پذیری",
        definition="عملکرد خوب روی داده جدید",
        page_number=5,
    )
    repo.add_glossary_term(
        book_id, "Overfitting", persian_equivalent="بیش‌برازش", learning_status="learned", page_number=6
    )
    repo.add_translation(
        book_id,
        12,
        "The gradient points in the direction of steepest ascent.",
        "گرادیان در جهت بیشترین افزایش است.",
        terms_json=json.dumps([{"english": "gradient", "persian": "گرادیان", "note": ""}], ensure_ascii=False),
        notes="نکته",
        model="m",
    )
    repo.add_summary(book_id, "خلاصه فصل یک", title="فصل ۱", page_from=1, page_to=20, model="m")
    repo.add_formula(book_id, 12, "\\nabla L(w) = 2X^T(Xw - y)", description="گرادیان خطای مربعی")

    exporter = ObsidianExporter(repo, ctx.settings)
    base = exporter.export_book(book_id)
    assert base.name == "Mathematics-for-Machine-Learning"
    for folder in ("Notes", "Vocabulary", "Translations", "Summaries", "Formulas", "Review"):
        assert (base / folder).is_dir()
    assert (base / "Mathematics-for-Machine-Learning.md").exists()
    index = (base / "Mathematics-for-Machine-Learning.md").read_text(encoding="utf-8")
    assert "Deisenroth" in index and "40" in index

    note_files = list((base / "Notes").glob("*.md"))
    assert len(note_files) == 1
    note_text = note_files[0].read_text(encoding="utf-8")
    assert "نکته گرادیان" in note_text and "page: 12" in note_text

    translation_files = list((base / "Translations").glob("*.md"))
    assert len(translation_files) == 1
    translation_text = translation_files[0].read_text(encoding="utf-8")
    assert "## English (LTR)" in translation_text
    assert "## ترجمه فارسی" in translation_text
    assert "The gradient points" in translation_text
    assert "گرادیان در جهت" in translation_text
    assert "| gradient | گرادیان |" in translation_text

    formula_files = list((base / "Formulas").glob("*.md"))
    assert len(formula_files) == 1
    formula_text = formula_files[0].read_text(encoding="utf-8")
    assert "$$" in formula_text and "\\nabla L(w)" in formula_text

    glossary_text = (base / "Vocabulary" / "Glossary.md").read_text(encoding="utf-8")
    assert "Generalization" in glossary_text and "تعمیم‌پذیری" in glossary_text
    review_text = (base / "Review" / "Review-List.md").read_text(encoding="utf-8")
    assert "Generalization" in review_text
    assert "Overfitting" not in review_text  # یادگرفته‌شده در فهرست مرور نمی‌آید
    assert len(list((base / "Summaries").glob("*.md"))) == 1
