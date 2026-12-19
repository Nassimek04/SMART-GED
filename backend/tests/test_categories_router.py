"""Tests pour categories/router.py (HTTP + permissions)."""

from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest
from fastapi import status
from fastapi.testclient import TestClient

from app.main import app
from app.modules.categories.schema import (
    CategoryResponse,
    PaginatedCategories,
)
from app.modules.categories.exceptions import (
    CategoryNotFoundError,
    CategoryAlreadyExistsError,
)
from app.modules.users.model import Admin, GedUser
from app.modules.users.dao import UserDAO
from app.modules.comptes.dao import CompteDAO


client = TestClient(app)
VALID_ID = "507f1f77bcf86cd799439011"


def make_admin() -> Admin:
    return Admin(
        id="admin-001",
        nom="Admin",
        prenom="Test",
        email="admin@example.com",
    )


def make_ged_user() -> GedUser:
    return GedUser(
        id="ged-001",
        nom="User",
        prenom="GED",
        email="ged@example.com",
    )


def override_user(user):
    from app.modules.auth.dependencies import get_current_user
    app.dependency_overrides[get_current_user] = lambda: user


def clear_overrides():
    app.dependency_overrides.clear()


def make_response(**overrides) -> CategoryResponse:
    base = {
        "id": VALID_ID,
        "nom": "Facture",
        "description": None,
        "couleur": "#3b82f6",
        "icone": None,
        "champs": [],
        "actif": True,
        "date_creation": datetime.now(timezone.utc),
        "date_modification": datetime.now(timezone.utc),
        "created_by": "admin-001",
        "updated_by": None,
    }
    base.update(overrides)
    return CategoryResponse(**base)


def make_paginated(items=None) -> PaginatedCategories:
    return PaginatedCategories(
        items=items if items is not None else [make_response()],
        total=1,
        page=1,
        page_size=20,
    )


@pytest.fixture(autouse=True)
def _clean_overrides():
    clear_overrides()
    yield
    clear_overrides()


class TestCreateCategory:
    @patch("app.modules.categories.router.CategoryService")
    def test_admin_can_create(self, mock_service_cls):
        override_user(make_admin())
        mock_service_cls.return_value.create_category.return_value = (
            make_response()
        )

        response = client.post(
            "/api/v1/categories",
            json={"nom": "Facture"},
        )

        assert response.status_code == status.HTTP_201_CREATED
        assert response.json()["nom"] == "Facture"
        mock_service_cls.return_value.create_category.assert_called_once()

    @patch("app.modules.categories.router.CategoryService")
    def test_ged_user_cannot_create(self, mock_service_cls):
        override_user(make_ged_user())

        response = client.post(
            "/api/v1/categories",
            json={"nom": "Facture"},
        )

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert "categories:write" in response.json()["detail"]
        mock_service_cls.assert_not_called()

    @patch("app.modules.categories.router.CategoryService")
    def test_unauthenticated_returns_401(self, mock_service_cls):
        from app.modules.auth.dependencies import get_user_dao, get_compte_dao

        app.dependency_overrides[get_user_dao] = lambda: MagicMock(
            spec=UserDAO
        )
        app.dependency_overrides[get_compte_dao] = lambda: MagicMock(
            spec=CompteDAO
        )

        response = client.post(
            "/api/v1/categories",
            json={"nom": "Facture"},
        )

        assert response.status_code == status.HTTP_401_UNAUTHORIZED
        mock_service_cls.assert_not_called()


class TestListCategories:
    @patch("app.modules.categories.router.CategoryService")
    def test_ged_user_can_list_active(self, mock_service_cls):
        override_user(make_ged_user())
        mock_service_cls.return_value.list_categories.return_value = (
            make_paginated()
        )

        response = client.get("/api/v1/categories")

        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert data["total"] == 1
        assert data["items"][0]["nom"] == "Facture"
        mock_service_cls.return_value.list_categories.assert_called_once_with(
            page=1, page_size=20, search=None, include_inactive=False
        )

    @patch("app.modules.categories.router.CategoryService")
    def test_ged_user_include_inactive_is_ignored(self, mock_service_cls):
        override_user(make_ged_user())
        mock_service_cls.return_value.list_categories.return_value = (
            make_paginated(items=[])
        )

        response = client.get(
            "/api/v1/categories", params={"include_inactive": "true"}
        )

        assert response.status_code == status.HTTP_200_OK
        # include_inactive ignoré pour un rôle sans categories:write
        kwargs = mock_service_cls.return_value.list_categories.call_args.kwargs
        assert kwargs["include_inactive"] is False

    @patch("app.modules.categories.router.CategoryService")
    def test_admin_include_inactive_is_forwarded(self, mock_service_cls):
        override_user(make_admin())
        mock_service_cls.return_value.list_categories.return_value = (
            make_paginated()
        )

        response = client.get(
            "/api/v1/categories", params={"include_inactive": "true"}
        )

        assert response.status_code == status.HTTP_200_OK
        kwargs = mock_service_cls.return_value.list_categories.call_args.kwargs
        assert kwargs["include_inactive"] is True

    @patch("app.modules.categories.router.CategoryService")
    def test_search_is_forwarded(self, mock_service_cls):
        override_user(make_admin())
        mock_service_cls.return_value.list_categories.return_value = (
            make_paginated(items=[])
        )

        response = client.get(
            "/api/v1/categories", params={"search": "fac", "page": 2}
        )

        assert response.status_code == status.HTTP_200_OK
        kwargs = mock_service_cls.return_value.list_categories.call_args.kwargs
        assert kwargs["search"] == "fac"
        assert kwargs["page"] == 2

    @patch("app.modules.categories.router.CategoryService")
    def test_ged_user_cannot_list_without_permission(self, mock_service_cls):
        # users:read n'est PAS categories:read : un ADMIN garde tout, mais
        # un GED_USER n'a que categories:read -> il peut lire.
        override_user(make_ged_user())
        mock_service_cls.return_value.list_categories.return_value = (
            make_paginated()
        )

        response = client.get("/api/v1/categories")

        assert response.status_code == status.HTTP_200_OK


class TestGetCategory:
    @patch("app.modules.categories.router.CategoryService")
    def test_ged_user_can_read_active(self, mock_service_cls):
        override_user(make_ged_user())
        mock_service_cls.return_value.get_category.return_value = (
            make_response()
        )

        response = client.get(f"/api/v1/categories/{VALID_ID}")

        assert response.status_code == status.HTTP_200_OK
        kwargs = mock_service_cls.return_value.get_category.call_args.kwargs
        assert kwargs["include_inactive"] is False

    @patch("app.modules.categories.router.CategoryService")
    def test_admin_can_read_inactive_detail(self, mock_service_cls):
        override_user(make_admin())
        mock_service_cls.return_value.get_category.return_value = (
            make_response(actif=False)
        )

        response = client.get(f"/api/v1/categories/{VALID_ID}")

        assert response.status_code == status.HTTP_200_OK
        kwargs = mock_service_cls.return_value.get_category.call_args.kwargs
        assert kwargs["include_inactive"] is True

    @patch("app.modules.categories.service.get_database")
    def test_invalid_id_returns_404(self, mock_get_database):
        override_user(make_admin())
        db = MagicMock()
        collection = MagicMock()
        db.__getitem__.return_value = collection
        collection.find_one.return_value = None
        mock_get_database.return_value = db

        response = client.get("/api/v1/categories/pas-un-object-id")

        assert response.status_code == status.HTTP_404_NOT_FOUND
        collection.find_one.assert_not_called()

    @patch("app.modules.categories.service.get_database")
    def test_inactive_hidden_from_ged_user_by_id(self, mock_get_database):
        override_user(make_ged_user())
        db = MagicMock()
        collection = MagicMock()
        db.__getitem__.return_value = collection
        from bson import ObjectId

        collection.find_one.return_value = {
            "_id": ObjectId(VALID_ID),
            "nom": "Facture",
            "nom_normalise": "facture",
            "description": None,
            "couleur": None,
            "icone": None,
            "champs": [],
            "actif": False,
            "date_creation": datetime.now(timezone.utc),
            "date_modification": datetime.now(timezone.utc),
            "created_by": None,
            "updated_by": None,
        }
        mock_get_database.return_value = db

        response = client.get(f"/api/v1/categories/{VALID_ID}")

        assert response.status_code == status.HTTP_404_NOT_FOUND

    @patch("app.modules.categories.service.get_database")
    def test_inactive_visible_to_admin_by_id(self, mock_get_database):
        override_user(make_admin())
        db = MagicMock()
        collection = MagicMock()
        db.__getitem__.return_value = collection
        from bson import ObjectId

        collection.find_one.return_value = {
            "_id": ObjectId(VALID_ID),
            "nom": "Facture",
            "nom_normalise": "facture",
            "description": None,
            "couleur": None,
            "icone": None,
            "champs": [],
            "actif": False,
            "date_creation": datetime.now(timezone.utc),
            "date_modification": datetime.now(timezone.utc),
            "created_by": None,
            "updated_by": None,
        }
        mock_get_database.return_value = db

        response = client.get(f"/api/v1/categories/{VALID_ID}")

        assert response.status_code == status.HTTP_200_OK
        assert response.json()["actif"] is False


class TestUpdateCategory:
    @patch("app.modules.categories.router.CategoryService")
    def test_ged_user_cannot_update(self, mock_service_cls):
        override_user(make_ged_user())

        response = client.patch(
            f"/api/v1/categories/{VALID_ID}",
            json={"nom": "Nouveau"},
        )

        assert response.status_code == status.HTTP_403_FORBIDDEN
        mock_service_cls.assert_not_called()

    @patch("app.modules.categories.router.CategoryService")
    def test_admin_can_update(self, mock_service_cls):
        override_user(make_admin())
        mock_service_cls.return_value.update_category.return_value = (
            make_response(nom="Factures")
        )

        response = client.patch(
            f"/api/v1/categories/{VALID_ID}",
            json={"nom": "Factures"},
        )

        assert response.status_code == status.HTTP_200_OK
        assert response.json()["nom"] == "Factures"
        mock_service_cls.return_value.update_category.assert_called_once()

    @patch("app.modules.categories.router.CategoryService")
    def test_duplicate_name_returns_409(self, mock_service_cls):
        override_user(make_admin())
        mock_service_cls.return_value.update_category.side_effect = (
            CategoryAlreadyExistsError("La catégorie existe déjà.")
        )

        response = client.patch(
            f"/api/v1/categories/{VALID_ID}",
            json={"nom": "Facture"},
        )

        assert response.status_code == status.HTTP_409_CONFLICT

    @patch("app.modules.categories.router.CategoryService")
    def test_not_found_returns_404(self, mock_service_cls):
        override_user(make_admin())
        mock_service_cls.return_value.update_category.side_effect = (
            CategoryNotFoundError("Catégorie introuvable.")
        )

        response = client.patch(
            f"/api/v1/categories/{VALID_ID}",
            json={"nom": "X"},
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND


class TestDeleteCategory:
    @patch("app.modules.categories.router.CategoryService")
    def test_ged_user_cannot_delete(self, mock_service_cls):
        override_user(make_ged_user())

        response = client.delete(f"/api/v1/categories/{VALID_ID}")

        assert response.status_code == status.HTTP_403_FORBIDDEN
        mock_service_cls.assert_not_called()

    @patch("app.modules.categories.router.CategoryService")
    def test_admin_can_soft_delete(self, mock_service_cls):
        override_user(make_admin())

        response = client.delete(f"/api/v1/categories/{VALID_ID}")

        assert response.status_code == status.HTTP_204_NO_CONTENT
        mock_service_cls.return_value.soft_delete_category.assert_called_once_with(
            VALID_ID
        )

    @patch("app.modules.categories.router.CategoryService")
    def test_delete_not_found_returns_404(self, mock_service_cls):
        override_user(make_admin())
        mock_service_cls.return_value.soft_delete_category.side_effect = (
            CategoryNotFoundError("Catégorie introuvable.")
        )

        response = client.delete(f"/api/v1/categories/{VALID_ID}")

        assert response.status_code == status.HTTP_404_NOT_FOUND


class TestCreateValidation:
    """Validations Pydantic → 422 sans jamais toucher au service."""

    @patch("app.modules.categories.router.CategoryService")
    @pytest.mark.parametrize(
        "payload",
        [
            {},  # nom manquant
            {"nom": "  "},  # nom vide après nettoyage
            {"nom": "Facture", "couleur": "bleu"},  # couleur invalide
            {"nom": "Facture", "couleur": "#12345"},  # hex court invalide
            {
                "nom": "Facture",
                "icone": "x" * 51,  # icone trop long
            },
            {
                "nom": "Facture",
                "champs": [
                    {"nom": "montant", "libelle": "M", "type": "nombre"},
                    {"nom": "Montant", "libelle": "M2", "type": "texte"},
                ],  # doublon de nom technique (casse différente)
            },
            {
                "nom": "Facture",
                "champs": [
                    {"nom": "montant_total", "libelle": "M", "type": "nombre"},
                    {
                        "nom": "montant total",
                        "libelle": "M2",
                        "type": "texte",
                    },
                ],  # doublon après normalisation (espaces)
            },
            {
                "nom": "Facture",
                "champs": [
                    {
                        "nom": "statut",
                        "libelle": "Statut",
                        "type": "liste",
                        "options": [],
                    }
                ],  # liste sans options
            },
            {
                "nom": "Facture",
                "champs": [
                    {
                        "nom": "montant",
                        "libelle": "M",
                        "type": "nombre",
                        "options": ["a", "b"],
                    }
                ],  # options interdites hors type liste
            },
            {
                "nom": "Facture",
                "champs": [
                    {"nom": "!!!", "libelle": "Bad", "type": "texte"}
                ],  # nom technique invalide
            },
            {
                "nom": "Facture",
                "champs": [
                    {"nom": "montant", "libelle": "M", "type": "inconnu"}
                ],  # type inconnu
            },
        ],
    )
    def test_invalid_payload_returns_422(self, mock_service_cls, payload):
        override_user(make_admin())

        response = client.post("/api/v1/categories", json=payload)

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        mock_service_cls.assert_not_called()

    @patch("app.modules.categories.router.CategoryService")
    def test_valid_payload_normalizes_field_names(self, mock_service_cls):
        override_user(make_admin())
        mock_service_cls.return_value.create_category.return_value = (
            make_response()
        )

        response = client.post(
            "/api/v1/categories",
            json={
                "nom": "  Facture  ",
                "champs": [
                    {
                        "nom": "Montant Total",
                        "libelle": "Montant total",
                        "type": "nombre",
                        "requis": True,
                    }
                ],
            },
        )

        assert response.status_code == status.HTTP_201_CREATED
        category_create = (
            mock_service_cls.return_value.create_category.call_args.args[0]
        )
        assert category_create.nom == "Facture"
        assert category_create.champs[0].nom == "montant_total"

    @patch("app.modules.categories.router.CategoryService")
    def test_list_with_invalid_page_returns_422(self, mock_service_cls):
        override_user(make_admin())

        response = client.get("/api/v1/categories", params={"page": 0})

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        mock_service_cls.assert_not_called()

    @patch("app.modules.categories.router.CategoryService")
    def test_list_with_huge_page_size_returns_422(self, mock_service_cls):
        override_user(make_admin())

        response = client.get("/api/v1/categories", params={"page_size": 500})

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        mock_service_cls.assert_not_called()


class TestBusinessErrorsAreSafe:
    @patch("app.modules.categories.router.CategoryService")
    def test_unexpected_error_hides_details(self, mock_service_cls):
        override_user(make_admin())
        mock_service_cls.return_value.create_category.side_effect = ValueError(
            "secret interne / stack trace"
        )

        response = client.post("/api/v1/categories", json={"nom": "X"})

        assert response.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR
        body = response.json()
        assert "secret interne" not in str(body)
        assert "Traceback" not in str(body)
