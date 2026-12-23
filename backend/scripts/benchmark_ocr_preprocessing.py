"""Benchmark OCR avant/après prétraitement (images synthétiques).

Génère cinq fixtures déterministes au texte de référence connu
(propre, bruité, faible contraste, incliné, petite taille), puis —
si Tesseract + fra/eng sont réellement disponibles — compare la
préparation historique (``ocr._prepare_image``) au nouveau
``preprocessing.preprocess_image`` avec la même configuration
Tesseract, en mesurant CER, WER et durées.

Sans Tesseract réel, le script génère les fixtures, imprime le
blocage explicitement et ne produit aucun chiffre d'exactitude
inventé.

Usage :
    python scripts/benchmark_ocr_preprocessing.py [--fixtures-out DIR]
"""

import argparse
import io
import time
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

REFERENCE_TEXT = (
    "Facture numero F-2026-001\n"
    "Fournisseur : Atlas Services\n"
    "Montant total : 12500 DH\n"
    "Date : 15 decembre 2026"
)


# ---------------------------------------------------------------------------
# Métriques
# ---------------------------------------------------------------------------

def _levenshtein(a: list[str], b: list[str]) -> int:
    if not a:
        return len(b)
    if not b:
        return len(a)
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1,
                           prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def normalize_for_scoring(text: str) -> str:
    return " ".join((text or "").split())


def cer(reference: str, hypothesis: str) -> float:
    ref = normalize_for_scoring(reference)
    hyp = normalize_for_scoring(hypothesis)
    if not ref:
        return 0.0 if not hyp else 1.0
    return _levenshtein(list(ref), list(hyp)) / len(ref)


def wer(reference: str, hypothesis: str) -> float:
    ref_words = normalize_for_scoring(reference).split()
    hyp_words = normalize_for_scoring(hypothesis).split()
    if not ref_words:
        return 0.0 if not hyp_words else 1.0
    return _levenshtein(ref_words, hyp_words) / len(ref_words)


# ---------------------------------------------------------------------------
# Fixtures synthétiques déterministes
# ---------------------------------------------------------------------------

def _font(size: int = 30):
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


def _base(width=1600, height=900, color=(0, 0, 0)):
    img = Image.new("RGB", (width, height), (255, 255, 255))
    draw = ImageDraw.Draw(img)
    y = 70
    for line in REFERENCE_TEXT.splitlines():
        draw.text((60, y), line, fill=color, font=_font(30))
        y += 60
    return img


ALT_REFERENCE_TEXT = (
    "Bon de livraison numero BL-987\n"
    "Client : Nadia BENALI\n"
    "Total commande : 3400 DH\n"
    "Ville : Casablanca"
)


def _base_alt(width=1600, height=900, color=(0, 0, 0)):
    img = Image.new("RGB", (width, height), (255, 255, 255))
    draw = ImageDraw.Draw(img)
    y = 70
    for line in ALT_REFERENCE_TEXT.splitlines():
        draw.text((60, y), line, fill=color, font=_font(30))
        y += 60
    return img


def build_fixtures() -> dict[str, tuple[Image.Image, str]]:
    """Fixtures principales + validation indépendante (autre texte)."""
    import numpy as np

    fixtures: dict[str, tuple[Image.Image, str]] = {
        "clean": (_base(), REFERENCE_TEXT),
    }

    noisy_arr = np.asarray(fixtures["clean"][0]).copy()
    rng = np.random.default_rng(42)
    noisy_arr[rng.random(noisy_arr.shape[:2]) < 0.04] = (0, 0, 0)
    fixtures["noisy"] = (Image.fromarray(noisy_arr), REFERENCE_TEXT)

    fixtures["low_contrast"] = (
        _base(color=(205, 205, 205)), REFERENCE_TEXT)
    fixtures["skewed_3deg"] = (
        fixtures["clean"][0].rotate(3, expand=True, fillcolor=(255, 255, 255)),
        REFERENCE_TEXT,
    )
    # Petit scan réaliste : rendu pleine taille puis réduit (les glyphes
    # sont réellement sous-échantillonnés, pas seulement la toile petite).
    fixtures["small"] = (
        _base().resize((420, 236), Image.Resampling.LANCZOS),
        REFERENCE_TEXT,
    )

    # --- Validation indépendante (texte différent, non utilisé pour régler)
    fixtures["val_clean"] = (_base_alt(), ALT_REFERENCE_TEXT)
    fixtures["val_skewed_-5deg"] = (
        _base_alt().rotate(-5, expand=True, fillcolor=(255, 255, 255)),
        ALT_REFERENCE_TEXT,
    )
    fixtures["val_faded"] = (
        _base_alt(color=(222, 222, 222)), ALT_REFERENCE_TEXT)
    salt = np.asarray(_base_alt()).copy()
    rng2 = np.random.default_rng(7)
    salt[rng2.random(salt.shape[:2]) < 0.08] = (0, 0, 0)
    fixtures["val_noisy8pct"] = (Image.fromarray(salt), ALT_REFERENCE_TEXT)

    stamp = _base_alt()
    draw = ImageDraw.Draw(stamp)
    draw.text((60, 350), "PAYE LE 20/12/2026", fill=(200, 30, 30),
              font=_font(34))
    fixtures["val_color_stamp"] = (stamp, ALT_REFERENCE_TEXT)
    fixtures["val_small"] = (
        _base_alt().resize((500, 281), Image.Resampling.LANCZOS),
        ALT_REFERENCE_TEXT,
    )
    return fixtures


# ---------------------------------------------------------------------------
# Benchmark (nécessite un vrai Tesseract)
# ---------------------------------------------------------------------------

def run_benchmark(
    fixtures: dict[str, tuple[Image.Image, str]],
) -> list[dict]:
    from app.modules.analysis import ocr as ocr_module
    from app.modules.analysis.preprocessing import preprocess_image

    available, language, message = ocr_module.probe_ocr()
    if not available:
        raise RuntimeError(f"Tesseract indisponible : {message}")

    rows: list[dict] = []
    for name, (image, reference) in fixtures.items():
        buf = io.BytesIO()
        image.save(buf, format="PNG")
        data = buf.getvalue()

        def run(preprocess: bool):
            with Image.open(io.BytesIO(data)) as opened:
                opened.load()
                start = time.perf_counter()
                prepared = (
                    preprocess_image(opened)
                    if preprocess
                    else ocr_module._prepare_image(opened)
                )
                prep_seconds = time.perf_counter() - start
                start = time.perf_counter()
                text = ocr_module.pytesseract.image_to_string(
                    prepared, lang=language,
                    timeout=ocr_module.OCR_TIMEOUT_SECONDS,
                )
                ocr_seconds = time.perf_counter() - start
            return text or "", prep_seconds, ocr_seconds

        base_text, base_prep_t, base_ocr_t = run(False)
        prep_text, prep_t, prep_ocr_t = run(True)
        b_cer, p_cer = cer(reference, base_text), cer(reference, prep_text)
        rows.append({
            "fixture": name,
            "reference": normalize_for_scoring(reference),
            "base_text": normalize_for_scoring(base_text),
            "prep_text": normalize_for_scoring(prep_text),
            "base_cer": round(b_cer, 4),
            "prep_cer": round(p_cer, 4),
            "cer_reduction_pct": (
                round(100.0 * (b_cer - p_cer) / b_cer, 1) if b_cer > 0 else 0.0
            ),
            "base_wer": round(wer(reference, base_text), 4),
            "prep_wer": round(wer(reference, prep_text), 4),
            "base_prep_seconds": round(base_prep_t, 3),
            "prep_seconds": round(prep_t, 3),
            "base_ocr_seconds": round(base_ocr_t, 3),
            "prep_ocr_seconds": round(prep_ocr_t, 3),
            "base_total_seconds": round(base_prep_t + base_ocr_t, 3),
            "prep_total_seconds": round(prep_t + prep_ocr_t, 3),
        })
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixtures-out", type=Path, default=None,
                        help="dossier où écrire les PNG synthétiques")
    args = parser.parse_args()

    fixtures = build_fixtures()
    if args.fixtures_out:
        args.fixtures_out.mkdir(parents=True, exist_ok=True)
        for name, (image, _ref) in fixtures.items():
            image.save(args.fixtures_out / f"{name}.png")
        print(f"fixtures écrites dans {args.fixtures_out}")

    try:
        rows = run_benchmark(fixtures)
    except Exception as exc:  # jamais de chiffres inventés
        print(f"BLOQUÉ: benchmark réel impossible — {exc}")
        print("Installez Tesseract + fra/eng puis relancez pour mesurer.")
        return 2

    header = (f"{'fixture':18} {'CER av.':>8} {'CER ap.':>8} {'dCER %':>7} "
              f"{'WER av.':>8} {'WER ap.':>8} {'OCR av.':>8} {'pret.':>7} "
              f"{'OCR ap.':>8}")
    print(header)
    for r in rows:
        print(f"{r['fixture']:18} {r['base_cer']:>8} {r['prep_cer']:>8} "
              f"{r['cer_reduction_pct']:>6}% {r['base_wer']:>8} "
              f"{r['prep_wer']:>8} {r['base_ocr_seconds']:>7}s "
              f"{r['prep_seconds']:>6}s {r['prep_ocr_seconds']:>7}s")
    print("\n--- Textes extraits (référence identique avant/après si CER=0) ---")
    for r in rows:
        print(f"\n[{r['fixture']}] réf: {r['reference']}")
        print(f"  avant: {r['base_text']}")
        print(f"  après: {r['prep_text']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
