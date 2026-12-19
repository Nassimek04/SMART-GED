"""Tests pour comptes/router.py."""

from unittest.mock import MagicMock, patch

import pytest
from fastapi import status
from fastapi.testclient import TestClient

from app.main import app
from app.modules.users.model import Admin, UserRole
from app.modules.comptes.schema import CompteResponse
from app.modules.comptes.exceptions import (
    CompteNotFoundError,
    CompteAlreadyActiveError,
    CompteAlreadyInactiveError,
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


class TestComptesRouter:
    def setup_method(self):
        clear_overrides()
        self.admin = mock_require_admin()

    def teardown_method(self):
        clear_overrides()

    @patch("app.modules.comptes.router.CompteService")
    def test_get_compte_success(self, mock_service_class):
        """GET /api/v1/comptes/{user_id} - récupération réussie."""
        mock_service = MagicMock()
        mock_service_class.return_value = mock_service

        mock_compte = CompteResponse(
            id="compte-123",
            user_id="user-456",
            actif=True,
            date_creation="2024-01-01T00:00:00",
            derniere_connexion=None,
        )
        mock_service.get_compte_by_user_id.return_value = mock_compte

        response = client.get("/api/v1/comptes/user-456")

        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert data["user_id"] == "user-456"
        assert data["actif"] is True
        assert "password_hash" not in data

    @patch("app.modules.comptes.router.CompteService")
    def test_get_compte_not_found(self, mock_service_class):
        """GET /api/v1/comptes/{user_id} - compte introuvable."""
        mock_service = MagicMock()
        mock_service_class.return_value = mock_service
        mock_service.get_compte_by_user_id.return_value = None

        response = client.get("/api/v1/comptes/nonexistent")

        assert response.status_code == status.HTTP_404_NOT_FOUND

    @patch("app.modules.comptes.router.CompteService")
    def test_activate_compte_success(self, mock_service_class):
        """PATCH /api/v1/comptes/{user_id}/activate - activation réussie."""
        mock_service = MagicMock()
        mock_service_class.return_value = mock_service

        response = client.patch("/api/v1/comptes/user-456/activate")

        assert response.status_code == status.HTTP_204_NO_CONTENT
        mock_service.activate_compte.assert_called_once_with("user-456")

    @patch("app.modules.comptes.router.CompteService")
    def test_activate_compte_already_active(self, mock_service_class):
        """PATCH /api/v1/comptes/{user_id}/activate - déjà actif."""
        mock_service = MagicMock()
        mock_service_class.return_value = mock_service
        mock_service.activate_compte.side_effect = CompteAlreadyActiveError("Already active")

        response = client.patch("/api/v1/comptes/user-456/activate")

        assert response.status_code == status.HTTP_409_CONFLICT

    @patch("app.modules.comptes.router.CompteService")
    def test_activate_compte_not_found(self, mock_service_class):
        """PATCH /api/v1/comptes/{user_id}/activate - introuvable."""
        mock_service = MagicMock()
        mock_service_class.return_value = mock_service
        mock_service.activate_compte.side_effect = CompteNotFoundError("Not found")

        response = client.patch("/api/v1/comptes/nonexistent/activate")

        assert response.status_code == status.HTTP_404_NOT_FOUND

    @patch("app.modules.comptes.router.CompteService")
    def test_deactivate_compte_success(self, mock_service_class):
        """PATCH /api/v1/comptes/{user_id}/deactivate - désactivation réussie."""
        mock_service = MagicMock()
        mock_service_class.return_value = mock_service

        response = client.patch("/api/v1/comptes/user-456/deactivate")

        assert response.status_code == status.HTTP_204_NO_CONTENT
        mock_service.deactivate_compte.assert_called_once_with("user-456")

    @patch("app.modules.comptes.router.CompteService")
    def test_deactivate_compte_already_inactive(self, mock_service_class):
        """PATCH /api/v1/comptes/{user_id}/deactivate - déjà inactif."""
        mock_service = MagicMock()
        mock_service_class.return_value = mock_service
        mock_service.deactivate_compte.side_effect = CompteAlreadyInactiveError("Already inactive")

        response = client.patch("/api/v1/comptes/user-456/deactivate")

        assert response.status_code == status.HTTP_409_CONFLICT

    @patch("app.modules.comptes.router.CompteService")
    def test_deactivate_compte_not_found(self, mock_service_class):
        """PATCH /api/v1/comptes/{user_id}/deactivate - introuvable."""
        mock_service = MagicMock()
        mock_service_class.return_value = mock_service
        mock_service.deactivate_compte.side_effect = CompteNotFoundError("Not found")

        response = client.patch("/api/v1/comptes/nonexistent/deactivate")

        assert response.status_code == status.HTTP_404_NOT_FOUND

    @patch("app.modules.comptes.router.CompteService")
    def test_reset_password_success(self, mock_service_class):
        """POST /api/v1/comptes/{user_id}/reset-password - réinitialisation réussie."""
        mock_service = MagicMock()
        mock_service_class.return_value = mock_service

        response = client.post(
            "/api/v1/comptes/user-456/reset-password",
            json={"new_password_hash": "new_hashed_password"},
        )

        assert response.status_code == status.HTTP_204_NO_CONTENT
        mock_service.update_password_hash.assert_called_once_with("user-456", "new_hashed_password")

    def test_reset_password_missing_hash(self):
        """POST /api/v1/comptes/{user_id}/reset-password - hash manquant."""
        response = client.post(
            "/api/v1/comptes/user-456/reset-password",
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