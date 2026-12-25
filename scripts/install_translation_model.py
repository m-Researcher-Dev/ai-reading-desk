"""نصب آگاهانه مدل ترجمه Hy-MT3-1.8B-GGUF (Q4_K_M) از Hugging Face با Ollama.

این اسکریپت فقط وقتی اجرا شود که کاربر خودش تصمیم به دانلود ۱٫۳۵ گیگابایت داده باشد.
برنامه اصلی هرگز این اسکریپت یا دانلود را خودکار اجرا نمی‌کند.

استفاده:
    python scripts/install_translation_model.py            # فقط اطلاعات و بررسی وضعیت
    python scripts/install_translation_model.py --yes      # دانلود مدل (حدود ۱٫۳۵ گیگابایت)
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.ai_engine.ollama import AIError, CancelledError  # noqa: E402
from app.translation.engine import HY_MT3, OllamaTranslationBackend, install_hy_mt3  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Install the Hy-MT3-1.8B translation model with Ollama.")
    parser.add_argument("--yes", action="store_true", help="Actually download the model (about 1.35 GB).")
    parser.add_argument("--host", default="http://127.0.0.1:11434", help="Ollama host URL.")
    args = parser.parse_args()

    backend = OllamaTranslationBackend(args.host)
    print(f"Model:   {HY_MT3['name']} ({HY_MT3['quant']})")
    print(f"Source:  {HY_MT3['model_page']}")
    print(f"License: {HY_MT3['license']}")
    print(f"Size:    {HY_MT3['size_bytes']:,} bytes (about {HY_MT3['size_bytes'] / (1024 ** 3):.2f} GB)")
    print(f"SHA256:  {HY_MT3['sha256']}")
    print(f"Command: {HY_MT3['pull_command']}")
    if not backend.online():
        print("ERROR: Ollama is not reachable at", args.host)
        return 1
    existing = backend.find_model()
    if existing:
        print("ALREADY INSTALLED:", existing)
        return 0
    if not args.yes:
        print("The model is NOT installed. Run again with --yes to download it.")
        return 0

    last = {"status": "", "percent": -1}

    def on_progress(chunk: dict) -> None:
        total = int(chunk.get("total") or 0)
        completed = int(chunk.get("completed") or 0)
        percent = int(completed * 100 / total) if total else -1
        status = str(chunk.get("status") or "")
        if status != last["status"] or (percent >= 0 and percent // 5 != last["percent"]):
            print(f"{status} {percent if percent >= 0 else ''}")
            last["status"] = status
            last["percent"] = percent // 5 if percent >= 0 else -1

    try:
        install_hy_mt3(args.host, on_progress=on_progress, backend=backend)
    except CancelledError:
        print("Cancelled.")
        return 130
    except AIError as exc:
        print("ERROR:", exc)
        return 1
    print("Installed:", backend.find_model() or HY_MT3["ollama_model"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
