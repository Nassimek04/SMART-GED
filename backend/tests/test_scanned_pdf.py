import io

import pytest
from PIL import Image, ImageDraw, ImageFont
from pypdf import PdfReader, PdfWriter

from app.modules.analysis import ocr, pdf_worker, text_extraction
from test_analysis_text_extraction import build_pdf


def scan(line: str, *, sideways: bool = False) -> bytes:
    image = Image.new("RGB", (1200, 850), "white")
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=52)
    for index, text in enumerate(("Facture de contrôle", line, "Montant total 1250.50 EUR")):
        draw.text((75, 90 + index * 120), text, font=font, fill="black")
    if sideways:
        image = image.transpose(Image.Transpose.ROTATE_90)
    output = io.BytesIO()
    image.save(output, format="PDF", resolution=150)
    return output.getvalue()


def combine(*parts: bytes, rotate_last: bool = False) -> bytes:
    writer = PdfWriter()
    for part in parts:
        writer.append(PdfReader(io.BytesIO(part)))
    if rotate_last:
        writer.pages[-1].rotate(90)
    output = io.BytesIO()
    writer.write(output)
    return output.getvalue()


@pytest.mark.parametrize(
    ("pdf", "expected", "method"),
    [
        (scan("Référence FRANCAISE"), ["FRANCAISE"], "ocr_image"),
        (combine(scan("FIRST INVOICE"), scan("SECOND INVOICE", sideways=True), rotate_last=True),
         ["FIRST INVOICE", "SECOND INVOICE"], "ocr_image"),
        (combine(build_pdf(["NATIVE FIRST"]), scan("SCAN SECOND"), build_pdf(["NATIVE THIRD"])),
         ["NATIVE FIRST", "SCAN SECOND", "NATIVE THIRD"], "mixed"),
    ],
)
def test_real_pdf_ocr_preserves_order_and_does_not_duplicate(pdf, expected, method):
    available, language, _ = ocr.probe_ocr()
    if not available or language != "fra+eng":
        pytest.skip("Test OCR réel : Tesseract fra+eng requis")
    immutable_copy = memoryview(pdf).tobytes()
    result = text_extraction.extract_text("fixture.pdf", "application/pdf", pdf)
    assert result.error_code is None, result.error_message
    assert result.method == method and result.ocr_used
    assert result.ocr_language == "fra+eng"
    assert result.pages_with_text == result.pages_total == len(expected)
    positions = [result.text.index(line) for line in expected]
    assert positions == sorted(positions)
    assert all(result.text.count(line) == 1 for line in expected)
    assert pdf == immutable_copy


def test_encrypted_pdf_is_rejected():
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    writer.encrypt("synthetic-fixture")
    output = io.BytesIO()
    writer.write(output)
    result = text_extraction._extract_pdf(output.getvalue())
    assert not result.text and result.error_code == "pdf_encrypted"


@pytest.mark.parametrize(("n", "width"), [(101, 100), (13, 100), (1, 20000)])
def test_page_and_pixel_budgets_fail_without_partial_success(n, width):
    writer = PdfWriter()
    for _ in range(n):
        writer.add_blank_page(width=width, height=150)
    output = io.BytesIO()
    writer.write(output)
    result = text_extraction._extract_pdf(output.getvalue())
    assert not result.text and result.error_code == "pdf_limits"


def test_ocr_timeout_discards_partially_read_document(monkeypatch):
    def timeout(_image, *, timeout):
        assert timeout == pdf_worker.OCR_PAGE_TIMEOUT_SECONDS
        return ocr.OcrResult(error_code="ocr_timeout")

    monkeypatch.setattr(ocr, "extract_from_pil_image", timeout)
    result = pdf_worker._extract(combine(build_pdf(["NATIVE FIRST"]), scan("SCAN SECOND")))
    assert not result.text and result.error_code == "ocr_timeout"


def test_pdf_worker_deadline_fails_cleanly(monkeypatch):
    monkeypatch.setattr(text_extraction, "PDF_TIMEOUT_SECONDS", 0.001)
    result = text_extraction._extract_pdf(scan("PROCESS DEADLINE"))
    assert not result.text and result.error_code == "pdf_timeout"
