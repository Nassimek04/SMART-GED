"""Router pour la gestion des utilisateurs (admin only)."""

from fastapi import APIRouter, Depends, HTTPException, status
from typing import Annotated
from pydantic import BaseModel, Field, SecretStr

from app.modules.auth.dependencies import get_current_user
from app.modules.users.model import User, UserRole
from app.modules.users.service import UserService, PaginatedUsers
from app.modules.users.schema import UserCreate, UserUpdate, UserResponse
from app.modules.users.exceptions import (
    UserNotFoundError,
    UserEmailAlreadyExistsError,
    UserCannotSelfDeactivateError,
    LastAdminProtectionError,
    UserRoleChangeError,
)
from app.modules.comptes.exceptions import CompteNotFoundError


router = APIRouter(
    prefix="/api/v1/users",
    tags=["Users"],
)


class UserCreateWithPassword(BaseModel):
    """Schema pour création d'utilisateur avec mot de passe dans le body."""
    nom: str = Field(min_length=1, max_length=100)
    prenom: str = Field(min_length=1, max_length=100)
    email: str = Field(pattern=r"^[^@]+@[^@]+\.[^@]+$")
    password: SecretStr = Field(min_length=12, max_length=128)


class ResetPasswordRequest(BaseModel):
    """Schema pour réinitialisation de mot de passe."""
    new_password: SecretStr = Field(min_length=12, max_length=128)


def require_admin(current_user: User = Depends(get_current_user)) -> User:
    """Dépendance pour exiger un rôle administrateur.

    Contrat pour le module permissions du binôme :
    - Remplace par une dépendance `require_permission("users:write")` quand disponible.
    - Pour l'instant, vérifie simplement UserRole.ADMIN.
    """
    if current_user.get_role() != UserRole.ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Accès réservé aux administrateurs.",
        )
    return current_user


def handle_user_error(e: Exception) -> HTTPException:
    """Traduit les exceptions métier en HTTP."""
    if isinstance(e, UserNotFoundError):
        return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    if isinstance(e, UserEmailAlreadyExistsError):
        return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e))
    if isinstance(e, UserCannotSelfDeactivateError):
        return HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(e))
    if isinstance(e, LastAdminProtectionError):
        return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e))
    if isinstance(e, UserRoleChangeError):
        return HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(e))
    if isinstance(e, CompteNotFoundError):
        return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    if isinstance(e, RuntimeError):
        return HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Service temporairement indisponible.")
    return HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Erreur interne.")


@router.post(
    "",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Créer un nouvel administrateur",
)
def create_user(
    user_data: UserCreateWithPassword,
    _: User = Depends(require_admin),
) -> UserResponse:
    """Crée un administrateur avec son compte associé.

    - **password** : doit contenir 12 à 128 caractères (dans le body JSON)
    - L'email est normalisé en minuscules
    - Retourne l'utilisateur créé sans le password_hash
    """
    service = UserService()
    try:
        user_create = UserCreate(
            nom=user_data.nom,
            prenom=user_data.prenom,
            email=user_data.email,
        )
        return service.create_admin(user_create, user_data.password.get_secret_value())
    except Exception as e:
        raise handle_user_error(e)


@router.get(
    "",
    response_model=PaginatedUsers,
    summary="Lister les utilisateurs (paginé)",
)
def list_users(
    page: Annotated[int, Field(ge=1, description="Numéro de page")] = 1,
    page_size: Annotated[int, Field(ge=1, le=100, description="Taille de page")] = 20,
    _: User = Depends(require_admin),
) -> PaginatedUsers:
    """Liste paginée des utilisateurs.

    - **page** : numéro de page (>= 1)
    - **page_size** : éléments par page (1-100)
    - Tri stable par date_creation décroissante
    """
    service = UserService()
    try:
        return service.list_users(page=page, page_size=page_size)
    except Exception as e:
        raise handle_user_error(e)


@router.get(
    "/{user_id}",
    response_model=UserResponse,
    summary="Récupérer un utilisateur par ID",
)
def get_user(
    user_id: str,
    _: User = Depends(require_admin),
) -> UserResponse:
    """Récupère un utilisateur par son identifiant.

    Ne retourne jamais le password_hash.
    """
    service = UserService()
    try:
        return service.get_user_by_id(user_id)
    except Exception as e:
        raise handle_user_error(e)


@router.patch(
    "/{user_id}",
    response_model=UserResponse,
    summary="Mettre à jour un utilisateur",
)
def update_user(
    user_id: str,
    user_update: UserUpdate,
    _: User = Depends(require_admin),
) -> UserResponse:
    """Met à jour les informations d'un utilisateur.

    Champs modifiables : nom, prénom, email.
    - L'email est normalisé et doit rester unique.
    - Le rôle, l'ID et le password_hash ne sont pas modifiables ici.
    """
    service = UserService()
    try:
        return service.update_user(user_id, user_update)
    except Exception as e:
        raise handle_user_error(e)


@router.patch(
    "/{user_id}/activate",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Activer un utilisateur",
)
def activate_user(
    user_id: str,
    _: User = Depends(require_admin),
) -> None:
    """Active un utilisateur (met compte.actif = True)."""
    service = UserService()
    try:
        service.activate_user(user_id)
    except Exception as e:
        raise handle_user_error(e)


@router.patch(
    "/{user_id}/deactivate",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Désactiver un utilisateur",
)
def deactivate_user(
    user_id: str,
    current_user: User = Depends(require_admin),
) -> None:
    """Désactive un utilisateur (met compte.actif = False).

    Protections :
    - Auto-désactivation interdite.
    - Dernier administrateur actif protégé.
    """
    service = UserService()
    try:
        service.deactivate_user(user_id, current_user.id)
    except Exception as e:
        raise handle_user_error(e)


@router.post(
    "/{user_id}/reset-password",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Réinitialiser le mot de passe",
)
def reset_password(
    user_id: str,
    reset_data: ResetPasswordRequest,
    _: User = Depends(require_admin),
) -> None:
    """Réinitialise le mot de passe d'un utilisateur.

    - Le nouveau mot de passe doit contenir 12 à 128 caractères (dans le body JSON).
    - Les JWT déjà émis sont révoqués immédiatement via token_version.
    """
    service = UserService()
    try:
        service.reset_password(user_id, reset_data.new_password.get_secret_value())
    except Exception as e:
        raise handle_user_error(e)