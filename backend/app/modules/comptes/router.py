"""Router pour la gestion des comptes (admin only)."""

from fastapi import APIRouter, Depends, HTTPException, status
from typing import Annotated
from pydantic import BaseModel, Field, SecretStr

from app.modules.auth.dependencies import get_current_user
from app.modules.users.model import User, UserRole
from app.modules.comptes.service import CompteService
from app.modules.comptes.model import Compte
from app.modules.comptes.schema import CompteResponse
from app.modules.comptes.exceptions import (
    CompteNotFoundError,
    CompteAlreadyActiveError,
    CompteAlreadyInactiveError,
)


router = APIRouter(
    prefix="/api/v1/comptes",
    tags=["Comptes"],
)


class ResetPasswordHashRequest(BaseModel):
    """Schema pour réinitialisation du hash de mot de passe."""
    new_password_hash: SecretStr


def require_admin(current_user: User = Depends(get_current_user)) -> User:
    """Dépendance pour exiger un rôle administrateur."""
    if current_user.get_role() != UserRole.ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Accès réservé aux administrateurs.",
        )
    return current_user


def handle_compte_error(e: Exception) -> HTTPException:
    """Traduit les exceptions métier en HTTP."""
    if isinstance(e, CompteNotFoundError):
        return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    if isinstance(e, CompteAlreadyActiveError):
        return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e))
    if isinstance(e, CompteAlreadyInactiveError):
        return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e))
    return HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Erreur interne.")


@router.get(
    "/{user_id}",
    response_model=CompteResponse,
    summary="Récupérer un compte par user_id",
)
def get_compte(
    user_id: str,
    _: User = Depends(require_admin),
) -> CompteResponse:
    """Récupère les informations d'un compte (sans password_hash)."""
    service = CompteService()
    try:
        compte = service.get_compte_by_user_id(user_id)
        if not compte:
            raise CompteNotFoundError(f"Compte pour user {user_id} introuvable.")
        return CompteResponse(
            id=compte.id,
            user_id=compte.user_id,
            actif=compte.actif,
            date_creation=compte.date_creation,
            derniere_connexion=compte.derniere_connexion,
        )
    except Exception as e:
        raise handle_compte_error(e)


@router.patch(
    "/{user_id}/activate",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Activer un compte",
)
def activate_compte(
    user_id: str,
    _: User = Depends(require_admin),
) -> None:
    """Active un compte (met actif = True)."""
    service = CompteService()
    try:
        service.activate_compte(user_id)
    except Exception as e:
        raise handle_compte_error(e)


@router.patch(
    "/{user_id}/deactivate",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Désactiver un compte",
)
def deactivate_compte(
    user_id: str,
    _: User = Depends(require_admin),
) -> None:
    """Désactive un compte (met actif = False)."""
    service = CompteService()
    try:
        service.deactivate_compte(user_id)
    except Exception as e:
        raise handle_compte_error(e)


@router.post(
    "/{user_id}/reset-password",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Réinitialiser le hash du mot de passe",
)
def reset_compte_password(
    user_id: str,
    reset_data: ResetPasswordHashRequest,
    _: User = Depends(require_admin),
) -> None:
    """Met à jour le hash du mot de passe (utilisé par users/reset-password).

    Incrémente atomiquement token_version pour révoquer les anciens JWT.
    """
    service = CompteService()
    try:
        service.update_password_hash(user_id, reset_data.new_password_hash.get_secret_value())
    except Exception as e:
        raise handle_compte_error(e)