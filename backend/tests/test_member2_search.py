"""Tests Member 2 : recherche avancée paginée (service + route).

Aucune base réelle : le DAO est exécuté sur une collection MongoDB
mockée, ce qui permet de vérifier le pipeline d'agrégation construit
(scope, filtres, échappement regex, tri déterministe, pagination).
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
from app.modules.documents.exceptions import DocumentValidationError
from app.modules.documents.schema import PaginatedSearchDocuments
from app.modules.documents.service import DocumentService
from app.modules.users.dao import UserDAO
from app.modules.users.model import Admin, GedUser

VALID_ID = "507f1f77bcf86cd799439011"
client = TestClient(app)


# ---------------------------------------------------------------------------
# Fixtures / helpers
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
        versions_mock = store.setdefault("document_versions", MagicMock())
        versions_mock.find_one.return_value = None
        yield SimpleNamespace(
            db=db,
            docs=store.setdefault("documents", MagicMock()),
            vers=versions_mock,
        )


def search_row(**overrides) -> dict:
    row = {
        "_id": ObjectId(VALID_ID),
        "titre": "Facture fournisseur",
        "description": "Achat de fournitures de bureau",
        "category_id": None,
        "owner_id": "ged-001",
        "metadata": {"numero": "F-42"},
        "statut": "actif",
        "validation_status": "pending",
        "current_version": 1,
        "date_creation": "2024-03-05T10:00:00Z",
        "date_modification": "2024-03-05T10:00:00Z",
        "version_courante": [],
        "analyse": [],
    }
    row.update(overrides)
    return row


def facet(items=None, total: int = 0) -> dict:
    return {
        "items": items if items is not None else [],
        "total": [{"count": total}] if total else [],
    }


def pipeline_of(env) -> list[dict]:
    return env.docs.aggregate.call_args.args[0]


def base_match(env) -> dict:
    return pipeline_of(env)[0]["$match"]


def stage(pipeline: list[dict], key: str) -> dict | None:
    for p in pipeline:
        if key in p:
            return p
    return None


# ---------------------------------------------------------------------------
# Périmètre de propriété
# ---------------------------------------------------------------------------

class TestSearchScope:
    def test_ged_user_is_scoped_to_his_own_active_docs(self, env):
        env.docs.aggregate.return_value = [facet([search_row()], 1)]

        result = DocumentService().search_documents(
            viewer_id="ged-001", is_admin=False
        )

        assert isinstance(result, PaginatedSearchDocuments)
        assert result.total == 1
        assert result.items[0].titre == "Facture fournisseur"
        assert base_match(env) == {
            "owner_id": "ged-001",
            "statut": "actif",
        }

    def test_ged_user_cannot_request_deleted_docs(self, env):
        env.docs.aggregate.return_value = [facet([], 0)]

        DocumentService().search_documents(
            statut="tous", viewer_id="ged-001", is_admin=False
        )

        # statut forcé à actif : un GED_USER ne voit jamais les supprimés.
        assert base_match(env)["statut"] == "actif"

    def test_admin_scope_is_global_by_default(self, env):
        env.docs.aggregate.return_value = [facet([], 0)]

        DocumentService().search_documents(
            viewer_id="admin-001", is_admin=True
        )

        assert base_match(env) == {"statut": "actif"}

    def test_admin_can_include_deleted_docs(self, env):
        env.docs.aggregate.return_value = [facet([], 0)]

        DocumentService().search_documents(
            statut="tous", viewer_id="admin-001", is_admin=True
        )

        assert "statut" not in base_match(env)

    def test_admin_can_filter_by_owner(self, env):
        env.docs.aggregate.return_value = [facet([], 0)]

        DocumentService().search_documents(
            owner_id="ged-007", statut="supprime",
            viewer_id="admin-001", is_admin=True,
        )

        assert base_match(env) == {
            "statut": "supprime",
            "owner_id": "ged-007",
        }


# ---------------------------------------------------------------------------
# Filtres
# ---------------------------------------------------------------------------

class TestSearchFilters:
    def test_pending_validation_matches_legacy_documents(self, env):
        env.docs.aggregate.return_value = [facet([], 0)]

        DocumentService().search_documents(
            statut_validation="pending",
            viewer_id="ged-001", is_admin=False,
        )

        assert base_match(env)["$or"] == [
            {"validation_status": "pending"},
            {"validation_status": {"$exists": False}},
            {"validation_status": None},
        ]

    def test_validated_filter_is_exact(self, env):
        env.docs.aggregate.return_value = [facet([], 0)]

        DocumentService().search_documents(
            statut_validation="validated",
            viewer_id="admin-001", is_admin=True,
        )

        assert base_match(env)["validation_status"] == "validated"

    def test_analysis_status_is_applied_as_post_lookup_match(self, env):
        env.docs.aggregate.return_value = [facet([], 0)]

        DocumentService().search_documents(
            statut_analyse="completed",
            viewer_id="ged-001", is_admin=False,
        )

        matches = [
            p["$match"] for p in pipeline_of(env) if "$match" in p
        ]
        assert {"analyse.statut": "completed"} in matches

    def test_date_range_is_utc_and_fin_inclusive(self, env):
        env.docs.aggregate.return_value = [facet([], 0)]

        DocumentService().search_documents(
            date_debut=date(2024, 1, 1), date_fin=date(2024, 1, 31),
            viewer_id="ged-001", is_admin=False,
        )

        rng = base_match(env)["date_creation"]
        assert rng["$gte"] == datetime(2024, 1, 1, tzinfo=timezone.utc)
        # Inclusif sur toute la journée du 31.
        assert rng["$lt"] == datetime(2024, 2, 1, tzinfo=timezone.utc)

    def test_category_filter_is_passed(self, env):
        env.docs.aggregate.return_value = [facet([], 0)]

        DocumentService().search_documents(
            category_id="507f1f77bcf86cd799439099",
            viewer_id="admin-001", is_admin=True,
        )

        assert base_match(env)["category_id"] == (
            "507f1f77bcf86cd799439099"
        )

    @pytest.mark.parametrize(
        "kwargs",
        [
            {"statut": "inconnu"},
            {"statut_validation": "peut-etre"},
            {"statut_analyse": "inconnu"},
            {"sort": "taille"},
            {"order": "up"},
        ],
    )
    def test_invalid_filters_raise_422(self, env, kwargs):
        with pytest.raises(DocumentValidationError):
            DocumentService().search_documents(
                viewer_id="admin-001", is_admin=True, **kwargs
            )
        env.docs.aggregate.assert_not_called()

    def test_pagination_is_clamped(self, env):
        env.docs.aggregate.return_value = [facet([], 0)]

        DocumentService().search_documents(
            page=0, page_size=0, viewer_id="admin-001", is_admin=True
        )
        DocumentService().search_documents(
            page=2, page_size=500, viewer_id="admin-001", is_admin=True
        )

        first = env.docs.aggregate.call_args_list[0].args[0]
        second = env.docs.aggregate.call_args_list[1].args[0]
        facet_stage = first[-1]["$facet"]
        assert facet_stage["items"][0] == {"$skip": 0}
        assert facet_stage["items"][1] == {"$limit": 20}
        second_facet = second[-1]["$facet"]
        assert second_facet["items"][0] == {"$skip": 20}
        assert second_facet["items"][1] == {"$limit": 20}


# ---------------------------------------------------------------------------
# Requête q (pertinence déterministe)
# ---------------------------------------------------------------------------

class TestSearchQuery:
    @staticmethod
    def _or_match(env) -> list[dict]:
        for p in pipeline_of(env):
            if "$match" in p and "$or" in p["$match"]:
                return p["$match"]["$or"]
        raise AssertionError("clause $or absente du pipeline")

    def test_q_escapes_regex_metacharacters(self, env):
        env.docs.aggregate.return_value = [facet([], 0)]

        DocumentService().search_documents(
            q="a(b)c + 1.2", viewer_id="ged-001", is_admin=False
        )

        clauses = self._or_match(env)
        titre = next(c for c in clauses if "titre" in c)
        assert titre["titre"] == {
            # re.escape : aucune métacaractère regex interprétée
            # (espace également échappé par re.escape).
            "$regex": r"a\(b\)c\ \+\ 1\.2",
            "$options": "i",
        }

    def test_q_covers_every_required_field(self, env):
        env.docs.aggregate.return_value = [facet([], 0)]

        DocumentService().search_documents(
            q="facture", viewer_id="ged-001", is_admin=False
        )

        fields = {
            key
            for clause in self._or_match(env)
            for key in clause
            if key != "$expr"
        }
        assert {
            "titre",
            "description",
            "version_courante.filename",
            "analyse.texte_extrait",
            "analyse.resume",
            "analyse.mots_cles",
            "analyse.entites.dates",
            "analyse.entites.montants",
            "analyse.entites.emails",
            "analyse.entites.telephones",
            "analyse.entites.numeros",
            "analyse.entites.pourcentages",
        } <= fields
        # Métadonnées : objet dynamique, évalué par $expr/$objectToArray.
        assert any("$expr" in clause for clause in self._or_match(env))

    def test_q_adds_relevance_and_sorts_score_then_date(self, env):
        env.docs.aggregate.return_value = [facet([], 0)]

        DocumentService().search_documents(
            q="facture", viewer_id="ged-001", is_admin=False
        )

        pipeline = pipeline_of(env)
        assert stage(pipeline, "$addFields") is not None
        sort_stage = pipeline[-2]["$sort"]
        # Document d'agrégation (pas une liste de tuples) : l'ordre des
        # clés est l'ordre de tri déterministe.
        assert sort_stage == {
            "_relevance": -1,
            "date_creation": -1,
            "_id": -1,
        }
        assert list(sort_stage) == ["_relevance", "date_creation", "_id"]

    def test_without_q_sorts_by_date_desc_deterministically(self, env):
        env.docs.aggregate.return_value = [facet([], 0)]

        DocumentService().search_documents(
            viewer_id="ged-001", is_admin=False
        )

        pipeline = pipeline_of(env)
        assert stage(pipeline, "$addFields") is None
        assert pipeline[-2]["$sort"] == {
            "date_creation": -1,
            "_id": -1,
        }

    def test_sort_by_title_ascending(self, env):
        env.docs.aggregate.return_value = [facet([], 0)]

        DocumentService().search_documents(
            sort="titre", order="asc",
            viewer_id="admin-001", is_admin=True,
        )

        assert pipeline_of(env)[-2]["$sort"] == {
            "titre": 1,
            "date_creation": -1,
            "_id": -1,
        }

    def test_whitespace_query_is_treated_as_empty(self, env):
        env.docs.aggregate.return_value = [facet([], 0)]

        DocumentService().search_documents(
            q="   ", viewer_id="ged-001", is_admin=False
        )

        assert stage(pipeline_of(env), "$addFields") is None


# ---------------------------------------------------------------------------
# Réponse (extrait court)
# ---------------------------------------------------------------------------

class TestSearchResponse:
    def test_extrait_is_a_short_window_around_match(self, env):
        long_text = "préambule " * 60 + "FACTURESPÉCIFIQUE" + " suite" * 60
        env.docs.aggregate.return_value = [
            facet(
                [
                    search_row(
                        titre="Rapport annuel",
                        analyse=[
                            {
                                "statut": "completed",
                                "texte_extrait": long_text,
                            }
                        ],
                    )
                ],
                1,
            )
        ]

        result = DocumentService().search_documents(
            q="facturespécifique",
            viewer_id="ged-001", is_admin=False,
        )

        extrait = result.items[0].extrait
        assert extrait is not None
        assert "FACTURESPÉCIFIQUE" in extrait
        # Fenêtre courte : jamais le texte complet.
        assert len(extrait) < len(long_text)
        assert len(extrait) <= 180
        assert extrait.startswith("…")

    def test_no_extrait_without_query(self, env):
        env.docs.aggregate.return_value = [facet([search_row()], 1)]

        result = DocumentService().search_documents(
            viewer_id="ged-001", is_admin=False
        )

        assert result.items[0].extrait is None

    def test_response_exposes_validation_fields(self, env):
        env.docs.aggregate.return_value = [
            facet([search_row(validation_status="validated")], 1)
        ]

        result = DocumentService().search_documents(
            viewer_id="ged-001", is_admin=False
        )

        assert result.items[0].validation_status == "validated"

    def test_legacy_document_is_exposed_as_pending(self, env):
        row = search_row()
        del row["validation_status"]
        env.docs.aggregate.return_value = [facet([row], 1)]

        result = DocumentService().search_documents(
            viewer_id="ged-001", is_admin=False
        )

        assert result.items[0].validation_status == "pending"

    def test_pagination_metadata_is_returned(self, env):
        env.docs.aggregate.return_value = [facet([search_row()], 7)]

        result = DocumentService().search_documents(
            page=3, page_size=2, viewer_id="ged-001", is_admin=False
        )

        assert (result.total, result.page, result.page_size) == (7, 3, 2)
        assert len(result.items) == 1


# ---------------------------------------------------------------------------
# Route HTTP
# ---------------------------------------------------------------------------

class TestSearchRoute:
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
    def _make_search_result() -> PaginatedSearchDocuments:
        return PaginatedSearchDocuments(items=[], total=0, page=1,
                                        page_size=20)

    @patch("app.modules.documents.router.DocumentService")
    def test_route_is_reachable_and_scopes_ged_user(self, mock_cls):
        self._override(GedUser(
            id="ged-001", nom="User", prenom="GED",
            email="ged@example.com",
        ))
        mock_cls.return_value.search_documents.return_value = (
            self._make_search_result()
        )

        response = client.get(
            "/api/v1/documents/search",
            params={"q": "facture", "page": 2, "page_size": 10},
        )

        assert response.status_code == status.HTTP_200_OK
        kwargs = mock_cls.return_value.search_documents.call_args.kwargs
        assert kwargs["q"] == "facture"
        assert kwargs["page"] == 2
        assert kwargs["page_size"] == 10
        assert kwargs["owner_id"] == "ged-001"
        assert kwargs["viewer_id"] == "ged-001"
        assert kwargs["is_admin"] is False

    @patch("app.modules.documents.router.DocumentService")
    def test_admin_keeps_owner_filter(self, mock_cls):
        self._override(Admin(
            id="admin-001", nom="Admin", prenom="Test",
            email="admin@example.com",
        ))
        mock_cls.return_value.search_documents.return_value = (
            self._make_search_result()
        )

        response = client.get(
            "/api/v1/documents/search",
            params={"owner_id": "ged-007", "statut": "tous"},
        )

        assert response.status_code == status.HTTP_200_OK
        kwargs = mock_cls.return_value.search_documents.call_args.kwargs
        assert kwargs["owner_id"] == "ged-007"
        assert kwargs["statut"] == "tous"
        assert kwargs["is_admin"] is True

    @patch("app.modules.documents.router.DocumentService")
    def test_invalid_filter_maps_to_422(self, mock_cls):
        self._override(Admin(
            id="admin-001", nom="Admin", prenom="Test",
            email="admin@example.com",
        ))
        mock_cls.return_value.search_documents.side_effect = (
            DocumentValidationError("Statut invalide.")
        )

        response = client.get(
            "/api/v1/documents/search", params={"statut": "x"}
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

        response = client.get("/api/v1/documents/search")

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

        response = client.get("/api/v1/documents/search")

        assert response.status_code == status.HTTP_401_UNAUTHORIZED
        mock_cls.assert_not_called()

    @patch("app.modules.documents.router.DocumentService")
    def test_detail_route_still_works_alongside_search(self, mock_cls):
        """La route /search ne doit pas être capturée par /{document_id}."""
        self._override(GedUser(
            id="ged-001", nom="User", prenom="GED",
            email="ged@example.com",
        ))
        mock_cls.return_value.get_document.side_effect = (
            DocumentValidationError("x")
        )
        mock_cls.return_value.search_documents.return_value = (
            self._make_search_result()
        )

        detail = client.get(f"/api/v1/documents/{VALID_ID}")
        search = client.get("/api/v1/documents/search")

        assert detail.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert search.status_code == status.HTTP_200_OK
