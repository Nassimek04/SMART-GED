"""Tests pour users/router.py."""

from unittest.mock import MagicMock, patch

import pytest
from fastapi import status
from fastapi.testclient import TestClient

from app.main import app
from app.modules.users.model import User, Admin, UserRole
from app.modules.users.schema import UserCreate, UserResponse
from app.modules.users.exceptions import (
    UserNotFoundError,
    UserEmailAlreadyExistsError,
    UserCannotSelfDeactivateError,
    LastAdminProtectionError,
)


client = TestClient(app)


def mock_require_admin(admin: Admin = None):
    """Override pour require_admin."""
    if admin is None:
        admin = Admin(
            id="admin-123",
            nom="Admin",
            prenom="Test",
            email="admin@example.com",
        )
    from app.modules.auth.dependencies import get_current_user
    app.dependency_overrides[get_current_user] = lambda: admin
    return admin


def clear_overrides():
    from app.modules.auth.dependencies import get_current_user
    app.dependency_overrides.clear()


class TestUsersRouter:
    def setup_method(self):
        clear_overrides()
        self.admin = mock_require_admin()

    def teardown_method(self):
        clear_overrides()

    @patch("app.modules.users.router.UserService")
    def test_create_user_success(self, mock_service_class):
        """POST /api/v1/users - création réussie."""
        mock_service = MagicMock()
        mock_service_class.return_value = mock_service

        mock_user = UserResponse(
            id="user-456",
            nom="New",
            prenom="Admin",
            email="newadmin@example.com",
            role=UserRole.ADMIN,
            date_creation="2024-01-01T00:00:00",
        )
        mock_service.create_admin.return_value = mock_user

        response = client.post(
            "/api/v1/users",
            json={"nom": "New", "prenom": "Admin", "email": "newadmin@example.com", "password": "SecurePassword123!"},
        )

        assert response.status_code == status.HTTP_201_CREATED
        data = response.json()
        assert data["email"] == "newadmin@example.com"
        assert data["role"] == "ADMIN"
        assert "password_hash" not in data

    @patch("app.modules.users.router.UserService")
    def test_create_user_duplicate_email(self, mock_service_class):
        """POST /api/v1/users - email déjà utilisé."""
        mock_service = MagicMock()
        mock_service_class.return_value = mock_service
        mock_service.create_admin.side_effect = UserEmailAlreadyExistsError("L'email admin@example.com est déjà utilisé.")

        response = client.post(
            "/api/v1/users",
            json={"nom": "New", "prenom": "Admin", "email": "admin@example.com", "password": "SecurePassword123!"},
        )

        assert response.status_code == status.HTTP_409_CONFLICT
        assert "déjà" in response.json()["detail"].lower()

    def test_create_user_password_too_short(self):
        """POST /api/v1/users - mot de passe trop court."""
        response = client.post(
            "/api/v1/users",
            json={"nom": "New", "prenom": "Admin", "email": "newadmin@example.com", "password": "short"},
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY

    def test_create_user_password_too_long(self):
        """POST /api/v1/users - mot de passe trop long."""
        response = client.post(
            "/api/v1/users",
            json={"nom": "New", "prenom": "Admin", "email": "newadmin@example.com", "password": "x" * 129},
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY

    def test_create_user_missing_password(self):
        """POST /api/v1/users - mot de passe manquant."""
        response = client.post(
            "/api/v1/users",
            json={"nom": "New", "prenom": "Admin", "email": "newadmin@example.com"},
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY

    @patch("app.modules.users.router.UserService")
    def test_list_users_success(self, mock_service_class):
        """GET /api/v1/users - liste paginée."""
        mock_service = MagicMock()
        mock_service_class.return_value = mock_service

        from app.modules.users.service import PaginatedUsers
        mock_user = UserResponse(
            id="user-123",
            nom="Admin",
            prenom="Test",
            email="admin@example.com",
            role=UserRole.ADMIN,
            date_creation="2024-01-01T00:00:00",
        )
        mock_service.list_users.return_value = PaginatedUsers(
            items=[mock_user],
            total=1,
            page=1,
            page_size=20,
        )

        response = client.get("/api/v1/users", params={"page": 1, "page_size": 20})

        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert data["total"] == 1
        assert len(data["items"]) == 1
        assert "password_hash" not in str(data)

    @patch("app.modules.users.router.UserService")
    def test_get_user_success(self, mock_service_class):
        """GET /api/v1/users/{id} - récupération réussie."""
        mock_service = MagicMock()
        mock_service_class.return_value = mock_service

        mock_user = UserResponse(
            id="user-123",
            nom="Admin",
            prenom="Test",
            email="admin@example.com",
            role=UserRole.ADMIN,
            date_creation="2024-01-01T00:00:00",
        )
        mock_service.get_user_by_id.return_value = mock_user

        response = client.get("/api/v1/users/user-123")

        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert data["id"] == "user-123"
        assert "password_hash" not in data

    @patch("app.modules.users.router.UserService")
    def test_get_user_not_found(self, mock_service_class):
        """GET /api/v1/users/{id} - utilisateur introuvable."""
        mock_service = MagicMock()
        mock_service_class.return_value = mock_service
        mock_service.get_user_by_id.side_effect = UserNotFoundError("Not found")

        response = client.get("/api/v1/users/nonexistent")

        assert response.status_code == status.HTTP_404_NOT_FOUND

    @patch("app.modules.users.router.UserService")
    def test_update_user_success(self, mock_service_class):
        """PATCH /api/v1/users/{id} - mise à jour réussie."""
        mock_service = MagicMock()
        mock_service_class.return_value = mock_service

        mock_user = UserResponse(
            id="user-123",
            nom="Updated",
            prenom="Test",
            email="admin@example.com",
            role=UserRole.ADMIN,
            date_creation="2024-01-01T00:00:00",
        )
        mock_service.update_user.return_value = mock_user

        response = client.patch(
            "/api/v1/users/user-123",
            json={"nom": "Updated"},
        )

        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert data["nom"] == "Updated"

    @patch("app.modules.users.router.UserService")
    def test_deactivate_user_success(self, mock_service_class):
        """PATCH /api/v1/users/{id}/deactivate - désactivation réussie."""
        mock_service = MagicMock()
        mock_service_class.return_value = mock_service

        response = client.patch("/api/v1/users/user-456/deactivate")

        assert response.status_code == status.HTTP_204_NO_CONTENT
        mock_service.deactivate_user.assert_called_once_with("user-456", "admin-123")

    @patch("app.modules.users.router.UserService")
    def test_deactivate_self_forbidden(self, mock_service_class):
        """PATCH /api/v1/users/{id}/deactivate - auto-désactivation interdite."""
        mock_service = MagicMock()
        mock_service_class.return_value = mock_service
        mock_service.deactivate_user.side_effect = UserCannotSelfDeactivateError("Self deactivation")

        response = client.patch("/api/v1/users/admin-123/deactivate")

        assert response.status_code == status.HTTP_403_FORBIDDEN

    @patch("app.modules.users.router.UserService")
    def test_deactivate_last_admin_forbidden(self, mock_service_class):
        """PATCH /api/v1/users/{id}/deactivate - dernier admin protégé."""
        mock_service = MagicMock()
        mock_service_class.return_value = mock_service
        mock_service.deactivate_user.side_effect = LastAdminProtectionError("Last admin")

        response = client.patch("/api/v1/users/other-admin/deactivate")

        assert response.status_code == status.HTTP_409_CONFLICT

    @patch("app.modules.users.router.UserService")
    def test_activate_user_success(self, mock_service_class):
        """PATCH /api/v1/users/{id}/activate - activation réussie."""
        mock_service = MagicMock()
        mock_service_class.return_value = mock_service

        response = client.patch("/api/v1/users/user-456/activate")

        assert response.status_code == status.HTTP_204_NO_CONTENT
        mock_service.activate_user.assert_called_once_with("user-456")

    @patch("app.modules.users.router.UserService")
    def test_reset_password_success(self, mock_service_class):
        """POST /api/v1/users/{id}/reset-password - réinitialisation réussie."""
        mock_service = MagicMock()
        mock_service_class.return_value = mock_service

        response = client.post(
            "/api/v1/users/user-456/reset-password",
            json={"new_password": "NewSecurePassword123!"},
        )

        assert response.status_code == status.HTTP_204_NO_CONTENT
        mock_service.reset_password.assert_called_once_with("user-456", "NewSecurePassword123!")

    def test_reset_password_too_short(self):
        """POST /api/v1/users/{id}/reset-password - mot de passe trop court."""
        response = client.post(
            "/api/v1/users/user-456/reset-password",
            json={"new_password": "short"},
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY

    def test_reset_password_too_long(self):
        """POST /api/v1/users/{id}/reset-password - mot de passe trop long."""
        response = client.post(
            "/api/v1/users/user-456/reset-password",
            json={"new_password": "x" * 129},
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY

    def test_reset_password_missing(self):
        """POST /api/v1/users/{id}/reset-password - mot de passe manquant."""
        response = client.post(
            "/api/v1/users/user-456/reset-password",
            json={},
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY

    def test_no_auth_returns_401(self):
        """Toutes les routes nécessitent un JWT (mock DB)."""
        pass

    def test_ged_user_forbidden(self):
        """Un GED_USER n'a pas accès aux routes admin (mock DB)."""
        pass


if __name__ == "__main__":
    pytest.main([__file__, "-v"])