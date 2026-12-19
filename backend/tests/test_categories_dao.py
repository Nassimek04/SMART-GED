"""Tests pour categories/dao.py."""

from datetime import datetime, timezone
from unittest.mock import MagicMock

from bson import ObjectId
from pymongo.database import Database

from app.modules.categories.dao import CategoryDAO


VALID_ID = "507f1f77bcf86cd799439011"


def make_db():
    """Crée une base mockée avec une collection categories mockée."""
    db = MagicMock(spec=Database)
    collection = MagicMock()
    db.__getitem__.return_value = collection
    return db, collection


def make_doc(**overrides):
    doc = {
        "_id": ObjectId(VALID_ID),
        "nom": "Facture",
        "nom_normalise": "facture",
        "description": "Factures fournisseurs",
        "couleur": "#3b82f6",
        "icone": "receipt",
        "champs": [],
        "actif": True,
        "date_creation": datetime.now(timezone.utc),
        "date_modification": datetime.now(timezone.utc),
        "created_by": "admin-1",
        "updated_by": None,
    }
    doc.update(overrides)
    return doc


class TestFindById:
    def test_found(self):
        db, collection = make_db()
        doc = make_doc()
        collection.find_one.return_value = doc

        result = CategoryDAO(db).find_by_id(VALID_ID)

        assert result == doc
        collection.find_one.assert_called_once_with({"_id": ObjectId(VALID_ID)})

    def test_not_found(self):
        db, collection = make_db()
        collection.find_one.return_value = None

        assert CategoryDAO(db).find_by_id(VALID_ID) is None

    def test_invalid_id_returns_none(self):
        db, collection = make_db()

        assert CategoryDAO(db).find_by_id("pas-un-object-id") is None
        collection.find_one.assert_not_called()

    def test_empty_id_returns_none(self):
        db, collection = make_db()

        assert CategoryDAO(db).find_by_id("") is None
        collection.find_one.assert_not_called()

    def test_none_id_returns_none(self):
        db, collection = make_db()

        assert CategoryDAO(db).find_by_id(None) is None
        collection.find_one.assert_not_called()


class TestFindByNomNormalise:
    def test_found(self):
        db, collection = make_db()
        doc = make_doc()
        collection.find_one.return_value = doc

        result = CategoryDAO(db).find_by_nom_normalise("facture")

        assert result == doc
        collection.find_one.assert_called_once_with({"nom_normalise": "facture"})

    def test_not_found(self):
        db, collection = make_db()
        collection.find_one.return_value = None

        assert CategoryDAO(db).find_by_nom_normalise("inconnu") is None


class TestList:
    def test_default_filter_excludes_inactive(self):
        db, collection = make_db()
        collection.find.return_value = []

        CategoryDAO(db).list(skip=0, limit=20)

        filter_arg = collection.find.call_args.args[0]
        assert filter_arg == {"actif": True}

    def test_include_inactive_removes_actif_filter(self):
        db, collection = make_db()
        collection.find.return_value = []

        CategoryDAO(db).list(skip=0, limit=20, include_inactive=True)

        filter_arg = collection.find.call_args.args[0]
        assert "actif" not in filter_arg

    def test_search_by_name_case_insensitive_and_escaped(self):
        db, collection = make_db()
        collection.find.return_value = []

        CategoryDAO(db).list(skip=0, limit=20, search="fact. (A)")

        filter_arg = collection.find.call_args.args[0]
        assert filter_arg["actif"] is True
        assert filter_arg["nom"]["$options"] == "i"
        pattern = filter_arg["nom"]["$regex"]
        # Les caractères spéciaux sont échappés (recherche littérale)
        assert r"\." in pattern
        # Le motif compile et correspond bien à la recherche d'origine
        import re as _re

        compiled = _re.compile(pattern, _re.IGNORECASE)
        assert compiled.search("Fact. (A)") is not None
        assert compiled.search("Facture") is None

    def test_no_search_adds_no_nom_filter(self):
        db, collection = make_db()
        collection.find.return_value = []

        CategoryDAO(db).list(skip=0, limit=20)

        assert "nom" not in collection.find.call_args.args[0]

    def test_stable_sort_and_pagination(self):
        db, collection = make_db()
        collection.find.return_value = []

        CategoryDAO(db).list(skip=40, limit=20)

        kwargs = collection.find.call_args.kwargs
        assert kwargs["skip"] == 40
        assert kwargs["limit"] == 20
        assert kwargs["sort"] == [("nom_normalise", 1), ("_id", 1)]

    def test_returns_documents(self):
        db, collection = make_db()
        docs = [make_doc(), make_doc(nom="Contrat", nom_normalise="contrat")]
        collection.find.return_value = docs

        result = CategoryDAO(db).list(skip=0, limit=20)

        assert result == docs


class TestCount:
    def test_count_uses_same_filter(self):
        db, collection = make_db()
        collection.count_documents.return_value = 3

        total = CategoryDAO(db).count(search="fact")

        assert total == 3
        filter_arg = collection.count_documents.call_args.args[0]
        assert filter_arg == {
            "actif": True,
            "nom": {"$regex": r"fact", "$options": "i"},
        }

    def test_count_include_inactive(self):
        db, collection = make_db()
        collection.count_documents.return_value = 5

        total = CategoryDAO(db).count(include_inactive=True)

        assert total == 5
        assert collection.count_documents.call_args.args[0] == {}


class TestUpdate:
    def test_update_sets_fields_and_returns_document(self):
        db, collection = make_db()
        now = datetime.now(timezone.utc)
        updated = make_doc(nom="Factures", date_modification=now)
        collection.find_one.return_value = updated

        result = CategoryDAO(db).update(
            VALID_ID, {"nom": "Factures", "date_modification": now}
        )

        assert result == updated
        collection.update_one.assert_called_once_with(
            {"_id": ObjectId(VALID_ID)},
            {"$set": {"nom": "Factures", "date_modification": now}},
        )

    def test_update_invalid_id_returns_none(self):
        db, collection = make_db()

        assert CategoryDAO(db).update("bad-id", {"nom": "X"}) is None
        collection.update_one.assert_not_called()

    def test_update_missing_document_returns_none(self):
        db, collection = make_db()
        collection.find_one.return_value = None

        assert CategoryDAO(db).update(VALID_ID, {"nom": "X"}) is None


class TestSoftDelete:
    def test_soft_delete_sets_actif_false(self):
        db, collection = make_db()
        now = datetime.now(timezone.utc)
        deleted = make_doc(actif=False, date_modification=now)
        collection.find_one.return_value = deleted

        result = CategoryDAO(db).soft_delete(VALID_ID, now)

        assert result == deleted
        collection.update_one.assert_called_once_with(
            {"_id": ObjectId(VALID_ID)},
            {"$set": {"actif": False, "date_modification": now}},
        )

    def test_soft_delete_invalid_id_returns_none(self):
        db, collection = make_db()

        assert CategoryDAO(db).soft_delete("bad-id", datetime.now(timezone.utc)) is None
        collection.update_one.assert_not_called()

    def test_soft_delete_missing_document_returns_none(self):
        db, collection = make_db()
        collection.find_one.return_value = None

        assert (
            CategoryDAO(db).soft_delete(VALID_ID, datetime.now(timezone.utc)) is None
        )
