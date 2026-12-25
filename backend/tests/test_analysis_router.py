"""Tests pour analysis/router.py (HTTP + permissions + propriete).

Le service reel est utilise avec une base factice (documents, versions,
analyses en memoire) pour verifier les codes HTTP reels ; le service est
mocké uniquement pour les cas de mapping d'erreur isoles.
"""

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from bson import ObjectId
from fastapi import status
from fastapi.testclient import TestClient

from app.main import app
from app.modules.analysis import ocr as ocr_module
from app.modules.analysis.model import (
    ERREUR_FILE_UNREADABLE,
    ERREUR_OCR_UNAVAILABLE,
    STATUT_COMPLETED,
    STATUT_FAILED,
    STATUT_PROCESSING,
)
from app.modules.documents.schema import (
    DocumentResponse,
    DocumentVersionResponse,
)
from app.modules.users.model import Admin, GedUser

client = TestClient(app)
VALID_ID = "507f1f77bcf86cd799439011"
NOW = datetime.now(timezone.utc)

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
    "date_creation": NOW,
    "date_modification": NOW,
}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def make_ged_user(user_id="ged-001") -> GedUser:
    return GedUser(
        id=user_id, nom="User", prenom="GED", email=f"{user_id}@example.com"
    )


def make_admin() -> Admin:
    return Admin(
        id="admin-001", nom="Admin", prenom="Test", email="admin@example.com"
    )


def override_user(user):
    from app.modules.auth.dependencies import get_current_user

    app.dependency_overrides[get_current_user] = lambda: user


def clear_overrides():
    app.dependency_overrides.clear()


def make_version(**overrides) -> DocumentVersionResponse:
    base = {
        "id": VALID_ID,
        "document_id": VALID_ID,
        "version": 1,
        "file_id": "507f1f77bcf86cd799439012",
        "filename": "note.txt",
        "content_type": "text/plain",
        "size": len(FACTURE_TEXT),
        "sha256": "a" * 64,
        "commentaire": None,
        "uploaded_by": "ged-001",
        "date_creation": NOW,
    }
    base.update(overrides)
    return DocumentVersionResponse(**base)


def make_document(**overrides) -> DocumentResponse:
    base = {
        "id": VALID_ID,
        "titre": "Facture fournisseur",
        "description": None,
        "category_id": None,
        "owner_id": "ged-001",
        "metadata": {},
        "statut": "actif",
        "current_version": 1,
        "date_creation": NOW,
        "date_modification": NOW,
        "created_by": "ged-001",
        "updated_by": None,
        "deleted_at": None,
        "deleted_by": None,
        "current_file": make_version(),
    }
    base.update(overrides)
    return DocumentResponse(**base)


@pytest.fixture(autouse=True)
def _clean_overrides():
    clear_overrides()
    yield
    clear_overrides()


class FakeGridFS:
    """GridFS minimal pour l'analyse (lecture seule, aucun disque)."""

    def __init__(self, data=FACTURE_TEXT.encode("utf-8"), fail=False):
        self.data = data
        self.fail = fail

    def get(self, file_id):
        if self.fail:
            raise RuntimeError("panne lecture")
        return SimpleNamespace(read=lambda: self.data)


class FakeDB:
    """Base en memoire : documents, versions, analyses et categories."""

    def __init__(
        self,
        doc=None,
        version=None,
        analysis=None,
        categories=None,
        data=FACTURE_TEXT.encode("utf-8"),
        fail_read=False,
    ):
        self.doc = doc if doc is not None else make_mongo_document()
        self.version = version if version is not None else make_mongo_version()
        self.analysis = analysis
        self.categories = (
            list(categories) if categories is not None else [FACTURE_ROW]
        )
        self.analysis_writes = []
        self.doc_writes = []
        self.fs = FakeGridFS(data=data, fail=fail_read)

    def __getitem__(self, name):
        collection = MagicMock(name=name)
        if name == "documents":
            collection.find_one.side_effect = lambda *a, **k: self.doc
            collection.update_one.side_effect = self._write_document
        elif name == "document_versions":
            collection.find_one.side_effect = self._find_version
        elif name == "categories":
            collection.find.side_effect = lambda *a, **k: list(self.categories)
            collection.find_one_and_update.side_effect = (
                lambda *a, **k: self.categories[0] if self.categories else None
            )
            collection.find_one.side_effect = (
                lambda *a, **k: self.categories[0] if self.categories else None
            )
        elif name == "document_analyses":
            collection.find_one.side_effect = lambda *a, **k: self.analysis
            collection.update_one.side_effect = self._write_analysis
        return collection

    def _write_document(self, query, update, *a, **k):
        self.doc_writes.append((query, update))

    def _write_analysis(self, query, update, *a, **k):
        self.analysis_writes.append((query, update))
        if self.analysis is None:
            self.analysis = {
                "_id": ObjectId(),
                "document_id": query.get("document_id"),
                "version": query.get("version"),
                "date_creation": NOW,
            }
        self.analysis.update(update.get("$set", {}))

    def _find_version(self, query, *a, **k):
        if self.version is None or not isinstance(query, dict):
            return None
        if "version" in query and int(query["version"]) != int(
            self.version["version"]
        ):
            return None
        return self.version


def make_mongo_document(**overrides):
    base = {
        "_id": ObjectId(VALID_ID),
        "titre": "Facture fournisseur",
        "description": None,
        "category_id": None,
        "owner_id": "ged-001",
        "metadata": {},
        "statut": "actif",
        "current_version": 1,
        "date_creation": NOW,
        "date_modification": NOW,
        "created_by": "ged-001",
        "updated_by": None,
        "deleted_at": None,
        "deleted_by": None,
    }
    base.update(overrides)
    return base


def make_mongo_version(**overrides):
    base = {
        "_id": ObjectId(),
        "document_id": ObjectId(VALID_ID),
        "version": 1,
        "file_id": ObjectId(),
        "filename": "note.txt",
        "content_type": "text/plain",
        "size": len(FACTURE_TEXT),
        "sha256": "a" * 64,
        "commentaire": None,
        "uploaded_by": "ged-001",
        "date_creation": NOW,
    }
    base.update(overrides)
    return base


def make_mongo_analysis(**overrides):
    base = {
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
        "suggested_metadata": {"numero_facture": "FAC-2024-007"},
        "error_code": None,
        "error_message": None,
        "analyzed_by": "ged-001",
        "date_creation": NOW,
        "date_modification": NOW,
        "date_analyse": NOW,
    }
    base.update(overrides)
    return base


def use_fake_db(fake_db):
    """Patch GridFS + base pour le service reel."""
    return (
        patch(
            "app.modules.analysis.service.get_database",
            return_value=fake_db,
        ),
        patch(
            "app.modules.analysis.service.get_gridfs",
            return_value=fake_db.fs,
        ),
    )


# ---------------------------------------------------------------------------
# POST /{id}/analysis
# ---------------------------------------------------------------------------


class TestRunAnalysis:
    def test_ged_user_can_run_analysis(self):
        override_user(make_ged_user())
        fake_db = FakeDB()
        p1, p2 = use_fake_db(fake_db)

        with p1, p2:
            response = client.post(f"/api/v1/documents/{VALID_ID}/analysis")

        assert response.status_code == status.HTTP_200_OK
        body = response.json()
        assert body["statut"] == STATUT_COMPLETED
        assert body["predicted_category_name"] == "Facture"
        assert body["error_code"] is None
        assert body["document_id"] == VALID_ID
        assert body["version"] == 1
        assert fake_db.analysis_writes, "l'analyse est persistee"

    def test_version_body_targets_specific_version(self):
        override_user(make_ged_user())
        fake_db = FakeDB(version=make_mongo_version(version=3))
        fake_db.doc = make_mongo_document(current_version=3)
        p1, p2 = use_fake_db(fake_db)

        with p1, p2:
            response = client.post(
                f"/api/v1/documents/{VALID_ID}/analysis",
                json={"version": 3},
            )

        assert response.status_code == status.HTTP_200_OK
        assert response.json()["version"] == 3
        assert fake_db.analysis_writes[0][0] == {
            "document_id": ObjectId(VALID_ID),
            "version": 3,
        }

    def test_unauthenticated_returns_401(self):
        response = client.post(
            f"/api/v1/documents/{VALID_ID}/analysis", json={}
        )

        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    def test_missing_write_permission_returns_403(self):
        override_user(make_ged_user())

        with patch(
            "app.modules.permissions.dependencies.has_permission",
            return_value=False,
        ):
            response = client.post(
                f"/api/v1/documents/{VALID_ID}/analysis", json={}
            )

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert "documents:write" in response.json()["detail"]

    def test_cross_user_document_returns_404(self):
        override_user(make_ged_user())
        fake_db = FakeDB(doc=make_mongo_document(owner_id="someone-else"))
        p1, p2 = use_fake_db(fake_db)

        with p1, p2:
            response = client.post(
                f"/api/v1/documents/{VALID_ID}/analysis", json={}
            )

        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert fake_db.analysis_writes == []

    def test_invalid_document_id_returns_404(self):
        override_user(make_ged_user())
        p1, p2 = use_fake_db(FakeDB())

        with p1, p2:
            response = client.post(
                "/api/v1/documents/pas-un-id/analysis", json={}
            )

        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_missing_version_returns_404(self):
        override_user(make_ged_user())
        fake_db = FakeDB()
        p1, p2 = use_fake_db(fake_db)

        with p1, p2:
            response = client.post(
                f"/api/v1/documents/{VALID_ID}/analysis",
                json={"version": 7},
            )

        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert fake_db.analysis_writes == []

    def test_fresh_processing_analysis_returns_409(self):
        override_user(make_ged_user())
        fake_db = FakeDB(
            analysis=make_mongo_analysis(
                statut=STATUT_PROCESSING,
                date_modification=datetime.now(timezone.utc),
            )
        )
        p1, p2 = use_fake_db(fake_db)

        with p1, p2:
            response = client.post(
                f"/api/v1/documents/{VALID_ID}/analysis", json={}
            )

        assert response.status_code == status.HTTP_409_CONFLICT
        assert "en cours" in response.json()["detail"]
        # Aucune ecriture : le verrou n'ecrase pas l'analyse en cours.
        assert fake_db.analysis_writes == []

    def test_unsupported_extension_returns_415_without_write(self):
        override_user(make_ged_user())
        fake_db = FakeDB(version=make_mongo_version(filename="archive.zip"))
        p1, p2 = use_fake_db(fake_db)

        with p1, p2:
            response = client.post(
                f"/api/v1/documents/{VALID_ID}/analysis", json={}
            )

        assert response.status_code == status.HTTP_415_UNSUPPORTED_MEDIA_TYPE
        assert fake_db.analysis_writes == []

    def test_ocr_unavailable_returns_503_with_persisted_failure(self):
        override_user(make_ged_user())
        fake_db = FakeDB(
            version=make_mongo_version(
                filename="scan.png", content_type="image/png"
            ),
            data=b"png-bytes",
        )
        p1, p2 = use_fake_db(fake_db)

        with p1, p2, patch.object(ocr_module, "pytesseract", None):
            response = client.post(
                f"/api/v1/documents/{VALID_ID}/analysis", json={}
            )

        assert response.status_code == status.HTTP_503_SERVICE_UNAVAILABLE
        assert "OCR indisponible" in response.json()["detail"]
        # L'echec est persiste (etat honnete) avant la reponse 503.
        assert fake_db.analysis["statut"] == STATUT_FAILED
        assert fake_db.analysis["error_code"] == ERREUR_OCR_UNAVAILABLE

    def test_unreadable_file_returns_failed_analysis_200(self):
        override_user(make_ged_user())
        fake_db = FakeDB(fail_read=True)
        p1, p2 = use_fake_db(fake_db)

        with p1, p2:
            response = client.post(
                f"/api/v1/documents/{VALID_ID}/analysis", json={}
            )

        assert response.status_code == status.HTTP_200_OK
        body = response.json()
        assert body["statut"] == STATUT_FAILED
        assert body["error_code"] == ERREUR_FILE_UNREADABLE
        # Jamais de stack trace ni de chemin interne dans la reponse.
        assert "Traceback" not in response.text
        assert ".py" not in body["error_message"]


# ---------------------------------------------------------------------------
# GET /{id}/analysis
# ---------------------------------------------------------------------------


class TestGetCurrentAnalysis:
    def test_returns_existing_analysis(self):
        override_user(make_ged_user())
        fake_db = FakeDB(analysis=make_mongo_analysis())
        p1, p2 = use_fake_db(fake_db)

        with p1, p2:
            response = client.get(f"/api/v1/documents/{VALID_ID}/analysis")

        assert response.status_code == status.HTTP_200_OK
        body = response.json()
        assert body["statut"] == STATUT_COMPLETED
        assert body["predicted_category_name"] == "Facture"
        assert body["classification_candidates"][0]["matched_terms"] == [
            "facture"
        ]
        assert body["entites"]["dates"] == ["2024-03-15"]

    def test_missing_analysis_returns_404(self):
        override_user(make_ged_user())
        p1, p2 = use_fake_db(FakeDB(analysis=None))

        with p1, p2:
            response = client.get(f"/api/v1/documents/{VALID_ID}/analysis")

        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_unauthenticated_returns_401(self):
        response = client.get(f"/api/v1/documents/{VALID_ID}/analysis")

        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    def test_missing_read_permission_returns_403(self):
        override_user(make_ged_user())

        with patch(
            "app.modules.permissions.dependencies.has_permission",
            return_value=False,
        ):
            response = client.get(
                f"/api/v1/documents/{VALID_ID}/analysis"
            )

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert "documents:read" in response.json()["detail"]

    def test_cross_user_document_returns_404(self):
        override_user(make_ged_user())
        fake_db = FakeDB(
            doc=make_mongo_document(owner_id="someone-else"),
            analysis=make_mongo_analysis(),
        )
        p1, p2 = use_fake_db(fake_db)

        with p1, p2:
            response = client.get(f"/api/v1/documents/{VALID_ID}/analysis")

        # 404 et jamais 403 : l'existence du document ne se revele pas.
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_deleted_document_returns_404_for_ged_user(self):
        override_user(make_ged_user())
        fake_db = FakeDB(
            doc=make_mongo_document(statut="supprime"),
            analysis=make_mongo_analysis(),
        )
        p1, p2 = use_fake_db(fake_db)

        with p1, p2:
            response = client.get(f"/api/v1/documents/{VALID_ID}/analysis")

        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_admin_can_read_ged_user_document(self):
        override_user(make_admin())
        fake_db = FakeDB(analysis=make_mongo_analysis())
        p1, p2 = use_fake_db(fake_db)

        with p1, p2:
            response = client.get(f"/api/v1/documents/{VALID_ID}/analysis")

        assert response.status_code == status.HTTP_200_OK


# ---------------------------------------------------------------------------
# GET /{id}/versions/{version}/analysis
# ---------------------------------------------------------------------------


class TestGetVersionAnalysis:
    def test_returns_analysis_for_requested_version(self):
        override_user(make_ged_user())
        fake_db = FakeDB(analysis=make_mongo_analysis(version=2))
        fake_db.version = make_mongo_version(version=2)
        fake_db.doc = make_mongo_document(current_version=2)
        p1, p2 = use_fake_db(fake_db)

        with p1, p2:
            response = client.get(
                f"/api/v1/documents/{VALID_ID}/versions/2/analysis"
            )

        assert response.status_code == status.HTTP_200_OK
        assert response.json()["version"] == 2

    def test_unknown_version_returns_404(self):
        override_user(make_ged_user())
        p1, p2 = use_fake_db(FakeDB())

        with p1, p2:
            response = client.get(
                f"/api/v1/documents/{VALID_ID}/versions/9/analysis"
            )

        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_version_without_analysis_returns_404(self):
        override_user(make_ged_user())
        p1, p2 = use_fake_db(FakeDB(analysis=None))

        with p1, p2:
            response = client.get(
                f"/api/v1/documents/{VALID_ID}/versions/1/analysis"
            )

        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_invalid_version_parameter_returns_422(self):
        override_user(make_ged_user())
        response = client.get(
            f"/api/v1/documents/{VALID_ID}/versions/0/analysis"
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT

    def test_unauthenticated_returns_401(self):
        response = client.get(
            f"/api/v1/documents/{VALID_ID}/versions/1/analysis"
        )

        assert response.status_code == status.HTTP_401_UNAUTHORIZED


# ---------------------------------------------------------------------------
# POST /{id}/analysis/apply-suggestion
# ---------------------------------------------------------------------------


class TestApplySuggestion:
    def test_success_returns_document_and_analysis(self):
        override_user(make_ged_user())
        fake_db = FakeDB(
            doc=make_mongo_document(metadata={"numero_facture": "DEJA-LA"}),
            analysis=make_mongo_analysis(
                suggested_metadata={
                    "numero_facture": "FAC-2024-007",
                    "date_facture": "2024-03-15",
                    "montant_total": 12500,
                }
            ),
        )
        p1, p2 = use_fake_db(fake_db)

        # Sans corps : options par defaut (categorie + metadonnees).
        with p1, p2:
            response = client.post(
                f"/api/v1/documents/{VALID_ID}/analysis/apply-suggestion"
            )

        assert response.status_code == status.HTTP_200_OK
        body = response.json()
        assert body["document"]["id"] == VALID_ID
        assert body["analysis"]["statut"] == STATUT_COMPLETED
        assert fake_db.doc_writes, "le document est mis a jour"
        update = fake_db.doc_writes[0][1]["$set"]
        # Seuls les champs vides sont remplis : rien n'est ecrase.
        assert update["metadata"]["numero_facture"] == "DEJA-LA"
        assert update["metadata"]["montant_total"] == 12500
        assert update["category_id"] == str(FACTURE_ROW["_id"])

    def test_unauthenticated_returns_401(self):
        response = client.post(
            f"/api/v1/documents/{VALID_ID}/analysis/apply-suggestion",
            json={},
        )

        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    def test_missing_write_permission_returns_403(self):
        override_user(make_ged_user())

        with patch(
            "app.modules.permissions.dependencies.has_permission",
            return_value=False,
        ):
            response = client.post(
                f"/api/v1/documents/{VALID_ID}/analysis/apply-suggestion",
                json={},
            )

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert "documents:write" in response.json()["detail"]

    def test_cross_user_document_returns_404(self):
        override_user(make_ged_user())
        fake_db = FakeDB(doc=make_mongo_document(owner_id="someone-else"))
        p1, p2 = use_fake_db(fake_db)

        with p1, p2:
            response = client.post(
                f"/api/v1/documents/{VALID_ID}/analysis/apply-suggestion",
                json={},
            )

        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert fake_db.doc_writes == []

    def test_invalid_option_type_returns_422(self):
        override_user(make_ged_user())

        response = client.post(
            f"/api/v1/documents/{VALID_ID}/analysis/apply-suggestion",
            json={"apply_category": "oui"},
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT

    def test_nothing_to_apply_returns_422(self):
        override_user(make_ged_user())
        fake_db = FakeDB(
            analysis=make_mongo_analysis(
                predicted_category_id=None,
                predicted_category_name=None,
                classification_confidence=0.0,
                classification_candidates=[],
                suggested_metadata={},
            )
        )
        p1, p2 = use_fake_db(fake_db)

        with p1, p2:
            response = client.post(
                f"/api/v1/documents/{VALID_ID}/analysis/apply-suggestion",
                json={},
            )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert fake_db.doc_writes == []

    def test_missing_analysis_returns_404(self):
        override_user(make_ged_user())
        p1, p2 = use_fake_db(FakeDB(analysis=None))

        with p1, p2:
            response = client.post(
                f"/api/v1/documents/{VALID_ID}/analysis/apply-suggestion",
                json={},
            )

        assert response.status_code == status.HTTP_404_NOT_FOUND


# ---------------------------------------------------------------------------
# POST /{id}/analysis/fields/{field}/accept|reject (per-field decisions)
# ---------------------------------------------------------------------------


class TestFieldDecisions:
    def _fake(self, **doc_overrides):
        return FakeDB(
            doc=make_mongo_document(
                metadata={
                    "fournisseur": "Manuel",
                    "date_facture": "2024-03-15",
                    "montant_total": 12500,
                },
                category_id=str(FACTURE_ROW["_id"]),
                **doc_overrides,
            ),
            analysis=make_mongo_analysis(
                suggested_metadata={
                    "numero_facture": "FAC-2024-007",
                    "montant_total": 9999,
                },
                analysis_run_id="run-field-1",
            ),
        )

    def test_accept_field_writes_only_that_field(self):
        override_user(make_ged_user())
        fake_db = self._fake()
        p1, p2 = use_fake_db(fake_db)

        with p1, p2:
            response = client.post(
                f"/api/v1/documents/{VALID_ID}/analysis/fields/numero_facture/accept",
                json={
                    "expected_run_id": "run-field-1",
                    "expected_metadata_revision": 0,
                },
            )

        assert response.status_code == status.HTTP_200_OK, response.text
        assert fake_db.doc_writes, "expected a conditional metadata write"
        written = fake_db.doc_writes[-1][1]["$set"]["metadata"]
        assert written["numero_facture"] == "FAC-2024-007"
        assert written["fournisseur"] == "Manuel"
        # Suggested montant (9999) must NOT overwrite the manual value:
        # accepting one field never touches the others.
        assert written["montant_total"] == 12500

    def test_reject_field_writes_no_metadata(self):
        override_user(make_ged_user())
        fake_db = self._fake()
        p1, p2 = use_fake_db(fake_db)

        with p1, p2:
            response = client.post(
                f"/api/v1/documents/{VALID_ID}/analysis/fields/numero_facture/reject",
                json={"expected_run_id": "run-field-1", "reason": "inutile"},
            )

        assert response.status_code == status.HTTP_200_OK, response.text
        assert fake_db.doc_writes == []

    def test_accept_field_missing_permission_returns_403(self):
        override_user(make_ged_user())
        fake_db = self._fake()
        p1, p2 = use_fake_db(fake_db)

        with patch(
            "app.modules.permissions.dependencies.has_permission",
            return_value=False,
        ), p1, p2:
            response = client.post(
                f"/api/v1/documents/{VALID_ID}/analysis/fields/numero_facture/accept",
                json={},
            )

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert "documents:write" in response.json()["detail"]

    def test_reject_field_unauthenticated_returns_401(self):
        fake_db = self._fake()
        p1, p2 = use_fake_db(fake_db)

        with p1, p2:
            response = client.post(
                f"/api/v1/documents/{VALID_ID}/analysis/fields/numero_facture/reject",
                json={},
            )

        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    def test_accept_field_on_validated_document_returns_409(self):
        override_user(make_ged_user())
        fake_db = self._fake(validation_status="validated")
        p1, p2 = use_fake_db(fake_db)

        with p1, p2:
            response = client.post(
                f"/api/v1/documents/{VALID_ID}/analysis/fields/numero_facture/accept",
                json={"expected_run_id": "run-field-1"},
            )

        assert response.status_code == status.HTTP_409_CONFLICT
        assert fake_db.doc_writes == []
