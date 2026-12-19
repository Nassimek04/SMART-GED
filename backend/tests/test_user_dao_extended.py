"""Tests étendus pour UserDAO (list, count, update)."""

from unittest.mock import MagicMock, AsyncMock
from datetime import datetime, timezone

import pytest
from bson import ObjectId
from pymongo.database import Database
from pymongo.errors import DuplicateKeyError

from app.modules.users.dao import UserDAO
from app.modules.users.model import Admin, GedUser, UserRole


def make_db():
    """Create a mock database with a users collection."""
    db = MagicMock(spec=Database)
    collection = MagicMock()
    db.__getitem__.return_value = collection
    return db, collection


def make_cursor(documents):
    """Crée un mock cursor qui supporte skip/limit et iteration."""
    mock_cursor = MagicMock()
    # skip et limit retournent le même cursor (chainable)
    mock_cursor.skip.return_value = mock_cursor
    mock_cursor.limit.return_value = mock_cursor
    # Iteration
    mock_cursor.__iter__ = lambda self: iter(documents)
    return mock_cursor


class TestUserDAOExtended:
    def test_list_empty(self):
        db, collection = make_db()
        collection.find.return_value = make_cursor([])

        dao = UserDAO(db)
        users = dao.list()

        assert users == []
        collection.find.assert_called_once()

    def test_list_with_users(self):
        db, collection = make_db()
        admin_doc = {
            "_id": ObjectId("507f1f77bcf86cd799439011"),
            "nom": "Admin",
            "prenom": "SmartGED",
            "email": "admin@example.com",
            "role": "ADMIN",
            "date_creation": datetime.now(timezone.utc),
        }
        ged_doc = {
            "_id": ObjectId("507f1f77bcf86cd799439012"),
            "nom": "Ged",
            "prenom": "User",
            "email": "ged@example.com",
            "role": "GED_USER",
            "date_creation": datetime.now(timezone.utc),
        }
        collection.find.return_value = make_cursor([admin_doc, ged_doc])

        dao = UserDAO(db)
        users = dao.list()

        assert len(users) == 2
        assert isinstance(users[0], Admin)
        assert isinstance(users[1], GedUser)

    def test_list_with_pagination(self):
        db, collection = make_db()
        mock_cursor = make_cursor([])
        collection.find.return_value = mock_cursor

        dao = UserDAO(db)
        users = dao.list(skip=10, limit=5)

        assert users == []
        # Vérifier skip et limit
        collection.find.assert_called_once()
        mock_cursor.skip.assert_called_once_with(10)
        mock_cursor.limit.assert_called_once_with(5)

    def test_count(self):
        db, collection = make_db()
        collection.count_documents.return_value = 42

        dao = UserDAO(db)
        count = dao.count()

        assert count == 42
        collection.count_documents.assert_called_once_with({})

    def test_update_existing_user(self):
        db, collection = make_db()
        admin = Admin(
            id="507f1f77bcf86cd799439011",
            nom="Admin",
            prenom="SmartGED",
            email="admin@example.com",
        )

        dao = UserDAO(db)
        result = dao.update(admin)

        assert result == admin
        collection.update_one.assert_called_once()
        call_args = collection.update_one.call_args
        assert call_args[0][0] == {"_id": ObjectId("507f1f77bcf86cd799439011")}
        assert "$set" in call_args[0][1]

    def test_update_invalid_id(self):
        db, collection = make_db()
        admin = Admin(
            nom="Admin",
            prenom="SmartGED",
            email="admin@example.com",
        )  # pas d'id

        dao = UserDAO(db)

        with pytest.raises(ValueError, match="ID utilisateur invalide"):
            dao.update(admin)

    def test_update_invalid_objectid(self):
        db, collection = make_db()
        admin = Admin(
            id="invalid-id",
            nom="Admin",
            prenom="SmartGED",
            email="admin@example.com",
        )

        dao = UserDAO(db)

        with pytest.raises(ValueError, match="ID utilisateur invalide"):
            dao.update(admin)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])