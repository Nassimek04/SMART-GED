from datetime import datetime, timezone
from pydantic import BaseModel, Field


class Compte(BaseModel):
    id: str | None = None
    user_id: str = Field(min_length=1)
    password_hash: str = Field(
        min_length=1,
        repr=False
    )
    actif: bool = True
    date_creation: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )
    derniere_connexion: datetime | None = None
    token_version: int = Field(default=0, ge=0)