"""Configuration IA (Groq) — backend uniquement.

``GROQ_API_KEY`` est un ``SecretStr`` : jamais sérialisé, journalisé
ni exposé. Groq est **désactivé par défaut** : il faut explicitement
``GROQ_ENABLED=true``, ``NLP_PROVIDER=groq`` et une clé pour que le
provider LLM soit tenté ; sinon le NLP déterministe existant est
utilisé tel quel. Aucune clé n'est requise au démarrage de l'application.
"""

from functools import lru_cache
from pathlib import Path
from typing import Literal, Optional

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class GroqSettings(BaseSettings):
    GROQ_API_KEY: Optional[SecretStr] = None
    GROQ_MODEL: str = "openai/gpt-oss-20b"
    NLP_PROVIDER: Literal["groq", "deterministic"] = "groq"
    GROQ_TIMEOUT_SECONDS: float = Field(default=30.0, gt=0, le=120)
    GROQ_MAX_RETRIES: int = Field(default=1, ge=0, le=5)
    GROQ_ENABLED: bool = False
    GROQ_MAX_INPUT_CHARS: int = Field(default=12000, ge=1000, le=100000)

    model_config = SettingsConfigDict(
        env_file=Path(__file__).resolve().parents[2] / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def has_api_key(self) -> bool:
        return bool(
            self.GROQ_API_KEY and self.GROQ_API_KEY.get_secret_value()
        )

    @property
    def is_enabled(self) -> bool:
        """Vrai uniquement si activé explicitement ET clé présente."""
        return bool(
            self.GROQ_ENABLED
            and self.NLP_PROVIDER == "groq"
            and self.has_api_key
        )

    @property
    def fallback_reason_when_disabled(self) -> str:
        if not self.GROQ_ENABLED:
            return "disabled"
        if self.NLP_PROVIDER != "groq":
            return "provider_deterministic"
        if not self.has_api_key:
            return "missing_key"
        return "enabled"


@lru_cache
def get_groq_settings() -> GroqSettings:
    return GroqSettings()
