"""نقطه شروع برنامه AI Reading Desk."""
from __future__ import annotations

import logging
import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _setup_logging() -> None:
    try:
        from app.core import paths

        log_dir = paths.data_dir() / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        logging.basicConfig(
            filename=str(log_dir / "reading_desk.log"),
            level=logging.INFO,
            format="%(asctime)s %(levelname)s %(message)s",
            encoding="utf-8",
        )
    except Exception:
        logging.basicConfig(level=logging.INFO)


def main() -> int:
    _setup_logging()
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication, QMessageBox

    app = QApplication(sys.argv)
    app.setApplicationName("AI Reading Desk")
    app.setOrganizationName("AI Reading Desk")
    app.setLayoutDirection(Qt.RightToLeft)

    from app.core.context import AppContext
    from app.database.db import DatabaseError
    from app.ui.main_window import MainWindow

    try:
        ctx = AppContext()
    except DatabaseError as exc:
        QMessageBox.critical(None, "خطای پایگاه داده", str(exc))
        return 1
    except Exception as exc:  # خطای غیرمنتظره در شروع
        logging.exception("startup failed")
        QMessageBox.critical(None, "خطای شروع برنامه", f"برنامه نتوانست شروع شود:\n{exc}")
        return 1

    window = MainWindow(ctx)
    window.show()
    return app.exec()


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception:
        traceback.print_exc()
        raise SystemExit(1)
