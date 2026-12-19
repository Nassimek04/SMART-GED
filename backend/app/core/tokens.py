from datetime import datetime, timedelta, timezone
from uuid import uuid4

import jwt
from jwt.exceptions import InvalidTokenError, ExpiredSignatureError

from app.core.auth_config import (
    AuthSettings,
    get_auth_settings
)


def create_access_token(
    user_id: str,
    token_version: int = 0,
    expires_delta: timedelta | None = None,
    *,
    settings: AuthSettings | None = None
) -> str:
    """Crée un access token JWT incluant la version de token pour révocation."""
    settings = settings or get_auth_settings()
    if not user_id:
        raise ValueError("User ID is required")
    now = datetime.now(timezone.utc)
    duration = (
        expires_delta
        if expires_delta is not None
        else timedelta(
            minutes=settings.JWT_ACCESS_TOKEN_EXPIRE_MINUTES
        )
    )
    payload = {
        "sub": user_id,
        "iat": now,
        "exp": now + duration,
        "jti": str(uuid4()),
        "type": "access",
        "iss": "smartged-ai",
        "aud": "smartged-api",
        "tv": token_version,  # token version for revocation
    }
    return jwt.encode(
        payload,
        settings.JWT_SECRET_KEY.get_secret_value(),
        algorithm=settings.JWT_ALGORITHM
    )


def decode_access_token(
    token: str,
    *,
    settings: AuthSettings | None = None
) -> dict:
    settings = settings or get_auth_settings()
    payload = jwt.decode(
        token,
        settings.JWT_SECRET_KEY.get_secret_value(),
        algorithms=[settings.JWT_ALGORITHM],
        audience="smartged-api",
        issuer="smartged-ai"
    )
    return payload


def get_token_version(payload: dict) -> int:
    """Extrait la version de token du payload (0 par défaut pour compatibilité)."""
    return payload.get("tv", 0)