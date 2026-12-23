"""OCR des images via Tesseract (Sprint 4).

Le binaire Tesseract est optionnel : s'il est absent, l'OCR est
marqué indisponible avec un ``error_code`` clair. Aucun texte n'est
jamais inventé.
"""

import io
from dataclasses import dataclass
from typing import Optional

from PIL import Image, UnidentifiedImageError

from app.modules.analysis.model import (
    MAX_IMAGE_SIDE,
    OCR_TIMEOUT_SECONDS,
    ERREUR_OCR_UNAVAILABLE,
)
from app.modules.analysis.preprocessing import preprocess_image

try:  # pragma: no cover - import défensif (dépendance installée)
    import pytesseract
except ImportError:  # pragma: no cover
    pytesseract = None  # type: ignore[assignment]


MESSAGE_MOTEUR_ABSENT = (
    "OCR indisponible : le moteur Tesseract n'est pas installé "
    "sur le serveur."
)
MESSAGE_LANGUE_ABSENTE = (
    "OCR indisponible : aucune langue adaptée (fra/eng) n'est "
    "installée pour Tesseract."
)
MESSAGE_ECHEC = (
    "OCR indisponible : échec de la lecture de l'image."
)

# Langues préférées, dans l'ordre (fra+eng si possible).
_PREFERRED = ("fra+eng", "fra", "eng")


@dataclass
class OcrResult:
    """Résultat d'OCR (texte ou indisponibilité honnête)."""

    text: str = ""
    language: Optional[str] = None
    available: bool = False
    error_code: Optional[str] = None
    error_message: Optional[str] = None


def _choose_language(languages: list[str]) -> Optional[str]:
    """Choisit la langue d'OCR : fra+eng, fra, eng, sinon None."""
    available = set(languages or [])
    if "fra" in available and "eng" in available:
        return "fra+eng"
    if "fra" in available:
        return "fra"
    if "eng" in available:
        return "eng"
    return None


def probe_ocr() -> tuple[bool, Optional[str], Optional[str]]:
    """Interroge l'environnement OCR.

    Returns:
        ``(disponible, langue, message)`` — ``disponible=False`` avec un
        message clair si le binaire ou la langue manque.
    """
    if pytesseract is None:
        return False, None, MESSAGE_MOTEUR_ABSENT
    try:
        pytesseract.get_tesseract_version()
    except Exception:
        return False, None, MESSAGE_MOTEUR_ABSENT
    try:
        languages = list(pytesseract.get_languages(config="") or [])
    except Exception:
        return False, None, MESSAGE_MOTEUR_ABSENT
    language = _choose_language(languages)
    if language is None:
        return False, None, MESSAGE_LANGUE_ABSENTE
    return True, language, None


def _prepare_image(image: Image.Image) -> Image.Image:
    """Conversion propre sans jamais modifier l'original GridFS.

    - Mode RGB/RGBA/L converti en RGB (OCR plus fiable).
    - Redimensionnement si un côté dépasse ``MAX_IMAGE_SIDE``.
    """
    if image.mode in ("RGBA", "P", "LA"):
        image = image.convert("RGB")
    elif image.mode != "RGB":
        image = image.convert("RGB")
    width, height = image.size
    if width <= 0 or height <= 0:
        raise ValueError("Dimension d'image invalide.")
    if max(width, height) > MAX_IMAGE_SIDE:
        ratio = MAX_IMAGE_SIDE / max(width, height)
        image = image.resize(
            (max(1, int(width * ratio)), max(1, int(height * ratio))),
            Image.Resampling.LANCZOS,
        )
    return image


def extract_from_image(data: bytes) -> OcrResult:
    """Extrait le texte d'une image (PNG/JPG) par OCR.

    - Tesseract absent/langue absente → ``available=False`` + code clair.
    - Timeout ou échec de lecture → indisponible (aucun texte inventé).
    """
    available, language, message = probe_ocr()
    if not available:
        return OcrResult(
            available=False,
            error_code=ERREUR_OCR_UNAVAILABLE,
            error_message=message,
        )

    try:
        with Image.open(io.BytesIO(data)) as opened:
            try:
                image = preprocess_image(opened)
            except Exception:
                image = _prepare_image(opened)
            text = pytesseract.image_to_string(  # type: ignore[union-attr]
                image,
                lang=language,
                timeout=OCR_TIMEOUT_SECONDS,
            )
    except (UnidentifiedImageError, OSError, ValueError):
        return OcrResult(
            available=False,
            error_code=ERREUR_OCR_UNAVAILABLE,
            error_message=MESSAGE_ECHEC,
        )
    except Exception:
        # Timeout OCR ou erreur Tesseract : indisponible, jamais de faux
        # texte.
        return OcrResult(
            available=False,
            error_code=ERREUR_OCR_UNAVAILABLE,
            error_message=MESSAGE_ECHEC,
        )

    return OcrResult(
        text=(text or "").strip(),
        language=language,
        available=True,
    )
