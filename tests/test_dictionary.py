"""تست‌های دیکشنری محلی: ورود StarDict/CSV/JSON، Lemma، جست‌وجو، تاریخچه و منابع."""
from __future__ import annotations

import json
from pathlib import Path

from app.core.context import AppContext
from app.dictionary.importer import DictionaryImportError, import_dictionary
from app.dictionary.lemmatizer import lemma_candidates
from app.dictionary.service import DictionaryManager, clean_lookup_word
from conftest import make_stardict_zip

ROOT = Path(__file__).resolve().parents[1]


def test_lemmatizer_candidates():
    assert "learn" in lemma_candidates("learning")
    assert "learn" in lemma_candidates("learned")
    assert "attempt" in lemma_candidates("attempts")
    assert "machine" in lemma_candidates("machines")
    assert "study" in lemma_candidates("studies")
    assert "distill" in lemma_candidates("distilled")
    assert "distill" in lemma_candidates("distilling")
    assert clean_lookup_word("  “Distill,” ") == "Distill"
    assert clean_lookup_word("model's") == "model"


def test_import_csv_and_lookup(ctx, tmp_path):
    csv_path = tmp_path / "my-dict.csv"
    csv_path.write_text(
        "\ufeffword,definition,pos,ipa,forms,example\n"
        'distill,"تقطیر کردن؛ عصاره‌گیری کردن",verb,,"distilled|distilling","We distill knowledge."\n'
        'learn,"یاد گرفتن، آموختن",verb,,"learned|learning","We learn from data."\n'
        'attempt,"تلاش کردن؛ کوشش",verb,,,"He made an attempt."\n'
        'matrix,"ماتریس",noun,,"matrices","A matrix has rows and columns."\n',
        encoding="utf-8",
    )
    meta = import_dictionary(
        csv_path,
        ctx.dict_dir,
        name="Test CSV Dictionary",
        version="1.0",
        license="CC BY 4.0",
        source_url="https://example.org/dict",
    )
    assert meta["entry_count"] == 4
    assert meta["format"] == "csv"
    assert (ctx.dict_dir / "my-dict.meta.json").exists()
    stored = json.loads((ctx.dict_dir / "my-dict.meta.json").read_text(encoding="utf-8"))
    assert stored["license"] == "CC BY 4.0" and stored["version"] == "1.0"

    ctx.dictionary.sync_sources()
    sources = ctx.repo.list_dictionary_sources()
    assert len(sources) == 1
    assert sources[0]["name"] == "Test CSV Dictionary"
    assert sources[0]["license"] == "CC BY 4.0"
    assert sources[0]["source_url"] == "https://example.org/dict"

    result = ctx.dictionary.lookup("distill")
    assert result["found"] is True
    assert result["entries"][0]["definition"].startswith("تقطیر کردن")
    assert result["entries"][0]["pos"] == "verb"
    assert result["entries"][0]["license"] == "CC BY 4.0"

    via_form = ctx.dictionary.lookup("distilled")
    assert via_form["found"] is True
    assert via_form["lemma"] == "distill"
    assert via_form["matched_via"].startswith("form:")

    via_lemma = ctx.dictionary.lookup("attempts")
    assert via_lemma["found"] is True
    assert via_lemma["lemma"] == "attempt"
    assert via_lemma["matched_via"] == "lemma:attempt"

    assert ctx.dictionary.lookup("machines")["found"] is False
    assert ctx.dictionary.lookup("matrices")["lemma"] == "matrix"

    unknown = ctx.dictionary.lookup("xyzzyplugh")
    assert unknown["found"] is False
    assert unknown["entries"] == []
    assert unknown["sources"] == ["Test CSV Dictionary"]

    words = ctx.repo.recent_lookups()
    assert "distill" in words and "xyzzyplugh" in words


def test_import_json_formats(ctx, tmp_path):
    entries_path = tmp_path / "entries.json"
    entries_path.write_text(
        json.dumps(
            {
                "entries": [
                    {"word": "gradient", "definition": "گرادیان؛ شیب", "pos": "noun", "forms": ["gradients"]},
                    {"word": "optimize", "definition": "بهینه‌سازی کردن"},
                ]
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    import_dictionary(entries_path, ctx.dict_dir, name="JSON Entries", license="MIT")
    mapping_path = tmp_path / "mapping.json"
    mapping_path.write_text(json.dumps({"variance": "واریانس"}, ensure_ascii=False), encoding="utf-8")
    import_dictionary(mapping_path, ctx.dict_dir, name="JSON Map", license="MIT")
    ctx.dictionary.sync_sources()
    assert ctx.dictionary.lookup("gradient")["found"] is True
    assert ctx.dictionary.lookup("gradients")["lemma"] == "gradient"
    assert ctx.dictionary.lookup("variance")["found"] is True
    assert ctx.dictionary.lookup("variance")["entries"][0]["source"] == "JSON Map"


def test_import_stardict_with_syn_and_html_clean(ctx, tmp_path):
    zip_path = make_stardict_zip(tmp_path / "test-stardict.zip")
    meta = import_dictionary(
        zip_path,
        ctx.dict_dir,
        name="Test StarDict",
        version="2.4.2",
        license="GPL",
        source_url="https://example.org/stardict",
        db_name="test-stardict",
    )
    assert meta["format"] == "stardict"
    assert meta["entry_count"] == 4
    ctx.dictionary.sync_sources()
    result = ctx.dictionary.lookup("distill")
    assert result["found"] is True
    definition = result["entries"][0]["definition"]
    assert "تقطیر کردن" in definition
    assert "<div" not in definition and "<i>" not in definition

    matrices = ctx.dictionary.lookup("matrices")
    assert matrices["found"] is True
    assert matrices["lemma"] == "matrix"
    rows = [e["definition"] for e in matrices["entries"]]
    assert len(rows) == 2
    assert any("ماتریس" in row for row in rows)
    assert any("قالب" in row for row in rows)

    learned = ctx.dictionary.lookup("learned")
    assert learned["lemma"] == "learn"
    assert "یاد گرفتن" in learned["entries"][0]["definition"]


def test_disabled_source_not_used(ctx, tmp_path):
    csv_path = tmp_path / "one.csv"
    csv_path.write_text("word,definition\nalpha,آلفا\n", encoding="utf-8")
    import_dictionary(csv_path, ctx.dict_dir, name="One", license="MIT")
    ctx.dictionary.sync_sources()
    assert ctx.dictionary.lookup("alpha")["found"] is True
    source = ctx.repo.list_dictionary_sources()[0]
    ctx.repo.set_dictionary_source_enabled(source["id"], False)
    result = ctx.dictionary.lookup("alpha")
    assert result["found"] is False
    assert result["sources"] == []
    assert ctx.dictionary.available() is False


def test_no_dictionary_gives_clear_empty_result(ctx):
    assert ctx.dictionary.available() is False
    result = ctx.dictionary.lookup("distill")
    assert result["found"] is False
    assert result["entries"] == []
    assert result["sources"] == []


def test_import_rejects_bad_files(ctx, tmp_path):
    empty = tmp_path / "empty.csv"
    empty.write_text("word,definition\n", encoding="utf-8")
    try:
        import_dictionary(empty, ctx.dict_dir, name="Empty", license="MIT")
        raise AssertionError("باید خطا می‌داد")
    except DictionaryImportError:
        pass
    bad_json = tmp_path / "bad.json"
    bad_json.write_text("{not json", encoding="utf-8")
    try:
        import_dictionary(bad_json, ctx.dict_dir, name="Bad", license="MIT")
        raise AssertionError("باید خطا می‌داد")
    except DictionaryImportError:
        pass
    bad_zip = tmp_path / "notdict.zip"
    bad_zip.write_text("nothing", encoding="utf-8")
    try:
        import_dictionary(bad_zip, ctx.dict_dir, name="BadZip", license="MIT")
        raise AssertionError("باید خطا می‌داد")
    except DictionaryImportError:
        pass


def test_bundled_dictionary_lookup(tmp_path):
    bundled_dir = ROOT / "data" / "dictionaries"
    if not list(bundled_dir.glob("*.meta.json")):
        import pytest

        pytest.skip("دیکشنری همراه پروژه نصب نشده است")
    ctx = AppContext(data_dir=tmp_path / "data", export_dir=tmp_path / "exports")
    try:
        manager = DictionaryManager(ctx.repo, bundled_dir)
        assert manager.available() is True
        distill = manager.lookup("distill")
        assert distill["found"] is True
        assert "تقطیر" in distill["entries"][0]["definition"]
        learning = manager.lookup("learning")
        assert learning["found"] is True
        assert "یادگیری" in learning["entries"][0]["definition"]
        assert manager.lookup("xyzzyplugh")["found"] is False
    finally:
        ctx.close()
