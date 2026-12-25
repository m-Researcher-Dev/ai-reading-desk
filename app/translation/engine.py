"""موتور اصلی ترجمه: Tencent Hy-MT3-1.8B-GGUF (Q4_K_M).

رابط این ماژول از بقیه برنامه مستقل است: سرویس ترجمه فقط ``TranslationEngine.translate`` را
صدا می‌زند. موتور از طریق Ollama (اولویت اول) یا سرور سازگار با OpenAI در llama.cpp کار می‌کند.
هیچ مدلی خودکار دانلود نمی‌شود؛ دانلود فقط با درخواست صریح کاربر (دکمه یا اسکریپت) انجام می‌شود.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import socket
import subprocess
import threading
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable

from app.ai_engine.ollama import AIError, CancelledError, OllamaProvider
from app.core import paths
from app.settings.settings import Settings

from .protect import protect_text, restore_text

HY_MT3: dict[str, Any] = {
    "id": "hy-mt3-1.8b",
    "name": "Tencent Hy-MT3-1.8B",
    "repo": "tencent/Hy-MT3-1.8B-GGUF",
    "quant": "Q4_K_M",
    "ollama_model": "hf.co/tencent/Hy-MT3-1.8B-GGUF:Q4_K_M",
    "local_model": "hy-mt3:1.8b-q4_k_m",
    "pull_command": "ollama pull hf.co/tencent/Hy-MT3-1.8B-GGUF:Q4_K_M",
    "gguf_file": "Hy-MT3-1.8B-Q4_K_M.gguf",
    "gguf_url": "https://huggingface.co/tencent/Hy-MT3-1.8B-GGUF/resolve/main/Hy-MT3-1.8B-Q4_K_M.gguf",
    "model_page": "https://huggingface.co/tencent/Hy-MT3-1.8B-GGUF",
    "base_model_page": "https://huggingface.co/tencent/Hy-MT3-1.8B",
    "size_bytes": 1348432160,
    "sha256": "bae6e591103654ff43ef0de7d1492f6e6df1f955505f6bb2cc52e86fc399a942",
    "license": "Apache-2.0",
    "num_ctx": 8192,
    # تنظیمات رسمی مدل برای شروع (1.8B / 7B)
    "options": {
        "temperature": 0.7,
        "top_p": 0.6,
        "top_k": 20,
        "repeat_penalty": 1.05,
        "num_predict": 4096,
    },
}

STYLE_LABELS: dict[str, str] = {
    "scientific": "علمی و دانشگاهی",
    "technical": "فنی و تخصصی",
    "general": "عمومی و روان",
}

# عبارت‌های سبک مطابق قالب رسمی Hy-MT3 (بخش Style در کارت مدل)
_STYLE_TEXT: dict[str, str] = {
    "scientific": "formal academic style suitable for university textbooks and scientific papers",
    "technical": "concise technical style suitable for engineering documentation",
    "general": "clear, natural and fluent prose for general nonfiction readers",
}

STATE_LABELS_FA: dict[str, str] = {
    "not_installed": "نصب نشده",
    "offline": "آفلاین",
    "loading": "در حال بارگذاری مدل",
    "ready": "آماده",
    "translating": "در حال ترجمه",
    "paused": "متوقف",
    "failed": "خطا",
}


class EngineUnavailableError(Exception):
    """موتور ترجمه (Hy-MT3) نصب یا در دسترس نیست."""


def _model_dir() -> Path:
    return paths.data_dir() / "models"


def gguf_path() -> Path:
    return _model_dir() / HY_MT3["gguf_file"]


def is_hy_model(name: str) -> bool:
    """آیا نام مدل نصب‌شده مربوط به Hy-MT3-1.8B-GGUF است؟"""
    lowered = (name or "").lower()
    if "hy-mt3" not in lowered and "hy_mt3" not in lowered:
        return False
    if "1.8b" not in lowered:
        return False
    return "q4_k_m" in lowered or "q4-k-m" in lowered or lowered.endswith(":q4_k_m")


def relevant_glossary(glossary: dict[str, str] | None, text: str, limit: int = 40) -> dict[str, str]:
    """فقط اصطلاحات مرتبط با همین بخش متن (اصطلاح مرکب بلندتر مقدم است؛ بدون تکرار)."""
    from app.learning.termbase import filter_relevant

    return filter_relevant(glossary or {}, text, limit=limit)


def build_translation_prompt(
    text: str,
    *,
    target_lang: str = "Persian",
    style: str = "scientific",
    glossary: dict[str, str] | None = None,
    context: str = "",
) -> list[dict[str, str]]:
    """پرامپت رسمی Hy-MT3: یک پیام user، بدون system prompt، خروجی فقط ترجمه.

    قالب‌ها از کارت مدل Hy-MT3 گرفته شده‌اند (Default، Terminology، Style، Background).
    مقدار target_lang باید نام کامل زبان باشد (مثلاً Persian).
    """
    style_key = style if style in _STYLE_TEXT else "scientific"
    blocks: list[str] = []
    if glossary:
        pairs = [f"{en} translates to {fa}" for en, fa in list(glossary.items())[:40]]
        blocks.append("Reference the following translations:\n" + "\n".join(pairs))
    snippet = " ".join((context or "").split())[:600]
    if snippet:
        blocks.append(f"[Background Information]\n{snippet}")
    if snippet:
        instruction = (
            f"Please translate the following text into {target_lang}, "
            "taking the provided background information into consideration."
        )
        instruction += (
            f" Note that the translation style must strictly conform to [**{_STYLE_TEXT[style_key]}**]:"
        )
    elif style_key == "general":
        instruction = (
            f"Translate the following text into {target_lang}. Note that you should only output "
            "the translated result without any additional explanation:"
        )
    else:
        instruction = (
            f"Please translate the following text into {target_lang}. Note that the translation style "
            f"must strictly conform to [**{_STYLE_TEXT[style_key]}**]:"
        )
    blocks.append(instruction + "\n\n" + text)
    prompt = "\n\n".join(blocks)
    return [{"role": "user", "content": prompt}]


# ----------------------------------------------------------------------------
# Backends
# ----------------------------------------------------------------------------
class OllamaTranslationBackend:
    """ارسال درخواست ترجمه به Ollama محلی (REST API)."""

    kind = "ollama"

    def __init__(self, host: str, provider: OllamaProvider | None = None):
        self.host = host
        self.provider = provider or OllamaProvider(host)

    def online(self) -> bool:
        return self.provider.health(timeout=1.5)

    def find_model(self) -> str | None:
        try:
            models = self.provider.list_models(timeout=2.5)
        except AIError:
            return None
        names = [str(m.get("name") or m.get("model") or "") for m in models]
        for name in names:
            if is_hy_model(name):
                return name
        return None

    def chat(
        self,
        model: str,
        messages: list[dict[str, str]],
        *,
        options: dict[str, Any],
        num_ctx: int,
        timeout: float,
        cancel_event: threading.Event | None,
        on_token: Callable[[str], None] | None,
    ) -> tuple[str, str]:
        result = self.provider.chat(
            model,
            messages,
            temperature=float(options.get("temperature", 0.7)),
            num_ctx=num_ctx,
            options=dict(options),
            timeout=timeout,
            cancel_event=cancel_event,
            on_token=on_token,
        )
        return str(result.get("content") or ""), str(result.get("model") or model)

    def abort(self) -> None:
        self.provider.abort()

    def pull(
        self,
        model: str,
        *,
        on_progress: Callable[[dict[str, Any]], None] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> None:
        self.provider.pull(model, on_progress=on_progress, cancel_event=cancel_event)


class LlamaCppBackend:
    """کلاینت سرور سازگار با OpenAI در llama.cpp (``llama serve`` روی 127.0.0.1:8080)."""

    kind = "llama_cpp"

    def __init__(self, base_url: str):
        self.base_url = (base_url or "http://127.0.0.1:8080").rstrip("/")
        self._lock = threading.Lock()
        self._response: Any = None
        self._aborted = False

    def _get_models(self) -> list[str] | None:
        try:
            with urllib.request.urlopen(self.base_url + "/v1/models", timeout=1.5) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except (urllib.error.URLError, socket.timeout, OSError, ValueError):
            return None
        items = data.get("data") if isinstance(data, dict) else None
        if not isinstance(items, list):
            return None
        return [str(item.get("id") or "") for item in items if isinstance(item, dict)]

    def online(self) -> bool:
        return self._get_models() is not None

    def find_model(self) -> str | None:
        names = self._get_models() or []
        for name in names:
            if is_hy_model(name):
                return name
        for name in names:
            lowered = name.lower()
            if "hy-mt3" in lowered or "hy_mt3" in lowered:
                return name
        return None

    def abort(self) -> None:
        with self._lock:
            self._aborted = True
            response = self._response
        if response is not None:
            try:
                response.close()
            except Exception:
                pass

    def chat(
        self,
        model: str,
        messages: list[dict[str, str]],
        *,
        options: dict[str, Any],
        num_ctx: int,
        timeout: float,
        cancel_event: threading.Event | None,
        on_token: Callable[[str], None] | None,
    ) -> tuple[str, str]:
        body: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "stream": True,
            "temperature": float(options.get("temperature", 0.7)),
            "top_p": float(options.get("top_p", 0.6)),
            "top_k": int(options.get("top_k", 20)),
            "repeat_penalty": float(options.get("repeat_penalty", 1.05)),
            "max_tokens": int(options.get("num_predict", 4096)),
            "n_ctx": int(num_ctx),
        }
        request = urllib.request.Request(
            self.base_url + "/v1/chat/completions",
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with self._lock:
            self._aborted = False
            self._response = None
        parts: list[str] = []
        actual = model
        response = None
        try:
            response = urllib.request.urlopen(request, timeout=timeout)
            with self._lock:
                self._response = response
            while True:
                if cancel_event is not None and cancel_event.is_set():
                    raise CancelledError()
                raw = response.readline()
                if not raw:
                    break
                line = raw.decode("utf-8", errors="replace").strip()
                if not line or not line.startswith("data:"):
                    continue
                payload = line[5:].strip()
                if payload == "[DONE]":
                    break
                try:
                    chunk = json.loads(payload)
                except ValueError:
                    continue
                if isinstance(chunk, dict) and chunk.get("error"):
                    raise AIError(f"خطای llama.cpp: {chunk['error']}")
                actual = str(chunk.get("model") or actual)
                choices = chunk.get("choices") or []
                if choices:
                    delta = choices[0].get("delta") or {}
                    piece = delta.get("content") or ""
                    if piece:
                        parts.append(piece)
                        if on_token is not None:
                            try:
                                on_token(piece)
                            except Exception:
                                pass
        except CancelledError:
            raise
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                detail = exc.read().decode("utf-8", errors="replace")[:300]
            except Exception:
                pass
            raise AIError(f"llama.cpp خطای HTTP {exc.code} داد: {detail}") from exc
        except (urllib.error.URLError, ConnectionError, OSError, socket.timeout) as exc:
            with self._lock:
                aborted = self._aborted
            if aborted or (cancel_event is not None and cancel_event.is_set()):
                raise CancelledError() from exc
            raise AIError("ارتباط با سرور llama.cpp برقرار نشد یا قطع شد.") from exc
        finally:
            with self._lock:
                if self._response is response:
                    self._response = None
            if response is not None:
                try:
                    response.close()
                except Exception:
                    pass
        content = "".join(parts).strip()
        if not content:
            raise AIError("پاسخ خالی از موتور ترجمه دریافت شد.")
        return content, actual

    def pull(
        self,
        model: str,
        *,
        on_progress: Callable[[dict[str, Any]], None] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> None:
        raise AIError(
            "دانلود خودکار برای llama.cpp پشتیبانی نمی‌شود. فایل GGUF را دستی از "
            f"{HY_MT3['gguf_url']} دانلود کنید و با «llama serve» اجرا کنید."
        )


def _download_gguf_direct(
    *,
    on_progress: Callable[[dict[str, Any]], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> Path:
    """دانلود مستقیم فایل GGUF از Hugging Face (مسیر جایگزین وقتی Ollama pull با محدودیت شبکه رد شود)."""
    dest = gguf_path()
    dest.parent.mkdir(parents=True, exist_ok=True)
    expected = int(HY_MT3["size_bytes"])

    def say(status: str, **extra: Any) -> None:
        if on_progress is not None:
            try:
                on_progress({"status": status, **extra})
            except Exception:
                pass

    if dest.exists() and dest.stat().st_size == expected:
        say("already downloaded", completed=expected, total=expected)
    else:
        part = dest.with_name(dest.name + ".part")
        existing = part.stat().st_size if part.exists() else 0
        headers = {"User-Agent": "AI-Reading-Desk/1.0"}
        if existing:
            headers["Range"] = f"bytes={existing}-"
        request = urllib.request.Request(HY_MT3["gguf_url"], headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=120) as response, open(part, "ab") as handle:
                total = existing + int(response.headers.get("Content-Length") or 0) or expected
                done = existing
                while True:
                    if cancel_event is not None and cancel_event.is_set():
                        raise CancelledError()
                    chunk = response.read(1024 * 1024)
                    if not chunk:
                        break
                    handle.write(chunk)
                    done += len(chunk)
                    say("downloading GGUF directly", completed=done, total=total)
        except CancelledError:
            raise
        except (urllib.error.URLError, socket.timeout, OSError) as exc:
            raise AIError(f"دانلود مستقیم فایل GGUF ناموفق بود: {exc}") from exc
        if part.stat().st_size != expected:
            raise AIError(
                f"حجم فایل دانلودشده درست نیست ({part.stat().st_size} به‌جای {expected} بایت). دوباره تلاش کنید."
            )
        say("verifying checksum")
        digest = hashlib.sha256()
        with open(part, "rb") as handle:
            for block in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(block)
        if digest.hexdigest() != HY_MT3["sha256"]:
            part.unlink(missing_ok=True)
            raise AIError("SHA-256 فایل دانلودشده با مقدار رسمی مدل برابر نیست؛ فایل حذف شد.")
        part.replace(dest)
    return dest


def _import_gguf_with_ollama(host: str, path: Path, on_progress: Callable[[dict[str, Any]], None] | None = None) -> None:
    """ساخت مدل Ollama از فایل GGUF محلی با نام byn‌المللی ``hy-mt3:1.8b-q4_k_m``."""
    executable = shutil.which("ollama")
    if not executable:
        raise AIError("اجرایی ollama پیدا نشد؛ فایل GGUF در data/models است و می‌توانید با llama.cpp آن را اجرا کنید.")
    modelfile = path.with_name("Modelfile")
    modelfile.write_text(f'FROM "{path.resolve().as_posix()}"\n', encoding="utf-8")
    if on_progress is not None:
        try:
            on_progress({"status": "importing into Ollama"})
        except Exception:
            pass
    try:
        result = subprocess.run(
            [executable, "create", HY_MT3["local_model"], "-f", str(modelfile)],
            capture_output=True,
            text=True,
            timeout=600,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise AIError(f"ساخت مدل در Ollama ناموفق بود: {exc}") from exc
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()[-300:]
        raise AIError(f"ساخت مدل در Ollama ناموفق بود: {detail}")
    if on_progress is not None:
        try:
            on_progress({"status": "success"})
        except Exception:
            pass


def install_hy_mt3(
    host: str,
    *,
    on_progress: Callable[[dict[str, Any]], None] | None = None,
    cancel_event: threading.Event | None = None,
    backend: Any | None = None,
) -> None:
    """نصب آگاهانه مدل Hy-MT3: اول با Ollama pull؛ اگر ممکن نبود، دانلود مستقیم GGUF و ساخت مدل محلی."""
    ollama = backend or OllamaTranslationBackend(host)
    if not ollama.online():
        raise AIError("Ollama در دسترس نیست؛ برای نصب مدل ابتدا Ollama را اجرا کنید (ollama serve).")
    first_error = ""
    try:
        ollama.pull(HY_MT3["ollama_model"], on_progress=on_progress, cancel_event=cancel_event)
        return
    except CancelledError:
        raise
    except AIError as exc:
        first_error = str(exc)
    path = _download_gguf_direct(on_progress=on_progress, cancel_event=cancel_event)
    _import_gguf_with_ollama(host, path, on_progress=on_progress)
    del first_error  # اگر دانلود مستقیم هم شکست بخورد، خطای همان مرحله با پیام روشن بالا می‌رود


def llama_serve_command(gguf: Path | str | None = None) -> str:
    path_value = Path(gguf) if gguf else gguf_path()
    return f'llama serve -m "{path_value}" --host 127.0.0.1 --port 8080 -c {HY_MT3["num_ctx"]}'


# ----------------------------------------------------------------------------
# Engine
# ----------------------------------------------------------------------------
class TranslationEngine:
    """رابط مستقل موتور ترجمه محلی. در آینده می‌توان مدل/موتور دیگری را جای این کلاس گذاشت."""

    def __init__(
        self,
        settings: Settings,
        *,
        ollama: Any | None = None,
        llama: Any | None = None,
    ):
        self.settings = settings
        self._ollama_override = ollama
        self._llama_override = llama
        self._ollama: Any | None = None
        self._ollama_host = ""
        self._llama: Any | None = None
        self._llama_url = ""
        self._lock = threading.Lock()
        self._state = "idle"
        self._last_error = ""
        self._loaded = False
        self._active_backend: Any | None = None

    # -------------------------------------------------------------- providers
    def _ollama_backend(self) -> Any:
        if self._ollama_override is not None:
            return self._ollama_override
        host = str(self.settings.get("ollama_host") or "http://127.0.0.1:11434")
        if self._ollama is None or self._ollama_host != host:
            self._ollama = OllamaTranslationBackend(host)
            self._ollama_host = host
        return self._ollama

    def _llama_backend(self) -> Any:
        if self._llama_override is not None:
            return self._llama_override
        url = str(self.settings.get("llama_cpp_url") or "http://127.0.0.1:8080")
        if self._llama is None or self._llama_url != url:
            self._llama = LlamaCppBackend(url)
            self._llama_url = url
        return self._llama

    @property
    def _ollama_host_for_pull(self) -> str:
        return str(self.settings.get("ollama_host") or "http://127.0.0.1:11434")

    def _set_state(self, state: str, error: str = "") -> None:
        with self._lock:
            self._state = state
            if error:
                self._last_error = error

    # ---------------------------------------------------------------- detect
    def _detect(self) -> dict[str, Any]:
        ollama = self._ollama_backend()
        llama = self._llama_backend()
        ollama_online = False
        ollama_model: str | None = None
        try:
            ollama_online = bool(ollama.online())
            if ollama_online:
                ollama_model = ollama.find_model()
        except Exception:
            ollama_online = False
            ollama_model = None
        llama_online = False
        llama_model: str | None = None
        try:
            llama_online = bool(llama.online())
            if llama_online:
                llama_model = llama.find_model()
        except Exception:
            llama_online = False
            llama_model = None
        backend_setting = str(self.settings.get("translation_backend") or "auto")
        candidates: list[tuple[str, Any, str]] = []
        if ollama_model:
            candidates.append(("ollama", ollama, ollama_model))
        if llama_model:
            candidates.append(("llama_cpp", llama, llama_model))
        if backend_setting == "ollama":
            candidates = [c for c in candidates if c[0] == "ollama"]
        elif backend_setting == "llama_cpp":
            candidates = [c for c in candidates if c[0] == "llama_cpp"]
        chosen = candidates[0] if candidates else None
        file_path = gguf_path()
        return {
            "ollama_online": ollama_online,
            "ollama_model": ollama_model,
            "llama_online": llama_online,
            "llama_model": llama_model,
            "backend": chosen[0] if chosen else None,
            "backend_obj": chosen[1] if chosen else None,
            "model": chosen[2] if chosen else HY_MT3["ollama_model"],
            "installed": chosen is not None,
            "gguf_present": file_path.exists(),
            "gguf_path": str(file_path),
        }

    def status(self) -> dict[str, Any]:
        """وضعیت کامل موتور برای نمایش در رابط کاربری. هیچ دانلودی انجام نمی‌دهد."""
        info = self._detect()
        with self._lock:
            engine_state = self._state
            last_error = self._last_error
        if info["installed"]:
            fallback_state = "ready"
        elif not info["ollama_online"] and not info["llama_online"]:
            fallback_state = "offline"
        else:
            fallback_state = "not_installed"
        if engine_state in ("translating", "loading", "paused", "failed"):
            state = engine_state
        else:
            state = fallback_state
        mode = str(self.settings.get("translation_engine") or "auto")
        if state == "ready":
            message = "موتور ترجمه Hy-MT3-1.8B آماده است."
        elif state == "translating":
            message = "موتور ترجمه Hy-MT3-1.8B در حال ترجمه است."
        elif state == "loading":
            message = "مدل ترجمه Hy-MT3-1.8B در حال بارگذاری است."
        elif state == "paused":
            message = "ترجمه متوقف شد. برای ادامه، ترجمه را دوباره شروع کنید؛ قطعات ذخیره‌شده دوباره ترجمه نمی‌شوند."
        elif state == "failed":
            message = f"ترجمه ناموفق بود: {last_error or 'خطای نامشخص'}"
        elif state == "offline":
            message = (
                "Ollama در دسترس نیست. برای ترجمه با Hy-MT3، برنامه Ollama را اجرا کنید (ollama serve). "
                "اگر موتور llama.cpp را انتخاب کرده‌اید، سرور آن را در نشانی تنظیمات اجرا کنید."
            )
        else:
            message = (
                "مدل ترجمه Hy-MT3-1.8B (Q4_K_M) نصب نیست. از تنظیمات ← هوش مصنوعی ← دانلود مدل، "
                f"یا با دستور «{HY_MT3['pull_command']}» نصب کنید. برنامه خودش مدلی دانلود نمی‌کند."
            )
        return {
            "engine": HY_MT3["id"],
            "name": HY_MT3["name"],
            "model": info["model"],
            "backend": info["backend"],
            "installed": bool(info["installed"]),
            "ollama_online": bool(info["ollama_online"]),
            "ollama_model": info["ollama_model"],
            "llama_online": bool(info["llama_online"]),
            "llama_model": info["llama_model"],
            "gguf_present": bool(info["gguf_present"]),
            "gguf_path": info["gguf_path"],
            "state": state,
            "state_fa": STATE_LABELS_FA.get(state, state),
            "message": message,
            "mode": mode,
            "download_command": HY_MT3["pull_command"],
            "llama_command": llama_serve_command(info["gguf_path"]),
            "license": HY_MT3["license"],
            "size_gb": round(int(HY_MT3["size_bytes"]) / (1024 ** 3), 2),
            "model_page": HY_MT3["model_page"],
            "last_error": last_error,
        }

    def describe(self) -> str:
        """یک خط فارسی برای نمایش در پنل مطالعه."""
        status = self.status()
        state = status["state"]
        mode = status["mode"]
        if state in ("ready", "translating", "loading", "paused", "failed"):
            backend = "Ollama" if status["backend"] == "ollama" else "llama.cpp"
            return f"موتور ترجمه: Hy-MT3-1.8B — {status['state_fa']} ({backend})"
        if mode == "general":
            return "موتور ترجمه: مدل عمومی Ollama (Hy-MT3 غیرفعال است)"
        if state == "offline":
            return "موتور ترجمه: Hy-MT3-1.8B — آفلاین (Ollama در دسترس نیست)"
        if mode == "hy-mt3":
            return "موتور ترجمه: Hy-MT3-1.8B — نصب نشده"
        return "موتور ترجمه: Hy-MT3-1.8B — نصب نشده (فعلاً از مدل عمومی استفاده می‌شود)"

    # -------------------------------------------------------------- translate
    def translate(
        self,
        text: str,
        *,
        style: str | None = None,
        glossary: dict[str, str] | None = None,
        context: str = "",
        target_lang: str | None = None,
        source_lang: str | None = None,
        cancel_event: threading.Event | None = None,
        on_token: Callable[[str], None] | None = None,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        """ترجمه یک بخش متن با Hy-MT3. خروجی: ترجمه، مدل و اطلاعات موتور."""
        source = (text or "").strip()
        if not source:
            raise ValueError("متنی برای ترجمه انتخاب نشده است.")
        if cancel_event is not None and cancel_event.is_set():
            self._set_state("paused")
            raise CancelledError()
        info = self._detect()
        backend = info["backend_obj"]
        if backend is None or not info["installed"]:
            mode = str(self.settings.get("translation_engine") or "auto")
            if mode == "hy-mt3":
                raise EngineUnavailableError(self.status()["message"])
            raise EngineUnavailableError(self.status()["message"])
        target = target_lang or str(self.settings.get("translation_target_lang") or "Persian")
        style_key = style or str(self.settings.get("translation_style") or "scientific")
        protected, spans = protect_text(source)
        # جای‌نگهدارها (کد/فرمول/لینک) از تطبیق اصطلاحات کنار گذاشته می‌شوند
        chosen_glossary = relevant_glossary(glossary, protected)
        messages = build_translation_prompt(
            protected,
            target_lang=target,
            style=style_key,
            glossary=chosen_glossary,
            context=context,
        )
        num_ctx = int(self.settings.get("num_ctx") or HY_MT3["num_ctx"])
        wait_seconds = float(timeout or self.settings.get("ai_timeout") or 300)

        with self._lock:
            was_loaded = self._loaded
            self._active_backend = backend
            self._last_error = ""
            self._state = "translating" if was_loaded else "loading"
        try:
            raw, actual_model = backend.chat(
                info["model"],
                messages,
                options=dict(HY_MT3["options"]),
                num_ctx=num_ctx,
                timeout=wait_seconds,
                cancel_event=cancel_event,
                on_token=on_token,
            )
        except CancelledError:
            self._set_state("paused")
            raise
        except Exception as exc:
            self._set_state("failed", str(exc))
            raise
        finally:
            with self._lock:
                self._active_backend = None
        restored, missing = restore_text(raw, spans)
        if not restored.strip():
            self._set_state("failed", "پاسخ خالی از موتور ترجمه")
            raise AIError("پاسخ خالی از موتور ترجمه دریافت شد.")
        with self._lock:
            self._loaded = True
            self._state = "ready"
        return {
            "translation": restored,
            "terms": [],
            "notes": "",
            "engine": "hy-mt3",
            "model": actual_model or info["model"],
            "model_id": f"{HY_MT3['quant']}",
            "backend": info["backend"],
            "source_lang": source_lang or "English",
            "target_lang": target,
            "style": style_key,
            "glossary": chosen_glossary,
            "protected_count": len(spans),
            "missing_protected": missing,
            "raw": raw,
        }

    def abort(self) -> None:
        with self._lock:
            backend = self._active_backend
        if backend is not None:
            try:
                backend.abort()
            except Exception:
                pass
        self._set_state("paused")

    # ----------------------------------------------------------------- pull
    def pull(
        self,
        *,
        on_progress: Callable[[dict[str, Any]], None] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> None:
        """نصب مدل Hy-MT3 (Ollama pull یا دانلود مستقیم GGUF و import). فقط با درخواست صریح کاربر صدا زده می‌شود."""
        backend = self._ollama_backend()
        install_hy_mt3(
            self._ollama_host_for_pull,
            on_progress=on_progress,
            cancel_event=cancel_event,
            backend=backend,
        )
        self._set_state("ready")
