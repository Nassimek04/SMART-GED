"""Schemas Pydantic pour les documents (validation → 422)."""

from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, Field, field_validator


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
    current_version: int
    date_creation: datetime
    date_modification: datetime
    created_by: Optional[str] = None
    updated_by: Optional[str] = None
    deleted_at: Optional[datetime] = None
    deleted_by: Optional[str] = None
    current_file: Optional[DocumentVersionResponse] = None


class PaginatedDocuments(BaseModel):
    """Résultat paginé des documents."""

    items: list[DocumentResponse]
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
