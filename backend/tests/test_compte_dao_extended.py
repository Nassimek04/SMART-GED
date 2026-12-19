"""Tests étendus pour CompteDAO (update)."""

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


class TestCompteDAOExtended:
    def test_update_existing_compte(self):
        db, collection = make_db()
        compte = Compte(
            id="507f1f77bcf86cd799439011",
            user_id="user-001",
            password_hash="$argon2id$hash",
            actif=True,
        )

        dao = CompteDAO(db)
        result = dao.update(compte)

        assert result == compte
        collection.update_one.assert_called_once()
        call_args = collection.update_one.call_args
        assert call_args[0][0] == {"_id": ObjectId("507f1f77bcf86cd799439011")}
        assert "$set" in call_args[0][1]

    def test_update_invalid_id(self):
        db, collection = make_db()
        compte = Compte(
            user_id="user-001",
            password_hash="$argon2id$hash",
            actif=True,
        )  # pas d'id

        dao = CompteDAO(db)

        with pytest.raises(ValueError, match="ID compte invalide"):
            dao.update(compte)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])