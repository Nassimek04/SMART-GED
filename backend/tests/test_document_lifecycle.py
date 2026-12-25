import pytest

from app.modules.documents.lifecycle import DocumentLifecycle, resolve_lifecycle


@pytest.mark.parametrize(
    ("validation", "verification", "analysis", "expected"),
    [
        (None, None, None, "IMPORTE"),
        ("pending", "non_verifie", "pending", "IMPORTE"),
        ("pending", "non_verifie", "processing", "EN_COURS_TRAITEMENT"),
        ("pending", "non_verifie", "completed", "A_VERIFIER"),
        ("pending", "non_verifie", "partial", "A_VERIFIER"),
        ("pending", "incomplet", "completed", "INCOMPLET"),
        ("pending", "corrige", None, "INCOMPLET"),
        ("pending", "non_verifie", "failed", "ERREUR_TRAITEMENT"),
        ("validated", None, "failed", "VALIDE"),
        ("rejected", "complet", None, "A_VERIFIER"),
        ("pending", "complet", None, "A_VERIFIER"),
    ],
)
def test_resolve_lifecycle(validation, verification, analysis, expected):
    assert resolve_lifecycle(validation, verification, analysis) is DocumentLifecycle(expected)
