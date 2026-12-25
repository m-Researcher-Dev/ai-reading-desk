"""ارتباط با Ollama از طریق REST API محلی. هیچ مدلی دانلود نمی‌شود."""
from __future__ import annotations

import json
import socket
import threading
import urllib.error
import urllib.request
from typing import Any, Callable


class AIError(Exception):
    """خطای قابل نمایش به کاربر."""


class CancelledError(Exception):
    """درخواست توسط کاربر لغو شد."""


class OllamaProvider:
    def __init__(self, host: str = "http://127.0.0.1:11434"):
        self.host = host.rstrip("/") or "http://127.0.0.1:11434"
        self._lock = threading.Lock()
        self._response: Any = None
        self._aborted = False

    # -------------------------------------------------------------- discovery
    def _get_json(self, path: str, timeout: float) -> dict[str, Any]:
        url = self.host + path
        try:
            with urllib.request.urlopen(url, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except (urllib.error.URLError, socket.timeout, OSError) as exc:
            raise AIError(
                "اتصال به Ollama برقرار نشد. مطمئن شوید Ollama در حال اجراست (ollama serve) و نشانی آن در تنظیمات درست است."
            ) from exc
        except ValueError as exc:
            raise AIError("پاسخ نامعتبر از Ollama دریافت شد.") from exc

    def health(self, timeout: float = 2.0) -> bool:
        try:
            self._get_json("/api/tags", timeout)
            return True
        except AIError:
            return False

    def list_models(self, timeout: float = 3.0) -> list[dict[str, Any]]:
        data = self._get_json("/api/tags", timeout)
        models = data.get("models") or []
        return [m for m in models if isinstance(m, dict)]

    def pull(
        self,
        model: str,
        *,
        on_progress: Callable[[dict[str, Any]], None] | None = None,
        cancel_event: threading.Event | None = None,
        timeout: float = 120.0,
    ) -> None:
        """دانلود مدل از رجیستری (Hugging Face یا کتابخانه Ollama). فقط با درخواست کاربر صدا زده می‌شود."""
        request = urllib.request.Request(
            self.host + "/api/pull",
            data=json.dumps({"model": model, "stream": True}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                while True:
                    if cancel_event is not None and cancel_event.is_set():
                        raise CancelledError()
                    raw = response.readline()
                    if not raw:
                        break
                    line = raw.decode("utf-8", errors="replace").strip()
                    if not line:
                        continue
                    try:
                        chunk = json.loads(line)
                    except ValueError:
                        continue
                    if "error" in chunk:
                        raise AIError(f"خطای Ollama در دانلود مدل: {chunk['error']}")
                    if on_progress is not None:
                        try:
                            on_progress(chunk)
                        except Exception:
                            pass
                    if str(chunk.get("status") or "").lower() == "success":
                        return
        except CancelledError:
            raise
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                detail = exc.read().decode("utf-8", errors="replace")[:300]
            except Exception:
                pass
            raise AIError(f"Ollama خطای HTTP {exc.code} در دانلود مدل داد: {detail}") from exc
        except (urllib.error.URLError, socket.timeout, OSError) as exc:
            raise AIError("ارتباط با Ollama هنگام دانلود مدل قطع شد.") from exc

    # ------------------------------------------------------------- generation
    def abort(self) -> None:
        with self._lock:
            self._aborted = True
            response = self._response
        if response is not None:
            try:
                response.close()
            except Exception:
                pass

    def _reset(self) -> None:
        with self._lock:
            self._aborted = False
            self._response = None

    def chat(
        self,
        model: str,
        messages: list[dict[str, str]],
        *,
        temperature: float = 0.3,
        num_ctx: int = 8192,
        json_mode: bool = False,
        think: bool | None = None,
        options: dict[str, Any] | None = None,
        timeout: float = 300.0,
        cancel_event: threading.Event | None = None,
        on_token: Callable[[str], None] | None = None,
    ) -> dict[str, Any]:
        """درخواست Chat به صورت Streaming تا امکان لغو و نمایش وضعیت وجود داشته باشد."""
        merged_options: dict[str, Any] = {"temperature": temperature, "num_ctx": num_ctx}
        if options:
            merged_options.update({k: v for k, v in options.items() if v is not None})
        body: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "stream": True,
            "options": merged_options,
        }
        if json_mode:
            body["format"] = "json"
        if think is not None:
            body["think"] = think

        request = urllib.request.Request(
            self.host + "/api/chat",
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        self._reset()
        content_parts: list[str] = []
        thinking_parts: list[str] = []
        done_reason = None
        model_name = model
        response = None
        try:
            response = urllib.request.urlopen(request, timeout=timeout)
            with self._lock:
                self._response = response
            while True:
                if cancel_event is not None and cancel_event.is_set():
                    raise CancelledError()
                try:
                    raw = response.readline()
                except (socket.timeout, TimeoutError) as exc:
                    raise AIError("پاسخ Ollama بیش از حد طول کشید (Timeout).") from exc
                if not raw:
                    break
                line = raw.decode("utf-8", errors="replace").strip()
                if not line:
                    continue
                try:
                    chunk = json.loads(line)
                except ValueError:
                    continue
                if "error" in chunk:
                    raise AIError(f"خطای Ollama: {chunk['error']}")
                message = chunk.get("message") or {}
                piece = message.get("content") or ""
                if piece:
                    content_parts.append(piece)
                    if on_token is not None:
                        try:
                            on_token(piece)
                        except Exception:
                            pass
                thinking = message.get("thinking")
                if thinking:
                    thinking_parts.append(thinking)
                model_name = chunk.get("model") or model_name
                if chunk.get("done"):
                    done_reason = chunk.get("done_reason")
                    break
        except CancelledError:
            raise
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                detail = exc.read().decode("utf-8", errors="replace")[:400]
            except Exception:
                pass
            if exc.code == 404:
                raise AIError(f"مدل «{model}» در Ollama پیدا نشد: {detail}") from exc
            raise AIError(f"Ollama خطای HTTP {exc.code} داد: {detail}") from exc
        except (urllib.error.URLError, ConnectionError, OSError) as exc:
            with self._lock:
                aborted = self._aborted
            if aborted or (cancel_event is not None and cancel_event.is_set()):
                raise CancelledError() from exc
            raise AIError(
                "ارتباط با Ollama قطع شد یا برقرار نشد. بررسی کنید سرویس Ollama فعال باشد."
            ) from exc
        finally:
            with self._lock:
                if self._response is response:
                    self._response = None
            if response is not None:
                try:
                    response.close()
                except Exception:
                    pass

        content = "".join(content_parts).strip()
        if not content and thinking_parts:
            # برخی مدل‌ها کل پاسخ را در بخش thinking می‌گذارند؛ فقط به عنوان آخرین راه‌حل.
            content = "".join(thinking_parts).strip()
        if not content:
            raise AIError("پاسخ خالی از مدل دریافت شد. دوباره تلاش کنید یا مدل دیگری انتخاب کنید.")
        return {
            "content": content,
            "thinking": "".join(thinking_parts),
            "model": model_name,
            "done_reason": done_reason,
        }
