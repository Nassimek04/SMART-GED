"""Tests pour UserService."""

from unittest.mock import MagicMock, patch

import pytest

from app.modules.users.service import UserService
from app.modules.users.model import User, Admin, GedUser, UserRole
from app.modules.users.schema import UserCreate, UserUpdate, UserResponse
from app.modules.users.exceptions import (
    UserNotFoundError,
    UserEmailAlreadyExistsError,
    UserCannotSelfDeactivateError,
    LastAdminProtectionError,
)
from app.modules.comptes.model import Compte
from app.modules.comptes.exceptions import CompteNotFoundError


class TestUserService:
    def setup_method(self):
        self.service = UserService()
        self.mock_db = MagicMock()
        self.service._db = self.mock_db
        self.service._user_dao = MagicMock()
        self.service._compte_dao = MagicMock()
        self.service._compte_service = MagicMock()

    def test_create_admin_success(self):
        """Création admin réussie."""
        user_create = UserCreate(nom="Admin", prenom="Test", email="admin@example.com")
        password = "SecurePassword123!"

        # Mock: pas d'email existant
        self.service.user_dao.find_by_email.return_value = None

        # Mock: user créé
        mock_admin = Admin(
            id="user-123",
            nom="Admin",
            prenom="Test",
            email="admin@example.com",
        )
        self.service.user_dao.create.return_value = mock_admin

        result = self.service.create_admin(user_create, password)

        assert isinstance(result, UserResponse)
        assert result.email == "admin@example.com"
        assert result.role == UserRole.ADMIN
        self.service.user_dao.find_by_email.assert_called_once_with("admin@example.com")
        self.service.user_dao.create.assert_called_once()
        self.service.compte_dao.create.assert_called_once()

    def test_create_admin_duplicate_email(self):
        """Création admin avec email existant."""
        user_create = UserCreate(nom="Admin", prenom="Test", email="admin@example.com")
        password = "SecurePassword123!"

        # Mock: email déjà existant
        self.service.user_dao.find_by_email.return_value = MagicMock()

        with pytest.raises(UserEmailAlreadyExistsError):
            self.service.create_admin(user_create, password)

    def test_get_user_by_id_found(self):
        """Récupération utilisateur par ID."""
        mock_user = Admin(
            id="user-123",
            nom="Admin",
            prenom="Test",
            email="admin@example.com",
        )
        self.service.user_dao.find_by_id.return_value = mock_user

        result = self.service.get_user_by_id("user-123")

        assert isinstance(result, UserResponse)
        assert result.id == "user-123"

    def test_get_user_by_id_not_found(self):
        """Récupération utilisateur introuvable."""
        self.service.user_dao.find_by_id.return_value = None

        with pytest.raises(UserNotFoundError):
            self.service.get_user_by_id("nonexistent")

    def test_deactivate_self_raises(self):
        """Auto-désactivation interdite."""
        self.service.user_dao.find_by_id.return_value = Admin(
            id="user-123", nom="A", prenom="B", email="a@b.com"
        )
        self.service.compte_service.deactivate_compte.return_value = MagicMock()

        with pytest.raises(UserCannotSelfDeactivateError):
            self.service.deactivate_user("user-123", "user-123")

    def test_deactivate_last_admin_raises(self):
        """Désactivation dernier admin interdite."""
        admin = Admin(id="user-123", nom="A", prenom="B", email="a@b.com")
        self.service.user_dao.find_by_id.return_value = admin

        with patch.object(self.service, "_count_active_admins", return_value=1):
            with pytest.raises(LastAdminProtectionError):
                self.service.deactivate_user("user-123", "other-user")

    def test_deactivate_other_admin_ok(self):
        """Désactivation autre admin OK si plusieurs admins."""
        admin = Admin(id="user-123", nom="A", prenom="B", email="a@b.com")
        self.service.user_dao.find_by_id.return_value = admin
        self.service.compte_service.deactivate_compte.return_value = MagicMock()

        with patch.object(self.service, "_count_active_admins", return_value=2):
            self.service.deactivate_user("user-123", "other-user")

        self.service.compte_service.deactivate_compte.assert_called_once_with("user-123")


if __name__ == "__main__":
    pytest.main([__file__, "-v"])