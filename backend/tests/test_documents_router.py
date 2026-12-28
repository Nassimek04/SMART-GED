"""Tests pour documents/router.py (HTTP + permissions + propriété)."""

from datetime import datetime, timezone
from io import BytesIO
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import status
from fastapi.testclient import TestClient

from app.main import app
from app.modules.auth.dependencies import get_user_dao, get_compte_dao
from app.modules.users.dao import UserDAO
from app.modules.comptes.dao import CompteDAO
from app.modules.categories.exceptions import CategoryNotFoundError
from app.modules.documents.exceptions import (
    DocumentNotFoundError,
    DocumentValidationError,
    DocumentVersionNotFoundError,
    FileTooLargeError,
    GridFSOperationError,
    InvalidFileError,
    MetadataValidationError,
    UnsupportedFileTypeError,
    VersionConflictError,
)
from app.modules.documents.schema import (
    DocumentResponse,
    DocumentUpdate,
    DocumentVersionResponse,
    PaginatedDocuments,
)
from app.modules.documents.service import FileDownload
from app.modules.users.model import Admin, GedUser


client = TestClient(app)
VALID_ID = "507f1f77bcf86cd799439011"
RAW_BYTES = b"%PDF-1.4 octets exacts \x00\x01\x02"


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


def make_version(**overrides) -> DocumentVersionResponse:
    base = {
        "id": VALID_ID,
        "document_id": VALID_ID,
        "version": 1,
        "file_id": "507f1f77bcf86cd799439012",
        "filename": "facture.pdf",
        "content_type": "application/pdf",
        "size": len(RAW_BYTES),
        "sha256": "a" * 64,
        "commentaire": None,
        "uploaded_by": "ged-001",
        "date_creation": datetime.now(timezone.utc),
    }
    base.update(overrides)
    return DocumentVersionResponse(**base)


def make_document(**overrides) -> DocumentResponse:
    base = {
        "id": VALID_ID,
        "titre": "Facture",
        "description": None,
        "category_id": None,
        "owner_id": "ged-001",
        "metadata": {},
        "statut": "actif",
        "current_version": 1,
        "date_creation": datetime.now(timezone.utc),
        "date_modification": datetime.now(timezone.utc),
        "created_by": "ged-001",
        "updated_by": None,
        "deleted_at": None,
        "deleted_by": None,
        "current_file": make_version(),
    }
    base.update(overrides)
    return DocumentResponse(**base)


def make_paginated(items=None) -> PaginatedDocuments:
    return PaginatedDocuments(
        items=items if items is not None else [make_document()],
        total=1,
        page=1,
        page_size=20,
    )


def make_download() -> FileDownload:
    return FileDownload(
        filename="facture.pdf",
        content_type="application/pdf",
        size=len(RAW_BYTES),
        iterator=iter([RAW_BYTES[:5], RAW_BYTES[5:]]),
    )


def upload_files():
    return {
        "file": ("facture.pdf", BytesIO(RAW_BYTES), "application/pdf")
    }


@pytest.fixture(autouse=True)
def _clean_overrides():
    clear_overrides()
    yield
    clear_overrides()


# ---------------------------------------------------------------------------
# Upload
# ---------------------------------------------------------------------------


class TestUpload:
    @patch("app.modules.documents.router.DocumentService")
    def test_ged_user_can_upload(self, mock_service_cls):
        override_user(make_ged_user())
        service = mock_service_cls.return_value
        service.upload_document = AsyncMock(
            return_value=make_document()
        )

        response = client.post(
            "/api/v1/documents/upload",
            files=upload_files(),
            data={"titre": "Facture test"},
        )

        assert response.status_code == status.HTTP_201_CREATED
        assert response.json()["titre"] == "Facture"
        service.upload_document.assert_awaited_once()
        kwargs = service.upload_document.await_args.kwargs
        assert kwargs["uploaded_by"] == "ged-001"
        assert kwargs["metadata"] == {}

    @patch("app.modules.documents.router.DocumentService")
    def test_unauthenticated_returns_401(self, mock_service_cls):
        app.dependency_overrides[get_user_dao] = lambda: MagicMock(
            spec=UserDAO
        )
        app.dependency_overrides[get_compte_dao] = lambda: MagicMock(
            spec=CompteDAO
        )

        response = client.post(
            "/api/v1/documents/upload",
            files=upload_files(),
        )

        assert response.status_code == status.HTTP_401_UNAUTHORIZED
        mock_service_cls.assert_not_called()
        app.dependency_overrides.clear()

    @patch("app.modules.permissions.dependencies.has_permission")
    @patch("app.modules.documents.router.DocumentService")
    def test_missing_permission_returns_403(
        self, mock_service_cls, mock_has_permission
    ):
        override_user(make_ged_user())
        mock_has_permission.return_value = False

        response = client.post(
            "/api/v1/documents/upload",
            files=upload_files(),
        )

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert "documents:write" in response.json()["detail"]
        mock_service_cls.assert_not_called()

    @patch("app.modules.documents.router.DocumentService")
    def test_malformed_metadata_json_returns_422(self, mock_service_cls):
        override_user(make_ged_user())

        response = client.post(
            "/api/v1/documents/upload",
            files=upload_files(),
            data={"metadata": "{pas-du-json"},
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        mock_service_cls.return_value.upload_document.assert_not_called()

    @patch("app.modules.documents.router.DocumentService")
    def test_metadata_not_an_object_returns_422(self, mock_service_cls):
        override_user(make_ged_user())

        response = client.post(
            "/api/v1/documents/upload",
            files=upload_files(),
            data={"metadata": "[1, 2]"},
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT

    @pytest.mark.parametrize(
        ("exc", "expected"),
        [
            (FileTooLargeError("trop gros"), 413),
            (UnsupportedFileTypeError("format"), 415),
            (InvalidFileError("vide"), 422),
            (MetadataValidationError("meta"), 422),
            (DocumentValidationError("titre"), 422),
            (CategoryNotFoundError("cat"), 404),
            (DocumentNotFoundError("doc"), 404),
            (VersionConflictError("conflit"), 409),
            (GridFSOperationError("gridfs"), 503),
        ],
    )
    @patch("app.modules.documents.router.DocumentService")
    def test_business_errors_map_to_http(
        self, mock_service_cls, exc, expected
    ):
        override_user(make_ged_user())
        service = mock_service_cls.return_value
        service.upload_document = AsyncMock(side_effect=exc)

        response = client.post(
            "/api/v1/documents/upload",
            files=upload_files(),
        )

        assert response.status_code == expected
        # Jamais de stack trace ni de secret dans la réponse
        detail = response.json()["detail"]
        assert "Traceback" not in detail
        assert "site-packages" not in detail

    @patch("app.modules.documents.router.DocumentService")
    def test_unexpected_error_returns_generic_503(self, mock_service_cls):
        override_user(make_ged_user())
        service = mock_service_cls.return_value
        service.upload_document = AsyncMock(
            side_effect=RuntimeError("secret interne")
        )

        response = client.post(
            "/api/v1/documents/upload",
            files=upload_files(),
        )

        assert response.status_code == status.HTTP_503_SERVICE_UNAVAILABLE
        assert "secret" not in response.json()["detail"]


# ---------------------------------------------------------------------------
# Liste
# ---------------------------------------------------------------------------


class TestList:
    @patch("app.modules.documents.router.DocumentService")
    def test_ged_user_list_is_scoped_to_himself(self, mock_service_cls):
        override_user(make_ged_user())
        service = mock_service_cls.return_value
        service.list_documents.return_value = make_paginated()

        response = client.get(
            "/api/v1/documents",
            params={
                "page": 2,
                "page_size": 10,
                "search": "fact",
                "category_id": VALID_ID,
                "include_deleted": "true",
            },
        )

        assert response.status_code == status.HTTP_200_OK
        kwargs = service.list_documents.call_args.kwargs
        assert kwargs["owner_id"] == "ged-001"
        # include_deleted est ignoré pour un GED_USER
        assert kwargs["include_deleted"] is False
        assert kwargs["viewer_id"] == "ged-001"
        assert kwargs["is_admin"] is False
        assert kwargs["page"] == 2
        assert kwargs["page_size"] == 10
        assert kwargs["search"] == "fact"

    @patch("app.modules.documents.router.DocumentService")
    def test_admin_list_without_owner_filter(self, mock_service_cls):
        override_user(make_admin())
        service = mock_service_cls.return_value
        service.list_documents.return_value = make_paginated()

        response = client.get(
            "/api/v1/documents",
            params={"include_deleted": "true"},
        )

        assert response.status_code == status.HTTP_200_OK
        kwargs = service.list_documents.call_args.kwargs
        assert kwargs["owner_id"] is None
        assert kwargs["include_deleted"] is True
        assert kwargs["is_admin"] is True

    @patch("app.modules.documents.router.DocumentService")
    def test_admin_list_with_owner_filter(self, mock_service_cls):
        override_user(make_admin())
        service = mock_service_cls.return_value
        service.list_documents.return_value = make_paginated()

        response = client.get(
            "/api/v1/documents",
            params={"owner_id": "ged-007"},
        )

        kwargs = service.list_documents.call_args.kwargs
        assert kwargs["owner_id"] == "ged-007"

    @patch("app.modules.documents.router.DocumentService")
    def test_unauthenticated_returns_401(self, mock_service_cls):
        app.dependency_overrides[get_user_dao] = lambda: MagicMock(
            spec=UserDAO
        )
        app.dependency_overrides[get_compte_dao] = lambda: MagicMock(
            spec=CompteDAO
        )

        response = client.get("/api/v1/documents")

        assert response.status_code == status.HTTP_401_UNAUTHORIZED
        mock_service_cls.assert_not_called()
        app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# Détail
# ---------------------------------------------------------------------------


class TestGetDocument:
    @patch("app.modules.documents.router.DocumentService")
    def test_returns_document(self, mock_service_cls):
        override_user(make_ged_user())
        service = mock_service_cls.return_value
        service.get_document.return_value = make_document()

        response = client.get(f"/api/v1/documents/{VALID_ID}")

        assert response.status_code == status.HTTP_200_OK
        assert response.json()["current_file"]["version"] == 1

    @patch("app.modules.documents.router.DocumentService")
    def test_not_found_returns_404(self, mock_service_cls):
        override_user(make_ged_user())
        service = mock_service_cls.return_value
        service.get_document.side_effect = DocumentNotFoundError(
            "Document introuvable."
        )

        response = client.get(f"/api/v1/documents/{VALID_ID}")

        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert response.json()["detail"] == "Document introuvable."


# ---------------------------------------------------------------------------
# Téléchargement
# ---------------------------------------------------------------------------


class TestDownload:
    @patch("app.modules.documents.router.DocumentService")
    def test_download_current_streams_bytes_and_headers(
        self, mock_service_cls
    ):
        override_user(make_ged_user())
        service = mock_service_cls.return_value
        service.download_current.return_value = make_download()

        response = client.get(f"/api/v1/documents/{VALID_ID}/download")

        assert response.status_code == status.HTTP_200_OK
        assert response.content == RAW_BYTES
        assert response.headers["content-type"].startswith(
            "application/pdf"
        )
        assert response.headers["content-length"] == str(len(RAW_BYTES))
        disposition = response.headers["content-disposition"]
        assert disposition.startswith("attachment;")
        assert "facture.pdf" in disposition

    @patch("app.modules.documents.router.DocumentService")
    def test_download_version_404(self, mock_service_cls):
        override_user(make_ged_user())
        service = mock_service_cls.return_value
        service.download_version.side_effect = (
            DocumentVersionNotFoundError("Version 9 introuvable.")
        )

        response = client.get(
            f"/api/v1/documents/{VALID_ID}/versions/9/download"
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND

    @patch("app.modules.documents.router.DocumentService")
    def test_download_other_user_returns_404(self, mock_service_cls):
        override_user(make_ged_user())
        service = mock_service_cls.return_value
        service.download_current.side_effect = DocumentNotFoundError(
            "Document introuvable."
        )

        response = client.get(f"/api/v1/documents/{VALID_ID}/download")

        # 404 et jamais 403 : l'existence ne se révèle pas
        assert response.status_code == status.HTTP_404_NOT_FOUND


# ---------------------------------------------------------------------------
# Mise à jour
# ---------------------------------------------------------------------------


class TestUpdate:
    @patch("app.modules.documents.router.DocumentService")
    def test_patch_updates_metadata(self, mock_service_cls):
        override_user(make_admin())
        service = mock_service_cls.return_value
        service.update_document.return_value = make_document(
            titre="Nouveau titre"
        )

        response = client.patch(
            f"/api/v1/documents/{VALID_ID}",
            json={"titre": "Nouveau titre"},
        )

        assert response.status_code == status.HTTP_200_OK
        assert response.json()["titre"] == "Nouveau titre"
        kwargs = service.update_document.call_args.kwargs
        assert kwargs["updated_by"] == "admin-001"
        assert kwargs["is_admin"] is True
        update_arg = service.update_document.call_args.args[1]
        assert isinstance(update_arg, DocumentUpdate)

    @patch("app.modules.documents.router.DocumentService")
    def test_empty_titre_returns_422(self, mock_service_cls):
        override_user(make_admin())

        response = client.patch(
            f"/api/v1/documents/{VALID_ID}",
            json={"titre": "   "},
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        mock_service_cls.return_value.update_document.assert_not_called()

    @patch("app.modules.documents.router.DocumentService")
    def test_not_found_returns_404(self, mock_service_cls):
        override_user(make_admin())
        service = mock_service_cls.return_value
        service.update_document.side_effect = DocumentNotFoundError(
            "Document introuvable."
        )

        response = client.patch(
            f"/api/v1/documents/{VALID_ID}",
            json={"titre": "X"},
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND


# ---------------------------------------------------------------------------
# Versions
# ---------------------------------------------------------------------------


class TestVersions:
    @patch("app.modules.documents.router.DocumentService")
    def test_upload_new_version_returns_201(self, mock_service_cls):
        override_user(make_ged_user())
        service = mock_service_cls.return_value
        service.add_version = AsyncMock(
            return_value=make_version(version=2, commentaire="v2")
        )

        response = client.post(
            f"/api/v1/documents/{VALID_ID}/versions",
            files={"file": ("v2.pdf", BytesIO(RAW_BYTES), "application/pdf")},
            data={"commentaire": "v2"},
        )

        assert response.status_code == status.HTTP_201_CREATED
        assert response.json()["version"] == 2
        kwargs = service.add_version.await_args.kwargs
        assert kwargs["uploaded_by"] == "ged-001"

    @patch("app.modules.documents.router.DocumentService")
    def test_list_versions_returns_newest_first(self, mock_service_cls):
        override_user(make_ged_user())
        service = mock_service_cls.return_value
        service.list_versions.return_value = [
            make_version(version=3),
            make_version(version=2),
            make_version(version=1),
        ]

        response = client.get(f"/api/v1/documents/{VALID_ID}/versions")

        assert response.status_code == status.HTTP_200_OK
        versions = response.json()
        assert [v["version"] for v in versions] == [3, 2, 1]

    @patch("app.modules.documents.router.DocumentService")
    def test_list_versions_not_found(self, mock_service_cls):
        override_user(make_ged_user())
        service = mock_service_cls.return_value
        service.list_versions.side_effect = DocumentNotFoundError(
            "Document introuvable."
        )

        response = client.get(f"/api/v1/documents/{VALID_ID}/versions")

        assert response.status_code == status.HTTP_404_NOT_FOUND

    @patch("app.modules.documents.router.DocumentService")
    def test_restore_returns_201(self, mock_service_cls):
        override_user(make_ged_user())
        service = mock_service_cls.return_value
        service.restore_version.return_value = make_version(
            version=4,
            commentaire="Restauration de la version 2",
        )

        response = client.post(
            f"/api/v1/documents/{VALID_ID}/restore/2"
        )

        assert response.status_code == status.HTTP_201_CREATED
        assert response.json()["commentaire"] == (
            "Restauration de la version 2"
        )
        service.restore_version.assert_called_once_with(
            VALID_ID,
            2,
            restored_by="ged-001",
            viewer_id="ged-001",
            is_admin=False,
        )

    @patch("app.modules.documents.router.DocumentService")
    def test_restore_unknown_version_404(self, mock_service_cls):
        override_user(make_ged_user())
        service = mock_service_cls.return_value
        service.restore_version.side_effect = (
            DocumentVersionNotFoundError("Version 99 introuvable.")
        )

        response = client.post(
            f"/api/v1/documents/{VALID_ID}/restore/99"
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND


# ---------------------------------------------------------------------------
# Suppression logique
# ---------------------------------------------------------------------------


class TestDelete:
    @patch("app.modules.documents.router.DocumentService")
    def test_delete_returns_204(self, mock_service_cls):
        override_user(make_admin())
        service = mock_service_cls.return_value
        service.delete_document.return_value = None

        response = client.delete(f"/api/v1/documents/{VALID_ID}")

        assert response.status_code == status.HTTP_204_NO_CONTENT
        kwargs = service.delete_document.call_args.kwargs
        assert kwargs["deleted_by"] == "admin-001"
        assert kwargs["is_admin"] is True

    @patch("app.modules.documents.router.DocumentService")
    def test_delete_not_found_returns_404(self, mock_service_cls):
        override_user(make_admin())
        service = mock_service_cls.return_value
        service.delete_document.side_effect = DocumentNotFoundError(
            "Document introuvable."
        )

        response = client.delete(f"/api/v1/documents/{VALID_ID}")

        assert response.status_code == status.HTTP_404_NOT_FOUND

    @patch("app.modules.permissions.dependencies.has_permission")
    @patch("app.modules.documents.router.DocumentService")
    def test_missing_delete_permission_returns_403(
        self, mock_service_cls, mock_has_permission
    ):
        override_user(make_ged_user())
        mock_has_permission.return_value = False

        response = client.delete(f"/api/v1/documents/{VALID_ID}")

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert "documents:delete" in response.json()["detail"]
        mock_service_cls.assert_not_called()


# ---------------------------------------------------------------------------
# Aperçu sécurisé (Phase 2)
# ---------------------------------------------------------------------------

class TestDocumentPreview:
    @patch("app.modules.documents.router.DocumentService")
    def test_preview_streams_bytes_with_safe_headers(self, mock_service_cls):
        override_user(make_ged_user())
        service = mock_service_cls.return_value
        service.preview_version.return_value = make_download()

        response = client.get(
            f"/api/v1/documents/{VALID_ID}/versions/1/preview"
        )

        assert response.status_code == status.HTTP_200_OK
        assert response.content == RAW_BYTES
        assert response.headers["cache-control"] == "private, no-store"
        assert response.headers["x-content-type-options"] == "nosniff"
        assert "sandbox" in response.headers["content-security-policy"]
        disposition = response.headers["content-disposition"]
        assert disposition.startswith("inline;")
        service.preview_version.assert_called_once_with(
            VALID_ID, 1, viewer_id="ged-001", is_admin=False
        )

    @patch("app.modules.documents.router.DocumentService")
    def test_preview_unsupported_returns_415(self, mock_service_cls):
        override_user(make_ged_user())
        service = mock_service_cls.return_value
        service.preview_version.side_effect = UnsupportedFileTypeError(
            "Aperçu non pris en charge pour ce fichier."
        )

        response = client.get(
            f"/api/v1/documents/{VALID_ID}/versions/1/preview"
        )

        assert response.status_code == (
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE
        )

    @patch("app.modules.documents.router.DocumentService")
    def test_preview_inaccessible_returns_404(self, mock_service_cls):
        override_user(make_ged_user())
        service = mock_service_cls.return_value
        service.preview_version.side_effect = DocumentNotFoundError(
            "Document introuvable."
        )

        response = client.get(
            f"/api/v1/documents/{VALID_ID}/versions/1/preview"
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND
