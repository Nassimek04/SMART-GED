from unittest.mock import MagicMock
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


class TestUserDAO:
    def test_find_by_email_found(self):
        db, collection = make_db()
        collection.find_one.return_value = {
            "_id": ObjectId("507f1f77bcf86cd799439011"),
            "nom": "Admin",
            "prenom": "SmartGED",
            "email": "admin@example.com",
            "role": "ADMIN",
            "date_creation": datetime.now(timezone.utc),
        }

        dao = UserDAO(db)
        user = dao.find_by_email("admin@example.com")

        assert user is not None
        assert isinstance(user, Admin)
        assert user.email == "admin@example.com"
        assert user.nom == "Admin"
        assert user.get_role() == UserRole.ADMIN
        collection.find_one.assert_called_once_with({"email": "admin@example.com"})

    def test_find_by_email_not_found(self):
        db, collection = make_db()
        collection.find_one.return_value = None

        dao = UserDAO(db)
        user = dao.find_by_email("nonexistent@example.com")

        assert user is None
        collection.find_one.assert_called_once_with({"email": "nonexistent@example.com"})

    def test_find_by_email_normalizes_case(self):
        db, collection = make_db()
        collection.find_one.return_value = {
            "_id": ObjectId("507f1f77bcf86cd799439011"),
            "nom": "Admin",
            "prenom": "SmartGED",
            "email": "admin@example.com",
            "role": "ADMIN",
            "date_creation": datetime.now(timezone.utc),
        }

        dao = UserDAO(db)
        user = dao.find_by_email("  ADMIN@EXAMPLE.COM  ")

        assert user is not None
        assert user.email == "admin@example.com"
        collection.find_one.assert_called_once_with({"email": "admin@example.com"})

    def test_find_by_id_found(self):
        db, collection = make_db()
        collection.find_one.return_value = {
            "_id": ObjectId("507f1f77bcf86cd799439011"),
            "nom": "Ged",
            "prenom": "User",
            "email": "ged@example.com",
            "role": "GED_USER",
            "date_creation": datetime.now(timezone.utc),
        }

        dao = UserDAO(db)
        user = dao.find_by_id("507f1f77bcf86cd799439011")

        assert user is not None
        assert isinstance(user, GedUser)
        assert user.email == "ged@example.com"
        assert user.get_role() == UserRole.GED_USER

    def test_find_by_id_not_found(self):
        db, collection = make_db()
        collection.find_one.return_value = None

        dao = UserDAO(db)
        user = dao.find_by_id("507f1f77bcf86cd799439011")

        assert user is None

    def test_find_by_id_invalid_objectid(self):
        db, collection = make_db()

        dao = UserDAO(db)
        user = dao.find_by_id("invalid-id")

        assert user is None
        collection.find_one.assert_not_called()

    def test_create_admin(self):
        db, collection = make_db()
        inserted_id = ObjectId("507f1f77bcf86cd799439011")
        collection.insert_one.return_value = MagicMock(inserted_id=inserted_id)

        dao = UserDAO(db)
        admin = Admin(
            nom="New",
            prenom="Admin",
            email="newadmin@example.com"
        )
        result = dao.create(admin)

        assert isinstance(result, Admin)
        assert result.id == str(inserted_id)
        assert result.email == "newadmin@example.com"
        collection.insert_one.assert_called_once()

        call_args = collection.insert_one.call_args[0][0]
        assert call_args["email"] == "newadmin@example.com"
        assert call_args["role"] == "ADMIN"
        assert "id" not in call_args

    def test_create_ged_user(self):
        db, collection = make_db()
        inserted_id = ObjectId("507f1f77bcf86cd799439012")
        collection.insert_one.return_value = MagicMock(inserted_id=inserted_id)

        dao = UserDAO(db)
        ged_user = GedUser(
            nom="New",
            prenom="GedUser",
            email="newged@example.com"
        )
        result = dao.create(ged_user)

        assert isinstance(result, GedUser)
        assert result.id == str(inserted_id)
        assert result.email == "newged@example.com"
        collection.insert_one.assert_called_once()

        call_args = collection.insert_one.call_args[0][0]
        assert call_args["email"] == "newged@example.com"
        assert call_args["role"] == "GED_USER"

    def test_create_duplicate_email_raises(self):
        db, collection = make_db()
        collection.insert_one.side_effect = DuplicateKeyError("E11000 duplicate key error")

        dao = UserDAO(db)
        admin = Admin(
            nom="New",
            prenom="Admin",
            email="existing@example.com"
        )

        with pytest.raises(DuplicateKeyError):
            dao.create(admin)

    def test_to_model_returns_none_for_none(self):
        db, collection = make_db()
        dao = UserDAO(db)

        result = dao._to_model(None)
        assert result is None