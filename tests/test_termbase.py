"""تست‌های واژه‌نامه سه‌لایه (Global < Domain < Document) و اتصال آن به ترجمه."""
from __future__ import annotations

import threading

import pytest

from app.ai_engine.ollama import CancelledError
from app.core.context import AppContext
from app.learning.termbase import DOMAINS, SCOPE_LABELS, TermBase, domain_label, filter_relevant
from app.translation.engine import HY_MT3, TranslationEngine
from app.translation.service import TranslationService

MODEL = HY_MT3["ollama_model"]


class FakeEngineBackend:
    kind = "ollama"

    def __init__(self, reply="ترجمه [[0]]."):
        self.is_online = True
        self.model = MODEL
        self.reply = reply
        self.calls: list[dict] = []

    def online(self):
        return self.is_online

    def find_model(self):
        return self.model

    def chat(self, model, messages, *, options, num_ctx, timeout, cancel_event, on_token):
        self.calls.append({"model": model, "messages": messages, "options": options})
        if cancel_event is not None and cancel_event.is_set():
            raise CancelledError()
        content = self.reply(messages) if callable(self.reply) else self.reply
        return content, model

    def abort(self):
        pass

    def pull(self, model, *, on_progress=None, cancel_event=None):
        pass


def _engine(ctx, backend):
    offline = FakeEngineBackend()
    offline.is_online = False
    offline.model = None
    return TranslationEngine(ctx.settings, ollama=backend, llama=offline)


def test_migration_v2_adds_layers_and_columns(ctx):
    assert ctx.db.schema_version() >= 2
    conn = ctx.db.conn
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"domain_glossary", "global_glossary", "glossary_terms", "books"} <= tables
    term_cols = {r[1] for r in conn.execute("PRAGMA table_info(glossary_terms)")}
    book_cols = {r[1] for r in conn.execute("PRAGMA table_info(books)")}
    assert "domain" in term_cols and "domain" in book_cols
    # کتاب قدیمی و واژه‌نامه سند بدون تغییر رفتار
    book_id = ctx.repo.upsert_book("B", None, "/tmp/b.pdf", 5)
    tid = ctx.repo.add_glossary_term(book_id, "Gradient", persian_equivalent="گرادیان", domain="ai_ml")
    assert ctx.repo.get_glossary_term(tid)["domain"] == "ai_ml"
    assert ctx.repo.layered_glossary_map(book_id)["Gradient"] == "گرادیان"


def test_default_seed_layers_are_loaded_once(ctx):
    repo = ctx.repo
    assert len(repo.list_global_terms()) >= 20
    counted = {d: len(repo.list_domain_terms(d)) for d in DOMAINS if d != "general"}
    assert set(counted) == set(DOMAINS) - {"general"}
    assert all(count >= 10 for count in counted.values()), counted
    defs = {t["english_term"].lower(): t["persian_equivalent"] for t in repo.list_domain_terms("ai_ml")}
    assert defs["gradient descent"] == "گرادیان نزولی"
    assert defs["overfitting"] == "بیش‌برازش"
    assert defs["dropout"] == "حذف تصادفی"
    cs = {t["english_term"].lower(): t["persian_equivalent"] for t in repo.list_domain_terms("cs")}
    assert cs["hash table"] == "جدول هش" and cs["merge sort"] == "مرتب‌سازی ادغامی"
    glob = {t["english_term"].lower(): t["persian_equivalent"] for t in repo.list_global_terms()}
    assert glob["api"] == "API" and glob["python"] == "Python"
    # اجرای دوباره چیزی اضافه نمی‌کند
    total = len(repo.list_global_terms()) + len(repo.list_domain_terms(None))
    assert ctx.termbase.seed_defaults() == 0
    assert len(repo.list_global_terms()) + len(repo.list_domain_terms(None)) == total
    # بدون تنظیمات هم بدون خطا کار می‌کند
    assert TermBase(repo, None).seed_defaults() == 0


def test_termbase_crud_all_layers(ctx):
    tb = ctx.termbase
    repo = ctx.repo
    book_id = repo.upsert_book("Book", None, "/tmp/b.pdf", 10)

    gid = tb.add("global", "workflow", "گردش کار", definition="شرح", user_notes="یادداشت", domain="cs")
    assert repo.get_global_term(gid)["persian_equivalent"] == "گردش کار"
    assert repo.get_global_term(gid)["domain"] == "cs"
    tb.update("global", gid, persian_equivalent="جریان کار", definition="شرح دوم")
    assert repo.get_global_term(gid)["persian_equivalent"] == "جریان کار"
    assert repo.get_global_term(gid)["definition"] == "شرح دوم"
    assert any(t["id"] == gid for t in tb.list("global", search="workflow"))
    tb.delete("global", gid)
    assert repo.get_global_term(gid) is None

    did = tb.add("domain", "latency", "تأخیر", domain="technical")
    assert repo.get_domain_term(did)["domain"] == "technical"
    again = tb.add("domain", "latency", "زمان تأخیر", domain="technical")
    assert again == did  # به‌روزرسانی، نه مدخل تکراری
    assert repo.get_domain_term(did)["persian_equivalent"] == "زمان تأخیر"
    tb.update("domain", did, persian_equivalent="تأخیر شبکه")
    assert repo.get_domain_term(did)["persian_equivalent"] == "تأخیر شبکه"
    assert len(tb.list("domain", domain="technical", search="latency")) == 1
    tb.delete("domain", did)
    assert repo.get_domain_term(did) is None

    tid = tb.add("document", "Gradient", "گرادیان", book_id=book_id, definition="تعریف", domain="ai_ml")
    assert repo.get_glossary_term(tid)["domain"] == "ai_ml"
    tb.update("document", tid, persian_equivalent="گرادیان تابع")
    assert repo.get_glossary_term(tid)["persian_equivalent"] == "گرادیان تابع"
    assert len(tb.list("document", book_id=book_id, search="gradient")) == 1
    tb.delete("document", tid)
    assert repo.get_glossary_term(tid) is None

    with pytest.raises(ValueError):
        tb.add("document", "x", "ایکس", book_id=None)
    with pytest.raises(ValueError):
        tb.add("domain", "x", "ایکس", domain="unknown")
    with pytest.raises(ValueError):
        tb.add("global", "   ", "ایکس")
    with pytest.raises(ValueError):
        tb.add("bad-scope", "x", "ایکس")
    with pytest.raises(ValueError):
        tb.update("bad-scope", 1)
    with pytest.raises(ValueError):
        tb.delete("bad-scope", 1)


def test_priority_document_over_domain_over_global_and_case(ctx):
    tb = ctx.termbase
    repo = ctx.repo
    book_id = repo.upsert_book("ML", None, "/tmp/ml.pdf", 10)
    tb.set_document_domain(book_id, "ai_ml")
    assert tb.document_domain(book_id) == "ai_ml"
    text = "Gradient descent reduces the loss function with dropout."

    base = tb.resolve(book_id, text=text)
    assert base["gradient descent"] == "گرادیان نزولی"  # Domain
    assert base["loss function"] == "تابع هزینه"
    assert base["dropout"] == "حذف تصادفی"

    # سند بر حوزه اولویت دارد، حتی با حروف بزرگ/کوچک متفاوت
    repo.add_glossary_term(book_id, "Gradient Descent", persian_equivalent="گرادیان نزولی (کتاب)")
    resolved = tb.resolve(book_id, text=text)
    assert resolved["Gradient Descent"] == "گرادیان نزولی (کتاب)"
    assert not any(k.lower() == "gradient descent" and k != "Gradient Descent" for k in resolved)
    layers = tb.resolve_layers(book_id, text=text)
    assert layers["Gradient Descent"] == "document"
    assert layers["dropout"] == "domain"

    # حوزه بر عمومی اولویت دارد
    repo.add_global_term("function", persian_equivalent="فانکشن")
    repo.add_domain_term("ai_ml", "function", persian_equivalent="تابع ریاضی")
    resolved = tb.resolve(book_id, text="The function is smooth.")
    assert resolved["function"] == "تابع ریاضی"
    assert tb.resolve_layers(book_id, text="The function is smooth.")["function"] == "domain"

    # حذف سند → برگشت به حوزه؛ حذف حوزه → برگشت به عمومی
    doc_term = repo.get_glossary_term_by_word(book_id, "Gradient Descent")
    tb.delete("document", int(doc_term["id"]))
    assert tb.resolve(book_id, text=text)["gradient descent"] == "گرادیان نزولی"
    domain_rows = repo.list_domain_terms("ai_ml", search="gradient descent")
    tb.delete("domain", int(domain_rows[0]["id"]))
    # حالا فقط "gradient" از حوزه می‌ماند و "gradient descent" دیگر مدخل نیست
    resolved = tb.resolve(book_id, text=text)
    assert "gradient descent" not in resolved
    assert resolved["gradient"] == "گرادیان"


def test_multimeaning_terms_follow_document_domain(ctx):
    tb = ctx.termbase
    repo = ctx.repo
    repo.add_domain_term("math", "rank", persian_equivalent="رتبه ماتریس")
    repo.add_domain_term("cs", "rank", persian_equivalent="رتبه صفحه")
    repo.add_domain_term("math", "root", persian_equivalent="ریشه معادله")
    repo.add_domain_term("cs", "root", persian_equivalent="ریشه درخت")
    book = repo.upsert_book("Doc", None, "/tmp/doc.pdf", 5)

    tb.set_document_domain(book, "cs")
    assert tb.resolve(book, text="The rank of the page.")["rank"] == "رتبه صفحه"
    assert tb.resolve(book, text="The root node of the tree.")["root"] == "ریشه درخت"
    tb.set_document_domain(book, "math")
    assert tb.resolve(book, text="The rank of the matrix.")["rank"] == "رتبه ماتریس"
    assert tb.resolve(book, text="The root of the equation.")["root"] == "ریشه معادله"
    # بدون حوزه سند، لایه حوزه اعمال نمی‌شود
    tb.set_document_domain(book, None)
    assert "rank" not in tb.resolve(book, text="The rank of the page.")
    # انتخاب حوزه صریح مقدم بر حوزه سند است
    tb.set_document_domain(book, "math")
    assert tb.resolve(book, text="The rank of the page.", domain="cs")["rank"] == "رتبه صفحه"
    # general به‌عنوان «بدون حوزه» ذخیره می‌شود
    tb.set_document_domain(book, "general")
    assert tb.document_domain(book) is None


def test_relevant_filter_limits_and_compound_terms_first(ctx):
    glossary = {
        "gradient": "گرادیان",
        "gradient descent": "گرادیان نزولی",
        "matrix": "ماتریس",
        "empty": "",
    }
    picked = filter_relevant(glossary, "Gradient descent uses the gradient.")
    assert list(picked) == ["gradient descent"]  # «gradient» داخل اصطلاح بلندتر است و تکرار نمی‌شود
    separate = filter_relevant({"gradient": "گرادیان", "matrix": "ماتریس"}, "Gradient of the matrix")
    assert list(separate) == ["gradient", "matrix"]
    assert filter_relevant(glossary, "Nothing here.") == {}
    assert filter_relevant({}, "x") == {}
    many = {f"term{i}": f"معنی{i}" for i in range(60)}
    assert len(filter_relevant(many, " ".join(many), limit=5)) == 5
    # مرز واژه: «symptom» با «asymptomatic» جور نمی‌شود
    assert filter_relevant({"symptom": "نشانه"}, "Hypertension is usually asymptomatic.") == {}
    assert filter_relevant({"symptom": "نشانه"}, "This symptom is common.") == {"symptom": "نشانه"}
    assert filter_relevant({"rank": "رتبه"}, "The ranking is high.") == {}
    # واژه‌نامه فقط اصطلاحات متن فعلی را به سرویس می‌دهد
    tb = ctx.termbase
    book = ctx.repo.upsert_book("ML", None, "/tmp/ml2.pdf", 5)
    tb.set_document_domain(book, "ai_ml")
    resolved = tb.resolve(book, text="Dropout and overfitting in neural networks.")
    assert set(resolved) == {"dropout", "overfitting", "neural network"}
    assert "network" not in resolved  # فقط اصطلاح کامل «neural network»


def test_service_sends_layered_glossary_to_engine_and_saves_terms(ctx):
    backend = FakeEngineBackend(
        reply="شیب‌نزول (سند) [[0]] نزولی، تابع هزینه را کم می‌کند و از بیش‌برازش جلوگیری می‌کند."
    )
    engine = _engine(ctx, backend)
    service = TranslationService(ctx.ai, ctx.repo, ctx.settings, engine=engine)
    book = ctx.repo.upsert_book("ML", None, "/tmp/svc.pdf", 10)
    ctx.termbase.set_document_domain(book, "ai_ml")
    ctx.repo.add_glossary_term(book, "Gradient descent", persian_equivalent="شیب‌نزول (سند)")

    data = service.translate_selection(
        book, 1, "Gradient descent $\\alpha$ reduces the loss function and prevents overfitting."
    )
    assert data["engine"] == "hy-mt3"
    assert data["translation"] == "شیب‌نزول (سند) $\\alpha$ نزولی، تابع هزینه را کم می‌کند و از بیش‌برازش جلوگیری می‌کند."
    assert data["glossary_used"] == 3
    terms = {t["english"]: t["persian"] for t in data["terms"]}
    assert terms == {
        "Gradient descent": "شیب‌نزول (سند)",
        "loss function": "تابع هزینه",
        "overfitting": "بیش‌برازش",
    }
    call = backend.calls[0]
    assert call["model"] == MODEL
    assert call["options"] == HY_MT3["options"]
    user = call["messages"][0]["content"]
    assert len(call["messages"]) == 1 and call["messages"][0]["role"] == "user"
    # قالب رسمی Terminology + Style؛ مدل نباید دستورها را ترجمه کند
    assert user.startswith("Reference the following translations:\n")
    assert "Gradient descent translates to شیب‌نزول (سند)" in user
    assert "loss function translates to تابع هزینه" in user
    assert "overfitting translates to بیش‌برازش" in user
    assert "translation style must strictly conform to" in user
    # اصطلاحات نامرتبط (مثل matrix یا API) فرستاده نمی‌شوند
    for unrelated in ("matrix", "API", "Python", "hash table"):
        assert f"{unrelated} translates to" not in user

    # پردازش دسته‌ای: همان واژه‌نامه در همه قطعات و ثبات ترجمه
    pages = [(2, "Gradient descent works well."), (3, "Gradient descent converges.")]
    summary = service.batch_translate(book, pages)
    assert summary["failed"] == 0 and summary["done"] == 2
    prompts = [c["messages"][0]["content"] for c in backend.calls[1:]]
    assert len(prompts) == 2
    assert all("Gradient descent translates to شیب‌نزول (سند)" in p for p in prompts)
    saved = ctx.repo.list_translations(book)
    assert len(saved) == 2  # دو قطعه دسته‌ای ذخیره شدند
    for row in saved:
        assert "gradient descent" not in row["translation"].lower()
        assert "شیب‌نزول (سند)" in row["translation"]
        assert row["model"] == MODEL


def test_protected_code_and_paths_do_not_inject_glossary_terms(ctx):
    backend = FakeEngineBackend(reply="بررسی کنید [[0]] را.")
    engine = _engine(ctx, backend)
    service = TranslationService(ctx.ai, ctx.repo, ctx.settings, engine=engine)
    book = ctx.repo.upsert_book("Tech", None, "/tmp/tech.pdf", 10)
    ctx.termbase.set_document_domain(book, "technical")
    service.translate_selection(
        book, 1, "Check the log file at `data/logs/reading_desk.log` before you retry the request."
    )
    user = backend.calls[0]["messages"][0]["content"]
    assert "log file translates to فایل لاگ" in user
    assert "request translates to درخواست" in user
    # «data» فقط داخل کد بود و نباید به واژه‌نامه بیاید
    assert "data translates to" not in user


def test_domain_label_and_scope_metadata():
    assert domain_label("ai_ml") == "هوش مصنوعی و یادگیری ماشین"
    assert domain_label(None) == "—"
    assert domain_label("unknown-domain") == "unknown-domain"
    assert set(SCOPE_LABELS) == {"document", "domain", "global"}
    assert len(DOMAINS) >= 13


def test_existing_app_context_seeds_terms_on_new_database(tmp_path):
    context = AppContext(data_dir=tmp_path / "data2", export_dir=tmp_path / "exports2")
    try:
        assert len(context.repo.list_global_terms()) >= 20
        assert len(context.repo.list_domain_terms("ai_ml")) >= 10
        assert context.settings.get("glossary_layers_seeded") == "1"
    finally:
        context.close()
