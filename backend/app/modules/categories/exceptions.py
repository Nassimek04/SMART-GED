"""Exceptions métier du module categories."""


class CategoryError(Exception):
    """Base des exceptions métier du module categories."""


class CategoryNotFoundError(CategoryError):
    """Catégorie introuvable (404)."""


class CategoryAlreadyExistsError(CategoryError):
    """Nom de catégorie déjà utilisé (409)."""
