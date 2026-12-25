"""ساخت و اتصال همه سرویس‌های برنامه در یک نقطه."""
from __future__ import annotations

from pathlib import Path

from app.ai_engine.manager import AIManager
from app.database.db import Database
from app.database.repositories import Repository
from app.dictionary.service import DictionaryManager
from app.learning.glossary import GlossaryService
from app.learning.review import ReviewService
from app.learning.termbase import TermBase
from app.notes.exporter import ObsidianExporter
from app.notes.service import NotesService
from app.settings.settings import Settings
from app.translation.engine import TranslationEngine
from app.translation.service import TranslationService

from . import paths


class AppContext:
    def __init__(
        self,
        data_dir: str | Path | None = None,
        db_path: str | Path | None = None,
        export_dir: str | Path | None = None,
    ):
        self.data_dir = Path(data_dir) if data_dir else paths.data_dir()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.dict_dir = self.data_dir / "dictionaries"
        self.dict_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = Path(db_path) if db_path else self.data_dir / "app.db"

        self.db = Database(self.db_path)
        self.repo = Repository(self.db)
        try:
            self.repo.recover_interrupted_jobs()
        except Exception:
            pass
        self.settings = Settings(self.repo)
        if export_dir is not None:
            self.settings.set("export_dir", str(export_dir))
        self.ai = AIManager(self.settings, self.repo)
        self.translation_engine = TranslationEngine(self.settings)
        self.ai.translation_engine = self.translation_engine
        self.dictionary = DictionaryManager(self.repo, self.dict_dir)
        self.termbase = TermBase(self.repo, self.settings)
        try:
            self.termbase.seed_defaults()
        except Exception:
            pass
        self.translations = TranslationService(
            self.ai, self.repo, self.settings, engine=self.translation_engine
        )
        self.reviews = ReviewService(self.ai, self.repo, self.settings)
        self.glossary = GlossaryService(self.repo)
        self.notes = NotesService(self.repo)
        self.exporter = ObsidianExporter(self.repo, self.settings)

    def close(self) -> None:
        self.db.close()
