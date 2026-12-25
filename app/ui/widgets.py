"""توابع کمکی رابط کاربری: رندر HTML امن، نقش‌های ظاهری و قالب‌بندی متن."""
from __future__ import annotations

import html
from typing import Any

from app.learning.glossary import STATUS_LABELS
from app.learning.review import ERROR_TYPE_LABELS, VERDICT_LABELS


def esc(value: Any) -> str:
    return html.escape("" if value is None else str(value))


def set_role(widget, role: str) -> None:
    widget.setProperty("role", role)
    try:
        widget.style().unpolish(widget)
        widget.style().polish(widget)
    except Exception:
        pass


def set_tone(widget, tone: str | None) -> None:
    """رنگ معنایی (success/warning/error/info/primary) را روی ویجت اعمال می‌کند."""
    widget.setProperty("tone", tone or "")
    try:
        widget.style().unpolish(widget)
        widget.style().polish(widget)
    except Exception:
        pass


def make_badge(text: str, tone: str | None = None):
    """برچسب کوچک وضعیت (Status Badge) با رنگ معنایی."""
    from PySide6.QtWidgets import QLabel

    badge = QLabel(text)
    badge.setProperty("role", "badge")
    if tone:
        badge.setProperty("tone", tone)
    return badge


def update_badge(badge, text: str, tone: str | None = None) -> None:
    badge.setText(text)
    set_tone(badge, tone)
    set_role(badge, "badge")


def ltr(text: str) -> str:
    return f'<div dir="ltr" style="text-align:left">{text}</div>'


def rtl(text: str) -> str:
    return f'<div dir="rtl" style="text-align:right">{text}</div>'


def format_duration(seconds: int) -> str:
    seconds = max(0, int(seconds or 0))
    if seconds < 60:
        return f"{seconds} ثانیه"
    minutes = seconds // 60
    hours = minutes // 60
    minutes = minutes % 60
    if hours:
        return f"{hours} ساعت و {minutes} دقیقه"
    return f"{minutes} دقیقه"


def render_word_html(
    result: dict[str, Any], ipa_list: list[str], sentence: str = "", *, show_header: bool = True
) -> str:
    word = result.get("word") or ""
    parts: list[str] = []
    if not result.get("found"):
        sources = result.get("sources") or []
        if not sources:
            parts.append(
                rtl(
                    "هیچ دیکشنری محلی نصب نشده است. از «تنظیمات ← دیکشنری‌ها» می‌توانید دیکشنری وارد کنید یا "
                    "بسته آزاد را نصب کنید. برای معنی واژه، دکمه «توضیح با هوش مصنوعی» را بزنید."
                )
            )
        else:
            if show_header:
                parts.append(f"<p style='font-size:16px;font-weight:700'>{ltr(esc(word))}</p>")
            parts.append(
                rtl(
                    f"واژه «{esc(word)}» در دیکشنری‌های محلی پیدا نشد. هیچ معنی ساختگی نمایش داده نمی‌شود. "
                    "می‌توانید معنی این واژه را با هوش مصنوعی محلی بررسی کنید."
                )
            )
        return "".join(parts)

    if show_header:
        parts.append(f"<p style='font-size:18px;font-weight:700;margin:0 0 2px 0'>{ltr(esc(word))}</p>")
        lemma = result.get("lemma") or ""
        meta_bits: list[str] = []
        if lemma and lemma.lower() != word.lower():
            meta_bits.append(f"شکل پایه: <b>{esc(lemma)}</b>")
        if ipa_list:
            meta_bits.append("تلفظ: " + esc(" / ".join(ipa_list)))
        if meta_bits:
            parts.append(rtl(" &nbsp;|&nbsp; ".join(meta_bits)))
    entries = result.get("entries") or []
    shown = 0
    for entry in entries:
        if shown >= 8:
            break
        shown += 1
        pos = entry.get("pos")
        head = f"<span style='font-size:11px;color:#6b7280'>{esc(entry.get('source') or '')}"
        if entry.get("license"):
            head += f" — {esc(entry['license'])}"
        head += "</span>"
        block = ["<hr style='border:none;border-top:1px solid #e5e7eb;margin:6px 0'>" if shown > 1 or not show_header else ""]
        if pos:
            block.append(rtl(f"<span style='font-weight:600'>{esc(pos)}</span>"))
        definition = esc(entry.get("definition") or "").replace("\n", "<br>")
        block.append(rtl(definition))
        if entry.get("ipa"):
            block.append(ltr(f"IPA: {esc(entry['ipa'])}"))
        if entry.get("example"):
            block.append(ltr("Example: " + esc(entry["example"])))
        block.append(ltr(head))
        parts.append("".join(block))
    if sentence:
        parts.append("<hr style='border:none;border-top:1px solid #e5e7eb;margin:8px 0'>")
        parts.append(rtl("<span style='color:#6b7280'>جمله زمینه:</span>"))
        parts.append(ltr(esc(sentence)))
    return "".join(parts)


def render_dictionary_ai_html(data: dict[str, Any], sentence: str = "") -> str:
    if data.get("raw"):
        return rtl("پاسخ مدل قابل خواندن نبود. دوباره تلاش کنید یا مدل دیگری انتخاب کنید.")
    if not data.get("known"):
        return rtl(
            "مدل این واژه را یک کلمه یا اصطلاح معتبر انگلیسی تشخیص نداد و معنی نساخت. "
            "املای واژه را بررسی کنید."
        )
    parts: list[str] = []
    word = data.get("word") or ""
    parts.append(ltr(f"<span style='font-size:15px;font-weight:700'>{esc(word)}</span>"))
    meta: list[str] = []
    if data.get("part_of_speech"):
        meta.append(esc(data["part_of_speech"]))
    if data.get("ipa"):
        meta.append(esc(data["ipa"]))
    if data.get("lemma") and str(data["lemma"]).lower() != word.lower():
        meta.append("شکل پایه: " + esc(data["lemma"]))
    if meta:
        parts.append(ltr(" &nbsp;|&nbsp; ".join(meta)))
    if data.get("meanings_fa"):
        parts.append(rtl("<b>معنی فارسی:</b>"))
        parts.append(rtl(esc("، ".join(data["meanings_fa"]))))
    if data.get("definition_en"):
        parts.append(rtl("<b>تعریف انگلیسی:</b>"))
        parts.append(ltr(esc(data["definition_en"])))
    if data.get("example_en"):
        parts.append(rtl("<b>مثال:</b>"))
        parts.append(ltr(esc(data["example_en"])))
        if data.get("example_fa"):
            parts.append(rtl(esc(data["example_fa"])))
    if data.get("contextual_meaning"):
        parts.append(rtl("<b>معنی در این متن:</b>"))
        parts.append(rtl(esc(data["contextual_meaning"])))
    if sentence:
        parts.append(rtl("<span style='font-size:11px;color:#6b7280'>جمله زمینه:</span>"))
        parts.append(ltr(f"<span style='font-size:12px'>{esc(sentence)}</span>"))
    return "".join(parts)


def render_translation_html(data: dict[str, Any]) -> str:
    parts: list[str] = []
    translation = esc(data.get("translation") or "").replace("\n", "<br>")
    parts.append(rtl(f"<div style='font-size:15px;line-height:1.9'>{translation}</div>"))
    terms = data.get("terms") or []
    if terms:
        parts.append("<hr style='border:none;border-top:1px solid #e5e7eb;margin:10px 0'>")
        parts.append(rtl("<b>اصطلاحات تخصصی</b>"))
        rows = [
            "<table width='100%' cellspacing='0' cellpadding='4' border='1' style='border-collapse:collapse;border-color:#d9dee6'>",
            "<tr style='background:#f1f5f9'><th>English</th><th>فارسی</th><th>توضیح</th></tr>",
        ]
        for term in terms:
            if not isinstance(term, dict):
                continue
            rows.append(
                "<tr>"
                f"<td dir='ltr' align='left'>{esc(term.get('english'))}</td>"
                f"<td dir='rtl' align='right'>{esc(term.get('persian'))}</td>"
                f"<td dir='rtl' align='right'>{esc(term.get('note'))}</td>"
                "</tr>"
            )
        rows.append("</table>")
        parts.append("".join(rows))
    notes = (data.get("notes") or "").strip()
    if notes:
        parts.append("<hr style='border:none;border-top:1px solid #e5e7eb;margin:10px 0'>")
        parts.append(rtl("<b>توضیحات</b>"))
        parts.append(rtl(esc(notes).replace("\n", "<br>")))
    source = (data.get("source_text") or "").strip()
    if source:
        parts.append("<hr style='border:none;border-top:1px solid #e5e7eb;margin:10px 0'>")
        parts.append(rtl("<span style='color:#6b7280;font-size:12px'>متن اصلی (انگلیسی)</span>"))
        parts.append(ltr(f"<div style='font-size:12px;line-height:1.7'>{esc(source).replace(chr(10), '<br>')}</div>"))
    meta_bits = []
    if data.get("model"):
        meta_bits.append(f"مدل: {esc(data['model'])}")
    if data.get("cached"):
        meta_bits.append("پاسخ از Cache")
    if data.get("glossary_used"):
        meta_bits.append(f"واژه‌نامه کتاب: {int(data['glossary_used'])} اصطلاح")
    if meta_bits:
        parts.append(rtl(f"<span style='font-size:11px;color:#6b7280'>{' — '.join(meta_bits)}</span>"))
    return "".join(parts)


_VERDICT_COLORS = {
    "correct": ("#dcfce7", "#166534"),
    "correct_different_wording": ("#dcfce7", "#166534"),
    "acceptable_unnatural": ("#fef3c7", "#92400e"),
    "incomplete": ("#fee2e2", "#991b1b"),
    "wrong": ("#fee2e2", "#991b1b"),
}


def render_review_html(data: dict[str, Any]) -> str:
    parts: list[str] = []
    verdict = data.get("verdict") or "incomplete"
    bg, fg = _VERDICT_COLORS.get(verdict, ("#e5e7eb", "#374151"))
    verdict_fa = data.get("verdict_fa") or VERDICT_LABELS.get(verdict, verdict)
    parts.append(
        rtl(
            f"<span style='background:{bg};color:{fg};font-weight:700;padding:3px 10px;border-radius:8px'>"
            f"وضعیت ترجمه: {esc(verdict_fa)}</span>"
        )
    )
    if data.get("overall_feedback"):
        parts.append(rtl(f"<p>{esc(data['overall_feedback']).replace(chr(10), '<br>')}</p>"))
    correct_parts = data.get("correct_parts") or []
    if correct_parts:
        parts.append(rtl("<b>بخش‌های درست ترجمه‌شده</b>"))
        items = "".join(f"<li dir='rtl'>{esc(p)}</li>" for p in correct_parts)
        parts.append(f"<ul dir='rtl' style='margin:4px 0 8px 0'>{items}</ul>")
    errors = data.get("errors") or []
    if errors:
        parts.append("<hr style='border:none;border-top:1px solid #e5e7eb;margin:10px 0'>")
        parts.append(rtl("<b>اشکالات و دلیل آن‌ها</b>"))
        for error in errors:
            err_type = error.get("type_fa") or ERROR_TYPE_LABELS.get(error.get("type") or "", error.get("type") or "")
            block = ["<div style='margin:6px 0;padding:6px;border:1px solid #e5e7eb;border-radius:6px'>"]
            block.append(rtl(f"<b style='color:#b45309'>{esc(err_type)}</b>"))
            if error.get("source"):
                block.append(ltr(f"<span style='font-size:12px'>متن اصلی: {esc(error['source'])}</span>"))
            if error.get("user_text"):
                block.append(rtl(f"ترجمه شما: <span style='color:#b91c1c'>{esc(error['user_text'])}</span>"))
            if error.get("suggested_text"):
                block.append(rtl(f"پیشنهاد: <span style='color:#15803d'>{esc(error['suggested_text'])}</span>"))
            if error.get("explanation"):
                block.append(rtl(f"<span style='font-size:12px'>{esc(error['explanation'])}</span>"))
            block.append("</div>")
            parts.append("".join(block))
    suggested = data.get("suggested_translation") or ""
    if suggested:
        parts.append("<hr style='border:none;border-top:1px solid #e5e7eb;margin:10px 0'>")
        parts.append(rtl("<b>ترجمه پیشنهادی</b>"))
        parts.append(rtl(f"<div style='line-height:1.9'>{esc(suggested).replace(chr(10), '<br>')}</div>"))
    if data.get("encouragement"):
        parts.append(rtl(f"<p style='font-size:12px;color:#6b7280'>💡 {esc(data['encouragement'])}</p>"))
    source = (data.get("source_text") or "").strip()
    if source:
        parts.append("<hr style='border:none;border-top:1px solid #e5e7eb;margin:10px 0'>")
        parts.append(rtl("<span style='color:#6b7280;font-size:12px'>متن اصلی (انگلیسی)</span>"))
        parts.append(ltr(f"<div style='font-size:12px;line-height:1.7'>{esc(source).replace(chr(10), '<br>')}</div>"))
    meta_bits = []
    if data.get("model"):
        meta_bits.append(f"مدل: {esc(data['model'])}")
    if data.get("cached"):
        meta_bits.append("پاسخ از Cache")
    if meta_bits:
        parts.append(rtl(f"<span style='font-size:11px;color:#6b7280'>{' — '.join(meta_bits)}</span>"))
    return "".join(parts)


def render_glossary_table(terms: list[dict[str, Any]]) -> str:
    """جدول HTML واژه‌نامه برای نمایش در پنل."""
    if not terms:
        return ""
    rows = ["<table width='100%' cellspacing='0' cellpadding='4' border='1' style='border-collapse:collapse'>"]
    for t in terms:
        rows.append("<tr>")
        rows.append(f"<td dir='ltr'>{esc(t.get('english_term'))}</td>")
        rows.append(f"<td>{esc(STATUS_LABELS.get(t.get('learning_status') or 'new'))}</td>")
        rows.append("</tr>")
    rows.append("</table>")
    return "".join(rows)
