"""سرویس یادداشت‌ها. منطق ذخیره‌سازی در Repository است و این لایه API ساده‌تر می‌دهد."""
from __future__ import annotations

from typing import Any

from app.database.repositories import Repository


class NotesService:
    def __init__(self, repo: Repository):
        self.repo = repo

    def create(
        self,
        book_id: int,
        title: str,
        content: str = "",
        note_type: str = "note",
        page_number: int | None = None,
    ) -> int:
        title = (title or "").strip() or "یادداشت بدون عنوان"
        return self.repo.add_note(book_id, title, content, note_type, page_number)

    def update(
        self,
        note_id: int,
        *,
        title: str | None = None,
        content: str | None = None,
        page_number: int | None = None,
    ) -> None:
        if title is not None and not title.strip():
            raise ValueError("عنوان یادداشت نمی‌تواند خالی باشد.")
        self.repo.update_note(note_id, title=title, content=content, page_number=page_number)

    def delete(self, note_id: int) -> None:
        self.repo.delete_note(note_id)

    def get(self, note_id: int) -> dict[str, Any] | None:
        return self.repo.get_note(note_id)

    def list(self, book_id: int, search: str = "") -> list[dict[str, Any]]:
        return self.repo.list_notes(book_id, search)
