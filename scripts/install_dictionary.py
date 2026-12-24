"""نصب یک دیکشنری محلی (StarDict/CSV/JSON) در پوشه data/dictionaries و ثبت مشخصات آن.

استفاده:
    python scripts/install_dictionary.py <path-to-dictionary> --name "..." --version "..." --license "..." --source-url "..."
بدون آرگومان، بسته آزاد English-Persian Dictionary v3.1 (MIT) را از GitHub دانلود و نصب می‌کند.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.dictionary.importer import import_dictionary  # noqa: E402
from app.dictionary.package import BUNDLED_PACKAGE, download_package  # noqa: E402
from app.core import paths  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Install a local dictionary for AI Reading Desk")
    parser.add_argument("source", nargs="?", help="StarDict (.ifo / zip), CSV/TSV or JSON file")
    parser.add_argument("--name")
    parser.add_argument("--version")
    parser.add_argument("--license")
    parser.add_argument("--source-url")
    parser.add_argument("--db-name", default="en-fa-v3.1")
    args = parser.parse_args()

    dict_dir = paths.dictionaries_dir()
    source = Path(args.source) if args.source else None
    if source is None:
        zip_path = dict_dir / "English-Persian-v3.1-stardict.zip"
        if not zip_path.exists():
            print(
                f"Downloading bundled dictionary ({BUNDLED_PACKAGE['size_bytes'] / 1_000_000:.1f} MB, "
                f"{BUNDLED_PACKAGE['license']}) ..."
            )
            download_package(zip_path, progress=lambda done, total: None)
        source = zip_path
        name = args.name or BUNDLED_PACKAGE["name"]
        version = args.version or BUNDLED_PACKAGE["version"]
        license_name = args.license or BUNDLED_PACKAGE["license"]
        source_url = args.source_url or BUNDLED_PACKAGE["source_url"]
    else:
        name = args.name
        version = args.version
        license_name = args.license
        source_url = args.source_url

    meta = import_dictionary(
        source,
        dict_dir,
        name=name,
        version=version,
        license=license_name,
        source_url=source_url,
        db_name=args.db_name,
    )
    print(json.dumps(meta, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
