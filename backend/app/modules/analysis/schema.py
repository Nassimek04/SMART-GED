"""Schemas Pydantic pour l'analyse (validation → 422)."""

from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, Field

from app.modules.documents.schema import DocumentResponse


class ClassificationCandidate(BaseModel):
    """Candidat de classification, trié par score décroissant."""

    category_id: str
    category_name: str
    score: float
    confidence: float = Field(ge=0.0, le=1.0)
    matched_terms: list[str] = Field(default_factory=list)


class AnalysisEntities(BaseModel):
    """Entités extraites du texte (listes dédupliquées et limitées)."""

    dates: list[str] = Field(default_factory=list)
    montants: list[str] = Field(default_factory=list)
    emails: list[str] = Field(default_factory=list)
    telephones: list[str] = Field(default_factory=list)
    numeros: list[str] = Field(default_factory=list)
    pourcentages: list[str] = Field(default_factory=list)


class DocumentAnalysisResponse(BaseModel):
    """Analyse retournée par l'API.

    ``texte_extrait`` est tronqué à 200 000 caractères maximum
    (``texte_tronque`` + ``text_length`` documentent la troncature).
    """

    id: str
    document_id: str
    version: int
    file_id: str
    filename: str
    content_type: str
    statut: str
    extraction_method: str
    ocr_used: bool
    ocr_language: Optional[str] = None
    texte_extrait: Optional[str] = None
    texte_tronque: bool = False
    text_length: int = 0
    langue_detectee: str = "unknown"
    predicted_category_id: Optional[str] = None
    predicted_category_name: Optional[str] = None
    classification_confidence: float = 0.0
    classification_candidates: list[ClassificationCandidate] = Field(
        default_factory=list
    )
    resume: Optional[str] = None
    mots_cles: list[str] = Field(default_factory=list)
    entites: AnalysisEntities = Field(default_factory=AnalysisEntities)
    suggested_metadata: dict[str, Any] = Field(default_factory=dict)
    error_code: Optional[str] = None
    error_message: Optional[str] = None
    analyzed_by: Optional[str] = None
    date_creation: datetime
    date_modification: datetime
    date_analyse: Optional[datetime] = None
    provider: Optional[str] = None
    model_id: Optional[str] = None
    analysis_outcome: Optional[str] = None
    fallback_reason: Optional[str] = None
    duration_seconds: Optional[float] = None
    prompt_tokens: Optional[int] = None
    completion_tokens: Optional[int] = None
    total_tokens: Optional[int] = None
    evidence: dict[str, Any] = Field(default_factory=dict)
    analysis_run_id: Optional[str] = None
    suggestion_sources: dict[str, Any] = Field(default_factory=dict)
    disagreements: list[dict[str, Any]] = Field(default_factory=list)


class AnalysisRunRequest(BaseModel):
    """Corps optionnel de lancement d'analyse."""

    version: Optional[int] = Field(
        default=None, ge=1, description="Version à analyser (défaut : courante)"
    )


class ApplySuggestionRequest(BaseModel):
    """Options d'application d'une suggestion.

    Par défaut : catégorie ET métadonnées appliquées (si disponibles),
    sans écraser les valeurs existantes.
    """

    apply_category: bool = True
    apply_metadata: bool = True
    overwrite: bool = False
    expected_run_id: Optional[str] = Field(
        default=None,
        description="Run d'analyse attendu ; 409 si la suggestion est périmée",
    )


class RejectSuggestionRequest(BaseModel):
    """Rejet explicite d'une suggestion (décision humaine tracée)."""

    expected_run_id: Optional[str] = Field(
        default=None,
        description="Run d'analyse attendu ; 409 si la suggestion est périmée",
    )
    reason: Optional[str] = Field(default=None, max_length=500)


class FieldDecisionRequest(BaseModel):
    """Décision humaine sur UN champ suggéré (acceptation ou rejet).

    ``expected_run_id`` : 409 si l'analyse a été relancée.
    ``expected_metadata_revision`` : 409 si les métadonnées ont changé
    depuis le chargement (CAS anti lost-update vs corrections manuelles).
    """

    expected_run_id: Optional[str] = Field(
        default=None,
        description="Run d'analyse attendu ; 409 si la suggestion est périmée",
    )
    expected_metadata_revision: Optional[int] = Field(
        default=None,
        ge=0,
        description="Révision metadata attendue ; 409 si elle a changé",
    )
    reason: Optional[str] = Field(default=None, max_length=500)


class ApplySuggestionResponse(BaseModel):
    """Document mis à jour + analyse utilisée."""

    document: DocumentResponse
    analysis: DocumentAnalysisResponse
