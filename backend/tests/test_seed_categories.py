"""Tests pour scripts/seed_categories.py (seed idempotent, base mockée)."""

from unittest.mock import MagicMock, patch

from bson import ObjectId
from pymongo.database import Database
from pymongo.errors import DuplicateKeyError

from scripts.seed_categories import (
    DEFAULT_CATEGORIES,
    seed_categories,
    seed_category_names,
)


def make_db(existing_names=None):
    """Base mockée ; find_one renvoie un document si le nom existe."""
    db = MagicMock(spec=Database)
    collection = MagicMock()
    db.__getitem__.return_value = collection

    existing = {name.lower() for name in (existing_names or [])}

    def find_one(filter_arg, *args, **kwargs):
        if filter_arg.get("nom_normalise") in existing:
            return {"_id": ObjectId(), "nom_normalise": filter_arg["nom_normalise"]}
        return None

    collection.find_one.side_effect = find_one
    collection.insert_one.return_value = MagicMock(
        inserted_id=ObjectId("507f1f77bcf86cd799439001")
    )
    return db, collection


class TestSeedContent:
    def test_four_default_categories(self):
        names = seed_category_names()
        assert names == ["Facture", "Contrat", "CV", "Rapport"]

    def test_facture_metadata_fields(self):
        facture = next(c for c in DEFAULT_CATEGORIES if c["nom"] == "Facture")
        champs = {c["nom"]: c for c in facture["champs"]}
        assert set(champs) == {
            "numero_facture",
            "date_facture",
            "montant_total",
            "fournisseur",
        }
        assert champs["numero_facture"]["type"] == "texte"
        assert champs["numero_facture"]["requis"] is True
        assert champs["date_facture"]["type"] == "date"
        assert champs["montant_total"]["type"] == "nombre"
        assert champs["fournisseur"]["type"] == "texte"

    def test_contrat_metadata_fields(self):
        contrat = next(c for c in DEFAULT_CATEGORIES if c["nom"] == "Contrat")
        champs = {c["nom"]: c for c in contrat["champs"]}
        assert set(champs) == {
            "numero_contrat",
            "date_debut",
            "date_fin",
            "partie",
        }
        assert champs["date_debut"]["type"] == "date"
        assert champs["date_fin"]["type"] == "date"

    def test_cv_metadata_fields(self):
        cv = next(c for c in DEFAULT_CATEGORIES if c["nom"] == "CV")
        champs = {c["nom"]: c for c in cv["champs"]}
        assert set(champs) == {"candidat", "poste", "annees_experience"}
        assert champs["annees_experience"]["type"] == "nombre"

    def test_rapport_metadata_fields(self):
        rapport = next(c for c in DEFAULT_CATEGORIES if c["nom"] == "Rapport")
        champs = {c["nom"]: c for c in rapport["champs"]}
        assert set(champs) == {"titre", "auteur", "date_rapport"}
        assert champs["date_rapport"]["type"] == "date"

    def test_all_field_names_are_normalized(self):
        for category in DEFAULT_CATEGORIES:
            for champ in category["champs"]:
                assert champ["nom"] == champ["nom"].lower()
                assert " " not in champ["nom"]
                assert champ["nom"].replace("_", "").isalnum()

    def test_all_categories_active_by_default(self):
        for category in DEFAULT_CATEGORIES:
            assert category["actif"] is True


class TestSeedIdempotency:
    def test_creates_missing_categories(self):
        db, collection = make_db()

        result = seed_categories(db)

        assert collection.insert_one.call_count == 4
        assert len(result["created"]) == 4
        assert result["skipped"] == {}

    def test_second_run_creates_nothing(self):
        db, collection = make_db(existing_names=seed_category_names())

        result = seed_categories(db)

        collection.insert_one.assert_not_called()
        assert result["created"] == {}
        assert len(result["skipped"]) == 4

    def test_never_overwrites_existing_categories(self):
        db, collection = make_db(existing_names=seed_category_names())

        seed_categories(db)

        # Jamais de remplacement / modification des documents existants
        collection.replace_one.assert_not_called()
        collection.update_one.assert_not_called()
        collection.delete_one.assert_not_called()
        collection.delete_many.assert_not_called()

    def test_creates_only_missing_categories(self):
        db, collection = make_db(existing_names={"facture", "contrat"})

        result = seed_categories(db)

        assert collection.insert_one.call_count == 2
        assert set(result["created"]) == {"CV", "Rapport"}
        assert set(result["skipped"]) == {"Facture", "Contrat"}

    def test_concurrent_duplicate_is_skipped(self):
        db, collection = make_db()
        collection.insert_one.side_effect = DuplicateKeyError(
            "E11000 duplicate key error"
        )

        result = seed_categories(db)

        assert result["created"] == {}
        assert len(result["skipped"]) == 4

    def test_inserted_documents_have_required_fields(self):
        db, collection = make_db()

        seed_categories(db)

        docs = [
            call.args[0] for call in collection.insert_one.call_args_list
        ]
        assert len(docs) == 4
        for doc in docs:
            assert doc["nom"]
            assert doc["nom_normalise"] == doc["nom"].lower()
            assert doc["actif"] is True
            assert doc["date_creation"] is not None
            assert doc["date_modification"] is not None
            assert "password" not in doc
            assert "_id" not in doc or doc["_id"] is not None
