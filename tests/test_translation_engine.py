"""تست‌های موتور ترجمه Hy-MT3: محافظت محتوا، پرامپت، وضعیت‌ها، سرویس و پردازش دسته‌ای."""
from __future__ import annotations

import json
import threading

import pytest

from app.ai_engine.ollama import AIError, CancelledError
from app.translation.engine import (
    HY_MT3,
    EngineUnavailableError,
    STYLE_LABELS,
    TranslationEngine,
    build_translation_prompt,
    is_hy_model,
    llama_serve_command,
    relevant_glossary,
)
from app.translation.protect import protect_text, restore_text
from app.translation.service import TranslationService
from conftest import FakeAI

MODEL = HY_MT3["ollama_model"]
GGUF_MODEL = HY_MT3["gguf_file"]


class FakeBackend:
    """جایگزین Ollama یا llama.cpp برای تست موتور."""

    def __init__(self, kind="ollama", online=True, model=MODEL, reply="ترجمه آزمایشی.", fail=None):
        self.kind = kind
        self.is_online = online
        self.model = model
        self.reply = reply
        self.fail = fail
        self.calls: list[dict] = []
        self.pulled: list[str] = []
        self.aborted = False

    def online(self):
        return self.is_online

    def find_model(self):
        return self.model

    def chat(self, model, messages, *, options, num_ctx, timeout, cancel_event, on_token):
        self.calls.append(
            {"model": model, "messages": messages, "options": options, "num_ctx": num_ctx, "timeout": timeout}
        )
        if cancel_event is not None and cancel_event.is_set():
            raise CancelledError()
        if self.fail:
            raise AIError(self.fail)
        content = self.reply(messages) if callable(self.reply) else self.reply
        if on_token is not None:
            on_token(content)
        return content, model

    def abort(self):
        self.aborted = True

    def pull(self, model, *, on_progress=None, cancel_event=None):
        self.pulled.append(model)
        if on_progress is not None:
            on_progress({"status": "pulling manifest"})
            on_progress({"status": "downloading", "completed": 50, "total": 100})
            on_progress({"status": "success"})


def make_engine(ctx, ollama=None, llama=None):
    off = FakeBackend(online=False, model=None)
    return TranslationEngine(
        ctx.settings,
        ollama=ollama if ollama is not None else off,
        llama=llama if llama is not None else off,
    )


def test_hy_mt3_catalog_and_model_names():
    assert HY_MT3["repo"] == "tencent/Hy-MT3-1.8B-GGUF"
    assert HY_MT3["quant"] == "Q4_K_M"
    assert HY_MT3["gguf_file"] == "Hy-MT3-1.8B-Q4_K_M.gguf"
    assert MODEL == "hf.co/tencent/Hy-MT3-1.8B-GGUF:Q4_K_M"
    assert HY_MT3["license"] == "Apache-2.0"
    assert HY_MT3["size_bytes"] == 1348432160
    assert HY_MT3["options"] == {
        "temperature": 0.7,
        "top_p": 0.6,
        "top_k": 20,
        "repeat_penalty": 1.05,
        "num_predict": 4096,
    }
    assert "ollama pull" in HY_MT3["pull_command"]
    assert is_hy_model(MODEL) is True
    assert is_hy_model("tencent/Hy-MT3-1.8B-GGUF:Q4_K_M") is True
    assert is_hy_model(GGUF_MODEL) is True
    assert is_hy_model("qwen3.5:9b-q4_K_M") is False
    assert is_hy_model("hf.co/NuevaTechLLC/Qwen3-4B-abliterated-v2-GGUF:Q4_K_M") is False
    assert is_hy_model("tencent/Hy-MT3-7B-GGUF:Q4_K_M") is False
    assert "llama serve" in llama_serve_command()


def test_protect_and_restore_scientific_content():
    text = (
        "The loss $L(w)=\\frac{1}{2}\\|Xw-y\\|^2$ is minimized (see Figure 3 and [12]).\n"
        "$$\\nabla L(w) = X^T (Xw - y)$$\n"
        "Call `fit()` as at https://example.com/a_b and keep \\alpha."
    )
    protected, spans = protect_text(text)
    for raw in ("$L(w)", "Figure 3", "[12]", "$$", "`fit()`", "https://example.com/a_b", "\\alpha"):
        assert raw not in protected, raw
    assert "[[0]]" in protected and "[[" in protected
    assert "The loss" in protected and "is minimized" in protected

    reply = "افت تابع [[0]] کمینه می‌شود (شکل [[3]] و [[4]])."
    restored, missing = restore_text(reply, spans)
    assert "$L(w)=\\frac{1}{2}\\|Xw-y\\|^2$" in restored
    assert "Figure 3" in restored and "[12]" in restored
    assert "$$" in restored and "`fit()`" in restored and "https://example.com/a_b" in restored
    assert "\\alpha" in restored
    assert len(missing) == len(spans) - 3
    assert restored.startswith("افت تابع $L(w)")

    exact, none_missing = restore_text(protected, spans)
    assert exact == text and none_missing == []
    # جای‌نگهدار با فاصله اضافه هم پذیرفته می‌شود
    tolerant, _ = restore_text("مقدار [[ 0 ]] است", ["$x$"])
    assert tolerant == "مقدار $x$ است"
    assert restore_text("بدون جای‌نگهدار", [])[0] == "بدون جای‌نگهدار"


def test_prompt_styles_glossary_context_and_relevance():
    messages = build_translation_prompt(
        "Gradient [[0]] text",
        target_lang="Persian",
        style="scientific",
        glossary={"gradient": "گرادیان"},
        context="A long context sentence.",
    )
    # مدل Hy-MT3 system prompt ندارد؛ فقط یک پیام user با قالب رسمی
    assert len(messages) == 1 and messages[0]["role"] == "user"
    user = messages[0]["content"]
    assert user.startswith("Reference the following translations:\ngradient translates to گرادیان")
    assert "academic style" in user
    assert "[Background Information]\nA long context sentence." in user
    assert "Please translate the following text into Persian" in user
    assert "the provided background information" in user
    assert "translation style must strictly conform to" in user
    assert "[[0]]" in user and user.endswith("Gradient [[0]] text")

    general = build_translation_prompt("Plain text", style="general")[0]["content"]
    assert general.startswith("Translate the following text into Persian. Note that you should only output")
    assert "translation style must strictly conform" not in general
    assert general.endswith("\n\nPlain text")

    technical = build_translation_prompt("x", style="technical")[0]["content"]
    assert "translation style must strictly conform to" in technical and "concise technical style" in technical
    scientific = build_translation_prompt("x", style="scientific")[0]["content"]
    assert "formal academic style" in scientific and scientific != technical
    # سبک ناشناخته به علمی برمی‌گردد
    assert "formal academic style" in build_translation_prompt("x", style="unknown")[0]["content"]
    assert set(STYLE_LABELS) == {"scientific", "technical", "general"}

    glossary = {"Gradient": "گرادیان", "Matrix": "ماتریس", "Loss": "زیان"}
    picked = relevant_glossary(glossary, "The gradient of the loss is small.")
    assert picked == {"Gradient": "گرادیان", "Loss": "زیان"}
    assert relevant_glossary(None, "text") == {}
    assert relevant_glossary({"Empty": ""}, "empty") == {}
    many = {f"term{i}": f"معنی{i}" for i in range(60)}
    assert len(relevant_glossary(many, " ".join(many), limit=10)) == 10


def test_engine_status_states_without_download(ctx):
    # Ollama نصب دارد و مدل موجود است
    ollama = FakeBackend(online=True, model=MODEL)
    engine = make_engine(ctx, ollama=ollama)
    status = engine.status()
    assert status["state"] == "ready" and status["installed"] is True
    assert status["backend"] == "ollama" and status["ollama_model"] == MODEL
    assert status["license"] == "Apache-2.0" and status["size_gb"] == 1.26
    assert "Hy-MT3" in engine.describe()
    assert ollama.pulled == []  # هیچ دانلود خودکاری انجام نشد

    # Ollama روشن است ولی مدل نصب نیست
    engine = make_engine(ctx, ollama=FakeBackend(online=True, model=None))
    status = engine.status()
    assert status["state"] == "not_installed" and status["installed"] is False
    assert status["download_command"] in status["message"] or "تنظیمات" in status["message"]
    assert "نصب نشده" in engine.describe()
    ctx.settings.set("translation_engine", "hy-mt3")
    assert "نصب نشده" in engine.describe()
    ctx.settings.set("translation_engine", "auto")

    # هر دو سرویس خاموش
    engine = make_engine(ctx)
    status = engine.status()
    assert status["state"] == "offline" and status["ollama_online"] is False and status["llama_online"] is False
    assert "آفلاین" in engine.describe()

    # Ollama خاموش ولی llama.cpp با مدل Hy-MT3 روشن
    llama = FakeBackend(kind="llama_cpp", online=True, model=GGUF_MODEL)
    engine = make_engine(ctx, llama=llama)
    status = engine.status()
    assert status["state"] == "ready" and status["backend"] == "llama_cpp" and status["model"] == GGUF_MODEL
    assert "llama.cpp" in engine.describe()

    # محدود کردن موتور اجرا به Ollama، در حالی که فقط llama.cpp در دسترس است
    ctx.settings.set("translation_backend", "ollama")
    engine = make_engine(ctx, llama=FakeBackend(kind="llama_cpp", online=True, model=GGUF_MODEL))
    assert engine.status()["installed"] is False
    ctx.settings.set("translation_backend", "auto")


def test_engine_translate_options_protection_and_errors(ctx):
    ollama = FakeBackend(online=True, model=MODEL, reply="کمینه‌سازی [[0]] با گرادیان [[1]].")
    engine = make_engine(ctx, ollama=ollama)
    result = engine.translate(
        "Minimize $L(w)$ with gradient descent in Figure 3.",
        glossary={"gradient": "گرادیان", "matrix": "ماتریس"},
        context="Optimization chapter.",
    )
    assert result["translation"] == "کمینه‌سازی $L(w)$ با گرادیان Figure 3."
    assert result["engine"] == "hy-mt3" and result["backend"] == "ollama"
    assert result["model"] == MODEL
    assert result["target_lang"] == "Persian" and result["style"] == "scientific"
    assert result["protected_count"] == 2 and result["missing_protected"] == []
    assert result["glossary"] == {"gradient": "گرادیان"}

    call = ollama.calls[0]
    assert call["model"] == MODEL
    assert call["options"] == HY_MT3["options"]
    assert call["num_ctx"] == HY_MT3["num_ctx"]
    assert len(call["messages"]) == 1 and call["messages"][0]["role"] == "user"
    user = call["messages"][0]["content"]
    assert "Minimize [[0]] with gradient descent in [[1]]." in user
    assert "gradient translates to گرادیان" in user and "matrix translates to" not in user
    assert "Optimization chapter." in user
    assert engine.status()["state"] == "ready"

    # خطای مدل: وضعیت failed و خطا به بالا منتقل می‌شود
    failing = FakeBackend(online=True, model=MODEL, fail="مدل پاسخ نداد")
    engine = make_engine(ctx, ollama=failing)
    with pytest.raises(AIError):
        engine.translate("Hello world")
    status = engine.status()
    assert status["state"] == "failed" and "مدل پاسخ نداد" in status["message"]
    assert status["last_error"] == "مدل پاسخ نداد"

    # لغو درخواست: وضعیت paused
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(CancelledError):
        engine.translate("Hello world", cancel_event=cancel)
    assert engine.status()["state"] == "paused"
    engine.abort()
    assert engine.status()["state"] == "paused"

    # متن خالی
    with pytest.raises(ValueError):
        engine.translate("   ")

    # مدل نصب نیست و حالت سخت‌گیرانه
    ctx.settings.set("translation_engine", "hy-mt3")
    strict = make_engine(ctx, ollama=FakeBackend(online=True, model=None))
    with pytest.raises(EngineUnavailableError) as exc:
        strict.translate("Hello world")
    assert "نصب نشده" in str(exc.value) or "تنظیمات" in str(exc.value)
    ctx.settings.set("translation_engine", "auto")


def test_engine_pull_only_on_explicit_call(ctx):
    ollama = FakeBackend(online=True, model=None)
    engine = make_engine(ctx, ollama=ollama)
    assert ollama.pulled == []
    events: list[dict] = []
    engine.pull(on_progress=events.append)
    assert ollama.pulled == [MODEL]
    assert any(e.get("status") == "success" for e in events)
    assert any(e.get("total") == 100 for e in events)

    offline = make_engine(ctx)
    with pytest.raises(AIError):
        offline.pull()


def test_install_falls_back_to_direct_download_and_import(ctx, monkeypatch):
    from pathlib import Path

    from app.translation import engine as engine_mod

    ollama = FakeBackend(online=True, model=None)

    def blocked_pull(model, *, on_progress=None, cancel_event=None):
        raise AIError("redirect target not allowed")

    ollama.pull = blocked_pull
    calls: dict = {}
    monkeypatch.setattr(
        engine_mod, "_download_gguf_direct", lambda **kwargs: calls.setdefault("download", Path("x.gguf"))
    )
    monkeypatch.setattr(
        engine_mod,
        "_import_gguf_with_ollama",
        lambda host, path, on_progress=None: calls.setdefault("import", (host, path)),
    )
    engine_mod.install_hy_mt3("http://127.0.0.1:11434", backend=ollama)
    assert calls["download"] == Path("x.gguf")
    assert calls["import"] == ("http://127.0.0.1:11434", Path("x.gguf"))
    # اگر Ollama خاموش باشد، هیچ دانلودی انجام نمی‌شود
    calls.clear()
    offline = FakeBackend(online=False, model=None)
    with pytest.raises(AIError):
        engine_mod.install_hy_mt3("http://127.0.0.1:11434", backend=offline)
    assert calls == {}


def test_service_uses_engine_cache_glossary_and_fallback(ctx):
    reply = "کمینه‌سازی [[0]] با گرادیان."
    ollama = FakeBackend(online=True, model=MODEL, reply=reply)
    engine = make_engine(ctx, ollama=ollama)
    service = TranslationService(ctx.ai, ctx.repo, ctx.settings, engine=engine)
    book_id = ctx.repo.upsert_book("ML Book", None, "/tmp/ml.pdf", 10)
    ctx.repo.add_glossary_term(book_id, "Gradient", persian_equivalent="گرادیان")
    ctx.repo.add_glossary_term(book_id, "Matrix", persian_equivalent="ماتریس")

    first = service.translate_selection(book_id, 2, "The gradient of the loss $L(w)$ is small.")
    assert first["engine"] == "hy-mt3"
    assert first["translation"] == "کمینه‌سازی $L(w)$ با گرادیان."
    assert first["model"] == MODEL and first["cached"] is False
    assert first["terms"] == [{"english": "Gradient", "persian": "گرادیان", "note": "واژه‌نامه"}]
    assert first["notes"] == ""
    assert first["glossary_used"] == 1
    assert first["book_id"] == book_id and first["page_number"] == 2
    assert len(ollama.calls) == 1
    user = ollama.calls[0]["messages"][0]["content"]
    assert "Gradient translates to گرادیان" in user and "Matrix translates to" not in user
    assert service.engine_status()["state"] == "ready"

    # درخواست دوم از Cache پاسخ داده می‌شود و به مدل نمی‌رسد
    second = service.translate_selection(book_id, 2, "The gradient of the loss $L(w)$ is small.")
    assert second["cached"] is True
    assert second["translation"] == first["translation"]
    assert len(ollama.calls) == 1

    tid = service.save(book_id, 2, first, scope="selection")
    saved = ctx.repo.get_translation(tid)
    assert saved["translation"] == first["translation"] and saved["model"] == MODEL

    # تغییر سبک ترجمه، Cache را عوض می‌کند
    ctx.settings.set("translation_style", "general")
    third = service.translate_text("The gradient of the loss $L(w)$ is small.", glossary={})
    assert third["cached"] is False and len(ollama.calls) == 2
    assert third["style"] == "general"
    ctx.settings.set("translation_style", "scientific")

    # حالت سخت‌گیرانه: بدون مدل، خطای واضح
    ctx.settings.set("translation_engine", "hy-mt3")
    strict_service = TranslationService(
        ctx.ai, ctx.repo, ctx.settings, engine=make_engine(ctx, ollama=FakeBackend(online=True, model=None))
    )
    with pytest.raises(AIError) as exc:
        strict_service.translate_text("Hello world")
    assert "Hy-MT3" in str(exc.value) or "نصب" in str(exc.value)

    # حالت خودکار بدون Hy-MT3: استفاده از مدل عمومی Ollama (اینجا FakeAI)
    ctx.settings.set("translation_engine", "auto")
    fake_ai = FakeAI(
        {
            "translate": json.dumps(
                {"translation": "ترجمه مدل عمومی", "terms": [], "notes": ""}, ensure_ascii=False
            )
        }
    )
    fallback_service = TranslationService(
        fake_ai, ctx.repo, ctx.settings, engine=make_engine(ctx, ollama=FakeBackend(online=True, model=None))
    )
    fallback = fallback_service.translate_text("Hello world")
    assert fallback["engine"] == "general" and fallback["translation"] == "ترجمه مدل عمومی"
    assert fallback["model"] == "fake-model"

    # حالت general: حتی با نصب بودن Hy-MT3 از موتور استفاده نمی‌شود
    ctx.settings.set("translation_engine", "general")
    general_service = TranslationService(fake_ai, ctx.repo, ctx.settings, engine=engine)
    calls_before = len(ollama.calls)
    out = general_service.translate_text("Hi there")
    assert out["engine"] == "general" and len(ollama.calls) == calls_before
    ctx.settings.set("translation_engine", "auto")


def test_evaluation_corpus_is_complete():
    from pathlib import Path

    corpus = Path(__file__).parent / "data" / "translation_samples.json"
    data = json.loads(corpus.read_text(encoding="utf-8"))
    samples = data["samples"]
    assert "Generated Test Data" in data["note"]
    assert len(samples) >= 30
    domains = {s["domain"] for s in samples}
    assert len(domains) >= 12
    assert all(s["text"].strip() for s in samples)
    assert any("$" in s["text"] for s in samples)
    ids = [s["id"] for s in samples]
    assert len(ids) == len(set(ids))


def test_batch_translate_with_engine_resume_and_cancel(ctx):
    counter = {"n": 0}

    def reply(messages):
        counter["n"] += 1
        return f"ترجمه قطعه {counter['n']} با حفظ [[0]]."

    ollama = FakeBackend(online=True, model=MODEL, reply=reply)
    engine = make_engine(ctx, ollama=ollama)
    service = TranslationService(ctx.ai, ctx.repo, ctx.settings, engine=engine)
    book_id = ctx.repo.upsert_book("Batch Book", None, "/tmp/batch.pdf", 10)
    pages = [
        (1, "First paragraph about gradient $\\alpha$ descent."),
        (2, "Second paragraph about matrix norms."),
    ]

    first = service.batch_translate(book_id, pages)
    assert first["failed"] == 0 and first["cancelled"] is False
    assert first["done"] == first["total"] >= 2
    assert all(item["status"] == "done" for item in first["results"])
    saved = ctx.repo.list_translations(book_id)
    assert len(saved) == first["done"]
    assert all(row["model"] == MODEL and row["scope"] == "batch" for row in saved)
    assert any("$\\alpha$" in row["translation"] for row in saved)
    calls_after_first = len(ollama.calls)

    second = service.batch_translate(book_id, pages)
    assert second["skipped"] == second["total"] and second["done"] == 0
    assert len(ollama.calls) == calls_after_first

    cancel = threading.Event()
    cancel.set()
    cancelled = service.batch_translate(book_id, [(2, "New page text.")], cancel_event=cancel)
    assert cancelled["cancelled"] is True and cancelled["processed"] == 0
    assert len(ollama.calls) == calls_after_first
