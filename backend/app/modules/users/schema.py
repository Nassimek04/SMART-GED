from datetime import datetime
from pydantic import BaseModel, EmailStr, Field
from app.modules.users.model import UserRole


class UserCreate(BaseModel):
    nom: str = Field(min_length=1, max_length=100)
    prenom: str = Field(min_length=1, max_length=100)
    email: EmailStr


class UserUpdate(BaseModel):
    nom: str | None = Field(
        default=None, min_length=1, max_length=100
    )
    prenom: str | None = Field(
        default=None, min_length=1, max_length=100
    )
    email: EmailStr | None = None


class UserResponse(BaseModel):
    id: str
    nom: str
    prenom: str
    email: EmailStr
    role: UserRole
    date_creation: datetime