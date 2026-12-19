from app.core.auth_config import (
    AuthSettings,
    get_auth_settings
)
from app.core.security import (
    hash_password,
    verify_password
)
from app.core.tokens import create_access_token
from app.modules.users.dao import UserDAO
from app.modules.comptes.dao import CompteDAO
from app.modules.auth.schema import (
    LoginRequest,
    TokenResponse
)
from app.modules.auth.exceptions import (
    AuthenticationError
)

# Reduce timing differences for nonexistent accounts.
DUMMY_PASSWORD_HASH = hash_password(
    "dummy-password-not-used-for-login"
)


class AuthService:
    def __init__(
        self,
        user_dao: UserDAO,
        compte_dao: CompteDAO,
        settings: AuthSettings | None = None
    ):
        self.user_dao = user_dao
        self.compte_dao = compte_dao
        self.settings = settings or get_auth_settings()

    def login(self, request: LoginRequest) -> TokenResponse:
        email = request.email.strip().lower()
        password = request.password.get_secret_value()

        user = self.user_dao.find_by_email(email)

        if user is None:
            # Same timing as real verification to prevent user enumeration
            verify_password(password, DUMMY_PASSWORD_HASH)
            raise AuthenticationError("Invalid credentials")

        compte = self.compte_dao.find_by_user_id(user.id)

        if compte is None or not compte.actif:
            verify_password(password, DUMMY_PASSWORD_HASH)
            raise AuthenticationError("Invalid credentials")

        if not verify_password(password, compte.password_hash):
            raise AuthenticationError("Invalid credentials")

        access_token = create_access_token(user.id, token_version=compte.token_version, settings=self.settings)
        expires_in = self.settings.JWT_ACCESS_TOKEN_EXPIRE_MINUTES * 60

        return TokenResponse(
            access_token=access_token,
            expires_in=expires_in
        )