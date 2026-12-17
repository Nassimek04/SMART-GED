from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from jwt.exceptions import InvalidTokenError, ExpiredSignatureError
from pymongo.database import Database
from app.core.database import get_database
from app.core.tokens import decode_access_token, get_token_version
from app.core.auth_config import get_auth_settings
from app.modules.users.dao import UserDAO
from app.modules.users.model import User
from app.modules.comptes.dao import CompteDAO
from app.modules.auth.service import AuthService

bearer_scheme = HTTPBearer(auto_error=False)


def get_user_dao(db: Database = Depends(get_database)) -> UserDAO:
    return UserDAO(db)


def get_compte_dao(db: Database = Depends(get_database)) -> CompteDAO:
    return CompteDAO(db)


def get_auth_service(
    user_dao: UserDAO = Depends(get_user_dao),
    compte_dao: CompteDAO = Depends(get_compte_dao),
) -> AuthService:
    settings = get_auth_settings()
    return AuthService(user_dao, compte_dao, settings)


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    user_dao: UserDAO = Depends(get_user_dao),
    compte_dao: CompteDAO = Depends(get_compte_dao),
) -> User:
    """
    Dépendance pour récupérer l'utilisateur actuellement authentifié.

    Vérifie le token JWT, valide que le compte existe et est actif.
    Vérifie la version du token pour révocation après reset password.
    Lève une exception HTTP 401 si l'authentification échoue.
    """
    settings = get_auth_settings()

    if credentials is None or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token d'authentification requis",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        payload = decode_access_token(
            credentials.credentials, settings=settings
        )
    except ExpiredSignatureError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token expiré",
            headers={"WWW-Authenticate": "Bearer"},
        )
    except InvalidTokenError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token invalide",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token invalide : identifiant utilisateur manquant",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user = user_dao.find_by_id(user_id)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Utilisateur introuvable",
            headers={"WWW-Authenticate": "Bearer"},
        )

    compte = compte_dao.find_by_user_id(user.id)
    if compte is None or not compte.actif:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Compte désactivé ou introuvable",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # Vérifier la version du token pour révocation après reset password
    token_version = get_token_version(payload)
    if token_version != compte.token_version:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token révoqué suite à un changement de mot de passe",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return user