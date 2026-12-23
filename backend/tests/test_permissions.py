"""Tests pour le module permissions (RBAC simple, sans collection MongoDB)."""

from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException, status
from fastapi.testclient import TestClient

from app.main import app
from app.modules.permissions.model import Permission
from app.modules.permissions.service import get_permissions_for_role, has_permission
from app.modules.permissions.dependencies import require_permission
from app.modules.users.model import Admin, GedUser, UserRole
from app.modules.users.dao import UserDAO
from app.modules.comptes.dao import CompteDAO


ALL_PERMISSION_VALUES = {
    "users:read",
    "users:write",
    "comptes:read",
    "comptes:write",
    "categories:read",
    "categories:write",
    "documents:read",
    "documents:write",
    "documents:delete",
    "documents:validate",
}

GED_USER_PERMISSION_VALUES = [
    "categories:read",
    "documents:delete",
    "documents:read",
    "documents:validate",
    "documents:write",
]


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


class TestPermissionMatrix:
    def test_admin_has_all_permissions(self):
        perms = get_permissions_for_role(UserRole.ADMIN)
        assert {p.value for p in perms} == ALL_PERMISSION_VALUES

    def test_ged_user_has_read_write_delete_for_documents(self):
        perms = get_permissions_for_role(UserRole.GED_USER)
        assert [p.value for p in perms] == GED_USER_PERMISSION_VALUES

    def test_permissions_are_sorted(self):
        perms = get_permissions_for_role(UserRole.ADMIN)
        values = [p.value for p in perms]
        assert values == sorted(values)

    def test_no_ocr_nlp_or_audit_permissions(self):
        for role in UserRole:
            for perm in get_permissions_for_role(role):
                assert perm.value in ALL_PERMISSION_VALUES


class TestHasPermission:
    def test_admin_has_every_permission(self):
        admin = make_admin()
        for value in ALL_PERMISSION_VALUES:
            assert has_permission(admin, value) is True
            assert has_permission(admin, Permission(value)) is True

    def test_ged_user_has_documents_and_categories_read(self):
        ged = make_ged_user()
        for value in GED_USER_PERMISSION_VALUES:
            assert has_permission(ged, value) is True
        for value in ALL_PERMISSION_VALUES - set(GED_USER_PERMISSION_VALUES):
            assert has_permission(ged, value) is False

    def test_unknown_permission_is_denied(self):
        assert has_permission(make_admin(), "ocr:read") is False


class TestRequirePermission:
    def test_accepts_admin(self):
        admin = make_admin()
        assert require_permission("users:write")(admin) is admin

    def test_refuses_ged_user_with_403(self):
        ged = make_ged_user()
        with pytest.raises(HTTPException) as exc_info:
            require_permission("users:write")(ged)

        assert exc_info.value.status_code == status.HTTP_403_FORBIDDEN
        detail = exc_info.value.detail.lower()
        assert "users:write" in exc_info.value.detail
        assert "permission" in detail or "refus" in detail or "accès" in detail


class TestPermissionsMeEndpoint:
    def setup_method(self):
        app.dependency_overrides.clear()

    def teardown_method(self):
        app.dependency_overrides.clear()

    def _override_user(self, user):
        from app.modules.auth.dependencies import get_current_user
        app.dependency_overrides[get_current_user] = lambda: user

    def test_admin_permissions_me(self):
        self._override_user(make_admin())
        client = TestClient(app)

        response = client.get("/api/v1/permissions/me")

        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert data["role"] == "ADMIN"
        assert data["permissions"] == sorted(ALL_PERMISSION_VALUES)

    def test_ged_user_permissions_me(self):
        self._override_user(make_ged_user())
        client = TestClient(app)

        response = client.get("/api/v1/permissions/me")

        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert data["role"] == "GED_USER"
        assert data["permissions"] == GED_USER_PERMISSION_VALUES

    def test_unauthenticated_returns_401(self):
        from app.modules.auth.dependencies import (
            get_user_dao,
            get_compte_dao,
        )
        app.dependency_overrides[get_user_dao] = lambda: MagicMock(spec=UserDAO)
        app.dependency_overrides[get_compte_dao] = lambda: MagicMock(
            spec=CompteDAO
        )
        client = TestClient(app)

        response = client.get("/api/v1/permissions/me")

        assert response.status_code == status.HTTP_401_UNAUTHORIZED


class TestUsersAndComptesEnforcePermissions:
    """Les routes users/comptes passent de require_admin à require_permission."""

    def setup_method(self):
        app.dependency_overrides.clear()
        from app.modules.auth.dependencies import get_current_user
        app.dependency_overrides[get_current_user] = lambda: make_ged_user()

    def teardown_method(self):
        app.dependency_overrides.clear()

    def test_ged_user_cannot_list_users(self):
        client = TestClient(app)
        response = client.get("/api/v1/users")
        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_ged_user_cannot_get_user(self):
        client = TestClient(app)
        response = client.get("/api/v1/users/507f1f77bcf86cd799439011")
        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_ged_user_cannot_create_user(self):
        client = TestClient(app)
        response = client.post(
            "/api/v1/users",
            json={
                "nom": "New",
                "prenom": "Admin",
                "email": "new@example.com",
                "password": "SecurePassword123!",
            },
        )
        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_ged_user_cannot_update_user(self):
        client = TestClient(app)
        response = client.patch(
            "/api/v1/users/507f1f77bcf86cd799439011",
            json={"nom": "Updated"},
        )
        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_ged_user_cannot_deactivate_user(self):
        client = TestClient(app)
        response = client.patch("/api/v1/users/507f1f77bcf86cd799439011/deactivate")
        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_ged_user_cannot_reset_password(self):
        client = TestClient(app)
        response = client.post(
            "/api/v1/users/507f1f77bcf86cd799439011/reset-password",
            json={"new_password": "NewSecurePassword123!"},
        )
        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_ged_user_cannot_read_compte(self):
        client = TestClient(app)
        response = client.get("/api/v1/comptes/507f1f77bcf86cd799439011")
        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_ged_user_cannot_activate_compte(self):
        client = TestClient(app)
        response = client.patch(
            "/api/v1/comptes/507f1f77bcf86cd799439011/activate"
        )
        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_ged_user_cannot_deactivate_compte(self):
        client = TestClient(app)
        response = client.patch(
            "/api/v1/comptes/507f1f77bcf86cd799439011/deactivate"
        )
        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_ged_user_cannot_reset_compte_password(self):
        client = TestClient(app)
        response = client.post(
            "/api/v1/comptes/507f1f77bcf86cd799439011/reset-password",
            json={"new_password_hash": "hash"},
        )
        assert response.status_code == status.HTTP_403_FORBIDDEN
