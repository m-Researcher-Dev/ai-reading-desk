"""حفظ محتوای علمی و فنی هنگام ترجمه: فرمول، کد، ارجاع، لینک و نام‌های ساختاری.

پیش از ترجمه، این بخش‌ها با جای‌نگهدار ``[[n]]`` جایگزین می‌شوند و پس از ترجمه با متن اصلی
بازگردانی می‌شوند. اگر مدل جای‌نگهداری را حذف کند، محتوای اصلی به انتهای متن اضافه می‌شود تا
هیچ فرمول یا کدی گم نشود.
"""
from __future__ import annotations

import re

PLACEHOLDER_RE = re.compile(r"\[\[\s*(\d+)\s*\]\]")

# ترتیب مهم است: الگوهای بزرگ‌تر (بلوک کد و ریاضی نمایشی) پیش از الگوهای کوچک بررسی می‌شوند.
_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"```.*?```", re.S),  # بلوک کد
    re.compile(r"\$\$.*?\$\$", re.S),  # ریاضی نمایشی
    re.compile(r"`[^`\n]+`"),  # کد درون‌خطی
    re.compile(r"\\begin\{[^}]+\}.*?\\end\{[^}]+\}", re.S),  # محیط LaTeX
    re.compile(r"\\\(.*?\\\)|\\\[.*?\\\]", re.S),  # ریاضی با \\( \\) و \\[ \\]
    # فرمان LaTeX با آرگومان‌های ساده: \nabla، \frac{a}{b}، \mathbf{x}
    re.compile(r"\\[A-Za-z]+(?:\s*(?:\{[^{}\n]*\}|\[[^\]\n]*\]))*"),
    re.compile(r"(?<![\\$])\$(?!\$)[^$\n]{1,300}\$"),  # ریاضی درون‌خطی
    re.compile(r"https?://[^\s<>()]+"),  # لینک
    re.compile(r"\[\d+(?:\s*[-,–]\s*\d+)*\]"),  # ارجاع عددی مثل [12] یا [3, 5]
    re.compile(
        r"\b(?:Figure|Fig\.|Table|Equation|Eq\.|Section|Sec\.|Chapter|Ch\.|Algorithm|Theorem|"
        r"Lemma|Definition|Corollary|Proposition|Appendix|Step)\s+\d+(?:\.\d+)*",
        re.I,
    ),  # ارجاع به شکل/جدول/معادله/بخش
]


def _find_spans(source: str) -> list[tuple[int, int, str]]:
    candidates: list[tuple[int, int, int, str]] = []
    for priority, pattern in enumerate(_PATTERNS):
        for match in pattern.finditer(source):
            if match.end() > match.start():
                candidates.append((match.start(), match.end(), priority, match.group(0)))
    # اولویت با شروع زودتر، سپس طول بیشتر، سپس الگوی بالاتر در فهرست
    candidates.sort(key=lambda item: (item[0], -(item[1] - item[0]), item[2]))
    chosen: list[tuple[int, int, str]] = []
    cursor = 0
    for start, end, _priority, value in candidates:
        if start < cursor:
            continue
        chosen.append((start, end, value))
        cursor = end
    return chosen


def protect_text(text: str) -> tuple[str, list[str]]:
    """متن را به نسخه دارای جای‌نگهدار و فهرست بخش‌های محافظت‌شده تبدیل می‌کند."""
    source = text or ""
    chosen = _find_spans(source)
    parts: list[str] = []
    spans: list[str] = []
    position = 0
    for index, (start, end, value) in enumerate(chosen):
        parts.append(source[position:start])
        parts.append(f"[[{index}]]")
        spans.append(value)
        position = end
    parts.append(source[position:])
    return "".join(parts), spans


def visible_text(text: str) -> str:
    """متن بدون بخش‌های محافظت‌شده (کد، فرمول، لینک) برای تطبیق اصطلاحات واژه‌نامه."""
    source = text or ""
    chosen = _find_spans(source)
    parts: list[str] = []
    position = 0
    for start, end, _value in chosen:
        parts.append(source[position:start])
        parts.append(" ")
        position = end
    parts.append(source[position:])
    return "".join(parts)


def restore_text(text: str, spans: list[str]) -> tuple[str, list[str]]:
    """جای‌نگهدارها را با محتوای اصلی برمی‌گرداند. خروجی: (متن نهایی، بخش‌های گم‌شده)."""
    used: set[int] = set()

    def replace(match: re.Match[str]) -> str:
        index = int(match.group(1))
        if 0 <= index < len(spans) and index not in used:
            used.add(index)
            return spans[index]
        return match.group(0)

    restored = PLACEHOLDER_RE.sub(replace, text or "")
    missing = [spans[i] for i in range(len(spans)) if i not in used]
    if missing:
        restored = restored.rstrip() + " " + " ".join(missing)
    return restored.strip(), missing


def placeholder_count(text: str) -> int:
    return len(PLACEHOLDER_RE.findall(text or ""))
