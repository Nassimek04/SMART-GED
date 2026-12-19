"""Tests pour CompteService."""

from unittest.mock import MagicMock, patch

import pytest

from app.modules.comptes.service import CompteService
from app.modules.comptes.model import Compte
from app.modules.comptes.exceptions import (
    CompteNotFoundError,
    CompteAlreadyActiveError,
    CompteAlreadyInactiveError,
)


class TestCompteService:
    def setup_method(self):
        self.service = CompteService()
        self.mock_db = MagicMock()
        self.service._db = self.mock_db
        self.service._compte_dao = MagicMock()

    def test_create_compte_success(self):
        """Création compte réussie."""
        user_id = "user-123"
        password_hash = "hashed_password"

        mock_compte = Compte(
            id="compte-123",
            user_id=user_id,
            password_hash=password_hash,
            actif=True,
        )
        self.service.compte_dao.create.return_value = mock_compte

        result = self.service.create_compte(user_id, password_hash)

        assert isinstance(result, Compte)
        assert result.user_id == user_id
        assert result.password_hash == password_hash
        assert result.actif is True
        self.service.compte_dao.create.assert_called_once()

    def test_get_compte_by_user_id_found(self):
        """Récupération compte existant."""
        user_id = "user-123"
        mock_compte = Compte(
            id="compte-123",
            user_id=user_id,
            password_hash="hashed",
            actif=True,
        )
        self.service.compte_dao.find_by_user_id.return_value = mock_compte

        result = self.service.get_compte_by_user_id(user_id)

        assert result == mock_compte

    def test_get_compte_by_user_id_not_found(self):
        """Récupération compte inexistant."""
        self.service.compte_dao.find_by_user_id.return_value = None

        result = self.service.get_compte_by_user_id("nonexistent")

        assert result is None

    def test_activate_compte_success(self):
        """Activation compte réussi."""
        user_id = "user-123"
        mock_compte = Compte(
            id="compte-123",
            user_id=user_id,
            password_hash="hashed",
            actif=False,
        )
        self.service.compte_dao.find_by_user_id.return_value = mock_compte
        self.service.compte_dao.update.return_value = mock_compte

        result = self.service.activate_compte(user_id)

        assert result.actif is True
        self.service.compte_dao.update.assert_called_once()

    def test_activate_compte_already_active(self):
        """Activation compte déjà actif."""
        user_id = "user-123"
        mock_compte = Compte(
            id="compte-123",
            user_id=user_id,
            password_hash="hashed",
            actif=True,
        )
        self.service.compte_dao.find_by_user_id.return_value = mock_compte

        with pytest.raises(CompteAlreadyActiveError):
            self.service.activate_compte(user_id)

    def test_activate_compte_not_found(self):
        """Activation compte inexistant."""
        self.service.compte_dao.find_by_user_id.return_value = None

        with pytest.raises(CompteNotFoundError):
            self.service.activate_compte("nonexistent")

    def test_deactivate_compte_success(self):
        """Désactivation compte réussi."""
        user_id = "user-123"
        mock_compte = Compte(
            id="compte-123",
            user_id=user_id,
            password_hash="hashed",
            actif=True,
        )
        self.service.compte_dao.find_by_user_id.return_value = mock_compte
        self.service.compte_dao.update.return_value = mock_compte

        result = self.service.deactivate_compte(user_id)

        assert result.actif is False
        self.service.compte_dao.update.assert_called_once()

    def test_deactivate_compte_already_inactive(self):
        """Désactivation compte déjà inactif."""
        user_id = "user-123"
        mock_compte = Compte(
            id="compte-123",
            user_id=user_id,
            password_hash="hashed",
            actif=False,
        )
        self.service.compte_dao.find_by_user_id.return_value = mock_compte

        with pytest.raises(CompteAlreadyInactiveError):
            self.service.deactivate_compte(user_id)

    def test_deactivate_compte_not_found(self):
        """Désactivation compte inexistant."""
        self.service.compte_dao.find_by_user_id.return_value = None

        with pytest.raises(CompteNotFoundError):
            self.service.deactivate_compte("nonexistent")

    def test_update_password_hash_success(self):
        """Mise à jour hash mot de passe avec token_version."""
        user_id = "user-123"
        new_hash = "new_hashed_password"
        mock_compte = Compte(
            id="compte-123",
            user_id=user_id,
            password_hash=new_hash,
            actif=True,
            token_version=1,
        )
        self.service.compte_dao.update_password_and_version.return_value = mock_compte

        result = self.service.update_password_hash(user_id, new_hash)

        assert result.password_hash == new_hash
        assert result.token_version == 1
        self.service.compte_dao.update_password_and_version.assert_called_once_with(user_id, new_hash)

    def test_update_password_hash_not_found(self):
        """Mise à jour hash pour compte inexistant."""
        self.service.compte_dao.update_password_and_version.return_value = None

        with pytest.raises(CompteNotFoundError):
            self.service.update_password_hash("nonexistent", "hash")


if __name__ == "__main__":
    pytest.main([__file__, "-v"])