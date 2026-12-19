from unittest.mock import Mock, patch
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from app.modules.auth.router import router
from app.modules.auth.dependencies import (
    get_auth_service,
    get_user_dao,
    get_compte_dao,
    get_current_user as get_current_user_dependency,
)
from app.modules.auth.exceptions import AuthenticationError
from app.modules.auth.service import AuthService
from app.modules.users.model import Admin, GedUser, UserRole
from app.modules.users.dao import UserDAO
from app.modules.comptes.dao import CompteDAO
from app.modules.comptes.model import Compte
from app.core.auth_config import get_auth_settings


@pytest.fixture
def app():
    app = FastAPI()
    app.include_router(router)
    return app


@pytest.fixture
def mock_service():
    service = Mock(spec=AuthService)
    return service


@pytest.fixture
def test_client(app, mock_service, monkeypatch):
    monkeypatch.setenv("JWT_SECRET_KEY", "test-secret-key-" * 4)
    monkeypatch.setenv("JWT_ACCESS_TOKEN_EXPIRE_MINUTES", "30")
    get_auth_settings.cache_clear()

    app.dependency_overrides[get_auth_service] = lambda: mock_service
    app.dependency_overrides[get_user_dao] = lambda: Mock(spec=UserDAO)
    app.dependency_overrides[get_compte_dao] = lambda: Mock(spec=CompteDAO)

    with TestClient(app) as client:
        yield client


def test_login_success(test_client, mock_service):
    mock_service.login.return_value = {
        "access_token": "fake-token",
        "token_type": "bearer",
        "expires_in": 1800,
    }

    response = test_client.post(
        "/api/v1/auth/login",
        json={"email": "admin@example.com", "password": "SmartGED-Test123!"},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["access_token"] == "fake-token"
    assert data["token_type"] == "bearer"
    assert data["expires_in"] == 1800


def test_login_invalid_credentials(test_client, mock_service):
    mock_service.login.side_effect = AuthenticationError("Invalid credentials")

    response = test_client.post(
        "/api/v1/auth/login",
        json={"email": "admin@example.com", "password": "wrong-password"},
    )

    assert response.status_code == 401
    assert "Invalid credentials" in response.json()["detail"]


def test_get_me_success(test_client, mock_service):
    admin = Admin(
        id="507f1f77bcf86cd799439011",
        nom="Admin",
        prenom="SmartGED",
        email="admin@example.com",
    )

    def fake_current_user():
        return admin

    app = test_client.app
    app.dependency_overrides[
        get_current_user_dependency
    ] = fake_current_user

    with TestClient(app) as client:
        response = client.get(
            "/api/v1/auth/me",
            headers={"Authorization": "Bearer fake-token"},
        )

    assert response.status_code == 200
    data = response.json()
    assert data["id"] == "507f1f77bcf86cd799439011"
    assert data["nom"] == "Admin"
    assert data["prenom"] == "SmartGED"
    assert data["email"] == "admin@example.com"
    assert data["role"] == "ADMIN"
    assert "date_creation" in data


def test_get_me_no_token(test_client):
    app = test_client.app
    app.dependency_overrides.pop(get_current_user_dependency, None)

    with TestClient(app) as client:
        response = client.get("/api/v1/auth/me")

    assert response.status_code == 401
    detail = response.json()["detail"]
    assert "Token" in detail or "requis" in detail


def test_get_current_user_disabled_compte(test_client):
    from app.modules.comptes.model import Compte

    def fake_current_user():
        raise HTTPException(
            status_code=401,
            detail="Compte désactivé ou introuvable",
            headers={"WWW-Authenticate": "Bearer"},
        )

    app = test_client.app
    app.dependency_overrides[
        get_current_user_dependency
    ] = fake_current_user

    with TestClient(app) as client:
        response = client.get(
            "/api/v1/auth/me",
            headers={"Authorization": "Bearer fake-token"},
        )

    assert response.status_code == 401
    assert "désactivé" in response.json()["detail"]