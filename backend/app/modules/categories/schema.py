"""Schemas Pydantic pour les catégories (validation → 422)."""

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field, field_validator, model_validator

from app.modules.categories.model import (
    CategoryFieldType,
    normalize_field_name,
)


class CategoryFieldInput(BaseModel):
    """Champ dynamique fourni par le client (création / mise à jour)."""

    nom: str = Field(
        min_length=1, max_length=100, description="Nom technique du champ"
    )
    libelle: str = Field(
        min_length=1, max_length=200, description="Libellé affiché"
    )
    type: CategoryFieldType = Field(description="Type de la valeur")
    requis: bool = Field(default=False, description="Champ obligatoire ?")
    options: list[str] = Field(
        default_factory=list,
        max_length=100,
        description="Options (type liste uniquement)",
    )

    @field_validator("nom")
    @classmethod
    def _normalize_nom(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Le nom technique du champ est requis.")
        normalized = normalize_field_name(v)
        if not normalized:
            raise ValueError(
                "Nom technique invalide : lettres et chiffres attendus."
            )
        if not normalized[0].isalpha():
            raise ValueError(
                "Le nom technique doit commencer par une lettre."
            )
        if len(normalized) > 50:
            raise ValueError(
                "Le nom technique doit faire 50 caractères maximum."
            )
        return normalized

    @field_validator("libelle")
    @classmethod
    def _strip_libelle(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Le libellé du champ est requis.")
        return v

    @field_validator("options")
    @classmethod
    def _clean_options(cls, v: list[str]) -> list[str]:
        return [o.strip() for o in v if o and o.strip()]

    @model_validator(mode="after")
    def _check_options(self) -> "CategoryFieldInput":
        if self.type == CategoryFieldType.LISTE:
            if not self.options:
                raise ValueError(
                    "Les options sont requises pour un champ de type liste."
                )
            lowered = [o.lower() for o in self.options]
            if len(lowered) != len(set(lowered)):
                raise ValueError("Les options ne doivent pas être en doublon.")
        elif self.options:
            raise ValueError(
                "Les options ne sont autorisées que pour le type liste."
            )
        return self


def _check_duplicate_fields(champs: list[CategoryFieldInput]) -> None:
    """Rejette les noms techniques en doublon (après normalisation)."""
    seen: set[str] = set()
    for champ in champs:
        if champ.nom in seen:
            raise ValueError(
                f"Nom technique '{champ.nom}' présent deux fois dans les champs."
            )
        seen.add(champ.nom)


class CategoryCreate(BaseModel):
    """Payload de création d'une catégorie."""

    nom: str = Field(min_length=1, max_length=100)
    description: Optional[str] = Field(default=None, max_length=1000)
    couleur: Optional[str] = Field(
        default=None,
        pattern=r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$",
        description="Couleur hexadécimale (#rgb ou #rrggbb)",
    )
    icone: Optional[str] = Field(default=None, max_length=50)
    champs: list[CategoryFieldInput] = Field(
        default_factory=list, max_length=50
    )

    @field_validator("nom")
    @classmethod
    def _strip_nom(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Le nom de la catégorie est requis.")
        return v

    @field_validator("champs")
    @classmethod
    def _check_champs(
        cls, v: list[CategoryFieldInput]
    ) -> list[CategoryFieldInput]:
        _check_duplicate_fields(v)
        return v


class CategoryUpdate(BaseModel):
    """Payload de mise à jour partielle (seuls les champs fournis)."""

    nom: Optional[str] = Field(default=None, max_length=100)
    description: Optional[str] = Field(default=None, max_length=1000)
    couleur: Optional[str] = Field(
        default=None,
        pattern=r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$",
    )
    icone: Optional[str] = Field(default=None, max_length=50)
    champs: Optional[list[CategoryFieldInput]] = Field(
        default=None, max_length=50
    )
    actif: Optional[bool] = None

    @field_validator("nom")
    @classmethod
    def _strip_nom(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v
        v = v.strip()
        if not v:
            raise ValueError("Le nom de la catégorie est requis.")
        return v

    @field_validator("champs")
    @classmethod
    def _check_champs(
        cls, v: Optional[list[CategoryFieldInput]]
    ) -> Optional[list[CategoryFieldInput]]:
        if v is None:
            return v
        _check_duplicate_fields(v)
        return v


class CategoryFieldResponse(BaseModel):
    """Champ dynamique retourné par l'API."""

    nom: str
    libelle: str
    type: str
    requis: bool
    options: list[str] = []


class CategoryResponse(BaseModel):
    """Catégorie retournée par l'API (sans nom_normalise)."""

    id: str
    nom: str
    description: Optional[str] = None
    couleur: Optional[str] = None
    icone: Optional[str] = None
    champs: list[CategoryFieldResponse] = []
    actif: bool
    revision: int = 0
    pending_revision: Optional[int] = None
    date_creation: datetime
    date_modification: datetime
    created_by: Optional[str] = None
    updated_by: Optional[str] = None


class PaginatedCategories(BaseModel):
    """Résultat paginé des catégories."""

    items: list[CategoryResponse]
    total: int
    page: int
    page_size: int
