"""Tests pour analysis/service.py (Sprint 4) — service + DAO + GridFS mocké."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from bson import ObjectId
from pymongo.database import Database

from app.modules.analysis import ocr as ocr_module
from app.modules.analysis.exceptions import (
    AnalysisInProgressError,
    AnalysisNoSuggestionError,
    AnalysisNotFoundError,
    OCRUnavailableError,
    UnsupportedAnalysisFormatError,
)
from app.modules.analysis.model import (
    ERREUR_FILE_UNREADABLE,
    ERREUR_NO_TEXT,
    ERREUR_OCR_UNAVAILABLE,
    STATUT_COMPLETED,
    STATUT_FAILED,
)
from app.modules.analysis.schema import ApplySuggestionRequest
from app.modules.analysis.service import AnalysisService
from app.modules.documents.exceptions import (
    DocumentNotFoundError,
    DocumentVersionNotFoundError,
    MetadataValidationError,
)
from app.modules.users.model import Admin, GedUser

VALID_ID = "507f1f77bcf86cd799439011"

FACTURE_TEXT = (
    "Facture N° FAC-2024-007 du 15/03/2024. Fournisseur : Atlas "
    "Services. Montant total TTC : 12 500,00 MAD. TVA 20 %. Contact : "
    "facture@atlas.ma. Paiement a 30 jours, echeance le 2024-04-15. "
    "Ce document decrit la facture et son reglement attendu."
)

FACTURE_ROW = {
    "_id": ObjectId("507f1f77bcf86cd799439099"),
    "nom": "Facture",
    "nom_normalise": "facture",
    "description": "Factures fournisseurs",
    "couleur": None,
    "icone": None,
    "champs": [
        {"nom": "numero_facture", "libelle": "Numero de facture",
         "type": "texte", "requis": True, "options": []},
        {"nom": "date_facture", "libelle": "Date de facture",
         "type": "date", "requis": True, "options": []},
        {"nom": "montant_total", "libelle": "Montant total TTC",
         "type": "nombre", "requis": True, "options": []},
        {"nom": "fournisseur", "libelle": "Fournisseur",
         "type": "texte", "requis": False, "options": []},
    ],
    "actif": True,
    "date_creation": datetime(2024, 1, 1, tzinfo=timezone.utc),
    "date_modification": datetime(2024, 1, 1, tzinfo=timezone.utc),
}


class FakeGridFS:
    """GridFS en lecture seule pour l'analyse (aucun disque)."""

    def __init__(self, data: bytes = FACTURE_TEXT.encode("utf-8")):
        self.data = data
        self.get_calls = []
        self.fail_get = False
        self.delete_calls = []

    def get(self, file_id):
        self.get_calls.append(file_id)
        if self.fail_get:
            raise RuntimeError("panne lecture")
        return SimpleNamespace(read=lambda: self.data)

    def delete(self, file_id):
        self.delete_calls.append(file_id)


@pytest.fixture
def env():
    db = MagicMock(spec=Database)
    store: dict = {}

    def getitem(name):
        if name not in store:
            store[name] = MagicMock(name=name)
        return store[name]

    db.__getitem__.side_effect = getitem
    fs = FakeGridFS()
    with patch(
        "app.modules.analysis.service.get_database", return_value=db
    ), patch(
        "app.modules.analysis.service.get_gridfs", return_value=fs
    ):
        yield SimpleNamespace(
            db=db,
            docs=store.setdefault("documents", MagicMock()),
            vers=store.setdefault("document_versions", MagicMock()),
            cats=store.setdefault("categories", MagicMock()),
            analyses=store.setdefault("document_analyses", MagicMock()),
            fs=fs,
        )


def make_ged_user(user_id="ged-001"):
    return GedUser(
        id=user_id, nom="User", prenom="GED", email=f"{user_id}@example.com"
    )


def make_admin():
    return Admin(
        id="admin-001", nom="Admin", prenom="Test", email="admin@example.com"
    )


def seed_document(
    env,
    owner_id="ged-001",
    statut="actif",
    metadata=None,
    category_id=None,
):
    doc = {
        "_id": ObjectId(VALID_ID),
        "titre": "Facture fournisseur",
        "description": None,
        "category_id": category_id,
        "owner_id": owner_id,
        "metadata": metadata or {},
        "statut": statut,
        "current_version": 1,
        "date_creation": datetime(2024, 1, 1, tzinfo=timezone.utc),
        "date_modification": datetime(2024, 1, 1, tzinfo=timezone.utc),
        "created_by": owner_id,
        "updated_by": None,
        "deleted_at": None,
        "deleted_by": None,
    }
    env.docs.find_one.return_value = doc
    return doc


def seed_version(env, filename="note.txt", content_type="text/plain"):
    version = {
        "_id": ObjectId(),
        "document_id": ObjectId(VALID_ID),
        "version": 1,
        "file_id": ObjectId(),
        "filename": filename,
        "content_type": content_type,
        "size": len(FACTURE_TEXT),
        "sha256": "a" * 64,
        "commentaire": None,
        "uploaded_by": "ged-001",
        "date_creation": datetime(2024, 1, 1, tzinfo=timezone.utc),
    }
    env.vers.find_one.return_value = version
    return version


def seed_categories(env):
    # CategoryDAO est reel : find_by_id -> collection.find_one et
    # list -> collection.find (curseur iterable).
    env.cats.find.return_value = [FACTURE_ROW]
    env.cats.find_one.return_value = FACTURE_ROW
    env.cats.find_one_and_update.side_effect = lambda *args, **kwargs: env.cats.find_one.return_value


def simulate_analysis_store(env, base=None):
    """Mimique Mongo : ``$set`` appliqué sur les lectures suivantes.

    La première lecture renvoie ``None`` (création) : ``date_creation``
    n'est donc persistée qu'à la création, jamais à la relance.
    """
    applied: dict = {}
    written = {"done": False}
    base_doc = dict(
        base
        or {
            "_id": ObjectId(),
            "document_id": ObjectId(VALID_ID),
            "version": 1,
            "file_id": ObjectId(),
            "filename": "note.txt",
            "content_type": "text/plain",
            "date_creation": datetime(2024, 1, 2, tzinfo=timezone.utc),
        }
    )

    def fake_update(query, update, *args, **kwargs):
        applied.update(update.get("$set", {}))
        written["done"] = True

    def fake_find(*args, **kwargs):
        if not written["done"]:
            return None
        doc = dict(base_doc)
        doc.update(applied)
        return doc

    env.analyses.update_one.side_effect = fake_update
    env.analyses.find_one.side_effect = fake_find
    return applied


def stored_analysis(overrides=None):
    doc = {
        "_id": ObjectId(),
        "document_id": ObjectId(VALID_ID),
        "version": 1,
        "file_id": ObjectId(),
        "filename": "note.txt",
        "content_type": "text/plain",
        "statut": STATUT_COMPLETED,
        "extraction_method": "native_text",
        "ocr_used": False,
        "ocr_language": None,
        "texte_extrait": FACTURE_TEXT,
        "texte_tronque": False,
        "text_length": len(FACTURE_TEXT),
        "langue_detectee": "fr",
        "predicted_category_id": str(FACTURE_ROW["_id"]),
        "predicted_category_name": "Facture",
        "classification_confidence": 0.82,
        "classification_candidates": [
            {"category_id": str(FACTURE_ROW["_id"]),
             "category_name": "Facture", "score": 19,
             "confidence": 0.82, "matched_terms": ["facture"]}
        ],
        "resume": "Resume de la facture.",
        "mots_cles": ["facture", "montant"],
        "entites": {"dates": ["2024-03-15"], "montants": ["12 500,00 MAD"],
                    "emails": [], "telephones": [], "numeros": [],
                    "pourcentages": []},
        "suggested_metadata": {},
        "error_code": None,
        "error_message": None,
        "analyzed_by": "ged-001",
        "date_creation": datetime(2024, 1, 2, tzinfo=timezone.utc),
        "date_modification": datetime(2024, 1, 2, tzinfo=timezone.utc),
        "date_analyse": datetime(2024, 1, 2, tzinfo=timezone.utc),
    }
    doc.update(overrides or {})
    return doc


# ---------------------------------------------------------------------------
# run_analysis
# ---------------------------------------------------------------------------


class TestRunAnalysis:
    def test_completes_on_txt(self, env):
        seed_document(env)
        seed_version(env)
        seed_categories(env)
        simulate_analysis_store(env)

        analysis = AnalysisService().run_analysis(
            VALID_ID, make_ged_user()
        )

        assert analysis.statut == STATUT_COMPLETED
        assert "Facture N" in analysis.texte_extrait
        assert analysis.predicted_category_name == "Facture"
        assert analysis.langue_detectee == "fr"
        assert analysis.error_code is None

    def test_unique_per_version_no_duplicate(self, env):
        seed_document(env)
        seed_version(env)
        seed_categories(env)
        applied = simulate_analysis_store(env)
        service = AnalysisService()

        first = service.run_analysis(VALID_ID, make_ged_user())
        second = service.run_analysis(VALID_ID, make_ged_user())

        assert first.id == second.id
        assert env.analyses.update_one.call_count >= 2
        filters = [
            call.args[0] for call in env.analyses.update_one.call_args_list
        ]
        # Même filtre unique (document_id, version) à chaque écriture.
        assert all(f == filters[0] for f in filters)
        assert filters[0] == {
            "document_id": ObjectId(VALID_ID),
            "version": 1,
        }
        assert all(
            call.kwargs.get("upsert") is True
            for call in env.analyses.update_one.call_args_list
        )
        # Pas d'insertion séparée : la relance met à jour.
        env.analyses.insert_one.assert_not_called()
        # date_creation n'est écrite qu'à la création (1re écriture).
        sets = [
            call.args[1]["$set"]
            for call in env.analyses.update_one.call_args_list
        ]
        assert sum("date_creation" in s for s in sets) == 1
        assert "date_creation" in sets[0]

    def test_recent_processing_returns_409(self, env):
        seed_document(env)
        seed_version(env)
        env.analyses.find_one.return_value = stored_analysis(
            {
                "statut": "processing",
                "date_modification": datetime.now(timezone.utc),
            }
        )

        with pytest.raises(AnalysisInProgressError):
            AnalysisService().run_analysis(VALID_ID, make_ged_user())

        env.analyses.update_one.assert_not_called()

    def test_stale_processing_allows_relaunch(self, env):
        seed_document(env)
        seed_version(env)
        seed_categories(env)
        applied = simulate_analysis_store(env)
        # Le verrou 409 voit un « processing » ancien : la relance doit
        # rester autorisée, puis l'état final remplacer l'ancien état.
        stale = stored_analysis(
            {
                "statut": "processing",
                "date_modification": datetime.now(timezone.utc)
                - timedelta(hours=2),
            }
        )
        real_find = env.analyses.find_one.side_effect

        def find_with_stale(*args, **kwargs):
            if not applied:
                return dict(stale)
            return real_find(*args, **kwargs)

        env.analyses.find_one.side_effect = find_with_stale

        analysis = AnalysisService().run_analysis(
            VALID_ID, make_ged_user()
        )

        assert analysis is not None
        assert analysis.statut == STATUT_COMPLETED
        env.analyses.update_one.assert_called()

    def test_unsupported_extension_415_without_persistence(self, env):
        seed_document(env)
        seed_version(env, filename="archive.zip")

        with pytest.raises(UnsupportedAnalysisFormatError):
            AnalysisService().run_analysis(VALID_ID, make_ged_user())

        env.analyses.update_one.assert_not_called()

    def test_ocr_unavailable_persists_failure_then_503(self, env):
        seed_document(env)
        seed_version(env, filename="scan.png", content_type="image/png")
        applied = simulate_analysis_store(env)
        env.fs.data = b"png-bytes"

        with patch.object(ocr_module, "pytesseract", None):
            with pytest.raises(OCRUnavailableError) as exc:
                AnalysisService().run_analysis(
                    VALID_ID, make_ged_user()
                )

        assert "OCR indisponible" in str(exc.value)
        assert applied["statut"] == STATUT_FAILED
        assert applied["error_code"] == ERREUR_OCR_UNAVAILABLE

    def test_empty_file_returns_failed_analysis(self, env):
        seed_document(env)
        seed_version(env)
        seed_categories(env)
        applied = simulate_analysis_store(env)
        env.fs.data = b"   "

        analysis = AnalysisService().run_analysis(
            VALID_ID, make_ged_user()
        )

        assert analysis.statut == STATUT_FAILED
        assert applied["error_code"] == ERREUR_NO_TEXT
        assert analysis.texte_extrait is None

    def test_unreadable_file_returns_failed_analysis(self, env):
        seed_document(env)
        seed_version(env)
        seed_categories(env)
        applied = simulate_analysis_store(env)
        env.fs.fail_get = True

        analysis = AnalysisService().run_analysis(
            VALID_ID, make_ged_user()
        )

        assert analysis.statut == STATUT_FAILED
        assert applied["error_code"] == ERREUR_FILE_UNREADABLE

    def test_failure_never_touches_document_versions_nor_gridfs(self, env):
        seed_document(env)
        seed_version(env)
        seed_categories(env)
        simulate_analysis_store(env)
        env.fs.data = b"   "  # échec d'extraction

        AnalysisService().run_analysis(VALID_ID, make_ged_user())

        env.docs.update_one.assert_not_called()
        env.vers.update_one.assert_not_called()
        env.fs.delete_calls == []
        assert env.fs.delete_calls == []


# ---------------------------------------------------------------------------
# Propriété / isolation (404 jamais 403)
# ---------------------------------------------------------------------------


class TestOwnership:
    def test_other_user_document_is_404(self, env):
        seed_document(env, owner_id="someone-else")
        seed_version(env)

        with pytest.raises(DocumentNotFoundError):
            AnalysisService().run_analysis(VALID_ID, make_ged_user())

        env.analyses.update_one.assert_not_called()

    def test_admin_can_analyze_ged_user_document(self, env):
        seed_document(env, owner_id="ged-001")
        seed_version(env)
        seed_categories(env)
        simulate_analysis_store(env)

        analysis = AnalysisService().run_analysis(VALID_ID, make_admin())

        assert analysis.statut == STATUT_COMPLETED

    def test_deleted_document_404_for_ged_user(self, env):
        seed_document(env, statut="supprime")
        seed_version(env)

        with pytest.raises(DocumentNotFoundError):
            AnalysisService().run_analysis(VALID_ID, make_ged_user())

    def test_missing_version_is_404(self, env):
        seed_document(env)
        env.vers.find_one.return_value = None

        with pytest.raises(DocumentVersionNotFoundError):
            AnalysisService().run_analysis(
                VALID_ID, make_ged_user(), version=7
            )


# ---------------------------------------------------------------------------
# get_analysis
# ---------------------------------------------------------------------------


class TestGetAnalysis:
    def test_returns_existing_analysis(self, env):
        seed_document(env)
        seed_version(env)
        env.analyses.find_one.return_value = stored_analysis()

        analysis = AnalysisService().get_analysis(VALID_ID, make_ged_user())

        assert analysis.statut == STATUT_COMPLETED
        assert analysis.predicted_category_name == "Facture"

    def test_missing_analysis_404(self, env):
        seed_document(env)
        seed_version(env)
        env.analyses.find_one.return_value = None

        with pytest.raises(AnalysisNotFoundError):
            AnalysisService().get_analysis(VALID_ID, make_ged_user())

    def test_other_user_get_is_404(self, env):
        seed_document(env, owner_id="someone-else")
        seed_version(env)

        with pytest.raises(DocumentNotFoundError):
            AnalysisService().get_analysis(VALID_ID, make_ged_user())


# ---------------------------------------------------------------------------
# apply_suggestion
# ---------------------------------------------------------------------------


def seed_analysis(env, **overrides):
    env.analyses.find_one.return_value = stored_analysis(overrides)


class TestApplySuggestion:
    def test_fills_only_empty_fields_by_default(self, env):
        seed_document(env, metadata={"numero_facture": "DEJA-LA"})
        seed_version(env)
        seed_categories(env)
        seed_analysis(
            env,
            suggested_metadata={
                "numero_facture": "FAC-2024-007",
                "date_facture": "2024-03-15",
                "montant_total": 12500,
            },
        )

        document, analysis = AnalysisService().apply_suggestion(
            VALID_ID, make_ged_user(), ApplySuggestionRequest()
        )

        update = env.docs.update_one.call_args.args[1]["$set"]
        # La valeur existante n'est PAS écrasée.
        assert update["metadata"]["numero_facture"] == "DEJA-LA"
        assert update["metadata"]["montant_total"] == 12500
        assert update["metadata"]["date_facture"] == "2024-03-15"
        assert update["category_id"] == str(FACTURE_ROW["_id"])
        assert analysis.statut == STATUT_COMPLETED
        assert document is not None

    def test_overwrite_replaces_existing_values(self, env):
        seed_document(env, metadata={"numero_facture": "ANCIEN"})
        seed_version(env)
        seed_categories(env)
        seed_analysis(
            env,
            suggested_metadata={
                "numero_facture": "FAC-2024-007",
                "date_facture": "2024-03-15",
                "montant_total": 12500,
            },
        )

        AnalysisService().apply_suggestion(
            VALID_ID,
            make_ged_user(),
            ApplySuggestionRequest(overwrite=True),
        )

        update = env.docs.update_one.call_args.args[1]["$set"]
        assert update["metadata"]["numero_facture"] == "FAC-2024-007"

    def test_metadata_only_option_skips_category(self, env):
        seed_document(env, metadata={"montant_total": None})
        seed_version(env)
        seed_categories(env)
        seed_analysis(
            env, suggested_metadata={"montant_total": 12500}
        )

        AnalysisService().apply_suggestion(
            VALID_ID,
            make_ged_user(),
            ApplySuggestionRequest(apply_category=False),
        )

        update = env.docs.update_one.call_args.args[1]["$set"]
        assert "category_id" not in update
        assert update["metadata"]["montant_total"] == 12500

    def test_invalid_final_metadata_rejected_422(self, env):
        seed_document(env, metadata={})
        seed_version(env)
        seed_categories(env)
        # Valeur de type invalide pour un champ « nombre ».
        seed_analysis(
            env, suggested_metadata={"montant_total": "pas-un-nombre"}
        )

        with pytest.raises(MetadataValidationError):
            AnalysisService().apply_suggestion(
                VALID_ID, make_ged_user(), ApplySuggestionRequest()
            )

        env.docs.update_one.assert_not_called()

    def test_missing_required_field_rejected_422(self, env):
        seed_document(
            env, metadata={}, category_id=str(FACTURE_ROW["_id"])
        )
        seed_version(env)
        seed_categories(env)
        # La catégorie du document impose ses champs requis manquants.
        seed_analysis(
            env,
            predicted_category_id=None,
            predicted_category_name=None,
            suggested_metadata={"fournisseur": "Atlas"},
        )

        with pytest.raises(MetadataValidationError):
            AnalysisService().apply_suggestion(
                VALID_ID, make_ged_user(), ApplySuggestionRequest()
            )

        env.docs.update_one.assert_not_called()

    def test_without_analysis_404(self, env):
        seed_document(env)
        seed_version(env)
        env.analyses.find_one.return_value = None

        with pytest.raises(AnalysisNotFoundError):
            AnalysisService().apply_suggestion(
                VALID_ID, make_ged_user(), ApplySuggestionRequest()
            )

    def test_failed_analysis_has_no_suggestion(self, env):
        seed_document(env)
        seed_version(env)
        seed_analysis(env, statut=STATUT_FAILED)

        with pytest.raises(AnalysisNoSuggestionError):
            AnalysisService().apply_suggestion(
                VALID_ID, make_ged_user(), ApplySuggestionRequest()
            )

        env.docs.update_one.assert_not_called()

    def test_no_applicable_suggestion_rejected(self, env):
        seed_document(env, metadata={"numero_facture": "DEJA-LA"})
        seed_version(env)
        seed_categories(env)
        seed_analysis(
            env,
            predicted_category_id=None,
            predicted_category_name=None,
            classification_confidence=0.0,
            classification_candidates=[],
            suggested_metadata={},
        )

        with pytest.raises(AnalysisNoSuggestionError):
            AnalysisService().apply_suggestion(
                VALID_ID, make_ged_user(), ApplySuggestionRequest()
            )

        env.docs.update_one.assert_not_called()

    def test_inactive_suggested_category_rejected(self, env):
        seed_document(env, metadata={})
        seed_version(env)
        inactive = dict(FACTURE_ROW, actif=False)
        env.cats.find_one.return_value = inactive
        env.cats.find_one_and_update.return_value = inactive
        seed_analysis(
            env, suggested_metadata={"numero_facture": "FAC-1"}
        )

        with pytest.raises(AnalysisNoSuggestionError):
            AnalysisService().apply_suggestion(
                VALID_ID, make_ged_user(), ApplySuggestionRequest()
            )

        env.docs.update_one.assert_not_called()

    def test_apply_never_touches_gridfs(self, env):
        seed_document(
            env, metadata={"numero_facture": "FAC-1",
                           "date_facture": "2024-03-15"}
        )
        seed_version(env)
        seed_categories(env)
        seed_analysis(
            env, suggested_metadata={"montant_total": 12500}
        )

        AnalysisService().apply_suggestion(
            VALID_ID, make_ged_user(), ApplySuggestionRequest()
        )

        assert env.fs.delete_calls == []
        env.vers.update_one.assert_not_called()
