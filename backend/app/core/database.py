from functools import lru_cache
from pathlib import Path
from threading import Lock

from gridfs import GridFS
from pymongo import ASCENDING, DESCENDING, MongoClient
from pymongo.database import Database
from pymongo.errors import PyMongoError
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_MONGODB_URL = "mongodb://localhost:27017"
DEFAULT_DATABASE_NAME = "smart_ged"
SERVER_SELECTION_TIMEOUT_MS = 2000

_client: MongoClient | None = None
_client_lock = Lock()


class DatabaseSettings(BaseSettings):
    MONGODB_URL: str = DEFAULT_MONGODB_URL
    DATABASE_NAME: str = DEFAULT_DATABASE_NAME

    model_config = SettingsConfigDict(
        env_file=Path(__file__).resolve().parents[2] / ".env",
        env_file_encoding="utf-8",
        extra="ignore"
    )


def _get_settings() -> DatabaseSettings:
    return DatabaseSettings()


def _get_client() -> MongoClient:
    """Retourne le client MongoDB en cache (créé au premier appel)."""
    global _client
    with _client_lock:
        if _client is None:
            settings = _get_settings()
            _client = MongoClient(
                settings.MONGODB_URL,
                serverSelectionTimeoutMS=SERVER_SELECTION_TIMEOUT_MS
            )
        return _client


@lru_cache
def get_database() -> Database:
    """
    Retourne l'instance de la base de données MongoDB.

    Ping le serveur avec un timeout court, vérifie les index uniques
    (users.email, comptes.user_id) puis retourne la base configurée.
    """
    settings = _get_settings()
    client = _get_client()

    try:
        client.admin.command("ping")
    except PyMongoError as exc:
        raise RuntimeError(
            f"MongoDB n'est pas joignable : {exc}. "
            "Vérifiez que MongoDB est démarré (mongod ou conteneur "
            "'smart-ged-mongo') et que la variable MONGODB_URL dans "
            "backend/.env est correcte."
        ) from exc

    database = client[settings.DATABASE_NAME]
    try:
        _ensure_indexes(database)
    except PyMongoError as exc:
        raise RuntimeError(
            "Impossible de créer les index uniques "
            f"(users.email, comptes.user_id) sur {settings.DATABASE_NAME} : "
            f"{exc}. Vérifiez l'absence de doublons d'email ou de user_id "
            "dans MongoDB."
        ) from exc
    return database


def _ensure_indexes(database: Database) -> None:
    """Crée les index uniques (create_index est idempotent côté serveur)."""
    database["users"].create_index(
        [("email", ASCENDING)],
        unique=True
    )
    database["comptes"].create_index(
        [("user_id", ASCENDING)],
        unique=True
    )
    database["categories"].create_index(
        [("nom_normalise", ASCENDING)],
        unique=True
    )
    # Documents (Sprint 3)
    database["documents"].create_index(
        [("owner_id", ASCENDING), ("date_creation", DESCENDING)]
    )
    database["documents"].create_index(
        [("category_id", ASCENDING)]
    )
    database["documents"].create_index(
        [("statut", ASCENDING)]
    )
    # Recherche / validation (Member 2) : filtre par statut de validation
    # (documents antérieurs sans champ = "pending" géré côté service) et
    # tri par défaut de la liste et de la recherche.
    database["documents"].create_index(
        [("validation_status", ASCENDING)]
    )
    database["documents"].create_index(
        [("date_creation", DESCENDING)]
    )
    # Unique par document : sert aussi à l'historique (tri inverse).
    database["document_versions"].create_index(
        [("document_id", ASCENDING), ("version", ASCENDING)],
        unique=True
    )
    # Analyses (Sprint 4) : une analyse par (document, version).
    database["document_analyses"].create_index(
        [("document_id", ASCENDING), ("version", ASCENDING)],
        unique=True
    )
    database["document_analyses"].create_index(
        [("statut", ASCENDING)]
    )
    database["document_analyses"].create_index(
        [("predicted_category_id", ASCENDING)]
    )
    # Traçabilité globale (HistoriqueModification) : append-only,
    # event_id unique (idempotence), tri chronologique par document.
    database["document_history_events"].create_index(
        [("event_id", ASCENDING)],
        unique=True,
    )
    database["document_history_events"].create_index(
        [("document_id", ASCENDING), ("date_creation", ASCENDING)]
    )
    database["document_history_pending"].create_index(
        [("event_id", ASCENDING)],
        unique=True,
    )
    # Idempotence du rejeu des tracks de correction (anciens docs sans
    # event_id : index sparse toléré).
    database["document_verification_tracks"].create_index(
        [("event_id", ASCENDING)],
        unique=True,
        sparse=True,
    )


def get_gridfs() -> GridFS:
    """Retourne une instance GridFS sur la base configurée."""
    return GridFS(get_database())


def close_database() -> None:
    """Ferme proprement le client MongoDB et vide le cache."""
    global _client
    with _client_lock:
        if _client is not None:
            _client.close()
            _client = None
    get_database.cache_clear()
