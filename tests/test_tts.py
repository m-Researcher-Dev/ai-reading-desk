"""تست‌های تلفظ: Pokka Mini (در صورت نصب بودن مدل) و SAPI پشتیبان."""
from __future__ import annotations

import sys
import time
from pathlib import Path

import pytest

from app.core.context import AppContext
from app.dictionary import tts
from conftest import FakeAI  # noqa: F401  (برای سازگاری import)

ROOT = Path(__file__).resolve().parents[1]
MODEL_DIR = ROOT / "data" / "tts" / "pokka-mini"


def test_language_detection_and_voice_mapping():
    assert tts.detect_language("distill") == "en"
    assert tts.detect_language("Machine learning attempts to distill patterns from data.") == "en"
    assert tts.detect_language("یادگیری ماشین") == "fa"
    assert tts.detect_language("یادگیری machine learning") == "fa"
    assert tts.variety_for_voice("en-us-f") == "en-US"
    assert tts.variety_for_voice("en-gb-m") == "en-GB"
    assert tts.variety_for_voice("en-au-m") == "en-AU"
    assert tts.variety_for_voice("fa") is None


def test_pokka_status_and_no_auto_download(tmp_path, monkeypatch):
    if not tts.pokka_package_installed():
        pytest.skip("بسته pokka-tts نصب نیست")
    ctx = AppContext(data_dir=tmp_path / "data", export_dir=tmp_path / "exports")
    try:
        empty_model_dir = tmp_path / "missing-model"
        status = tts.pokka_status(empty_model_dir)
        assert status["package_installed"] is True
        assert status["model_installed"] is False
        assert status["size_mb"] == 0.0

        speaker = tts.Speaker(ctx.settings, model_dir=empty_model_dir, enable_sapi=False)
        ctx.settings.set("tts_engine", "pokka")
        assert speaker.effective_engine() == "pokka-missing"
        assert speaker.pokka_ready() is False

        called = {"snapshot": False}

        def guard(*args, **kwargs):  # نباید بدون درخواست کاربر اجرا شود
            called["snapshot"] = True
            raise AssertionError("snapshot_download نباید خودکار اجرا شود")

        import huggingface_hub

        monkeypatch.setattr(huggingface_hub, "snapshot_download", guard)
        with pytest.raises(tts.SpeechError):
            speaker.synthesize("distill")
        assert called["snapshot"] is False

        errors: list[str] = []
        speaker.error.connect(errors.append)
        speaker.speak("distill")
        assert errors and "Pokka Mini" in errors[0]

        # موتور خودکار بدون مدل و بدون SAPI نباید کاری انجام دهد
        ctx.settings.set("tts_engine", "auto")
        assert speaker.effective_engine() == "none"
    finally:
        ctx.close()


def test_speaker_rejects_empty_text(tmp_path):
    ctx = AppContext(data_dir=tmp_path / "data", export_dir=tmp_path / "exports")
    try:
        speaker = tts.Speaker(ctx.settings, model_dir=tmp_path / "missing", enable_sapi=False)
        errors: list[str] = []
        speaker.error.connect(errors.append)
        speaker.speak("   ")
        assert errors and "متنی" in errors[0]
        with pytest.raises(tts.SpeechError):
            speaker.synthesize("  ")
    finally:
        ctx.close()


def test_cache_path_is_stable(tmp_path):
    ctx = AppContext(data_dir=tmp_path / "data", export_dir=tmp_path / "exports")
    try:
        speaker = tts.Speaker(ctx.settings, model_dir=tmp_path / "m", enable_sapi=False)
        a = speaker.cache_path("distill", "en", "en-us-f")
        b = speaker.cache_path("distill", "en", "en-us-f")
        c = speaker.cache_path("distill", "en", "en-gb-m")
        d = speaker.cache_path("distill", "fa", "fa")
        assert a == b and a.suffix == ".wav"
        assert a != c and a != d
    finally:
        ctx.close()


@pytest.mark.skipif(not tts.pokka_bundle_dir(MODEL_DIR), reason="مدل Pokka Mini نصب نیست")
def test_real_pokka_synthesis_english_and_persian(tmp_path):
    ctx = AppContext(data_dir=tmp_path / "data", export_dir=tmp_path / "exports")
    try:
        speaker = tts.Speaker(ctx.settings, model_dir=MODEL_DIR, enable_sapi=False)
        assert speaker.pokka_ready() is True
        status = tts.pokka_status(MODEL_DIR)
        assert status["model_installed"] is True
        assert status["size_mb"] > 130

        start = time.time()
        en_path = speaker.synthesize("distill", lang="en")
        en_elapsed = time.time() - start
        assert en_path.exists() and en_path.stat().st_size > 5000
        import soundfile as sf

        wav, sr = sf.read(str(en_path))
        assert sr == 24000
        assert 0.25 < len(wav) / sr < 2.0

        fa_path = speaker.synthesize("یادگیری ماشین تلاش می‌کند الگوها را استخراج کند.", lang="fa")
        assert fa_path.exists() and fa_path.stat().st_size > 20000
        fa_wav, fa_sr = sf.read(str(fa_path))
        assert fa_sr == 24000
        assert len(fa_wav) / fa_sr > 1.0

        # بار دوم از Cache می‌آید و سریع است
        start = time.time()
        again = speaker.synthesize("distill", lang="en")
        assert again == en_path
        assert time.time() - start < en_elapsed + 0.5
        print(f"Pokka Mini timing: EN first={en_elapsed:.2f}s, FA duration={len(fa_wav)/fa_sr:.2f}s")
    finally:
        ctx.close()


@pytest.mark.skipif(not tts.pokka_bundle_dir(MODEL_DIR), reason="مدل Pokka Mini نصب نیست")
def test_speaker_speak_uses_worker_and_play_hook(tmp_path):
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication(sys.argv[:1])
    ctx = AppContext(data_dir=tmp_path / "data", export_dir=tmp_path / "exports")
    try:
        ctx.settings.set("tts_engine", "pokka")
        speaker = tts.Speaker(ctx.settings, model_dir=MODEL_DIR, enable_sapi=False)
        played: list[Path] = []
        speaker._play_file = lambda path: played.append(Path(path))
        statuses: list[str] = []
        errors: list[str] = []
        speaker.status.connect(statuses.append)
        speaker.error.connect(errors.append)
        speaker.speak("distill")
        deadline = time.time() + 60
        while not played and not errors and time.time() < deadline:
            app.processEvents()
            time.sleep(0.05)
        assert played, f"errors={errors} statuses={statuses}"
        assert played[0].exists()
        assert any("Pokka Mini" in s for s in statuses)
        speaker.stop()
    finally:
        ctx.close()
