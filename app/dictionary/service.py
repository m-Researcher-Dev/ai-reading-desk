"""سرویس دیکشنری: جست‌وجو در دیکشنری‌های محلی، تشخیص Lemma، تاریخچه و مدیریت منابع."""
from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path
from typing import Any

from .importer import clean_word_key
from .lemmatizer import lemma_candidates

_STRIP_CHARS = "\"'“”‘’.,;:!?()[]{}<>«»…"


def clean_lookup_word(raw: str) -> str:
    word = (raw or "").replace("’", "'").strip()
    word = word.strip(_STRIP_CHARS + " \t\r\n")
    word = re.sub(r"\s+", " ", word)
    if word.lower().endswith("'s"):
        word = word[:-2]
    return word[:80]


class DictionaryManager:
    def __init__(self, repo, dictionaries_dir: str | Path):
        self.repo = repo
        self.dir = Path(dictionaries_dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.sync_sources()

    # ------------------------------------------------------------ source sync
    def sync_sources(self) -> None:
        """فایل‌های meta.json پوشه دیکشنری را با جدول منابع همگام می‌کند."""
        if self.repo is None:
            return
        for meta_path in sorted(self.dir.glob("*.meta.json")):
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
            except Exception:
                continue
            db_file = meta.get("db_file")
            if not db_file or not (self.dir / db_file).exists():
                continue
            existing = self.repo.get_dictionary_source_by_file(db_file)
            if existing is None:
                self.repo.add_dictionary_source(
                    name=meta.get("name") or db_file,
                    db_file=db_file,
                    entry_count=int(meta.get("entry_count") or 0),
                    version=meta.get("version"),
                    license=meta.get("license"),
                    source_url=meta.get("source_url"),
                    file_name=meta.get("file_name"),
                    fmt=meta.get("format"),
                )

    def available(self) -> bool:
        return bool(self.enabled_sources())

    def enabled_sources(self) -> list[dict[str, Any]]:
        sources = []
        for source in self.repo.list_dictionary_sources(enabled_only=True):
            db_path = self.dir / source["db_file"]
            if db_path.exists():
                item = dict(source)
                item["db_path"] = str(db_path)
                sources.append(item)
        return sources

    def _connect(self, db_path: str) -> sqlite3.Connection:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    # ---------------------------------------------------------------- lookup
    def _fetch_rows(self, conn: sqlite3.Connection, word_lower: str) -> list[sqlite3.Row]:
        return conn.execute(
            "SELECT word, definition, pos, ipa, example FROM entries WHERE word_lower = ?",
            (word_lower,),
        ).fetchall()

    def _fetch_form_rows(self, conn: sqlite3.Connection, form_lower: str) -> list[sqlite3.Row]:
        return conn.execute(
            """
            SELECT e.word, e.definition, e.pos, e.ipa, e.example
            FROM forms f JOIN entries e ON e.word_lower = f.word_lower
            WHERE f.form_lower = ?
            """,
            (form_lower,),
        ).fetchall()

    def lookup(self, raw_word: str, *, record: bool = True) -> dict[str, Any]:
        cleaned = clean_lookup_word(raw_word)
        result: dict[str, Any] = {
            "word": cleaned,
            "lemma": None,
            "found": False,
            "matched_via": None,
            "entries": [],
            "sources": [s["name"] for s in self.enabled_sources()],
        }
        if not cleaned:
            return result
        sources = self.enabled_sources()
        if not sources:
            if record and self.repo is not None:
                self.repo.add_lookup_history(cleaned)
            return result

        lower = clean_word_key(cleaned)
        candidates = lemma_candidates(cleaned)
        seen: set[tuple[str, str, str]] = set()

        def collect(rows, source, via: str) -> None:
            for row in rows:
                key = (source["name"], row["word"].lower(), row["definition"])
                if key in seen:
                    continue
                seen.add(key)
                result["entries"].append(
                    {
                        "source": source["name"],
                        "license": source.get("license") or "",
                        "source_url": source.get("source_url") or "",
                        "word": row["word"],
                        "definition": row["definition"],
                        "pos": row["pos"],
                        "ipa": row["ipa"],
                        "example": row["example"],
                    }
                )
                if result["matched_via"] is None:
                    result["matched_via"] = via
                    result["lemma"] = row["word"]

        connections: list[tuple[dict[str, Any], sqlite3.Connection]] = []
        try:
            for source in sources:
                try:
                    connections.append((source, self._connect(source["db_path"])))
                except sqlite3.Error:
                    continue

            # ۱) تطابق دقیق
            for source, conn in connections:
                try:
                    collect(self._fetch_rows(conn, lower), source, "exact")
                except sqlite3.Error:
                    continue

            # ۲) شکل‌های صرفی ثبت‌شده در دیکشنری (syn / forms)
            if not result["entries"]:
                for form in [lower] + [clean_word_key(c) for c in candidates]:
                    for source, conn in connections:
                        try:
                            rows = self._fetch_form_rows(conn, form)
                        except sqlite3.Error:
                            continue
                        if rows:
                            collect(rows, source, f"form:{form}")
                    if result["entries"]:
                        break

            # ۳) کاندیدهای Lemma با قواعد صرفی
            if not result["entries"]:
                for candidate in candidates:
                    cand_lower = clean_word_key(candidate)
                    for source, conn in connections:
                        try:
                            rows = self._fetch_rows(conn, cand_lower)
                        except sqlite3.Error:
                            continue
                        if rows:
                            collect(rows, source, f"lemma:{candidate}")
                    if result["entries"]:
                        break
        finally:
            for _source, conn in connections:
                try:
                    conn.close()
                except Exception:
                    pass

        result["found"] = bool(result["entries"])
        if record and self.repo is not None:
            try:
                self.repo.add_lookup_history(cleaned)
            except Exception:
                pass
        return result

    def stats(self) -> dict[str, Any]:
        sources = self.repo.list_dictionary_sources() if self.repo is not None else []
        return {
            "sources": sources,
            "entries": sum(int(s.get("entry_count") or 0) for s in sources if s.get("enabled")),
        }
