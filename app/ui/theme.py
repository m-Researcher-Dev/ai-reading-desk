"""Design System برنامه: سه سبک بصری (Editorial Light، Midnight Research، Warm Paper).

هر سبک از یک مجموعه Token مشترک ساخته می‌شود؛ ساختار و سلسله‌مراتب همه‌جا یکی است و
فقط رنگ، سطح، کنتراست و شخصیت بصری عوض می‌شود.
"""
from __future__ import annotations

from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication

THEME_OPTIONS: list[tuple[str, str]] = [
    ("light", "روشن — Editorial Light"),
    ("dark", "شبانه — Midnight Research"),
    ("warm", "کاغذی — Warm Paper"),
]
THEME_LABELS = dict(THEME_OPTIONS)
THEME_ORDER = [key for key, _label in THEME_OPTIONS]

# ---------------------------------------------------------------------------
# Color Tokens (همه سبک‌ها دقیقاً همین کلیدها را دارند)
# ---------------------------------------------------------------------------
TOKENS: dict[str, dict[str, str]] = {
    "light": {
        "name": "Editorial Light",
        "bg": "#f4f3ef",
        "surface": "#ffffff",
        "surface_alt": "#faf9f6",
        "elevated": "#ffffff",
        "primary": "#1d3f6e",
        "primary_hover": "#152f54",
        "primary_soft": "#e6edf6",
        "primary_text": "#ffffff",
        "secondary": "#5b6472",
        "accent": "#b0562b",
        "text": "#1a1d22",
        "text_muted": "#6a7079",
        "border": "#e1ded6",
        "border_strong": "#c9c4b8",
        "success": "#1f7a4d",
        "success_bg": "#e5f3ea",
        "warning": "#9a6400",
        "warning_bg": "#fbf1dc",
        "error": "#b3261e",
        "error_bg": "#fbe7e5",
        "info": "#2a5f9e",
        "info_bg": "#e6eef8",
        "selection_bg": "#dbe6f5",
        "hover": "#eef1f5",
        "pressed": "#e2e7ee",
        "canvas": "#e9e7e1",
        "shadow": "#d5d2ca",
    },
    "dark": {
        "name": "Midnight Research",
        "bg": "#0d1117",
        "surface": "#131a24",
        "surface_alt": "#0f151d",
        "elevated": "#1a2331",
        "primary": "#5b95d6",
        "primary_hover": "#78aae2",
        "primary_soft": "#1c2c42",
        "primary_text": "#0b1118",
        "secondary": "#9aa7b8",
        "accent": "#c9a66b",
        "text": "#e7ecf3",
        "text_muted": "#8f9cae",
        "border": "#263142",
        "border_strong": "#37455b",
        "success": "#4cc38a",
        "success_bg": "#14301f",
        "warning": "#e0b25a",
        "warning_bg": "#33270f",
        "error": "#f08a82",
        "error_bg": "#3a1715",
        "info": "#7ab3f0",
        "info_bg": "#14263d",
        "selection_bg": "#24405f",
        "hover": "#1d2735",
        "pressed": "#243044",
        "canvas": "#080b10",
        "shadow": "#07090d",
    },
    "warm": {
        "name": "Warm Paper",
        "bg": "#f2e8d5",
        "surface": "#fbf5e8",
        "surface_alt": "#f6eedb",
        "elevated": "#fffdf7",
        "primary": "#7a4426",
        "primary_hover": "#5f331a",
        "primary_soft": "#f0e0cc",
        "primary_text": "#fffaf0",
        "secondary": "#84705c",
        "accent": "#a8742f",
        "text": "#2f261e",
        "text_muted": "#7b6a59",
        "border": "#e0d2b8",
        "border_strong": "#cbb795",
        "success": "#3f7a4c",
        "success_bg": "#e4eedd",
        "warning": "#96600c",
        "warning_bg": "#f6e7c8",
        "error": "#a83a2a",
        "error_bg": "#f6ded4",
        "info": "#4a6f8f",
        "info_bg": "#e3ecf1",
        "selection_bg": "#ecd9bd",
        "hover": "#f1e6d1",
        "pressed": "#e7d8bd",
        "canvas": "#e4d7bf",
        "shadow": "#cdbb9c",
    },
}

_QSS = r"""
* { font-family: "Segoe UI", "Vazirmatn", "Tahoma", "Noto Sans Arabic", "Arial"; }
QMainWindow, QDialog { background: @bg; }
QWidget { color: @text; font-size: 13px; }

/* ---------- Sidebar ---------- */
QFrame#sidebar { background: @surface; border: none; border-left: 1px solid @border; }
QLabel#brandTitle { font-size: 15px; font-weight: 700; color: @text; }
QLabel#brandSub { font-size: 11px; color: @text_muted; }
QLabel[role="navSection"] { color: @text_muted; font-size: 11px; font-weight: 600; padding: 10px 12px 4px 12px; }
QPushButton#navButton {
    text-align: right; padding: 9px 12px; border: none; border-radius: 8px;
    background: transparent; color: @text; font-size: 13px;
}
QPushButton#navButton:hover { background: @hover; }
QPushButton#navButton:pressed { background: @pressed; }
QPushButton#navButton:checked { background: @primary_soft; color: @primary; font-weight: 700; }
QLabel#navBadge { color: @text_muted; font-size: 11px; }

/* ---------- Toolbar ---------- */
QToolBar { background: @surface; border: none; border-bottom: 1px solid @border; spacing: 4px; padding: 5px 8px; }
QToolButton { padding: 6px 10px; border-radius: 7px; border: 1px solid transparent; background: transparent; color: @text; }
QToolButton:hover { background: @hover; border-color: @border; }
QToolButton:pressed { background: @pressed; }
QToolButton:checked { background: @primary_soft; border-color: @primary_soft; color: @primary; }

/* ---------- Buttons ---------- */
QPushButton { padding: 6px 13px; border-radius: 7px; border: 1px solid @border_strong; background: @surface; color: @text; }
QPushButton:hover { background: @hover; }
QPushButton:pressed { background: @pressed; }
QPushButton:focus { border-color: @primary; outline: none; }
QPushButton:disabled { color: @text_muted; background: @surface_alt; border-color: @border; }
QPushButton[role="primary"] { background: @primary; color: @primary_text; border-color: @primary; font-weight: 600; }
QPushButton[role="primary"]:hover { background: @primary_hover; border-color: @primary_hover; }
QPushButton[role="primary"]:pressed { background: @primary_hover; }
QPushButton[role="primary"]:disabled { background: @border; border-color: @border; color: @text_muted; }
QPushButton[role="ghost"] { background: transparent; border-color: transparent; color: @primary; }
QPushButton[role="ghost"]:hover { background: @primary_soft; }
QPushButton[role="danger"] { color: @error; border-color: @error; }
QPushButton[role="danger"]:hover { background: @error_bg; }
QPushButton[role="small"] { padding: 3px 9px; font-size: 12px; }

/* ---------- Inputs ---------- */
QLineEdit, QPlainTextEdit, QTextEdit, QTextBrowser, QComboBox, QSpinBox, QDoubleSpinBox {
    background: @surface; border: 1px solid @border_strong; border-radius: 7px; padding: 5px 8px;
    color: @text; selection-background-color: @selection_bg; selection-color: @text;
}
QLineEdit:hover, QPlainTextEdit:hover, QComboBox:hover { border-color: @primary; }
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QTextBrowser:focus, QComboBox:focus,
QSpinBox:focus, QDoubleSpinBox:focus { border-color: @primary; }
QLineEdit:disabled, QComboBox:disabled { color: @text_muted; background: @surface_alt; }
QTextBrowser { padding: 8px; }
QComboBox::drop-down { border: none; width: 22px; }
QComboBox QAbstractItemView { background: @elevated; border: 1px solid @border_strong; selection-background-color: @selection_bg; color: @text; }

/* ---------- Tabs ---------- */
QTabWidget::pane { border: 1px solid @border; border-radius: 8px; background: @surface; top: -1px; }
QTabBar::tab { background: transparent; border: none; border-bottom: 2px solid transparent; padding: 7px 10px; color: @text_muted; font-size: 12px; }
QTabBar::tab:selected { color: @primary; border-bottom: 2px solid @primary; font-weight: 700; }
QTabBar::tab:hover:!selected { color: @text; background: @hover; }

/* ---------- Tables / Lists ---------- */
QTableWidget, QListWidget { background: @surface; border: 1px solid @border; border-radius: 8px; gridline-color: @border; color: @text; alternate-background-color: @surface_alt; }
QTableWidget::item, QListWidget::item { padding: 4px; }
QTableWidget::item:selected, QListWidget::item:selected { background: @selection_bg; color: @text; }
QHeaderView::section { background: @surface_alt; border: none; border-bottom: 1px solid @border; padding: 6px; font-weight: 600; color: @text_muted; }
QTableCornerButton::section { background: @surface_alt; border: none; }

/* ---------- Surfaces ---------- */
QFrame[role="card"] { background: @surface; border: 1px solid @border; border-radius: 12px; }
QFrame[role="panel"] { background: @surface; border: 1px solid @border; border-radius: 10px; }
QFrame[role="popup"] { background: @elevated; border: 1px solid @border_strong; border-radius: 10px; }
QFrame[role="stat"] { background: @surface; border: 1px solid @border; border-radius: 10px; }
QFrame[role="hero"] { background: @primary_soft; border: 1px solid @border; border-radius: 12px; }
QSplitter::handle { background: @border; }
QSplitter::handle:horizontal { width: 4px; }
QGroupBox { border: 1px solid @border; border-radius: 10px; margin-top: 12px; padding: 12px 10px 10px 10px; background: @surface; font-weight: 600; }
QGroupBox::title { subcontrol-origin: margin; subcontrol-position: top right; right: 12px; padding: 0 4px; color: @text_muted; }

/* ---------- Progress ---------- */
QProgressBar { border: none; border-radius: 6px; text-align: center; background: @pressed; height: 16px; color: @text; font-size: 11px; }
QProgressBar::chunk { background: @primary; border-radius: 6px; }

/* ---------- Menus / Tooltips / Status ---------- */
QMenu { background: @elevated; border: 1px solid @border_strong; padding: 4px; border-radius: 8px; }
QMenu::item { padding: 6px 18px 6px 14px; border-radius: 5px; }
QMenu::item:selected { background: @selection_bg; }
QToolTip { background: @elevated; color: @text; border: 1px solid @border_strong; padding: 4px 6px; }
QStatusBar { background: @surface; border-top: 1px solid @border; color: @text_muted; }
QScrollArea { border: none; background: @canvas; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: @border_strong; border-radius: 4px; min-height: 28px; }
QScrollBar::handle:vertical:hover { background: @text_muted; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 2px; }
QScrollBar::handle:horizontal { background: @border_strong; border-radius: 4px; min-width: 28px; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }
QCheckBox { spacing: 6px; }
QRadioButton { spacing: 6px; }

/* ---------- Semantic text & badges ---------- */
QLabel[role="hint"] { color: @text_muted; font-size: 12px; }
QLabel[role="error"] { color: @error; }
QLabel[role="success"] { color: @success; }
QLabel[role="warning"] { color: @warning; }
QLabel[role="section"] { font-weight: 700; font-size: 14px; color: @text; }
QLabel[role="title"] { font-weight: 700; font-size: 20px; color: @text; }
QLabel[role="subtitle"] { font-size: 12px; color: @text_muted; }
QLabel[role="card"] { font-weight: 700; font-size: 20px; color: @text; }
QLabel[role="badge"] { padding: 2px 9px; border-radius: 9px; font-size: 11px; font-weight: 600; background: @surface_alt; color: @text_muted; border: 1px solid @border; }
QLabel[tone="success"] { background: @success_bg; color: @success; border-color: @success; }
QLabel[tone="warning"] { background: @warning_bg; color: @warning; border-color: @warning; }
QLabel[tone="error"] { background: @error_bg; color: @error; border-color: @error; }
QLabel[tone="info"] { background: @info_bg; color: @info; border-color: @info; }
QLabel[tone="primary"] { background: @primary_soft; color: @primary; border-color: @primary; }
"""


def normalize_theme(theme: str | None) -> str:
    value = str(theme or "light").strip().lower()
    if value in ("dark", "midnight", "midnight-research"):
        return "dark"
    if value in ("warm", "paper", "warm-paper"):
        return "warm"
    if value in ("light", "editorial", "editorial-light"):
        return "light"
    return "light"


def build_stylesheet(theme: str) -> str:
    tokens = TOKENS[normalize_theme(theme)]
    qss = _QSS
    # کلیدهای بلندتر اول جایگزین می‌شوند تا primary_hover با primary اشتباه نشود
    for key in sorted(tokens, key=len, reverse=True):
        if key == "name":
            continue
        qss = qss.replace(f"@{key}", tokens[key])
    return qss


def apply_theme(app: QApplication, theme: str, font_size: int = 13) -> None:
    key = normalize_theme(theme)
    app.setStyleSheet(build_stylesheet(key))
    size = int(font_size or 13)
    font = QFont("Segoe UI", size)
    font.setFamilies(["Segoe UI", "Vazirmatn", "Tahoma", "Noto Sans Arabic", "Arial"])
    app.setFont(font)
