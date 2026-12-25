"""Schemas Pydantic pour les documents (validation → 422)."""

from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, Field, field_validator

from app.modules.documents.lifecycle import DocumentLifecycle


class DocumentVersionResponse(BaseModel):
    """Version d'un document retournée par l'API."""

    id: str
    document_id: str
    version: int
    file_id: str
    filename: str
    content_type: str
    size: int
    sha256: str
    commentaire: Optional[str] = None
    uploaded_by: Optional[str] = None
    date_creation: datetime


class DocumentResponse(BaseModel):
    """Document retourné par l'API.

    ``current_file`` porte la version courante (fichier associé).
    """

    id: str
    titre: str
    description: Optional[str] = None
    category_id: Optional[str] = None
    owner_id: Optional[str] = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    statut: str
    statut_verification: Optional[str] = None
    lifecycle_status: DocumentLifecycle = DocumentLifecycle.IMPORTE
    # Validation définitive (Member 2) : les documents antérieurs sans
    # champ sont exposés comme "pending" (rétrocompatible).
    validation_status: str = "pending"
    validated_by: Optional[str] = None
    validated_at: Optional[datetime] = None
    rejection_reason: Optional[str] = None
    current_version: int
    date_creation: datetime
    date_modification: datetime
    created_by: Optional[str] = None
    updated_by: Optional[str] = None
    deleted_at: Optional[datetime] = None
    deleted_by: Optional[str] = None
    # Révision optimiste des metadata (0 si absente sur les anciens docs).
    metadata_revision: int = 0
    current_file: Optional[DocumentVersionResponse] = None


class PaginatedDocuments(BaseModel):
    """Résultat paginé des documents."""

    items: list[DocumentResponse]
    total: int
    page: int
    page_size: int


class SearchDocumentItem(DocumentResponse):
    """Document d'un résultat de recherche, avec un extrait court.

    ``extrait`` est un fragment (~160 caractères) autour de la
    correspondance ; jamais le texte complet.
    """

    extrait: Optional[str] = None


class PaginatedSearchDocuments(BaseModel):
    """Résultat paginé de la recherche avancée."""

    items: list[SearchDocumentItem]
    total: int
    page: int
    page_size: int


class ValidationResponse(BaseModel):
    """État de validation définitive après une opération Member 2.

    ``changed=False`` signifie que l'état cible était déjà atteint
    (idempotent : aucune écriture, aucun événement d'historique).
    """

    document_id: str
    validation_status: str
    validated_by: Optional[str] = None
    validated_at: Optional[datetime] = None
    rejection_reason: Optional[str] = None
    changed: bool = True


class RejectDocumentRequest(BaseModel):
    """Motif de rejet (obligatoire, 422 si absent ou vide)."""

    motif: str = Field(min_length=1, max_length=1000)


class VerificationResultResponse(BaseModel):
    """Résultat d'une vérification de complétude des metadata."""

    document_id: str
    verifie: bool
    statut: str
    statut_verification: Optional[str] = None
    category_id: Optional[str] = None
    category_nom: Optional[str] = None
    champs_obligatoires: list[str] = Field(default_factory=list)
    champs_ok: list[str] = Field(default_factory=list)
    champs_manquants: list[str] = Field(default_factory=list)
    champs_invalides: list[str] = Field(default_factory=list)
    erreurs: list[str] = Field(default_factory=list)
    completeness_percent: float = 100.0
    metadata: dict[str, Any] = Field(default_factory=dict)


class CorrectFieldRequest(BaseModel):
    """Payload de correction d'un champ (0 et false sont des valeurs valides)."""

    field_name: str = Field(min_length=1, max_length=100)
    value: Any = None
    # CAS optimiste optionnel : 409 si la révision a changé entre la
    # lecture du client et l'écriture (correction concurrente).
    expected_metadata_revision: Optional[int] = Field(default=None, ge=0)

    @field_validator("value")
    @classmethod
    def _not_null(cls, v: Any) -> Any:
        if v is None:
            raise ValueError("La valeur ne peut pas être null.")
        return v


class CorrectionResponse(BaseModel):
    """Résultat d'une correction de champ."""

    success: bool
    changed: bool = True
    document_id: str
    field: str
    value: Any = None
    previous_value: Any = None
    message: str = ""
    statut_verification: Optional[str] = None
    verification: Optional[VerificationResultResponse] = None
    metadata_revision: Optional[int] = None


class VerificationStatusResponse(VerificationResultResponse):
    """Statut de vérification courant (sans relancer l'analyse, sauf champs)."""


class HistoryEventResponse(BaseModel):
    """Événement de traçabilité (contrat de lecture, Member 2).

    ``validated`` est réservé à la validation définitive (Member 2) :
    aucun émetteur Member 1 ne le produit.
    """

    event_id: str
    document_id: str
    document_version: Optional[int] = None
    actor_id: Optional[str] = None
    action: str
    field_name: Optional[str] = None
    previous_value: Any = None
    new_value: Any = None
    changes: Optional[dict[str, Any]] = None
    outcome: str = "success"
    provider: Optional[str] = None
    model_id: Optional[str] = None
    analysis_outcome: Optional[str] = None
    confidence: Optional[float] = None
    suggestion_id: Optional[str] = None
    human_decision: Optional[str] = None
    extras: dict[str, Any] = Field(default_factory=dict)
    date_creation: datetime


class PaginatedHistory(BaseModel):
    """Événements de traçabilité paginés (du plus récent au plus ancien)."""

    items: list[HistoryEventResponse]
    total: int
    page: int
    page_size: int


class DocumentUpdate(BaseModel):
    """Payload de mise à jour partielle des métadonnées.

    Le fichier n'est jamais remplacé ici (cf. les versions).
    """

    titre: Optional[str] = Field(default=None, max_length=200)
    description: Optional[str] = Field(default=None, max_length=2000)
    category_id: Optional[str] = Field(default=None, max_length=64)
    metadata: Optional[dict[str, Any]] = None

    @field_validator("titre")
    @classmethod
    def _strip_titre(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v
        v = v.strip()
        if not v:
            raise ValueError("Le titre est requis.")
        return v
