"""ارائه‌دهنده سازگار با OpenAI برای APIهای ابری (اختیاری و پیش‌فرض خاموش)."""
from __future__ import annotations

import json
import socket
import urllib.error
import urllib.request

from .ollama import AIError


class CloudProvider:
    def __init__(self, base_url: str, api_key: str, timeout: float = 120.0):
        self.base_url = (base_url or "").rstrip("/")
        self.api_key = api_key or ""
        self.timeout = timeout

    def chat(
        self,
        model: str,
        messages: list[dict[str, str]],
        *,
        temperature: float = 0.3,
        json_mode: bool = False,
    ) -> dict:
        if not self.base_url:
            raise AIError("نشانی سرویس ابری در تنظیمات مشخص نشده است.")
        if not self.api_key:
            raise AIError("کلید API سرویس ابری در تنظیمات ثبت نشده است.")
        if not model:
            raise AIError("نام مدل سرویس ابری در تنظیمات مشخص نشده است.")
        body: dict = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
        }
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        request = urllib.request.Request(
            self.base_url + "/chat/completions",
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                raw = exc.read().decode("utf-8", errors="replace")
                try:
                    detail = json.loads(raw).get("error", {}).get("message", raw)[:300]
                except Exception:
                    detail = raw[:300]
            except Exception:
                pass
            raise AIError(f"سرویس ابری خطای HTTP {exc.code} داد: {detail}") from exc
        except (urllib.error.URLError, socket.timeout, OSError) as exc:
            raise AIError("اتصال به سرویس ابری برقرار نشد. اتصال اینترنت و نشانی سرویس را بررسی کنید.") from exc
        except ValueError as exc:
            raise AIError("پاسخ نامعتبر از سرویس ابری دریافت شد.") from exc
        try:
            content = data["choices"][0]["message"]["content"] or ""
        except (KeyError, IndexError, TypeError) as exc:
            raise AIError("ساختار پاسخ سرویس ابری قابل خواندن نبود.") from exc
        content = content.strip()
        if not content:
            raise AIError("پاسخ خالی از سرویس ابری دریافت شد.")
        return {
            "content": content,
            "thinking": "",
            "model": data.get("model") or model,
            "done_reason": data["choices"][0].get("finish_reason"),
            "usage": data.get("usage") or {},
        }
