"""Tests du prétraitement OCR (Sprint 4, preprocessing.py).

Images synthétiques déterministes (Pillow), aucun document personnel.
Les tests OCR réels Tesseract sont exclus : pipeline mocké comme dans
``test_analysis_text_extraction.py``.
"""

import io
from unittest.mock import patch

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont

from app.modules.analysis import ocr as ocr_module
from app.modules.analysis.ocr import extract_from_image
from app.modules.analysis.preprocessing import (
    PreprocessingError,
    assess_quality,
    binarize,
    deskew,
    estimate_skew_angle,
    enhance_contrast,
    preprocess_image,
    reduce_noise,
    resize_for_ocr,
    to_grayscale,
)


def _font(size: int = 28):
    for candidate in (
        r"C:\Windows\Fonts\arial.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ):
        try:
            return ImageFont.truetype(candidate, size)
        except Exception:
            continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def make_text_image(
    width=1600,
    height=900,
    lines=("Facture numero F-2026-001", "Montant total : 12500 DH", "Date : 15 decembre 2026"),
    color=(0, 0, 0),
    background=(255, 255, 255),
    mode="RGB",
):
    img = Image.new(mode, (width, height), background)
    draw = ImageDraw.Draw(img)
    font = _font(28)
    y = 60
    for line in lines:
        draw.text((60, y), line, fill=color, font=font)
        y += 55
    return img


def to_bytes(img: Image.Image, fmt="PNG") -> bytes:
    buf = io.BytesIO()
    img.save(buf, format=fmt)
    return buf.getvalue()


# ---------------------------------------------------------------------------
# Évaluation de qualité
# ---------------------------------------------------------------------------

class TestQualityAssessment:
    def test_clean_image_is_not_low_contrast(self):
        q = assess_quality(make_text_image())
        assert not q.is_low_contrast
        assert not q.is_blank
        assert q.ink_ratio > 0.0

    def test_blank_image(self):
        q = assess_quality(Image.new("RGB", (400, 300), (255, 255, 255)))
        assert q.is_blank

    def test_low_contrast_detected(self):
        img = make_text_image(color=(205, 205, 205))
        assert assess_quality(img).is_low_contrast

    def test_colorful_detected(self):
        img = make_text_image(color=(255, 150, 150))
        assert assess_quality(img).is_colorful

    def test_noise_detected(self):
        rng = np.random.default_rng(0)
        img = make_text_image()
        arr = np.asarray(img).copy()
        mask = rng.random(arr.shape[:2]) < 0.05
        arr[mask] = (0, 0, 0)
        noisy = Image.fromarray(arr)
        assert assess_quality(noisy).is_noisy


# ---------------------------------------------------------------------------
# Étapes unitaires
# ---------------------------------------------------------------------------

class TestSteps:
    def test_grayscale_conversion_modes(self):
        rgb = make_text_image()
        rgba = make_text_image(mode="RGBA")
        gray = make_text_image(mode="L", color=0, background=255)
        assert to_grayscale(rgb).mode == "L"
        assert to_grayscale(rgba).mode == "L"
        assert to_grayscale(gray).mode == "L"
        # Transparence composée sur blanc : fond blanc, pas noir.
        out = to_grayscale(rgba)
        assert out.getpixel((out.width - 5, out.height - 5)) == 255

    def test_transparent_text_preserved(self):
        img = Image.new("RGBA", (800, 300), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        draw.text((40, 40), "Texte transparent", fill=(0, 0, 0, 255), font=_font(30))
        gray = to_grayscale(img)
        arr = np.asarray(gray)
        assert arr[0, 0] == 255
        assert (arr < 180).mean() > 0.001

    def test_reduce_noise_lowers_noise_score(self):
        rng = np.random.default_rng(0)
        img = make_text_image()
        arr = np.asarray(img).copy()
        arr[rng.random(arr.shape[:2]) < 0.05] = (0, 0, 0)
        noisy = to_grayscale(Image.fromarray(arr))
        before = assess_quality(noisy).noise_score
        after = assess_quality(reduce_noise(noisy)).noise_score
        assert after < before

    def test_enhance_contrast_increases_std(self):
        faded = to_grayscale(make_text_image(color=(200, 200, 200)))
        boosted = enhance_contrast(faded)
        assert np.asarray(boosted, dtype=float).std() > np.asarray(
            faded, dtype=float
        ).std()

    def test_binarize_only_black_and_white(self):
        out = binarize(to_grayscale(make_text_image(color=(180, 180, 180))))
        assert set(np.unique(np.asarray(out)).tolist()) <= {0, 255}

    def test_resize_downscale_over_limit(self):
        img = Image.new("L", (6000, 100), 255)
        out = resize_for_ocr(img)
        assert max(out.size) == 5000

    def test_resize_upscale_small(self):
        img = make_text_image(width=300, height=150)
        out = resize_for_ocr(img)
        assert out.width > 300

    def test_resize_unchanged_in_target_band(self):
        img = Image.new("L", (1600, 900), 255)
        assert resize_for_ocr(img).size == (1600, 900)


# ---------------------------------------------------------------------------
# Deskew
# ---------------------------------------------------------------------------

class TestDeskew:
    def test_straight_image_no_correction(self):
        gray = to_grayscale(make_text_image())
        angle, _ = estimate_skew_angle(gray)
        assert abs(angle) < 0.3

    def test_skew_detected_and_corrected(self):
        clean = make_text_image()
        skewed = clean.rotate(3, expand=True, fillcolor=(255, 255, 255))
        gray = to_grayscale(skewed)
        angle, confidence = estimate_skew_angle(gray)
        assert angle == pytest.approx(-3.0, abs=1.0)
        assert confidence >= 1.03
        corrected, applied, _ = deskew(gray)
        assert applied == pytest.approx(angle, abs=0.26)
        re_angle, _ = estimate_skew_angle(corrected)
        assert abs(re_angle) < abs(angle)

    def test_sparse_image_no_deskew(self):
        img = Image.new("RGB", (200, 60), (255, 255, 255))
        draw = ImageDraw.Draw(img)
        draw.text((10, 15), "mot", fill=(0, 0, 0), font=_font(16))
        angle, confidence = estimate_skew_angle(to_grayscale(img))
        assert angle == 0.0


# ---------------------------------------------------------------------------
# Pipeline complète
# ---------------------------------------------------------------------------

class TestPipeline:
    def test_clean_image_grayscale_not_binarized(self):
        out = preprocess_image(make_text_image())
        assert out.mode == "L"
        assert len(np.unique(np.asarray(out))) > 2  # pas de binarisation

    def test_low_contrast_binarized(self):
        img = make_text_image(color=(210, 210, 210))
        out = preprocess_image(img)
        assert out.mode == "L"
        values = set(np.unique(np.asarray(out)).tolist())
        assert values <= {0, 255}
        assert (np.asarray(out) == 0).mean() > 0.0

    def test_colorful_not_binarized(self):
        img = make_text_image(color=(255, 150, 150))
        out = preprocess_image(img)
        assert len(np.unique(np.asarray(out))) > 2

    def test_blank_image_safe(self):
        out = preprocess_image(Image.new("RGB", (800, 600), (255, 255, 255)))
        assert out.mode == "L"
        assert np.asarray(out).min() == 255

    def test_small_image_upscaled(self):
        out = preprocess_image(make_text_image(width=300, height=150))
        assert out.width > 300

    def test_oversized_side_downscaled(self):
        out = preprocess_image(Image.new("RGB", (6000, 800), (255, 255, 255)))
        assert max(out.size) == 5000

    def test_pixel_cap_rejected(self):
        huge = Image.new("L", (9000, 5000), 255)  # 45 Mpx > plafond
        with pytest.raises(PreprocessingError):
            preprocess_image(huge)

    def test_pixel_cap_enforced_before_decoding(self):
        # PNG tronqué juste après l'en-tête IHDR : les dimensions sont
        # connues sans décoder les données. Le plafond doit rejeter
        # l'image (« volumineuse »), pas tenter un décodage voué à
        # l'échec (« illisible »).
        full = to_bytes(Image.new("L", (9000, 5000), 255))
        truncated = full[:100]
        with Image.open(io.BytesIO(truncated)) as opened:
            with pytest.raises(PreprocessingError, match="volumineuse"):
                preprocess_image(opened)

    def test_skewed_image_corrected(self):
        skewed = make_text_image().rotate(
            -4, expand=True, fillcolor=(255, 255, 255)
        )
        before_angle, _ = estimate_skew_angle(to_grayscale(skewed))
        out = preprocess_image(skewed)
        after_angle, _ = estimate_skew_angle(out)
        assert abs(before_angle) > 2.0
        assert abs(after_angle) < abs(before_angle)

    def test_original_not_mutated(self):
        img = make_text_image()
        snapshot = img.copy()
        preprocess_image(img)
        assert img.mode == snapshot.mode
        assert img.size == snapshot.size
        assert np.array_equal(np.asarray(img), np.asarray(snapshot))

    def test_exif_orientation_corrected(self):
        img = make_text_image(width=400, height=200)
        exif = Image.Exif()
        exif[274] = 6  # rotation 90° CW à appliquer à l'affichage
        data = to_bytes(img, "JPEG")
        # ré-encode avec EXIF (Pillow écrit l'exif fourni)
        buf = io.BytesIO()
        img.save(buf, format="JPEG", exif=exif.tobytes())
        with Image.open(io.BytesIO(buf.getvalue())) as opened:
            out = preprocess_image(opened)
        assert out.width < out.height  # 400x200 -> 200x400


# ---------------------------------------------------------------------------
# Repli (fallback)
# ---------------------------------------------------------------------------

class TestFallback:
    def test_step_failure_falls_back_to_rgb(self):
        img = make_text_image()
        with patch(
            "app.modules.analysis.preprocessing.reduce_noise",
            side_effect=RuntimeError("boom"),
        ):
            # image bruitée pour forcer l'étape fautive
            rng = np.random.default_rng(0)
            arr = np.asarray(img).copy()
            arr[rng.random(arr.shape[:2]) < 0.05] = (0, 0, 0)
            noisy = Image.fromarray(arr)
            out = preprocess_image(noisy)
        assert out.mode == "RGB"
        assert out.size == noisy.size

    def test_deadline_fallback_deskew_skipped(self):
        skewed = make_text_image().rotate(
            3, expand=True, fillcolor=(255, 255, 255)
        )
        out = preprocess_image(skewed, time_budget_seconds=0.01)
        assert out.mode in ("L", "RGB")


# ---------------------------------------------------------------------------
# Intégration OCR (mockée) + contrats
# ---------------------------------------------------------------------------

class TestOcrIntegration:
    def _mock_tesseract(self, captured):
        mock = type("M", (), {})()
        return mock

    def test_preprocessed_image_reaches_tesseract(self):
        captured = {}

        class FakeTesseract:
            @staticmethod
            def get_tesseract_version():
                return "5.3.0"

            @staticmethod
            def get_languages(config=""):
                return ["eng", "fra"]

            @staticmethod
            def image_to_string(image, lang=None, timeout=None):
                captured["mode"] = image.mode
                captured["lang"] = lang
                captured["timeout"] = timeout
                return "Facture 42\n"

        data = to_bytes(make_text_image())
        with patch.object(ocr_module, "pytesseract", FakeTesseract):
            result = extract_from_image(data)
        assert result.available is True
        assert result.text == "Facture 42"
        assert result.language == "fra+eng"
        assert captured["mode"] == "L"       # prétraitement appliqué
        assert captured["lang"] == "fra+eng"
        assert captured["timeout"] == 30

    def test_preprocessing_failure_falls_back_in_ocr(self):
        captured = {}

        class FakeTesseract:
            @staticmethod
            def get_tesseract_version():
                return "5.3.0"

            @staticmethod
            def get_languages(config=""):
                return ["eng"]

            @staticmethod
            def image_to_string(image, lang=None, timeout=None):
                captured["mode"] = image.mode
                return "repli ok"

        data = to_bytes(make_text_image())
        with patch.object(ocr_module, "pytesseract", FakeTesseract):
            with patch.object(
                ocr_module, "preprocess_image",
                side_effect=RuntimeError("boom"),
            ):
                result = extract_from_image(data)
        assert result.available is True
        assert captured["mode"] == "RGB"     # préparation historique

    def test_corrupt_image_unavailable(self):
        class FakeTesseract:
            @staticmethod
            def get_tesseract_version():
                return "5.3.0"

            @staticmethod
            def get_languages(config=""):
                return ["eng"]

        with patch.object(ocr_module, "pytesseract", FakeTesseract):
            result = extract_from_image(b"ceci n'est pas une image")
        assert result.available is False
        assert result.error_code == "ocr_unavailable"
        assert "Traceback" not in (result.error_message or "")
