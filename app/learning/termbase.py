"""واژه‌نامه سه‌لایه: Global < Domain < Document.

اولویت در ترجمه: Document > Domain > Global. هر اصطلاح معادل انگلیسی، ترجمه فارسی،
توضیح و حوزه تخصصی دارد. واژه‌نامه مؤثر بر اساس حوزه سند و متن در حال ترجمه ساخته می‌شود.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from app.database.repositories import Repository
from app.settings.settings import Settings

DOMAINS: dict[str, str] = {
    "general": "عمومی",
    "math": "ریاضیات",
    "cs": "علوم کامپیوتر",
    "ai_ml": "هوش مصنوعی و یادگیری ماشین",
    "security": "امنیت سایبری و شبکه",
    "physics": "فیزیک و مهندسی",
    "biology": "زیست‌شناسی و شیمی",
    "medicine": "پزشکی",
    "economics": "اقتصاد و مالی",
    "law": "حقوق",
    "philosophy": "فلسفه و تاریخ",
    "psychology": "روان‌شناسی",
    "technical": "مستندات فنی",
}

SCOPES = ("document", "domain", "global")
SCOPE_LABELS: dict[str, str] = {
    "document": "واژه‌نامه سند (این کتاب)",
    "domain": "واژه‌نامه حوزه تخصصی",
    "global": "واژه‌نامه عمومی",
}

SEED_PATH = Path(__file__).resolve().parents[2] / "data" / "glossaries" / "seed_terms.json"
_SEED_FLAG = "glossary_layers_seeded"


def domain_label(code: str | None) -> str:
    if not code:
        return "—"
    return DOMAINS.get(code, code)


def filter_relevant(glossary: dict[str, str], text: str, limit: int = 40) -> dict[str, str]:
    """فقط اصطلاحاتی که در همین متن آمده‌اند؛ اصطلاحات مرکب طولانی‌تر اولویت دارند.

    تطبیق روی مرز واژه است تا «symptom» با «asymptomatic» یا «data» در مسیر فایل جور نشود.
    """
    if not glossary:
        return {}
    lowered = (text or "").lower()
    matched: list[tuple[str, str]] = []
    for english, persian in glossary.items():
        term = str(english or "").strip()
        equivalent = str(persian or "").strip()
        if not term or not equivalent:
            continue
        pattern = re.compile(r"(?<![a-z0-9])" + re.escape(term.lower()) + r"(?:es|s)?(?![a-z0-9])")
        if pattern.search(lowered):
            matched.append((term, equivalent))
    # اصطلاحات طولانی‌تر (مثل «gradient descent») اول می‌آیند و اگر اصطلاح کوتاه‌تری
    # بخشی از همان اصطلاح بلندتر باشد (مثل «gradient») تکرار نمی‌شود.
    matched.sort(key=lambda item: (-len(item[0]), item[0].lower()))
    picked: list[tuple[str, str]] = []
    for term, equivalent in matched:
        lowered_term = term.lower()
        if any(lowered_term in longer.lower() for longer, _ in picked):
            continue
        picked.append((term, equivalent))
        if len(picked) >= limit:
            break
    return dict(picked)


class TermBase:
    """مدیریت واژه‌نامه‌های Global، Domain و Document."""

    def __init__(self, repo: Repository, settings: Settings | None = None):
        self.repo = repo
        self.settings = settings

    # ------------------------------------------------------------------ seed
    def seed_defaults(self, path: str | Path | None = None) -> int:
        """وارد کردن واژه‌نامه پیش‌فرض حوزه‌ها و عمومی، فقط یک بار."""
        if self.settings is not None and str(self.settings.get(_SEED_FLAG) or "") == "1":
            return 0
        seed_file = Path(path) if path else SEED_PATH
        added = 0
        if seed_file.exists():
            try:
                data = json.loads(seed_file.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                data = {}
            for item in data.get("global") or []:
                english = str(item.get("en") or "").strip()
                persian = str(item.get("fa") or "").strip()
                if not english or not persian:
                    continue
                existing = self.repo.list_global_terms(search="")
                if not any(str(t.get("english_term") or "").lower() == english.lower() for t in existing):
                    self.repo.add_global_term(
                        english, persian_equivalent=persian, definition=item.get("note") or None
                    )
                    added += 1
            for domain, items in (data.get("domains") or {}).items():
                if domain not in DOMAINS:
                    continue
                existing_domain = {
                    str(t.get("english_term") or "").lower()
                    for t in self.repo.list_domain_terms(domain)
                }
                for item in items or []:
                    english = str(item.get("en") or "").strip()
                    persian = str(item.get("fa") or "").strip()
                    if not english or not persian or english.lower() in existing_domain:
                        continue
                    self.repo.add_domain_term(
                        domain,
                        english,
                        persian_equivalent=persian,
                        definition=item.get("note") or None,
                    )
                    existing_domain.add(english.lower())
                    added += 1
        if self.settings is not None:
            self.settings.set(_SEED_FLAG, "1")
        return added

    # -------------------------------------------------------------- resolving
    def document_domain(self, book_id: int | None) -> str | None:
        if book_id is None:
            return None
        try:
            book = self.repo.get_book(book_id)
        except Exception:
            book = None
        return (book or {}).get("domain") or None

    def set_document_domain(self, book_id: int, domain: str | None) -> None:
        value = domain if domain in DOMAINS and domain != "general" else None
        self.repo.set_book_domain(book_id, value)

    def resolve(
        self,
        book_id: int | None,
        *,
        text: str = "",
        domain: str | None = None,
        limit: int = 40,
    ) -> dict[str, str]:
        """واژه‌نامه مؤثر (Document > Domain > Global)، در صورت متن، فقط اصطلاحات همان متن."""
        merged = self.repo.layered_glossary_map(book_id, domain)
        if text:
            return filter_relevant(merged, text, limit=limit)
        return merged

    def resolve_layers(
        self,
        book_id: int | None,
        *,
        text: str = "",
        domain: str | None = None,
        limit: int = 40,
    ) -> dict[str, str]:
        """مثل resolve، اما منبع هر اصطلاح انتخاب‌شده را هم برمی‌گرداند (برای نمایش و تست)."""
        effective = domain or self.document_domain(book_id)
        layer_rows: list[tuple[str, list[dict[str, Any]]]] = [("global", self.repo.list_global_terms())]
        if effective:
            layer_rows.append(("domain", self.repo.list_domain_terms(effective)))
        if book_id is not None:
            layer_rows.append(("document", self.repo.list_glossary(book_id)))
        lowered = (text or "").lower()
        merged: dict[str, tuple[str, str, str]] = {}
        for name, rows in layer_rows:
            for row in rows:
                en = str(row.get("english_term") or "").strip()
                fa = str(row.get("persian_equivalent") or "").strip()
                if not en or not fa:
                    continue
                key = en.lower()
                if lowered and key not in lowered:
                    continue
                merged[key] = (en, fa, name)
        items = sorted(merged.values(), key=lambda item: (-len(item[0]), item[0].lower()))[:limit]
        return {en: source for en, _fa, source in items}

    # ------------------------------------------------------------------- CRUD
    def add(
        self,
        scope: str,
        english_term: str,
        persian_equivalent: str = "",
        *,
        definition: str = "",
        user_notes: str = "",
        domain: str | None = None,
        book_id: int | None = None,
    ) -> int:
        english = (english_term or "").strip()
        if not english:
            raise ValueError("واژه انگلیسی وارد نشده است.")
        layer_domain = domain if domain in DOMAINS and domain != "general" else None
        if scope == "global":
            return self.repo.add_global_term(
                english,
                persian_equivalent=persian_equivalent.strip() or None,
                definition=definition.strip() or None,
                user_notes=user_notes.strip() or None,
                domain=layer_domain,
            )
        if scope == "domain":
            if not domain or domain not in DOMAINS or domain == "general":
                raise ValueError("برای واژه‌نامه حوزه، یک حوزه تخصصی انتخاب کنید.")
            return self.repo.add_domain_term(
                domain,
                english,
                persian_equivalent=persian_equivalent.strip() or None,
                definition=definition.strip() or None,
                user_notes=user_notes.strip() or None,
            )
        if scope == "document":
            if book_id is None:
                raise ValueError("برای واژه‌نامه سند ابتدا یک کتاب باز کنید.")
            return self.repo.add_glossary_term(
                int(book_id),
                english,
                persian_equivalent=persian_equivalent.strip() or None,
                definition=definition.strip() or None,
                user_notes=user_notes.strip() or None,
                domain=layer_domain,
            )
        raise ValueError("لایه واژه‌نامه نامعتبر است.")

    def update(self, scope: str, term_id: int, **fields: Any) -> None:
        if scope == "global":
            self.repo.update_global_term(term_id, **fields)
        elif scope == "domain":
            self.repo.update_domain_term(term_id, **fields)
        elif scope == "document":
            self.repo.update_glossary_term(term_id, **fields)
        else:
            raise ValueError("لایه واژه‌نامه نامعتبر است.")

    def delete(self, scope: str, term_id: int) -> None:
        if scope == "global":
            self.repo.delete_global_term(term_id)
        elif scope == "domain":
            self.repo.delete_domain_term(term_id)
        elif scope == "document":
            self.repo.delete_glossary_term(term_id)
        else:
            raise ValueError("لایه واژه‌نامه نامعتبر است.")

    def list(
        self,
        scope: str,
        *,
        book_id: int | None = None,
        domain: str | None = None,
        search: str = "",
    ) -> list[dict[str, Any]]:
        if scope == "global":
            rows = self.repo.list_global_terms(search)
        elif scope == "domain":
            rows = self.repo.list_domain_terms(domain, search)
        elif scope == "document":
            if book_id is None:
                return []
            rows = self.repo.list_glossary(int(book_id), search)
        else:
            raise ValueError("لایه واژه‌نامه نامعتبر است.")
        for row in rows:
            row["_scope"] = scope
        return rows
