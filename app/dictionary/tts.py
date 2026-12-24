"""تلفظ صوتی آفلاین: موتور اصلی Pokka Mini 1.0 و موتور پشتیبان SAPI ویندوز.

- برنامه هیچ مدلی را بدون اجازه کاربر دانلود نمی‌کند. مدل باید یک بار از «تنظیمات ← تلفظ»
  با نمایش منبع، حجم و مجوز دانلود شود.
- هنگام تولید صوت هیچ اتصال اینترنتی لازم نیست؛ مدل از پوشه محلی data/tts/pokka-mini خوانده می‌شود.
- مدل فقط در اولین درخواست تلفظ بارگذاری می‌شود و در حافظه می‌ماند.
- صوت تولیدشده بر اساس متن، زبان و صدا در Cache ذخیره می‌شود.
"""
from __future__ import annotations

import hashlib
import importlib.metadata
import importlib.util
import sys
import threading
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import QObject, Signal

from app.core import paths

POKKA_MODEL: dict[str, Any] = {
    "name": "Pokka Mini 1.0",
    "repo_id": "bgub/pokka",
    "variant": "mini",
    "subfolder": "pokka-mini-q8",
    "license": "Apache-2.0",
    "source_url": "https://github.com/bgub/pokka",
    "hf_url": "https://huggingface.co/bgub/pokka",
    "size_mb": 162,
    "languages": 15,
    "provenance": (
        "مدل Pokka Mini 1.0 اثر bgub (مجوز Apache-2.0). شامل کدک Kyutai Mimi با مجوز CC-BY-4.0 "
        "و صداهای از پیش ساخته‌شده با مجوزهای خودشان است. ۱۵ زبان از جمله انگلیسی و فارسی؛ "
        "اجرای محلی روی CPU، WebGPU و CUDA. فقط فایل‌های پوشه pokka-mini-q8 دانلود می‌شوند."
    ),
}

POKKA_EN_VOICES: list[tuple[str, str]] = [
    ("en-us-f", "انگلیسی آمریکایی — زن (پیش‌فرض)"),
    ("en-us-m", "انگلیسی آمریکایی — مرد"),
    ("en-gb-f", "انگلیسی بریتانیایی — زن"),
    ("en-gb-m", "انگلیسی بریتانیایی — مرد"),
    ("en-au-m", "انگلیسی استرالیایی — مرد"),
]


class SpeechError(Exception):
    pass


# ---------------------------------------------------------------- detection
def pokka_model_root(model_dir: str | Path | None = None) -> Path:
    return Path(model_dir) if model_dir else paths.data_dir() / "tts" / "pokka-mini"


def pokka_bundle_dir(model_dir: str | Path | None = None) -> Path | None:
    """پوشه واقعی مدل محلی (دارای config.json) را برمی‌گرداند؛ اگر نصب نشده باشد None."""
    root = pokka_model_root(model_dir)
    for candidate in (root / POKKA_MODEL["subfolder"], root):
        if (candidate / "config.json").is_file() and (candidate / "model.safetensors").is_file():
            return candidate
    return None


def pokka_package_installed() -> bool:
    return importlib.util.find_spec("pokka") is not None


def pokka_package_version() -> str:
    try:
        return importlib.metadata.version("pokka-tts")
    except Exception:
        return ""


def _dir_size_mb(path: Path) -> float:
    total = 0
    try:
        for item in path.rglob("*"):
            if item.is_file():
                total += item.stat().st_size
    except OSError:
        pass
    return round(total / 1_000_000, 1)


def pokka_status(model_dir: str | Path | None = None) -> dict[str, Any]:
    package = pokka_package_installed()
    bundle = pokka_bundle_dir(model_dir)
    root = pokka_model_root(model_dir)
    return {
        "package_installed": package,
        "package_version": pokka_package_version() if package else "",
        "model_installed": bundle is not None,
        "bundle_dir": str(bundle) if bundle else "",
        "model_dir": str(root),
        "size_mb": _dir_size_mb(root) if bundle is not None else 0.0,
        "license": POKKA_MODEL["license"],
        "source_url": POKKA_MODEL["source_url"],
    }


def download_pokka_model(
    model_dir: str | Path | None = None,
    progress: Callable[[str], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> Path:
    """دانلود اختیاری مدل Pokka Mini از HuggingFace. فقط با اقدام صریح کاربر صدا زده می‌شود."""
    if not pokka_package_installed():
        raise SpeechError(
            "بسته pokka-tts نصب نیست. با اجرای install.bat یا «pip install pokka-tts» آن را نصب کنید."
        )
    root = pokka_model_root(model_dir)
    root.mkdir(parents=True, exist_ok=True)
    if cancel_event is not None and cancel_event.is_set():
        raise SpeechError("دانلود لغو شد.")
    subfolder = POKKA_MODEL["subfolder"]
    if progress is not None:
        progress(f"در حال دانلود مدل Pokka Mini (حدود {POKKA_MODEL['size_mb']} مگابایت)...")
    try:
        from huggingface_hub import snapshot_download

        snapshot_download(
            repo_id=POKKA_MODEL["repo_id"],
            allow_patterns=[f"{subfolder}/*"],
            local_dir=str(root),
        )
    except Exception as exc:
        raise SpeechError(f"دانلود مدل ناموفق بود: {exc}") from exc
    if cancel_event is not None and cancel_event.is_set():
        raise SpeechError("دانلود لغو شد.")
    bundle = pokka_bundle_dir(root)
    if bundle is None:
        raise SpeechError("فایل‌های مدل پس از دانلود پیدا نشدند.")
    if progress is not None:
        progress(f"مدل Pokka Mini نصب شد ({_dir_size_mb(root):.0f} مگابایت).")
    return bundle


def detect_language(text: str) -> str:
    """تشخیص ساده زبان بین فارسی و انگلیسی برای انتخاب صدا و مدل."""
    text = text or ""
    fa_chars = sum(1 for ch in text if "\u0600" <= ch <= "\u06FF")
    latin = sum(1 for ch in text if "a" <= ch.lower() <= "z")
    if fa_chars and (latin == 0 or fa_chars >= latin * 0.25):
        return "fa"
    return "en"


def variety_for_voice(voice: str) -> str | None:
    voice = (voice or "").lower()
    if voice.startswith("en"):
        if "gb" in voice:
            return "en-GB"
        if "au" in voice:
            return "en-AU"
        return "en-US"
    return None


# ------------------------------------------------------------------ speaker
class Speaker(QObject):
    """سرویس تلفظ: Pokka Mini در اولویت؛ SAPI ویندوز به عنوان پشتیبان."""

    error = Signal(str)
    status = Signal(str)

    def __init__(self, settings, parent=None, model_dir: str | Path | None = None, enable_sapi: bool = True):
        super().__init__(parent)
        self.settings = settings
        self._model_dir = model_dir
        self._enable_sapi = enable_sapi
        self._tts = None
        self._load_lock = threading.Lock()
        self._synth_lock = threading.Lock()
        self._request = 0
        self._sapi = None
        self._sapi_error: str | None = None

    # ----------------------------------------------------------- availability
    def pokka_ready(self) -> bool:
        return pokka_package_installed() and pokka_bundle_dir(self._model_dir) is not None

    def _ensure_sapi(self):
        if not self._enable_sapi:
            return None
        if self._sapi is not None or self._sapi_error is not None:
            return self._sapi
        try:
            from PySide6.QtTextToSpeech import QTextToSpeech

            engines = QTextToSpeech.availableEngines()
            preferred = [e for e in ("winrt", "sapi") if e in engines]
            if not preferred:
                self._sapi_error = "موتور صوتی SAPI ویندوز پیدا نشد."
                return None
            tts = QTextToSpeech(preferred[0], self)
            voices = tts.availableVoices()
            chosen = None
            for voice in voices:
                if voice.locale().name().startswith("en"):
                    chosen = voice
                    break
            if chosen is not None:
                tts.setVoice(chosen)
            self._sapi = tts
            return tts
        except Exception as exc:
            self._sapi_error = f"موتور صوتی SAPI در دسترس نیست: {exc}"
            return None

    def sapi_available(self) -> bool:
        return self._ensure_sapi() is not None

    def effective_engine(self) -> str:
        """یکی از: pokka، pokka-missing، sapi، none"""
        preference = str(self.settings.get("tts_engine") or "auto")
        if preference == "sapi":
            return "sapi" if self._ensure_sapi() is not None else "none"
        if preference == "pokka":
            return "pokka" if self.pokka_ready() else "pokka-missing"
        if self.pokka_ready():
            return "pokka"
        if self._ensure_sapi() is not None:
            return "sapi"
        return "none"

    def describe(self) -> str:
        engine = self.effective_engine()
        return {
            "pokka": "Pokka Mini 1.0 (آفلاین، محلی)",
            "pokka-missing": "Pokka Mini نصب نیست",
            "sapi": "SAPI ویندوز (پشتیبان)",
            "none": "بدون موتور تلفظ",
        }.get(engine, engine)

    def voice_settings(self, lang: str) -> tuple[str, str | None]:
        if lang == "fa":
            return "fa", None
        voice = str(self.settings.get("tts_voice_en") or "en-us-f")
        known = {item[0] for item in POKKA_EN_VOICES}
        if voice not in known:
            voice = "en-us-f"
        return voice, variety_for_voice(voice)

    # ----------------------------------------------------------------- cache
    def _cache_dir(self) -> Path:
        if self._model_dir is not None:
            return Path(self._model_dir).parent / "cache"
        return paths.data_dir() / "tts" / "cache"

    def cache_path(self, text: str, lang: str, voice: str) -> Path:
        key = hashlib.sha1(f"{POKKA_MODEL['subfolder']}|{lang}|{voice}|{text}".encode("utf-8")).hexdigest()
        return self._cache_dir() / f"{key[:24]}.wav"

    def _prune_cache(self, cache_dir: Path, keep: int = 250) -> None:
        try:
            files = sorted(cache_dir.glob("*.wav"), key=lambda p: p.stat().st_mtime, reverse=True)
            for old in files[keep:]:
                old.unlink(missing_ok=True)
        except OSError:
            pass

    # ------------------------------------------------------------ synthesize
    def _load_pokka(self):
        with self._load_lock:
            if self._tts is not None:
                return self._tts
            bundle = pokka_bundle_dir(self._model_dir)
            if bundle is None:
                raise SpeechError(
                    "مدل Pokka Mini نصب نیست. از «تنظیمات ← تلفظ» آن را دانلود کنید "
                    f"(حدود {POKKA_MODEL['size_mb']} مگابایت، مجوز {POKKA_MODEL['license']})."
                )
            try:
                from pokka import PokkaTTS
            except Exception as exc:
                raise SpeechError(f"بسته pokka-tts قابل بارگذاری نیست: {exc}") from exc
            backend = str(self.settings.get("tts_backend") or "auto")
            attempts = [backend] if backend == "cpu" else [backend, "cpu"]
            last_error: Exception | None = None
            for attempt in attempts:
                try:
                    self._tts = PokkaTTS.from_pretrained(str(bundle), variant="mini", backend=attempt)
                    return self._tts
                except Exception as exc:  # اگر CUDA/WebGPU کار نکرد، CPU امتحان می‌شود
                    last_error = exc
            raise SpeechError(f"بارگذاری مدل Pokka Mini ناموفق بود: {last_error}")

    def synthesize(self, text: str, *, lang: str | None = None, voice: str | None = None) -> Path:
        """تولید فایل WAV محلی (بدون پخش). متن، زبان و صدا در Cache کلید می‌شوند."""
        text = (text or "").strip()
        if not text:
            raise SpeechError("متنی برای تلفظ وجود ندارد.")
        language = lang or detect_language(text)
        default_voice, _variety = self.voice_settings(language)
        voice_id = voice or default_voice
        variety = variety_for_voice(voice_id)
        cached = self.cache_path(text, language, voice_id)
        if cached.exists() and cached.stat().st_size > 1000:
            return cached
        if not self.pokka_ready():
            # بدون مدل محلی هیچ دانلودی انجام نمی‌شود.
            raise SpeechError(
                "مدل Pokka Mini نصب نیست. از «تنظیمات ← تلفظ» آن را دانلود کنید "
                f"(حدود {POKKA_MODEL['size_mb']} مگابایت، مجوز {POKKA_MODEL['license']})."
            )
        tts = self._load_pokka()
        with self._synth_lock:
            if cached.exists() and cached.stat().st_size > 1000:
                return cached
            try:
                import soundfile as sf

                wav, _info = tts.generate(text, lang=language, voice=voice_id, variety=variety)
                cached.parent.mkdir(parents=True, exist_ok=True)
                temp_path = cached.with_suffix(".tmp.wav")
                sf.write(str(temp_path), wav, tts.SAMPLE_RATE, subtype="PCM_16")
                temp_path.replace(cached)
                self._prune_cache(cached.parent)
                return cached
            except Exception as exc:
                raise SpeechError(f"ساخت تلفظ با Pokka Mini ناموفق بود: {exc}") from exc

    # ------------------------------------------------------------------ speak
    def _stop_audio(self) -> None:
        if self._sapi is not None:
            try:
                self._sapi.stop()
            except Exception:
                pass
        if sys.platform == "win32":
            try:
                import winsound

                winsound.PlaySound(None, 0)
            except Exception:
                pass

    def stop(self) -> None:
        self._request += 1
        self._stop_audio()

    def speak(self, text: str, lang: str | None = None) -> None:
        text = " ".join((text or "").split())
        if not text:
            self.error.emit("متنی برای تلفظ وجود ندارد.")
            return
        self._request += 1
        request_id = self._request
        self._stop_audio()
        engine = self.effective_engine()
        if engine == "none":
            self.error.emit(
                "موتور تلفظ در دسترس نیست. مدل Pokka Mini را از «تنظیمات ← تلفظ» نصب کنید یا موتور SAPI ویندوز را فعال کنید."
            )
            return
        if engine == "pokka-missing":
            self.error.emit(
                "مدل Pokka Mini نصب نیست. از «تنظیمات ← تلفظ» می‌توانید آن را دانلود کنید "
                f"(حدود {POKKA_MODEL['size_mb']} مگابایت، مجوز {POKKA_MODEL['license']})."
            )
            return
        if engine == "sapi":
            detected = lang or detect_language(text)
            if detected == "fa":
                self.error.emit("موتور SAPI ویندوز صدای فارسی ندارد. برای تلفظ فارسی، مدل Pokka Mini را نصب کنید.")
                return
            sapi = self._ensure_sapi()
            if sapi is None:
                self.error.emit(self._sapi_error or "موتور صوتی SAPI در دسترس نیست.")
                return
            try:
                sapi.stop()
                sapi.say(text)
                self.status.emit(f"تلفظ «{text}» با SAPI ویندوز")
            except Exception as exc:
                self.error.emit(f"پخش تلفظ ناموفق بود: {exc}")
            return
        self.status.emit(f"در حال ساخت تلفظ «{text}» با Pokka Mini...")
        threading.Thread(
            target=self._pokka_worker,
            args=(request_id, text, lang),
            daemon=True,
            name="pokka-tts",
        ).start()

    def _pokka_worker(self, request_id: int, text: str, lang: str | None) -> None:
        try:
            path = self.synthesize(text, lang=lang)
        except Exception as exc:
            if request_id == self._request:
                self.error.emit(str(exc))
            return
        if request_id != self._request:
            return
        try:
            self._play_file(path)
            if request_id == self._request:
                self.status.emit(f"تلفظ «{text}» با Pokka Mini پخش شد.")
        except Exception as exc:
            if request_id == self._request:
                self.error.emit(str(exc))

    def _play_file(self, path: Path) -> None:
        if sys.platform != "win32":
            raise SpeechError("پخش صوت فقط در Windows پشتیبانی می‌شود.")
        import winsound

        winsound.PlaySound(
            str(path), winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT
        )
