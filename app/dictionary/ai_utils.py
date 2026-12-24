"""تبدیل خروجی AI دیکشنری به ساختار امن و آماده نمایش."""
from __future__ import annotations

from typing import Any


def _str(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ("" if value is None else str(value).strip())


def normalize_dictionary_ai(data: Any, word: str) -> dict[str, Any]:
    if not isinstance(data, dict):
        return {
            "known": False,
            "word": word,
            "lemma": "",
            "part_of_speech": "",
            "ipa": "",
            "meanings_fa": [],
            "definition_en": "",
            "example_en": "",
            "example_fa": "",
            "contextual_meaning": "",
            "raw": True,
        }
    known = data.get("known")
    if known is None:
        known = bool(data.get("meanings_fa") or data.get("meanings") or data.get("definition_en"))
    meanings = data.get("meanings_fa")
    if isinstance(meanings, str):
        meanings = [meanings]
    if not isinstance(meanings, list):
        meanings = []
    meanings = [_str(m) for m in meanings if _str(m)]
    return {
        "known": bool(known),
        "word": _str(data.get("word")) or word,
        "lemma": _str(data.get("lemma")),
        "part_of_speech": _str(data.get("part_of_speech") or data.get("pos")),
        "ipa": _str(data.get("ipa")),
        "meanings_fa": meanings,
        "definition_en": _str(data.get("definition_en") or data.get("definition")),
        "example_en": _str(data.get("example_en") or data.get("example")),
        "example_fa": _str(data.get("example_fa")),
        "contextual_meaning": _str(data.get("contextual_meaning") or data.get("contextual")),
        "raw": False,
    }
