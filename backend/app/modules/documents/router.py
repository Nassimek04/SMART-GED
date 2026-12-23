"""Routes pour la gestion des documents (upload, download, versions)."""

import json
from typing import Annotated, Optional

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    UploadFile,
    status,
)
from fastapi.responses import StreamingResponse
from pydantic import Field
from urllib.parse import quote

from pymongo.errors import DuplicateKeyError

from app.modules.categories.exceptions import CategoryNotFoundError
from app.modules.documents.exceptions import (
    DocumentNotFoundError,
    DocumentVerificationError,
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
    CorrectFieldRequest,
    CorrectionResponse,
    DocumentResponse,
    DocumentUpdate,
    DocumentVersionResponse,
    PaginatedDocuments,
    VerificationResultResponse,
    VerificationStatusResponse,
)
from app.modules.documents.service import DocumentService, FileDownload
from app.modules.permissions.dependencies import require_permission
from app.modules.users.model import User, UserRole


router = APIRouter(
    prefix="/api/v1/documents",
    tags=["Documents"],
)


def handle_document_error(e: Exception) -> HTTPException:
    """Traduit les exceptions métier en HTTP (sans fuite de détails)."""
    if isinstance(
        e,
        (
            DocumentNotFoundError,
            DocumentVersionNotFoundError,
            CategoryNotFoundError,
        ),
    ):
        return HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(e)
        )
    if isinstance(e, FileTooLargeError):
        return HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=str(e),
        )
    if isinstance(e, UnsupportedFileTypeError):
        return HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=str(e),
        )
    if isinstance(
        e,
        (
            InvalidFileError,
            MetadataValidationError,
            DocumentValidationError,
            DocumentVerificationError,
        ),
    ):
        return HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(e),
        )
    if isinstance(e, (VersionConflictError, DuplicateKeyError)):
        return HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(e)
        )
    if isinstance(e, (GridFSOperationError, RuntimeError)):
        return HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Service temporairement indisponible.",
        )
    return HTTPException(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        detail="Erreur interne.",
    )


def _is_admin(user: User) -> bool:
    return user.role == UserRole.ADMIN


def _parse_metadata_field(raw: Optional[str]) -> dict:
    """Parse le champ ``metadata`` (JSON string) d'un formulaire multipart."""
    if raw is None or not str(raw).strip():
        return {}
    try:
        value = json.loads(raw)
    except (ValueError, TypeError):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Metadata JSON invalide.",
        ) from None
    if not isinstance(value, dict):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Metadata JSON invalide : un objet est attendu.",
        )
    return value


def _content_disposition(filename: str) -> str:
    """``Content-Disposition`` attachment sûr (ASCII + UTF-8)."""
    ascii_name = (
        filename.encode("ascii", "replace")
        .decode("ascii")
        .replace('"', "")
        .replace("\n", "")
        .replace("\r", "")
    )
    encoded = quote(filename, safe="")
    return (
        f'attachment; filename="{ascii_name}"; '
        f"filename*=UTF-8''{encoded}"
    )


def _file_response(download: FileDownload) -> StreamingResponse:
    headers = {
        "Content-Disposition": _content_disposition(download.filename),
        "Content-Length": str(download.size),
    }
    return StreamingResponse(
        download.iterator,
        media_type=download.content_type,
        headers=headers,
    )


# ---------------------------------------------------------------------------
# Upload
# ---------------------------------------------------------------------------

@router.post(
    "/upload",
    response_model=DocumentResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Uploader un document (version 1)",
)
async def upload_document(
    file: UploadFile = File(..., description="Fichier à uploader"),
    titre: Annotated[Optional[str], Form()] = None,
    description: Annotated[Optional[str], Form()] = None,
    category_id: Annotated[Optional[str], Form()] = None,
    metadata: Annotated[Optional[str], Form()] = None,
    commentaire: Annotated[Optional[str], Form()] = None,
    current_user: User = Depends(
        require_permission("documents:write")
    ),
) -> DocumentResponse:
    """Crée le document, sa version 1 et stocke le fichier dans GridFS.

    - **titre** : optionnel (nom du fichier sans extension par défaut)
    - **metadata** : objet JSON string validé selon la catégorie
    - Taille max 20 Mo, extensions : pdf, png, jpg, jpeg, txt, docx,
      xlsx, pptx
    """
    metadata_dict = _parse_metadata_field(metadata)
    service = DocumentService()
    try:
        return await service.upload_document(
            file=file,
            titre=titre,
            description=description,
            category_id=category_id or None,
            metadata=metadata_dict,
            commentaire=commentaire,
            uploaded_by=current_user.id,
        )
    except Exception as e:
        raise handle_document_error(e)


# ---------------------------------------------------------------------------
# Liste / détail
# ---------------------------------------------------------------------------

@router.get(
    "",
    response_model=PaginatedDocuments,
    summary="Lister les documents (paginé)",
)
def list_documents(
    page: Annotated[int, Field(ge=1, description="Numéro de page")] = 1,
    page_size: Annotated[
        int, Field(ge=1, le=100, description="Taille de page")
    ] = 20,
    search: Annotated[
        Optional[str],
        Field(max_length=100, description="Titre ou nom de fichier"),
    ] = None,
    category_id: Annotated[
        Optional[str], Field(max_length=64, description="Filtre catégorie")
    ] = None,
    owner_id: Annotated[
        Optional[str],
        Field(max_length=64, description="Filtre propriétaire (ADMIN)"),
    ] = None,
    include_deleted: bool = False,
    current_user: User = Depends(
        require_permission("documents:read")
    ),
) -> PaginatedDocuments:
    """Liste paginée des documents visibles par l'utilisateur.

    - **GED_USER** : uniquement ses propres documents actifs ;
      ``owner_id`` et ``include_deleted`` sont ignorés.
    - **ADMIN** : tous les documents actifs ; ``include_deleted=true``
      inclut les documents supprimés, ``owner_id`` filtre le propriétaire.
    - **search** : titre ou nom de fichier (pas de recherche plein texte).
    """
    admin = _is_admin(current_user)
    scope_owner = (
        owner_id if admin and owner_id else (None if admin else current_user.id)
    )
    service = DocumentService()
    try:
        return service.list_documents(
            page=page,
            page_size=page_size,
            search=search,
            category_id=category_id or None,
            owner_id=scope_owner,
            include_deleted=include_deleted and admin,
            viewer_id=current_user.id,
            is_admin=admin,
        )
    except Exception as e:
        raise handle_document_error(e)


@router.get(
    "/{document_id}",
    response_model=DocumentResponse,
    summary="Récupérer un document par ID",
)
def get_document(
    document_id: str,
    current_user: User = Depends(
        require_permission("documents:read")
    ),
) -> DocumentResponse:
    """Détail du document avec sa version courante.

    404 si le document est introuvable, supprimé (non admin) ou
    appartenant à un autre utilisateur (non admin).
    """
    service = DocumentService()
    try:
        return service.get_document(
            document_id,
            viewer_id=current_user.id,
            is_admin=_is_admin(current_user),
        )
    except Exception as e:
        raise handle_document_error(e)


# ---------------------------------------------------------------------------
# Téléchargement
# ---------------------------------------------------------------------------

@router.get(
    "/{document_id}/download",
    summary="Télécharger la version courante",
)
def download_document(
    document_id: str,
    current_user: User = Depends(
        require_permission("documents:read")
    ),
) -> StreamingResponse:
    """Stream la version courante depuis GridFS (Content-Disposition)."""
    service = DocumentService()
    try:
        download = service.download_current(
            document_id,
            viewer_id=current_user.id,
            is_admin=_is_admin(current_user),
        )
    except Exception as e:
        raise handle_document_error(e)
    return _file_response(download)


# ---------------------------------------------------------------------------
# Métadonnées
# ---------------------------------------------------------------------------

@router.patch(
    "/{document_id}",
    response_model=DocumentResponse,
    summary="Mettre à jour les métadonnées d'un document",
)
def update_document(
    document_id: str,
    document_update: DocumentUpdate,
    current_user: User = Depends(
        require_permission("documents:write")
    ),
) -> DocumentResponse:
    """Met à jour titre, description, catégorie et metadata.

    Le fichier n'est jamais remplacé ici (cf. les versions). Si la
    catégorie change, toute la metadata est revalidée.
    """
    service = DocumentService()
    try:
        return service.update_document(
            document_id,
            document_update,
            updated_by=current_user.id,
            viewer_id=current_user.id,
            is_admin=_is_admin(current_user),
        )
    except Exception as e:
        raise handle_document_error(e)


# ---------------------------------------------------------------------------
# Vérification et correction des metadata (Member 1)
# Ne déclenche jamais la validation définitive (rôle Member 2).
# ---------------------------------------------------------------------------

@router.post("/{document_id}/verify", response_model=VerificationResultResponse, summary="Vérifier la complétude des metadata")
def verify_document(document_id: str, current_user: User = Depends(require_permission("documents:read"))):
    try:
        return DocumentService().verify_document_metadata(document_id, viewer_id=current_user.id, is_admin=_is_admin(current_user))
    except Exception as e:
        raise handle_document_error(e)


@router.patch("/{document_id}/correct", response_model=CorrectionResponse, summary="Corriger un champ de metadata")
def correct_document_field(document_id: str, body: CorrectFieldRequest, current_user: User = Depends(require_permission("documents:write"))):
    try:
        return DocumentService().corriger_champ_obligatoire(document_id, field_name=body.field_name, value=body.value, corrected_by=current_user.id, viewer_id=current_user.id, is_admin=_is_admin(current_user))
    except Exception as e:
        raise handle_document_error(e)


@router.get("/{document_id}/verification-status", response_model=VerificationStatusResponse, summary="Statut de vérification")
def verification_status(document_id: str, current_user: User = Depends(require_permission("documents:read"))):
    try:
        return DocumentService().get_verification_status(document_id, viewer_id=current_user.id, is_admin=_is_admin(current_user))
    except Exception as e:
        raise handle_document_error(e)


# ---------------------------------------------------------------------------
# Versions
# ---------------------------------------------------------------------------

@router.post(
    "/{document_id}/versions",
    response_model=DocumentVersionResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Uploader une nouvelle version",
)
async def upload_document_version(
    document_id: str,
    file: UploadFile = File(..., description="Nouveau fichier"),
    commentaire: Annotated[Optional[str], Form()] = None,
    current_user: User = Depends(
        require_permission("documents:write")
    ),
) -> DocumentVersionResponse:
    """Crée la version suivante et met ``current_version`` à jour."""
    service = DocumentService()
    try:
        return await service.add_version(
            document_id,
            file=file,
            commentaire=commentaire,
            uploaded_by=current_user.id,
            viewer_id=current_user.id,
            is_admin=_is_admin(current_user),
        )
    except Exception as e:
        raise handle_document_error(e)


@router.get(
    "/{document_id}/versions",
    response_model=list[DocumentVersionResponse],
    summary="Historique des versions",
)
def list_document_versions(
    document_id: str,
    current_user: User = Depends(
        require_permission("documents:read")
    ),
) -> list[DocumentVersionResponse]:
    """Historique trié de la plus récente à la plus ancienne."""
    service = DocumentService()
    try:
        return service.list_versions(
            document_id,
            viewer_id=current_user.id,
            is_admin=_is_admin(current_user),
        )
    except Exception as e:
        raise handle_document_error(e)


@router.get(
    "/{document_id}/versions/{version}/download",
    summary="Télécharger une version précise",
)
def download_document_version(
    document_id: str,
    version: int,
    current_user: User = Depends(
        require_permission("documents:read")
    ),
) -> StreamingResponse:
    """Stream une version précise depuis GridFS (404 si introuvable)."""
    service = DocumentService()
    try:
        download = service.download_version(
            document_id,
            version,
            viewer_id=current_user.id,
            is_admin=_is_admin(current_user),
        )
    except Exception as e:
        raise handle_document_error(e)
    return _file_response(download)


@router.post(
    "/{document_id}/restore/{version}",
    response_model=DocumentVersionResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Restaurer une ancienne version",
)
def restore_document_version(
    document_id: str,
    version: int,
    current_user: User = Depends(
        require_permission("documents:write")
    ),
) -> DocumentVersionResponse:
    """Référence le contenu d'une ancienne version comme nouvelle
    version courante, sans réécrire l'historique."""
    service = DocumentService()
    try:
        return service.restore_version(
            document_id,
            version,
            restored_by=current_user.id,
            viewer_id=current_user.id,
            is_admin=_is_admin(current_user),
        )
    except Exception as e:
        raise handle_document_error(e)


# ---------------------------------------------------------------------------
# Suppression logique
# ---------------------------------------------------------------------------

@router.delete(
    "/{document_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Supprimer un document (suppression logique)",
)
def delete_document(
    document_id: str,
    current_user: User = Depends(
        require_permission("documents:delete")
    ),
) -> None:
    """Suppression logique : statut=supprime ; rien n'est détruit."""
    service = DocumentService()
    try:
        service.delete_document(
            document_id,
            deleted_by=current_user.id,
            viewer_id=current_user.id,
            is_admin=_is_admin(current_user),
        )
    except Exception as e:
        raise handle_document_error(e)
