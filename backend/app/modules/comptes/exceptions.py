"""Exceptions pour le module comptes."""


class CompteError(Exception):
    """Erreur de base pour le module comptes."""
    pass


class CompteNotFoundError(CompteError):
    """Compte introuvable."""
    pass


class CompteAlreadyActiveError(CompteError):
    """Le compte est déjà actif."""
    pass


class CompteAlreadyInactiveError(CompteError):
    """Le compte est déjà inactif."""
    pass


class ComptePasswordMismatchError(CompteError):
    """Le mot de passe ne correspond pas."""
    pass