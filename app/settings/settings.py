"""تنظیمات برنامه. مقادیر در جدول settings دیتابیس SQLite ذخیره می‌شوند."""
from __future__ import annotations

import os
from typing import Any

from app.core.paths import exports_dir
from app.database.repositories import Repository

DEFAULTS: dict[str, Any] = {
    "theme": "light",
    "font_size": 13,
    "ollama_host": "http://127.0.0.1:11434",
    "default_model": "",
    "translation_engine": "auto",
    "translation_backend": "auto",
    "translation_style": "scientific",
    "translation_target_lang": "Persian",
    "llama_cpp_url": "http://127.0.0.1:8080",
    "ai_provider": "ollama",
    "ai_timeout": 300,
    "cloud_enabled": False,
    "cloud_base_url": "https://api.openai.com/v1",
    "cloud_model": "",
    "cloud_api_key": "",
    "auto_ai_dictionary": False,
    "tts_engine": "auto",
    "tts_voice_en": "en-us-f",
    "tts_voice_fa": "fa",
    "tts_backend": "auto",
    "online_pronunciation": False,
    "max_chunk_chars": 1800,
    "num_ctx": 8192,
    "panel_width": 400,
    "export_dir": "",
}


class Settings:
    def __init__(self, repo: Repository):
        self.repo = repo

    def get(self, key: str, default: Any = None) -> Any:
        fallback = DEFAULTS.get(key, default)
        value = self.repo.get_setting(key, fallback)
        return fallback if value is None else value

    def set(self, key: str, value: Any) -> None:
        self.repo.set_setting(key, value)

    def export_dir(self) -> str:
        value = str(self.get("export_dir") or "").strip()
        if value:
            os.makedirs(value, exist_ok=True)
            return value
        return str(exports_dir())

    def cloud_api_key(self) -> str:
        from app.core.secrets import unprotect

        try:
            return unprotect(str(self.get("cloud_api_key") or ""))
        except Exception:
            return ""

    def set_cloud_api_key(self, key: str) -> None:
        from app.core.secrets import protect

        self.set("cloud_api_key", protect(key.strip()) if key.strip() else "")
