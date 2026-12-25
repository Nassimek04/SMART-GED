"""Tests pour categories/service.py (service + DAO sur base mockée)."""

from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest
from bson import ObjectId
from pymongo.database import Database
from pymongo.errors import DuplicateKeyError

from app.modules.categories.service import CategoryService
from app.modules.categories.schema import CategoryCreate, CategoryUpdate
from app.modules.categories.exceptions import (
    CategoryNotFoundError,
    CategoryAlreadyExistsError,
)


VALID_ID = "507f1f77bcf86cd799439011"


@pytest.fixture
def db_and_collection():
    db = MagicMock(spec=Database)
    collection = MagicMock()
    db.__getitem__.return_value = collection
    with patch(
        "app.modules.categories.service.get_database", return_value=db
    ):
        yield db, collection


def make_doc(**overrides):
    doc = {
        "_id": ObjectId(VALID_ID),
        "nom": "Facture",
        "nom_normalise": "facture",
        "description": None,
        "couleur": "#3b82f6",
        "icone": None,
        "champs": [],
        "actif": True,
        "date_creation": datetime.now(timezone.utc),
        "date_modification": datetime.now(timezone.utc),
        "created_by": "admin-1",
        "updated_by": None,
    }
    doc.update(overrides)
    return doc


def base_create(**overrides):
    data = {"nom": "  Facture  "}
    data.update(overrides)
    return CategoryCreate(**data)


class TestCreateCategory:
    def test_creates_document_with_normalized_name(
        self, db_and_collection
    ):
        _, collection = db_and_collection
        collection.find_one.return_value = None
        collection.insert_one.return_value = MagicMock(
            inserted_id=ObjectId(VALID_ID)
        )

        service = CategoryService()
        response = service.create_category(base_create(), created_by="admin-1")

        # Recherche d'unicité sur le nom normalisé (insensible casse/espaces)
        collection.find_one.assert_called_once_with(
            {"nom_normalise": "facture"}
        )
        doc = collection.insert_one.call_args.args[0]
        assert doc["nom"] == "Facture"
        assert doc["nom_normalise"] == "facture"
        assert doc["actif"] is True
        assert doc["created_by"] == "admin-1"
        assert isinstance(doc["date_creation"], datetime)
        assert isinstance(doc["date_modification"], datetime)
        assert response.id == VALID_ID
        assert response.nom == "Facture"

    def test_duplicate_name_raises_conflict(self, db_and_collection):
        _, collection = db_and_collection
        collection.find_one.return_value = make_doc()

        service = CategoryService()
        with pytest.raises(CategoryAlreadyExistsError):
            service.create_category(base_create(nom="FACTURE"))

        collection.insert_one.assert_not_called()

    def test_duplicate_key_error_is_wrapped(self, db_and_collection):
        _, collection = db_and_collection
        collection.find_one.return_value = None
        collection.insert_one.side_effect = DuplicateKeyError(
            "E11000 duplicate key error"
        )

        service = CategoryService()
        with pytest.raises(CategoryAlreadyExistsError):
            service.create_category(base_create())

    def test_stores_dynamic_fields(self, db_and_collection):
        _, collection = db_and_collection
        collection.find_one.return_value = None
        collection.insert_one.return_value = MagicMock(
            inserted_id=ObjectId(VALID_ID)
        )

        service = CategoryService()
        service.create_category(
            base_create(
                champs=[
                    {
                        "nom": "Montant Total",
                        "libelle": "Montant total TTC",
                        "type": "nombre",
                        "requis": True,
                    },
                    {
                        "nom": "fournisseur",
                        "libelle": "Fournisseur",
                        "type": "texte",
                        "requis": False,
                        "options": [],
                    },
                ]
            ),
            created_by="admin-1",
        )

        doc = collection.insert_one.call_args.args[0]
        assert doc["champs"][0]["nom"] == "montant_total"
        assert doc["champs"][0]["type"] == "nombre"
        assert doc["champs"][0]["requis"] is True
        assert doc["champs"][1]["options"] == []


class TestGetCategory:
    def test_not_found_raises(self, db_and_collection):
        _, collection = db_and_collection
        collection.find_one.return_value = None

        service = CategoryService()
        with pytest.raises(CategoryNotFoundError):
            service.get_category(VALID_ID)

    def test_invalid_id_raises_not_found(self, db_and_collection):
        _, collection = db_and_collection

        service = CategoryService()
        with pytest.raises(CategoryNotFoundError):
            service.get_category("pas-un-object-id")

        collection.find_one.assert_not_called()

    def test_active_category_is_returned(self, db_and_collection):
        _, collection = db_and_collection
        collection.find_one.return_value = make_doc()

        service = CategoryService()
        response = service.get_category(VALID_ID)

        assert response.id == VALID_ID
        assert response.actif is True

    def test_inactive_hidden_without_include_inactive(
        self, db_and_collection
    ):
        _, collection = db_and_collection
        collection.find_one.return_value = make_doc(actif=False)

        service = CategoryService()
        with pytest.raises(CategoryNotFoundError):
            service.get_category(VALID_ID, include_inactive=False)

    def test_inactive_visible_with_include_inactive(
        self, db_and_collection
    ):
        _, collection = db_and_collection
        collection.find_one.return_value = make_doc(actif=False)

        service = CategoryService()
        response = service.get_category(VALID_ID, include_inactive=True)

        assert response.actif is False


class TestListCategories:
    def test_pagination_search_and_inactive_filter(self, db_and_collection):
        _, collection = db_and_collection
        collection.find.return_value = [make_doc()]
        collection.count_documents.return_value = 1

        service = CategoryService()
        result = service.list_categories(
            page=2, page_size=10, search="  fact  ", include_inactive=False
        )

        assert result.total == 1
        assert result.page == 2
        assert result.page_size == 10
        assert len(result.items) == 1
        assert result.items[0].nom == "Facture"

        filter_arg = collection.find.call_args.args[0]
        assert filter_arg == {
            "actif": True,
            "nom": {"$regex": "fact", "$options": "i"},
        }

    def test_include_inactive_passthrough(self, db_and_collection):
        _, collection = db_and_collection
        collection.find.return_value = []
        collection.count_documents.return_value = 0

        CategoryService().list_categories(include_inactive=True)

        assert collection.find.call_args.args[0] == {}
        assert collection.count_documents.call_args.args[0] == {}

    def test_blank_search_is_ignored(self, db_and_collection):
        _, collection = db_and_collection
        collection.find.return_value = []
        collection.count_documents.return_value = 0

        CategoryService().list_categories(search="   ")

        assert collection.find.call_args.args[0] == {"actif": True}

    def test_invalid_pagination_is_clamped(self, db_and_collection):
        _, collection = db_and_collection
        collection.find.return_value = []
        collection.count_documents.return_value = 0

        result = CategoryService().list_categories(
            page=0, page_size=9999
        )

        assert result.page == 1
        assert result.page_size == 20
        kwargs = collection.find.call_args.kwargs
        assert kwargs["skip"] == 0
        assert kwargs["limit"] == 20

    def test_never_exposes_nom_normalise(self, db_and_collection):
        _, collection = db_and_collection
        collection.find.return_value = [make_doc()]
        collection.count_documents.return_value = 1

        result = CategoryService().list_categories()

        dumped = result.items[0].model_dump()
        assert "nom_normalise" not in dumped


class TestUpdateCategory:
    def test_not_found_raises(self, db_and_collection):
        _, collection = db_and_collection
        collection.find_one.return_value = None

        with pytest.raises(CategoryNotFoundError):
            CategoryService().update_category(
                VALID_ID, CategoryUpdate(nom="Nouveau")
            )

    def test_updates_provided_fields_only(self, db_and_collection):
        _, collection = db_and_collection
        collection.find_one.return_value = make_doc()
        collection.find_one_and_update.side_effect = (
            lambda query, update, **kwargs: {**make_doc(), **update["$set"]}
        )

        service = CategoryService()
        service.update_category(
            VALID_ID,
            CategoryUpdate(actif=False),
            updated_by="admin-1",
        )

        set_fields = collection.find_one_and_update.call_args.args[1]["$set"]
        assert set_fields["pending_revision"]["fields"]["actif"] is False
        assert "nom" not in set_fields
        assert "description" not in set_fields
        assert isinstance(set_fields["date_modification"], datetime)
        assert set_fields["updated_by"] == "admin-1"

    def test_duplicate_name_raises_conflict(self, db_and_collection):
        _, collection = db_and_collection
        other_id = ObjectId("507f1f77bcf86cd799439099")
        collection.find_one.side_effect = [
            make_doc(),  # find_by_id
            make_doc(_id=other_id, nom="Autre"),  # find_by_nom_normalise
        ]

        with pytest.raises(CategoryAlreadyExistsError):
            CategoryService().update_category(
                VALID_ID, CategoryUpdate(nom="Contrat")
            )

        collection.find_one_and_update.assert_not_called()

    def test_renaming_to_own_name_is_allowed(self, db_and_collection):
        _, collection = db_and_collection
        collection.find_one.side_effect = [
            make_doc(),  # find_by_id
            make_doc(),  # find_by_nom_normalise (même document)
            make_doc(nom="Facture v2"),  # find_one après update
        ]
        collection.find_one_and_update.side_effect = (
            lambda query, update, **kwargs: {**make_doc(), **update["$set"]}
        )

        service = CategoryService()
        response = service.update_category(
            VALID_ID, CategoryUpdate(nom="  Facture v2  ")
        )

        assert response.nom == "Facture v2"
        set_fields = collection.find_one_and_update.call_args.args[1]["$set"]
        assert set_fields["nom_normalise"] == "facture v2"

    def test_updates_champs(self, db_and_collection):
        _, collection = db_and_collection
        collection.find_one.return_value = make_doc()
        collection.find_one_and_update.side_effect = (
            lambda query, update, **kwargs: {**make_doc(), **update["$set"]}
        )

        service = CategoryService()
        service.update_category(
            VALID_ID,
            CategoryUpdate(
                champs=[
                    {
                        "nom": "date_rapport",
                        "libelle": "Date du rapport",
                        "type": "date",
                        "requis": True,
                    }
                ]
            ),
        )

        set_fields = collection.find_one_and_update.call_args.args[1]["$set"]
        assert set_fields["pending_revision"]["fields"]["champs"] == [
            {
                "nom": "date_rapport",
                "libelle": "Date du rapport",
                "type": "date",
                "requis": True,
                "options": [],
            }
        ]


class TestSoftDelete:
    def test_not_found_raises(self, db_and_collection):
        _, collection = db_and_collection
        collection.find_one.return_value = None

        with pytest.raises(CategoryNotFoundError):
            CategoryService().soft_delete_category(VALID_ID)

        collection.update_one.assert_not_called()

    def test_soft_delete_keeps_document(self, db_and_collection):
        _, collection = db_and_collection
        collection.find_one.return_value = make_doc(
            actif=True,
            date_modification=datetime.now(timezone.utc),
        )
        collection.find_one_and_update.return_value = make_doc()

        service = CategoryService()
        service.soft_delete_category(VALID_ID)

        # Le document n'est jamais supprimé : uniquement actif=False
        collection.delete_one.assert_not_called()
        collection.delete_many.assert_not_called()
        call_args = collection.find_one_and_update.call_args
        assert call_args.args[0]["_id"] == ObjectId(VALID_ID)
        assert call_args.args[1]["$set"]["pending_revision"]["fields"]["actif"] is False
        assert isinstance(call_args.args[1]["$set"]["date_modification"], datetime)
