"""اجرای کارهای طولانی در Thread جداگانه تا رابط کاربری Freeze نشود."""
from __future__ import annotations

import threading
from typing import Any, Callable

from PySide6.QtCore import QThread, Signal

from app.ai_engine.ollama import AIError, CancelledError


class Worker(QThread):
    """تابع fn را در Thread اجرا می‌کند. fn یک Worker می‌گیرد و می‌تواند از cancel_event،
    progress.emit، token.emit و succeeded/failed استفاده کند.
    """

    succeeded = Signal(object)
    failed = Signal(str)
    cancelled = Signal()
    progress = Signal(object)
    token = Signal(str)

    def __init__(self, fn: Callable[["Worker"], Any], parent=None):
        super().__init__(parent)
        self.fn = fn
        self.cancel_event = threading.Event()
        self._on_cancel: Callable[[], None] | None = None

    def set_cancel_hook(self, hook: Callable[[], None]) -> None:
        self._on_cancel = hook

    def cancel(self) -> None:
        self.cancel_event.set()
        if self._on_cancel is not None:
            try:
                self._on_cancel()
            except Exception:
                pass

    def run(self) -> None:  # noqa: D401
        try:
            result = self.fn(self)
        except CancelledError:
            self.cancelled.emit()
            return
        except AIError as exc:
            if self.cancel_event.is_set():
                self.cancelled.emit()
            else:
                self.failed.emit(str(exc))
            return
        except Exception as exc:
            if self.cancel_event.is_set():
                self.cancelled.emit()
            else:
                self.failed.emit(str(exc) or exc.__class__.__name__)
            return
        if self.cancel_event.is_set():
            self.cancelled.emit()
        else:
            self.succeeded.emit(result)
