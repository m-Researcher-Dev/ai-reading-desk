"""خواندن فایل‌های StarDict (.ifo/.idx/.dict/.dict.dz/.syn) و پاک‌سازی تعریف‌ها."""
from __future__ import annotations

import gzip
import html
import re
import shutil
import struct
import tempfile
import zipfile
from pathlib import Path


class StarDictError(Exception):
    pass


def read_ifo(path: str | Path) -> dict[str, str]:
    data = Path(path).read_text(encoding="utf-8", errors="replace").splitlines()
    result: dict[str, str] = {}
    for index, line in enumerate(data):
        if index == 0 and "StarDict" in line:
            continue
        if "=" in line:
            key, value = line.split("=", 1)
            result[key.strip()] = value.strip()
    return result


def parse_idx(data: bytes) -> list[tuple[str, int, int]]:
    entries: list[tuple[str, int, int]] = []
    offset = 0
    size = len(data)
    while offset < size:
        end = data.find(b"\x00", offset)
        if end == -1 or end + 9 > size:
            break
        word = data[offset:end].decode("utf-8", errors="replace")
        dict_offset, dict_size = struct.unpack(">II", data[end + 1 : end + 9])
        entries.append((word, dict_offset, dict_size))
        offset = end + 9
    return entries


def parse_syn(data: bytes) -> list[tuple[str, int]]:
    entries: list[tuple[str, int]] = []
    offset = 0
    size = len(data)
    while offset < size:
        end = data.find(b"\x00", offset)
        if end == -1 or end + 5 > size:
            break
        word = data[offset:end].decode("utf-8", errors="replace")
        (index,) = struct.unpack(">I", data[end + 1 : end + 5])
        entries.append((word, index))
        offset = end + 5
    return entries


def load_dict_bytes(path: Path) -> bytes:
    if path.name.endswith(".dz"):
        return gzip.decompress(path.read_bytes())
    return path.read_bytes()


_TAG_BR = re.compile(r"<br\s*/?>", re.IGNORECASE)
_TAG_BLOCK = re.compile(r"</(?:div|p|li|tr)>", re.IGNORECASE)
_TAG_ANY = re.compile(r"<[^>]+>")


def clean_definition(raw: str) -> str:
    text = _TAG_BR.sub("\n", raw)
    text = _TAG_BLOCK.sub("\n", text)
    text = _TAG_ANY.sub("", text)
    text = html.unescape(text)
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines()]
    lines = [line for line in lines if line]
    return "\n".join(lines).strip()


def locate_stardict(path: str | Path) -> tuple[dict[str, Path], tempfile.TemporaryDirectory | None]:
    """فایل‌های StarDict را از فایل ifo، پوشه یا zip پیدا می‌کند."""
    source = Path(path)
    tmp: tempfile.TemporaryDirectory | None = None
    base: Path
    if source.suffix.lower() == ".zip":
        tmp = tempfile.TemporaryDirectory(prefix="ard_dict_")
        try:
            with zipfile.ZipFile(source) as archive:
                archive.extractall(tmp.name)
        except (zipfile.BadZipFile, OSError) as exc:
            tmp.cleanup()
            raise StarDictError(f"فایل zip معتبر نیست: {exc}") from exc
        base = Path(tmp.name)
    elif source.is_file() and source.suffix.lower() == ".ifo":
        base = source.parent
    elif source.is_dir():
        base = source
    else:
        raise StarDictError("فایل StarDict باید یکی از این‌ها باشد: فایل .ifo، پوشه دیکشنری، یا فایل zip")

    ifo_files = sorted(base.rglob("*.ifo"))
    if not ifo_files:
        if tmp:
            tmp.cleanup()
        raise StarDictError("فایل .ifo در بسته StarDict پیدا نشد.")
    ifo = ifo_files[0]
    stem = ifo.with_suffix("")
    idx = Path(str(stem) + ".idx")
    dict_file = Path(str(stem) + ".dict")
    dict_dz = Path(str(stem) + ".dict.dz")
    syn = Path(str(stem) + ".syn")
    if not idx.exists():
        if tmp:
            tmp.cleanup()
        raise StarDictError("فایل .idx در بسته StarDict پیدا نشد.")
    if not dict_file.exists() and not dict_dz.exists():
        if tmp:
            tmp.cleanup()
        raise StarDictError("فایل .dict یا .dict.dz در بسته StarDict پیدا نشد.")
    files = {
        "ifo": ifo,
        "idx": idx,
        "dict": dict_file if dict_file.exists() else dict_dz,
        "syn": syn if syn.exists() else Path(""),
    }
    return files, tmp


def cleanup_temp(tmp: tempfile.TemporaryDirectory | None) -> None:
    if tmp is not None:
        try:
            tmp.cleanup()
        except Exception:
            pass
