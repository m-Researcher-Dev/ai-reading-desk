"""ورود دیکشنری از StarDict، CSV/TSV و JSON به یک دیتابیس SQLite مستقل."""
from __future__ import annotations

import csv
import json
import re
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

from .stardict import (
    StarDictError,
    clean_definition,
    cleanup_temp,
    load_dict_bytes,
    locate_stardict,
    parse_idx,
    parse_syn,
    read_ifo,
)


class DictionaryImportError(Exception):
    pass


WORD_KEYS = ("word", "english", "headword", "term", "en", "word_en")
DEFINITION_KEYS = ("definition", "meaning", "persian", "fa", "translation", "def", "meanings", "word_fa")
POS_KEYS = ("pos", "part_of_speech", "type")
IPA_KEYS = ("ipa", "pronunciation", "phonetic")
EXAMPLE_KEYS = ("example", "example_en")
FORMS_KEYS = ("forms", "inflections", "alternate_forms", "variants")

_DICT_SCHEMA = """
CREATE TABLE entries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    word TEXT NOT NULL,
    word_lower TEXT NOT NULL,
    definition TEXT NOT NULL,
    pos TEXT,
    ipa TEXT,
    example TEXT
);
CREATE TABLE forms (
    form_lower TEXT NOT NULL,
    word_lower TEXT NOT NULL
);
"""


def clean_word_key(value: str) -> str:
    return re.sub(r"\s+", " ", (value or "").strip()).lower()


def _pick(row: dict[str, Any], keys: tuple[str, ...]) -> str:
    for key in keys:
        if key in row and row[key] is not None and str(row[key]).strip():
            value = row[key]
            if isinstance(value, (list, tuple)):
                return "؛ ".join(str(v).strip() for v in value if str(v).strip())
            return str(value).strip()
    return ""


def _split_forms(value: str) -> list[str]:
    if not value:
        return []
    return [part.strip().lower() for part in re.split(r"[|;,]", value) if part.strip()]


def _build_database(
    db_path: Path,
    entries: Iterable[dict[str, str]],
    forms: Iterable[tuple[str, str]] = (),
) -> int:
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = db_path.with_suffix(db_path.suffix + ".tmp")
    if tmp_path.exists():
        tmp_path.unlink()
    conn = sqlite3.connect(str(tmp_path))
    try:
        conn.execute("PRAGMA journal_mode = OFF")
        conn.execute("PRAGMA synchronous = OFF")
        conn.executescript(_DICT_SCHEMA)
        batch_entries: list[tuple[str, str, str, str | None, str | None, str | None]] = []
        count = 0
        for item in entries:
            word = (item.get("word") or "").strip()
            definition = (item.get("definition") or "").strip()
            if not word or not definition:
                continue
            batch_entries.append(
                (
                    word,
                    clean_word_key(word),
                    definition,
                    (item.get("pos") or None),
                    (item.get("ipa") or None),
                    (item.get("example") or None),
                )
            )
            count += 1
            if len(batch_entries) >= 2000:
                conn.executemany(
                    "INSERT INTO entries(word, word_lower, definition, pos, ipa, example) VALUES(?, ?, ?, ?, ?, ?)",
                    batch_entries,
                )
                batch_entries.clear()
        if batch_entries:
            conn.executemany(
                "INSERT INTO entries(word, word_lower, definition, pos, ipa, example) VALUES(?, ?, ?, ?, ?, ?)",
                batch_entries,
            )
        form_rows = [(clean_word_key(f), clean_word_key(t)) for f, t in forms if f and t]
        if form_rows:
            conn.executemany("INSERT INTO forms(form_lower, word_lower) VALUES(?, ?)", form_rows)
        if count == 0:
            raise DictionaryImportError("هیچ مدخل معتبری در فایل دیکشنری پیدا نشد.")
        conn.execute("CREATE INDEX idx_entries_word ON entries(word_lower)")
        conn.execute("CREATE INDEX idx_forms_form ON forms(form_lower)")
        conn.execute("CREATE INDEX idx_forms_word ON forms(word_lower)")
        conn.commit()
    except Exception:
        conn.close()
        if tmp_path.exists():
            tmp_path.unlink()
        raise
    conn.close()
    if db_path.exists():
        db_path.unlink()
    tmp_path.replace(db_path)
    return count


def import_stardict(source: str | Path, db_path: Path) -> tuple[int, dict[str, Any]]:
    try:
        files, tmp = locate_stardict(source)
    except StarDictError as exc:
        raise DictionaryImportError(str(exc)) from exc
    try:
        ifo = read_ifo(files["ifo"])
        idx_entries = parse_idx(files["idx"].read_bytes())
        dict_bytes = load_dict_bytes(files["dict"])
        entries = []
        for word, offset, size in idx_entries:
            raw = dict_bytes[offset : offset + size].decode("utf-8", errors="replace")
            definition = clean_definition(raw)
            if definition:
                entries.append({"word": word, "definition": definition})
        forms: list[tuple[str, str]] = []
        syn_path = files["syn"]
        if str(syn_path) and syn_path.exists():
            for alt, index in parse_syn(syn_path.read_bytes()):
                if 0 <= index < len(idx_entries):
                    forms.append((alt, idx_entries[index][0]))
        count = _build_database(db_path, entries, forms)
        info = {
            "name": ifo.get("bookname") or files["ifo"].stem,
            "version": ifo.get("version") or "",
            "wordcount": int(ifo.get("wordcount") or 0),
            "format": "stardict",
        }
        return count, info
    finally:
        cleanup_temp(tmp)


def import_csv(source: str | Path, db_path: Path, delimiter: str | None = None) -> tuple[int, dict[str, Any]]:
    path = Path(source)
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    if delimiter is None:
        delimiter = "\t" if path.suffix.lower() == ".tsv" else ","
    sample = text[:4096]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",\t;|")
        delimiter = dialect.delimiter
    except csv.Error:
        pass
    rows = list(csv.reader(text.splitlines(), delimiter=delimiter))
    if not rows:
        raise DictionaryImportError("فایل CSV خالی است.")
    header = [clean_word_key(c) for c in rows[0]]
    has_header = any(c in WORD_KEYS for c in header) and any(c in DEFINITION_KEYS for c in header)
    entries: list[dict[str, str]] = []
    forms: list[tuple[str, str]] = []
    if has_header:
        for row in rows[1:]:
            data = {header[i]: (row[i] if i < len(row) else "") for i in range(len(header))}
            word = _pick(data, WORD_KEYS)
            definition = _pick(data, DEFINITION_KEYS)
            if not word or not definition:
                continue
            entries.append(
                {
                    "word": word,
                    "definition": definition,
                    "pos": _pick(data, POS_KEYS),
                    "ipa": _pick(data, IPA_KEYS),
                    "example": _pick(data, EXAMPLE_KEYS),
                }
            )
            for form in _split_forms(_pick(data, FORMS_KEYS)):
                forms.append((form, word))
    else:
        for row in rows:
            if len(row) < 2:
                continue
            word, definition = row[0].strip(), row[1].strip()
            if word and definition:
                entries.append({"word": word, "definition": definition})
    count = _build_database(db_path, entries, forms)
    return count, {"name": path.stem, "format": "csv"}


def import_json(source: str | Path, db_path: Path) -> tuple[int, dict[str, Any]]:
    path = Path(source)
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig", errors="replace"))
    except ValueError as exc:
        raise DictionaryImportError(f"فایل JSON معتبر نیست: {exc}") from exc
    items: list[Any]
    if isinstance(data, dict) and isinstance(data.get("entries"), list):
        items = data["entries"]
    elif isinstance(data, dict):
        items = [{"word": k, "definition": v} for k, v in data.items()]
    elif isinstance(data, list):
        items = data
    else:
        raise DictionaryImportError("ساختار JSON باید آرایه‌ای از مدخل‌ها یا شیء word→معنی باشد.")
    entries: list[dict[str, str]] = []
    forms: list[tuple[str, str]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        data_row = {clean_word_key(str(k)): v for k, v in item.items()}
        word = _pick(data_row, WORD_KEYS)
        definition = _pick(data_row, DEFINITION_KEYS)
        if not word or not definition:
            continue
        entries.append(
            {
                "word": word,
                "definition": definition,
                "pos": _pick(data_row, POS_KEYS),
                "ipa": _pick(data_row, IPA_KEYS),
                "example": _pick(data_row, EXAMPLE_KEYS),
            }
        )
        for form in _split_forms(_pick(data_row, FORMS_KEYS)):
            forms.append((form, word))
    count = _build_database(db_path, entries, forms)
    return count, {"name": path.stem, "format": "json"}


def detect_format(source: str | Path) -> str:
    path = Path(source)
    if path.suffix.lower() == ".zip":
        return "stardict"
    if path.suffix.lower() in (".ifo", ".idx") or path.is_dir():
        return "stardict"
    if path.suffix.lower() in (".csv", ".tsv"):
        return "csv"
    if path.suffix.lower() == ".json":
        return "json"
    raise DictionaryImportError("فرمت فایل پشتیبانی نمی‌شود. فرمت‌های مجاز: StarDict (ifo/zip)، CSV/TSV، JSON")


def import_dictionary(
    source: str | Path,
    dictionaries_dir: str | Path,
    *,
    name: str | None = None,
    version: str | None = None,
    license: str | None = None,
    source_url: str | None = None,
    db_name: str | None = None,
) -> dict[str, Any]:
    """دیکشنری را وارد می‌کند، دیتابیس و فایل مشخصات (meta) را می‌سازد و اطلاعات را برمی‌گرداند."""
    source_path = Path(source)
    fmt = detect_format(source_path)
    target_dir = Path(dictionaries_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    safe_stem = re.sub(r"[^a-zA-Z0-9_-]+", "-", (db_name or source_path.stem or "dictionary")).strip("-") or "dictionary"
    db_file = f"{safe_stem}.db"
    db_path = target_dir / db_file

    if fmt == "stardict":
        count, info = import_stardict(source_path, db_path)
    elif fmt == "csv":
        count, info = import_csv(source_path, db_path)
    else:
        count, info = import_json(source_path, db_path)

    meta = {
        "name": name or info.get("name") or source_path.stem,
        "version": version or info.get("version") or "",
        "license": license or "",
        "source_url": source_url or "",
        "file_name": source_path.name,
        "format": fmt,
        "entry_count": count,
        "db_file": db_file,
        "imported_at": datetime.now().isoformat(timespec="seconds"),
    }
    meta_path = target_dir / f"{safe_stem}.meta.json"
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return meta
