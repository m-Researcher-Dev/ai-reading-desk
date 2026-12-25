"""سرویس ترجمه پاراگراف و پردازش دسته‌ای صفحات."""
from __future__ import annotations

import json
import re
import threading
from datetime import datetime
from typing import Any, Callable, Iterable

from app.ai_engine.manager import AIManager
from app.ai_engine.ollama import AIError, CancelledError
from app.ai_engine.prompts import extract_json
from app.database.repositories import Repository
from app.learning.termbase import TermBase, filter_relevant
from app.settings.settings import Settings

from .engine import (
    HY_MT3,
    EngineUnavailableError,
    relevant_glossary,
)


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
    def __init__(self, ai: AIManager, repo: Repository, settings: Settings, engine=None):
        self.ai = ai
        self.repo = repo
        self.settings = settings
        # موتور مستقل ترجمه (Hy-MT3). اگر None باشد، همه ترجمه‌ها با مدل عمومی انجام می‌شود.
        self.engine = engine
        # واژه‌نامه سه‌لایه: Global < Domain < Document
        self.termbase = TermBase(repo, settings)

    def engine_status(self) -> dict[str, Any] | None:
        if self.engine is None:
            return None
        try:
            return self.engine.status()
        except Exception:
            return None

    def _provider_kind(self) -> str:
        getter = getattr(self.ai, "provider_name", None)
        try:
            return str(getter()) if callable(getter) else "ollama"
        except Exception:
            return "ollama"

    def _translate_with_engine(
        self,
        source: str,
        *,
        glossary: dict[str, str] | None,
        cancel_event: threading.Event | None,
        use_cache: bool,
    ) -> dict[str, Any]:
        style = str(self.settings.get("translation_style") or "scientific")
        target = str(self.settings.get("translation_target_lang") or "Persian")
        status = self.engine.status()
        backend = status.get("backend") or "ollama"
        model_name = str(status.get("model") or HY_MT3["ollama_model"])
        # تطبیق واژه‌نامه روی متن بدون کد/فرمول/لینک انجام می‌شود
        from .protect import visible_text

        relevant = relevant_glossary(glossary, visible_text(source))
        payload = {
            "text": source,
            "glossary": relevant,
            "style": style,
            "target_lang": target,
            "engine": HY_MT3["id"],
        }
        snapshot = {
            "style": style,
            "target": target,
            "num_ctx": int(self.settings.get("num_ctx") or HY_MT3["num_ctx"]),
            "options": HY_MT3["options"],
        }
        key = None
        if use_cache and hasattr(self.ai, "cache_key"):
            key = self.ai.cache_key("translate", payload, model_name, backend, snapshot)
            cached = self.repo.cache_get(key)
            if cached and cached.get("result"):
                raw = str(cached["result"])
                try:
                    stored = json.loads(raw)
                    translation = _str(stored.get("translation")) if isinstance(stored, dict) else raw
                    missing = stored.get("missing_protected") or [] if isinstance(stored, dict) else []
                    terms = stored.get("terms") or [] if isinstance(stored, dict) else []
                except ValueError:
                    translation, missing, terms = raw, [], []
                return {
                    "translation": translation,
                    "terms": terms,
                    "notes": "",
                    "source_text": source,
                    "model": str(cached.get("model") or model_name),
                    "cached": True,
                    "provider": backend,
                    "engine": "hy-mt3",
                    "style": style,
                    "glossary_used": len(relevant),
                    "missing_protected": missing,
                }
        data = self.engine.translate(
            source,
            style=style,
            glossary=relevant,
            target_lang=target,
            cancel_event=cancel_event,
        )
        used_terms = [
            {"english": english, "persian": persian, "note": "واژه‌نامه"}
            for english, persian in relevant.items()
        ]
        parsed: dict[str, Any] = {
            "translation": _str(data.get("translation")),
            "terms": used_terms,
            "notes": _str(data.get("notes")),
            "source_text": source,
            "model": data.get("model") or model_name,
            "cached": False,
            "provider": data.get("backend") or backend,
            "engine": "hy-mt3",
            "style": style,
            "glossary_used": len(relevant),
            "missing_protected": data.get("missing_protected") or [],
        }
        if key is not None:
            try:
                stored_text = json.dumps(
                    {
                        "translation": parsed["translation"],
                        "terms": parsed["terms"],
                        "missing_protected": parsed["missing_protected"],
                    },
                    ensure_ascii=False,
                )
                self.repo.cache_put(key, "translate", parsed["model"], stored_text)
            except Exception:
                pass
        return parsed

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
        mode = str(self.settings.get("translation_engine") or "auto")
        engine_data: dict[str, Any] | None = None
        if self.engine is not None and mode in ("auto", "hy-mt3") and self._provider_kind() != "cloud":
            try:
                engine_data = self._translate_with_engine(
                    source,
                    glossary=glossary,
                    cancel_event=cancel_event,
                    use_cache=use_cache,
                )
            except EngineUnavailableError as exc:
                if mode == "hy-mt3":
                    raise AIError(str(exc)) from exc
                # حالت خودکار: اگر Hy-MT3 نصب نباشد، مدل عمومی Ollama استفاده می‌شود.
                engine_data = None
        if engine_data is not None:
            return engine_data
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
                "engine": "general",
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
        # واژه‌نامه مؤثر سه‌لایه (Document > Domain > Global). فیلتر «فقط اصطلاحات همان متن»
        # در مسیر موتور Hy-MT3 انجام می‌شود؛ مسیر مدل عمومی واژه‌نامه کامل را می‌گیرد.
        glossary = self.termbase.resolve(book_id)
        data = self.translate_text(
            text,
            glossary=glossary,
            cancel_event=cancel_event,
            model=model,
            allow_cloud=allow_cloud,
        )
        data.setdefault("glossary_used", len(filter_relevant(glossary, text)))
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
        job_id: int | None = None,
    ) -> dict[str, Any]:
        """پردازش مرحله‌به‌مرحله قطعات. قطعات ذخیره‌شده دوباره پردازش نمی‌شوند.

        اگر job_id داده شود، وضعیت هر صفحه در processing_job_pages ثبت می‌شود
        تا پس از توقف یا بسته‌شدن برنامه قابل بازیابی و ادامه باشد.
        """
        chunks = self.build_chunks(pages)
        total = len(chunks)
        results: list[dict[str, Any]] = []
        skipped = 0
        done = 0
        failed = 0
        cancelled = False

        def stamp() -> str:
            return datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        page_stats: dict[int, dict[str, Any]] = {}
        for chunk in chunks:
            st = page_stats.setdefault(
                chunk["page"], {"total": 0, "handled": 0, "done": 0, "failed": 0, "skipped": 0, "errors": []}
            )
            st["total"] += 1
        previous_status: dict[int, str] = {}
        if job_id is not None:
            previous_status = {
                int(p["page_number"]): str(p["status"]) for p in self.repo.list_job_pages(job_id)
            }
            self.repo.update_processing_job(job_id, status="running", started_at=stamp(), error=None)

        def sync_page(page: int, status: str | None = None) -> None:
            if job_id is None:
                return
            st = page_stats[page]
            error = "; ".join(st["errors"][:3]) if st["errors"] else None
            self.repo.set_job_page_status(
                job_id,
                page,
                status or "processing",
                chunks_total=st["total"],
                chunks_done=st["done"] + st["skipped"],
                chunks_failed=st["failed"],
                translation_count=st["done"] + st["skipped"],
                error=error,
            )

        for index, chunk in enumerate(chunks):
            page = int(chunk["page"])
            if cancel_event is not None and cancel_event.is_set():
                cancelled = True
                break
            if job_id is not None and page_stats[page]["handled"] == 0:
                sync_page(page, "processing")
            existing = self.repo.find_translation(book_id, chunk["page"], chunk["text"])
            if existing and existing.get("scope") == "batch":
                skipped += 1
                st = page_stats[page]
                st["skipped"] += 1
                st["handled"] += 1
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
                if st["handled"] >= st["total"]:
                    if st["skipped"] == st["total"]:
                        sync_page(page, "completed" if previous_status.get(page) == "completed" else "skipped")
                    else:
                        sync_page(page, "completed")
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
                page_stats[page]["done"] += 1
            except CancelledError:
                cancelled = True
                break
            except (AIError, ValueError) as exc:
                failed += 1
                page_stats[page]["failed"] += 1
                page_stats[page]["errors"].append(str(exc))
                info = {
                    "index": index,
                    "page": chunk["page"],
                    "text": chunk["text"],
                    "status": "failed",
                    "error": str(exc),
                }
            except Exception as exc:  # خطای غیرمنتظره نباید کل پردازش را متوقف کند
                failed += 1
                page_stats[page]["failed"] += 1
                page_stats[page]["errors"].append(f"خطای غیرمنتظره: {exc}")
                info = {
                    "index": index,
                    "page": chunk["page"],
                    "text": chunk["text"],
                    "status": "failed",
                    "error": f"خطای غیرمنتظره: {exc}",
                }
            page_stats[page]["handled"] += 1
            results.append(info)
            if progress is not None:
                progress(index + 1, total, info)
            st = page_stats[page]
            if st["handled"] >= st["total"]:
                if st["failed"] and st["done"] + st["skipped"] == 0:
                    sync_page(page, "failed")
                elif st["failed"]:
                    # بخشی از صفحه ترجمه شد؛ با Retry فقط قطعات ناموفق دوباره ترجمه می‌شوند
                    sync_page(page, "failed")
                else:
                    sync_page(page, "completed")

        # صفحه‌هایی که وسط کار ماندند در انتظار ادامه می‌مانند
        for page, st in page_stats.items():
            if st["handled"] < st["total"]:
                sync_page(page, "pending")

        summary_pages: list[dict[str, Any]] = []
        if job_id is not None:
            if cancelled:
                self.repo.update_processing_job(job_id, status="cancelled", finished_at=stamp())
            elif failed:
                self.repo.update_processing_job(
                    job_id,
                    status="failed",
                    finished_at=stamp(),
                    error=f"{failed} قطعه ناموفق بود",
                )
            else:
                self.repo.update_processing_job(job_id, status="completed", finished_at=stamp(), error=None)
            summary_pages = self.repo.list_job_pages(job_id)
        return {
            "total": total,
            "processed": len(results),
            "done": done,
            "skipped": skipped,
            "failed": failed,
            "cancelled": cancelled,
            "results": results,
            "job_id": job_id,
            "pages": summary_pages,
        }
