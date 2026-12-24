"""بسته دیکشنری آزاد و قابل دانلود اختیاری (English-Persian Dictionary v3.1، مجوز MIT).

برنامه به صورت خودکار چیزی دانلود نمی‌کند. کاربر باید منبع، حجم و مجوز را ببیند و تأیید کند.
"""
from __future__ import annotations

import hashlib
import threading
import urllib.request
from pathlib import Path
from typing import Callable

BUNDLED_PACKAGE = {
    "name": "English-Persian Dictionary v3.1",
    "version": "3.1",
    "license": "MIT",
    "source_url": "https://github.com/shahabahreini/English-Persian-Dictionary",
    "download_url": "https://github.com/shahabahreini/English-Persian-Dictionary/releases/download/v3.1.0/English-Persian-v3.1-stardict.zip",
    "size_bytes": 5718090,
    "sha256": "07ad14905d7ea7f515447655a276d919979ba0e3d718888ea0b5fbd6a435a3f8",
    "format": "StarDict (zip)",
    "entry_count": 164524,
    "provenance": (
        "برگرفته از English-Persian Dictionary v2.4 اثر H. Yazdani / hossein1376 (MIT) و بازنگری و گسترش‌یافته "
        "توسط shahabahreini (MIT). بخشی از معانی جدید با مدل زبانی نوشته شده و توسط ویراستار انسانی بازبینی نشده است."
    ),
}


class DownloadError(Exception):
    pass


def download_package(
    destination: str | Path,
    progress: Callable[[int, int], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> Path:
    dest = Path(destination)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    request = urllib.request.Request(
        BUNDLED_PACKAGE["download_url"], headers={"User-Agent": "AI-Reading-Desk/1.0"}
    )
    digest = hashlib.sha256()
    try:
        with urllib.request.urlopen(request, timeout=30) as resp, open(tmp, "wb") as handle:
            total = int(resp.headers.get("Content-Length") or BUNDLED_PACKAGE["size_bytes"])
            done = 0
            while True:
                if cancel_event is not None and cancel_event.is_set():
                    raise DownloadError("دانلود لغو شد.")
                chunk = resp.read(65536)
                if not chunk:
                    break
                handle.write(chunk)
                digest.update(chunk)
                done += len(chunk)
                if progress is not None:
                    progress(done, total)
    except DownloadError:
        if tmp.exists():
            tmp.unlink()
        raise
    except Exception as exc:
        if tmp.exists():
            tmp.unlink()
        raise DownloadError(f"دانلود ناموفق بود: {exc}") from exc
    if digest.hexdigest() != BUNDLED_PACKAGE["sha256"]:
        tmp.unlink(missing_ok=True)
        raise DownloadError("فایل دانلودشده با اثر انگشت SHA-256 مورد انتظار مطابقت ندارد.")
    tmp.replace(dest)
    return dest
