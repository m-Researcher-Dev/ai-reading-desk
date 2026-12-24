"""ابزارهای مشترک تست‌ها."""
from __future__ import annotations

import os
import sys
import zipfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.context import AppContext  # noqa: E402


@pytest.fixture
def ctx(tmp_path):
    context = AppContext(data_dir=tmp_path / "data", export_dir=tmp_path / "exports")
    yield context
    context.close()


def make_english_pdf(path: Path) -> Path:
    import pymupdf as fitz

    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((56, 64), "1 Introduction to Learning Systems", fontsize=18, fontname="helv")
    text = (
        "Machine learning attempts to distill patterns from data so that a model can generalize "
        "to unseen examples. The learning process adjusts the parameters of a function to reduce "
        "the empirical risk on the training set."
    )
    page.insert_textbox(fitz.Rect(56, 100, 540, 260), text, fontsize=11, fontname="helv", lineheight=1.35)
    page.insert_textbox(
        fitz.Rect(56, 280, 540, 380),
        "Gradient descent repeatedly updates the parameters. Generalization is important.",
        fontsize=11,
        fontname="helv",
        lineheight=1.35,
    )
    page2 = doc.new_page(width=595, height=842)
    page2.insert_text((56, 64), "2 Optimization", fontsize=18, fontname="helv")
    page2.insert_textbox(
        fitz.Rect(56, 100, 540, 220),
        "The gradient of the loss guides the algorithm toward a local minimum.",
        fontsize=11,
        fontname="helv",
    )
    doc.set_metadata({"title": "Test Book", "author": "Test Author"})
    doc.save(str(path))
    doc.close()
    return path


def make_scanned_pdf(path: Path) -> Path:
    """PDF بدون متن قابل استخراج (شبیه اسکن‌شده)."""
    import pymupdf as fitz

    doc = fitz.open()
    page = doc.new_page(width=300, height=400)
    page.draw_rect(fitz.Rect(20, 20, 280, 380), color=(0.2, 0.2, 0.2), fill=(0.9, 0.9, 0.9))
    doc.save(str(path))
    doc.close()
    return path


def make_stardict_zip(path: Path) -> Path:
    """یک بسته StarDict کوچک واقعی برای تست ورود دیکشنری می‌سازد."""
    import struct

    definitions = [
        ("distill", "<div dir='rtl'><i>[verb]</i> تقطیر کردن، عصاره‌گیری کردن</div>"),
        ("learn", "<div>یاد گرفتن، آموختن</div>"),
        ("matrix", "<div>[ریاضی] ماتریس</div>"),
        ("matrix", "<div>قالب، زمینه</div>"),
    ]
    idx = bytearray()
    dict_data = bytearray()
    for word, definition in definitions:
        raw = definition.encode("utf-8")
        offset = len(dict_data)
        dict_data.extend(raw)
        idx.extend(word.encode("utf-8") + b"\x00" + struct.pack(">II", offset, len(raw)))
    syn = bytearray()
    for alt, index in [("learned", 1), ("matrices", 2)]:
        syn.extend(alt.encode("utf-8") + b"\x00" + struct.pack(">I", index))
    ifo = (
        "StarDict's dict ifo file\nversion=2.4.2\nbookname=Test EN-FA\n"
        f"wordcount={len(definitions)}\nidxfilesize={len(idx)}\nsametypesequence=h\n"
    )
    base = "test-en-fa"
    file_map = {
        f"{base}.ifo": ifo.encode("utf-8"),
        f"{base}.idx": bytes(idx),
        f"{base}.dict": bytes(dict_data),
        f"{base}.syn": bytes(syn),
    }
    with zipfile.ZipFile(path, "w") as archive:
        for name, data in file_map.items():
            archive.writestr(name, data)
    return path


class FakeAI:
    """جایگزین AIManager برای تست سرویس‌های ترجمه و بررسی."""

    def __init__(self, responses: dict):
        self.responses = responses
        self.calls: list[dict] = []

    def run(self, task, payload, **kwargs):
        from app.ai_engine.manager import AIResult

        self.calls.append({"task": task, "payload": payload, "kwargs": kwargs})
        response = self.responses.get(task, "{}")
        if callable(response):
            response = response(payload)
        cancelled = kwargs.get("cancel_event")
        if cancelled is not None and cancelled.is_set():
            from app.ai_engine.ollama import CancelledError

            raise CancelledError()
        return AIResult(text=response, task=task, model="fake-model", provider="ollama", cached=False)

    def cancel(self):
        pass
