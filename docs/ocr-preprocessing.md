# OCR Image Preprocessing

## Architecture

`backend/app/modules/analysis/preprocessing.py` — pipeline adaptatif,
déterministe et borné, appliqué **en mémoire uniquement** dans
`ocr.extract_from_image` (le document GridFS n'est jamais modifié,
aucun contrat public OCR/NLP ne change). Tout échec du prétraitement
sur une image valide retombe sur la préparation historique
(RGB sur fond blanc + plafond `MAX_IMAGE_SIDE`), qui reste dans
`ocr.py` comme repli explicite au site d'appel.

```
bytes GridFS → Image.open → EXIF transpose → évaluation qualité
  → (si bruité) filtre médian → (si pâle) autocontraste
  → deskew conditionnel → binarisation conditionnelle (Otsu)
  → redimensionnement conditionnel → Tesseract (langue/timeout inchangés)
```

## Critères de sélection (seuils dans `preprocessing.py`)

| Métrique | Seuil | Action |
|---|---|---|
| Orientation EXIF | toujours | `ImageOps.exif_transpose` |
| Page blanche | encre < 0,05 % **et** span papier→encre < 20 | pipeline minimal (gris + taille) |
| Bruit | écart moyen vs médiane > 6 (miniature 512) | filtre médian 3×3 |
| Faible contraste | span papier→encre < 100 niveaux | autocontraste, puis Otsu |
| Couleur (tampons) | > 0,05 % pixels saturés, écart canaux moyen > 30 | **pas** de binarisation |
| Deskew | encre ≥ 0,2 %, ≥ 500 px d'encre, amélioration profil ≥ 3 % | rotation corrigée (±10°, affinage 0,25°) |
| Taille | côté > 5000 → réduction ; < 1500 → sur-échantillonnage ≤ ×2,5 vers 2000 | `resize_for_ocr` |

Le contraste est mesuré papier→encre (médiane vs moyenne des pixels
d'encre), **pas** par l'écart-type global — trompeur sur les pages
presque blanches (constaté en test : document sain à std ≈ 9).

## Bornes de sécurité

- Plafond de pixels décodés : 40 Mpx (`PreprocessingError` au-delà →
  repli, puis échec OCR propre si l'image est illisible).
- Budget temps du prétraitement seul : 10 s (le timeout Tesseract ne
  le couvre pas) ; le deskew travaille sur miniature ≤ 1200 px avec
  recherche grossière + affinage bornés.
- Images transparentes composées sur fond blanc (jamais noir).
- Aucun contenu de document journalisé.

## Dépendances

Pillow (déjà déclaré) + **NumPy ≥ 1.26** ajouté dans `pyproject.toml`
(profil de projection + histogramme d'Otsu). Pas d'OpenCV.

## Benchmark — méthodologie et résultats réels

Script : `backend/scripts/benchmark_ocr_preprocessing.py`
Fixtures synthétiques déterministes au texte français connu
(`docs/ocr-preprocessing-fixtures/` : clean, noisy, low_contrast,
skewed_3deg, small), même configuration Tesseract avant/après
(langue sondée, timeout 30 s), métriques CER/WER (distance de
Levenshtein, casse préservée, espaces normalisés) + durées.

**Résultats réels mesurés** (Tesseract 5.4.0.20240606, `fra+eng`,
même configuration avant/après ; la première passe avec une fixture
`small` mal construite — toile 420×260 rognant la 4ᵉ ligne — a été
invalidée et remplacée par de vrais scans réduits) :

| Fixture | CER avant | CER après | WER avant | WER après | Prétraitement |
|---|---|---|---|---|---|
| clean | 0.000 | 0.000 | 0.000 | 0.000 | 0.14 s |
| noisy (4 %) | 0.505 | **0.000** | 0.765 | 0.000 | 0.18 s |
| low_contrast | 0.000 | 0.000 | 0.000 | 0.000 | 0.04 s |
| skewed_3deg | 0.000 | 0.000 | 0.000 | 0.000 | 0.17 s |
| small (réduit 420px) | 0.718 | **0.019** | 0.941 | 0.118 | 0.02 s |
| val_clean | 0.000 | 0.000 | 0.000 | 0.000 | 0.13 s |
| val_skewed_-5deg | 0.010 | **0.000** | 0.059 | 0.000 | 0.18 s |
| val_faded | 0.000 | 0.000 | 0.000 | 0.000 | 0.03 s |
| val_noisy8pct | 1.000 | **0.031** | 1.000 | 0.176 | 0.19 s |
| val_color_stamp | 0.198* | 0.198* | 0.176* | 0.176* | 0.13 s |
| val_small (réduit 500px) | 0.177 | **0.000** | 0.588 | 0.000 | 0.03 s |

\* CER du tampon-couleur inchangé avant/après : l'écart vient du
texte du tampon, absent de la référence — le tampon est préservé.

Aucune régression mesurée ; les images propres/fadées sont déjà
parfaitement lues par Tesseract (aucun gain revendiqué dessus).

**Intégration réelle vérifiée** : `extract_text` sur fixtures réelles
→ `method=ocr_image`, `ocr_used=True`, `fra+eng` ; classification NLP
correcte (Facture 0,73 ; Bon de livraison 0,56), entités dates/
montants/numéros extraites ; OCR corrompu → `ocr_unavailable` ;
image blanche → `no_extractable_text` (contrats inchangés).

```powershell
cd backend
python scripts/benchmark_ocr_preprocessing.py --fixtures-out ..\docs\ocr-preprocessing-fixtures
```

## Tests

`backend/tests/test_analysis_preprocessing.py` (32 tests) : propre,
gris/RGB/RVB transparent, bruité, faible contraste, petite image,
inclinée (angle détecté ≈ −3° pour +3° appliqués), EXIF, blanche/
sparse, corrompue, dépassement de bornes (côté et pixels),
non-mutation de l'original, repli sur panne d'étape, intégration OCR
mockée (image prétraitée reçue par Tesseract, langue/timeout
inchangés, repli RGB si le prétraitement échoue).

## Limitations connues

- Binarisation Otsu globale (pas d'adaptatif type OpenCV) : les
  tampons clairs en couleur peuvent s'atténuer — d'où le garde-fou
  « document couleur » ; les images photographiques restent hors
  périmètre OCR.
- Deskew limité à ±10° et aux rotations franches de texte ligne par ligne.
- Pas d'OCR des PDF scannés (inchangé, hors périmètre).
- Exactitude mesurée sur fixtures synthétiques uniquement (voir
  ci-dessus) ; documents réels scannés non couverts par ce benchmark.

## Intégration

Branche `feature/ocr-preprocessing`, basée sur
`origin/feature/ocr-nlp` (83aee79). Aucune modification de
`develop`, `main`, PR #4 ni de la branche OCR/NLP d'origine.
