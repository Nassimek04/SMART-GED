"""Extraction de texte par format (Sprint 4).

Lecture en mémoire du fichier GridFS (≤ 20 Mo), limites strictes par
format, aucune macro/liens/scripts suivis, jamais de stack trace dans
les messages retour.
"""

import io
from dataclasses import dataclass
from typing import Optional

from app.modules.analysis.exceptions import UnsupportedAnalysisFormatError
from app.modules.analysis.model import (
    ERREUR_EXTRACTION,
    ERREUR_NO_TEXT,
    ERREUR_OCR_UNAVAILABLE,
    EXTRACTABLE_EXTENSIONS,
    MAX_DOCX_ITEMS,
    MAX_PDF_PAGES,
    MAX_SHAPES_PER_SLIDE,
    MAX_SLIDES,
    MAX_SHEETS,
    MAX_TEXT_LENGTH,
    MAX_XLSX_COLS,
    MAX_XLSX_ROWS,
    METHODE_DOCX_TEXT,
    METHODE_NATIVE_TEXT,
    METHODE_OCR_IMAGE,
    METHODE_OCR_UNAVAILABLE,
    METHODE_PDF_TEXT,
    METHODE_PPTX_TEXT,
    METHODE_XLSX_TEXT,
    IMAGE_EXTENSIONS,
)
from app.modules.analysis.ocr import extract_from_image
from app.modules.documents.model import get_extension


@dataclass
class ExtractionResult:
    """Texte extrait + provenance + avertissements."""

    text: str = ""
    method: str = METHODE_NATIVE_TEXT
    ocr_used: bool = False
    ocr_language: Optional[str] = None
    error_code: Optional[str] = None
    error_message: Optional[str] = None
    truncated: bool = False
    raw_length: int = 0
    pages_total: int = 0
    pages_with_text: int = 0


def _finalize(result: ExtractionResult) -> ExtractionResult:
    """Applique la limite de 200 000 caractères (troncature propre)."""
    text = result.text or ""
    result.raw_length = len(text)
    if len(text) > MAX_TEXT_LENGTH:
        result.text = text[:MAX_TEXT_LENGTH]
        result.truncated = True
    else:
        result.text = text
    return result


def _failed(method: str, error_code: str, message: str) -> ExtractionResult:
    return ExtractionResult(
        text="",
        method=method,
        error_code=error_code,
        error_message=message,
    )


# ---------------------------------------------------------------------------
# Formats texte et Office
# ---------------------------------------------------------------------------

def _extract_txt(data: bytes) -> ExtractionResult:
    """UTF-8 avec fallbacks propres + normalisation des retours ligne."""
    text = None
    for encoding in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            text = data.decode(encoding)
            break
        except (UnicodeDecodeError, LookupError):
            continue
    if text is None:
        return _failed(
            METHODE_NATIVE_TEXT,
            ERREUR_EXTRACTION,
            "Impossible de lire le contenu du fichier.",
        )
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if not text.strip():
        return _failed(
            METHODE_NATIVE_TEXT,
            ERREUR_NO_TEXT,
            "Ce fichier ne contient pas de texte extractible.",
        )
    return ExtractionResult(text=text, method=METHODE_NATIVE_TEXT)


def _extract_pdf(data: bytes) -> ExtractionResult:
    """Texte page par page via pypdf, pages sans texte ignorées."""
    try:
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(data))
        pages = reader.pages[:MAX_PDF_PAGES]
        total = len(reader.pages)
        fragments: list[str] = []
        with_text = 0
        for page in pages:
            try:
                page_text = (page.extract_text() or "").strip()
            except Exception:
                page_text = ""
            if page_text:
                with_text += 1
                fragments.append(page_text)
    except Exception:
        return _failed(
            METHODE_PDF_TEXT,
            ERREUR_EXTRACTION,
            "Impossible de lire le contenu du fichier.",
        )

    if not fragments:
        return _failed(
            METHODE_PDF_TEXT,
            ERREUR_NO_TEXT,
            "Ce PDF ne contient pas de texte extractible. L'OCR des PDF "
            "n'est pas disponible sur ce serveur.",
        )

    result = ExtractionResult(
        text="\n\n".join(fragments),
        method=METHODE_PDF_TEXT,
        pages_total=total,
        pages_with_text=with_text,
    )
    if with_text < total:
        # Certaines pages n'ont aucun texte : on ne prétend pas les avoir
        # lues, et l'OCR PDF n'est pas exécuté (pas d'outil local propre).
        result.error_code = ERREUR_OCR_UNAVAILABLE
        result.error_message = (
            f"{total - with_text} page(s) sans texte extractible ; "
            "l'OCR des PDF n'est pas disponible sur ce serveur."
        )
    return result


def _extract_docx(data: bytes) -> ExtractionResult:
    """Paragraphes + tableaux d'un DOCX (limites d'archives incluses)."""
    try:
        import docx

        document = docx.Document(io.BytesIO(data))
        fragments: list[str] = []
        budget = MAX_DOCX_ITEMS
        for paragraph in document.paragraphs:
            if budget <= 0:
                break
            budget -= 1
            content = (paragraph.text or "").strip()
            if content:
                fragments.append(content)
        for table in document.tables:
            if budget <= 0:
                break
            for row in table.rows:
                if budget <= 0:
                    break
                cells = [
                    (cell.text or "").strip() for cell in row.cells
                ]
                budget -= len(cells)
                line = " | ".join(c for c in cells if c)
                if line:
                    fragments.append(line)
    except Exception:
        return _failed(
            METHODE_DOCX_TEXT,
            ERREUR_EXTRACTION,
            "Impossible de lire le contenu du fichier.",
        )

    if not fragments:
        return _failed(
            METHODE_DOCX_TEXT,
            ERREUR_NO_TEXT,
            "Ce fichier ne contient pas de texte extractible.",
        )
    return ExtractionResult(
        text="\n".join(fragments), method=METHODE_DOCX_TEXT
    )


def _cell_value(value: object) -> Optional[str]:
    """Valeur de cellule exploitable (texte ou nombre), None si vide."""
    if value is None:
        return None
    if isinstance(value, bool):
        return "vrai" if value else "faux"
    if isinstance(value, (int, float)):
        return str(value)
    text = str(value).strip()
    return text or None


def _extract_xlsx(data: bytes) -> ExtractionResult:
    """Feuilles et cellules utiles avec limites (lignes/colonnes)."""
    try:
        import openpyxl

        workbook = openpyxl.load_workbook(
            io.BytesIO(data), read_only=True, data_only=True
        )
        fragments: list[str] = []
        try:
            for sheet in workbook.worksheets[:MAX_SHEETS]:
                fragments.append(f"[{sheet.title}]")
                rows = 0
                for row in sheet.iter_rows(
                    max_col=MAX_XLSX_COLS, values_only=True
                ):
                    if rows >= MAX_XLSX_ROWS:
                        break
                    rows += 1
                    values = [
                        v for v in (_cell_value(c) for c in row) if v
                    ]
                    if values:
                        fragments.append(" | ".join(values))
        finally:
            workbook.close()
    except Exception:
        return _failed(
            METHODE_XLSX_TEXT,
            ERREUR_EXTRACTION,
            "Impossible de lire le contenu du fichier.",
        )

    # La ligne de feuille seule ne compte pas comme du texte.
    if len(fragments) <= 1:
        return _failed(
            METHODE_XLSX_TEXT,
            ERREUR_NO_TEXT,
            "Ce fichier ne contient pas de texte extractible.",
        )
    return ExtractionResult(
        text="\n".join(fragments), method=METHODE_XLSX_TEXT
    )


def _extract_pptx(data: bytes) -> ExtractionResult:
    """Texte des slides avec limites (slides et formes)."""
    try:
        from itertools import islice

        from pptx import Presentation

        presentation = Presentation(io.BytesIO(data))
        fragments: list[str] = []
        # python-pptx n'accepte pas le slicing : islice évite de tout
        # charger pour un fichier volumineux.
        slides = list(islice(presentation.slides, MAX_SLIDES))
        for index, slide in enumerate(slides, start=1):
            parts: list[str] = []
            for shape in islice(slide.shapes, MAX_SHAPES_PER_SLIDE):
                if not getattr(shape, "has_text_frame", False):
                    continue
                for paragraph in shape.text_frame.paragraphs:
                    content = "".join(
                        run.text for run in paragraph.runs
                    ).strip()
                    if not content:
                        content = (paragraph.text or "").strip()
                    if content:
                        parts.append(content)
            if parts:
                fragments.append(
                    f"[Slide {index}]\n" + "\n".join(parts)
                )
    except Exception:
        return _failed(
            METHODE_PPTX_TEXT,
            ERREUR_EXTRACTION,
            "Impossible de lire le contenu du fichier.",
        )

    if not fragments:
        return _failed(
            METHODE_PPTX_TEXT,
            ERREUR_NO_TEXT,
            "Ce fichier ne contient pas de texte extractible.",
        )
    return ExtractionResult(
        text="\n".join(fragments), method=METHODE_PPTX_TEXT
    )


def _extract_image(data: bytes) -> ExtractionResult:
    """OCR d'une image (indisponible proprement si Tesseract manque)."""
    ocr = extract_from_image(data)
    if not ocr.available:
        return ExtractionResult(
            text="",
            method=METHODE_OCR_UNAVAILABLE,
            ocr_used=False,
            ocr_language=None,
            error_code=ocr.error_code or ERREUR_OCR_UNAVAILABLE,
            error_message=ocr.error_message,
        )
    if not ocr.text:
        return _failed(
            METHODE_OCR_IMAGE,
            ERREUR_NO_TEXT,
            "L'OCR n'a détecté aucun texte dans cette image.",
        )
    return ExtractionResult(
        text=ocr.text,
        method=METHODE_OCR_IMAGE,
        ocr_used=True,
        ocr_language=ocr.language,
    )


def extract_text(
    filename: str, content_type: str, data: bytes
) -> ExtractionResult:
    """Extrait le texte d'un fichier selon son extension.

    Lève ``UnsupportedAnalysisFormatError`` si le format n'est pas
    implémenté (415 côté API).
    """
    extension = get_extension(filename or "")
    if extension not in EXTRACTABLE_EXTENSIONS:
        raise UnsupportedAnalysisFormatError(
            "Format ne permettant aucune extraction de texte."
        )

    if extension == "txt":
        result = _extract_txt(data)
    elif extension == "pdf":
        result = _extract_pdf(data)
    elif extension == "docx":
        result = _extract_docx(data)
    elif extension == "xlsx":
        result = _extract_xlsx(data)
    elif extension == "pptx":
        result = _extract_pptx(data)
    elif extension in IMAGE_EXTENSIONS:
        result = _extract_image(data)
    else:  # pragma: no cover - défensif
        raise UnsupportedAnalysisFormatError(
            "Format ne permettant aucune extraction de texte."
        )
    return _finalize(result)
