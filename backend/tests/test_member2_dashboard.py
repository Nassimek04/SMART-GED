"""Tests Member 2 : tableau de bord / statistiques (service + route).

Vérifie les agrégations construites, la portée GED_USER limitée à ses
documents actifs, la portée ADMIN globale (supprimés inclus), les
compteurs par catégorie/statut/taille/récents/activité/uploads par mois
et la permission ``documents:read`` (403).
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
from app.modules.dashboard.schema import DashboardStatsResponse
from app.modules.dashboard.service import DashboardService
from app.modules.users.dao import UserDAO
from app.modules.users.model import Admin, GedUser

VALID_ID = "507f1f77bcf86cd799439011"
OTHER_ID = "507f1f77bcf86cd799439012"
CAT_ID = ObjectId("507f1f77bcf86cd799439099")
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
    yield SimpleNamespace(
        db=db,
        docs=store.setdefault("documents", MagicMock()),
        cats=store.setdefault("categories", MagicMock()),
        events=store.setdefault("document_history_events", MagicMock()),
    )


def month_label(offset: int = 0) -> str:
    """Libellé UTC du mois décalé de ``offset`` mois (négatif = passé)."""
    today = datetime.now(timezone.utc)
    year, month = today.year, today.month
    month += offset
    while month <= 0:
        month += 12
        year -= 1
    while month > 12:
        month -= 12
        year += 1
    return f"{year:04d}-{month:02d}"


def facet(**overrides) -> dict:
    base = {
        "par_statut": [
            {"_id": "actif", "count": 3},
            {"_id": "supprime", "count": 1},
        ],
        "par_categorie": [
            {"_id": CAT_ID, "count": 2},
            {"_id": None, "count": 1},
            {"_id": "507f1f77bcf86cd799439077", "count": 1},
        ],
        "par_statut_validation": [
            {"_id": "pending", "count": 2},
            {"_id": "validated", "count": 1},
            {"_id": "rejected", "count": 1},
        ],
        "par_statut_analyse": [
            {"_id": "completed", "count": 2},
            {"_id": "pending", "count": 1},
            {"_id": "sans_analyse", "count": 1},
        ],
        "taille": [{"total": 12345}],
        "recents": [
            {
                "_id": ObjectId(VALID_ID),
                "titre": "Facture fournisseur",
                "statut": "actif",
                "validation_status": "validated",
                "category_id": CAT_ID,
                "date_creation": datetime(
                    2024, 3, 5, 10, 0, tzinfo=timezone.utc
                ),
            },
            {
                "_id": ObjectId(OTHER_ID),
                "titre": "Ancien document",
                "statut": "actif",
                # Pas de validation_status : document antérieur.
                "category_id": None,
                "date_creation": datetime(
                    2024, 3, 4, 10, 0, tzinfo=timezone.utc
                ),
            },
        ],
        "uploads": [
            {"_id": month_label(0), "count": 3},
            {"_id": month_label(-2), "count": 1},
        ],
    }
    base.update(overrides)
    return base


def event_row(**overrides) -> dict:
    row = {
        "event_id": "evt-0001",
        "document_id": ObjectId(VALID_ID),
        "document_version": 1,
        "actor_id": "ged-001",
        "action": "validated",
        "outcome": "success",
        "extras": {"resultat": "validated"},
        "date_creation": datetime(2024, 3, 6, 9, 0, tzinfo=timezone.utc),
    }
    row.update(overrides)
    return row


def setup_events(env, rows):
    cursor = MagicMock()
    cursor.sort.return_value = cursor
    cursor.limit.return_value = rows
    env.events.find.return_value = cursor
    return cursor


def setup_categories(env, rows=None):
    env.cats.find.return_value = rows if rows is not None else [
        {"_id": CAT_ID, "nom": "Facture"},
    ]


def simple_stats(**overrides) -> DashboardStatsResponse:
    base = dict(
        perimetre="mes_documents",
        total_documents=3,
        documents_actifs=3,
        documents_supprimes=None,
        par_categorie=[],
        par_statut_validation={
            "pending": 2, "validated": 1, "rejected": 0
        },
        par_statut_analyse={
            "pending": 0, "processing": 0, "completed": 2,
            "partial": 0, "failed": 0, "sans_analyse": 1,
        },
        documents_sans_analyse=1,
        taille_totale_octets=12345,
        documents_recents=[],
        activite_recente=[],
        uploads_par_mois=[],
    )
    base.update(overrides)
    return DashboardStatsResponse(**base)


# ---------------------------------------------------------------------------
# Service : portée et agrégation
# ---------------------------------------------------------------------------

class TestDashboardScope:
    def test_ged_scope_is_own_active_documents_only(self, env):
        env.docs.aggregate.return_value = [facet()]
        setup_categories(env)
        env.docs.distinct.return_value = [ObjectId(VALID_ID)]
        setup_events(env, [])

        result = DashboardService(env.db).stats(
            viewer_id="ged-001", is_admin=False
        )

        pipeline = env.docs.aggregate.call_args.args[0]
        assert pipeline[0] == {
            "$match": {"owner_id": "ged-001", "statut": "actif"}
        }
        assert result.perimetre == "mes_documents"

    def test_admin_scope_is_global(self, env):
        env.docs.aggregate.return_value = [facet()]
        setup_categories(env)
        setup_events(env, [])

        result = DashboardService(env.db).stats(
            viewer_id="admin-001", is_admin=True
        )

        pipeline = env.docs.aggregate.call_args.args[0]
        assert pipeline[0] == {"$match": {}}
        assert result.perimetre == "global"
        env.docs.distinct.assert_not_called()

    def test_pipeline_looks_up_current_version_and_analysis(self, env):
        env.docs.aggregate.return_value = [facet()]
        setup_categories(env)
        setup_events(env, [])

        DashboardService(env.db).stats(
            viewer_id="admin-001", is_admin=True
        )

        pipeline = env.docs.aggregate.call_args.args[0]
        stages = [next(iter(p)) for p in pipeline]
        assert stages.count("$lookup") == 3
        assert "$facet" in stages
        facet_stage = pipeline[-1]["$facet"]
        assert set(facet_stage) >= {
            "par_statut", "par_categorie", "par_statut_validation",
            "par_statut_analyse", "par_cycle_de_vie", "taille", "recents", "uploads",
        }


# ---------------------------------------------------------------------------
# Service : valeurs calculées
# ---------------------------------------------------------------------------

class TestDashboardValues:
    def _stats(self, env, admin=False):
        env.docs.aggregate.return_value = [facet()]
        setup_categories(env)
        env.docs.distinct.return_value = [ObjectId(VALID_ID)]
        setup_events(env, [event_row()])
        return DashboardService(env.db).stats(
            viewer_id="admin-001" if admin else "ged-001",
            is_admin=admin,
        )

    def test_totals_admin_includes_deleted(self, env):
        result = self._stats(env, admin=True)

        assert result.total_documents == 4
        assert result.documents_actifs == 3
        assert result.documents_supprimes == 1

    def test_deleted_count_is_hidden_for_ged_user(self, env):
        result = self._stats(env)

        assert result.documents_actifs == 3
        assert result.documents_supprimes is None

    def test_categories_use_real_names_with_fallback(self, env):
        result = self._stats(env)

        by_id = {c.category_id: c for c in result.par_categorie}
        assert by_id[str(CAT_ID)].nom == "Facture"
        assert by_id[str(CAT_ID)].count == 2
        assert by_id[None].nom == "Sans catégorie"
        assert by_id[None].count == 1
        # Catégorie inconnue (supprimée entre-temps) : repli explicite.
        assert by_id["507f1f77bcf86cd799439077"].nom == "Sans catégorie"

    def test_validation_status_keys_are_always_present(self, env):
        result = self._stats(env)

        assert result.par_statut_validation == {
            "pending": 2, "validated": 1, "rejected": 1
        }

    def test_analysis_status_keys_and_sans_analyse(self, env):
        result = self._stats(env)

        assert result.par_statut_analyse == {
            "pending": 1,
            "processing": 0,
            "completed": 2,
            "partial": 0,
            "failed": 0,
            "sans_analyse": 1,
        }
        assert result.documents_sans_analyse == 1

    def test_total_size_comes_from_current_versions(self, env):
        assert self._stats(env).taille_totale_octets == 12345

    def test_recent_documents_mapping_and_legacy_pending(self, env):
        result = self._stats(env)

        assert len(result.documents_recents) == 2
        first, second = result.documents_recents
        assert first.titre == "Facture fournisseur"
        assert first.validation_status == "validated"
        assert first.category_id == str(CAT_ID)
        # Ancien document sans validation_status : exposé pending.
        assert second.validation_status == "pending"
        assert second.category_id is None

    def test_recent_activity_for_ged_is_scoped_to_his_documents(
        self, env
    ):
        result = self._stats(env)

        query = env.events.find.call_args.args[0]
        assert query == {
            "document_id": {"$in": [ObjectId(VALID_ID)]}
        }
        assert env.events.find.return_value.sort.call_args.args[0] == [
            ("date_creation", -1), ("_id", -1)
        ]
        assert env.events.find.return_value.limit.call_args.args[0] == 10
        assert len(result.activite_recente) == 1
        assert result.activite_recente[0].action == "validated"
        assert result.activite_recente[0].extras["resultat"] == "validated"

    def test_recent_activity_for_admin_is_global(self, env):
        self._stats(env, admin=True)

        assert env.events.find.call_args.args[0] == {}

    def test_uploads_per_month_zero_filled_over_12_months(self, env):
        result = self._stats(env)

        assert len(result.uploads_par_mois) == 12
        assert result.uploads_par_mois[0].mois == month_label(0)
        assert result.uploads_par_mois[0].count == 3
        assert result.uploads_par_mois[1].mois == month_label(-1)
        assert result.uploads_par_mois[1].count == 0
        assert result.uploads_par_mois[2].mois == month_label(-2)
        assert result.uploads_par_mois[2].count == 1
        assert sum(m.count for m in result.uploads_par_mois) == 4

    def test_empty_scope_returns_zeroed_stats(self, env):
        env.docs.aggregate.return_value = [{
            "par_statut": [],
            "par_categorie": [],
            "par_statut_validation": [],
            "par_statut_analyse": [],
            "taille": [],
            "recents": [],
            "uploads": [],
        }]
        setup_categories(env, [])
        env.docs.distinct.return_value = []

        result = DashboardService(env.db).stats(
            viewer_id="ged-001", is_admin=False
        )

        assert result.total_documents == 0
        assert result.documents_actifs == 0
        assert result.taille_totale_octets == 0
        assert result.documents_sans_analyse == 0
        assert result.par_statut_validation == {
            "pending": 0, "validated": 0, "rejected": 0
        }
        assert result.par_statut_analyse["completed"] == 0
        assert result.par_statut_analyse["sans_analyse"] == 0
        assert result.documents_recents == []
        assert result.activite_recente == []
        assert len(result.uploads_par_mois) == 12
        assert all(m.count == 0 for m in result.uploads_par_mois)
        # Aucun document : l'historique n'est même pas interrogé.
        env.events.find.assert_not_called()

    def test_read_is_read_only(self, env):
        self._stats(env, admin=True)

        env.docs.insert_one.assert_not_called()
        env.docs.update_one.assert_not_called()
        env.events.insert_one.assert_not_called()
        env.events.update_one.assert_not_called()


# ---------------------------------------------------------------------------
# Routes HTTP
# ---------------------------------------------------------------------------

class TestDashboardRoute:
    @pytest.fixture(autouse=True)
    def _clean(self):
        app.dependency_overrides.clear()
        yield
        app.dependency_overrides.clear()

    @staticmethod
    def _override(user) -> None:
        from app.modules.auth.dependencies import get_current_user
        app.dependency_overrides[get_current_user] = lambda: user

    @patch("app.modules.dashboard.router.DashboardService")
    def test_ged_route_scope(self, mock_cls):
        self._override(GedUser(
            id="ged-001", nom="User", prenom="GED",
            email="ged@example.com",
        ))
        mock_cls.return_value.stats.return_value = simple_stats()

        response = client.get("/api/v1/dashboard/stats")

        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert data["perimetre"] == "mes_documents"
        assert data["total_documents"] == 3
        assert data["documents_supprimes"] is None
        assert data["par_statut_validation"]["validated"] == 1
        kwargs = mock_cls.return_value.stats.call_args.kwargs
        assert kwargs["viewer_id"] == "ged-001"
        assert kwargs["is_admin"] is False

    @patch("app.modules.dashboard.router.DashboardService")
    def test_admin_route_scope(self, mock_cls):
        self._override(Admin(
            id="admin-001", nom="Admin", prenom="Test",
            email="admin@example.com",
        ))
        mock_cls.return_value.stats.return_value = simple_stats(
            perimetre="global", documents_supprimes=1
        )

        response = client.get("/api/v1/dashboard/stats")

        assert response.status_code == status.HTTP_200_OK
        assert response.json()["documents_supprimes"] == 1
        kwargs = mock_cls.return_value.stats.call_args.kwargs
        assert kwargs["viewer_id"] == "admin-001"
        assert kwargs["is_admin"] is True

    @patch("app.modules.permissions.dependencies.has_permission")
    @patch("app.modules.dashboard.router.DashboardService")
    def test_missing_read_permission_returns_403(
        self, mock_cls, mock_has_permission
    ):
        self._override(GedUser(
            id="ged-001", nom="User", prenom="GED",
            email="ged@example.com",
        ))
        mock_has_permission.return_value = False

        response = client.get("/api/v1/dashboard/stats")

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert "documents:read" in response.json()["detail"]
        mock_cls.assert_not_called()

    @patch("app.modules.dashboard.router.DashboardService")
    def test_unauthenticated_returns_401(self, mock_cls):
        app.dependency_overrides[get_user_dao] = lambda: MagicMock(
            spec=UserDAO
        )
        app.dependency_overrides[get_compte_dao] = lambda: MagicMock(
            spec=CompteDAO
        )

        response = client.get("/api/v1/dashboard/stats")

        assert response.status_code == status.HTTP_401_UNAUTHORIZED
        mock_cls.assert_not_called()
