"""Service pour la gestion des comptes."""

from typing import Optional

from app.core.database import get_database
from app.modules.comptes.dao import CompteDAO
from app.modules.comptes.model import Compte
from app.modules.comptes.exceptions import (
    CompteNotFoundError,
    CompteAlreadyActiveError,
    CompteAlreadyInactiveError,
)


class CompteService:
    """Service pour les opérations métier sur les comptes."""

    def __init__(self):
        self._db = None
        self._compte_dao = None

    @property
    def db(self):
        if self._db is None:
            self._db = get_database()
        return self._db

    @property
    def compte_dao(self) -> CompteDAO:
        if self._compte_dao is None:
            self._compte_dao = CompteDAO(self.db)
        return self._compte_dao

    def create_compte(self, user_id: str, password_hash: str, actif: bool = True) -> Compte:
        """Crée un compte pour un utilisateur."""
        compte = Compte(
            user_id=user_id,
            password_hash=password_hash,
            actif=actif,
        )
        return self.compte_dao.create(compte)

    def get_compte_by_user_id(self, user_id: str) -> Optional[Compte]:
        """Récupère un compte par user_id."""
        return self.compte_dao.find_by_user_id(user_id)

    def activate_compte(self, user_id: str) -> Compte:
        """Active un compte."""
        compte = self.compte_dao.find_by_user_id(user_id)
        if not compte:
            raise CompteNotFoundError(f"Compte pour user {user_id} introuvable.")
        if compte.actif:
            raise CompteAlreadyActiveError("Le compte est déjà actif.")
        compte.actif = True
        return self.compte_dao.update(compte)

    def deactivate_compte(self, user_id: str) -> Compte:
        """Désactive un compte."""
        compte = self.compte_dao.find_by_user_id(user_id)
        if not compte:
            raise CompteNotFoundError(f"Compte pour user {user_id} introuvable.")
        if not compte.actif:
            raise CompteAlreadyInactiveError("Le compte est déjà inactif.")
        compte.actif = False
        return self.compte_dao.update(compte)

    def update_password_hash(self, user_id: str, new_password_hash: str) -> Compte:
        """Met à jour le hash du mot de passe et incrémente token_version atomiquement.

        Returns:
            Compte mis à jour avec le nouveau token_version.

        Raises:
            CompteNotFoundError: Si le compte n'existe pas.
        """
        updated_compte = self.compte_dao.update_password_and_version(user_id, new_password_hash)
        if updated_compte is None:
            raise CompteNotFoundError(f"Compte pour user {user_id} introuvable.")
        return updated_compte