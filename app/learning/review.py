"""بررسی ترجمه شخصی کاربر (My Translation) با هوش مصنوعی."""
from __future__ import annotations

import json
import threading
from typing import Any

from app.ai_engine.manager import AIManager
from app.ai_engine.prompts import extract_json
from app.database.repositories import Repository
from app.settings.settings import Settings

VERDICT_LABELS = {
    "correct": "درست",
    "correct_different_wording": "درست، با عبارت‌بندی متفاوت",
    "acceptable_unnatural": "قابل قبول ولی غیرطبیعی",
    "incomplete": "ناقص",
    "wrong": "عمدتاً اشتباه",
}

ERROR_TYPE_LABELS = {
    "meaning": "کلمه اشتباه فهمیده شده",
    "terminology": "اصطلاح تخصصی اشتباه",
    "omission": "بخش حذف‌شده",
    "addition": "اضافه‌کردن مطلب",
    "grammar": "دستور و ساختار",
    "structure": "ساختار جمله اشتباه درک شده",
    "style": "سبک غیرطبیعی",
}


def _str(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ("" if value is None else str(value).strip())


def normalize_review(data: Any, raw_text: str) -> dict[str, Any]:
    if not isinstance(data, dict):
        return {
            "verdict": "incomplete",
            "verdict_fa": VERDICT_LABELS["incomplete"],
            "overall_feedback": _str(raw_text),
            "correct_parts": [],
            "errors": [],
            "suggested_translation": "",
            "encouragement": "",
            "raw": True,
        }
    verdict = _str(data.get("verdict")).lower()
    if verdict not in VERDICT_LABELS:
        verdict = "incomplete"
    correct_parts = data.get("correct_parts") or []
    if not isinstance(correct_parts, list):
        correct_parts = [correct_parts] if correct_parts else []
    correct_parts = [_str(p) for p in correct_parts if _str(p)]

    errors: list[dict[str, str]] = []
    raw_errors = data.get("errors")
    if isinstance(raw_errors, list):
        for item in raw_errors:
            if not isinstance(item, dict):
                continue
            err_type = _str(item.get("type")).lower()
            if err_type not in ERROR_TYPE_LABELS:
                err_type = "meaning" if not err_type else err_type
            error = {
                "type": err_type,
                "type_fa": ERROR_TYPE_LABELS.get(err_type, err_type),
                "source": _str(item.get("source")),
                "user_text": _str(item.get("user_text")),
                "suggested_text": _str(item.get("suggested_text") or item.get("suggestion")),
                "explanation": _str(item.get("explanation")),
            }
            if any(v for k, v in error.items() if k != "type_fa"):
                errors.append(error)

    return {
        "verdict": verdict,
        "verdict_fa": _str(data.get("verdict_fa")) or VERDICT_LABELS[verdict],
        "overall_feedback": _str(data.get("overall_feedback")),
        "correct_parts": correct_parts,
        "errors": errors,
        "suggested_translation": _str(data.get("suggested_translation")),
        "encouragement": _str(data.get("encouragement")),
        "raw": False,
    }


class ReviewService:
    def __init__(self, ai: AIManager, repo: Repository, settings: Settings):
        self.ai = ai
        self.repo = repo
        self.settings = settings

    def check(
        self,
        source_text: str,
        user_translation: str,
        *,
        glossary: dict[str, str] | None = None,
        cancel_event: threading.Event | None = None,
        model: str | None = None,
        allow_cloud: bool = False,
    ) -> dict[str, Any]:
        source = (source_text or "").strip()
        user_text = (user_translation or "").strip()
        if not source:
            raise ValueError("متن انگلیسی برای بررسی وجود ندارد.")
        if not user_text:
            raise ValueError("ابتدا ترجمه خودتان را بنویسید.")
        result = self.ai.run(
            "review_translation",
            {"source_text": source, "user_translation": user_text, "glossary": glossary or {}},
            model=model,
            allow_cloud=allow_cloud,
            cancel_event=cancel_event,
        )
        parsed = normalize_review(extract_json(result.text), result.text)
        parsed.update(
            {
                "source_text": source,
                "user_translation": user_text,
                "model": result.model,
                "cached": result.cached,
            }
        )
        return parsed

    def review_for_book(
        self,
        book_id: int,
        source_text: str,
        user_translation: str,
        **kwargs: Any,
    ) -> dict[str, Any]:
        glossary = self.repo.glossary_map(book_id)
        data = self.check(source_text, user_translation, glossary=glossary, **kwargs)
        data["glossary_used"] = len(glossary)
        return data

    def save(
        self,
        book_id: int,
        page_number: int | None,
        source_text: str,
        original_translation: str,
        data: dict[str, Any],
    ) -> int:
        """نسخه اولیه کاربر، نسخه اصلاح‌شده (پیشنهادی) و نتیجه بررسی هر دو ذخیره می‌شوند."""
        user_translation_id = self.repo.add_user_translation(
            book_id, page_number, (source_text or "").strip(), (original_translation or "").strip()
        )
        revised = _str(data.get("suggested_translation"))
        status = "reviewed"
        if revised:
            self.repo.update_user_translation(
                user_translation_id, revised_translation=revised, status=status
            )
        self.repo.add_translation_review(
            user_translation_id,
            data.get("verdict"),
            json.dumps(data, ensure_ascii=False),
            data.get("model"),
        )
        return user_translation_id

    def save_revision(self, user_translation_id: int, revised_translation: str) -> None:
        self.repo.update_user_translation(
            user_translation_id, revised_translation=revised_translation.strip(), status="saved"
        )
