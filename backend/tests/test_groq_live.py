"""Test live Groq (opt-in uniquement).

Exécuter seulement avec un document synthétique et une clé locale :
    $env:GROQ_LIVE_TEST = "1"
    $env:GROQ_ENABLED = "true"   (+ GROQ_API_KEY dans l'environnement)
    pytest tests/test_groq_live.py -s

Sans ces conditions le test est ignoré (skipped), jamais simulé.
"""

import os
from datetime import datetime, timezone

import pytest

from app.core.ai_config import get_groq_settings
from app.modules.analysis.llm import GroqLLMClient
from app.modules.categories.model import Category, CategoryField

LIVE_ENABLED = os.environ.get("GROQ_LIVE_TEST") == "1"


def make_categories():
    return [
        Category(
            id="cat-facture-live", nom="Facture", nom_normalise="facture",
            description="Factures fournisseurs", couleur=None, icone=None,
            champs=[
                CategoryField("numero_facture", "Numero de facture", "texte", True),
                CategoryField("montant_total", "Montant total", "nombre", True),
                CategoryField("fournisseur", "Fournisseur", "texte", False),
            ],
            actif=True,
            date_creation=datetime(2024, 1, 1, tzinfo=timezone.utc),
            date_modification=datetime(2024, 1, 1, tzinfo=timezone.utc),
        )
    ]


SYNTHETIC_TEXT = (
    "Facture N° FAC-LIVE-001 du 02/01/2026. Fournisseur : Atlas "
    "Services (document synthétique de test). Montant total : 8500 MAD."
)


@pytest.mark.skipif(
    not LIVE_ENABLED, reason="Test live désactivé (GROQ_LIVE_TEST != 1)"
)
def test_live_groq_structured_analysis():
    settings = get_groq_settings()
    if not settings.is_enabled:
        pytest.skip("Groq non configuré/activé dans l'environnement")

    result = GroqLLMClient(settings=settings).analyze(
        SYNTHETIC_TEXT, make_categories()
    )
    print(f"\nprovider={result.provider} model={result.model_id}")
    print(f"predicted={result.predicted_category_id} "
          f"confidence={result.confidence}")
    print(f"suggested={result.suggested_metadata}")
    print(f"tokens={result.total_tokens} duration={result.duration_seconds:.2f}s")

    assert result.provider == "groq"
    assert result.model_id == settings.GROQ_MODEL
    assert result.predicted_category_id in ("cat-facture-live", None)
    # Aucun champ inventé : seuls les champs définis peuvent être suggérés.
    assert set(result.suggested_metadata) <= {
        "numero_facture", "montant_total", "fournisseur"
    }
    for value in result.suggested_metadata.values():
        assert value is not None and value != ""
