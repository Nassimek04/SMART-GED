from datetime import datetime
from pydantic import BaseModel, Field, SecretStr


class CompteCreate(BaseModel):
    password: SecretStr = Field(
        min_length=12,
        max_length=128
    )


class CompteResponse(BaseModel):
    id: str
    user_id: str
    actif: bool
    date_creation: datetime
    derniere_connexion: datetime | None = None