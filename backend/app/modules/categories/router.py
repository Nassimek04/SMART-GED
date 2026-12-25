"""Routes pour la gestion des catégories."""

from typing import Annotated, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import Field
from pymongo.errors import DuplicateKeyError

from app.modules.categories.exceptions import (
    CategoryAlreadyExistsError,
    CategoryNotFoundError,
)
from app.modules.categories.schema import (
    CategoryCreate,
    CategoryResponse,
    CategoryUpdate,
    PaginatedCategories,
)
from app.modules.categories.service import CategoryService
from app.modules.documents.exceptions import DocumentValidationConflictError
from app.modules.permissions.dependencies import require_permission
from app.modules.permissions.service import has_permission
from app.modules.users.model import User


router = APIRouter(
    prefix="/api/v1/categories",
    tags=["Categories"],
)


def handle_category_error(e: Exception) -> HTTPException:
    """Traduit les exceptions métier en HTTP (sans fuite de détails)."""
    if isinstance(e, CategoryNotFoundError):
        return HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(e)
        )
    if isinstance(e, (CategoryAlreadyExistsError, DuplicateKeyError, DocumentValidationConflictError)):
        return HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(e)
        )
    if isinstance(e, RuntimeError):
        return HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Service temporairement indisponible.",
        )
    return HTTPException(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        detail="Erreur interne.",
    )


@router.post(
    "",
    response_model=CategoryResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Créer une catégorie",
)
def create_category(
    category_data: CategoryCreate,
    current_user: User = Depends(require_permission("categories:write")),
) -> CategoryResponse:
    """Crée une catégorie (unicité du nom insensible casse/espaces).

    - **champs** : métadonnées dynamiques (nom technique normalisé)
    - **couleur** : hexadécimal #rgb ou #rrggbb
    """
    service = CategoryService()
    try:
        return service.create_category(
            category_data, created_by=current_user.id
        )
    except Exception as e:
        raise handle_category_error(e)


@router.get(
    "",
    response_model=PaginatedCategories,
    summary="Lister les catégories (paginé)",
)
def list_categories(
    page: Annotated[int, Field(ge=1, description="Numéro de page")] = 1,
    page_size: Annotated[
        int, Field(ge=1, le=100, description="Taille de page")
    ] = 20,
    search: Annotated[
        Optional[str],
        Field(max_length=100, description="Recherche par nom"),
    ] = None,
    include_inactive: bool = False,
    current_user: User = Depends(require_permission("categories:read")),
) -> PaginatedCategories:
    """Liste paginée des catégories.

    - **search** : filtre insensible à la casse sur le nom
    - **include_inactive** : réservé aux rôles avec categories:write
      (ignoré silencieusement sinon)
    - Tri stable par nom_normalise puis _id ; actives par défaut
    """
    allow_inactive = include_inactive and has_permission(
        current_user, "categories:write"
    )
    service = CategoryService()
    try:
        return service.list_categories(
            page=page,
            page_size=page_size,
            search=search,
            include_inactive=allow_inactive,
        )
    except Exception as e:
        raise handle_category_error(e)


@router.get(
    "/{category_id}",
    response_model=CategoryResponse,
    summary="Récupérer une catégorie par ID",
)
def get_category(
    category_id: str,
    current_user: User = Depends(require_permission("categories:read")),
) -> CategoryResponse:
    """Récupère une catégorie.

    Une catégorie inactive n'est visible que par un rôle disposant de
    ``categories:write`` (404 sinon).
    """
    allow_inactive = has_permission(current_user, "categories:write")
    service = CategoryService()
    try:
        return service.get_category(
            category_id, include_inactive=allow_inactive
        )
    except Exception as e:
        raise handle_category_error(e)


@router.patch(
    "/{category_id}",
    response_model=CategoryResponse,
    summary="Mettre à jour une catégorie",
)
def update_category(
    category_id: str,
    category_update: CategoryUpdate,
    current_user: User = Depends(require_permission("categories:write")),
) -> CategoryResponse:
    """Met à jour les champs fournis (partiel).

    - Champs modifiables : nom, description, couleur, icone, champs, actif
    - Le nom reste unique (insensible casse/espaces)
    """
    service = CategoryService()
    try:
        return service.update_category(
            category_id, category_update, updated_by=current_user.id
        )
    except Exception as e:
        raise handle_category_error(e)


@router.delete(
    "/{category_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Désactiver une catégorie (suppression douce)",
)
def delete_category(
    category_id: str,
    _: User = Depends(require_permission("categories:write")),
) -> None:
    """Suppression douce : actif=False, le document reste en base."""
    service = CategoryService()
    try:
        service.soft_delete_category(category_id)
    except Exception as e:
        raise handle_category_error(e)
