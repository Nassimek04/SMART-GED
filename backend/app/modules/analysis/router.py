"""Routes d'analyse de documents (Sprint 4).

Endpoints sous ``/api/v1/documents`` :

- ``POST   /{id}/analysis``                    (documents:write)
- ``GET    /{id}/analysis``                    (documents:read)
- ``GET    /{id}/versions/{version}/analysis`` (documents:read)
- ``POST   /{id}/analysis/apply-suggestion``   (documents:write)

Mêmes règles de propriété que les documents (cross-user = 404).
"""

import logging
from dataclasses import asdict
from typing import Annotated, Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Path, status

from app.modules.analysis.exceptions import (
    AnalysisError,
    AnalysisInProgressError,
    AnalysisNoSuggestionError,
    AnalysisNotFoundError,
    AnalysisStaleSuggestionError,
    AnalysisValidationError,
    OCRUnavailableError,
    UnsupportedAnalysisFormatError,
)
from app.modules.analysis.schema import (
    AnalysisEntities,
    AnalysisRunRequest,
    ApplySuggestionRequest,
    ApplySuggestionResponse,
    ClassificationCandidate,
    DocumentAnalysisResponse,
    RejectSuggestionRequest,
)
from app.modules.analysis.service import AnalysisService
from app.modules.documents.exceptions import (
    DocumentNotFoundError,
    DocumentVersionNotFoundError,
)
from app.modules.documents.exceptions import (
    MetadataValidationError as DocumentMetadataValidationError,
)
from app.modules.permissions.dependencies import require_permission
from app.modules.users.model import User

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/v1/documents",
    tags=["Analysis"],
)


def handle_analysis_error(e: Exception) -> HTTPException:
    """Traduit les exceptions métier en HTTP (sans fuite de détails)."""
    if isinstance(
        e,
        (
            AnalysisNotFoundError,
            DocumentNotFoundError,
            DocumentVersionNotFoundError,
        ),
    ):
        return HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(e)
        )
    if isinstance(e, (AnalysisInProgressError, AnalysisStaleSuggestionError)):
        return HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(e)
        )
    if isinstance(e, UnsupportedAnalysisFormatError):
        return HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=str(e),
        )
    if isinstance(
        e,
        (
            AnalysisValidationError,
            AnalysisNoSuggestionError,
            DocumentMetadataValidationError,
        ),
    ):
        return HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(e),
        )
    if isinstance(e, OCRUnavailableError):
        return HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(e),
        )
    if isinstance(e, AnalysisError):
        logger.exception("Échec d'analyse : %s", e)
        return HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Erreur interne.",
        )
    logger.exception("Échec inattendu de l'analyse.")
    return HTTPException(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        detail="Erreur interne.",
    )


def _to_response(analysis) -> DocumentAnalysisResponse:
    """Convertit le modèle domaine en réponse Pydantic."""
    payload = asdict(analysis)
    payload["classification_candidates"] = [
        ClassificationCandidate(**candidate)
        for candidate in analysis.classification_candidates
    ]
    payload["entites"] = AnalysisEntities(**analysis.entites)
    return DocumentAnalysisResponse(**payload)


# ---------------------------------------------------------------------------
# Analyse
# ---------------------------------------------------------------------------


@router.post(
    "/{document_id}/analysis",
    response_model=DocumentAnalysisResponse,
    summary="Analyser un document (OCR + NLP local)",
)
def run_analysis(
    document_id: str,
    body: Optional[AnalysisRunRequest] = None,
    current_user: User = Depends(
        require_permission("documents:write")
    ),
) -> DocumentAnalysisResponse:
    """Lance ou relance l'analyse de la version courante.

    - **version** (corps optionnel) : analyse une version précise.
    - Une analyse unique existe par ``(document_id, version)`` : une
      relance met à jour l'enregistrement au lieu d'en créer un autre.
    - ``415`` format non extractible, ``409`` analyse déjà en cours,
      ``503`` OCR indisponible (aucun texte inventé).
    """
    service = AnalysisService()
    try:
        version = body.version if body is not None else None
        return _to_response(
            service.run_analysis(document_id, current_user, version)
        )
    except Exception as e:
        raise handle_analysis_error(e) from None


@router.get(
    "/{document_id}/analysis",
    response_model=DocumentAnalysisResponse,
    summary="Analyse de la version courante",
)
def get_analysis(
    document_id: str,
    current_user: User = Depends(
        require_permission("documents:read")
    ),
) -> DocumentAnalysisResponse:
    """Retourne l'analyse de la version courante ; ``404`` si absente."""
    try:
        return _to_response(
            AnalysisService().get_analysis(document_id, current_user)
        )
    except Exception as e:
        raise handle_analysis_error(e) from None


@router.get(
    "/{document_id}/versions/{version}/analysis",
    response_model=DocumentAnalysisResponse,
    summary="Analyse d'une version précise",
)
def get_version_analysis(
    document_id: str,
    version: Annotated[
        int, Path(ge=1, description="Numéro de version")
    ],
    current_user: User = Depends(
        require_permission("documents:read")
    ),
) -> DocumentAnalysisResponse:
    """Retourne l'analyse d'une version ; ``404`` si absente."""
    try:
        return _to_response(
            AnalysisService().get_analysis(
                document_id, current_user, version
            )
        )
    except Exception as e:
        raise handle_analysis_error(e) from None


# ---------------------------------------------------------------------------
# Application d'une suggestion
# ---------------------------------------------------------------------------


@router.post(
    "/{document_id}/analysis/apply-suggestion",
    response_model=ApplySuggestionResponse,
    summary="Appliquer la suggestion d'analyse au document",
)
def apply_suggestion(
    document_id: str,
    body: Optional[ApplySuggestionRequest] = None,
    current_user: User = Depends(
        require_permission("documents:write")
    ),
) -> ApplySuggestionResponse:
    """Applique la suggestion d'analyse (catégorie et/ou métadonnées).

    - Défaut : ``apply_category`` et ``apply_metadata`` à ``true``.
    - Sans ``overwrite``, seuls les champs absents ou vides sont
      renseignés (aucune valeur existante écrasée).
    - L'état final est revalidé selon les règles Sprint 3 (``422`` si
      invalide). L'analyse utilisée est celle de la version courante.
    """
    options = body if body is not None else ApplySuggestionRequest()
    try:
        document, analysis = AnalysisService().apply_suggestion(
            document_id, current_user, options
        )
        return ApplySuggestionResponse(
            document=document, analysis=_to_response(analysis)
        )
    except Exception as e:
        raise handle_analysis_error(e) from None


@router.post(
    "/{document_id}/analysis/reject-suggestion",
    response_model=DocumentAnalysisResponse,
    summary="Rejeter explicitement la suggestion d'analyse",
)
def reject_suggestion(
    document_id: str,
    body: Optional[RejectSuggestionRequest] = None,
    current_user: User = Depends(
        require_permission("documents:write")
    ),
) -> DocumentAnalysisResponse:
    """Enregistre le rejet humain de la suggestion courante.

    Ne modifie ni le document ni l'analyse ; seule la décision est
    tracée (`suggestion_rejected`). ``409`` si `expected_run_id` ne
    correspond plus à l'analyse courante (suggestion périmée).
    """
    options = body if body is not None else RejectSuggestionRequest()
    try:
        return _to_response(
            AnalysisService().reject_suggestion(
                document_id, current_user, options
            )
        )
    except Exception as e:
        raise handle_analysis_error(e) from None
