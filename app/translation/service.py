"""سرویس ترجمه پاراگراف و پردازش دسته‌ای صفحات."""
from __future__ import annotations

import json
import re
import threading
from typing import Any, Callable, Iterable

from app.ai_engine.manager import AIManager
from app.ai_engine.ollama import AIError, CancelledError
from app.ai_engine.prompts import extract_json
from app.database.repositories import Repository
from app.settings.settings import Settings


def _str(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ("" if value is None else str(value).strip())


def normalize_translation(data: Any, raw_text: str) -> dict[str, Any]:
    """ساختار خروجی مدل را به شکل امن تبدیل می‌کند. اگر JSON نبود، متن خام به عنوان ترجمه نگه داشته می‌شود."""
    if isinstance(data, dict) and _str(data.get("translation")):
        terms_out: list[dict[str, str]] = []
        raw_terms = data.get("terms")
        if isinstance(raw_terms, list):
            for item in raw_terms:
                if isinstance(item, dict):
                    english = _str(item.get("english") or item.get("en") or item.get("term"))
                    persian = _str(item.get("persian") or item.get("fa") or item.get("equivalent"))
                    note = _str(item.get("note") or item.get("notes"))
                    if english or persian:
                        terms_out.append({"english": english, "persian": persian, "note": note})
                elif isinstance(item, str) and item.strip():
                    terms_out.append({"english": item.strip(), "persian": "", "note": ""})
        notes = data.get("notes")
        if isinstance(notes, list):
            notes = "\n".join(_str(n) for n in notes if _str(n))
        return {
            "translation": _str(data.get("translation")),
            "terms": terms_out,
            "notes": _str(notes),
        }
    return {"translation": _str(raw_text), "terms": [], "notes": ""}


def split_long_paragraph(paragraph: str, max_chars: int) -> list[str]:
    sentences = re.split(r"(?<=[.!?؟])\s+", paragraph)
    chunks: list[str] = []
    current = ""
    for sentence in sentences:
        if len(sentence) > max_chars:
            if current:
                chunks.append(current.strip())
                current = ""
            for i in range(0, len(sentence), max_chars):
                chunks.append(sentence[i : i + max_chars].strip())
            continue
        if current and len(current) + 1 + len(sentence) > max_chars:
            chunks.append(current.strip())
            current = sentence
        else:
            current = f"{current} {sentence}".strip() if current else sentence
    if current.strip():
        chunks.append(current.strip())
    return [c for c in chunks if c]


def split_text_into_chunks(text: str, max_chars: int = 1800) -> list[str]:
    """متن را بر اساس پاراگراف به قطعات منطقی کوچک‌تر از max_chars تقسیم می‌کند."""
    max_chars = max(300, int(max_chars))
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n|\n", text or "") if p.strip()]
    chunks: list[str] = []
    current = ""
    for paragraph in paragraphs:
        pieces = (
            split_long_paragraph(paragraph, max_chars)
            if len(paragraph) > max_chars
            else [paragraph]
        )
        for piece in pieces:
            if current and len(current) + 2 + len(piece) > max_chars:
                chunks.append(current.strip())
                current = piece
            else:
                current = f"{current}\n\n{piece}".strip() if current else piece
    if current.strip():
        chunks.append(current.strip())
    return chunks


class TranslationService:
    def __init__(self, ai: AIManager, repo: Repository, settings: Settings):
        self.ai = ai
        self.repo = repo
        self.settings = settings

    def translate_text(
        self,
        text: str,
        *,
        glossary: dict[str, str] | None = None,
        cancel_event: threading.Event | None = None,
        model: str | None = None,
        allow_cloud: bool = False,
        use_cache: bool = True,
    ) -> dict[str, Any]:
        source = (text or "").strip()
        if not source:
            raise ValueError("متنی برای ترجمه انتخاب نشده است.")
        result = self.ai.run(
            "translate",
            {"text": source, "glossary": glossary or {}},
            model=model,
            allow_cloud=allow_cloud,
            cancel_event=cancel_event,
            use_cache=use_cache,
        )
        parsed = normalize_translation(extract_json(result.text), result.text)
        parsed.update(
            {
                "source_text": source,
                "model": result.model,
                "cached": result.cached,
                "provider": result.provider,
            }
        )
        return parsed

    def translate_selection(
        self,
        book_id: int,
        page_number: int | None,
        text: str,
        *,
        cancel_event: threading.Event | None = None,
        model: str | None = None,
        allow_cloud: bool = False,
    ) -> dict[str, Any]:
        glossary = self.repo.glossary_map(book_id)
        data = self.translate_text(
            text,
            glossary=glossary,
            cancel_event=cancel_event,
            model=model,
            allow_cloud=allow_cloud,
        )
        data["glossary_used"] = len(glossary)
        data["book_id"] = book_id
        data["page_number"] = page_number
        return data

    def save(
        self,
        book_id: int,
        page_number: int | None,
        data: dict[str, Any],
        *,
        scope: str = "selection",
        chapter: str | None = None,
    ) -> int:
        return self.repo.add_translation(
            book_id=book_id,
            page_number=page_number,
            source_text=_str(data.get("source_text")),
            translation=_str(data.get("translation")),
            terms_json=json.dumps(data.get("terms") or [], ensure_ascii=False),
            notes=_str(data.get("notes")) or None,
            scope=scope,
            chapter=chapter,
            model=data.get("model"),
        )

    # --------------------------------------------------------------- batch
    def build_chunks(
        self, pages: Iterable[tuple[int, str]], max_chars: int | None = None
    ) -> list[dict[str, Any]]:
        limit = int(max_chars or self.settings.get("max_chunk_chars") or 1800)
        chunks: list[dict[str, Any]] = []
        for page_number, text in pages:
            for piece in split_text_into_chunks(text, limit):
                chunks.append({"page": page_number, "text": piece})
        return chunks

    def batch_translate(
        self,
        book_id: int,
        pages: Iterable[tuple[int, str]],
        *,
        progress: Callable[[int, int, dict[str, Any]], None] | None = None,
        cancel_event: threading.Event | None = None,
        model: str | None = None,
        allow_cloud: bool = False,
    ) -> dict[str, Any]:
        """پردازش مرحله‌به‌مرحله قطعات. قطعات ذخیره‌شده دوباره پردازش نمی‌شوند."""
        chunks = self.build_chunks(pages)
        total = len(chunks)
        results: list[dict[str, Any]] = []
        skipped = 0
        done = 0
        failed = 0
        cancelled = False
        for index, chunk in enumerate(chunks):
            if cancel_event is not None and cancel_event.is_set():
                cancelled = True
                break
            existing = self.repo.find_translation(book_id, chunk["page"], chunk["text"])
            if existing and existing.get("scope") == "batch":
                skipped += 1
                info = {
                    "index": index,
                    "page": chunk["page"],
                    "text": chunk["text"],
                    "status": "skipped",
                    "id": existing["id"],
                    "translation": existing["translation"],
                }
                results.append(info)
                if progress is not None:
                    progress(index + 1, total, info)
                continue
            try:
                data = self.translate_selection(
                    book_id,
                    chunk["page"],
                    chunk["text"],
                    cancel_event=cancel_event,
                    model=model,
                    allow_cloud=allow_cloud,
                )
                translation_id = self.save(
                    book_id, chunk["page"], data, scope="batch"
                )
                done += 1
                info = {
                    "index": index,
                    "page": chunk["page"],
                    "text": chunk["text"],
                    "status": "done",
                    "id": translation_id,
                    "translation": data["translation"],
                    "cached": data.get("cached", False),
                }
            except CancelledError:
                cancelled = True
                break
            except (AIError, ValueError) as exc:
                failed += 1
                info = {
                    "index": index,
                    "page": chunk["page"],
                    "text": chunk["text"],
                    "status": "failed",
                    "error": str(exc),
                }
            except Exception as exc:  # خطای غیرمنتظره نباید کل پردازش را متوقف کند
                failed += 1
                info = {
                    "index": index,
                    "page": chunk["page"],
                    "text": chunk["text"],
                    "status": "failed",
                    "error": f"خطای غیرمنتظره: {exc}",
                }
            results.append(info)
            if progress is not None:
                progress(index + 1, total, info)
        return {
            "total": total,
            "processed": len(results),
            "done": done,
            "skipped": skipped,
            "failed": failed,
            "cancelled": cancelled,
            "results": results,
        }
