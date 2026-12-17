from abc import ABC, abstractmethod
from datetime import datetime, timezone
from enum import Enum
from typing import Literal
from pydantic import BaseModel, EmailStr, Field


class UserRole(str, Enum):
    ADMIN = "ADMIN"
    GED_USER = "GED_USER"


class User(BaseModel, ABC):
    id: str | None = None
    nom: str = Field(min_length=1, max_length=100)
    prenom: str = Field(min_length=1, max_length=100)
    email: EmailStr
    date_creation: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )

    @abstractmethod
    def get_role(self) -> UserRole:
        pass


class Admin(User):
    role: Literal[UserRole.ADMIN] = UserRole.ADMIN

    def get_role(self) -> UserRole:
        return self.role


class GedUser(User):
    role: Literal[UserRole.GED_USER] = UserRole.GED_USER

    def get_role(self) -> UserRole:
        return self.role