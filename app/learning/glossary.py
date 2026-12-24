"""سرویس واژه‌نامه تخصصی هر کتاب و خروجی‌های CSV/Markdown."""
from __future__ import annotations

import csv
import threading
from pathlib import Path
from typing import Any

from app.ai_engine.manager import AIManager
from app.ai_engine.prompts import extract_json
from app.database.repositories import Repository
from app.dictionary.ipa import lookup_ipa

STATUS_LABELS = {"new": "جدید", "learning": "در حال یادگیری", "learned": "یادگرفته‌شده"}


def _str(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ("" if value is None else str(value).strip())


def normalize_term_data(data: Any, fallback_term: str = "") -> dict[str, str]:
    if not isinstance(data, dict):
        return {
            "english_term": fallback_term,
            "lemma": "",
            "part_of_speech": "",
            "ipa": "",
            "persian_equivalent": "",
            "definition": "",
            "example": "",
        }
    return {
        "english_term": _str(data.get("english_term") or data.get("term") or fallback_term),
        "lemma": _str(data.get("lemma")),
        "part_of_speech": _str(data.get("part_of_speech") or data.get("pos")),
        "ipa": _str(data.get("ipa")),
        "persian_equivalent": _str(data.get("persian_equivalent") or data.get("persian")),
        "definition": _str(data.get("definition")),
        "example": _str(data.get("example")),
    }


class GlossaryService:
    def __init__(self, repo: Repository):
        self.repo = repo

    def add_from_dictionary(
        self,
        book_id: int,
        word: str,
        *,
        persian_equivalent: str = "",
        definition: str = "",
        ipa: str = "",
        part_of_speech: str = "",
        example: str = "",
        context: str = "",
        page_number: int | None = None,
        lemma: str = "",
        user_notes: str = "",
    ) -> int:
        ipa_value = ipa.strip() or (lookup_ipa(lemma or word) or [""])[0]
        return self.repo.add_glossary_term(
            book_id,
            word.strip(),
            lemma=lemma.strip() or None,
            persian_equivalent=persian_equivalent.strip() or None,
            definition=definition.strip() or None,
            ipa=ipa_value or None,
            part_of_speech=part_of_speech.strip() or None,
            example=example.strip() or None,
            context=context.strip() or None,
            page_number=page_number,
            user_notes=user_notes.strip() or None,
        )

    def define_with_ai(
        self,
        ai: AIManager,
        book_id: int,
        term: str,
        context: str = "",
        *,
        cancel_event: threading.Event | None = None,
        allow_cloud: bool = False,
    ) -> dict[str, Any]:
        term = (term or "").strip()
        if not term:
            raise ValueError("اصطلاح وارد نشده است.")
        glossary = self.repo.glossary_map(book_id)
        result = ai.run(
            "glossary",
            {"term": term, "context": context or "", "glossary": glossary},
            cancel_event=cancel_event,
            allow_cloud=allow_cloud,
        )
        data = normalize_term_data(extract_json(result.text), term)
        if not data["ipa"]:
            data["ipa"] = (lookup_ipa(data["lemma"] or term) or [""])[0]
        data["model"] = result.model
        data["cached"] = result.cached
        return data

    # -------------------------------------------------------------- exports
    def export_csv(self, book_id: int, path: str | Path) -> Path:
        dest = Path(path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        terms = self.repo.list_glossary(book_id)
        with open(dest, "w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(
                [
                    "English Term",
                    "Lemma",
                    "Persian Equivalent",
                    "Definition",
                    "IPA",
                    "Part of Speech",
                    "Example",
                    "Context",
                    "Page Number",
                    "Learning Status",
                    "User Notes",
                ]
            )
            for t in terms:
                writer.writerow(
                    [
                        t.get("english_term") or "",
                        t.get("lemma") or "",
                        t.get("persian_equivalent") or "",
                        t.get("definition") or "",
                        t.get("ipa") or "",
                        t.get("part_of_speech") or "",
                        t.get("example") or "",
                        t.get("context") or "",
                        t.get("page_number") if t.get("page_number") is not None else "",
                        STATUS_LABELS.get(t.get("learning_status") or "new", t.get("learning_status") or ""),
                        t.get("user_notes") or "",
                    ]
                )
        return dest

    @staticmethod
    def terms_to_markdown(terms: list[dict[str, Any]]) -> str:
        lines = [
            "# واژه‌نامه تخصصی کتاب",
            "",
            "| English Term | Persian Equivalent | Part of Speech | IPA | Status | Page |",
            "|---|---|---|---|---|---|",
        ]
        for t in terms:
            esc = lambda v: str(v or "").replace("|", "\\|").replace("\n", " ")  # noqa: E731
            lines.append(
                "| {en} | {fa} | {pos} | {ipa} | {status} | {page} |".format(
                    en=esc(t.get("english_term")),
                    fa=esc(t.get("persian_equivalent")),
                    pos=esc(t.get("part_of_speech")),
                    ipa=esc(t.get("ipa")),
                    status=esc(STATUS_LABELS.get(t.get("learning_status") or "new")),
                    page=esc(t.get("page_number") if t.get("page_number") is not None else ""),
                )
            )
        lines.append("")
        lines.append("## Definitions")
        lines.append("")
        for t in terms:
            lines.append(f"### {t.get('english_term')}")
            lines.append("")
            if t.get("persian_equivalent"):
                lines.append(f"- **معادل فارسی:** {t.get('persian_equivalent')}")
            if t.get("definition"):
                lines.append(f"- **Definition:** {t.get('definition')}")
            if t.get("example"):
                lines.append(f"- **Example:** {t.get('example')}")
            if t.get("context"):
                lines.append(f"- **Context:** {t.get('context')}")
            if t.get("user_notes"):
                lines.append(f"- **یادداشت کاربر:** {t.get('user_notes')}")
            if t.get("page_number") is not None:
                lines.append(f"- **صفحه:** {t.get('page_number')}")
            lines.append("")
        return "\n".join(lines).strip() + "\n"

    def export_markdown(self, book_id: int, path: str | Path) -> Path:
        dest = Path(path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        terms = self.repo.list_glossary(book_id)
        dest.write_text(self.terms_to_markdown(terms), encoding="utf-8")
        return dest
