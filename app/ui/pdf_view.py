"""نمایشگر PDF با رندر صفحه و لایه متن واقعی: انتخاب با موس، دوبار کلیک، راست‌کلیک، جست‌وجو و بزرگ‌نمایی."""
from __future__ import annotations

from collections import OrderedDict

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QKeySequence, QPainter, QPixmap
from PySide6.QtWidgets import QApplication, QWidget

from app.pdf_reader.document import PDFDocument, PDFError


class PdfView(QWidget):
    wordActivated = Signal(str, str, object, object)  # word, sentence, global pos, rect global
    contextMenuRequested = Signal(object)  # global pos
    selectionChanged = Signal(str)
    pageChanged = Signal(int)
    navigateRequested = Signal(int)
    errorOccurred = Signal(str)

    MIN_SCALE = 0.4
    MAX_SCALE = 4.0

    def __init__(self, parent=None):
        super().__init__(parent)
        self.doc: PDFDocument | None = None
        self.page_number = 1
        self.scale = 1.4
        self._fit_mode = True
        self._available_width = 900
        self._pixmap: QPixmap | None = None
        self._layout: dict | None = None
        self._sel_start: int | None = None
        self._sel_end: int | None = None
        self._anchor: int | None = None
        self._dragging = False
        self._moved = False
        self._search_hits: list[dict] = []
        self._hit_index = -1
        self._page_hit_rects: list[tuple[int, list[float]]] = []
        self._bookmarked = False
        self._pix_cache: OrderedDict[tuple, QPixmap] = OrderedDict()
        self._pix_cache_max = 5
        self.setFocusPolicy(Qt.StrongFocus)
        self.setCursor(Qt.IBeamCursor)
        self.setAttribute(Qt.WA_OpaquePaintEvent, True)
        self.setMinimumSize(60, 60)

    # ------------------------------------------------------------- document
    def set_document(self, doc: PDFDocument | None) -> None:
        self.doc = doc
        self.page_number = 1
        self._pixmap = None
        self._layout = None
        self._pix_cache.clear()
        self._search_hits = []
        self._hit_index = -1
        self._page_hit_rects = []
        self._fit_mode = True
        self._sel_start = None
        self._sel_end = None
        self._anchor = None
        if doc is not None:
            self._render()
        else:
            self.setFixedSize(600, 400)
            self.update()

    def clear_state(self) -> None:
        self.set_document(None)

    # --------------------------------------------------------------- layout
    def _render(self) -> None:
        if self.doc is None:
            self._pixmap = None
            self._layout = None
            self.update()
            return
        try:
            dpr = self.devicePixelRatioF() or 1.0
            render_zoom = max(0.2, min(6.0, self.scale * dpr))
            key = (self.page_number, round(render_zoom, 3))
            pix = self._pix_cache.get(key)
            if pix is None:
                data = self.doc.render_page(self.page_number, render_zoom)
                loaded = QPixmap()
                loaded.loadFromData(data["png"], "PNG")
                pix = loaded
                pix.setDevicePixelRatio(dpr)
                self._pix_cache[key] = pix
                while len(self._pix_cache) > self._pix_cache_max:
                    self._pix_cache.popitem(last=False)
            else:
                self._pix_cache.move_to_end(key)
            self._pixmap = pix
            logical_w = max(1, round(pix.width() / dpr))
            logical_h = max(1, round(pix.height() / dpr))
            self._layout = self.doc.page_layout(self.page_number)
            self._update_page_hits()
            self.setFixedSize(logical_w, logical_h)
            self.update()
        except PDFError as exc:
            self._pixmap = None
            self.setFixedSize(600, 400)
            self.errorOccurred.emit(str(exc))
            self.update()

    def _apply_fit(self) -> None:
        if self.doc is None:
            return
        pt_w, _ = self.doc.page_size(self.page_number)
        self.scale = max(
            self.MIN_SCALE, min(self.MAX_SCALE, (self._available_width - 24) / max(pt_w, 1.0))
        )
        self._render()

    def on_viewport_resized(self, width: int) -> None:
        self._available_width = max(200, int(width))
        if self._fit_mode and self.doc is not None:
            self._apply_fit()

    # ------------------------------------------------------------ navigation
    def go_to_page(self, page_number: int, *, fit: bool = False) -> None:
        if self.doc is None:
            return
        number = max(1, min(self.doc.page_count, int(page_number)))
        changed = number != self.page_number
        self.page_number = number
        self._clear_selection_internal()
        if fit or self._fit_mode:
            self._apply_fit()
        else:
            self._render()
        if changed or fit:
            self.pageChanged.emit(number)

    def next_page(self) -> None:
        if self.doc is not None and self.page_number < self.doc.page_count:
            self.go_to_page(self.page_number + 1)

    def prev_page(self) -> None:
        if self.doc is not None and self.page_number > 1:
            self.go_to_page(self.page_number - 1)

    def fit_width(self, available_width: int | None = None) -> None:
        if available_width is not None:
            self._available_width = max(200, int(available_width))
        self._fit_mode = True
        self._apply_fit()

    def zoom_in(self) -> None:
        self.set_zoom(self.scale * 1.15)

    def zoom_out(self) -> None:
        self.set_zoom(self.scale / 1.15)

    def set_zoom(self, scale: float, *, fit_mode: bool = False) -> None:
        if self.doc is None:
            return
        self.scale = max(self.MIN_SCALE, min(self.MAX_SCALE, float(scale)))
        self._fit_mode = fit_mode
        self._render()

    def zoom_percent(self) -> int:
        return int(round(self.scale * 100))

    # ----------------------------------------------------------------- search
    def search(self, query: str) -> int:
        if self.doc is None:
            self._search_hits = []
            self._hit_index = -1
            self._page_hit_rects = []
            return 0
        self._search_hits = self.doc.search(query)
        if not self._search_hits:
            self._hit_index = -1
            self._page_hit_rects = []
            self.update()
            return 0
        self._hit_index = 0
        self.go_to_hit(0)
        return len(self._search_hits)

    def go_to_hit(self, index: int) -> None:
        if not self._search_hits:
            return
        self._hit_index = int(index) % len(self._search_hits)
        hit = self._search_hits[self._hit_index]
        if hit["page"] != self.page_number:
            self.page_number = int(hit["page"])
            self._clear_selection_internal()
            self._render()
            self.pageChanged.emit(self.page_number)
        else:
            self._update_page_hits()
            self.update()

    def next_hit(self) -> None:
        if self._search_hits:
            self.go_to_hit(self._hit_index + 1)

    def prev_hit(self) -> None:
        if self._search_hits:
            self.go_to_hit(self._hit_index - 1)

    def hit_status(self) -> tuple[int, int]:
        if not self._search_hits:
            return 0, 0
        return self._hit_index + 1, len(self._search_hits)

    def _update_page_hits(self) -> None:
        self._page_hit_rects = [
            (index, hit["rect"])
            for index, hit in enumerate(self._search_hits)
            if int(hit["page"]) == self.page_number
        ]

    def clear_search(self) -> None:
        self._search_hits = []
        self._hit_index = -1
        self._page_hit_rects = []
        self.update()

    # ------------------------------------------------------------- selection
    def set_bookmarked(self, value: bool) -> None:
        self._bookmarked = bool(value)
        self.update()

    def has_selection(self) -> bool:
        return (
            self._layout is not None
            and self._sel_start is not None
            and self._sel_end is not None
            and self._sel_end > self._sel_start
        )

    def selected_text(self) -> str:
        if not self.has_selection() or self.doc is None:
            return ""
        return PDFDocument.chars_to_text(self._layout, self._sel_start, self._sel_end)

    def selected_sentence(self) -> str:
        if not self.has_selection() or self.doc is None:
            return ""
        chars = self._layout["chars"]
        index = self._sel_start
        while index < self._sel_end and not chars[index]["c"].isalnum():
            index += 1
        return PDFDocument.context_sentence(self._layout, min(index, len(chars) - 1))

    def selected_word(self) -> str:
        if not self.has_selection() or self.doc is None:
            return ""
        start, end = PDFDocument.word_bounds(self._layout, self._sel_start)
        word = PDFDocument.chars_to_text(self._layout, start, end).strip()
        return word or self.selected_text().strip()

    def selection_rect_global(self) -> QRect | None:
        if not self.has_selection():
            return None
        chars = self._layout["chars"]
        subset = chars[self._sel_start : self._sel_end]
        if not subset:
            return None
        scale = self.scale
        x0 = min(c["x0"] for c in subset) * scale
        y0 = min(c["y0"] for c in subset) * scale
        x1 = max(c["x1"] for c in subset) * scale
        y1 = max(c["y1"] for c in subset) * scale
        local = QRect(int(x0), int(y0), max(1, int(x1 - x0)), max(1, int(y1 - y0)))
        top_left = self.mapToGlobal(local.topLeft())
        return QRect(top_left, local.size())

    def _clear_selection_internal(self) -> None:
        self._sel_start = None
        self._sel_end = None
        self._anchor = None
        self._dragging = False
        self._moved = False

    def clear_selection(self, *, emit: bool = True) -> None:
        had = self._sel_start is not None
        self._clear_selection_internal()
        self.update()
        if emit and had:
            self.selectionChanged.emit("")

    def _char_index_at(self, pos: QPointF) -> int | None:
        if self._layout is None or not self._layout["chars"]:
            return None
        x_pt = pos.x() / self.scale
        y_pt = pos.y() / self.scale
        return PDFDocument.char_at(self._layout, x_pt, y_pt)

    # ----------------------------------------------------------------- mouse
    def mousePressEvent(self, event) -> None:
        self.setFocus(Qt.MouseFocusReason)
        if event.button() == Qt.LeftButton:
            index = self._char_index_at(event.position())
            if index is None:
                self.clear_selection()
                return
            self._anchor = index
            self._sel_start = index
            self._sel_end = index + 1
            self._dragging = True
            self._moved = False
            self.update()
            return
        if event.button() == Qt.RightButton:
            index = self._char_index_at(event.position())
            if index is not None and self._layout is not None:
                in_selection = self._sel_start is not None and self._sel_end is not None and self._sel_start <= index < self._sel_end
                if not in_selection:
                    start, end = PDFDocument.word_bounds(self._layout, index)
                    if end > start:
                        self._anchor = start
                        self._sel_start = start
                        self._sel_end = end
                        self.update()
                        self.selectionChanged.emit(self.selected_text())
            if self.has_selection():
                self.contextMenuRequested.emit(event.globalPosition().toPoint())
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._dragging and self._anchor is not None:
            index = self._char_index_at(event.position())
            if index is None:
                return
            if index != self._anchor:
                self._moved = True
            self._sel_start = min(self._anchor, index)
            self._sel_end = max(self._anchor, index) + 1
            self.update()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.LeftButton and self._dragging:
            self._dragging = False
            if not self._moved:
                self.clear_selection()
            else:
                self.selectionChanged.emit(self.selected_text())
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() != Qt.LeftButton or self._layout is None or not self._layout["chars"] or self.doc is None:
            return
        index = self._char_index_at(event.position())
        if index is None:
            return
        start, end = PDFDocument.word_bounds(self._layout, index)
        if end <= start:
            return
        self._dragging = False
        self._anchor = start
        self._sel_start = start
        self._sel_end = end
        self.update()
        word = PDFDocument.chars_to_text(self._layout, start, end).strip()
        sentence = PDFDocument.context_sentence(self._layout, index)
        self.selectionChanged.emit(self.selected_text())
        rect = self.selection_rect_global() or QRect(
            event.globalPosition().toPoint(), QSize(1, 1)
        )
        if word:
            self.wordActivated.emit(word, sentence, event.globalPosition().toPoint(), rect)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key_PageDown:
            self.navigateRequested.emit(1)
            return
        if event.key() == Qt.Key_PageUp:
            self.navigateRequested.emit(-1)
            return
        if event.key() == Qt.Key_Escape and self.has_selection():
            self.clear_selection()
            return
        if event.matches(QKeySequence.Copy) and self.has_selection():
            QApplication.clipboard().setText(self.selected_text())
            return
        super().keyPressEvent(event)

    # ----------------------------------------------------------------- paint
    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        if self.doc is None or self._pixmap is None:
            painter.fillRect(self.rect(), QColor("#e5e7eb"))
            painter.setPen(QColor("#6b7280"))
            painter.drawText(
                self.rect(),
                Qt.AlignCenter | Qt.TextWordWrap,
                "برای شروع یک فایل PDF باز کنید (Ctrl+O)\nیا از داشبورد یکی از کتاب‌های قبلی را انتخاب کنید.",
            )
            painter.end()
            return
        painter.drawPixmap(0, 0, self._pixmap)
        scale = self.scale

        # هایلایت نتایج جست‌وجو
        for index, rect_pt in self._page_hit_rects:
            rect = QRectF(
                rect_pt[0] * scale,
                rect_pt[1] * scale,
                (rect_pt[2] - rect_pt[0]) * scale,
                max(2.0, (rect_pt[3] - rect_pt[1]) * scale),
            )
            color = QColor(251, 146, 60, 150) if index == self._hit_index else QColor(250, 204, 21, 110)
            painter.fillRect(rect, color)

        # هایلایت انتخاب متن
        if self.has_selection() and self._layout is not None:
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(59, 130, 246, 95))
            chars = self._layout["chars"]
            for item in chars[self._sel_start : self._sel_end]:
                if not item["c"].strip():
                    continue
                rect = QRectF(
                    item["x0"] * scale,
                    item["y0"] * scale,
                    max(1.0, (item["x1"] - item["x0"]) * scale),
                    max(1.0, (item["y1"] - item["y0"]) * scale),
                )
                painter.drawRect(rect)

        # نشان‌گذاری صفحه
        if self._bookmarked:
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor("#f59e0b"))
            width = 14
            height = min(46, self.height() // 8)
            points = [
                QPointF(self.width() - width - 6, 8),
                QPointF(self.width() - 6, 8),
                QPointF(self.width() - 6, 8 + height),
                QPointF(self.width() - 6 - width / 2, 8 + height - 9),
                QPointF(self.width() - width - 6, 8 + height),
            ]
            painter.drawPolygon(points)
        painter.end()
