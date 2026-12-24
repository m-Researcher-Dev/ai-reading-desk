"""پنجره شناور کوچک دیکشنری که نزدیک متن انتخاب‌شده باز می‌شود و متن اصلی را نمی‌پوشاند."""
from __future__ import annotations

from typing import Any

from PySide6.QtCore import QPoint, QRect, Qt, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QTextBrowser, QVBoxLayout

from .widgets import render_word_html


class DictionaryPopup(QFrame):
    playRequested = Signal(str)
    saveRequested = Signal()
    aiRequested = Signal()
    detailsRequested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent, Qt.Popup | Qt.FramelessWindowHint)
        self.setProperty("role", "popup")
        self.setFrameShape(QFrame.NoFrame)
        self._word = ""

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 10)
        root.setSpacing(6)

        header = QHBoxLayout()
        self.wordLabel = QLabel("")
        self.wordLabel.setLayoutDirection(Qt.LeftToRight)
        self.wordLabel.setStyleSheet("font-size: 17px; font-weight: 700;")
        header.addWidget(self.wordLabel)
        header.addStretch(1)
        self.closeBtn = QPushButton("بستن")
        self.closeBtn.setFlat(True)
        self.closeBtn.setToolTip("بستن پنجره")
        self.closeBtn.clicked.connect(self.hide)
        header.addWidget(self.closeBtn)
        root.addLayout(header)

        self.metaLabel = QLabel("")
        self.metaLabel.setWordWrap(True)
        self.metaLabel.setProperty("role", "hint")
        root.addWidget(self.metaLabel)

        self.body = QTextBrowser()
        self.body.setFrameShape(QFrame.NoFrame)
        self.body.setFixedWidth(350)
        self.body.setMaximumHeight(230)
        self.body.setOpenExternalLinks(False)
        self.body.setStyleSheet("QTextBrowser { border: none; background: transparent; padding: 0; }")
        root.addWidget(self.body)

        buttons = QHBoxLayout()
        buttons.setSpacing(4)
        self.playBtn = QPushButton("تلفظ")
        self.playBtn.setToolTip("پخش تلفظ با موتور صوتی محلی")
        self.playBtn.clicked.connect(self._emit_play)
        self.saveBtn = QPushButton("ذخیره در واژه‌نامه")
        self.saveBtn.clicked.connect(self._emit_save)
        self.aiBtn = QPushButton("توضیح با AI")
        self.aiBtn.setProperty("role", "primary")
        self.aiBtn.clicked.connect(self._emit_ai)
        self.detailsBtn = QPushButton("جزئیات")
        self.detailsBtn.clicked.connect(self._emit_details)
        for button in (self.playBtn, self.saveBtn, self.aiBtn, self.detailsBtn):
            buttons.addWidget(button)
        root.addLayout(buttons)
        self.setMaximumWidth(380)

    def _emit_play(self) -> None:
        self.playRequested.emit(self._word)

    def _emit_save(self) -> None:
        self.saveRequested.emit()

    def _emit_ai(self) -> None:
        self.hide()
        self.aiRequested.emit()

    def _emit_details(self) -> None:
        self.hide()
        self.detailsRequested.emit()

    def show_info(
        self,
        result: dict[str, Any],
        ipa_list: list[str],
        sentence: str,
        anchor_rect: QRect | None,
        global_pos: QPoint,
    ) -> None:
        self._word = result.get("word") or ""
        self.wordLabel.setText(self._word)
        meta: list[str] = []
        if ipa_list:
            meta.append(" / ".join(ipa_list))
        lemma = result.get("lemma") or ""
        if lemma and lemma.lower() != self._word.lower():
            meta.append(f"شکل پایه: {lemma}")
        self.metaLabel.setText("  |  ".join(meta))
        self.metaLabel.setVisible(bool(meta))
        self.body.setHtml(render_word_html(result, ipa_list, sentence, show_header=False))
        self.body.document().setDocumentMargin(0)
        self.saveBtn.setEnabled(bool(result.get("found")))
        self.aiBtn.setEnabled(True)
        self.adjustSize()
        self._place(anchor_rect, global_pos)

    def _place(self, anchor_rect: QRect | None, global_pos: QPoint) -> None:
        self.adjustSize()
        screen = QGuiApplication.screenAt(global_pos) or QGuiApplication.primaryScreen()
        if screen is None:
            self.show()
            return
        avail = screen.availableGeometry()
        w, h = self.width(), self.height()
        if anchor_rect is not None and anchor_rect.isValid() and anchor_rect.width() > 2:
            # ترجیح: سمت چپ انتخاب تا متن اصلی پوشانده نشود؛ اگر جا نبود، سمت راست
            x = anchor_rect.left() - w - 12
            if x < avail.left() + 4:
                x = anchor_rect.right() + 12
            y = anchor_rect.top() - 8
            if y + h > avail.bottom() - 4:
                y = avail.bottom() - h - 4
        else:
            x = global_pos.x() - w - 12
            y = global_pos.y() + 14
        x = max(avail.left() + 4, min(x, avail.right() - w - 4))
        y = max(avail.top() + 4, min(y, avail.bottom() - h - 4))
        self.move(x, y)
        self.show()
