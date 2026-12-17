from unittest.mock import MagicMock, patch

import pytest
from pymongo import ASCENDING
from pymongo.errors import (
    DuplicateKeyError,
    OperationFailure,
    ServerSelectionTimeoutError,
)

from app.core import database as database_module

DEFAULT_URL = "mongodb://localhost:27017"
DEFAULT_NAME = "smart_ged"


def make_client():
    """Fake MongoClient : ping OK, base accessible par nom."""
    client = MagicMock(name="MongoClient")
    client.admin.command.return_value = {"ok": 1.0}
    databases = {}

    def get_db(name):
        if name not in databases:
            db = MagicMock(name=f"db[{name}]")
            collections = {}

            def get_coll(coll_name):
                if coll_name not in collections:
                    collections[coll_name] = MagicMock(
                        name=f"{name}.{coll_name}"
                    )
                return collections[coll_name]

            db.__getitem__.side_effect = get_coll
            databases[name] = db
        return databases[name]

    client.__getitem__.side_effect = get_db
    client._databases = databases
    return client


@pytest.fixture(autouse=True)
def clean_state():
    close = getattr(database_module, "close_database", None)
    if close is not None:
        close()
    yield
    if close is not None:
        close()


def test_settings_defaults_without_env_file():
    settings = database_module.DatabaseSettings(_env_file=None)
    assert settings.MONGODB_URL == DEFAULT_URL
    assert settings.DATABASE_NAME == DEFAULT_NAME


def test_get_database_returns_configured_database():
    client = make_client()
    with patch.object(
        database_module, "MongoClient", return_value=client
    ) as mock_ctor:
        db = database_module.get_database()

    assert mock_ctor.call_args.args[0] == DEFAULT_URL
    assert db is client._databases[DEFAULT_NAME]


def test_get_database_reads_url_and_name_from_environment(monkeypatch):
    monkeypatch.setenv("MONGODB_URL", "mongodb://mongo-host:27017")
    monkeypatch.setenv("DATABASE_NAME", "smart_ged_test")
    client = make_client()
    with patch.object(
        database_module, "MongoClient", return_value=client
    ) as mock_ctor:
        db = database_module.get_database()

    assert mock_ctor.call_args.args[0] == "mongodb://mongo-host:27017"
    assert db is client._databases["smart_ged_test"]


def test_get_database_pings_server_before_returning():
    client = make_client()
    with patch.object(database_module, "MongoClient", return_value=client):
        database_module.get_database()

    client.admin.command.assert_any_call("ping")


def test_get_database_raises_clear_error_when_mongo_is_down(monkeypatch):
    monkeypatch.setenv(
        "MONGODB_URL",
        "mongodb://admin:SuperSecret@db-host:27017",
    )
    client = MagicMock(name="MongoClient")
    client.admin.command.side_effect = ServerSelectionTimeoutError(
        "no reachable servers"
    )
    with patch.object(database_module, "MongoClient", return_value=client):
        with pytest.raises(RuntimeError) as exc_info:
            database_module.get_database()

    message = str(exc_info.value)
    assert "MongoDB" in message
    assert "MONGODB_URL" in message
    # L'URL (qui peut contenir un mot de passe) ne doit jamais apparaître
    assert "SuperSecret" not in message
    assert "db-host" not in message


def test_get_database_reuses_cached_client():
    client = make_client()
    with patch.object(
        database_module, "MongoClient", return_value=client
    ) as mock_ctor:
        database_module.get_database()
        database_module.get_database()

    mock_ctor.assert_called_once()


def test_get_database_creates_unique_indexes():
    client = make_client()
    with patch.object(database_module, "MongoClient", return_value=client):
        database_module.get_database()

    db = client._databases[DEFAULT_NAME]
    db["users"].create_index.assert_any_call(
        [("email", ASCENDING)], unique=True
    )
    db["comptes"].create_index.assert_any_call(
        [("user_id", ASCENDING)], unique=True
    )


def test_ensure_indexes_is_idempotent():
    client = make_client()
    db = client[DEFAULT_NAME]

    database_module._ensure_indexes(db)
    database_module._ensure_indexes(db)

    users_calls = db["users"].create_index.call_args_list
    comptes_calls = db["comptes"].create_index.call_args_list
    assert len(users_calls) == 2
    assert len(comptes_calls) == 2
    assert users_calls[0].args == users_calls[1].args
    assert users_calls[0].kwargs == users_calls[1].kwargs
    assert comptes_calls[0].args == comptes_calls[1].args
    assert comptes_calls[0].kwargs == comptes_calls[1].kwargs


def test_get_gridfs_returns_gridfs_for_the_database():
    client = make_client()
    with patch.object(
        database_module, "MongoClient", return_value=client
    ), patch.object(database_module, "GridFS") as mock_gridfs:
        fs = database_module.get_gridfs()

    mock_gridfs.assert_called_once_with(client._databases[DEFAULT_NAME])
    assert fs is mock_gridfs.return_value


def test_get_database_wraps_index_creation_errors_clearly():
    client = make_client()
    client[DEFAULT_NAME]["users"].create_index.side_effect = DuplicateKeyError(
        "E11000 duplicate key error"
    )
    with patch.object(database_module, "MongoClient", return_value=client):
        with pytest.raises(RuntimeError) as exc_info:
            database_module.get_database()

    message = str(exc_info.value)
    assert "index" in message.lower()
    assert "E11000" in message


def test_get_database_wraps_mongo_operation_failures_clearly():
    client = MagicMock(name="MongoClient")
    client.admin.command.side_effect = OperationFailure("not authorized")
    with patch.object(database_module, "MongoClient", return_value=client):
        with pytest.raises(RuntimeError) as exc_info:
            database_module.get_database()

    message = str(exc_info.value)
    assert "MongoDB" in message
    assert "MONGODB_URL" in message
    assert "not authorized" in message


def test_close_database_closes_client_and_allows_reconnect():
    client1 = make_client()
    client2 = make_client()
    with patch.object(
        database_module,
        "MongoClient",
        side_effect=[client1, client2],
    ) as mock_ctor:
        database_module.get_database()
        database_module.close_database()
        client1.close.assert_called_once()

        database_module.get_database()

    assert mock_ctor.call_count == 2
