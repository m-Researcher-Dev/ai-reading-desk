"""مسیرهای پایه برنامه. همه مسیرها از یک نقطه کنترل می‌شوند تا تست و بسته‌بندی ساده باشد."""
from __future__ import annotations

import os
import sys
from pathlib import Path

APP_NAME = "AI Reading Desk"
APP_VERSION = "1.0.0"


def project_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[2]


def data_dir() -> Path:
    override = os.environ.get("ARD_DATA_DIR")
    path = Path(override).expanduser().resolve() if override else project_root() / "data"
    path.mkdir(parents=True, exist_ok=True)
    return path


def dictionaries_dir() -> Path:
    path = data_dir() / "dictionaries"
    path.mkdir(parents=True, exist_ok=True)
    return path


def exports_dir() -> Path:
    override = os.environ.get("ARD_EXPORT_DIR")
    path = Path(override).expanduser().resolve() if override else project_root() / "exports"
    path.mkdir(parents=True, exist_ok=True)
    return path


def assets_dir() -> Path:
    return project_root() / "assets"


def default_db_path() -> Path:
    return data_dir() / "app.db"
