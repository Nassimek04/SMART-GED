from unittest.mock import MagicMock
from datetime import datetime, timezone

import pytest
from bson import ObjectId
from pymongo.database import Database
from pymongo.errors import DuplicateKeyError

from app.modules.comptes.dao import CompteDAO
from app.modules.comptes.model import Compte


def make_db():
    """Create a mock database with a comptes collection."""
    db = MagicMock(spec=Database)
    collection = MagicMock()
    db.__getitem__.return_value = collection
    return db, collection


class TestCompteDAO:
    def test_find_by_user_id_found(self):
        db, collection = make_db()
        collection.find_one.return_value = {
            "_id": ObjectId("507f1f77bcf86cd799439011"),
            "user_id": "user-001",
            "password_hash": "$argon2id$v=19$m=65536,t=3,p=4$hash",
            "actif": True,
            "date_creation": datetime.now(timezone.utc),
            "derniere_connexion": None,
        }

        dao = CompteDAO(db)
        compte = dao.find_by_user_id("user-001")

        assert compte is not None
        assert isinstance(compte, Compte)
        assert compte.user_id == "user-001"
        assert compte.actif is True
        collection.find_one.assert_called_once_with({"user_id": "user-001"})

    def test_find_by_user_id_not_found(self):
        db, collection = make_db()
        collection.find_one.return_value = None

        dao = CompteDAO(db)
        compte = dao.find_by_user_id("nonexistent-user")

        assert compte is None
        collection.find_one.assert_called_once_with({"user_id": "nonexistent-user"})

    def test_create_compte(self):
        db, collection = make_db()
        inserted_id = ObjectId("507f1f77bcf86cd799439011")
        collection.insert_one.return_value = MagicMock(inserted_id=inserted_id)

        dao = CompteDAO(db)
        compte = Compte(
            user_id="user-001",
            password_hash="$argon2id$v=19$m=65536,t=3,p=4$hash"
        )
        result = dao.create(compte)

        assert isinstance(result, Compte)
        assert result.id == str(inserted_id)
        assert result.user_id == "user-001"
        assert result.actif is True
        collection.insert_one.assert_called_once()

        call_args = collection.insert_one.call_args[0][0]
        assert call_args["user_id"] == "user-001"
        assert call_args["password_hash"] == "$argon2id$v=19$m=65536,t=3,p=4$hash"
        assert call_args["actif"] is True
        assert "id" not in call_args

    def test_create_compte_inactive(self):
        db, collection = make_db()
        inserted_id = ObjectId("507f1f77bcf86cd799439011")
        collection.insert_one.return_value = MagicMock(inserted_id=inserted_id)

        dao = CompteDAO(db)
        compte = Compte(
            user_id="user-001",
            password_hash="$argon2id$v=19$m=65536,t=3,p=4$hash",
            actif=False
        )
        result = dao.create(compte)

        assert result.actif is False
        call_args = collection.insert_one.call_args[0][0]
        assert call_args["actif"] is False

    def test_create_duplicate_user_id_raises(self):
        db, collection = make_db()
        collection.insert_one.side_effect = DuplicateKeyError("E11000 duplicate key error")

        dao = CompteDAO(db)
        compte = Compte(
            user_id="existing-user",
            password_hash="$argon2id$v=19$m=65536,t=3,p=4$hash"
        )

        with pytest.raises(DuplicateKeyError):
            dao.create(compte)

    def test_to_model_returns_none_for_none(self):
        db, collection = make_db()
        dao = CompteDAO(db)

        result = dao._to_model(None)
        assert result is None