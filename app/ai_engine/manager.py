"""مدیریت یکپارچه درخواست‌های هوش مصنوعی: انتخاب مدل، صف تک‌درخواستی، Cache و لغو."""
from __future__ import annotations

import hashlib
import json
import threading
from dataclasses import dataclass
from typing import Any, Callable

from app.settings.settings import Settings

from .cloud import CloudProvider
from .ollama import AIError, CancelledError, OllamaProvider
from .prompts import PROMPT_VERSION, build_messages

EXCLUDED_MODEL_MARKERS = ("asr", "whisper", "embed", "tts", "ocr")


@dataclass
class AIResult:
    text: str
    task: str
    model: str
    provider: str
    cached: bool = False


def _is_text_model(model: dict[str, Any]) -> bool:
    name = str(model.get("name") or model.get("model") or "").lower()
    if not name:
        return False
    if any(marker in name for marker in EXCLUDED_MODEL_MARKERS):
        return False
    caps = model.get("capabilities")
    if caps and "completion" not in caps:
        return False
    return True


def choose_model(models: list[dict[str, Any]], preferred: str = "") -> str | None:
    """مدل ترجیحی کاربر را اگر نصب است انتخاب می‌کند؛ وگرنه سبک‌ترین مدل متنی نصب‌شده را برمی‌گزیند."""
    names = [str(m.get("name") or m.get("model")) for m in models if m.get("name") or m.get("model")]
    if preferred and preferred in names:
        return preferred
    text_models = [m for m in models if _is_text_model(m)]
    if not text_models:
        return None
    text_models.sort(key=lambda m: int(m.get("size") or 0))
    return str(text_models[0].get("name"))


class AIManager:
    """درخواست‌ها به صورت سریال اجرا می‌شوند تا مدل محلی هم‌زمان چند بار بارگذاری نشود."""

    def __init__(self, settings: Settings, repo=None):
        self.settings = settings
        self.repo = repo
        self._lock = threading.Lock()
        self._ollama: OllamaProvider | None = None
        self._ollama_host = ""
        self._current_provider: Any = None
        # موتور مستقل ترجمه (Hy-MT3)؛ در صورت وجود، لغو درخواست آن هم انجام می‌شود.
        self.translation_engine: Any = None

    # --------------------------------------------------------------- provider
    def ollama(self) -> OllamaProvider:
        host = str(self.settings.get("ollama_host") or "http://127.0.0.1:11434")
        if self._ollama is None or self._ollama_host != host:
            self._ollama = OllamaProvider(host)
            self._ollama_host = host
        return self._ollama

    def provider_name(self) -> str:
        name = str(self.settings.get("ai_provider") or "ollama")
        return name if name in ("ollama", "cloud") else "ollama"

    def status(self) -> dict[str, Any]:
        provider = self.provider_name()
        result: dict[str, Any] = {
            "provider": provider,
            "ollama_online": False,
            "models": [],
            "selected_model": None,
            "cloud_enabled": bool(self.settings.get("cloud_enabled")),
            "cloud_model": str(self.settings.get("cloud_model") or ""),
            "host": str(self.settings.get("ollama_host") or ""),
        }
        try:
            ollama = self.ollama()
            if ollama.health():
                result["ollama_online"] = True
                models = ollama.list_models()
                result["models"] = models
                result["selected_model"] = choose_model(
                    models, str(self.settings.get("default_model") or "")
                )
        except AIError:
            pass
        return result

    def list_models(self) -> list[dict[str, Any]]:
        return self.ollama().list_models()

    def _model_info(self, models: list[dict[str, Any]], name: str) -> dict[str, Any] | None:
        for item in models:
            if str(item.get("name") or item.get("model")) == name:
                return item
        return None

    def cancel(self) -> None:
        """لغو درخواست جاری."""
        provider = self._current_provider
        if provider is not None and hasattr(provider, "abort"):
            provider.abort()
        engine = self.translation_engine
        if engine is not None and hasattr(engine, "abort"):
            engine.abort()

    # -------------------------------------------------------------------- run
    def cache_key(
        self,
        task: str,
        payload: dict[str, Any],
        model: str,
        provider: str,
        settings_snapshot: dict[str, Any],
    ) -> str:
        key_data = {
            "task": task,
            "payload": payload,
            "model": model,
            "provider": provider,
            "prompt_version": PROMPT_VERSION,
            "settings": settings_snapshot,
        }
        raw = json.dumps(key_data, ensure_ascii=False, sort_keys=True, default=str)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def run(
        self,
        task: str,
        payload: dict[str, Any],
        *,
        model: str | None = None,
        allow_cloud: bool = False,
        cancel_event: threading.Event | None = None,
        on_token: Callable[[str], None] | None = None,
        use_cache: bool = True,
    ) -> AIResult:
        provider_name = self.provider_name()
        messages, json_mode, temperature = build_messages(task, payload)
        num_ctx = int(self.settings.get("num_ctx") or 8192)
        timeout = float(self.settings.get("ai_timeout") or 300)

        cloud_provider: CloudProvider | None = None
        think: bool | None = None

        if provider_name == "cloud":
            if not self.settings.get("cloud_enabled"):
                raise AIError("اتصال ابری در تنظیمات خاموش است. برای استفاده، آن را در تنظیمات فعال و تأیید کنید.")
            if not allow_cloud:
                raise AIError("ارسال متن به سرور ابری نیاز به تأیید کاربر دارد و انجام نشد.")
            chosen_model = model or str(self.settings.get("cloud_model") or "")
            cloud_provider = CloudProvider(
                str(self.settings.get("cloud_base_url") or ""),
                self.settings.cloud_api_key(),
                timeout=timeout,
            )
        else:
            ollama = self.ollama()
            try:
                models = ollama.list_models()
            except AIError as exc:
                raise AIError(str(exc)) from exc
            chosen_model = model or choose_model(models, str(self.settings.get("default_model") or ""))
            if not chosen_model:
                raise AIError(
                    "هیچ مدل متنی نصب‌شده‌ای در Ollama پیدا نشد. یک مدل را در Ollama نصب کنید (برنامه خودش مدلی دانلود نمی‌کند)."
                )
            info = self._model_info(models, chosen_model)
            caps = (info or {}).get("capabilities") or []
            if "thinking" in caps:
                think = False  # پاسخ سریع‌تر و منظم‌تر برای مدل‌های thinking

        snapshot = {"temperature": temperature, "num_ctx": num_ctx, "json_mode": json_mode}
        key = self.cache_key(task, payload, chosen_model, provider_name, snapshot)
        if use_cache and self.repo is not None:
            cached = self.repo.cache_get(key)
            if cached and cached.get("result"):
                return AIResult(
                    text=cached["result"],
                    task=task,
                    model=cached.get("model") or chosen_model,
                    provider=provider_name,
                    cached=True,
                )

        # صف تک‌درخواستی
        while not self._lock.acquire(timeout=0.2):
            if cancel_event is not None and cancel_event.is_set():
                raise CancelledError()
        try:
            if cancel_event is not None and cancel_event.is_set():
                raise CancelledError()
            if cloud_provider is not None:
                self._current_provider = cloud_provider
                response = cloud_provider.chat(
                    chosen_model, messages, temperature=temperature, json_mode=json_mode
                )
                usage = response.get("usage") or {}
                if self.repo is not None:
                    self.repo.log_cloud_usage(
                        provider="cloud",
                        model=chosen_model,
                        task=task,
                        prompt_chars=sum(len(m.get("content", "")) for m in messages),
                        response_chars=len(response["content"]),
                    )
                del usage
            else:
                ollama = self.ollama()
                self._current_provider = ollama
                response = ollama.chat(
                    chosen_model,
                    messages,
                    temperature=temperature,
                    num_ctx=num_ctx,
                    json_mode=json_mode,
                    think=think,
                    timeout=timeout,
                    cancel_event=cancel_event,
                    on_token=on_token,
                )
            text = response["content"]
            actual_model = response.get("model") or chosen_model
        finally:
            self._current_provider = None
            self._lock.release()

        if use_cache and self.repo is not None and text:
            try:
                self.repo.cache_put(key, task, actual_model, text)
            except Exception:
                pass
        return AIResult(text=text, task=task, model=actual_model, provider=provider_name)

    def clear_cache(self) -> None:
        if self.repo is not None:
            self.repo.cache_clear()
