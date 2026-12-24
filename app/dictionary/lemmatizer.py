"""تشخیص شکل پایه (Lemma) با قواعد صرفی انگلیسی. خروجی همیشه فقط «کاندیدها» هستند؛
کلمه اصلی همیشه جداگانه جست‌وجو می‌شود تا Lemma نامطمئن باعث حذف نتیجه نشود.
"""
from __future__ import annotations


def lemma_candidates(word: str) -> list[str]:
    w = (word or "").strip().lower()
    if not w or not w.isalpha():
        return []
    out: list[str] = []

    def add(value: str) -> None:
        if value and value != w and len(value) >= 2 and value not in out:
            out.append(value)

    if w.endswith("ies") and len(w) > 4:
        add(w[:-3] + "y")
    if w.endswith("ves") and len(w) > 4:
        add(w[:-3] + "f")
        add(w[:-3] + "fe")
    if w.endswith("es") and len(w) > 3:
        add(w[:-2])
        add(w[:-1])
    if w.endswith("s") and not w.endswith("ss") and len(w) > 2:
        add(w[:-1])

    if w.endswith("ing") and len(w) > 4:
        stem = w[:-3]
        add(stem)
        add(stem + "e")
        if len(stem) >= 2 and stem[-1] == stem[-2]:
            add(stem[:-1])
        if stem.endswith("y"):
            pass

    if w.endswith("ied") and len(w) > 4:
        add(w[:-3] + "y")
    if w.endswith("ed") and len(w) > 3:
        stem = w[:-2]
        add(stem)
        add(w[:-1])
        if len(stem) >= 2 and stem[-1] == stem[-2]:
            add(stem[:-1])

    if w.endswith("er") and len(w) > 3:
        add(w[:-2])
        add(w[:-1])
    if w.endswith("est") and len(w) > 4:
        add(w[:-3])
        add(w[:-2])
    if w.endswith("ly") and len(w) > 3:
        add(w[:-2])

    return out
