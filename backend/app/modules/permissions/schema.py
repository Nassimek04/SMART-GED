"""Schemas Pydantic pour les permissions."""

from typing import List

from pydantic import BaseModel, Field


class PermissionsResponse(BaseModel):
    """Réponse de GET /api/v1/permissions/me."""

    role: str = Field(..., description="Rôle de l'utilisateur")
    permissions: List[str] = Field(
        default_factory=list, description="Permissions triées"
    )
