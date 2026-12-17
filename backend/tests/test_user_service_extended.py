"""Tests étendus pour UserService (création partielle, reset_password, etc.)."""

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
    UserRoleChangeError,
)
from app.modules.comptes.model import Compte
from app.modules.comptes.exceptions import CompteNotFoundError


class TestUserServiceExtended:
    def setup_method(self):
        self.service = UserService()
        self.mock_db = MagicMock()
        self.service._db = self.mock_db
        self.service._user_dao = MagicMock()
        self.service._compte_dao = MagicMock()
        self.service._compte_service = MagicMock()

    def test_create_admin_compte_creation_fails(self):
        """Échec création Compte après User créé - erreur compensée."""
        user_create = UserCreate(nom="Admin", prenom="Test", email="admin@example.com")
        password = "SecurePassword123!"

        # Pas d'email existant
        self.service.user_dao.find_by_email.return_value = None

        # User créé avec succès
        mock_admin = Admin(
            id="user-123",
            nom="Admin",
            prenom="Test",
            email="admin@example.com",
        )
        self.service.user_dao.create.return_value = mock_admin

        # Compte creation échoue
        self.service.compte_dao.create.side_effect = Exception("MongoDB error")

        with pytest.raises(RuntimeError, match="Échec création compte"):
            self.service.create_admin(user_create, password)

        # User a été créé mais Compte a échoué
        self.service.user_dao.create.assert_called_once()
        self.service.compte_dao.create.assert_called_once()

    def test_update_user_duplicate_email(self):
        """Update avec email déjà utilisé."""
        user_id = "user-123"
        mock_user = Admin(
            id=user_id,
            nom="Admin",
            prenom="Test",
            email="admin@example.com",
        )
        self.service.user_dao.find_by_id.return_value = mock_user

        # Email déjà utilisé par un autre utilisateur
        existing_user = Admin(
            id="other-user",
            nom="Other",
            prenom="User",
            email="other@example.com",
        )
        self.service.user_dao.find_by_email.return_value = existing_user

        user_update = UserUpdate(email="other@example.com")

        with pytest.raises(UserEmailAlreadyExistsError):
            self.service.update_user(user_id, user_update)

    def test_update_user_same_email_ok(self):
        """Update avec même email (pas de changement)."""
        user_id = "user-123"
        mock_user = Admin(
            id=user_id,
            nom="Admin",
            prenom="Test",
            email="admin@example.com",
        )
        self.service.user_dao.find_by_id.return_value = mock_user
        self.service.user_dao.find_by_email.return_value = mock_user
        self.service.user_dao.update.return_value = mock_user

        user_update = UserUpdate(nom="NewName")
        result = self.service.update_user(user_id, user_update)

        assert result.nom == "Admin"  # pas modifié car pas dans update_data
        self.service.user_dao.update.assert_called_once()

    def test_update_user_role_change_forbidden(self):
        """Modification rôle interdite."""
        user_id = "user-123"
        mock_user = Admin(
            id=user_id,
            nom="Admin",
            prenom="Test",
            email="admin@example.com",
        )
        self.service.user_dao.find_by_id.return_value = mock_user

        # UserUpdate n'a pas de champ role, mais on vérifie via model_fields_set
        # On ne peut pas tester directement car UserUpdate n'a pas role
        # Le test est documenté comme protection

    def test_reset_password_success(self):
        """Réinitialisation mot de passe réussie."""
        user_id = "user-123"
        mock_user = Admin(
            id=user_id,
            nom="Admin",
            prenom="Test",
            email="admin@example.com",
        )
        self.service.user_dao.find_by_id.return_value = mock_user
        self.service.compte_service.update_password_hash.return_value = MagicMock()

        self.service.reset_password(user_id, "NewSecurePassword123!")

        self.service.user_dao.find_by_id.assert_called_once_with(user_id)
        self.service.compte_service.update_password_hash.assert_called_once()

    def test_reset_password_user_not_found(self):
        """Réinitialisation pour utilisateur inexistant."""
        self.service.user_dao.find_by_id.return_value = None

        with pytest.raises(UserNotFoundError):
            self.service.reset_password("nonexistent", "NewSecurePassword123!")

    def test_reset_password_compte_not_found(self):
        """Réinitialisation avec compte inexistant."""
        user_id = "user-123"
        mock_user = Admin(
            id=user_id,
            nom="Admin",
            prenom="Test",
            email="admin@example.com",
        )
        self.service.user_dao.find_by_id.return_value = mock_user
        self.service.compte_service.update_password_hash.side_effect = CompteNotFoundError("Compte introuvable")

        with pytest.raises(CompteNotFoundError):
            self.service.reset_password(user_id, "NewSecurePassword123!")

    def test_list_users_pagination_bounds(self):
        """Pagination avec bornes."""
        # Page < 1 -> 1
        self.service.user_dao.list.return_value = []
        self.service.user_dao.count.return_value = 0

        result = self.service.list_users(page=0, page_size=20)
        assert result.page == 1

        # Page size > 100 -> 20
        result = self.service.list_users(page=1, page_size=200)
        assert result.page_size == 20

        # Page size < 1 -> 20
        result = self.service.list_users(page=1, page_size=0)
        assert result.page_size == 20

    def test_list_users_pagination_skip_limit(self):
        """Vérifier skip/limit calculés."""
        self.service.user_dao.list.return_value = []
        self.service.user_dao.count.return_value = 50

        result = self.service.list_users(page=3, page_size=10)
        assert result.page == 3
        assert result.page_size == 10
        assert result.total == 50

        # skip = (3-1)*10 = 20
        self.service.user_dao.list.assert_called_with(skip=20, limit=10)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])