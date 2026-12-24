"""تست‌های PDF Reader: استخراج متن، مختصات، انتخاب، جست‌وجو، رندر و تشخیص PDF اسکن‌شده."""
from __future__ import annotations

import pytest

from app.pdf_reader.document import PDFDocument, PDFError, extract_formula_candidates
from conftest import make_english_pdf, make_scanned_pdf


@pytest.fixture
def pdf(tmp_path):
    doc = PDFDocument(make_english_pdf(tmp_path / "book.pdf"))
    yield doc
    doc.close()


def test_open_metadata_and_text(pdf):
    assert pdf.page_count == 2
    assert pdf.metadata["title"] == "Test Book"
    assert pdf.metadata["author"] == "Test Author"
    text = pdf.page_text(1)
    assert "distill patterns from data" in text
    assert "Gradient descent" in text
    assert pdf.page_has_text(1) is True
    assert pdf.is_scanned() is False
    assert "local minimum" in pdf.page_text(2)


def test_scanned_pdf_detection(tmp_path):
    doc = PDFDocument(make_scanned_pdf(tmp_path / "scan.pdf"))
    try:
        assert doc.is_scanned() is True
        assert doc.page_has_text(1) is False
        layout = doc.page_layout(1)
        assert layout["chars"] == []
    finally:
        doc.close()


def test_invalid_pdf_errors(tmp_path):
    bad = tmp_path / "bad.pdf"
    bad.write_text("not a pdf", encoding="utf-8")
    with pytest.raises(PDFError):
        PDFDocument(bad)
    with pytest.raises(PDFError):
        PDFDocument(tmp_path / "missing.pdf")


def test_layout_char_coordinates_and_word_bounds(pdf):
    layout = pdf.page_layout(1)
    assert layout["width"] == pytest.approx(595)
    assert layout["height"] == pytest.approx(842)
    assert len(layout["chars"]) > 100
    assert all(0 <= c["x0"] <= c["x1"] <= 595 for c in layout["chars"])
    assert all(0 <= c["y0"] <= c["y1"] <= 842 for c in layout["chars"])
    line = next(l for l in layout["lines"] if "distill" in l["text"])
    char_index = line["start"] + line["text"].index("distill") + 2
    start, end = pdf.word_bounds(layout, char_index)
    assert pdf.chars_to_text(layout, start, end) == "distill"
    char = layout["chars"][char_index]
    found = pdf.char_at(layout, (char["x0"] + char["x1"]) / 2, (char["y0"] + char["y1"]) / 2)
    assert found is not None and start <= found < end
    sentence = pdf.context_sentence(layout, char_index)
    assert "Machine learning attempts to distill" in sentence


def test_selection_across_words(pdf):
    layout = pdf.page_layout(1)
    line = next(l for l in layout["lines"] if "Machine learning attempts" in l["text"])
    start = line["start"]
    end = line["start"] + line["text"].index("attempts") + len("attempts")
    text = pdf.chars_to_text(layout, start, end)
    assert text.startswith("Machine learning attempts")
    first = next(l for l in layout["lines"] if "Machine learning" in l["text"])
    last = next(l for l in layout["lines"] if "training set" in l["text"])
    multiline = pdf.chars_to_text(layout, first["start"], last["end"])
    assert "\n" in multiline
    assert "distill" in multiline and "unseen" in multiline and "training set" in multiline


def test_search(pdf):
    hits = pdf.search("gradient")
    pages = {h["page"] for h in hits}
    assert 1 in pages
    gradient_hits = [h for h in hits if h["page"] == 2]
    assert len(gradient_hits) == 1
    rect = gradient_hits[0]["rect"]
    assert len(rect) == 4 and rect[2] > rect[0] and rect[3] > rect[1]
    assert pdf.search("phrase-that-does-not-exist") == []
    assert pdf.search("   ") == []


def test_render_page(pdf):
    result = pdf.render_page(1, 1.0)
    assert result["png"][:8] == b"\x89PNG\r\n\x1a\n"
    assert result["width"] == 595
    assert result["height"] == 842
    zoomed = pdf.render_page(1, 1.5)
    assert abs(zoomed["width"] - 595 * 1.5) <= 1
    assert abs(zoomed["height"] - 842 * 1.5) <= 1
    with pytest.raises(PDFError):
        pdf.page_text(99)


def test_formula_candidates():
    text = "We minimize $L(w) = ||Xw - y||^2$ and later use $$\\frac{1}{n}\\sum_i x_i$$ and \\(a+b\\)."
    found = extract_formula_candidates(text)
    assert "L(w) = ||Xw - y||^2" in found
    assert "\\frac{1}{n}\\sum_i x_i" in found
    assert "a+b" in found
    assert extract_formula_candidates("no formulas here") == []
