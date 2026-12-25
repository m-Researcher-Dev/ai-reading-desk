"""ارزیابی کیفیت و سرعت ترجمه Hy-MT3 روی نمونه‌های چندحوزه‌ای (نیازمند نصب مدل Hy-MT3).

این اسکریپت مدل را دانلود نمی‌کند. اگر مدل نصب نباشد، پیام می‌دهد و خارج می‌شود.
خروجی: یک فایل JSON و یک فایل Markdown با متن اصلی، ترجمه، زمان و مصرف حافظه، برای بازبینی انسانی.

استفاده:
    python scripts/eval_translation.py --out exports/eval-hy-mt3.md
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.context import AppContext  # noqa: E402
from app.translation.engine import HY_MT3, TranslationEngine  # noqa: E402


def gpu_memory_mb() -> str:
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.used,memory.total", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        return out.stdout.strip().splitlines()[0] if out.stdout.strip() else "unknown"
    except Exception:
        return "unknown"


def ollama_ps(host: str) -> dict:
    try:
        with urllib.request.urlopen(host.rstrip("/") + "/api/ps", timeout=3) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        for item in data.get("models") or []:
            if "hy-mt3" in str(item.get("name") or "").lower() or "hy-mt3" in str(item.get("model") or "").lower():
                return {"size": item.get("size"), "size_vram": item.get("size_vram")}
    except Exception:
        pass
    return {}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--samples", default=str(ROOT / "tests" / "data" / "translation_samples.json"))
    parser.add_argument("--out", default=str(ROOT / "exports" / "eval-hy-mt3.md"))
    parser.add_argument("--style", default="scientific")
    args = parser.parse_args()

    samples = json.loads(Path(args.samples).read_text(encoding="utf-8"))["samples"]
    ctx = AppContext(data_dir=Path(args.samples).parent / ".eval-data", export_dir=Path(args.out).parent)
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
        started = time.time()
        try:
            result = engine.translate(sample["text"], style=args.style)
            elapsed = time.time() - started
            rows.append(
                {
                    "id": sample["id"],
                    "domain": sample["domain"],
                    "source": sample["text"],
                    "translation": result["translation"],
                    "seconds": round(elapsed, 2),
                    "protected": result.get("protected_count", 0),
                    "missing_protected": result.get("missing_protected", []),
                    "ok": True,
                }
            )
        except Exception as exc:
            rows.append(
                {
                    "id": sample["id"],
                    "domain": sample["domain"],
                    "source": sample["text"],
                    "translation": "",
                    "seconds": round(time.time() - started, 2),
                    "error": str(exc),
                    "ok": False,
                }
            )
        print(f"[{index}/{len(samples)}] {sample['id']} ({sample['domain']}) — {rows[-1]['seconds']}s")
    total_elapsed = time.time() - total_start
    ps = ollama_ps(str(ctx.settings.get("ollama_host") or "http://127.0.0.1:11434"))
    gpu = gpu_memory_mb()

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        "\n".join(
            [
                "# Hy-MT3-1.8B Q4_K_M evaluation (Generated Test Data — not human reference)",
                "",
                f"- model: `{HY_MT3['ollama_model']}` — backend: {status['backend']} — style: {args.style}",
                f"- samples: {len(samples)} — ok: {sum(1 for r in rows if r['ok'])} — total: {total_elapsed:.1f}s",
                f"- ollama /api/ps (bytes): {ps or 'not loaded / not available'} — nvidia-smi used/total MiB: {gpu}",
                "",
                "| id | domain | seconds | protected | translation (first 160 chars) |",
                "|---|---|---|---|---|",
            ]
            + [
                f"| {r['id']} | {r['domain']} | {r['seconds']} | {r.get('protected', '-')} | "
                f"{r.get('translation', '')[:160].replace('|', '\\\\|').replace(chr(10), ' ')} |"
                for r in rows
            ]
            + ["", "## Full results", "", "```json", json.dumps(rows, ensure_ascii=False, indent=2), "```", ""]
        ),
        encoding="utf-8",
    )
    out.with_suffix(".json").write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    print("Report:", out)
    ctx.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
