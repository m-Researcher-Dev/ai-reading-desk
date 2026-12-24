"""تم روشن و تاریک برنامه (QSS)."""
from __future__ import annotations

from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication

LIGHT = """
* { font-family: "Segoe UI", "Tahoma", "Arial"; }
QMainWindow, QDialog { background: #f4f6f9; }
QWidget { color: #1f2937; font-size: 13px; }
QToolBar { background: #ffffff; border: none; border-bottom: 1px solid #d9dee6; spacing: 4px; padding: 4px 6px; }
QToolButton { padding: 5px 9px; border-radius: 6px; border: 1px solid transparent; background: transparent; }
QToolButton:hover { background: #eef2f7; border-color: #d9dee6; }
QToolButton:pressed { background: #e2e8f0; }
QToolButton:checked { background: #e0ebff; border-color: #b7cdfa; color: #1d4ed8; }
QPushButton { padding: 6px 12px; border-radius: 6px; border: 1px solid #cbd5e1; background: #ffffff; }
QPushButton:hover { background: #f1f5f9; }
QPushButton:pressed { background: #e2e8f0; }
QPushButton:disabled { color: #9ca3af; background: #f3f4f6; border-color: #e5e7eb; }
QPushButton[role="primary"] { background: #2563eb; color: #ffffff; border-color: #2563eb; font-weight: 600; }
QPushButton[role="primary"]:hover { background: #1d4ed8; }
QPushButton[role="primary"]:disabled { background: #93b4f5; border-color: #93b4f5; color: #ffffff; }
QPushButton[role="danger"] { color: #b91c1c; border-color: #fca5a5; }
QPushButton[role="danger"]:hover { background: #fef2f2; }
QLineEdit, QPlainTextEdit, QTextEdit, QTextBrowser, QComboBox, QSpinBox, QDoubleSpinBox {
    background: #ffffff; border: 1px solid #cbd5e1; border-radius: 6px; padding: 4px 6px;
    selection-background-color: #bfdbfe; selection-color: #111827;
}
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QTextBrowser:focus, QComboBox:focus { border-color: #2563eb; }
QTextBrowser { padding: 6px; }
QComboBox::drop-down { border: none; width: 20px; }
QComboBox QAbstractItemView { background: #ffffff; border: 1px solid #cbd5e1; selection-background-color: #dbeafe; color: #111827; }
QTabWidget::pane { border: 1px solid #d9dee6; border-radius: 6px; background: #ffffff; top: -1px; }
QTabBar::tab { background: #eef2f7; border: 1px solid #d9dee6; border-bottom: none; padding: 6px 8px; margin-top: 3px;
    border-top-left-radius: 6px; border-top-right-radius: 6px; font-size: 12px; }
QTabBar::tab:selected { background: #ffffff; color: #1d4ed8; font-weight: 600; }
QTabBar::tab:hover:!selected { background: #e2e8f0; }
QTableWidget, QListWidget { background: #ffffff; border: 1px solid #d9dee6; border-radius: 6px; gridline-color: #e5e7eb; }
QTableWidget::item:selected, QListWidget::item:selected { background: #dbeafe; color: #111827; }
QHeaderView::section { background: #f1f5f9; border: none; border-bottom: 1px solid #d9dee6; padding: 5px; font-weight: 600; }
QSplitter::handle { background: #d9dee6; }
QSplitter::handle:horizontal { width: 4px; }
QGroupBox { border: 1px solid #d9dee6; border-radius: 8px; margin-top: 10px; padding: 10px 8px 8px 8px; background: #ffffff; font-weight: 600; }
QGroupBox::title { subcontrol-origin: margin; subcontrol-position: top right; right: 10px; padding: 0 4px; }
QProgressBar { border: 1px solid #cbd5e1; border-radius: 6px; text-align: center; background: #eef2f7; height: 18px; }
QProgressBar::chunk { background: #2563eb; border-radius: 5px; }
QMenu { background: #ffffff; border: 1px solid #cbd5e1; padding: 4px; }
QMenu::item { padding: 6px 22px 6px 14px; border-radius: 4px; }
QMenu::item:selected { background: #dbeafe; }
QStatusBar { background: #ffffff; border-top: 1px solid #d9dee6; }
QLabel[role="hint"] { color: #6b7280; font-size: 12px; }
QLabel[role="error"] { color: #b91c1c; }
QLabel[role="success"] { color: #15803d; }
QLabel[role="section"] { font-weight: 700; font-size: 14px; }
QLabel[role="title"] { font-weight: 700; font-size: 18px; }
QLabel[role="card"] { font-weight: 700; font-size: 20px; color: #1d4ed8; }
QFrame[role="card"] { background: #ffffff; border: 1px solid #d9dee6; border-radius: 10px; }
QFrame[role="popup"] { background: #ffffff; border: 1px solid #94a3b8; border-radius: 10px; }
QScrollArea { border: none; background: #e5e7eb; }
QCheckBox { spacing: 6px; }
"""

DARK = """
* { font-family: "Segoe UI", "Tahoma", "Arial"; }
QMainWindow, QDialog { background: #12151a; }
QWidget { color: #e5e7eb; font-size: 13px; }
QToolBar { background: #1a1f26; border: none; border-bottom: 1px solid #2d3440; spacing: 4px; padding: 4px 6px; }
QToolButton { padding: 5px 9px; border-radius: 6px; border: 1px solid transparent; background: transparent; color: #e5e7eb; }
QToolButton:hover { background: #262d38; border-color: #363f4d; }
QToolButton:checked { background: #1e3a5f; border-color: #2f5f96; color: #93c5fd; }
QPushButton { padding: 6px 12px; border-radius: 6px; border: 1px solid #3a4350; background: #222831; color: #e5e7eb; }
QPushButton:hover { background: #2b323d; }
QPushButton:disabled { color: #6b7280; background: #1b2027; border-color: #2a303a; }
QPushButton[role="primary"] { background: #3b82f6; color: #ffffff; border-color: #3b82f6; font-weight: 600; }
QPushButton[role="primary"]:hover { background: #2563eb; }
QPushButton[role="primary"]:disabled { background: #2c4a7a; border-color: #2c4a7a; color: #c7d6ee; }
QPushButton[role="danger"] { color: #fca5a5; border-color: #7f1d1d; }
QLineEdit, QPlainTextEdit, QTextEdit, QTextBrowser, QComboBox, QSpinBox, QDoubleSpinBox {
    background: #1c2129; border: 1px solid #363f4d; border-radius: 6px; padding: 4px 6px; color: #e5e7eb;
    selection-background-color: #2f5f96; selection-color: #ffffff;
}
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QTextBrowser:focus, QComboBox:focus { border-color: #3b82f6; }
QTextBrowser { padding: 6px; }
QComboBox::drop-down { border: none; width: 20px; }
QComboBox QAbstractItemView { background: #1c2129; border: 1px solid #363f4d; selection-background-color: #2f5f96; color: #e5e7eb; }
QTabWidget::pane { border: 1px solid #2d3440; border-radius: 6px; background: #181c22; top: -1px; }
QTabBar::tab { background: #1f252d; border: 1px solid #2d3440; border-bottom: none; padding: 6px 8px; margin-top: 3px;
    border-top-left-radius: 6px; border-top-right-radius: 6px; font-size: 12px; color: #cbd5e1; }
QTabBar::tab:selected { background: #181c22; color: #93c5fd; font-weight: 600; }
QTabBar::tab:hover:!selected { background: #28303b; }
QTableWidget, QListWidget { background: #181c22; border: 1px solid #2d3440; border-radius: 6px; gridline-color: #2a303a; color: #e5e7eb; }
QTableWidget::item:selected, QListWidget::item:selected { background: #1e3a5f; color: #ffffff; }
QHeaderView::section { background: #1f252d; border: none; border-bottom: 1px solid #2d3440; padding: 5px; font-weight: 600; color: #cbd5e1; }
QSplitter::handle { background: #2d3440; }
QSplitter::handle:horizontal { width: 4px; }
QGroupBox { border: 1px solid #2d3440; border-radius: 8px; margin-top: 10px; padding: 10px 8px 8px 8px; background: #181c22; font-weight: 600; }
QGroupBox::title { subcontrol-origin: margin; subcontrol-position: top right; right: 10px; padding: 0 4px; }
QProgressBar { border: 1px solid #363f4d; border-radius: 6px; text-align: center; background: #1c2129; height: 18px; color: #e5e7eb; }
QProgressBar::chunk { background: #3b82f6; border-radius: 5px; }
QMenu { background: #1f252d; border: 1px solid #363f4d; padding: 4px; color: #e5e7eb; }
QMenu::item { padding: 6px 22px 6px 14px; border-radius: 4px; }
QMenu::item:selected { background: #1e3a5f; }
QStatusBar { background: #1a1f26; border-top: 1px solid #2d3440; color: #cbd5e1; }
QLabel[role="hint"] { color: #94a3b8; font-size: 12px; }
QLabel[role="error"] { color: #fca5a5; }
QLabel[role="success"] { color: #86efac; }
QLabel[role="section"] { font-weight: 700; font-size: 14px; }
QLabel[role="title"] { font-weight: 700; font-size: 18px; }
QLabel[role="card"] { font-weight: 700; font-size: 20px; color: #93c5fd; }
QFrame[role="card"] { background: #181c22; border: 1px solid #2d3440; border-radius: 10px; }
QFrame[role="popup"] { background: #1f252d; border: 1px solid #4b5563; border-radius: 10px; }
QScrollArea { border: none; background: #0f1216; }
QCheckBox { spacing: 6px; }
"""


def apply_theme(app: QApplication, theme: str, font_size: int = 13) -> None:
    app.setStyleSheet(DARK if theme == "dark" else LIGHT)
    font = QFont("Segoe UI", int(font_size))
    app.setFont(font)
