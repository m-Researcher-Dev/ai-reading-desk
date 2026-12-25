"""ارزیابی واقعی واژه‌نامه سند/حوزه/عمومی با Hy-MT3 روی نمونه‌های چندحوزه‌ای.

برای هر نمونه، دو ترجمه انجام می‌شود: بدون واژه‌نامه و با واژه‌نامه مؤثر (Document > Domain > Global).
سپس بررسی می‌شود معادل‌های فارسی انتخاب‌شده از واژه‌نامه در ترجمه آمده‌اند یا نه.
خروجی برای بازبینی انسانی است؛ این اعداد جای بازبینی انسانی را نمی‌گیرند.

استفاده:
    python scripts/eval_glossary.py --out exports/eval-glossary-layers.md
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.context import AppContext  # noqa: E402
from app.translation.engine import HY_MT3, TranslationEngine  # noqa: E402
from app.translation.protect import visible_text  # noqa: E402

SAMPLE_DOMAIN_MAP = {
    "general_nonfiction": "general",
    "mathematics_linear_algebra": "math",
    "computer_science_algorithms": "cs",
    "ai_machine_learning": "ai_ml",
    "cybersecurity_networking": "security",
    "physics_engineering": "physics",
    "biology_chemistry": "biology",
    "medicine": "medicine",
    "economics_finance": "economics",
    "law_social_science": "law",
    "philosophy_history": "philosophy",
    "psychology": "psychology",
    "technical_documentation": "technical",
}


def _normalize(text: str) -> str:
    text = (text or "").replace("\u200c", " ").replace("\u064a", "\u06cc").replace("\u0643", "\u06a9")
    text = re.sub(r"[\u064b-\u0652]", "", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip().lower()


def present(equivalent: str, translation: str) -> bool:
    """آیا معادل فارسی در ترجمه آمده است؟ (برای عبارت‌های چندبخشی، وجود همه واژه‌ها کافی است)"""
    haystack = _normalize(translation)
    needle = _normalize(equivalent)
    if not needle:
        return False
    if needle in haystack:
        return True
    parts = [p for p in re.split(r"[\s،,;()/]+", needle) if len(p) > 2]
    return bool(parts) and all(p in haystack for p in parts)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--samples", default=str(ROOT / "tests" / "data" / "translation_samples.json"))
    parser.add_argument("--out", default=str(ROOT / "exports" / "eval-glossary-layers.md"))
    args = parser.parse_args()

    samples = json.loads(Path(args.samples).read_text(encoding="utf-8"))["samples"]
    data_dir = Path(args.out).parent / ".eval-glossary-data"
    ctx = AppContext(data_dir=data_dir, export_dir=Path(args.out).parent)
    engine = TranslationEngine(ctx.settings)
    status = engine.status()
    if not status["installed"]:
        print("Hy-MT3 is NOT installed. Install it explicitly first:")
        print("  ", HY_MT3["pull_command"])
        ctx.close()
        return 2

    rows: list[dict] = []
    total_start = time.time()
    for index, sample in enumerate(samples, 1):
        domain = SAMPLE_DOMAIN_MAP.get(sample["domain"], "general")
        # مثل خود برنامه: اصطلاحات فقط از متن قابل ترجمه (بدون کد/فرمول) انتخاب می‌شوند
        glossary = ctx.termbase.resolve(
            None, domain=domain if domain != "general" else None, text=visible_text(sample["text"])
        )
        # Baseline: no glossary
        t0 = time.time()
        base = engine.translate(sample["text"], glossary={})
        base_seconds = time.time() - t0
        # With glossary
        t0 = time.time()
        guided = engine.translate(sample["text"], glossary=glossary)
        guided_seconds = time.time() - t0
        hits_base = [en for en, fa in glossary.items() if present(fa, base["translation"])]
        hits_guided = [en for en, fa in glossary.items() if present(fa, guided["translation"])]
        rows.append(
            {
                "id": sample["id"],
                "domain": domain,
                "source": sample["text"],
                "glossary": glossary,
                "baseline": base["translation"],
                "guided": guided["translation"],
                "baseline_seconds": round(base_seconds, 2),
                "guided_seconds": round(guided_seconds, 2),
                "baseline_hits": hits_base,
                "guided_hits": hits_guided,
                "missing_protected": guided.get("missing_protected") or [],
            }
        )
        print(f"[{index}/{len(samples)}] {sample['id']} ({domain}) terms={len(glossary)} base={len(hits_base)} guided={len(hits_guided)}")
    total_elapsed = time.time() - total_start

    with_terms = [r for r in rows if r["glossary"]]
    total_terms = sum(len(r["glossary"]) for r in with_terms)
    hits_base = sum(len(r["baseline_hits"]) for r in with_terms)
    hits_guided = sum(len(r["guided_hits"]) for r in with_terms)
    fully_base = sum(1 for r in with_terms if len(r["baseline_hits"]) == len(r["glossary"]))
    fully_guided = sum(1 for r in with_terms if len(r["guided_hits"]) == len(r["glossary"]))
    protected_missing = sum(len(r["missing_protected"]) for r in rows)

    by_domain: dict[str, dict[str, int]] = {}
    for r in with_terms:
        item = by_domain.setdefault(r["domain"], {"samples": 0, "terms": 0, "base": 0, "guided": 0})
        item["samples"] += 1
        item["terms"] += len(r["glossary"])
        item["base"] += len(r["baseline_hits"])
        item["guided"] += len(r["guided_hits"])

    # ثبات اصطلاح: برای هر اصطلاح تکراری در چند نمونه، یکسان بودن معادل فارسی در خروجی
    consistency: dict[str, dict[str, int]] = {}
    for r in rows:
        for en, fa in r["glossary"].items():
            if not present(fa, r["guided"]):
                continue
            key = en
            consistency.setdefault(key, {"samples": 0, "guided_ok": 0, "base_ok": 0})
    for r in rows:
        for en, fa in r["glossary"].items():
            if en in consistency:
                consistency[en]["samples"] += 1
                if present(fa, r["guided"]):
                    consistency[en]["guided_ok"] += 1
                if present(fa, r["baseline"]):
                    consistency[en]["base_ok"] += 1

    lines = [
        "# Hy-MT3-1.8B Q4_K_M — سه‌لایه Glossary evaluation",
        "",
        "> داده‌های آزمایشی: Generated Test Data (نه ترجمه مرجع انسانی). خروجی‌ها باید بازبینی انسانی شوند.",
        "",
        f"- samples: {len(samples)} — with glossary terms: {len(with_terms)} — total time: {total_elapsed:.1f}s",
        f"- term hits (glossary terms present in translation): baseline {hits_base}/{total_terms} "
        f"({hits_base / max(1, total_terms):.1%}) → with layered glossary {hits_guided}/{total_terms} "
        f"({hits_guided / max(1, total_terms):.1%})",
        f"- samples with all glossary terms present: baseline {fully_base}/{len(with_terms)} → guided {fully_guided}/{len(with_terms)}",
        f"- missing protected spans (formulas/code/citations): {protected_missing}",
        "",
        "## By domain",
        "",
        "| domain | samples | terms | baseline hits | guided hits |",
        "|---|---|---|---|---|",
    ]
    for domain, item in sorted(by_domain.items()):
        lines.append(
            f"| {domain} | {item['samples']} | {item['terms']} | {item['base']} | {item['guided']} |"
        )
    lines += [
        "",
        "## Examples (before / after glossary)",
        "",
    ]
    for r in with_terms:
        lines += [
            f"### {r['id']} ({r['domain']})",
            "",
            f"**Source:** {r['source']}",
            "",
            f"**Glossary sent:** " + "; ".join(f"{en} = {fa}" for en, fa in r["glossary"].items()),
            "",
            f"**Baseline ({r['baseline_seconds']}s):** {r['baseline']}",
            "",
            f"**With glossary ({r['guided_seconds']}s):** {r['guided']}",
            "",
            f"- baseline hits: {r['baseline_hits']}",
            f"- guided hits: {r['guided_hits']}",
            "",
        ]
    lines += ["## Full results", "", "```json", json.dumps(rows, ensure_ascii=False, indent=2), "```", ""]
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines), encoding="utf-8")
    out.with_suffix(".json").write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    print("Report:", out)
    ctx.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
