"""Exceptions pour le module users."""


class UserError(Exception):
    """Erreur de base pour le module users."""
    pass


class UserNotFoundError(UserError):
    """Utilisateur introuvable."""
    pass


class UserEmailAlreadyExistsError(UserError):
    """Email déjà utilisé."""
    pass


class UserCannotSelfDeactivateError(UserError):
    """Un administrateur ne peut pas se désactiver lui-même."""
    pass


class LastAdminProtectionError(UserError):
    """Impossible de désactiver le dernier administrateur actif."""
    pass


class UserRoleChangeError(UserError):
    """Changement de rôle non autorisé."""
    pass