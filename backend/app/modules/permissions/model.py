"""Modèle des permissions (enum Python)."""

from enum import Enum


class Permission(str, Enum):
    """Enum des permissions applicatives.

    Chaque permission suit le format ``ressource:action``.
    """

    USERS_READ = "users:read"
    USERS_WRITE = "users:write"
    COMPTES_READ = "comptes:read"
    COMPTES_WRITE = "comptes:write"
    CATEGORIES_READ = "categories:read"
    CATEGORIES_WRITE = "categories:write"
    DOCUMENTS_READ = "documents:read"
    DOCUMENTS_WRITE = "documents:write"
    DOCUMENTS_DELETE = "documents:delete"
    DOCUMENTS_VALIDATE = "documents:validate"
