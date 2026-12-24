"""تلفظ آوایی (IPA) آفلاین بر پایه CMUdict از طریق بسته eng_to_ipa.

اگر تلفظ معتبر پیدا نشود، لیست خالی برمی‌گردد تا برنامه تلفظ ساختگی نسازد.
"""
from __future__ import annotations


def lookup_ipa(word: str) -> list[str]:
    w = (word or "").strip().lower()
    if not w or not w.replace("-", "").isalpha():
        return []
    try:
        import warnings

        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            import eng_to_ipa

            results = eng_to_ipa.ipa_list(w)
    except Exception:
        return []
    out: list[str] = []
    for item in results or []:
        if isinstance(item, (list, tuple)) and item:
            value = str(item[0])
        else:
            value = str(item)
        if value and not value.startswith("*") and value not in out:
            out.append(value)
    return out[:2]
