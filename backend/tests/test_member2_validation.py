"""Tests Member 2 : validation définitive (service + routes HTTP).

Couvre valider / rejeter (motif) / rouvrir, double validation sans
doublon d'historique, document supprimé (409 ADMIN, invisible 404 en
GED_USER), vérification non terminée (409), champs obligatoires
invalides (422), isolation cross-user (404), ADMIN, anciens documents
sans ``validation_status`` et permission ``documents:validate`` (403).
"""

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from bson import ObjectId
from fastapi import status
from fastapi.testclient import TestClient
from pymongo.database import Database

from app.main import app
from app.modules.auth.dependencies import get_user_dao, get_compte_dao
from app.modules.comptes.dao import CompteDAO
from app.modules.documents.exceptions import (
    DocumentFieldInvalidError,
    DocumentNotFoundError,
    DocumentValidationConflictError,
    DocumentValidationError,
    MandatoryFieldMissingError,
)
from app.modules.documents.schema import ValidationResponse
from app.modules.documents.service import DocumentService
from app.modules.users.dao import UserDAO
from app.modules.users.model import Admin, GedUser

VALID_ID = "507f1f77bcf86cd799439011"
CAT_ID = "507f1f77bcf86cd799439099"
client = TestClient(app)


# ---------------------------------------------------------------------------
# Fixtures / helpers (même patron que test_documents_history)
# ---------------------------------------------------------------------------

@pytest.fixture
def env():
    db = MagicMock(spec=Database)
    store: dict = {}

    def getitem(name):
        if name not in store:
            store[name] = MagicMock(name=name)
        return store[name]

    db.__getitem__.side_effect = getitem
    with patch(
        "app.modules.documents.service.get_database", return_value=db
    ), patch(
        "app.modules.documents.service.get_gridfs", return_value=MagicMock()
    ):
        store.setdefault("document_versions", MagicMock()).find_one(
            return_value=None
        )
        yield SimpleNamespace(
            db=db,
            docs=store.setdefault("documents", MagicMock()),
            cats=store.setdefault("categories", MagicMock()),
            events=store.setdefault("document_history_events", MagicMock()),
            tracks=store.setdefault(
                "document_verification_tracks", MagicMock()
            ),
            pending=store.setdefault(
                "document_history_pending", MagicMock()
            ),
        )


def seed_doc(
    env,
    owner_id="ged-001",
    statut="actif",
    statut_verification="complet",
    validation_status="pending",
    metadata=None,
    category_id=None,
    **overrides,
):
    doc = {
        "_id": ObjectId(VALID_ID),
        "titre": "Facture fournisseur",
        "description": None,
        "category_id": category_id,
        "owner_id": owner_id,
        "metadata": metadata if metadata is not None else {"numero": "F-1"},
        "statut": statut,
        "statut_verification": statut_verification,
        "validation_status": validation_status,
        "validated_by": None,
        "validated_at": None,
        "rejection_reason": None,
        "current_version": 1,
        "date_creation": "2024-03-05T10:00:00Z",
        "date_modification": "2024-03-05T10:00:00Z",
        "created_by": owner_id,
        "updated_by": None,
        "deleted_at": None,
        "deleted_by": None,
    }
    doc.update(overrides)
    env.docs.find_one.return_value = doc
    return doc


def seed_category(env):
    data = {
        "_id": ObjectId(CAT_ID),
        "nom": "Facture",
        "nom_normalise": "facture",
        "description": None,
        "couleur": None,
        "icone": None,
        "champs": [
            {"nom": "numero", "libelle": "Numéro", "type": "texte",
             "requis": True, "options": []},
            {"nom": "montant", "libelle": "Montant", "type": "nombre",
             "requis": False, "options": []},
        ],
        "actif": True,
        "date_creation": "2024-01-01T00:00:00Z",
        "date_modification": "2024-01-01T00:00:00Z",
        "created_by": None,
        "updated_by": None,
    }
    env.cats.find_one.return_value = data
    return data


def simulate_mongo_update(env, base_doc):
    """Mimique Mongo : ``update_one`` applique $set/$unset aux lectures."""
    applied: dict = {}

    def fake_update(query, update, *args, **kwargs):
        applied.update(update.get("$set", {}))
        if "$unset" in update:
            for key in update["$unset"]:
                applied.pop(key, None)

    def fake_find_one(*args, **kwargs):
        doc = dict(base_doc)
        doc.update(applied)
        return doc

    env.docs.update_one.side_effect = fake_update
    env.docs.find_one.side_effect = fake_find_one
    return applied


def inserted_events(env) -> list[dict]:
    return [
        call.args[0] for call in env.events.insert_one.call_args_list
    ]


def business_sets(env) -> list[dict]:
    return [
        call.args[1]["$set"]
        for call in env.docs.update_one.call_args_list
        if len(call.args) > 1 and isinstance(call.args[1], dict)
        and "$set" in call.args[1]
    ]


def validate(env, viewer="ged-001", admin=False, actor=None):
    return DocumentService().validate_document(
        VALID_ID,
        validated_by=actor or viewer,
        viewer_id=viewer,
        is_admin=admin,
    )


# ---------------------------------------------------------------------------
# Validation : succès et cycle de vie
# ---------------------------------------------------------------------------

class TestValidate:
    def test_validate_pending_document(self, env):
        seed_category(env)
        base = seed_doc(env, category_id=CAT_ID)
        simulate_mongo_update(env, base)

        result = validate(env)

        assert isinstance(result, ValidationResponse)
        assert result.validation_status == "validated"
        assert result.changed is True
        assert result.validated_by == "ged-001"
        assert result.validated_at is not None
        assert result.rejection_reason is None
        sets = business_sets(env)
        assert sets[0]["validation_status"] == "validated"
        assert sets[0]["validated_by"] == "ged-001"
        assert sets[0]["validated_at"] is not None
        assert "_pending_history_event" in sets[0]
        validation_query = env.docs.update_one.call_args_list[0].args[0]
        assert validation_query["category_id"] == CAT_ID
        assert validation_query["statut"] == "actif"
        assert validation_query["statut_verification"] == "complet"
        assert validation_query["current_version"] == 1
        events = inserted_events(env)
        assert len(events) == 1
        assert events[0]["action"] == "validated"
        assert events[0]["previous_value"] == "pending"
        assert events[0]["new_value"] == "validated"
        assert events[0]["actor_id"] == "ged-001"
        assert events[0]["provider"] == "manual"
        assert events[0]["extras"]["resultat"] == "validated"

    def test_validate_clears_previous_rejection(self, env):
        seed_category(env)
        base = seed_doc(
            env,
            category_id=CAT_ID,
            validation_status="rejected",
            validated_by="admin-001",
            rejection_reason="Montant incohérent",
        )
        simulate_mongo_update(env, base)

        result = validate(env)

        assert result.validation_status == "validated"
        assert result.rejection_reason is None
        event = inserted_events(env)[0]
        assert event["previous_value"] == "rejected"
        assert event["new_value"] == "validated"

    def test_double_validation_is_idempotent_without_duplicate_event(
        self, env
    ):
        seed_category(env)
        base = seed_doc(env, category_id=CAT_ID)
        simulate_mongo_update(env, base)
        service = DocumentService()

        first = service.validate_document(
            VALID_ID, validated_by="ged-001",
            viewer_id="ged-001", is_admin=False,
        )
        second = service.validate_document(
            VALID_ID, validated_by="ged-001",
            viewer_id="ged-001", is_admin=False,
        )

        assert first.changed is True
        assert second.changed is False
        assert second.validation_status == "validated"
        assert len(inserted_events(env)) == 1

    def test_already_validated_returns_changed_false_without_write(
        self, env
    ):
        seed_doc(
            env,
            validation_status="validated",
            validated_by="admin-001",
            validated_at=datetime(2024, 3, 6, tzinfo=timezone.utc),
        )

        result = validate(env)

        assert result.changed is False
        assert result.validated_by == "admin-001"
        env.docs.update_one.assert_not_called()
        env.events.insert_one.assert_not_called()

    def test_legacy_document_without_validation_status(self, env):
        seed_category(env)
        base = seed_doc(env, category_id=CAT_ID)
        del base["validation_status"]
        del base["validated_by"]
        del base["validated_at"]
        del base["rejection_reason"]
        simulate_mongo_update(env, base)

        result = validate(env)

        assert result.validation_status == "validated"
        assert result.changed is True
        assert inserted_events(env)[0]["previous_value"] == "pending"

    def test_validate_with_corrige_status_but_valid_metadata(self, env):
        """``corrige`` est accepté si le recontrôle passe réellement."""
        cat = seed_category(env)
        base = seed_doc(
            env,
            statut_verification="corrige",
            category_id=str(cat["_id"]),
            metadata={"numero": "F-99"},
        )
        simulate_mongo_update(env, base)

        result = validate(env)

        assert result.validation_status == "validated"


# ---------------------------------------------------------------------------
# Rejet
# ---------------------------------------------------------------------------

class TestReject:
    def test_reject_with_motif_trims_and_stores_it(self, env):
        base = seed_doc(env)
        simulate_mongo_update(env, base)

        result = DocumentService().reject_document(
            VALID_ID, motif="  Pièce illisible  ",
            rejected_by="ged-001", viewer_id="ged-001", is_admin=False,
        )

        assert result.validation_status == "rejected"
        assert result.changed is True
        assert result.rejection_reason == "Pièce illisible"
        assert result.validated_by == "ged-001"
        event = inserted_events(env)[0]
        assert event["action"] == "status_changed"
        assert event["previous_value"] == "pending"
        assert event["new_value"] == "rejected"
        assert event["extras"]["domaine"] == "validation"
        assert event["extras"]["resultat"] == "rejected"
        assert event["extras"]["motif"] == "Pièce illisible"

    @pytest.mark.parametrize("motif", [None, "", "   "])
    def test_reject_without_motif_is_422(self, env, motif):
        seed_doc(env)

        with pytest.raises(DocumentValidationError):
            DocumentService().reject_document(
                VALID_ID, motif=motif,
                rejected_by="ged-001", viewer_id="ged-001",
                is_admin=False,
            )
        env.docs.update_one.assert_not_called()
        env.events.insert_one.assert_not_called()

    def test_double_reject_is_idempotent(self, env):
        base = seed_doc(env)
        simulate_mongo_update(env, base)
        service = DocumentService()

        first = service.reject_document(
            VALID_ID, motif="Premier motif",
            rejected_by="ged-001", viewer_id="ged-001", is_admin=False,
        )
        second = service.reject_document(
            VALID_ID, motif="Autre motif",
            rejected_by="ged-001", viewer_id="ged-001", is_admin=False,
        )

        assert first.changed is True
        assert second.changed is False
        assert second.rejection_reason == "Premier motif"
        assert len(inserted_events(env)) == 1


# ---------------------------------------------------------------------------
# Réouverture
# ---------------------------------------------------------------------------

class TestReopen:
    def test_reopen_validated_document(self, env):
        base = seed_doc(
            env,
            validation_status="validated",
            validated_by="admin-001",
            validated_at=datetime(2024, 3, 6, tzinfo=timezone.utc),
        )
        simulate_mongo_update(env, base)

        result = DocumentService().reopen_document(
            VALID_ID, reopened_by="ged-001",
            viewer_id="ged-001", is_admin=False,
        )

        assert result.validation_status == "pending"
        assert result.changed is True
        assert result.validated_by is None
        assert result.validated_at is None
        assert result.rejection_reason is None
        event = inserted_events(env)[0]
        assert event["action"] == "status_changed"
        assert event["previous_value"] == "validated"
        assert event["new_value"] == "pending"
        assert event["extras"]["domaine"] == "validation"
        assert event["extras"]["resultat"] == "reopened"

    def test_reopen_rejected_document_clears_motif(self, env):
        base = seed_doc(
            env, validation_status="rejected",
            rejection_reason="Incomplet",
        )
        simulate_mongo_update(env, base)

        result = DocumentService().reopen_document(
            VALID_ID, reopened_by="ged-001",
            viewer_id="ged-001", is_admin=False,
        )

        assert result.validation_status == "pending"
        assert result.rejection_reason is None

    def test_reopen_pending_is_idempotent_no_write(self, env):
        seed_doc(env, validation_status="pending")

        result = DocumentService().reopen_document(
            VALID_ID, reopened_by="ged-001",
            viewer_id="ged-001", is_admin=False,
        )

        assert result.changed is False
        assert result.validation_status == "pending"
        env.docs.update_one.assert_not_called()
        env.events.insert_one.assert_not_called()

    def test_full_cycle_validate_reopen_reject(self, env):
        seed_category(env)
        base = seed_doc(env, category_id=CAT_ID)
        simulate_mongo_update(env, base)
        service = DocumentService()

        r1 = service.validate_document(
            VALID_ID, validated_by="ged-001",
            viewer_id="ged-001", is_admin=False,
        )
        r2 = service.reopen_document(
            VALID_ID, reopened_by="ged-001",
            viewer_id="ged-001", is_admin=False,
        )
        r3 = service.reject_document(
            VALID_ID, motif="Après réouverture",
            rejected_by="ged-001", viewer_id="ged-001", is_admin=False,
        )

        assert [r.validation_status for r in (r1, r2, r3)] == [
            "validated", "pending", "rejected"
        ]
        assert len(inserted_events(env)) == 3


# ---------------------------------------------------------------------------
# Gardes 409 / 422
# ---------------------------------------------------------------------------

class TestValidationGuards:
    def test_validation_requires_category_even_after_completed_review(self, env):
        seed_doc(env, category_id=None, statut_verification="complet")

        with pytest.raises(DocumentValidationError, match="Attribuez une catégorie"):
            validate(env)

        env.docs.update_one.assert_not_called()
        env.events.insert_one.assert_not_called()

    @pytest.mark.parametrize(
        "statut_verification", ["non_verifie", "en_cours", "incomplet"]
    )
    def test_unfinished_verification_blocks_validate(
        self, env, statut_verification
    ):
        seed_doc(env, statut_verification=statut_verification)

        with pytest.raises(DocumentValidationConflictError):
            validate(env)
        env.docs.update_one.assert_not_called()
        env.events.insert_one.assert_not_called()

    @pytest.mark.parametrize(
        "statut_verification", ["non_verifie", "incomplet"]
    )
    def test_unfinished_verification_blocks_reject(
        self, env, statut_verification
    ):
        seed_doc(env, statut_verification=statut_verification)

        with pytest.raises(DocumentValidationConflictError):
            DocumentService().reject_document(
                VALID_ID, motif="Trop tôt",
                rejected_by="ged-001", viewer_id="ged-001",
                is_admin=False,
            )

    def test_missing_mandatory_field_is_422(self, env):
        cat = seed_category(env)
        seed_doc(
            env,
            category_id=str(cat["_id"]),
            metadata={},  # numero requis manquant
            statut_verification="complet",
        )

        with pytest.raises(MandatoryFieldMissingError):
            validate(env)
        env.docs.update_one.assert_not_called()
        env.events.insert_one.assert_not_called()

    def test_invalid_mandatory_field_is_422(self, env):
        cat = seed_category(env)
        seed_doc(
            env,
            category_id=str(cat["_id"]),
            metadata={"numero": 123},  # texte attendu
            statut_verification="corrige",
        )

        with pytest.raises(DocumentFieldInvalidError):
            validate(env)
        env.docs.update_one.assert_not_called()

    def test_deleted_document_is_409_for_admin(self, env):
        seed_doc(env, statut="supprime")

        with pytest.raises(DocumentValidationConflictError):
            validate(env, viewer="admin-001", admin=True, actor="admin-001")

    def test_deleted_already_validated_is_still_409_for_admin(self, env):
        """Le garde-fou « supprimé » prime sur l'idempotence."""
        seed_doc(env, statut="supprime", validation_status="validated")
        service = DocumentService()

        with pytest.raises(DocumentValidationConflictError):
            service.validate_document(
                VALID_ID, validated_by="admin-001",
                viewer_id="admin-001", is_admin=True,
            )
        with pytest.raises(DocumentValidationConflictError):
            service.reject_document(
                VALID_ID, motif="Trop tard",
                rejected_by="admin-001", viewer_id="admin-001",
                is_admin=True,
            )

    def test_deleted_document_reopen_is_409_for_admin(self, env):
        seed_doc(
            env, statut="supprime", validation_status="validated"
        )

        with pytest.raises(DocumentValidationConflictError):
            DocumentService().reopen_document(
                VALID_ID, reopened_by="admin-001",
                viewer_id="admin-001", is_admin=True,
            )

    def test_deleted_document_is_404_for_ged_owner(self, env):
        """Règle d'isolation existante : supprimé = invisible pour GED."""
        seed_doc(env, statut="supprime")

        with pytest.raises(DocumentNotFoundError):
            validate(env)


# ---------------------------------------------------------------------------
# Isolation / ADMIN
# ---------------------------------------------------------------------------

class TestValidationIsolation:
    def test_cross_user_validate_returns_404(self, env):
        base = seed_doc(env, owner_id="ged-999")
        simulate_mongo_update(env, base)

        with pytest.raises(DocumentNotFoundError):
            validate(env)
        env.docs.update_one.assert_not_called()
        env.events.insert_one.assert_not_called()

    def test_cross_user_reject_returns_404(self, env):
        seed_doc(env, owner_id="ged-999")

        with pytest.raises(DocumentNotFoundError):
            DocumentService().reject_document(
                VALID_ID, motif="X",
                rejected_by="ged-001", viewer_id="ged-001",
                is_admin=False,
            )

    def test_cross_user_reopen_returns_404(self, env):
        seed_doc(env, owner_id="ged-999", validation_status="validated")

        with pytest.raises(DocumentNotFoundError):
            DocumentService().reopen_document(
                VALID_ID, reopened_by="ged-001",
                viewer_id="ged-001", is_admin=False,
            )

    def test_admin_can_validate_any_document(self, env):
        seed_category(env)
        base = seed_doc(env, owner_id="ged-999", category_id=CAT_ID)
        simulate_mongo_update(env, base)

        result = validate(
            env, viewer="admin-001", admin=True, actor="admin-001"
        )

        assert result.validation_status == "validated"
        assert result.validated_by == "admin-001"

    def test_unknown_document_returns_404(self, env):
        env.docs.find_one.return_value = None

        with pytest.raises(DocumentNotFoundError):
            validate(env)


# ---------------------------------------------------------------------------
# Routes HTTP
# ---------------------------------------------------------------------------

class TestValidationRoutes:
    @pytest.fixture(autouse=True)
    def _clean(self):
        app.dependency_overrides.clear()
        yield
        app.dependency_overrides.clear()

    @staticmethod
    def _override(user) -> None:
        from app.modules.auth.dependencies import get_current_user
        app.dependency_overrides[get_current_user] = lambda: user

    @staticmethod
    def _ged() -> GedUser:
        return GedUser(
            id="ged-001", nom="User", prenom="GED",
            email="ged@example.com",
        )

    @staticmethod
    def _response(status_value="validated", changed=True):
        return ValidationResponse(
            document_id=VALID_ID,
            validation_status=status_value,
            validated_by="ged-001",
            validated_at=datetime(2024, 3, 6, tzinfo=timezone.utc),
            rejection_reason=None,
            changed=changed,
        )

    @patch("app.modules.documents.router.DocumentService")
    def test_validate_route_passes_actor_and_scope(self, mock_cls):
        self._override(self._ged())
        mock_cls.return_value.validate_document.return_value = (
            self._response()
        )

        response = client.post(f"/api/v1/documents/{VALID_ID}/validate")

        assert response.status_code == status.HTTP_200_OK
        assert response.json()["validation_status"] == "validated"
        assert response.json()["changed"] is True
        kwargs = mock_cls.return_value.validate_document.call_args.kwargs
        assert kwargs["document_id"] == VALID_ID
        assert kwargs["validated_by"] == "ged-001"
        assert kwargs["viewer_id"] == "ged-001"
        assert kwargs["is_admin"] is False

    @patch("app.modules.documents.router.DocumentService")
    def test_reject_route_forwards_motif(self, mock_cls):
        self._override(self._ged())
        mock_cls.return_value.reject_document.return_value = (
            self._response("rejected")
        )

        response = client.post(
            f"/api/v1/documents/{VALID_ID}/reject",
            json={"motif": "  Pièce illisible  "},
        )

        assert response.status_code == status.HTTP_200_OK
        kwargs = mock_cls.return_value.reject_document.call_args.kwargs
        assert kwargs["motif"] == "  Pièce illisible  "
        assert kwargs["rejected_by"] == "ged-001"

    @patch("app.modules.documents.router.DocumentService")
    def test_reopen_route(self, mock_cls):
        self._override(Admin(
            id="admin-001", nom="Admin", prenom="Test",
            email="admin@example.com",
        ))
        mock_cls.return_value.reopen_document.return_value = (
            self._response("pending")
        )

        response = client.post(f"/api/v1/documents/{VALID_ID}/reopen")

        assert response.status_code == status.HTTP_200_OK
        kwargs = mock_cls.return_value.reopen_document.call_args.kwargs
        assert kwargs["reopened_by"] == "admin-001"
        assert kwargs["is_admin"] is True

    @patch("app.modules.documents.router.DocumentService")
    def test_reject_missing_motif_returns_422_without_service(
        self, mock_cls
    ):
        self._override(self._ged())

        response = client.post(
            f"/api/v1/documents/{VALID_ID}/reject", json={}
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        mock_cls.return_value.reject_document.assert_not_called()

    @patch("app.modules.documents.router.DocumentService")
    def test_reject_blank_motif_maps_to_422(self, mock_cls):
        self._override(self._ged())
        mock_cls.return_value.reject_document.side_effect = (
            DocumentValidationError("Le motif de rejet est requis.")
        )

        response = client.post(
            f"/api/v1/documents/{VALID_ID}/reject",
            json={"motif": "   "},
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT

    @patch("app.modules.documents.router.DocumentService")
    def test_conflict_maps_to_409(self, mock_cls):
        self._override(self._ged())
        mock_cls.return_value.validate_document.side_effect = (
            DocumentValidationConflictError(
                "Vérification non terminée : validation impossible."
            )
        )

        response = client.post(f"/api/v1/documents/{VALID_ID}/validate")

        assert response.status_code == status.HTTP_409_CONFLICT

    @patch("app.modules.documents.router.DocumentService")
    def test_missing_mandatory_maps_to_422(self, mock_cls):
        self._override(self._ged())
        mock_cls.return_value.validate_document.side_effect = (
            MandatoryFieldMissingError("Champ obligatoire manquant.")
        )

        response = client.post(f"/api/v1/documents/{VALID_ID}/validate")

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT

    @patch("app.modules.documents.router.DocumentService")
    def test_cross_user_maps_to_404(self, mock_cls):
        self._override(self._ged())
        mock_cls.return_value.validate_document.side_effect = (
            DocumentNotFoundError("Document introuvable.")
        )

        response = client.post(f"/api/v1/documents/{VALID_ID}/validate")

        assert response.status_code == status.HTTP_404_NOT_FOUND

    @patch("app.modules.permissions.dependencies.has_permission")
    @patch("app.modules.documents.router.DocumentService")
    def test_missing_validate_permission_returns_403(
        self, mock_cls, mock_has_permission
    ):
        self._override(self._ged())
        mock_has_permission.return_value = False

        response = client.post(f"/api/v1/documents/{VALID_ID}/validate")

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert "documents:validate" in response.json()["detail"]
        mock_cls.assert_not_called()

    @patch("app.modules.documents.router.DocumentService")
    def test_unauthenticated_returns_401(self, mock_cls):
        app.dependency_overrides[get_user_dao] = lambda: MagicMock(
            spec=UserDAO
        )
        app.dependency_overrides[get_compte_dao] = lambda: MagicMock(
            spec=CompteDAO
        )

        response = client.post(f"/api/v1/documents/{VALID_ID}/validate")

        assert response.status_code == status.HTTP_401_UNAUTHORIZED
        mock_cls.assert_not_called()
