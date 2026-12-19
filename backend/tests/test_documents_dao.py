"""Tests pour documents/dao.py."""

from datetime import datetime, timezone
from unittest.mock import MagicMock

from bson import ObjectId
from pymongo import ASCENDING, DESCENDING
from pymongo.database import Database

from app.modules.documents.dao import (
    DocumentDAO,
    DocumentVersionDAO,
)


VALID_ID = "507f1f77bcf86cd799439011"


class _CollectionStore(dict):
    """Dict auto-créant une collection mock à la première requête."""

    def __missing__(self, key):
        value = MagicMock(name=key)
        self[key] = value
        return value


def make_db(collections=None):
    """Base mockée : retournement de collection par nom."""
    db = MagicMock(spec=Database)
    store = _CollectionStore(collections or {})

    def getitem(name):
        return store[name]

    db.__getitem__.side_effect = getitem
    db._collections = store
    return db


def make_doc(**overrides):
    doc = {
        "_id": ObjectId(VALID_ID),
        "titre": "Facture fournisseur",
        "description": None,
        "category_id": None,
        "owner_id": "user-1",
        "metadata": {},
        "statut": "actif",
        "current_version": 1,
        "date_creation": datetime.now(timezone.utc),
        "date_modification": datetime.now(timezone.utc),
        "created_by": "user-1",
        "updated_by": None,
        "deleted_at": None,
        "deleted_by": None,
    }
    doc.update(overrides)
    return doc


class TestDocumentFindById:
    def test_found(self):
        db = make_db()
        coll = db._collections["documents"]
        doc = make_doc()
        coll.find_one.return_value = doc

        result = DocumentDAO(db).find_by_id(VALID_ID)

        assert result == doc
        coll.find_one.assert_called_once_with(
            {"_id": ObjectId(VALID_ID)}
        )

    def test_not_found(self):
        db = make_db()
        coll = db._collections["documents"]
        coll.find_one.return_value = None

        assert DocumentDAO(db).find_by_id(VALID_ID) is None

    def test_invalid_id_returns_none(self):
        db = make_db()
        coll = db._collections["documents"]

        assert DocumentDAO(db).find_by_id("pas-un-id") is None
        coll.find_one.assert_not_called()

    def test_none_id_returns_none(self):
        db = make_db()
        coll = db._collections["documents"]

        assert DocumentDAO(db).find_by_id(None) is None
        coll.find_one.assert_not_called()


class TestDocumentCreate:
    def test_sets_inserted_id(self):
        db = make_db()
        coll = db._collections["documents"]
        coll.insert_one.return_value = MagicMock(
            inserted_id=ObjectId(VALID_ID)
        )
        doc = {"titre": "X"}

        DocumentDAO(db).create(doc)

        assert doc["_id"] == ObjectId(VALID_ID)

    def test_keeps_existing_id(self):
        db = make_db()
        coll = db._collections["documents"]
        existing = ObjectId(VALID_ID)
        coll.insert_one.return_value = MagicMock(inserted_id=existing)
        doc = {"_id": existing, "titre": "X"}

        DocumentDAO(db).create(doc)

        assert doc["_id"] == existing


class TestDocumentList:
    def _list(self, **kwargs):
        db = make_db()
        coll = db._collections["documents"]
        coll.find.return_value = []
        DocumentDAO(db).list(**kwargs)
        return coll.find.call_args

    def test_default_filter_hides_deleted(self):
        args, kwargs = self._list()
        assert args[0] == {"statut": "actif"}
        assert kwargs["sort"] == [
            ("date_creation", DESCENDING),
            ("_id", DESCENDING),
        ]

    def test_include_deleted_removes_statut_filter(self):
        args, _ = self._list(include_deleted=True)
        assert "statut" not in args[0]

    def test_owner_and_category_filters(self):
        args, _ = self._list(owner_id="user-1", category_id="cat-1")
        assert args[0]["owner_id"] == "user-1"
        assert args[0]["category_id"] == "cat-1"

    def test_search_on_titre_or_version_filename(self):
        args, _ = self._list(
            search="fac",
            search_version_ids=[ObjectId(VALID_ID)],
        )
        query = args[0]
        assert query["statut"] == "actif"
        assert "$or" in query
        clauses = query["$or"]
        assert clauses[0]["titre"]["$regex"] == "fac"
        assert clauses[0]["titre"]["$options"] == "i"
        assert clauses[1]["_id"] == {"$in": [ObjectId(VALID_ID)]}

    def test_search_without_version_matches(self):
        args, _ = self._list(search="fac", search_version_ids=[])
        # Aucun fichier ne correspond → le filtre _id ne matche rien
        assert args[0]["$or"][1]["_id"] == {"$in": []}

    def test_pagination_and_sort(self):
        args, kwargs = self._list(skip=20, limit=10)
        assert kwargs["skip"] == 20
        assert kwargs["limit"] == 10


class TestDocumentCount:
    def test_count_uses_same_filter(self):
        db = make_db()
        coll = db._collections["documents"]
        coll.count_documents.return_value = 3

        total = DocumentDAO(db).count(owner_id="user-1")

        assert total == 3
        coll.count_documents.assert_called_once_with(
            {"statut": "actif", "owner_id": "user-1"}
        )


class TestDocumentUpdate:
    def test_update_sets_fields(self):
        db = make_db()
        coll = db._collections["documents"]
        coll.find_one.return_value = make_doc(titre="Nouveau")

        result = DocumentDAO(db).update(
            VALID_ID, {"titre": "Nouveau"}
        )

        coll.update_one.assert_called_once_with(
            {"_id": ObjectId(VALID_ID)}, {"$set": {"titre": "Nouveau"}}
        )
        assert result["titre"] == "Nouveau"

    def test_invalid_id_returns_none(self):
        db = make_db()
        coll = db._collections["documents"]

        assert DocumentDAO(db).update("bad", {"titre": "X"}) is None
        coll.update_one.assert_not_called()


class TestDocumentSoftDelete:
    def test_sets_statut_and_audit_fields(self):
        db = make_db()
        coll = db._collections["documents"]
        when = datetime.now(timezone.utc)
        coll.find_one.return_value = make_doc(statut="supprime")

        DocumentDAO(db).soft_delete(
            VALID_ID,
            deleted_at=when,
            deleted_by="admin-1",
            date_modification=when,
        )

        query, update = coll.update_one.call_args.args
        assert query == {"_id": ObjectId(VALID_ID)}
        sets = update["$set"]
        assert sets["statut"] == "supprime"
        assert sets["deleted_at"] == when
        assert sets["deleted_by"] == "admin-1"

    def test_physical_delete_for_compensation(self):
        db = make_db()
        coll = db._collections["documents"]

        DocumentDAO(db).delete(VALID_ID)

        coll.delete_one.assert_called_once_with(
            {"_id": ObjectId(VALID_ID)}
        )


class TestVersionDAO:
    def test_create_sets_id(self):
        db = make_db()
        coll = db._collections["document_versions"]
        coll.insert_one.return_value = MagicMock(
            inserted_id=ObjectId(VALID_ID)
        )
        doc = {"version": 1}

        DocumentVersionDAO(db).create(doc)

        assert doc["_id"] == ObjectId(VALID_ID)

    def test_find_by_document_and_version(self):
        db = make_db()
        coll = db._collections["document_versions"]
        coll.find_one.return_value = {"version": 2}

        result = DocumentVersionDAO(db).find(VALID_ID, 2)

        assert result == {"version": 2}
        coll.find_one.assert_called_once_with(
            {"document_id": ObjectId(VALID_ID), "version": 2}
        )

    def test_find_invalid_id_returns_none(self):
        db = make_db()
        coll = db._collections["document_versions"]

        assert DocumentVersionDAO(db).find("bad", 1) is None
        coll.find_one.assert_not_called()

    def test_list_by_document_sorted_desc(self):
        db = make_db()
        coll = db._collections["document_versions"]
        coll.find.return_value = []

        DocumentVersionDAO(db).list_by_document(VALID_ID)

        args, kwargs = coll.find.call_args
        assert args[0] == {"document_id": ObjectId(VALID_ID)}
        assert kwargs["sort"] == [("version", DESCENDING)]

    def test_document_ids_matching_filename(self):
        db = make_db()
        coll = db._collections["document_versions"]
        pattern = {"$regex": "fac", "$options": "i"}
        coll.distinct.return_value = [ObjectId(VALID_ID)]

        result = DocumentVersionDAO(db).document_ids_matching_filename(
            pattern
        )

        assert result == [ObjectId(VALID_ID)]
        coll.distinct.assert_called_once_with(
            "document_id", {"filename": pattern}
        )

    def test_delete_invalid_id_is_noop(self):
        db = make_db()
        coll = db._collections["document_versions"]

        DocumentVersionDAO(db).delete(None)

        coll.delete_one.assert_not_called()
