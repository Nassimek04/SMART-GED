"""Prétraitement d'image avant OCR (Sprint 4, extension).

Pipeline adaptatif, déterministe et borné, opérant uniquement sur une
représentation temporaire en mémoire : le document GridFS n'est jamais
modifié. Chaque étape est une fonction pure testable individuellement.
En cas d'échec sur une image par ailleurs valide, repli sur la
préparation historique (RGB + limitation de taille), jamais d'erreur
silencieuse ni de texte inventé.

Dépendances : Pillow (principal) + NumPy (profil de projection pour
le redressement et seuillage d'Otsu).
"""

import time
from dataclasses import dataclass
from typing import Optional

import numpy as np
from PIL import Image, ImageFilter, ImageOps

from app.modules.analysis.model import MAX_IMAGE_SIDE

# --- Bornes de sécurité (mémoire / temps) ----------------------------------
MAX_DECODED_PIXELS = 40_000_000       # plafond de pixels décodés
DEFAULT_TIME_BUDGET_SECONDS = 10.0    # budget du prétraitement seul
DESKEW_THUMBNAIL_SIDE = 1200          # miniature pour la recherche d'angle
DESKEW_MAX_ANGLE = 10.0               # degrés cherchés (±)
DESKEW_MIN_CONFIDENCE = 1.03          # amélioration minimale du profil
DESKEW_MIN_INK_PIXELS = 500           # en-deçà, angle non fiable
TARGET_LONG_SIDE = 2000               # bande cible du côté long
UPSCALE_THRESHOLD = 1500              # sous ce côté, sur-échantillonnage
MAX_UPSCALE_FACTOR = 2.5
LOW_CONTRAST_SPAN = 100.0             # papier→encre < 100 niveaux = pâle
NOISE_MEAN_DIFF = 6.0                 # écart moyen vs médiane → bruité
COLORFUL_MIN_FRACTION = 0.0005        # part de pixels saturés suffisante
COLORFUL_MIN_SPREAD = 30.0            # écart max-min canaux parmi eux
SPARSE_INK_RATIO = 0.002              # en-deçà : pas de deskew fiable
BLANK_INK_RATIO = 0.0005
BLANK_MAX_SPAN = 20.0                 # …et aucun contraste → page blanche


class PreprocessingError(ValueError):
    """Image illisible ou hors bornes (contrat aligné sur ``ValueError``)."""


@dataclass(frozen=True)
class QualityAssessment:
    """Métriques simples guidant le choix des transformations."""

    width: int
    height: int
    mean: float
    std: float
    ink_ratio: float                 # part des pixels « encre » (< 180)
    is_blank: bool
    is_low_contrast: bool
    is_noisy: bool
    is_colorful: bool
    noise_score: float


# ---------------------------------------------------------------------------
# Conversions de base
# ---------------------------------------------------------------------------

def correct_orientation(image: Image.Image) -> Image.Image:
    """Applique l'orientation EXIF (sans jamais muter l'original)."""
    return ImageOps.exif_transpose(image)


def _on_white_background(image: Image.Image) -> Image.Image:
    """RGB/RGBA/P sur fond blanc (la transparence ne devient pas noire)."""
    if image.mode in ("RGBA", "LA") or (
        image.mode == "P" and "transparency" in image.info
    ):
        rgba = image.convert("RGBA")
        background = Image.new("RGB", rgba.size, (255, 255, 255))
        background.paste(rgba, mask=rgba.split()[3])
        return background
    return image.convert("RGB")


def to_grayscale(image: Image.Image) -> Image.Image:
    """Niveaux de gris sur fond blanc pour les images transparentes."""
    if image.mode == "L":
        return image.copy()
    return _on_white_background(image).convert("L")


def _thumbnail(image: Image.Image, side: int) -> Image.Image:
    """Copie réduite (statistiques / deskew), jamais l'original."""
    thumb = image.copy()
    thumb.thumbnail((side, side), Image.Resampling.LANCZOS)
    return thumb


# ---------------------------------------------------------------------------
# Évaluation de qualité
# ---------------------------------------------------------------------------

def assess_quality(image: Image.Image) -> QualityAssessment:
    """Calcule les métriques guidant la pipeline (sur miniature).

    Le contraste est mesuré papier→encre (médiane vs pixels d'encre),
    pas par l'écart-type global — trompeur sur les pages presque
    blanches. L'encre est définie relativement au fond (médiane − 40).
    """
    gray_full = to_grayscale(image)
    # Miniature 512 : à 256, le lissage dilue les traits fins et fausse
    # à la fois le contraste et le bruit impulsionnel.
    gray512 = _thumbnail(gray_full, 512)
    arr = np.asarray(gray512, dtype=np.float64)
    mean = float(arr.mean()) if arr.size else 255.0
    std = float(arr.std()) if arr.size else 0.0

    background = float(np.median(arr)) if arr.size else 255.0
    ink_mask = arr < (background - 40.0)
    ink_ratio = float(ink_mask.mean()) if arr.size else 0.0
    if ink_mask.any():
        contrast_span = background - float(arr[ink_mask].mean())
    else:
        contrast_span = 0.0
    arr512 = np.asarray(gray512, dtype=np.float64)
    median = gray512.filter(ImageFilter.MedianFilter(3))
    diff = np.abs(arr512 - np.asarray(median, dtype=np.float64))
    noise_score = float(diff.mean()) if diff.size else 0.0

    colorful = False
    if image.mode in ("RGB", "RGBA", "P"):
        rgb = np.asarray(
            _thumbnail(_on_white_background(image), 512), dtype=np.float64
        )
        if rgb.ndim == 3 and rgb.shape[2] >= 3:
            spread = rgb.max(axis=2) - rgb.min(axis=2)
            saturated = spread > 25.0
            if saturated.mean() > COLORFUL_MIN_FRACTION:
                colorful = float(spread[saturated].mean()) > COLORFUL_MIN_SPREAD

    return QualityAssessment(
        width=image.width,
        height=image.height,
        mean=mean,
        std=std,
        ink_ratio=ink_ratio,
        is_blank=ink_ratio < BLANK_INK_RATIO and contrast_span < BLANK_MAX_SPAN,
        is_low_contrast=contrast_span < LOW_CONTRAST_SPAN,
        is_noisy=noise_score > NOISE_MEAN_DIFF,
        is_colorful=colorful,
        noise_score=noise_score,
    )


# ---------------------------------------------------------------------------
# Étapes uninaires
# ---------------------------------------------------------------------------

def reduce_noise(gray: Image.Image) -> Image.Image:
    """Filtre médian 3×3 : supprime le bruit impulsionnel."""
    return gray.filter(ImageFilter.MedianFilter(3))


def enhance_contrast(gray: Image.Image) -> Image.Image:
    """Auto-contraste plein histogramme (documents pâles/fadés)."""
    return ImageOps.autocontrast(gray, cutoff=0)


def otsu_threshold(gray: Image.Image) -> int:
    """Seuil d'Otsu sur histogramme 256 niveaux (NumPy)."""
    hist = np.asarray(gray, dtype=np.uint8).ravel()
    counts = np.bincount(hist, minlength=256).astype(np.float64)
    total = counts.sum()
    if total == 0:
        return 128
    levels = np.arange(256, dtype=np.float64)
    sum_total = float((levels * counts).sum())
    weight_bg = 0.0
    sum_bg = 0.0
    best_var = -1.0
    threshold = 128
    for t in range(256):
        weight_bg += counts[t]
        if weight_bg == 0:
            continue
        weight_fg = total - weight_bg
        if weight_fg == 0:
            break
        sum_bg += t * counts[t]
        mean_bg = sum_bg / weight_bg
        mean_fg = (sum_total - sum_bg) / weight_fg
        var_between = weight_bg * weight_fg * (mean_bg - mean_fg) ** 2
        if var_between > best_var:
            best_var = var_between
            threshold = t
    return int(threshold)


def binarize(gray: Image.Image) -> Image.Image:
    """Binarisation par seuil d'Otsu (noir 0 / blanc 255)."""
    arr = np.asarray(gray.convert("L"), dtype=np.uint8)
    binary = np.where(arr > otsu_threshold(gray.convert("L")), 255, 0)
    return Image.fromarray(binary.astype(np.uint8), mode="L")


def resize_for_ocr(image: Image.Image) -> Image.Image:
    """Bande de taille favorable à Tesseract, sans gonfler l'inutile.

    - côté > ``MAX_IMAGE_SIDE`` : réduction (comportement historique) ;
    - côté < 1500 px : sur-échantillonnage borné (×2,5 max) vers ~2000 px ;
    - sinon : inchangé.
    """
    width, height = image.size
    longest = max(width, height)
    if longest <= 0:
        raise PreprocessingError("Dimension d'image invalide.")
    resample = Image.Resampling.LANCZOS
    if longest > MAX_IMAGE_SIDE:
        ratio = MAX_IMAGE_SIDE / longest
        return image.resize(
            (max(1, int(width * ratio)), max(1, int(height * ratio))),
            resample,
        )
    if longest < UPSCALE_THRESHOLD:
        factor = min(MAX_UPSCALE_FACTOR, TARGET_LONG_SIDE / longest)
        if factor > 1.05:
            return image.resize(
                (max(1, round(width * factor)),
                 max(1, round(height * factor))),
                resample,
            )
    return image


# ---------------------------------------------------------------------------
# Redressement (deskew) par profil de projection
# ---------------------------------------------------------------------------

def _ink_thumbnail(gray: Image.Image) -> Image.Image:
    """Miniature binaire inversée (encre blanche sur noir) pour le profil."""
    thumb = _thumbnail(gray.convert("L"), DESKEW_THUMBNAIL_SIDE)
    arr = np.asarray(thumb, dtype=np.uint8)
    ink = np.where(arr < 200, 255, 0).astype(np.uint8)
    return Image.fromarray(ink, mode="L")


def _projection_score(ink: Image.Image) -> float:
    """Variance du profil horizontal : maximale quand le texte est droit."""
    arr = np.asarray(ink, dtype=np.float64)
    if arr.size == 0:
        return 0.0
    rows = arr.sum(axis=1)
    return float((rows ** 2).sum())


def estimate_skew_angle(
    gray: Image.Image, deadline: Optional[float] = None
) -> tuple[float, float]:
    """Angle de correction (degrés, convention Pillow) + confiance.

    Recherche grossière (±10°, pas 1°) puis affinée (±1°, pas 0,25°)
    sur miniature bornée. Confiance = score_best / score_0°. Retourne
    ``(0.0, 0.0)`` si l'encre est insuffisante ou le délai dépassé.
    """
    ink = _ink_thumbnail(gray)
    ink_pixels = int((np.asarray(ink) > 0).sum())
    if ink_pixels < DESKEW_MIN_INK_PIXELS:
        return 0.0, 0.0

    def expired() -> bool:
        return deadline is not None and time.monotonic() > deadline

    def score_at(angle: float) -> float:
        rotated = ink.rotate(
            angle, resample=Image.Resampling.NEAREST, fillcolor=0
        )
        return _projection_score(rotated)

    base_score = _projection_score(ink)
    if base_score <= 0:
        return 0.0, 0.0

    best_angle, best_score = 0.0, base_score
    coarse = np.arange(-DESKEW_MAX_ANGLE, DESKEW_MAX_ANGLE + 0.1, 1.0)
    for angle in coarse:
        if expired():
            return 0.0, 0.0
        score = score_at(float(angle))
        if score > best_score:
            best_angle, best_score = float(angle), score

    for offset in np.arange(-1.0, 1.01, 0.25):
        if expired():
            break
        angle = best_angle + float(offset)
        if abs(angle) > DESKEW_MAX_ANGLE:
            continue
        score = score_at(angle)
        if score > best_score:
            best_angle, best_score = angle, score

    return best_angle, best_score / base_score


def deskew(
    gray: Image.Image, deadline: Optional[float] = None
) -> tuple[Image.Image, float, float]:
    """Redresse seulement si l'angle est fiable (confiance bornée).

    Retourne ``(image, angle_appliqué, confiance)`` ; image inchangée
    (copie niveaux de gris) quand la correction n'est pas retenue.
    """
    angle, confidence = estimate_skew_angle(gray, deadline=deadline)
    if abs(angle) < 0.3 or confidence < DESKEW_MIN_CONFIDENCE:
        return gray.convert("L"), 0.0, confidence
    corrected = gray.convert("L").rotate(
        angle,
        resample=Image.Resampling.BICUBIC,
        expand=False,
        fillcolor=255,
    )
    return corrected, angle, confidence


# ---------------------------------------------------------------------------
# Pipeline adaptative + repli
# ---------------------------------------------------------------------------

def _fallback_prepare(image: Image.Image) -> Image.Image:
    """Préparation historique : RGB sur fond blanc + plafond de taille."""
    prepared = _on_white_background(image)
    width, height = prepared.size
    longest = max(width, height)
    if longest > MAX_IMAGE_SIDE:
        ratio = MAX_IMAGE_SIDE / longest
        prepared = prepared.resize(
            (max(1, int(width * ratio)), max(1, int(height * ratio))),
            Image.Resampling.LANCZOS,
        )
    return prepared


def preprocess_image(
    image: Image.Image,
    time_budget_seconds: float = DEFAULT_TIME_BUDGET_SECONDS,
) -> Image.Image:
    """Pipeline adaptative complète, avec repli intégré.

    Lève ``PreprocessingError`` uniquement pour image illisible ou
    hors bornes (pixels décodés) ; tout autre échec retombe sur
    ``_fallback_prepare`` (RGB + taille), jamais sur une exception
    pour une image valide.
    """
    deadline = time.monotonic() + max(0.1, float(time_budget_seconds))
    # Dimensions lues dans l'en-tête (aucun décodage) : le plafond de
    # pixels est appliqué AVANT tout décodage coûteux.
    width, height = image.size
    if width <= 0 or height <= 0:
        raise PreprocessingError("Dimension d'image invalide.")
    if width * height > MAX_DECODED_PIXELS:
        raise PreprocessingError("Image trop volumineuse (pixels décodés).")

    try:
        image.load()
    except Exception as exc:
        raise PreprocessingError("Image illisible.") from exc

    try:
        oriented = correct_orientation(image)
        quality = assess_quality(oriented)
        gray = to_grayscale(oriented)

        if quality.is_blank:
            return resize_for_ocr(gray)

        if quality.is_noisy and time.monotonic() < deadline:
            gray = reduce_noise(gray)
        if quality.is_low_contrast and time.monotonic() < deadline:
            gray = enhance_contrast(gray)

        if (
            quality.ink_ratio >= SPARSE_INK_RATIO
            and time.monotonic() < deadline
        ):
            gray, _, _ = deskew(gray, deadline=deadline)

        # Binarisation conditionnelle : contraste faible uniquement, et
        # jamais sur document couleur (tampons/cachés à préserver).
        if quality.is_low_contrast and not quality.is_colorful:
            gray = binarize(gray)

        return resize_for_ocr(gray)
    except PreprocessingError:
        raise
    except Exception:
        return _fallback_prepare(image)
