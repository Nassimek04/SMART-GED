import pytest
from datetime import timedelta
from jwt.exceptions import InvalidTokenError, ExpiredSignatureError

from app.core.auth_config import AuthSettings
from app.core.tokens import (
    create_access_token,
    decode_access_token
)


@pytest.fixture
def settings():
    return AuthSettings(
        JWT_SECRET_KEY="test-secret-key-" * 4
    )


def test_create_access_token(settings):
    token = create_access_token(
        "user-001", settings=settings
    )
    assert isinstance(token, str)
    assert len(token.split(".")) == 3


def test_decode_access_token(settings):
    token = create_access_token(
        "user-001", settings=settings
    )
    payload = decode_access_token(
        token, settings=settings
    )
    assert payload["sub"] == "user-001"
    assert payload["type"] == "access"


def test_token_expiration(settings):
    token = create_access_token(
        "user-001", settings=settings
    )
    payload = decode_access_token(
        token, settings=settings
    )
    assert payload["exp"] - payload["iat"] == 1800


def test_expired_token(settings):
    token = create_access_token(
        "user-001",
        expires_delta=timedelta(seconds=-1),
        settings=settings
    )
    with pytest.raises(ExpiredSignatureError):
        decode_access_token(token, settings=settings)


def test_invalid_token(settings):
    with pytest.raises(InvalidTokenError):
        decode_access_token(
            "invalid-token", settings=settings
        )


def test_wrong_secret_key(settings):
    token = create_access_token(
        "user-001", settings=settings
    )
    other_settings = AuthSettings(
        JWT_SECRET_KEY="different-secret-key-" * 4
    )
    with pytest.raises(InvalidTokenError):
        decode_access_token(token, settings=other_settings)


def test_missing_user_id(settings):
    with pytest.raises(ValueError):
        create_access_token("", settings=settings)


def test_token_payload_structure(settings):
    token = create_access_token(
        "user-001", settings=settings
    )
    payload = decode_access_token(token, settings=settings)
    assert "sub" in payload
    assert "iat" in payload
    assert "exp" in payload
    assert "jti" in payload
    assert "type" in payload
    assert "iss" in payload
    assert "aud" in payload
    assert payload["iss"] == "smartged-ai"
    assert payload["aud"] == "smartged-api"
    assert payload["type"] == "access"