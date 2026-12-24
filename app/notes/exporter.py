"""خروجی Markdown سازگار با Obsidian از یادداشت‌ها، واژه‌نامه، ترجمه‌ها، خلاصه‌ها و فرمول‌ها."""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from app.database.repositories import Repository
from app.learning.glossary import STATUS_LABELS, GlossaryService
from app.settings.settings import Settings


def slugify(text: str, fallback: str = "Book") -> str:
    value = re.sub(r"[^\w\u0600-\u06FF-]+", "-", (text or "").strip(), flags=re.UNICODE)
    value = re.sub(r"-+", "-", value).strip("-")
    return value[:80] or fallback


def safe_filename(text: str, max_len: int = 60) -> str:
    value = re.sub(r'[\\/:*?"<>|\r\n]+', " ", text or "").strip()
    value = re.sub(r"\s+", "-", value).strip("-.")
    return (value[:max_len] or "untitled")


def _yaml_str(value: Any) -> str:
    text = "" if value is None else str(value)
    return '"' + text.replace('"', "'").replace("\n", " ") + '"'


def _frontmatter(fields: dict[str, Any]) -> str:
    lines = ["---"]
    for key, value in fields.items():
        if isinstance(value, (list, tuple)):
            lines.append(f"{key}: [{', '.join(_yaml_str(v) for v in value)}]")
        elif isinstance(value, (int, float)) and not isinstance(value, bool):
            lines.append(f"{key}: {value}")
        else:
            lines.append(f"{key}: {_yaml_str(value)}")
    lines.append("---")
    return "\n".join(lines) + "\n"


class ObsidianExporter:
    def __init__(self, repo: Repository, settings: Settings):
        self.repo = repo
        self.settings = settings

    def export_book(self, book_id: int) -> Path:
        book = self.repo.get_book(book_id)
        if not book:
            raise ValueError("کتاب پیدا نشد.")
        progress = self.repo.get_progress(book_id)
        title = book.get("title") or "Book"
        slug = slugify(title)
        base = Path(self.settings.export_dir()) / "Books" / slug
        dirs = {
            name: base / name
            for name in ("Notes", "Vocabulary", "Translations", "Summaries", "Formulas", "Review")
        }
        for folder in dirs.values():
            folder.mkdir(parents=True, exist_ok=True)
        for folder in dirs.values():
            keep = folder / ".gitkeep"
            if not keep.exists():
                keep.write_text("", encoding="utf-8")

        exported = {"notes": 0, "translations": 0, "summaries": 0, "formulas": 0, "glossary": 0}

        # ------------------------------------------------------------- Notes
        notes = self.repo.list_notes(book_id)
        for note in notes:
            date = (note.get("created_at") or "")[:10] or "unknown-date"
            filename = f"{date}-{safe_filename(note.get('title') or 'note')}.md"
            fm = _frontmatter(
                {
                    "title": note.get("title"),
                    "book": title,
                    "type": note.get("note_type") or "note",
                    "page": note.get("page_number") if note.get("page_number") is not None else "",
                    "created": note.get("created_at"),
                    "updated": note.get("updated_at"),
                    "tags": ["reading-desk", slugify(title).lower(), note.get("note_type") or "note"],
                }
            )
            body = f"\n# {note.get('title')}\n\n"
            if note.get("page_number") is not None:
                body += f"> صفحه {note.get('page_number')} — {title}\n\n"
            body += (note.get("content") or "").strip() + "\n"
            (dirs["Notes"] / filename).write_text(fm + body, encoding="utf-8")
            exported["notes"] += 1

        # ------------------------------------------------------ Translations
        translations = self.repo.list_translations(book_id, limit=1000)
        for index, item in enumerate(reversed(translations), start=1):
            terms: list[dict[str, Any]] = []
            try:
                terms = json.loads(item.get("terms_json") or "[]")
            except ValueError:
                terms = []
            filename = f"{index:03d}-page-{item.get('page_number') or 'x'}.md"
            fm = _frontmatter(
                {
                    "type": "translation",
                    "book": title,
                    "page": item.get("page_number") if item.get("page_number") is not None else "",
                    "scope": item.get("scope") or "selection",
                    "model": item.get("model") or "",
                    "created": item.get("created_at"),
                    "tags": ["reading-desk", "translation"],
                }
            )
            lines = [fm, "# Translation", ""]
            lines.append("## English (LTR)")
            lines.append("")
            lines.append("```text")
            lines.append((item.get("source_text") or "").strip())
            lines.append("```")
            lines.append("")
            lines.append("## ترجمه فارسی")
            lines.append("")
            lines.append((item.get("translation") or "").strip())
            lines.append("")
            if terms:
                lines.append("## اصطلاحات تخصصی")
                lines.append("")
                lines.append("| English | فارسی | توضیح |")
                lines.append("|---|---|---|")
                for term in terms:
                    if not isinstance(term, dict):
                        continue
                    esc = lambda v: str(v or "").replace("|", "\\|").replace("\n", " ")  # noqa: E731
                    lines.append(
                        f"| {esc(term.get('english'))} | {esc(term.get('persian'))} | {esc(term.get('note'))} |"
                    )
                lines.append("")
            if item.get("notes"):
                lines.append("## توضیحات")
                lines.append("")
                lines.append(str(item.get("notes")).strip())
                lines.append("")
            (dirs["Translations"] / filename).write_text("\n".join(lines), encoding="utf-8")
            exported["translations"] += 1

        # --------------------------------------------------------- Summaries
        for index, summary in enumerate(reversed(self.repo.list_summaries(book_id)), start=1):
            filename = f"{index:03d}-{safe_filename(summary.get('title') or 'summary')}.md"
            fm = _frontmatter(
                {
                    "type": "summary",
                    "book": title,
                    "page_from": summary.get("page_from") if summary.get("page_from") is not None else "",
                    "page_to": summary.get("page_to") if summary.get("page_to") is not None else "",
                    "model": summary.get("model") or "",
                    "created": summary.get("created_at"),
                    "tags": ["reading-desk", "summary"],
                }
            )
            body = f"\n# {summary.get('title') or 'Summary'}\n\n{(summary.get('content') or '').strip()}\n"
            (dirs["Summaries"] / filename).write_text(fm + body, encoding="utf-8")
            exported["summaries"] += 1

        # ---------------------------------------------------------- Formulas
        for index, formula in enumerate(self.repo.list_formulas(book_id), start=1):
            filename = f"page-{formula.get('page_number') or 'x'}-formula-{index}.md"
            fm = _frontmatter(
                {
                    "type": "formula",
                    "book": title,
                    "page": formula.get("page_number") if formula.get("page_number") is not None else "",
                    "created": formula.get("created_at"),
                    "tags": ["reading-desk", "formula"],
                }
            )
            lines = [fm, "# Formula", "", "$$", str(formula.get("latex") or "").strip(), "$$", ""]
            if formula.get("description"):
                lines += ["## توضیح", "", str(formula.get("description")).strip(), ""]
            if formula.get("context"):
                lines += ["## متن پیرامون (LTR)", "", "```text", str(formula.get("context")).strip(), "```", ""]
            if formula.get("user_notes"):
                lines += ["## یادداشت کاربر", "", str(formula.get("user_notes")).strip(), ""]
            (dirs["Formulas"] / filename).write_text("\n".join(lines), encoding="utf-8")
            exported["formulas"] += 1

        # ---------------------------------------------------------- Glossary
        terms = self.repo.list_glossary(book_id)
        glossary_path = dirs["Vocabulary"] / "Glossary.md"
        glossary_md = GlossaryService.terms_to_markdown(terms)
        glossary_path.write_text(
            _frontmatter(
                {
                    "type": "glossary",
                    "book": title,
                    "terms": len(terms),
                    "exported": datetime.now().isoformat(timespec="seconds"),
                }
            )
            + "\n"
            + glossary_md,
            encoding="utf-8",
        )
        exported["glossary"] = len(terms)

        # ------------------------------------------------------------ Review
        review_lines = [
            _frontmatter({"type": "review", "book": title, "exported": datetime.now().isoformat(timespec="seconds")}),
            f"# مرور واژگان — {title}",
            "",
            "| English Term | معادل فارسی | وضعیت | صفحه |",
            "|---|---|---|---|",
        ]
        for term in terms:
            if (term.get("learning_status") or "new") == "learned":
                continue
            esc = lambda v: str(v or "").replace("|", "\\|").replace("\n", " ")  # noqa: E731
            review_lines.append(
                f"| {esc(term.get('english_term'))} | {esc(term.get('persian_equivalent'))} | "
                f"{esc(STATUS_LABELS.get(term.get('learning_status') or 'new'))} | "
                f"{esc(term.get('page_number') if term.get('page_number') is not None else '')} |"
            )
        (dirs["Review"] / "Review-List.md").write_text("\n".join(review_lines) + "\n", encoding="utf-8")

        # ------------------------------------------------------------- Index
        page_count = int(book.get("page_count") or 0)
        last_page = int(progress.get("last_page") or 1)
        percent = round((last_page / page_count) * 100) if page_count else 0
        index_fm = _frontmatter(
            {
                "title": title,
                "author": book.get("author") or "",
                "pages": page_count,
                "last_page": last_page,
                "progress_percent": percent,
                "tags": ["reading-desk", "book"],
            }
        )
        index_lines = [
            index_fm,
            f"# {title}",
            "",
            f"- نویسنده: {book.get('author') or 'نامشخص'}",
            f"- تعداد صفحات: {page_count}",
            f"- آخرین صفحه مطالعه‌شده: {last_page} ({percent}٪)",
            f"- واژگان ذخیره‌شده: {len(terms)}",
            f"- ترجمه‌ها: {len(translations)}",
            f"- یادداشت‌ها: {len(notes)}",
            f"- زمان مطالعه ثبت‌شده: {int(progress.get('study_seconds') or 0) // 60} دقیقه",
            "",
            "## بخش‌ها",
            "",
            "- [[Vocabulary/Glossary|واژه‌نامه]]",
            "- [[Review/Review-List|فهرست مرور]]",
            "- [[Notes/|یادداشت‌ها]]",
            "- [[Translations/|ترجمه‌ها]]",
            "- [[Summaries/|خلاصه‌ها]]",
            "- [[Formulas/|فرمول‌ها]]",
            "",
        ]
        (base / f"{slug}.md").write_text("\n".join(index_lines), encoding="utf-8")
        if not (base / "Assets").exists():
            (base / "Assets").mkdir(exist_ok=True)
        return base
