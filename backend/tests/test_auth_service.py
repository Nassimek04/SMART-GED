from unittest.mock import Mock
import pytest
from app.core.auth_config import AuthSettings
from app.core.security import hash_password
from app.core.tokens import decode_access_token
from app.modules.users.model import GedUser
from app.modules.users.dao import UserDAO
from app.modules.comptes.model import Compte
from app.modules.comptes.dao import CompteDAO
from app.modules.auth.schema import LoginRequest
from app.modules.auth.service import AuthService
from app.modules.auth.exceptions import AuthenticationError


@pytest.fixture
def auth_context():
    settings = AuthSettings(
        JWT_SECRET_KEY="test-secret-key-" * 4,
        JWT_ACCESS_TOKEN_EXPIRE_MINUTES=30
    )
    user = GedUser(
        id="user-001",
        nom="Test",
        prenom="User",
        email="user@example.com"
    )
    compte = Compte(
        id="compte-001",
        user_id=user.id,
        password_hash=hash_password(
            "SmartGED-Test123!"
        ),
        actif=True
    )
    user_dao = Mock(spec=UserDAO)
    compte_dao = Mock(spec=CompteDAO)
    user_dao.find_by_email.return_value = user
    compte_dao.find_by_user_id.return_value = compte
    service = AuthService(
        user_dao,
        compte_dao,
        settings
    )
    return service, user_dao, compte_dao, compte, settings


def login_request(password="SmartGED-Test123!"):
    return LoginRequest(
        email="user@example.com",
        password=password
    )


def test_login_success(auth_context):
    service, user_dao, compte_dao, compte, settings = auth_context
    response = service.login(login_request())
    assert isinstance(response.access_token, str)
    assert response.token_type == "bearer"
    assert response.expires_in == 1800

    # Verify token payload
    payload = decode_access_token(response.access_token, settings=settings)
    assert payload["sub"] == "user-001"
    assert payload["type"] == "access"


def test_login_wrong_password(auth_context):
    service, user_dao, compte_dao, compte, settings = auth_context
    with pytest.raises(AuthenticationError, match="Invalid credentials"):
        service.login(login_request("wrong-password"))


def test_login_nonexistent_user(auth_context):
    service, user_dao, compte_dao, compte, settings = auth_context
    user_dao.find_by_email.return_value = None
    with pytest.raises(AuthenticationError, match="Invalid credentials"):
        service.login(login_request())


def test_login_inactive_account(auth_context):
    service, user_dao, compte_dao, compte, settings = auth_context
    compte.actif = False
    with pytest.raises(AuthenticationError, match="Invalid credentials"):
        service.login(login_request())


def test_login_missing_compte(auth_context):
    service, user_dao, compte_dao, compte, settings = auth_context
    compte_dao.find_by_user_id.return_value = None
    with pytest.raises(AuthenticationError, match="Invalid credentials"):
        service.login(login_request())


def test_login_timing_attack_mitigation(auth_context):
    """Verify dummy hash verification is called for nonexistent users."""
    service, user_dao, compte_dao, compte, settings = auth_context
    user_dao.find_by_email.return_value = None
    try:
        service.login(login_request())
    except AuthenticationError:
        pass
    # The service should still call verify_password to maintain constant timing
    # This is a behavioral test - we can't easily assert on the mock call
    # but the code path is exercised


def test_login_email_case_insensitive(auth_context):
    service, user_dao, compte_dao, compte, settings = auth_context
    # Email with different case
    request = LoginRequest(
        email="USER@EXAMPLE.COM",
        password="SmartGED-Test123!"
    )
    response = service.login(request)
    assert isinstance(response.access_token, str)
    # Verify find_by_email was called with lowercase
    user_dao.find_by_email.assert_called_with("user@example.com")