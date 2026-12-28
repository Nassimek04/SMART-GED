"""Isolated, single-document PDF text/OCR worker; stdin and JSON stdout only."""

import io
import json
import math
import sys
from contextlib import closing
from dataclasses import asdict

from app.modules.analysis.pdf_process_limits import limit_pdf_worker_memory

PDF_DPI = 220
MAX_OCR_PAGES = 12
MAX_OCR_SIDE = 4_200
MAX_OCR_PAGE_PIXELS = 12_000_000
MAX_OCR_TOTAL_PIXELS = 80_000_000
OCR_PAGE_TIMEOUT_SECONDS = 10


class PdfLimitError(ValueError):
    pass


def _render_scale(page, user_unit: float, remaining_pixels: int):
    # PDFium dimensions include the crop box and the page's intrinsic rotation.
    # It does not apply UserUnit when converting canvas units to pixels.
    scale = PDF_DPI * user_unit / 72
    sizes = [value * scale for value in page.get_size()]
    if any(not math.isfinite(side) or not 0 < side <= MAX_OCR_SIDE for side in sizes):
        raise PdfLimitError("Dimensions d'une page numérisée trop grandes ou invalides.")
    pixels = math.ceil(sizes[0]) * math.ceil(sizes[1])
    if pixels > min(remaining_pixels, MAX_OCR_PAGE_PIXELS):
        raise PdfLimitError("Le PDF dépasse le budget de pixels pour l'OCR.")
    return scale, pixels


def _extract(data: bytes):
    from pypdf import PdfReader

    from app.modules.analysis.model import (
        ERREUR_EXTRACTION, ERREUR_NO_TEXT, ERREUR_OCR_UNAVAILABLE, MAX_PDF_PAGES, MAX_TEXT_LENGTH,
        METHODE_MIXED, METHODE_OCR_IMAGE, METHODE_PDF_TEXT,
    )
    from app.modules.analysis.text_extraction import ExtractionResult, _failed

    try:
        reader = PdfReader(io.BytesIO(data), strict=True)
        if reader.is_encrypted:
            return _failed(METHODE_PDF_TEXT, "pdf_encrypted",
                           "Les PDF protégés par mot de passe ne sont pas pris en charge.")
        total = len(reader.pages)
        if total > MAX_PDF_PAGES:
            raise PdfLimitError(f"Le PDF dépasse la limite de {MAX_PDF_PAGES} pages.")
        if not total:
            return _failed(METHODE_PDF_TEXT, ERREUR_NO_TEXT, "Le PDF ne contient aucune page.")

        # Keep only the bounded text prefix of each page while counting all text.
        fragments = []
        missing = []
        raw_length = 0
        count = 0
        language = None
        ocr_used = False
        warning = None
        for index, page in enumerate(reader.pages):
            text = (page.extract_text() or "").strip()
            if text:
                count += 1
                raw_length += len(text)
            else:
                missing.append(index)
            fragments.append(text[:MAX_TEXT_LENGTH])

        if len(missing) > MAX_OCR_PAGES:
            raise PdfLimitError(f"Le PDF dépasse la limite de {MAX_OCR_PAGES} pages à lire par OCR.")
        native_count = count
        if missing:
            import pypdfium2 as pdfium
            from app.modules.analysis.ocr import extract_from_pil_image

            remaining = MAX_OCR_TOTAL_PIXELS
            with closing(pdfium.PdfDocument(data)) as rendered:
                if len(rendered) != total:
                    return _failed(METHODE_PDF_TEXT, ERREUR_EXTRACTION,
                                   "La structure des pages du PDF est incohérente.")
                for index in missing:
                    unit = float(reader.pages[index].user_unit)
                    with closing(rendered[index]) as page:
                        scale, pixels = _render_scale(page, unit, remaining)
                        remaining -= pixels
                        with closing(page.render(
                            scale=scale, grayscale=True, may_draw_forms=False,
                        )) as bitmap, bitmap.to_pil() as image:
                            result = extract_from_pil_image(image, timeout=OCR_PAGE_TIMEOUT_SECONDS)
                    if result.error_code:
                        if result.error_code == ERREUR_OCR_UNAVAILABLE and count:
                            warning = result.error_code
                            break
                        return _failed(METHODE_OCR_IMAGE, result.error_code,
                                       result.error_message or "Lecture OCR impossible.")
                    ocr_used = True
                    language = result.language
                    if result.text:
                        count += 1
                        raw_length += len(result.text)
                        fragments[index] = result.text[:MAX_TEXT_LENGTH]
    except PdfLimitError as exc:
        return _failed(METHODE_PDF_TEXT, "pdf_limits", str(exc))
    except Exception:
        return _failed(METHODE_PDF_TEXT, ERREUR_EXTRACTION,
                       "Impossible de lire ou de rastériser ce PDF.")

    if not count:
        return _failed(METHODE_OCR_IMAGE, ERREUR_NO_TEXT,
                       "L'OCR n'a détecté aucun texte dans ce PDF.")
    method = METHODE_PDF_TEXT
    if ocr_used:
        method = METHODE_MIXED if native_count else METHODE_OCR_IMAGE
    # Join only the bounded prefix and preserve full length and coverage.
    remaining = MAX_TEXT_LENGTH
    bounded = []
    for fragment in filter(None, fragments):
        if bounded:
            bounded.append("\n\n"[:remaining])
            remaining = max(0, remaining - 2)
        bounded.append(fragment[:remaining])
        remaining -= len(bounded[-1])
        if not remaining:
            break
    raw_length += 2 * (count - 1)
    return ExtractionResult(
        text="".join(bounded), method=method, ocr_used=ocr_used,
        ocr_language=language, raw_length=raw_length,
        truncated=raw_length > MAX_TEXT_LENGTH, pages_total=total, pages_with_text=count,
        error_code=(warning or ERREUR_NO_TEXT) if count < total else None,
        error_message=f"{total - count} page(s) sans texte extractible." if count < total else None,
    )


if __name__ == "__main__":
    # The parent attaches the Windows job before providing any input.
    limit_pdf_worker_memory()
    pdf = sys.stdin.buffer.read(20 * 1024 * 1024 + 1)
    sys.stdout.write(json.dumps(asdict(_extract(pdf))))
