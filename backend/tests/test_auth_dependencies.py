from unittest.mock import MagicMock, patch
from datetime import timedelta

import pytest
from fastapi import HTTPException, status
from jwt.exceptions import ExpiredSignatureError, InvalidTokenError

from app.modules.auth.dependencies import (
    get_user_dao,
    get_compte_dao,
    get_auth_service,
    get_current_user,
)
from app.modules.users.model import Admin, GedUser, UserRole
from app.modules.comptes.model import Compte
from app.core.auth_config import AuthSettings
from app.core.tokens import create_access_token
from app.modules.auth.service import AuthService
from app.modules.users.dao import UserDAO
from app.modules.comptes.dao import CompteDAO
from pymongo.database import Database


@pytest.fixture
def settings():
    return AuthSettings(
        JWT_SECRET_KEY="test-secret-key-" * 4,
        JWT_ACCESS_TOKEN_EXPIRE_MINUTES=30
    )


@pytest.fixture
def mock_db():
    return MagicMock(spec=Database)


def test_get_user_dao(mock_db):
    with patch("app.modules.auth.dependencies.get_database", return_value=mock_db):
        dao = get_user_dao(mock_db)

    assert isinstance(dao, UserDAO)


def test_get_compte_dao(mock_db):
    with patch("app.modules.auth.dependencies.get_database", return_value=mock_db):
        dao = get_compte_dao(mock_db)

    assert isinstance(dao, CompteDAO)


def test_get_auth_service(mock_db):
    user_dao = MagicMock(spec=UserDAO)
    compte_dao = MagicMock(spec=CompteDAO)

    with patch("app.modules.auth.dependencies.get_auth_settings") as mock_settings:
        mock_settings.return_value = AuthSettings(
            JWT_SECRET_KEY="test-secret-key-" * 4,
            JWT_ACCESS_TOKEN_EXPIRE_MINUTES=30
        )
        service = get_auth_service(user_dao, compte_dao)

    assert isinstance(service, AuthService)
    assert service.user_dao == user_dao
    assert service.compte_dao == compte_dao


class TestGetCurrentUser:
    def test_valid_token_returns_admin(self, settings, mock_db):
        user = Admin(
            id="507f1f77bcf86cd799439011",
            nom="Admin",
            prenom="SmartGED",
            email="admin@example.com"
        )
        compte = Compte(
            user_id=user.id,
            password_hash="hashed",
            actif=True
        )

        user_dao = MagicMock(spec=UserDAO)
        user_dao.find_by_id.return_value = user

        compte_dao = MagicMock(spec=CompteDAO)
        compte_dao.find_by_user_id.return_value = compte

        token = create_access_token(user.id, settings=settings)
        credentials = MagicMock()
        credentials.credentials = token

        with patch("app.modules.auth.dependencies.get_auth_settings", return_value=settings):
            with patch("app.modules.auth.dependencies.get_user_dao", return_value=user_dao):
                with patch("app.modules.auth.dependencies.get_compte_dao", return_value=compte_dao):
                    result = get_current_user(credentials, user_dao, compte_dao)

        assert result == user
        assert isinstance(result, Admin)
        user_dao.find_by_id.assert_called_once_with(user.id)
        compte_dao.find_by_user_id.assert_called_once_with(user.id)

    def test_valid_token_returns_ged_user(self, settings, mock_db):
        user = GedUser(
            id="507f1f77bcf86cd799439011",
            nom="Ged",
            prenom="User",
            email="ged@example.com"
        )
        compte = Compte(
            user_id=user.id,
            password_hash="hashed",
            actif=True
        )

        user_dao = MagicMock(spec=UserDAO)
        user_dao.find_by_id.return_value = user

        compte_dao = MagicMock(spec=CompteDAO)
        compte_dao.find_by_user_id.return_value = compte

        token = create_access_token(user.id, settings=settings)
        credentials = MagicMock()
        credentials.credentials = token

        with patch("app.modules.auth.dependencies.get_auth_settings", return_value=settings):
            with patch("app.modules.auth.dependencies.get_user_dao", return_value=user_dao):
                with patch("app.modules.auth.dependencies.get_compte_dao", return_value=compte_dao):
                    result = get_current_user(credentials, user_dao, compte_dao)

        assert result == user
        assert isinstance(result, GedUser)

    def test_no_credentials_raises_401(self, settings):
        user_dao = MagicMock(spec=UserDAO)
        compte_dao = MagicMock(spec=CompteDAO)
        credentials = None

        with patch("app.modules.auth.dependencies.get_auth_settings", return_value=settings):
            with pytest.raises(HTTPException) as exc_info:
                get_current_user(credentials, user_dao, compte_dao)

        assert exc_info.value.status_code == status.HTTP_401_UNAUTHORIZED
        assert "requis" in exc_info.value.detail

    def test_empty_credentials_raises_401(self, settings):
        user_dao = MagicMock(spec=UserDAO)
        compte_dao = MagicMock(spec=CompteDAO)
        credentials = MagicMock()
        credentials.credentials = ""

        with patch("app.modules.auth.dependencies.get_auth_settings", return_value=settings):
            with pytest.raises(HTTPException) as exc_info:
                get_current_user(credentials, user_dao, compte_dao)

        assert exc_info.value.status_code == status.HTTP_401_UNAUTHORIZED

    def test_expired_token_raises_401(self, settings):
        user_dao = MagicMock(spec=UserDAO)
        compte_dao = MagicMock(spec=CompteDAO)
        credentials = MagicMock()
        credentials.credentials = create_access_token(
            "user-001",
            expires_delta=timedelta(seconds=-1),
            settings=settings
        )

        with patch("app.modules.auth.dependencies.get_auth_settings", return_value=settings):
            with pytest.raises(HTTPException) as exc_info:
                get_current_user(credentials, user_dao, compte_dao)

        assert exc_info.value.status_code == status.HTTP_401_UNAUTHORIZED
        assert "expiré" in exc_info.value.detail

    def test_invalid_token_raises_401(self, settings):
        user_dao = MagicMock(spec=UserDAO)
        compte_dao = MagicMock(spec=CompteDAO)
        credentials = MagicMock()
        credentials.credentials = "invalid-token"

        with patch("app.modules.auth.dependencies.get_auth_settings", return_value=settings):
            with pytest.raises(HTTPException) as exc_info:
                get_current_user(credentials, user_dao, compte_dao)

        assert exc_info.value.status_code == status.HTTP_401_UNAUTHORIZED
        assert "invalide" in exc_info.value.detail

    def test_token_missing_sub_raises_401(self, settings):
        user_dao = MagicMock(spec=UserDAO)
        compte_dao = MagicMock(spec=CompteDAO)

        import jwt
        # Create token without 'sub' but with valid aud/iss so it passes jwt.decode
        token = jwt.encode(
            {"type": "access", "iat": 1234567890, "aud": "smartged-api", "iss": "smartged-ai"},
            settings.JWT_SECRET_KEY.get_secret_value(),
            algorithm=settings.JWT_ALGORITHM
        )

        credentials = MagicMock()
        credentials.credentials = token

        with patch("app.modules.auth.dependencies.get_auth_settings", return_value=settings):
            with pytest.raises(HTTPException) as exc_info:
                get_current_user(credentials, user_dao, compte_dao)

        assert exc_info.value.status_code == status.HTTP_401_UNAUTHORIZED
        assert "identifiant utilisateur manquant" in exc_info.value.detail

    def test_user_not_found_raises_401(self, settings):
        user_dao = MagicMock(spec=UserDAO)
        user_dao.find_by_id.return_value = None

        compte_dao = MagicMock(spec=CompteDAO)

        token = create_access_token("nonexistent-user", settings=settings)
        credentials = MagicMock()
        credentials.credentials = token

        with patch("app.modules.auth.dependencies.get_auth_settings", return_value=settings):
            with pytest.raises(HTTPException) as exc_info:
                get_current_user(credentials, user_dao, compte_dao)

        assert exc_info.value.status_code == status.HTTP_401_UNAUTHORIZED
        assert "introuvable" in exc_info.value.detail

    def test_compte_not_found_raises_401(self, settings):
        user = Admin(
            id="507f1f77bcf86cd799439011",
            nom="Admin",
            prenom="SmartGED",
            email="admin@example.com"
        )

        user_dao = MagicMock(spec=UserDAO)
        user_dao.find_by_id.return_value = user

        compte_dao = MagicMock(spec=CompteDAO)
        compte_dao.find_by_user_id.return_value = None

        token = create_access_token(user.id, settings=settings)
        credentials = MagicMock()
        credentials.credentials = token

        with patch("app.modules.auth.dependencies.get_auth_settings", return_value=settings):
            with pytest.raises(HTTPException) as exc_info:
                get_current_user(credentials, user_dao, compte_dao)

        assert exc_info.value.status_code == status.HTTP_401_UNAUTHORIZED
        assert "désactivé" in exc_info.value.detail

    def test_compte_inactive_raises_401(self, settings):
        user = Admin(
            id="507f1f77bcf86cd799439011",
            nom="Admin",
            prenom="SmartGED",
            email="admin@example.com"
        )

        user_dao = MagicMock(spec=UserDAO)
        user_dao.find_by_id.return_value = user

        compte_dao = MagicMock(spec=CompteDAO)
        compte_dao.find_by_user_id.return_value = Compte(
            user_id=user.id,
            password_hash="hashed",
            actif=False
        )

        token = create_access_token(user.id, settings=settings)
        credentials = MagicMock()
        credentials.credentials = token

        with patch("app.modules.auth.dependencies.get_auth_settings", return_value=settings):
            with pytest.raises(HTTPException) as exc_info:
                get_current_user(credentials, user_dao, compte_dao)

        assert exc_info.value.status_code == status.HTTP_401_UNAUTHORIZED
        assert "désactivé" in exc_info.value.detail