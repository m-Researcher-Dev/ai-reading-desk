"""رمزنگاری کلیدهای API با Windows DPAPI.

کلید API هرگز به‌صورت متن ساده در کد یا دیتابیس ذخیره نمی‌شود.
در ویندوز از CryptProtectData استفاده می‌کنیم تا فقط همان کاربر ویندوز بتواند آن را بخواند.
"""
from __future__ import annotations

import base64
import ctypes
import sys
from ctypes import wintypes


class SecretError(Exception):
    pass


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _make_blob(data: bytes):
    buffer = ctypes.create_string_buffer(data, len(data))
    blob = _DATA_BLOB(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)))
    return blob, buffer


def _read_blob(blob: _DATA_BLOB) -> bytes:
    try:
        return ctypes.string_at(blob.pbData, blob.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(blob.pbData)


def protect(text: str) -> str:
    """متن را رمز می‌کند و یک رشته base64 برمی‌گرداند."""
    if not text:
        return ""
    data = text.encode("utf-8")
    if sys.platform != "win32":
        # روی سیستم‌های غیر ویندوزی فقط base64 (بدون امنیت اضافه) تا برنامه از کار نیفتد.
        return "b64:" + base64.b64encode(data).decode("ascii")
    try:
        blob_in, _buf = _make_blob(data)
        blob_out = _DATA_BLOB()
        ok = ctypes.windll.crypt32.CryptProtectData(
            ctypes.byref(blob_in), "AI Reading Desk", None, None, None, 0, ctypes.byref(blob_out)
        )
        if not ok:
            raise SecretError("CryptProtectData ناموفق بود")
        return "dpapi:" + base64.b64encode(_read_blob(blob_out)).decode("ascii")
    except OSError as exc:
        raise SecretError(f"رمزنگاری کلید ناموفق بود: {exc}") from exc


def unprotect(value: str) -> str:
    """رشته ذخیره‌شده را به متن اصلی برمی‌گرداند."""
    if not value:
        return ""
    try:
        if value.startswith("b64:"):
            return base64.b64decode(value[4:]).decode("utf-8")
        if value.startswith("dpapi:"):
            if sys.platform != "win32":
                raise SecretError("رمزنگاری DPAPI فقط در ویندوز قابل خواندن است")
            raw = base64.b64decode(value[6:])
            blob_in, _buf = _make_blob(raw)
            blob_out = _DATA_BLOB()
            ok = ctypes.windll.crypt32.CryptUnprotectData(
                ctypes.byref(blob_in), None, None, None, None, 0, ctypes.byref(blob_out)
            )
            if not ok:
                raise SecretError("CryptUnprotectData ناموفق بود")
            return _read_blob(blob_out).decode("utf-8")
    except Exception as exc:
        raise SecretError(f"بازگشایی کلید ناموفق بود: {exc}") from exc
    raise SecretError("قالب کلید ذخیره‌شده ناشناخته است")
