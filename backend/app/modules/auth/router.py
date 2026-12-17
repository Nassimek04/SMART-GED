from fastapi import APIRouter, Depends, HTTPException, status
from app.modules.auth.dependencies import (
    get_auth_service,
    get_current_user as get_current_user_dependency,
)
from app.modules.auth.exceptions import AuthenticationError
from app.modules.auth.schema import (
    LoginRequest,
    TokenResponse,
)
from app.modules.auth.service import AuthService
from app.modules.users.model import User


router = APIRouter(
    prefix="/api/v1/auth",
    tags=["Authentication"],
)


@router.post(
    "/login",
    response_model=TokenResponse,
    status_code=status.HTTP_200_OK,
)
def login(
    request: LoginRequest,
    service: AuthService = Depends(get_auth_service),
):
    try:
        response = service.login(request)
        return response
    except AuthenticationError as e:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(e),
            headers={"WWW-Authenticate": "Bearer"},
        )


@router.get(
    "/me",
    response_model=dict,
    status_code=status.HTTP_200_OK,
)
def get_me(
    current_user: User = Depends(get_current_user_dependency),
):
    return {
        "id": str(current_user.id),
        "nom": current_user.nom,
        "prenom": current_user.prenom,
        "email": current_user.email,
        "role": current_user.get_role().value,
        "date_creation": current_user.date_creation.isoformat(),
    }