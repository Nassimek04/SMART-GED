"""Dépendances FastAPI d'autorisation (RBAC)."""

from typing import Union

from fastapi import Depends, HTTPException, status

from app.modules.auth.dependencies import get_current_user
from app.modules.permissions.model import Permission
from app.modules.permissions.service import has_permission
from app.modules.users.model import User


def require_permission(permission: Union[str, Permission]):
    """Dépendance FastAPI exigeant une permission donnée.

    - 401 si l'utilisateur n'est pas authentifié (délégué à
      ``get_current_user``).
    - 403 avec message explicite en français sinon.
    """

    def dependency(current_user: User = Depends(get_current_user)) -> User:
        if not has_permission(current_user, permission):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=(
                    f"Accès refusé : permission '{permission}' requise."
                ),
            )
        return current_user

    return dependency
