"""Routes permissions — GET /api/v1/permissions/me."""

from fastapi import APIRouter, Depends

from app.modules.auth.dependencies import get_current_user
from app.modules.permissions.schema import PermissionsResponse
from app.modules.permissions.service import get_permissions_for_role
from app.modules.users.model import User

router = APIRouter(prefix="/api/v1/permissions", tags=["permissions"])


@router.get(
    "/me",
    response_model=PermissionsResponse,
    summary="Permissions de l'utilisateur connecté",
)
def get_my_permissions(
    current_user: User = Depends(get_current_user),
) -> PermissionsResponse:
    """Retourne le rôle et les permissions de l'utilisateur connecté.

    Accessible à tout utilisateur authentifié (le compte doit être actif,
    vérifié par ``get_current_user``).
    """
    permissions = get_permissions_for_role(current_user.role)
    return PermissionsResponse(
        role=current_user.role.value,
        permissions=[p.value for p in permissions],
    )
