"""Service pour la gestion des documents (GridFS + versions + ownership).

Règles de propriété (Sprint 3) :
- GED_USER : voit et ne modifie que ses propres documents ; un document
  d'un autre utilisateur répond 404 (jamais 403) pour ne pas révéler son
  existence.
- ADMIN : voit et modifie tous les documents.
"""

import hashlib
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Iterator, Optional

from fastapi import UploadFile
from gridfs.errors import GridFSError
from pymongo.errors import DuplicateKeyError

from app.core.database import get_database, get_gridfs
from app.modules.categories.dao import CategoryDAO
from app.modules.categories.exceptions import CategoryNotFoundError
from app.modules.categories.model import Category, CategoryFieldType
from app.modules.documents.dao import (
    DocumentDAO,
    DocumentVersionDAO,
    _to_object_id,
)
from app.modules.documents.exceptions import (
    DocumentError,
    DocumentFieldInvalidError,
    DocumentNotFoundError,
    DocumentValidationError,
    DocumentVerificationError,
    DocumentVersionNotFoundError,
    FileTooLargeError,
    GridFSOperationError,
    InvalidFileError,
    MandatoryFieldMissingError,
    MetadataValidationError,
    UnsupportedFileTypeError,
    VersionConflictError,
)
from app.modules.documents.history import (
    HistoryAction,
    HistoryService,
    HistoryWriteError,
)
from app.modules.documents.model import (
    ALLOWED_CONTENT_TYPES,
    ALLOWED_EXTENSIONS,
    GENERIC_CONTENT_TYPES,
    MAX_FILE_SIZE,
    STATUT_ACTIF,
    STATUT_SUPPRIME,
    STATUT_COMPLET,
    STATUT_CORRIGE,
    STATUT_EN_COURS,
    STATUT_INCOMPLET,
    STATUT_NON_VERIFI,
    Document,
    DocumentVersion,
    clean_filename,
    get_extension,
    title_from_filename,
)
from app.modules.documents.schema import (
    CorrectionResponse,
    DocumentResponse,
    DocumentUpdate,
    DocumentVersionResponse,
    PaginatedDocuments,
    VerificationResultResponse,
)


# Taille de lecture par morceau (1 Mo) : le fichier n'est jamais chargé
# entièrement en mémoire.
CHUNK_SIZE = 1024 * 1024

TITRE_MAX_LENGTH = 200
DESCRIPTION_MAX_LENGTH = 2000
COMMENTAIRE_MAX_LENGTH = 500
METADATA_KEY_MAX_LENGTH = 100

# Exceptions métier : propagées telles quelles (→ 4xx propres). Toute autre
# erreur GridFS est convertie en GridFSOperationError (→ 503).
DocumentErrorTypes = (DocumentError, CategoryNotFoundError)


@dataclass
class FileDownload:
    """Téléchargement prêt à être streamé par le routeur."""

    filename: str
    content_type: str
    size: int
    iterator: Iterator[bytes]


# ---------------------------------------------------------------------------
# Validation des metadata
# ---------------------------------------------------------------------------

def _is_scalar(value: Any) -> bool:
    return isinstance(value, (str, int, float, bool))


def _validate_free_metadata(metadata: Any) -> dict[str, Any]:
    """Sans catégorie : dictionnaire de scalaires ou listes de scalaires."""
    if not isinstance(metadata, dict):
        raise MetadataValidationError(
            "Les metadata doivent être un objet JSON."
        )
    cleaned: dict[str, Any] = {}
    for key, value in metadata.items():
        if not isinstance(key, str):
            raise MetadataValidationError("Clé de metadata invalide.")
        clean_key = key.strip()
        if not clean_key or len(clean_key) > METADATA_KEY_MAX_LENGTH:
            raise MetadataValidationError("Clé de metadata invalide.")
        if any(ord(ch) < 32 for ch in clean_key):
            raise MetadataValidationError("Clé de metadata invalide.")
        if isinstance(value, list):
            if not all(_is_scalar(item) for item in value):
                raise MetadataValidationError(
                    f"Valeur invalide pour '{clean_key}' : "
                    "liste de valeurs simples attendue."
                )
        elif not _is_scalar(value):
            raise MetadataValidationError(
                f"Valeur invalide pour '{clean_key}' : "
                "valeur simple attendue."
            )
        cleaned[clean_key] = value
    return cleaned


def _check_field_type(field: Any, value: Any) -> Any:
    """Valide une valeur selon le type du champ dynamique de la catégorie."""
    label = field.libelle or field.nom
    field_type = field.type

    if field_type == CategoryFieldType.TEXTE.value:
        if not isinstance(value, str):
            raise MetadataValidationError(
                f"Le champ '{label}' doit être du texte."
            )
        return value
    if field_type == CategoryFieldType.NOMBRE.value:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise MetadataValidationError(
                f"Le champ '{label}' doit être un nombre."
            )
        return value
    if field_type == CategoryFieldType.DATE.value:
        if not isinstance(value, str):
            raise MetadataValidationError(
                f"Le champ '{label}' doit être une date ISO 8601 valide."
            )
        try:
            datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            raise MetadataValidationError(
                f"Le champ '{label}' doit être une date ISO 8601 valide."
            ) from None
        return value
    if field_type == CategoryFieldType.BOOLEEN.value:
        if not isinstance(value, bool):
            raise MetadataValidationError(
                f"Le champ '{label}' doit être un booléen."
            )
        return value
    if field_type == CategoryFieldType.LISTE.value:
        if not isinstance(value, str) or value not in field.options:
            raise MetadataValidationError(
                f"Le champ '{label}' doit faire partie des options "
                "proposées."
            )
        return value
    raise MetadataValidationError(
        f"Type de champ inconnu pour '{label}'."
    )


def validate_metadata_for_category(
    metadata: Any, category: Category
) -> dict[str, Any]:
    """Valide les metadata selon les champs de la catégorie.

    - Clés inconnues refusées (422).
    - Champs requis absents refusés (422).
    - Types vérifiés : texte, nombre (pas booléen), date ISO, booléen,
      liste (valeur dans les options).
    """
    if not isinstance(metadata, dict):
        raise MetadataValidationError(
            "Les metadata doivent être un objet JSON."
        )
    fields = {f.nom: f for f in category.champs}
    normalized: dict[str, Any] = {}
    for key, value in metadata.items():
        if not isinstance(key, str):
            raise MetadataValidationError("Clé de metadata invalide.")
        normalized[key.strip()] = value

    unknown = sorted(k for k in normalized if k not in fields)
    if unknown:
        raise MetadataValidationError(
            f"Champ(s) inconnu(s) pour la catégorie '{category.nom}' : "
            f"{', '.join(unknown)}."
        )

    cleaned: dict[str, Any] = {}
    for nom, field in fields.items():
        if nom not in normalized:
            if field.requis:
                raise MetadataValidationError(
                    f"Le champ requis '{field.libelle}' est manquant."
                )
            continue
        cleaned[nom] = _check_field_type(field, normalized[nom])
    return cleaned


# ---------------------------------------------------------------------------
# Service
# ---------------------------------------------------------------------------

class DocumentService:
    """Opérations métier sur les documents et leurs versions."""

    def __init__(self):
        self._db = None
        self._document_dao = None
        self._version_dao = None
        self._category_dao = None
        self._fs = None
        self._history_service = None

    @property
    def history_service(self) -> HistoryService:
        if self._history_service is None:
            self._history_service = HistoryService(self.db)
        return self._history_service

    def _write_atomic(self, doc: dict, fields: dict, event) -> dict:
        """Écriture métier + pending atomiques, protégée en concurrence.

        Drain d'abord tout pending préexistant (jamais écrasé) ; écriture
        conditionnelle CAS (``update_if_no_pending``) : si un écrivain
        concurrent a posé son pending entre la lecture et l'écriture,
        l'opération est refusée (``HistoryWriteError`` → 503) sans rien
        appliquer — le client retente avec un état frais, donc des
        valeurs ``previous`` correctes. Le drainage de l'événement de
        l'opération est best-effort : un échec laisse le pending
        récupérable, l'issue métier déjà appliquée est préservée.
        """
        fields = self.history_service.prepare_atomic_fields(doc, fields, event)
        updated = self.document_dao.update_if_no_pending(str(doc["_id"]), fields)
        if updated is None:
            fresh = self.document_dao.find_by_id(str(doc["_id"]))
            if fresh is not None:
                self.history_service.reconcile_document(fresh)
            raise HistoryWriteError(
                "Mise à jour concurrente détectée : réessayez l'opération."
            )
        self.history_service.drain_event(event)
        return updated

    @property
    def db(self):
        if self._db is None:
            self._db = get_database()
        return self._db

    @property
    def document_dao(self) -> DocumentDAO:
        if self._document_dao is None:
            self._document_dao = DocumentDAO(self.db)
        return self._document_dao

    @property
    def version_dao(self) -> DocumentVersionDAO:
        if self._version_dao is None:
            self._version_dao = DocumentVersionDAO(self.db)
        return self._version_dao

    @property
    def category_dao(self) -> CategoryDAO:
        if self._category_dao is None:
            self._category_dao = CategoryDAO(self.db)
        return self._category_dao

    @property
    def fs(self):
        if self._fs is None:
            self._fs = get_gridfs()
        return self._fs

    # -- Construction des réponses ----------------------------------------

    @staticmethod
    def _version_response(
        version: Optional[DocumentVersion],
    ) -> Optional[DocumentVersionResponse]:
        if version is None:
            return None
        return DocumentVersionResponse(
            id=version.id,
            document_id=version.document_id,
            version=version.version,
            file_id=version.file_id,
            filename=version.filename,
            content_type=version.content_type,
            size=version.size,
            sha256=version.sha256,
            commentaire=version.commentaire,
            uploaded_by=version.uploaded_by,
            date_creation=version.date_creation,
        )

    def _to_response(
        self,
        document: Document,
        current: Optional[DocumentVersion],
    ) -> DocumentResponse:
        return DocumentResponse(
            id=document.id,
            titre=document.titre,
            description=document.description,
            category_id=document.category_id,
            owner_id=document.owner_id,
            metadata=document.metadata,
            statut=document.statut,
            statut_verification=document.statut_verification,
            current_version=document.current_version,
            date_creation=document.date_creation,
            date_modification=document.date_modification,
            created_by=document.created_by,
            updated_by=document.updated_by,
            deleted_at=document.deleted_at,
            deleted_by=document.deleted_by,
            current_file=self._version_response(current),
        )

    def _current_version(
        self, doc: dict[str, Any]
    ) -> Optional[DocumentVersion]:
        version = self.version_dao.find(
            doc["_id"], int(doc.get("current_version", 1))
        )
        return DocumentVersion.from_mongo(version)

    def _attach_current_versions(
        self, docs: list[dict[str, Any]]
    ) -> dict[str, DocumentVersion]:
        """Versions courantes de plusieurs documents en une seule requête."""
        if not docs:
            return {}
        pairs = [
            (d["_id"], int(d.get("current_version", 1))) for d in docs
        ]
        rows = self.version_dao.find_many(pairs)
        versions: dict[str, DocumentVersion] = {}
        for row in rows:
            version = DocumentVersion.from_mongo(row)
            if version is not None:
                versions[version.document_id] = version
        return versions

    # -- Règles de propriété ------------------------------------------------

    def _load_visible(
        self,
        document_id: str,
        viewer_id: Optional[str],
        is_admin: bool,
    ) -> dict[str, Any]:
        """Charge un document selon les règles de propriété.

        - Invalide ou introuvable → 404.
        - Supprimé et non admin → 404.
        - Appartenant à un autre utilisateur et non admin → 404
          (jamais 403 : l'existence du document ne doit pas se révéler).
        """
        doc = self.document_dao.find_by_id(document_id)
        if not doc:
            raise DocumentNotFoundError("Document introuvable.")
        if not is_admin:
            if doc.get("statut", STATUT_ACTIF) != STATUT_ACTIF:
                raise DocumentNotFoundError("Document introuvable.")
            if doc.get("owner_id") != viewer_id:
                raise DocumentNotFoundError("Document introuvable.")
        return doc

    # -- Validation des champs ---------------------------------------------

    @staticmethod
    def _validate_category_id(category_id: Optional[str]) -> Optional[str]:
        if category_id is None:
            return None
        if not str(category_id).strip():
            return None
        category_id = str(category_id).strip()
        if _to_object_id(category_id) is None:
            raise DocumentValidationError(
                "Identifiant de catégorie invalide."
            )
        return category_id

    def _load_active_category(self, category_id: str) -> Category:
        doc = self.category_dao.find_by_id(category_id)
        if not doc or not doc.get("actif", True):
            raise CategoryNotFoundError(
                f"Catégorie {category_id} introuvable."
            )
        return Category.from_mongo(doc)

    def _validate_metadata(
        self, metadata: Any, category_id: Optional[str]
    ) -> dict[str, Any]:
        """Valide les metadata (avec catégorie active, ou en libre forme)."""
        if category_id:
            category = self._load_active_category(category_id)
            return validate_metadata_for_category(metadata, category)
        return _validate_free_metadata(metadata)

    @staticmethod
    def _clean_titre(titre: Optional[str], filename: str) -> str:
        cleaned = (titre or "").strip()
        if not cleaned:
            cleaned = title_from_filename(filename)
        if len(cleaned) > TITRE_MAX_LENGTH:
            raise DocumentValidationError(
                f"Le titre ne doit pas dépasser "
                f"{TITRE_MAX_LENGTH} caractères."
            )
        return cleaned

    @staticmethod
    def _clean_optional_text(
        value: Optional[str], max_length: int, label: str
    ) -> Optional[str]:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            return None
        if len(cleaned) > max_length:
            raise DocumentValidationError(
                f"{label} ne doit pas dépasser {max_length} caractères."
            )
        return cleaned

    # -- Fichiers GridFS ----------------------------------------------------

    def _validate_file_metadata(
        self, raw_filename: Optional[str], content_type: Optional[str]
    ) -> str:
        """Valide nom, extension et type MIME ; retourne le nom nettoyé."""
        try:
            filename = clean_filename(raw_filename)
        except ValueError as exc:
            raise InvalidFileError(str(exc)) from None

        extension = get_extension(filename)
        if extension not in ALLOWED_EXTENSIONS:
            raise UnsupportedFileTypeError(
                "Type de fichier non autorisé. Extensions acceptées : "
                f"{', '.join(sorted(ALLOWED_EXTENSIONS))}."
            )

        cleaned_type = (content_type or "").strip().lower()
        if cleaned_type and cleaned_type not in GENERIC_CONTENT_TYPES:
            allowed = ALLOWED_CONTENT_TYPES.get(extension, frozenset())
            if cleaned_type not in allowed:
                raise UnsupportedFileTypeError(
                    f"Type MIME '{cleaned_type}' incohérent avec "
                    f"l'extension .{extension}."
                )
        return filename

    async def _stream_to_gridfs(
        self, file: UploadFile, filename: str, content_type: str
    ) -> tuple[Any, int, str]:
        """Stream le fichier vers GridFS (jamais en mémoire complète).

        Retourne ``(file_id, size, sha256)`` — ``file_id`` est l'ObjectId
        natif attendu par ``GridFS.get`` (une chaîne ne correspondrait pas).
        - Fichier vide → 422 (fichier annulé).
        - Fichier > 20 Mo → 413 (fichier annulé).
        - Toute erreur annule le fichier partiel (pas d'orphelin).
        """
        sha = hashlib.sha256()
        total = 0
        grid_in = None
        try:
            grid_in = self.fs.new_file(
                filename=filename,
                content_type=content_type or "application/octet-stream",
            )
            while True:
                chunk = await file.read(CHUNK_SIZE)
                if not chunk:
                    break
                total += len(chunk)
                if total > MAX_FILE_SIZE:
                    raise FileTooLargeError(
                        "Le fichier dépasse la taille maximale de 20 Mo."
                    )
                sha.update(chunk)
                grid_in.write(chunk)
            if total == 0:
                raise InvalidFileError("Le fichier est vide.")
            grid_in.close()
        except DocumentErrorTypes:
            _abort_quietly(grid_in)
            raise
        except Exception as exc:
            _abort_quietly(grid_in)
            raise GridFSOperationError(
                "Impossible de stocker le fichier."
            ) from exc
        return grid_in._id, total, sha.hexdigest()

    def _delete_gridfs_file(self, file_id: Any) -> None:
        """Suppression best-effort d'un fichier GridFS (compensation)."""
        try:
            self.fs.delete(file_id)
        except Exception:
            pass

    # -- Création ------------------------------------------------------------

    async def upload_document(
        self,
        file: UploadFile,
        titre: Optional[str] = None,
        description: Optional[str] = None,
        category_id: Optional[str] = None,
        metadata: Optional[dict[str, Any]] = None,
        commentaire: Optional[str] = None,
        uploaded_by: Optional[str] = None,
    ) -> DocumentResponse:
        """Upload d'un fichier : document + version 1 + fichier GridFS.

        Ordre garantit aucun document fantôme :
        validation → stockage GridFS → insertion document → insertion
        version ; chaque échec compense les étapes précédentes.
        """
        filename = self._validate_file_metadata(
            file.filename, file.content_type
        )
        clean_category_id = self._validate_category_id(category_id)
        # La catégorie/metadata sont validées AVANT tout stockage.
        validated_metadata = self._validate_metadata(
            metadata or {}, clean_category_id
        )
        clean_titre = self._clean_titre(titre, filename)
        clean_description = self._clean_optional_text(
            description, DESCRIPTION_MAX_LENGTH, "La description"
        )
        clean_commentaire = self._clean_optional_text(
            commentaire, COMMENTAIRE_MAX_LENGTH, "Le commentaire"
        )
        content_type = (file.content_type or "").strip().lower()

        file_id, size, sha256 = await self._stream_to_gridfs(
            file, filename, content_type
        )

        now = datetime.now(timezone.utc)
        doc: dict[str, Any] = {
            "titre": clean_titre,
            "description": clean_description,
            "category_id": clean_category_id,
            "owner_id": uploaded_by,
            "metadata": validated_metadata,
            "statut": STATUT_ACTIF,
            "current_version": 1,
            "date_creation": now,
            "date_modification": now,
            "created_by": uploaded_by,
            "updated_by": None,
            "deleted_at": None,
            "deleted_by": None,
        }

        try:
            self.document_dao.create(doc)
        except Exception:
            # Échec Mongo après upload GridFS → fichier orphelin supprimé.
            self._delete_gridfs_file(file_id)
            raise

        version: dict[str, Any] = {
            "document_id": doc["_id"],
            "version": 1,
            "file_id": file_id,
            "filename": filename,
            "content_type": content_type or "application/octet-stream",
            "size": size,
            "sha256": sha256,
            "commentaire": clean_commentaire,
            "uploaded_by": uploaded_by,
            "date_creation": now,
        }
        try:
            self.version_dao.create(version)
        except DuplicateKeyError as exc:
            self.document_dao.delete(doc["_id"])
            self._delete_gridfs_file(file_id)
            raise VersionConflictError(
                "Une version 1 existe déjà pour ce document."
            ) from exc
        except Exception:
            self.document_dao.delete(doc["_id"])
            self._delete_gridfs_file(file_id)
            raise

        self.history_service.record_after_success(
            self.history_service.build_event(
                event_id=self.history_service.deterministic_id(
                    "imported", str(doc["_id"]), 1
                ),
                document_id=str(doc["_id"]),
                action=HistoryAction.IMPORTED,
                actor_id=uploaded_by,
                document_version=1,
                provider="manual",
                extras={"sha256": sha256, "filename": filename},
            )
        )
        return self._to_response(
            Document.from_mongo(doc),
            DocumentVersion.from_mongo(version),
        )

    # -- Lecture -------------------------------------------------------------

    def get_document(
        self,
        document_id: str,
        viewer_id: Optional[str],
        is_admin: bool,
    ) -> DocumentResponse:
        doc = self._load_visible(document_id, viewer_id, is_admin)
        return self._to_response(
            Document.from_mongo(doc), self._current_version(doc)
        )

    def list_documents(
        self,
        page: int = 1,
        page_size: int = 20,
        search: Optional[str] = None,
        category_id: Optional[str] = None,
        owner_id: Optional[str] = None,
        include_deleted: bool = False,
        viewer_id: Optional[str] = None,
        is_admin: bool = False,
    ) -> PaginatedDocuments:
        """Liste paginée (titres et noms de fichiers pour ``search``)."""
        if page < 1:
            page = 1
        if page_size < 1 or page_size > 100:
            page_size = 20

        clean_search = search.strip() if isinstance(search, str) else None
        if not clean_search:
            clean_search = None
        clean_category = self._validate_category_id(category_id)

        search_version_ids = None
        if clean_search:
            pattern = {
                "$regex": re.escape(clean_search),
                "$options": "i",
            }
            search_version_ids = (
                self.version_dao.document_ids_matching_filename(pattern)
            )

        skip = (page - 1) * page_size
        filter_kwargs: dict[str, Any] = {
            "owner_id": owner_id,
            "category_id": clean_category,
            "include_deleted": include_deleted,
            "search": clean_search,
            "search_version_ids": search_version_ids,
        }
        docs = self.document_dao.list(
            skip=skip, limit=page_size, **filter_kwargs
        )
        total = self.document_dao.count(**filter_kwargs)
        current_versions = self._attach_current_versions(docs)

        items = []
        for d in docs:
            document = Document.from_mongo(d)
            items.append(
                self._to_response(
                    document, current_versions.get(document.id)
                )
            )
        return PaginatedDocuments(
            items=items, total=total, page=page, page_size=page_size
        )

    # -- Métadonnées ---------------------------------------------------------

    def update_document(
        self,
        document_id: str,
        update: DocumentUpdate,
        updated_by: Optional[str],
        viewer_id: Optional[str],
        is_admin: bool,
    ) -> DocumentResponse:
        """Met à jour titre/description/catégorie/metadata (pas le fichier).

        Si la catégorie change, TOUTE la metadata (fournie ou existante)
        est revalidée selon la nouvelle catégorie.
        """
        doc = self._load_visible(document_id, viewer_id, is_admin)
        fields = update.model_dump(exclude_unset=True)

        # État final après mise à jour, revalidé en entier.
        if "category_id" in fields:
            new_category_id = self._validate_category_id(
                fields["category_id"]
            )
        else:
            new_category_id = doc.get("category_id")
        if "metadata" in fields:
            new_metadata: Any = fields["metadata"] or {}
        else:
            new_metadata = dict(doc.get("metadata") or {})

        validated_metadata = self._validate_metadata(
            new_metadata, new_category_id
        )
        fields["metadata"] = validated_metadata
        fields["category_id"] = new_category_id

        if "titre" in fields:
            fields["titre"] = self._clean_titre(
                fields["titre"], doc.get("titre") or ""
            )
        if "description" in fields:
            fields["description"] = self._clean_optional_text(
                fields["description"],
                DESCRIPTION_MAX_LENGTH,
                "La description",
            )

        fields["date_modification"] = datetime.now(timezone.utc)
        if updated_by is not None:
            fields["updated_by"] = updated_by

        # Traçabilité : diff par champ (aucun événement si rien ne change).
        changes: dict[str, Any] = {}
        old_metadata = dict(doc.get("metadata") or {})
        for key in ("titre", "description"):
            if key in fields and fields[key] != doc.get(key):
                changes[key] = {
                    "previous": doc.get(key), "new": fields[key]}
        if new_category_id != doc.get("category_id"):
            changes["category_id"] = {
                "previous": doc.get("category_id"),
                "new": new_category_id,
            }
        for key in set(old_metadata) | set(validated_metadata):
            old_v, new_v = old_metadata.get(key), validated_metadata.get(key)
            if key not in old_metadata or key not in validated_metadata or (
                old_v != new_v or type(old_v) is not type(new_v)
            ):
                changes[f"metadata.{key}"] = {
                    "previous": old_v if key in old_metadata else None,
                    "new": new_v if key in validated_metadata else None,
                }
        event = None
        if changes:
            action = (
                HistoryAction.CATEGORY_CHANGED
                if "category_id" in changes
                else HistoryAction.METADATA_UPDATED
            )
            event = self.history_service.build_event(
                document_id=str(doc["_id"]),
                action=action,
                actor_id=updated_by,
                document_version=doc.get("current_version"),
                changes=changes,
                provider="manual",
            )
            updated = self._write_atomic(doc, fields, event)
        else:
            updated = self.document_dao.update(document_id, fields)
        if not updated:
            raise DocumentNotFoundError("Document introuvable.")
        return self._to_response(
            Document.from_mongo(updated),
            self._current_version(updated),
        )

    # -- Versions ------------------------------------------------------------

    async def add_version(
        self,
        document_id: str,
        file: UploadFile,
        commentaire: Optional[str] = None,
        uploaded_by: Optional[str] = None,
        viewer_id: Optional[str] = None,
        is_admin: bool = False,
    ) -> DocumentVersionResponse:
        """Nouvelle version : fichier suivant, historique conservé."""
        doc = self._load_visible(document_id, viewer_id, is_admin)
        filename = self._validate_file_metadata(
            file.filename, file.content_type
        )
        clean_commentaire = self._clean_optional_text(
            commentaire, COMMENTAIRE_MAX_LENGTH, "Le commentaire"
        )
        content_type = (file.content_type or "").strip().lower()

        file_id, size, sha256 = await self._stream_to_gridfs(
            file, filename, content_type
        )

        now = datetime.now(timezone.utc)
        next_version = int(doc.get("current_version", 1)) + 1
        version: dict[str, Any] = {
            "document_id": doc["_id"],
            "version": next_version,
            "file_id": file_id,
            "filename": filename,
            "content_type": content_type or "application/octet-stream",
            "size": size,
            "sha256": sha256,
            "commentaire": clean_commentaire,
            "uploaded_by": uploaded_by,
            "date_creation": now,
        }
        try:
            self.version_dao.create(version)
        except DuplicateKeyError as exc:
            self._delete_gridfs_file(file_id)
            raise VersionConflictError(
                f"La version {next_version} existe déjà."
            ) from exc
        except Exception:
            self._delete_gridfs_file(file_id)
            raise

        try:
            updated = self.document_dao.update(
                document_id,
                {
                    "current_version": next_version,
                    "date_modification": now,
                    "updated_by": uploaded_by,
                },
            )
            if not updated:
                raise DocumentNotFoundError("Document introuvable.")
        except Exception:
            # Compensation : la version et le fichier ne doivent pas
            # rester orphelins si la mise à jour du document échoue.
            self.version_dao.delete(version.get("_id"))
            self._delete_gridfs_file(file_id)
            raise

        self.history_service.record_after_success(
            self.history_service.build_event(
                event_id=self.history_service.deterministic_id(
                    "version_added", str(doc["_id"]), next_version
                ),
                document_id=str(doc["_id"]),
                action=HistoryAction.VERSION_ADDED,
                actor_id=uploaded_by,
                document_version=next_version,
                provider="manual",
                extras={"sha256": sha256, "filename": filename},
            )
        )
        return self._version_response(DocumentVersion.from_mongo(version))

    def list_versions(
        self,
        document_id: str,
        viewer_id: Optional[str],
        is_admin: bool,
    ) -> list[DocumentVersionResponse]:
        """Historique : de la version la plus récente à la plus ancienne."""
        doc = self._load_visible(document_id, viewer_id, is_admin)
        versions = self.version_dao.list_by_document(doc["_id"])
        return [
            self._version_response(DocumentVersion.from_mongo(v))
            for v in versions
        ]

    def restore_version(
        self,
        document_id: str,
        version_number: int,
        restored_by: Optional[str],
        viewer_id: Optional[str],
        is_admin: bool,
    ) -> DocumentVersionResponse:
        """Restaure une ancienne version en créant une version courante.

        Le contenu est référencé (même fichier GridFS) : l'historique
        existant n'est jamais réécrit.
        """
        doc = self._load_visible(document_id, viewer_id, is_admin)
        old = self.version_dao.find(doc["_id"], version_number)
        if not old:
            raise DocumentVersionNotFoundError(
                f"Version {version_number} introuvable."
            )

        now = datetime.now(timezone.utc)
        next_version = int(doc.get("current_version", 1)) + 1
        version: dict[str, Any] = {
            "document_id": doc["_id"],
            "version": next_version,
            "file_id": old["file_id"],
            "filename": old.get("filename", ""),
            "content_type": old.get(
                "content_type", "application/octet-stream"
            ),
            "size": int(old.get("size", 0)),
            "sha256": old.get("sha256", ""),
            "commentaire": f"Restauration de la version {version_number}",
            "uploaded_by": restored_by,
            "date_creation": now,
        }
        try:
            self.version_dao.create(version)
        except DuplicateKeyError as exc:
            raise VersionConflictError(
                f"La version {next_version} existe déjà."
            ) from exc

        try:
            updated = self.document_dao.update(
                document_id,
                {
                    "current_version": next_version,
                    "date_modification": now,
                    "updated_by": restored_by,
                },
            )
            if not updated:
                raise DocumentNotFoundError("Document introuvable.")
        except Exception:
            self.version_dao.delete(version.get("_id"))
            raise

        self.history_service.record_after_success(
            self.history_service.build_event(
                event_id=self.history_service.deterministic_id(
                    "version_restored", str(doc["_id"]), next_version,
                    version_number,
                ),
                document_id=str(doc["_id"]),
                action=HistoryAction.VERSION_RESTORED,
                actor_id=restored_by,
                document_version=next_version,
                previous_value=version_number,
                provider="manual",
                extras={
                    "restored_from_version": version_number,
                    "sha256": old.get("sha256", ""),
                },
            )
        )
        return self._version_response(DocumentVersion.from_mongo(version))

    # -- Téléchargement ------------------------------------------------------

    def _build_download(
        self, version: dict[str, Any]
    ) -> FileDownload:
        try:
            grid_out = self.fs.get(version["file_id"])
        except GridFSError:
            raise DocumentVersionNotFoundError(
                "Fichier introuvable."
            ) from None

        def stream() -> Iterator[bytes]:
            while True:
                chunk = grid_out.read(CHUNK_SIZE)
                if not chunk:
                    break
                yield chunk

        return FileDownload(
            filename=version.get("filename", "document"),
            content_type=version.get(
                "content_type", "application/octet-stream"
            ),
            size=int(version.get("size", 0)),
            iterator=stream(),
        )

    def download_current(
        self,
        document_id: str,
        viewer_id: Optional[str],
        is_admin: bool,
    ) -> FileDownload:
        doc = self._load_visible(document_id, viewer_id, is_admin)
        version = self.version_dao.find(
            doc["_id"], int(doc.get("current_version", 1))
        )
        if not version:
            raise DocumentVersionNotFoundError("Fichier introuvable.")
        return self._build_download(version)

    def download_version(
        self,
        document_id: str,
        version_number: int,
        viewer_id: Optional[str],
        is_admin: bool,
    ) -> FileDownload:
        doc = self._load_visible(document_id, viewer_id, is_admin)
        version = self.version_dao.find(doc["_id"], version_number)
        if not version:
            raise DocumentVersionNotFoundError(
                f"Version {version_number} introuvable."
            )
        return self._build_download(version)

    # -- Vérification et correction (Member 1) ------------------------------
    # statut_verification est indépendant de statut (cycle de vie UML
    # actif/supprime, géré par Member 2) : la vérification ne modifie
    # jamais `statut` et ne déclenche aucune validation définitive.

    def _track_verification_change(self, document_id, field_name, old_value, new_value, changed_by):
        """Enregistre un changement dans document_verification_tracks."""
        from bson import ObjectId
        oid = _to_object_id(document_id)
        self.db["document_verification_tracks"].insert_one({
            "document_id": oid if oid is not None else document_id,
            "field_name": field_name,
            "old_value": old_value,
            "new_value": new_value,
            "changed_by": changed_by,
            "date_creation": datetime.now(timezone.utc),
        })

    def _get_category_field_definition(self, category_id, field_name):
        try:
            category = self._load_active_category(category_id)
        except CategoryNotFoundError:
            return None
        for f in category.champs:
            if f.nom == field_name:
                return f
        return None

    def _analyse_metadata(self, doc: dict[str, Any]) -> dict[str, Any]:
        metadata = dict(doc.get("metadata") or {})
        category_id = doc.get("category_id")
        champs_ok: list[str] = []
        champs_manquants: list[str] = []
        champs_invalides: list[str] = []
        erreurs: list[str] = []
        obligatoires: list[str] = []
        category_nom = None
        if category_id:
            category = self._load_active_category(category_id)
            category_nom = category.nom
            fields = {f.nom: f for f in category.champs}
            obligatoires = [f.nom for f in category.champs if f.requis]
            for nom, field in fields.items():
                if nom not in metadata:  # 0/False présents => clé présente
                    if field.requis:
                        msg = f"Champ obligatoire '{field.libelle}' ({nom}) manquant."
                        champs_manquants.append(msg); erreurs.append(msg)
                else:
                    try:
                        _check_field_type(field, metadata[nom]); champs_ok.append(nom)
                    except MetadataValidationError as e:
                        msg = f"'{field.libelle}' ({nom}) : {e}"
                        champs_invalides.append(msg); erreurs.append(msg)
            for key in metadata:
                if key not in fields:
                    msg = f"Champ inconnu '{key}' pour la catégorie '{category.nom}'."
                    champs_invalides.append(msg); erreurs.append(msg)
        else:
            try:
                _validate_free_metadata(metadata)
                champs_ok = list(metadata.keys())
            except MetadataValidationError as e:
                erreurs.append(str(e)); champs_invalides.append(str(e))
        total = len(obligatoires) if category_id else len(champs_ok)
        ok_requis = sum(1 for n in obligatoires if n in champs_ok)
        completeness = 100.0 if not category_id else (round(100.0 * ok_requis / total, 2) if total else 100.0)
        return {"metadata": metadata, "category_id": category_id, "category_nom": category_nom,
                "champs_obligatoires": obligatoires, "champs_ok": champs_ok,
                "champs_manquants": champs_manquants, "champs_invalides": champs_invalides,
                "erreurs": erreurs, "completeness_percent": completeness}

    def _verification_result(self, doc, analysis, statut_verification=None):
        sv = statut_verification or doc.get("statut_verification") or STATUT_NON_VERIFI
        return VerificationResultResponse(
            document_id=str(doc["_id"]), verifie=(sv == STATUT_COMPLET),
            statut=doc.get("statut", STATUT_ACTIF), statut_verification=sv,
            category_id=doc.get("category_id"), category_nom=analysis["category_nom"],
            champs_obligatoires=analysis["champs_obligatoires"], champs_ok=analysis["champs_ok"],
            champs_manquants=analysis["champs_manquants"], champs_invalides=analysis["champs_invalides"],
            erreurs=analysis["erreurs"], completeness_percent=analysis["completeness_percent"],
            metadata=analysis["metadata"])

    @staticmethod
    def _derive_statut_verification(analysis) -> str:
        if analysis["champs_manquants"]:
            return STATUT_INCOMPLET
        if analysis["champs_invalides"]:
            return STATUT_CORRIGE
        return STATUT_COMPLET

    def _load_for_verification(self, document_id, viewer_id, is_admin):
        doc = self._load_visible(document_id, viewer_id, is_admin)
        if doc.get("statut", STATUT_ACTIF) != STATUT_ACTIF:
            raise DocumentNotFoundError("Document introuvable.")
        return doc

    def demarrer_verification(self, document_id, initiated_by, viewer_id=None, is_admin=False):
        doc = self._load_for_verification(document_id, viewer_id or initiated_by, is_admin)
        event = self.history_service.build_event(
            document_id=str(doc["_id"]),
            action=HistoryAction.VERIFICATION_STARTED,
            actor_id=initiated_by,
            document_version=doc.get("current_version"),
            previous_value=doc.get("statut_verification"),
            new_value=STATUT_EN_COURS,
            provider="manual",
        )
        self._write_atomic(
            doc,
            {"statut_verification": STATUT_EN_COURS,
             "date_modification": datetime.now(timezone.utc)},
            event,
        )
        analysis = self._analyse_metadata(doc)
        return {"document_id": str(doc["_id"]), "statut_verification": STATUT_EN_COURS,
                "categorie": analysis["category_nom"] or "libre",
                "champs_obligatoires": analysis["champs_obligatoires"], "initie_par": initiated_by,
                "date_debut": datetime.now(timezone.utc).isoformat()}

    def verify_document_metadata(self, document_id, viewer_id=None, is_admin=False) -> VerificationResultResponse:
        doc = self._load_for_verification(document_id, viewer_id, is_admin)
        analysis = self._analyse_metadata(doc)
        sv = self._derive_statut_verification(analysis)
        fields: dict[str, Any] = {"statut_verification": sv, "date_modification": datetime.now(timezone.utc)}
        event = None
        if sv != (doc.get("statut_verification") or STATUT_NON_VERIFI):
            event = self.history_service.build_event(
                document_id=str(doc["_id"]),
                action=HistoryAction.VERIFICATION_COMPLETED,
                actor_id=viewer_id,
                document_version=doc.get("current_version"),
                previous_value=doc.get("statut_verification"),
                new_value=sv,
                provider="manual",
            )
            updated = self._write_atomic(doc, fields, event)
        else:
            updated = self.document_dao.update(document_id, fields)
        return self._verification_result(updated or doc, analysis, sv)

    def get_verification_status(self, document_id, viewer_id=None, is_admin=False) -> VerificationResultResponse:
        doc = self._load_for_verification(document_id, viewer_id, is_admin)
        return self._verification_result(doc, self._analyse_metadata(doc))

    def corriger_champ_obligatoire(self, document_id, field_name, value, corrected_by, viewer_id=None, is_admin=False) -> CorrectionResponse:
        """Corrige un champ ; valide AVANT toute écriture (aucune modif si invalide)."""
        doc = self._load_for_verification(document_id, viewer_id or corrected_by, is_admin)
        if value is None:
            raise DocumentFieldInvalidError("La valeur ne peut pas être null.")
        category_id = doc.get("category_id")
        if not category_id:
            raise DocumentVerificationError("Aucune catégorie associée à ce document.")
        category = self._load_active_category(category_id)
        fields = {f.nom: f for f in category.champs}
        if field_name not in fields:
            raise DocumentFieldInvalidError(f"Champ '{field_name}' inconnu pour la catégorie '{category.nom}'.")
        field = fields[field_name]
        try:
            validated = _check_field_type(field, value)
        except MetadataValidationError as e:
            raise DocumentFieldInvalidError(str(e)) from e
        metadata = dict(doc.get("metadata") or {})
        old_value = metadata.get(field_name)
        if field_name in metadata and old_value == validated and type(old_value) is type(validated):
            return CorrectionResponse(success=True, changed=False, document_id=str(doc["_id"]), field=field_name,
                value=validated, previous_value=old_value, message="Aucun changement.",
                statut_verification=doc.get("statut_verification") or STATUT_NON_VERIFI,
                verification=self._verification_result(doc, self._analyse_metadata(doc)))
        metadata[field_name] = validated
        # Décision humaine vs suggestion : si l'analyse courante avait
        # suggéré une autre valeur pour ce champ, la correction est
        # tracée comme correction de suggestion (pas comme acceptation).
        human_decision = None
        suggestion_id = None
        try:
            analysis_doc = self.db["document_analyses"].find_one({
                "document_id": _to_object_id(doc["_id"]) or doc["_id"],
                "version": int(doc.get("current_version", 1)),
            })
        except Exception:
            analysis_doc = None
        if isinstance(analysis_doc, dict):
            suggested_meta = analysis_doc.get("suggested_metadata") or {}
            if field_name in suggested_meta and (
                suggested_meta[field_name] != validated
                or type(suggested_meta[field_name]) is not type(validated)
            ):
                human_decision = "corrected"
                suggestion_id = self.history_service.deterministic_id(
                    "suggestion", str(doc["_id"]),
                    int(doc.get("current_version", 1)),
                    analysis_doc.get("analysis_run_id") or "",
                )
        # Ordre corrigé : écriture métier + intention d'événement atomiques
        # (pending embarqué), track matérialisé ensuite par le drainage.
        # Un échec de mise à jour ne produit donc aucun événement "success".
        event = self.history_service.build_event(
            document_id=str(doc["_id"]),
            action=HistoryAction.FIELD_CORRECTED,
            actor_id=corrected_by,
            document_version=doc.get("current_version"),
            field_name=field_name,
            previous_value=old_value,
            new_value=validated,
            provider="manual",
            human_decision=human_decision,
            suggestion_id=suggestion_id,
        )
        updated = self._write_atomic(doc, {
            "metadata": metadata, "statut_verification": STATUT_NON_VERIFI,
            "updated_by": corrected_by, "date_modification": datetime.now(timezone.utc)}, event)
        updated = updated or {**doc, "metadata": metadata}
        return CorrectionResponse(success=True, changed=True, document_id=str(doc["_id"]), field=field_name,
            value=validated, previous_value=old_value, message=f"Champ '{field.libelle}' corrigé avec succès.",
            statut_verification=STATUT_NON_VERIFI,
            verification=self._verification_result(updated, self._analyse_metadata(updated)))

    # -- Suppression logique -------------------------------------------------

    def delete_document(
        self,
        document_id: str,
        deleted_by: Optional[str],
        viewer_id: Optional[str],
        is_admin: bool,
    ) -> None:
        """Suppression logique : rien n'est supprimé physiquement."""
        doc = self._load_visible(document_id, viewer_id, is_admin)
        if doc.get("statut", STATUT_ACTIF) != STATUT_ACTIF:
            raise DocumentNotFoundError("Document introuvable.")
        now = datetime.now(timezone.utc)
        event = self.history_service.build_event(
            document_id=str(doc["_id"]),
            action=HistoryAction.DELETED,
            actor_id=deleted_by,
            document_version=doc.get("current_version"),
            previous_value=doc.get("statut", STATUT_ACTIF),
            new_value=STATUT_SUPPRIME,
            provider="manual",
        )
        # Même écriture atomique/CAS que les autres opérations (refus si
        # un pending antérieur est irrécupérable, jamais écrasé).
        self._write_atomic(
            doc,
            {
                "statut": STATUT_SUPPRIME,
                "deleted_at": now,
                "deleted_by": deleted_by,
                "date_modification": now,
            },
            event,
        )


def _abort_quietly(grid_in: Any) -> None:
    """Annule un fichier GridFS partiel (best-effort)."""
    if grid_in is None:
        return
    try:
        grid_in.abort()
    except Exception:
        pass
