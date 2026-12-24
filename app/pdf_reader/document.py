"""خواندن PDF با PyMuPDF: متن، مختصات کاراکترها، جست‌وجو، رندر صفحه و تشخیص PDF اسکن‌شده.

این ماژول مستقل از Qt است تا تست آن ساده باشد.
"""
from __future__ import annotations

import re
from collections import OrderedDict
from pathlib import Path
from typing import Any

import pymupdf as fitz


class PDFError(Exception):
    pass


class PDFDocument:
    def __init__(self, path: str | Path):
        self.path = str(Path(path))
        try:
            self.doc = fitz.open(self.path)
        except Exception as exc:
            raise PDFError(f"فایل PDF باز نشد: {exc}") from exc
        if self.doc.needs_pass:
            self.doc.close()
            raise PDFError("این PDF با رمز محافظت شده است و در نسخه فعلی پشتیبانی نمی‌شود.")
        if self.doc.page_count <= 0:
            self.doc.close()
            raise PDFError("این PDF هیچ صفحه‌ای ندارد.")
        self.page_count = self.doc.page_count
        self._layout_cache: OrderedDict[int, dict[str, Any]] = OrderedDict()
        self._layout_cache_size = 6
        self._text_cache: OrderedDict[int, str] = OrderedDict()

    # ------------------------------------------------------------- metadata
    @property
    def metadata(self) -> dict[str, str]:
        meta = self.doc.metadata or {}
        return {
            "title": (meta.get("title") or "").strip(),
            "author": (meta.get("author") or "").strip(),
        }

    def close(self) -> None:
        try:
            self.doc.close()
        except Exception:
            pass

    def _page(self, page_number: int):
        if page_number < 1 or page_number > self.page_count:
            raise PDFError(f"شماره صفحه نامعتبر است: {page_number}")
        return self.doc.load_page(page_number - 1)

    def page_size(self, page_number: int) -> tuple[float, float]:
        rect = self._page(page_number).rect
        return float(rect.width), float(rect.height)

    def page_text(self, page_number: int) -> str:
        cached = self._text_cache.get(page_number)
        if cached is not None:
            self._text_cache.move_to_end(page_number)
            return cached
        try:
            text = self._page(page_number).get_text("text") or ""
        except Exception as exc:
            raise PDFError(f"استخراج متن صفحه {page_number} ناموفق بود: {exc}") from exc
        self._text_cache[page_number] = text
        if len(self._text_cache) > 10:
            self._text_cache.popitem(last=False)
        return text

    def page_has_text(self, page_number: int, min_chars: int = 20) -> bool:
        return len(self.page_text(page_number).strip()) >= min_chars

    def is_scanned(self) -> bool:
        """اگر چند صفحه اول متن قابل استخراج نداشته باشند، PDF اسکن‌شده در نظر گرفته می‌شود."""
        checked = min(3, self.page_count)
        for page_number in range(1, checked + 1):
            if self.page_has_text(page_number):
                return False
        return True

    # --------------------------------------------------------------- layout
    def page_layout(self, page_number: int) -> dict[str, Any]:
        cached = self._layout_cache.get(page_number)
        if cached is not None:
            self._layout_cache.move_to_end(page_number)
            return cached
        page = self._page(page_number)
        flags = fitz.TEXTFLAGS_RAWDICT & ~fitz.TEXT_PRESERVE_LIGATURES
        raw = page.get_text("rawdict", flags=flags)
        chars: list[dict[str, Any]] = []
        lines: list[dict[str, Any]] = []
        for block_no, block in enumerate(raw.get("blocks", [])):
            if block.get("type") != 0:
                continue
            for line in block.get("lines", []):
                line_idx = len(lines)
                temp_chars: list[dict[str, Any]] = []
                for span in line.get("spans", []):
                    for ch in span.get("chars", []):
                        text_char = ch.get("c", "")
                        x0, y0, x1, y1 = ch.get("bbox", (0, 0, 0, 0))
                        temp_chars.append(
                            {
                                "c": text_char,
                                "x0": float(x0),
                                "y0": float(y0),
                                "x1": float(x1),
                                "y1": float(y1),
                                "line": line_idx,
                                "block": block_no,
                            }
                        )
                text = "".join(item["c"] for item in temp_chars)
                if not text.strip():
                    continue
                start = len(chars)
                chars.extend(temp_chars)
                xs0 = min(item["x0"] for item in temp_chars)
                ys0 = min(item["y0"] for item in temp_chars)
                xs1 = max(item["x1"] for item in temp_chars)
                ys1 = max(item["y1"] for item in temp_chars)
                lines.append(
                    {
                        "text": text,
                        "x0": xs0,
                        "y0": ys0,
                        "x1": xs1,
                        "y1": ys1,
                        "start": start,
                        "end": len(chars),
                        "block": block_no,
                    }
                )
        rect = page.rect
        layout = {
            "width": float(rect.width),
            "height": float(rect.height),
            "chars": chars,
            "lines": lines,
            "page": page_number,
        }
        self._layout_cache[page_number] = layout
        if len(self._layout_cache) > self._layout_cache_size:
            self._layout_cache.popitem(last=False)
        return layout

    # -------------------------------------------------------------- selection
    @staticmethod
    def chars_to_text(layout: dict[str, Any], start: int, end: int) -> str:
        chars = layout["chars"]
        start = max(0, start)
        end = min(len(chars), end)
        if end <= start:
            return ""
        parts: list[str] = []
        current_line = None
        buffer: list[str] = []
        for index in range(start, end):
            item = chars[index]
            if current_line is not None and item["line"] != current_line:
                parts.append("".join(buffer).strip())
                buffer = []
            current_line = item["line"]
            buffer.append(item["c"])
        if buffer:
            parts.append("".join(buffer).strip())
        parts = [p for p in parts if p]
        # به‌هم‌چسباندن کلمه‌های خط‌شکسته با خط تیره
        result = ""
        for part in parts:
            if result.endswith("-") and part[:1].islower():
                result = result[:-1] + part
            elif result:
                result += "\n" + part
            else:
                result = part
        return result

    @staticmethod
    def char_at(layout: dict[str, Any], x: float, y: float, tolerance: float = 4.0) -> int | None:
        """نزدیک‌ترین کاراکتر به نقطه صفحه (مختصات PDF) را برمی‌گرداند."""
        chars = layout["chars"]
        best_index = None
        best_dist = None
        for index, item in enumerate(chars):
            if (item["y0"] - tolerance) <= y <= (item["y1"] + tolerance):
                if item["x0"] - tolerance <= x <= item["x1"] + tolerance:
                    return index
            dx = 0.0
            if x < item["x0"]:
                dx = item["x0"] - x
            elif x > item["x1"]:
                dx = x - item["x1"]
            dy = 0.0
            if y < item["y0"]:
                dy = item["y0"] - y
            elif y > item["y1"]:
                dy = y - item["y1"]
            dist = dx * dx + dy * dy
            if best_dist is None or dist < best_dist:
                best_dist = dist
                best_index = index
        if best_dist is not None and best_dist <= (tolerance * 3) ** 2:
            return best_index
        return None

    @staticmethod
    def word_bounds(layout: dict[str, Any], char_index: int) -> tuple[int, int]:
        """محدوده کاراکترهای کلمه حاوی char_index را برمی‌گرداند (شروع، پایان نیم‌باز)."""
        chars = layout["chars"]
        if not chars or char_index < 0 or char_index >= len(chars):
            return 0, 0

        def is_word_char(c: str) -> bool:
            return c.isalnum() or c in "'’-_"

        if not is_word_char(chars[char_index]["c"]):
            # اگر روی فاصله یا علامت کلیک شد، نزدیک‌ترین کلمه در همان خط
            line_idx = chars[char_index]["line"]
            candidates = [
                i for i, item in enumerate(chars) if item["line"] == line_idx and is_word_char(item["c"])
            ]
            if not candidates:
                return char_index, char_index
            char_index = min(candidates, key=lambda i: abs(i - char_index))

        start = char_index
        while start > 0 and chars[start - 1]["line"] == chars[char_index]["line"] and is_word_char(chars[start - 1]["c"]):
            start -= 1
        end = char_index + 1
        while end < len(chars) and chars[end]["line"] == chars[char_index]["line"] and is_word_char(chars[end]["c"]):
            end += 1
        while start < end and not chars[start]["c"].isalnum():
            start += 1
        while end > start and not chars[end - 1]["c"].isalnum():
            end -= 1
        return start, end

    @staticmethod
    def context_sentence(layout: dict[str, Any], char_index: int, max_lines: int = 4) -> str:
        """جمله یا خط پیرامون کاراکتر انتخاب‌شده را برای بافت دیکشنری/AI برمی‌گرداند."""
        chars = layout["chars"]
        lines = layout["lines"]
        if not chars or not lines or char_index < 0 or char_index >= len(chars):
            return ""
        line_idx = chars[char_index]["line"]
        block = lines[line_idx]["block"]

        def ends_sentence(text: str) -> bool:
            return text.rstrip().endswith((".", "!", "?", ":"))

        start = line_idx
        end = line_idx
        while (
            start > 0
            and line_idx - start < 1
            and lines[start - 1]["block"] == block
            and not ends_sentence(lines[start - 1]["text"])
            and (line_idx - start + 1 + (end - line_idx)) < max_lines
        ):
            start -= 1
        while (
            end + 1 < len(lines)
            and (end - line_idx) < 2
            and (end - start) < max_lines - 1
            and lines[end + 1]["block"] == block
            and not ends_sentence(lines[end]["text"])
        ):
            end += 1
        text = ""
        for i in range(start, end + 1):
            part = lines[i]["text"].strip()
            if not part:
                continue
            if text.endswith("-") and part[:1].islower():
                text = text[:-1] + part
            else:
                text = f"{text} {part}".strip() if text else part
        return text[:1500]

    # ----------------------------------------------------------------- search
    def search(self, query: str, max_hits: int = 300) -> list[dict[str, Any]]:
        query = (query or "").strip()
        if not query:
            return []
        hits: list[dict[str, Any]] = []
        for page_index in range(self.page_count):
            try:
                page = self.doc.load_page(page_index)
                rects = page.search_for(query)
            except Exception:
                continue
            for rect in rects:
                hits.append(
                    {
                        "page": page_index + 1,
                        "rect": [float(rect.x0), float(rect.y0), float(rect.x1), float(rect.y1)],
                    }
                )
                if len(hits) >= max_hits:
                    return hits
        return hits

    # ----------------------------------------------------------------- render
    def render_page(self, page_number: int, zoom: float = 1.5) -> dict[str, Any]:
        page = self._page(page_number)
        zoom = max(0.2, min(6.0, float(zoom)))
        matrix = fitz.Matrix(zoom, zoom)
        try:
            pix = page.get_pixmap(matrix=matrix, alpha=False)
        except Exception as exc:
            raise PDFError(f"رندر صفحه {page_number} ناموفق بود: {exc}") from exc
        return {
            "png": pix.tobytes("png"),
            "width": int(pix.width),
            "height": int(pix.height),
            "pt_width": float(page.rect.width),
            "pt_height": float(page.rect.height),
            "zoom": zoom,
        }


def extract_formula_candidates(text: str) -> list[str]:
    """تشخیص فرمول‌های LaTeX یا الگوهای ریاضی ساده در متن انتخاب‌شده."""
    text = text or ""
    found: list[str] = []
    patterns = [
        r"\$\$(.+?)\$\$",
        r"\\\[(.+?)\\\]",
        r"\\\((.+?)\\\)",
        r"(?<!\$)\$([^$\n]{2,}?)\$(?!\$)",
    ]
    for pattern in patterns:
        for match in re.finditer(pattern, text, flags=re.DOTALL):
            value = re.sub(r"\s+", " ", match.group(1)).strip()
            if value and value not in found:
                found.append(value)
    return found
