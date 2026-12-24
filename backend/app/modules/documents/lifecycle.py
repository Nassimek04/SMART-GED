"""Business lifecycle, independent of deletion and human review status."""

from enum import Enum

from app.modules.analysis.model import (
    STATUT_COMPLETED,
    STATUT_FAILED,
    STATUT_PARTIAL,
    STATUT_PROCESSING,
)
from app.modules.documents.model import (
    STATUT_COMPLET,
    STATUT_CORRIGE,
    STATUT_INCOMPLET,
    VALIDATION_REJECTED,
    VALIDATION_VALIDATED,
)


class DocumentLifecycle(str, Enum):
    IMPORTE = "IMPORTE"
    EN_COURS_TRAITEMENT = "EN_COURS_TRAITEMENT"
    A_VERIFIER = "A_VERIFIER"
    INCOMPLET = "INCOMPLET"
    VALIDE = "VALIDE"
    ERREUR_TRAITEMENT = "ERREUR_TRAITEMENT"


def resolve_lifecycle(
    validation: str | None,
    verification: str | None,
    analysis: str | None = None,
) -> DocumentLifecycle:
    """Project current-version statuses without rewriting legacy records.

    Human validation wins over analysis. Rejection remains a separate
    decision and reopening removes the definitive validation override.
    Legacy ``corrige`` is also emitted for invalid fields, so it does not
    imply completeness; definitive validation always checks the values.
    """
    if validation == VALIDATION_VALIDATED:
        return DocumentLifecycle.VALIDE
    if analysis == STATUT_PROCESSING:
        return DocumentLifecycle.EN_COURS_TRAITEMENT
    if analysis == STATUT_FAILED:
        return DocumentLifecycle.ERREUR_TRAITEMENT
    if verification in (STATUT_INCOMPLET, STATUT_CORRIGE):
        return DocumentLifecycle.INCOMPLET
    if (
        verification == STATUT_COMPLET
        or analysis in (STATUT_COMPLETED, STATUT_PARTIAL)
        or validation == VALIDATION_REJECTED
    ):
        return DocumentLifecycle.A_VERIFIER
    return DocumentLifecycle.IMPORTE
