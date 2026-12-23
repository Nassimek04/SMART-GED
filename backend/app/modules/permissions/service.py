"""Service permissions : matrice rôles → permissions (statique, sans DB)."""

from typing import List, Union

from app.modules.permissions.model import Permission
from app.modules.users.model import User, UserRole


# Matrice des permissions par rôle (statique, pas de collection MongoDB).
_ROLE_PERMISSIONS: dict[UserRole, frozenset[Permission]] = {
    UserRole.ADMIN: frozenset(Permission),
    UserRole.GED_USER: frozenset(
        {
            Permission.CATEGORIES_READ,
            Permission.DOCUMENTS_READ,
            Permission.DOCUMENTS_WRITE,
            Permission.DOCUMENTS_DELETE,
            # Validation définitive : GED_USER ne valide que SES
            # documents (la portée propriétaire est appliquée par le
            # service, jamais par la matrice) ; ADMIN valide tout.
            Permission.DOCUMENTS_VALIDATE,
        }
    ),
}


def get_permissions_for_role(role: UserRole) -> List[Permission]:
    """Retourne les permissions du rôle, triées alphabétiquement."""
    perms = _ROLE_PERMISSIONS.get(role, frozenset())
    return sorted(perms, key=lambda p: p.value)


def has_permission(
    user: Union[User, object], permission: Union[str, Permission]
) -> bool:
    """Vérifie si l'utilisateur possède la permission demandée.

    - ``permission`` peut être une ``Permission`` ou sa valeur (str).
    - Un utilisateur sans rôle (objet sans attribut ``role``) est refusé.
    """
    if isinstance(permission, str):
        try:
            permission = Permission(permission)
        except ValueError:
            # Permission inconnue (ex: "documents:read") → refusée.
            return False

    role = getattr(user, "role", None)
    if role is None:
        return False
    return permission in _ROLE_PERMISSIONS.get(role, frozenset())
