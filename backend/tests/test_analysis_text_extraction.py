"""Tests pour analysis/text_extraction.py + ocr.py (Sprint 4).

Formats générés dans le test (PDF minimal écrit à la main, DOCX, XLSX,
PPTX, PNG) : aucune ressource disque externe. L'OCR est mocké (Tesseract
absent sur la machine de test).
"""

import io
from unittest.mock import patch

import pytest
from PIL import Image

from app.modules.analysis import ocr as ocr_module
from app.modules.analysis.exceptions import (
    UnsupportedAnalysisFormatError,
)
from app.modules.analysis.model import (
    ERREUR_NO_TEXT,
    ERREUR_OCR_UNAVAILABLE,
    MAX_TEXT_LENGTH,
)
from app.modules.analysis.text_extraction import extract_text


# ---------------------------------------------------------------------------
# Générateurs de fichiers (aucun binaire externe)
# ---------------------------------------------------------------------------

def build_pdf(page_texts):
    """PDF minimal non compressé, un flux de texte par page.

    Une page avec un texte vide simule un PDF scanné sans texte
    extractible.
    """
    out = bytearray(b"%PDF-1.4\n")
    offsets = {}

    def add(obj_id, body):
        offsets[obj_id] = len(out)
        out.extend(f"{obj_id} 0 obj\n{body}\nendobj\n".encode("latin-1"))

    kids = []
    content_pairs = []
    font_id = 3 + 2 * len(page_texts)
    for index, text in enumerate(page_texts):
        page_id = 3 + index * 2
        content_id = page_id + 1
        kids.append(f"{page_id} 0 R")
        stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET"
        content_pairs.append(
            (content_id, f"<< /Length {len(stream)} >>\n"
                         f"stream\n{stream}\nendstream")
        )
        content_pairs.append(
            (page_id,
             f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
             f"/Contents {content_id} 0 R /Resources << /Font << "
             f"/F1 {font_id} 0 R >> >> >>")
        )

    add(1, "<< /Type /Catalog /Pages 2 0 R >>")
    add(2, f"<< /Type /Pages /Kids [{' '.join(kids)}] "
           f"/Count {len(page_texts)} >>")
    for obj_id, body in sorted(content_pairs):
        add(obj_id, body)
    add(font_id, "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")

    xref_pos = len(out)
    out.extend(f"xref\n0 {font_id + 1}\n".encode("ascii"))
    out.extend(b"0000000000 65535 f \n")
    for obj_id in range(1, font_id + 1):
        out.extend(f"{offsets[obj_id]:010d} 00000 n \n".encode("ascii"))
    out.extend(f"trailer\n<< /Size {font_id + 1} /Root 1 0 R >>\n"
               f"startxref\n{xref_pos}\n%%EOF\n".encode("ascii"))
    return bytes(out)


def build_docx():
    import docx

    document = docx.Document()
    document.add_paragraph("Facture fournisseur Atlas Services")
    document.add_paragraph("Montant total TTC : 12 500,00 MAD")
    table = document.add_table(rows=1, cols=2)
    table.rows[0].cells[0].text = "Article"
    table.rows[0].cells[1].text = "Prix"
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def build_xlsx():
    import openpyxl

    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.title = "Facture"
    sheet.append(["Article", "Prix"])
    sheet.append(["Prestation", 12500])
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def build_pptx():
    from pptx import Presentation

    presentation = Presentation()
    slide = presentation.slides.add_slide(presentation.slide_layouts[5])
    slide.shapes.add_textbox(
        914400, 914400, 4572000, 914400
    ).text_frame.text = "Rapport trimestriel analyse resultats"
    buffer = io.BytesIO()
    presentation.save(buffer)
    return buffer.getvalue()


def build_png():
    image = Image.new("RGB", (240, 80), "white")
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


# ---------------------------------------------------------------------------
# Texte natif
# ---------------------------------------------------------------------------


class TestTxtExtraction:
    def test_utf8_accents_preserved(self):
        data = "Café naïve — résumé du rapport d'activité.".encode("utf-8")
        result = extract_text("note.txt", "text/plain", data)
        assert "Café naïve" in result.text
        assert result.method == "native_text"
        assert result.error_code is None

    def test_cp1252_fallback(self):
        data = "Facture caf\xe9".encode("cp1252")
        result = extract_text("note.txt", "text/plain", data)
        assert "café" in result.text

    def test_empty_txt_reports_no_text(self):
        result = extract_text("vide.txt", "text/plain", b"   \n  ")
        assert result.text == ""
        assert result.error_code == ERREUR_NO_TEXT

    def test_truncation_at_200000_chars(self):
        data = ("a" * 150 + "\n") * 2000  # bien au-delà de la limite
        result = extract_text("gros.txt", "text/plain", data.encode())
        assert len(result.text) == MAX_TEXT_LENGTH
        assert result.truncated is True
        assert result.raw_length > MAX_TEXT_LENGTH


# ---------------------------------------------------------------------------
# PDF
# ---------------------------------------------------------------------------


class TestPdfExtraction:
    def test_pdf_text_extracted(self):
        data = build_pdf(["Facture N F-42 du 15/03/2024 Montant 100 MAD"])
        result = extract_text("facture.pdf", "application/pdf", data)
        assert "Facture N F-42" in result.text
        assert result.method == "pdf_text"
        assert result.error_code is None

    def test_pdf_without_text_is_honest(self):
        data = build_pdf([""])
        result = extract_text("scan.pdf", "application/pdf", data)
        assert result.text == ""
        assert result.error_code == ERREUR_NO_TEXT
        assert "OCR" in (result.error_message or "")

    def test_pdf_partial_pages_marks_warning(self):
        data = build_pdf(["Page avec du texte utile", ""])
        result = extract_text("mixte.pdf", "application/pdf", data)
        assert "Page avec du texte utile" in result.text
        assert result.error_code == ERREUR_OCR_UNAVAILABLE
        assert result.pages_with_text == 1
        assert result.pages_total == 2

    def test_corrupted_pdf_fails_cleanly(self):
        result = extract_text(
            "casse.pdf", "application/pdf", b"%PDF-1.4 corrupt"
        )
        assert result.text == ""
        assert result.error_code is not None
        assert "Traceback" not in (result.error_message or "")


# ---------------------------------------------------------------------------
# Office
# ---------------------------------------------------------------------------


class TestOfficeExtraction:
    def test_docx_paragraphs_and_tables(self):
        result = extract_text("facture.docx", "", build_docx())
        assert "Atlas Services" in result.text
        assert "Article | Prix" in result.text
        assert result.method == "docx_text"

    def test_xlsx_sheets_and_cells(self):
        result = extract_text("facture.xlsx", "", build_xlsx())
        assert "[Facture]" in result.text
        assert "Prestation" in result.text
        assert "12500" in result.text
        assert result.method == "xlsx_text"

    def test_pptx_slides(self):
        result = extract_text("rapport.pptx", "", build_pptx())
        assert "[Slide 1]" in result.text
        assert "resultats" in result.text
        assert result.method == "pptx_text"


# ---------------------------------------------------------------------------
# OCR (mocké : Tesseract absent de la machine)
# ---------------------------------------------------------------------------


class TestImageOcr:
    def test_ocr_available_extracts_text(self):
        with patch.object(ocr_module, "pytesseract") as mock_pt:
            mock_pt.get_tesseract_version.return_value = "5.3.0"
            mock_pt.get_languages.return_value = ["eng", "fra"]
            mock_pt.image_to_string.return_value = "Facture scannee 42\n"
            result = extract_text("scan.png", "image/png", build_png())

        assert result.text == "Facture scannee 42"
        assert result.method == "ocr_image"
        assert result.ocr_used is True
        assert result.ocr_language == "fra+eng"

    def test_ocr_unavailable_when_engine_missing(self):
        with patch.object(ocr_module, "pytesseract", None):
            result = extract_text("scan.png", "image/png", build_png())

        assert result.text == ""
        assert result.method == "ocr_unavailable"
        assert result.error_code == ERREUR_OCR_UNAVAILABLE
        assert "OCR indisponible" in (result.error_message or "")
        assert "Traceback" not in (result.error_message or "")

    def test_ocr_unavailable_when_language_missing(self):
        with patch.object(ocr_module, "pytesseract") as mock_pt:
            mock_pt.get_tesseract_version.return_value = "5.3.0"
            mock_pt.get_languages.return_value = ["deu"]
            result = extract_text("scan.jpg", "image/jpeg", build_png())

        assert result.text == ""
        assert result.error_code == ERREUR_OCR_UNAVAILABLE
        assert "langue" in (result.error_message or "").lower()

    def test_ocr_failure_never_invents_text(self):
        with patch.object(ocr_module, "pytesseract") as mock_pt:
            mock_pt.get_tesseract_version.return_value = "5.3.0"
            mock_pt.get_languages.return_value = ["eng"]
            mock_pt.image_to_string.side_effect = RuntimeError("timeout")
            result = extract_text("scan.png", "image/png", build_png())

        assert result.text == ""
        assert result.error_code == ERREUR_OCR_UNAVAILABLE


# ---------------------------------------------------------------------------
# Formats non supportés
# ---------------------------------------------------------------------------


class TestUnsupported:
    @pytest.mark.parametrize(
        "filename", ["doc.zip", "image.gif", "virus.exe", "sansextension"]
    )
    def test_unsupported_extension_raises(self, filename):
        with pytest.raises(UnsupportedAnalysisFormatError):
            extract_text(filename, "", b"contenu")
