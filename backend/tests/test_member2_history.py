"""Tests Member 2 : consultation de l'historique (service + route).

Lecture seule sur ``document_history_events`` : aucune écriture, aucun
événement ancien modifié, 404 cross-user (jamais 403).
"""

from datetime import date, datetime, timezone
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
    DocumentNotFoundError,
    DocumentValidationError,
)
from app.modules.documents.schema import PaginatedHistory
from app.modules.documents.service import DocumentService
from app.modules.users.dao import UserDAO
from app.modules.users.model import Admin, GedUser

VALID_ID = "507f1f77bcf86cd799439011"
client = TestClient(app)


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
            events=store.setdefault("document_history_events", MagicMock()),
        )


def seed_doc(env, owner_id="ged-001", statut="actif", **overrides):
    doc = {
        "_id": ObjectId(VALID_ID),
        "titre": "Facture fournisseur",
        "owner_id": owner_id,
        "statut": statut,
        "current_version": 1,
        "date_creation": "2024-03-05T10:00:00Z",
        "date_modification": "2024-03-05T10:00:00Z",
    }
    doc.update(overrides)
    env.docs.find_one.return_value = doc
    return doc


def event_row(**overrides) -> dict:
    row = {
        "event_id": "evt-0001",
        "document_id": ObjectId(VALID_ID),
        "document_version": 1,
        "actor_id": "ged-001",
        "action": "imported",
        "outcome": "success",
        "extras": {},
        "date_creation": datetime(2024, 3, 5, 10, 0, tzinfo=timezone.utc),
    }
    row.update(overrides)
    return row


# ---------------------------------------------------------------------------
# Service
# ---------------------------------------------------------------------------

class TestHistoryService:
    def test_returns_paginated_events(self, env):
        seed_doc(env)
        env.events.count_documents.return_value = 1
        env.events.find.return_value = [event_row()]

        result = DocumentService().list_history(
            VALID_ID, viewer_id="ged-001", is_admin=False
        )

        assert isinstance(result, PaginatedHistory)
        assert (result.total, result.page, result.page_size) == (1, 1, 20)
        assert result.items[0].event_id == "evt-0001"
        assert result.items[0].action == "imported"

    def test_is_sorted_newest_first_and_paginated(self, env):
        seed_doc(env)
        env.events.count_documents.return_value = 5
        env.events.find.return_value = [event_row()]

        DocumentService().list_history(
            VALID_ID, page=2, page_size=2,
            viewer_id="ged-001", is_admin=False,
        )

        kwargs = env.events.find.call_args.kwargs
        assert kwargs["sort"] == [
            ("date_creation", -1), ("_id", -1)
        ]
        assert kwargs["skip"] == 2
        assert kwargs["limit"] == 2

    def test_pagination_is_clamped(self, env):
        seed_doc(env)
        env.events.count_documents.return_value = 0
        env.events.find.return_value = []

        DocumentService().list_history(
            VALID_ID, page=0, page_size=999,
            viewer_id="ged-001", is_admin=False,
        )

        kwargs = env.events.find.call_args.kwargs
        assert kwargs["skip"] == 0
        assert kwargs["limit"] == 20

    def test_action_filter_is_passed_to_query(self, env):
        seed_doc(env)
        env.events.count_documents.return_value = 1
        env.events.find.return_value = [event_row(action="validated")]

        result = DocumentService().list_history(
            VALID_ID, action="validated",
            viewer_id="ged-001", is_admin=False,
        )

        query = env.events.find.call_args.args[0]
        assert query["action"] == "validated"
        assert query["document_id"] == ObjectId(VALID_ID)
        assert result.items[0].action == "validated"

    def test_unknown_action_raises_422(self, env):
        seed_doc(env)

        with pytest.raises(DocumentValidationError):
            DocumentService().list_history(
                VALID_ID, action="pas-une-action",
                viewer_id="ged-001", is_admin=False,
            )
        env.events.find.assert_not_called()

    def test_date_range_is_utc_and_inclusive(self, env):
        seed_doc(env)
        env.events.count_documents.return_value = 0
        env.events.find.return_value = []

        DocumentService().list_history(
            VALID_ID, date_debut=date(2024, 3, 1),
            date_fin=date(2024, 3, 31),
            viewer_id="ged-001", is_admin=False,
        )

        rng = env.events.find.call_args.args[0]["date_creation"]
        assert rng["$gte"] == datetime(2024, 3, 1, tzinfo=timezone.utc)
        assert rng["$lt"] == datetime(2024, 4, 1, tzinfo=timezone.utc)

    def test_cross_user_document_returns_404(self, env):
        seed_doc(env, owner_id="ged-999")

        with pytest.raises(DocumentNotFoundError):
            DocumentService().list_history(
                VALID_ID, viewer_id="ged-001", is_admin=False
            )
        env.events.find.assert_not_called()

    def test_deleted_document_returns_404_for_owner(self, env):
        seed_doc(env, statut="supprime")

        with pytest.raises(DocumentNotFoundError):
            DocumentService().list_history(
                VALID_ID, viewer_id="ged-001", is_admin=False
            )

    def test_admin_can_read_any_document_history(self, env):
        seed_doc(env, owner_id="ged-999")
        env.events.count_documents.return_value = 1
        env.events.find.return_value = [event_row()]

        result = DocumentService().list_history(
            VALID_ID, viewer_id="admin-001", is_admin=True
        )

        assert result.total == 1

    def test_invalid_document_id_returns_404(self, env):
        env.docs.find_one.return_value = None

        with pytest.raises(DocumentNotFoundError):
            DocumentService().list_history(
                "pas-un-id", viewer_id="ged-001", is_admin=False
            )

    def test_read_is_strictly_read_only(self, env):
        """Aucune écriture : ni $insert ni $update sur l'historique."""
        seed_doc(env)
        env.events.count_documents.return_value = 1
        env.events.find.return_value = [event_row()]

        DocumentService().list_history(
            VALID_ID, viewer_id="ged-001", is_admin=False
        )

        env.events.insert_one.assert_not_called()
        env.events.update_one.assert_not_called()
        env.events.delete_one.assert_not_called()
        env.docs.update_one.assert_not_called()

    def test_values_are_sanitized_on_read(self, env):
        seed_doc(env)
        env.events.count_documents.return_value = 1
        env.events.find.return_value = [
            event_row(
                previous_value="s" * 500,
                changes={
                    "titre": "Facture",
                    "password": "super-secret",
                    "token": "abc",
                },
                extras={"motif": "t" * 500},
            )
        ]

        item = DocumentService().list_history(
            VALID_ID, viewer_id="ged-001", is_admin=False
        ).items[0]

        assert len(item.previous_value) == 200
        assert "password" not in item.changes
        assert "token" not in item.changes
        assert item.changes["titre"] == "Facture"
        assert len(item.extras["motif"]) == 200

    def test_missing_event_fields_have_safe_defaults(self, env):
        seed_doc(env)
        env.events.count_documents.return_value = 1
        env.events.find.return_value = [
            {
                "event_id": "evt-0002",
                "document_id": ObjectId(VALID_ID),
                "action": "status_changed",
                "date_creation": datetime(
                    2024, 3, 6, tzinfo=timezone.utc
                ),
            }
        ]

        item = DocumentService().list_history(
            VALID_ID, viewer_id="ged-001", is_admin=False
        ).items[0]

        assert item.outcome == "success"
        assert item.extras == {}
        assert item.previous_value is None


# ---------------------------------------------------------------------------
# Route HTTP
# ---------------------------------------------------------------------------

class TestHistoryRoute:
    @pytest.fixture(autouse=True)
    def _clean(self):
        app.dependency_overrides.clear()
        yield
        app.dependency_overrides.clear()

    @staticmethod
    def _override(user) -> None:
        from app.modules.auth.dependencies import get_current_user
        app.dependency_overrides[get_current_user] = lambda: user

    @patch("app.modules.documents.router.DocumentService")
    def test_route_passes_filters_and_scope(self, mock_cls):
        self._override(GedUser(
            id="ged-001", nom="User", prenom="GED",
            email="ged@example.com",
        ))
        mock_cls.return_value.list_history.return_value = PaginatedHistory(
            items=[], total=0, page=1, page_size=20
        )

        response = client.get(
            f"/api/v1/documents/{VALID_ID}/history",
            params={
                "action": "validated",
                "page": 2,
                "page_size": 5,
                "date_debut": "2024-01-01",
                "date_fin": "2024-12-31",
            },
        )

        assert response.status_code == status.HTTP_200_OK
        kwargs = mock_cls.return_value.list_history.call_args.kwargs
        assert kwargs["document_id"] == VALID_ID
        assert kwargs["action"] == "validated"
        assert kwargs["page"] == 2
        assert kwargs["page_size"] == 5
        assert kwargs["date_debut"] == date(2024, 1, 1)
        assert kwargs["date_fin"] == date(2024, 12, 31)
        assert kwargs["viewer_id"] == "ged-001"
        assert kwargs["is_admin"] is False

    @patch("app.modules.documents.router.DocumentService")
    def test_admin_scope_flag(self, mock_cls):
        self._override(Admin(
            id="admin-001", nom="Admin", prenom="Test",
            email="admin@example.com",
        ))
        mock_cls.return_value.list_history.return_value = PaginatedHistory(
            items=[], total=0, page=1, page_size=20
        )

        response = client.get(f"/api/v1/documents/{VALID_ID}/history")

        assert response.status_code == status.HTTP_200_OK
        kwargs = mock_cls.return_value.list_history.call_args.kwargs
        assert kwargs["is_admin"] is True

    @patch("app.modules.documents.router.DocumentService")
    def test_cross_user_maps_to_404(self, mock_cls):
        self._override(GedUser(
            id="ged-001", nom="User", prenom="GED",
            email="ged@example.com",
        ))
        mock_cls.return_value.list_history.side_effect = (
            DocumentNotFoundError("Document introuvable.")
        )

        response = client.get(f"/api/v1/documents/{VALID_ID}/history")

        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert response.json()["detail"] == "Document introuvable."

    @patch("app.modules.documents.router.DocumentService")
    def test_invalid_action_maps_to_422(self, mock_cls):
        self._override(Admin(
            id="admin-001", nom="Admin", prenom="Test",
            email="admin@example.com",
        ))
        mock_cls.return_value.list_history.side_effect = (
            DocumentValidationError("Action d'historique invalide.")
        )

        response = client.get(
            f"/api/v1/documents/{VALID_ID}/history",
            params={"action": "invalide"},
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT

    @patch("app.modules.permissions.dependencies.has_permission")
    @patch("app.modules.documents.router.DocumentService")
    def test_missing_read_permission_returns_403(
        self, mock_cls, mock_has_permission
    ):
        self._override(GedUser(
            id="ged-001", nom="User", prenom="GED",
            email="ged@example.com",
        ))
        mock_has_permission.return_value = False

        response = client.get(f"/api/v1/documents/{VALID_ID}/history")

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert "documents:read" in response.json()["detail"]
        mock_cls.assert_not_called()

    @patch("app.modules.documents.router.DocumentService")
    def test_unauthenticated_returns_401(self, mock_cls):
        app.dependency_overrides[get_user_dao] = lambda: MagicMock(
            spec=UserDAO
        )
        app.dependency_overrides[get_compte_dao] = lambda: MagicMock(
            spec=CompteDAO
        )

        response = client.get(f"/api/v1/documents/{VALID_ID}/history")

        assert response.status_code == status.HTTP_401_UNAUTHORIZED
        mock_cls.assert_not_called()
