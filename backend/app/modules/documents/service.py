"""Service pour la gestion des documents (GridFS + versions + ownership).

Règles de propriété (Sprint 3) :
- GED_USER : voit et ne modifie que ses propres documents ; un document
  d'un autre utilisateur répond 404 (jamais 403) pour ne pas révéler son
  existence.
- ADMIN : voit et modifie tous les documents.
"""

import hashlib
import re
import uuid
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta, timezone
from typing import Any, Iterator, Optional

from fastapi import UploadFile
from gridfs.errors import GridFSError
from pymongo import DESCENDING
from pymongo.errors import DuplicateKeyError

from app.core.database import get_database, get_gridfs
from app.modules.analysis.dao import AnalysisDAO
from app.modules.analysis.model import STATUTS as ANALYSIS_STATUTS
from app.modules.analysis.processing import request_fields
from app.modules.categories.dao import CategoryDAO
from app.modules.categories.barrier import CategoryBarrier
from app.modules.categories.exceptions import CategoryNotFoundError
from app.modules.categories.model import Category, CategoryFieldType
from app.modules.documents.dao import (
    DocumentDAO,
    DocumentVersionDAO,
    _revision_filter,
    _to_object_id,
)
from app.modules.documents.exceptions import (
    DocumentError,
    DocumentFieldInvalidError,
    DocumentNotFoundError,
    DocumentValidationError,
    DocumentValidationConflictError,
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
    EVENTS_COLLECTION,
    HistoryAction,
    HistoryEvent,
    HistoryService,
    HistoryWriteError,
    sanitize_value,
)
from app.modules.documents.lifecycle import resolve_lifecycle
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
    VALIDATION_PENDING,
    VALIDATION_REJECTED,
    VALIDATION_STATUTS,
    VALIDATION_VALIDATED,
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
    HistoryEventResponse,
    PaginatedDocuments,
    PaginatedHistory,
    PaginatedSearchDocuments,
    SearchDocumentItem,
    ValidationResponse,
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

    def _write_atomic(
        self,
        doc: dict,
        fields: dict,
        event,
        extra_filter: Optional[dict] = None,
    ) -> dict:
        """Écriture métier + pending atomiques, protégée en concurrence.

        Drain d'abord tout pending préexistant (jamais écrasé) ; écriture
        conditionnelle CAS (``update_if_no_pending``) : si un écrivain
        concurrent a posé son pending entre la lecture et l'écriture,
        l'opération est refusée (``HistoryWriteError`` → 503) sans rien
        appliquer — le client retente avec un état frais, donc des
        valeurs ``previous`` correctes. Le drainage de l'événement de
        l'opération est best-effort : un échec laisse le pending
        récupérable, l'issue métier déjà appliquée est préservée.

        ``extra_filter`` (optionnel) renforce le CAS (ex. : n'appliquer
        l'état de validation cible que s'il n'est pas déjà atteint).
        """
        fields = self.history_service.prepare_atomic_fields(doc, fields, event)
        updated = self.document_dao.update_if_no_pending(
            str(doc["_id"]), fields, extra_filter=extra_filter
        )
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
        analysis_status: str | None = None,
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
            lifecycle_status=resolve_lifecycle(
                document.validation_status, document.statut_verification, analysis_status
            ),
            # Anciens documents sans champ : exposés comme "pending".
            validation_status=document.validation_status
            or VALIDATION_PENDING,
            validated_by=document.validated_by,
            validated_at=document.validated_at,
            rejection_reason=document.rejection_reason,
            current_version=document.current_version,
            date_creation=document.date_creation,
            date_modification=document.date_modification,
            created_by=document.created_by,
            updated_by=document.updated_by,
            deleted_at=document.deleted_at,
            deleted_by=document.deleted_by,
            metadata_revision=document.metadata_revision,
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

    def _current_analysis_statuses(self, docs: list[dict[str, Any]]) -> dict[tuple[str, int], str]:
        managed = {}
        legacy = []
        for doc in docs:
            version = int(doc.get("current_version", 1))
            job = doc.get("processing") or {}
            if job.get("version") == version:
                managed[(str(doc["_id"]), version)] = job["state"]
            else:
                legacy.append((doc["_id"], version))
        if legacy:
            managed.update(AnalysisDAO(self.db).find_statuses(legacy))
        return managed

    def _to_current_response(self, doc: dict[str, Any]) -> DocumentResponse:
        document = Document.from_mongo(doc)
        statuses = self._current_analysis_statuses([doc])
        return self._to_response(
            document, self._current_version(doc),
            statuses.get((document.id, document.current_version)),
        )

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
            "processing": request_fields(1, uploaded_by),
            "human_review": None,
            "validation_status": VALIDATION_PENDING,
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
        return self._to_current_response(doc)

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
        analysis_statuses = self._current_analysis_statuses(docs)

        items = []
        for d in docs:
            document = Document.from_mongo(d)
            items.append(
                self._to_response(
                    document, current_versions.get(document.id),
                    analysis_statuses.get((document.id, document.current_version)),
                )
            )
        return PaginatedDocuments(
            items=items, total=total, page=page, page_size=page_size
        )

    # -- Recherche avancée (Member 2) ---------------------------------------

    @staticmethod
    def _search_extrait(
        q: str,
        doc: dict[str, Any],
        analysis: Optional[dict[str, Any]],
        filename: Optional[str],
    ) -> Optional[str]:
        """Extrait court (~160 car.) autour de la première correspondance.

        Le texte complet ne quitte jamais la base : seul un fenêtrage
        autour de la correspondance est renvoyé.
        """
        needle = q.lower()
        sources: list[str] = [
            str(doc.get("titre") or ""),
            str(doc.get("description") or ""),
            " | ".join(
                str(v) for v in (doc.get("metadata") or {}).values()
            ),
            str(filename or ""),
        ]
        if isinstance(analysis, dict):
            sources.append(str(analysis.get("texte_extrait") or ""))
            sources.append(str(analysis.get("resume") or ""))
            sources.append(
                " ".join(
                    str(m) for m in (analysis.get("mots_cles") or [])
                )
            )
            entites = analysis.get("entites")
            if isinstance(entites, dict):
                sources.append(
                    " | ".join(
                        str(v)
                        for values in entites.values()
                        for v in (
                            values if isinstance(values, list) else [values]
                        )
                    )
                )
        for text in sources:
            idx = text.lower().find(needle)
            if idx < 0:
                continue
            start = max(0, idx - 60)
            chunk = " ".join(text[start:start + 160].split())
            prefix = "…" if start > 0 else ""
            suffix = "…" if start + 160 < len(text) else ""
            return f"{prefix}{chunk}{suffix}"
        return None

    def search_documents(
        self,
        page: int = 1,
        page_size: int = 20,
        q: Optional[str] = None,
        category_id: Optional[str] = None,
        statut: Optional[str] = None,
        statut_validation: Optional[str] = None,
        statut_analyse: Optional[str] = None,
        date_debut: Optional[date] = None,
        date_fin: Optional[date] = None,
        owner_id: Optional[str] = None,
        sort: Optional[str] = "date_creation",
        order: Optional[str] = None,
        viewer_id: Optional[str] = None,
        is_admin: bool = False,
    ) -> PaginatedSearchDocuments:
        """Recherche avancée paginée (même contrat que la liste).

        Propriété stricte : GED_USER ne voit que SES documents actifs
        (``owner_id``/``statut`` forcés, filtres propriétaire et
        suppression ignorés) ; ADMIN filtre le propriétaire et inclut
        les documents supprimés uniquement avec un filtre ``statut``
        explicite.
        """
        if page < 1:
            page = 1
        if page_size < 1 or page_size > 100:
            page_size = 20
        if sort not in (None, "date_creation", "titre"):
            raise DocumentValidationError("Tri invalide.")
        if order not in (None, "asc", "desc"):
            raise DocumentValidationError("Ordre de tri invalide.")
        if statut not in (None, "actif", "supprime", "tous"):
            raise DocumentValidationError("Statut invalide.")
        if statut_validation is not None and (
            statut_validation not in VALIDATION_STATUTS
        ):
            raise DocumentValidationError("Statut de validation invalide.")
        if statut_analyse is not None and (
            statut_analyse not in ANALYSIS_STATUTS
        ):
            raise DocumentValidationError("Statut d'analyse invalide.")

        clean_q = q.strip() if isinstance(q, str) else None
        if not clean_q:
            clean_q = None

        base: dict[str, Any] = {}
        if not is_admin:
            # Propriété stricte : ses documents actifs uniquement.
            base["owner_id"] = viewer_id
            base["statut"] = STATUT_ACTIF
        else:
            statut_value = statut or STATUT_ACTIF
            if statut_value != "tous":
                base["statut"] = statut_value
            if owner_id:
                base["owner_id"] = owner_id

        clean_category = self._validate_category_id(category_id)
        if clean_category:
            base["category_id"] = clean_category

        if statut_validation == VALIDATION_PENDING:
            # Compatibilité ascendante : les documents antérieurs sans
            # champ valent « pending ».
            base["$or"] = [
                {"validation_status": VALIDATION_PENDING},
                {"validation_status": {"$exists": False}},
                {"validation_status": None},
            ]
        elif statut_validation:
            base["validation_status"] = statut_validation

        if date_debut or date_fin:
            rng: dict[str, Any] = {}
            if date_debut:
                rng["$gte"] = datetime(
                    date_debut.year, date_debut.month, date_debut.day,
                    tzinfo=timezone.utc,
                )
            if date_fin:
                # Inclusif sur toute la journée (borne exclusive au
                # lendemain).
                rng["$lt"] = (
                    datetime(
                        date_fin.year, date_fin.month, date_fin.day,
                        tzinfo=timezone.utc,
                    )
                    + timedelta(days=1)
                )
            base["date_creation"] = rng

        docs, total = self.document_dao.search(
            base_filter=base,
            q=clean_q,
            statut_analyse=statut_analyse,
            sort=sort or "date_creation",
            order=order,
            skip=(page - 1) * page_size,
            limit=page_size,
        )

        items: list[SearchDocumentItem] = []
        for d in docs:
            analysis: Optional[dict[str, Any]] = None
            analysis_rows = d.get("analyse")
            if isinstance(analysis_rows, list) and analysis_rows:
                analysis = analysis_rows[0]
            current = None
            version_rows = d.get("version_courante")
            if isinstance(version_rows, list) and version_rows:
                current = DocumentVersion.from_mongo(version_rows[0])
            if current is None:
                current = self._current_version(d)
            response = self._to_response(
                Document.from_mongo(d), current, analysis.get("statut") if analysis else None
            )
            extrait = None
            if clean_q:
                extrait = self._search_extrait(
                    clean_q,
                    d,
                    analysis,
                    current.filename if current else None,
                )
            items.append(
                SearchDocumentItem(**response.model_dump(), extrait=extrait)
            )
        return PaginatedSearchDocuments(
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
        target = fields.get("category_id", doc.get("category_id"))
        with CategoryBarrier(self.db).decision(doc, [doc.get("category_id"), target]):
            return self._update_document(doc, fields, updated_by)

    def _update_document(self, doc, fields, updated_by):
        document_id = str(doc["_id"])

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

        # Anti-lost-update et validated guard : CAS révision + blocage document validé.
        current_revision = int(doc.get("metadata_revision") or 0)
        is_metadata_change = "metadata" in fields or "category_id" in fields or any(k in fields for k in ("titre", "description"))
        if is_metadata_change:
            if (doc.get("validation_status") or "pending") == "validated":
                raise DocumentValidationConflictError(
                    "Document définitivement validé : modification des métadonnées impossible."
                )
            fields["metadata_revision"] = current_revision + 1
            fields.update(self.reassessment_fields({**doc, **fields}))

        # Traçabilité : diff par champ (aucun événement si rien ne change).
        changes: dict[str, Any] = {}
        old_metadata = dict(doc.get("metadata") or {})
        for key in ("titre", "description"):
            if key in fields and fields[key] != doc.get(key):
                changes[key] = {
                    "previous": doc.get(key), "new": fields[key]}
        if new_category_id != doc.get("category_id"):
            fields["assessed_category_revision"] = None
            fields["category_assignment_id"] = uuid.uuid4().hex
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
            extra_filter = None
            if is_metadata_change:
                # CAS révision + garde « validé » dans le filtre atomique :
                # une validation définitive concurrente ne peut pas être
                # contournée entre la lecture et l'écriture.
                extra_filter = {
                    "validation_status": {"$ne": "validated"},
                    **_revision_filter(current_revision),
                }
            updated = self._write_atomic(doc, fields, event, extra_filter=extra_filter)
        else:
            # Aucun changement vs lecture : ne pas réécrire aveuglément
            # (cela écraserait une écriture concurrente et la révision).
            # Écriture conditionnelle identique, sans événement.
            no_change_filter = None
            if is_metadata_change:
                no_change_filter = {
                    "validation_status": {"$ne": "validated"},
                    **_revision_filter(current_revision),
                }
            updated = self.document_dao.update_if_no_pending(
                document_id, fields, extra_filter=no_change_filter
            )
            if updated is None:
                raise HistoryWriteError(
                    "Mise à jour concurrente détectée : réessayez l'opération."
                )
        if not updated:
            raise DocumentNotFoundError("Document introuvable.")
        return self._to_current_response(updated)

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
            updated = self.document_dao.update_if_no_pending(
                document_id,
                self._activation_fields(next_version, uploaded_by, now),
                extra_filter={"current_version": next_version - 1, "statut": STATUT_ACTIF},
                increment={"metadata_revision": 1},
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
            updated = self.document_dao.update_if_no_pending(
                document_id,
                self._activation_fields(next_version, restored_by, now),
                extra_filter={"current_version": next_version - 1, "statut": STATUT_ACTIF},
                increment={"metadata_revision": 1},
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

    @staticmethod
    def _activation_fields(version, actor_id, now):
        return {
            "current_version": version,
            "processing": request_fields(version, actor_id),
            "processing_retry_keys": [],
            "statut_verification": STATUT_NON_VERIFI,
            "human_review": None,
            "approved_category_revision": None,
            "validation_status": VALIDATION_PENDING,
            "validated_by": None,
            "validated_at": None,
            "rejection_reason": None,
            "last_analysis_run_id": None,
            "last_claim_token": None,
            "date_modification": now,
            "updated_by": actor_id,
        }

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

    # -- Aperçu sécurisé (Phase 2) -----------------------------------------
    # Types prévisualisables : signature réelle du contenu exigée, jamais
    # seulement l'extension ou le MIME déclaré. Le fichier GridFS n'est
    # jamais modifié ; seul un préfixe est lu puis réémis tel quel.

    _PREVIEW_SIGNATURES: tuple[tuple[bytes, str, str], ...] = (
        (b"%PDF-", "application/pdf", "pdf"),
        (b"\x89PNG\r\n\x1a\n", "image/png", "png"),
        (b"\xff\xd8\xff", "image/jpeg", "jpeg"),
    )

    def preview_version(
        self,
        document_id: str,
        version_number: int,
        viewer_id: Optional[str],
        is_admin: bool,
    ) -> FileDownload:
        """Prépare l'aperçu d'une version (PDF/PNG/JPEG validés).

        - Même contrôle d'accès que le téléchargement (404 si invisible).
        - Document supprimé → 404 explicite (y compris pour un admin).
        - Version rattachée à un autre document → 404.
        - Signature absente/non reconnue ou MIME déclaré incohérent → 415.
        """
        doc = self._load_visible(document_id, viewer_id, is_admin)
        if doc.get("statut", STATUT_ACTIF) != STATUT_ACTIF:
            raise DocumentNotFoundError("Document introuvable.")
        version = self.version_dao.find(doc["_id"], version_number)
        if not version:
            raise DocumentVersionNotFoundError(
                f"Version {version_number} introuvable."
            )
        owner = version.get("document_id")
        if owner is not None and str(owner) != str(doc["_id"]):
            raise DocumentVersionNotFoundError(
                f"Version {version_number} introuvable."
            )
        try:
            grid_out = self.fs.get(version["file_id"])
        except GridFSError:
            raise DocumentVersionNotFoundError(
                "Fichier introuvable."
            ) from None

        prefix = grid_out.read(8) or b""
        detected_type: Optional[str] = None
        for signature, media_type, _kind in self._PREVIEW_SIGNATURES:
            if prefix.startswith(signature):
                detected_type = media_type
                break
        if detected_type is None:
            raise UnsupportedFileTypeError(
                "Aperçu non pris en charge pour ce fichier."
            )
        declared = (
            str(version.get("content_type") or "")
            .strip().lower().split(";", 1)[0].strip()
        )
        if declared and declared not in GENERIC_CONTENT_TYPES:
            if declared != detected_type:
                raise UnsupportedFileTypeError(
                    "Le contenu réel du fichier ne correspond pas "
                    "à son type déclaré : aperçu refusé."
                )

        def stream() -> Iterator[bytes]:
            if prefix:
                yield prefix
            while True:
                chunk = grid_out.read(CHUNK_SIZE)
                if not chunk:
                    break
                yield chunk

        return FileDownload(
            filename=version.get("filename", "document"),
            content_type=detected_type,
            size=int(version.get("size", 0)),
            iterator=stream(),
        )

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

    def _analyse_metadata(self, doc: dict[str, Any], category=None) -> dict[str, Any]:
        metadata = dict(doc.get("metadata") or {})
        category_id = doc.get("category_id")
        champs_ok: list[str] = []
        champs_manquants: list[str] = []
        champs_invalides: list[str] = []
        erreurs: list[str] = []
        obligatoires: list[str] = []
        category_nom = None
        if category_id:
            category = category or self._load_active_category(category_id)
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

    def reassessment_fields(self, doc, category=None):
        analysis = self._analyse_metadata(doc, category)
        return {
            "statut_verification": self._derive_statut_verification(analysis),
            "human_review": None,
        }

    def reassess_category_document(self, doc, proposed):
        category = Category.from_mongo(proposed)
        fields = self.reassessment_fields(doc, category)
        fields.update({
            "assessed_category_revision": category.revision,
            "metadata_revision": int(doc.get("metadata_revision") or 0) + 1,
        })
        if self._current_validation(doc) == VALIDATION_VALIDATED:
            fields.update({
                "validation_status": VALIDATION_PENDING, "validated_at": None,
                "validated_by": None, "approved_category_revision": None,
            })
        event = self.history_service.build_event(
            document_id=str(doc["_id"]), action=HistoryAction.STATUS_CHANGED,
            document_version=doc.get("current_version"),
            previous_value=self._current_validation(doc),
            new_value=fields.get("validation_status", self._current_validation(doc)),
            extras={"domaine": "revision_categorie", "category_revision": category.revision},
        )
        event = replace(event, event_id=self.history_service.deterministic_id(
            "category-reassessment", str(doc["_id"]), category.id, category.revision,
            doc.get("current_version"), doc.get("metadata_revision") or 0,
        ))
        self._write_atomic(doc, fields, event, extra_filter={
            "category_id": doc["category_id"],
            "assessed_category_revision": doc.get("assessed_category_revision"),
            "current_version": doc.get("current_version"),
            "validation_status": doc.get("validation_status"),
            "statut": doc.get("statut"),
            **_revision_filter(int(doc.get("metadata_revision") or 0)),
        })

    @staticmethod
    def _review_stamp(doc, revision):
        return {
            "category_id": doc.get("category_id"),
            "category_revision": revision,
            "current_version": doc.get("current_version"),
            "metadata_revision": int(doc.get("metadata_revision") or 0),
        }

    def _load_for_verification(self, document_id, viewer_id, is_admin):
        doc = self._load_visible(document_id, viewer_id, is_admin)
        if doc.get("statut", STATUT_ACTIF) != STATUT_ACTIF:
            raise DocumentNotFoundError("Document introuvable.")
        return doc

    @staticmethod
    def _verification_filter(doc):
        return {
            "statut": STATUT_ACTIF,
            "current_version": doc.get("current_version"),
            **_revision_filter(int(doc.get("metadata_revision") or 0)),
        }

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
            {"statut_verification": STATUT_EN_COURS, "human_review": None,
             "date_modification": datetime.now(timezone.utc)},
            event,
            extra_filter=self._verification_filter(doc),
        )
        analysis = self._analyse_metadata(doc)
        return {"document_id": str(doc["_id"]), "statut_verification": STATUT_EN_COURS,
                "categorie": analysis["category_nom"] or "libre",
                "champs_obligatoires": analysis["champs_obligatoires"], "initie_par": initiated_by,
                "date_debut": datetime.now(timezone.utc).isoformat()}

    def verify_document_metadata(self, document_id, viewer_id=None, is_admin=False) -> VerificationResultResponse:
        doc = self._load_for_verification(document_id, viewer_id, is_admin)
        category_id = doc.get("category_id")
        with CategoryBarrier(self.db).decision(doc, [category_id]) as categories:
            category = Category.from_mongo(categories.get(str(category_id)))
            if category is not None and not category.actif:
                raise CategoryNotFoundError(f"Catégorie {category_id} introuvable.")
            return self._verify_document(doc, viewer_id, category)

    def _verify_document(self, doc, viewer_id, category):
        analysis = self._analyse_metadata(doc, category)
        sv = self._derive_statut_verification(analysis)
        stamp = self._review_stamp(doc, category.revision if category else 0) if sv == STATUT_COMPLET else None
        fields = {"statut_verification": sv, "human_review": stamp,
                  "date_modification": datetime.now(timezone.utc)}
        if sv != (doc.get("statut_verification") or STATUT_NON_VERIFI) or stamp != doc.get("human_review"):
            event = self.history_service.build_event(
                document_id=str(doc["_id"]),
                action=HistoryAction.VERIFICATION_COMPLETED,
                actor_id=viewer_id,
                document_version=doc.get("current_version"),
                previous_value=doc.get("statut_verification"),
                new_value=sv,
                provider="manual",
            )
            updated = self._write_atomic(
                doc, fields, event, extra_filter=self._verification_filter(doc),
            )
        else:
            # The stored verification status is already the desired value.
            updated = doc
        return self._verification_result(updated or doc, analysis, sv)

    def get_verification_status(self, document_id, viewer_id=None, is_admin=False) -> VerificationResultResponse:
        doc = self._load_for_verification(document_id, viewer_id, is_admin)
        return self._verification_result(doc, self._analyse_metadata(doc))

    def corriger_champ_obligatoire(self, document_id, field_name, value, corrected_by, viewer_id=None, is_admin=False, expected_metadata_revision=None) -> CorrectionResponse:
        """Corrige un champ ; valide AVANT toute écriture (aucune modif si invalide).

        ``expected_metadata_revision`` (optionnel) active le CAS
        optimiste : si les metadata ont changé depuis la lecture du
        client, refus 409 sans écriture (anti lost-update). La
        révision est toujours incrémentée lors d'un changement réel.
        """
        doc = self._load_for_verification(document_id, viewer_id or corrected_by, is_admin)
        with CategoryBarrier(self.db).decision(doc, [doc.get("category_id")]):
            return self._correct_field(doc, field_name, value, corrected_by, expected_metadata_revision)

    def _correct_field(self, doc, field_name, value, corrected_by, expected_metadata_revision):
        document_id = str(doc["_id"])
        if (doc.get("validation_status") or VALIDATION_PENDING) == VALIDATION_VALIDATED:
            raise DocumentValidationConflictError(
                "Document définitivement validé : correction impossible."
            )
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
                verification=self._verification_result(doc, self._analyse_metadata(doc)),
                metadata_revision=int(doc.get("metadata_revision") or 0))
        metadata[field_name] = validated
        # Décision humaine vs suggestion : si l'analyse courante avait
        # suggéré une autre valeur pour ce champ, la correction est
        # tracée comme correction de suggestion (pas comme acceptation).
        human_decision = None
        suggestion_id = None
        try:
            analysis_doc = AnalysisDAO(self.db).find(
                doc["_id"], int(doc.get("current_version", 1)),
            )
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
        current_revision = int(doc.get("metadata_revision") or 0)
        write_fields = {
            "metadata": metadata, **self.reassessment_fields({**doc, "metadata": metadata}),
            "updated_by": corrected_by, "date_modification": datetime.now(timezone.utc),
            "metadata_revision": current_revision + 1}
        # CAS toujours actif (révision du client si fournie, sinon celle
        # lue) + garde « validé » atomique : ni une correction/acceptation
        # concurrente ni une validation définitive ne peuvent être
        # écrasées/contournées entre la lecture et l'écriture.
        effective_revision = (
            int(expected_metadata_revision)
            if expected_metadata_revision is not None
            else current_revision
        )
        if effective_revision != current_revision:
            raise DocumentValidationConflictError(
                "Métadonnées modifiées entre-temps : rechargez le document."
            )
        extra_filter = {
            "validation_status": {"$ne": "validated"},
            **_revision_filter(effective_revision),
        }
        try:
            updated = self._write_atomic(doc, write_fields, event, extra_filter=extra_filter)
        except HistoryWriteError:
            fresh = self.document_dao.find_by_id(str(doc["_id"]))
            if fresh is not None and (
                fresh.get("validation_status") or ""
            ) == "validated":
                raise DocumentValidationConflictError(
                    "Document définitivement validé : correction impossible."
                )
            if fresh is not None and int(
                fresh.get("metadata_revision") or 0
            ) != effective_revision:
                raise DocumentValidationConflictError(
                    "Métadonnées modifiées entre-temps : rechargez le document."
                )
            raise
        updated = updated or {**doc, "metadata": metadata}
        return CorrectionResponse(success=True, changed=True, document_id=str(doc["_id"]), field=field_name,
            value=validated, previous_value=old_value, message=f"Champ '{field.libelle}' corrigé avec succès.",
            statut_verification=write_fields["statut_verification"],
            verification=self._verification_result(updated, self._analyse_metadata(updated)),
            metadata_revision=int(updated.get("metadata_revision") or current_revision + 1))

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

    # -- Historique de traçabilité (lecture seule, Member 2) ----------------

    @staticmethod
    def _history_event_response(
        row: dict[str, Any],
    ) -> HistoryEventResponse:
        """Événement → réponse API, re-sanitisé à la lecture.

        Les événements sont sanitisés à l'écriture ; ce second passage
        (idempotent) garantit qu'aucune valeur sensible ne pourrait
        fuiter même si une collection était polluée.
        """
        changes = row.get("changes")
        extras = row.get("extras")
        return HistoryEventResponse(
            event_id=str(row.get("event_id") or ""),
            document_id=str(row.get("document_id") or ""),
            document_version=row.get("document_version"),
            actor_id=row.get("actor_id"),
            action=str(row.get("action") or ""),
            field_name=row.get("field_name"),
            previous_value=sanitize_value(row.get("previous_value")),
            new_value=sanitize_value(row.get("new_value")),
            changes=(
                sanitize_value(changes) if isinstance(changes, dict)
                else None
            ),
            outcome=str(row.get("outcome") or "success"),
            provider=row.get("provider"),
            model_id=row.get("model_id"),
            analysis_outcome=row.get("analysis_outcome"),
            confidence=row.get("confidence"),
            suggestion_id=row.get("suggestion_id"),
            human_decision=row.get("human_decision"),
            extras=(
                sanitize_value(extras) if isinstance(extras, dict) else {}
            ),
            date_creation=(
                row.get("date_creation") or datetime.now(timezone.utc)
            ),
        )

    @staticmethod
    def _date_range(
        date_debut: Optional[date], date_fin: Optional[date]
    ) -> Optional[dict[str, Any]]:
        """Bornes de dates de création, ``date_fin`` inclusive (UTC)."""
        if not date_debut and not date_fin:
            return None
        rng: dict[str, Any] = {}
        if date_debut:
            rng["$gte"] = datetime(
                date_debut.year, date_debut.month, date_debut.day,
                tzinfo=timezone.utc,
            )
        if date_fin:
            rng["$lt"] = (
                datetime(
                    date_fin.year, date_fin.month, date_fin.day,
                    tzinfo=timezone.utc,
                )
                + timedelta(days=1)
            )
        return rng

    def list_history(
        self,
        document_id: str,
        page: int = 1,
        page_size: int = 20,
        action: Optional[str] = None,
        date_debut: Optional[date] = None,
        date_fin: Optional[date] = None,
        viewer_id: Optional[str] = None,
        is_admin: bool = False,
    ) -> PaginatedHistory:
        """Consultation paginée de la traçabilité (lecture seule).

        - ``document_history_events`` est la source unique : aucune
          double écriture, aucun événement ancien modifié.
        - 404 cross-user (jamais 403) via les règles de propriété.
        - Du plus récent au plus ancien, tri stable (_id en tie-break).
        """
        doc = self._load_visible(document_id, viewer_id, is_admin)
        if page < 1:
            page = 1
        if page_size < 1 or page_size > 100:
            page_size = 20

        query: dict[str, Any] = {"document_id": doc["_id"]}
        if action:
            valid_actions = {a.value for a in HistoryAction}
            if action not in valid_actions:
                raise DocumentValidationError(
                    "Action d'historique invalide."
                )
            query["action"] = action
        date_range = self._date_range(date_debut, date_fin)
        if date_range:
            query["date_creation"] = date_range

        collection = self.db[EVENTS_COLLECTION]
        total = collection.count_documents(query)
        rows = collection.find(
            query,
            sort=[("date_creation", DESCENDING), ("_id", DESCENDING)],
            skip=(page - 1) * page_size,
            limit=page_size,
        )
        items = [self._history_event_response(row) for row in rows]
        return PaginatedHistory(
            items=items, total=total, page=page, page_size=page_size
        )

    # -- Validation définitive (Member 2) -----------------------------------

    def _current_validation(self, doc: dict[str, Any]) -> str:
        """Statut de validation (les anciens documents valent pending)."""
        value = doc.get("validation_status")
        return value if value in VALIDATION_STATUTS else VALIDATION_PENDING

    def _validation_response(
        self, doc: dict[str, Any], changed: bool
    ) -> ValidationResponse:
        return ValidationResponse(
            document_id=str(doc["_id"]),
            validation_status=self._current_validation(doc),
            validated_by=doc.get("validated_by"),
            validated_at=doc.get("validated_at"),
            rejection_reason=doc.get("rejection_reason"),
            changed=changed,
        )

    def _require_validatable(
        self, doc: dict[str, Any], *, require_category: bool = False
    ) -> None:
        """Gardes communes (409/422) avant validation ou rejet.

        - document supprimé → 409 ;
        - vérification Member 1 non terminée → 409 ;
        - catégorie absente pour une validation définitive → 422 ;
        - champs obligatoires manquants / invalides (recontrôlés au
          moment de la validation, les metadata ont pu changer) → 422.
        """
        if doc.get("statut", STATUT_ACTIF) != STATUT_ACTIF:
            raise DocumentValidationConflictError(
                "Document supprimé : validation impossible."
            )
        statut_verification = (
            doc.get("statut_verification") or STATUT_NON_VERIFI
        )
        if statut_verification not in (STATUT_COMPLET, STATUT_CORRIGE):
            raise DocumentValidationConflictError(
                "Vérification non terminée : validation impossible."
            )
        if require_category and not doc.get("category_id"):
            raise DocumentValidationError(
                "Attribuez une catégorie au document avant de le valider."
            )
        analysis = self._analyse_metadata(doc)
        if analysis["champs_manquants"]:
            raise MandatoryFieldMissingError(analysis["champs_manquants"][0])
        if analysis["champs_invalides"]:
            raise DocumentFieldInvalidError(analysis["champs_invalides"][0])

    def _write_validation(
        self,
        doc: dict[str, Any],
        target: str,
        fields: dict[str, Any],
        event: HistoryEvent,
        *,
        extra_filter: dict[str, Any] | None = None,
    ) -> ValidationResponse:
        """Écrit l'état cible + son événement (CAS idempotent).

        Si l'état cible est déjà atteint (course avec une écriture
        concurrente), rien n'est écrit et aucun événement n'est produit :
        une double validation n'a jamais de doublon d'historique.
        """
        try:
            updated = self._write_atomic(
                doc,
                fields,
                event,
                extra_filter={
                    **self._verification_filter(doc),
                    "validation_status": doc.get("validation_status"),
                    **(extra_filter or {}),
                },
            )
        except HistoryWriteError:
            fresh = self.document_dao.find_by_id(str(doc["_id"]))
            if fresh is not None and (
                self._current_validation(fresh) == target
                and fresh.get("current_version") == doc.get("current_version")
                and int(fresh.get("metadata_revision") or 0) == int(doc.get("metadata_revision") or 0)
            ):
                return self._validation_response(fresh, changed=False)
            if fresh is not None and (
                fresh.get("current_version") != doc.get("current_version")
                or fresh.get("metadata_revision") != doc.get("metadata_revision")
                or fresh.get("validation_status") != doc.get("validation_status")
                or fresh.get("human_review") != doc.get("human_review")
            ):
                raise DocumentValidationConflictError(
                    "Le document ou sa vérification a changé : rechargez le document."
                )
            raise
        return self._validation_response(updated or doc, changed=True)

    @staticmethod
    def _validation_event(
        doc: dict[str, Any],
        action: HistoryAction,
        previous: str,
        new: str,
        actor_id: Optional[str],
        changes: dict[str, Any],
        extras: dict[str, Any],
        now: datetime,
    ) -> HistoryEvent:
        """Événement de cycle de vie de la validation.

        ``validated`` est l'action réservée Member 2 : construite
        directement (jamais via ``HistoryService.build_event``, qui la
        refuse) ; rejet et réouverture utilisent ``status_changed`` avec
        ``extras.domaine="validation"`` pour rester non ambiguës.
        """
        return HistoryEvent(
            event_id=str(uuid.uuid4()),
            document_id=str(doc["_id"]),
            action=action,
            actor_id=actor_id,
            document_version=doc.get("current_version"),
            previous_value=previous,
            new_value=new,
            changes=changes,
            provider="manual",
            extras=extras,
            date_creation=now,
        )

    def validate_document(
        self,
        document_id: str,
        validated_by: Optional[str] = None,
        viewer_id: Optional[str] = None,
        is_admin: bool = False,
    ) -> ValidationResponse:
        """Validation définitive (idempotence : jamais de doublon)."""
        doc = self._load_visible(document_id, viewer_id, is_admin)
        category_id = doc.get("category_id")
        with CategoryBarrier(self.db).decision(doc, [category_id]) as categories:
            category = categories.get(str(category_id))
            return self._validate_reviewed_document(doc, validated_by, category)

    def _validate_reviewed_document(self, doc, validated_by, category):
        previous = self._current_validation(doc)
        # Un document supprimé n'est jamais validable, même déjà validé
        # (le garde-fou prime sur l'idempotence).
        if doc.get("statut", STATUT_ACTIF) != STATUT_ACTIF:
            raise DocumentValidationConflictError(
                "Document supprimé : validation impossible."
            )
        category_revision = int((category or {}).get("revision") or 0)
        if previous == VALIDATION_VALIDATED and int(doc.get("approved_category_revision") or 0) == category_revision:
            return self._validation_response(doc, changed=False)
        self._require_validatable(doc, require_category=True)
        legacy_review = category_revision == 0 and "human_review" not in doc
        if not legacy_review and doc.get("human_review") != self._review_stamp(doc, category_revision):
            raise DocumentValidationConflictError(
                "La vérification humaine n’est plus à jour : vérifiez le document avant de le valider."
            )
        now = datetime.now(timezone.utc)
        fields: dict[str, Any] = {
            "validation_status": VALIDATION_VALIDATED,
            "validated_by": validated_by,
            "validated_at": now,
            "approved_category_revision": category_revision,
            "rejection_reason": None,
        }
        event = self._validation_event(
            doc,
            HistoryAction.VALIDATED,
            previous,
            VALIDATION_VALIDATED,
            validated_by,
            changes={
                "validation_status": {
                    "previous": previous,
                    "new": VALIDATION_VALIDATED,
                }
            },
            extras={"resultat": "validated"},
            now=now,
        )
        return self._write_validation(
            doc, VALIDATION_VALIDATED, fields, event,
            extra_filter={
                "statut": doc.get("statut"),
                "statut_verification": doc.get("statut_verification"),
                "category_id": doc["category_id"],
                "current_version": doc.get("current_version"),
                "human_review": doc.get("human_review"),
                **_revision_filter(int(doc.get("metadata_revision") or 0)),
            },
        )

    def reject_document(
        self,
        document_id: str,
        motif: Optional[str] = None,
        rejected_by: Optional[str] = None,
        viewer_id: Optional[str] = None,
        is_admin: bool = False,
    ) -> ValidationResponse:
        """Rejet avec motif obligatoire (422 si absent ou vide)."""
        doc = self._load_visible(document_id, viewer_id, is_admin)
        clean_motif = motif.strip()[:1000] if isinstance(motif, str) else ""
        if not clean_motif:
            raise DocumentValidationError("Le motif de rejet est requis.")
        # Même garde prioritaire que la validation : un document
        # supprimé n'est jamais rejetable, même déjà rejeté.
        if doc.get("statut", STATUT_ACTIF) != STATUT_ACTIF:
            raise DocumentValidationConflictError(
                "Document supprimé : validation impossible."
            )
        previous = self._current_validation(doc)
        if previous == VALIDATION_REJECTED:
            return self._validation_response(doc, changed=False)
        self._require_validatable(doc)
        now = datetime.now(timezone.utc)
        fields: dict[str, Any] = {
            "validation_status": VALIDATION_REJECTED,
            "validated_by": rejected_by,
            "validated_at": now,
            "rejection_reason": clean_motif,
        }
        event = self._validation_event(
            doc,
            HistoryAction.STATUS_CHANGED,
            previous,
            VALIDATION_REJECTED,
            rejected_by,
            changes={
                "validation_status": {
                    "previous": previous,
                    "new": VALIDATION_REJECTED,
                },
                "rejection_reason": {
                    "previous": doc.get("rejection_reason"),
                    "new": clean_motif,
                },
            },
            extras={
                "domaine": "validation",
                "resultat": "rejected",
                "motif": clean_motif,
            },
            now=now,
        )
        return self._write_validation(
            doc, VALIDATION_REJECTED, fields, event
        )

    def reopen_document(
        self,
        document_id: str,
        reopened_by: Optional[str] = None,
        viewer_id: Optional[str] = None,
        is_admin: bool = False,
    ) -> ValidationResponse:
        """Rouvre une validation (rejected/validated → pending)."""
        doc = self._load_visible(document_id, viewer_id, is_admin)
        if doc.get("statut", STATUT_ACTIF) != STATUT_ACTIF:
            raise DocumentValidationConflictError(
                "Document supprimé : validation impossible."
            )
        previous = self._current_validation(doc)
        if previous == VALIDATION_PENDING:
            return self._validation_response(doc, changed=False)
        now = datetime.now(timezone.utc)
        fields: dict[str, Any] = {
            "validation_status": VALIDATION_PENDING,
            "validated_by": None,
            "validated_at": None,
            "approved_category_revision": None,
            "rejection_reason": None,
        }
        event = self._validation_event(
            doc,
            HistoryAction.STATUS_CHANGED,
            previous,
            VALIDATION_PENDING,
            reopened_by,
            changes={
                "validation_status": {
                    "previous": previous,
                    "new": VALIDATION_PENDING,
                },
                "rejection_reason": {
                    "previous": doc.get("rejection_reason"),
                    "new": None,
                },
            },
            extras={
                "domaine": "validation",
                "resultat": "reopened",
            },
            now=now,
        )
        return self._write_validation(
            doc, VALIDATION_PENDING, fields, event
        )


def _abort_quietly(grid_in: Any) -> None:
    """Annule un fichier GridFS partiel (best-effort)."""
    if grid_in is None:
        return
    try:
        grid_in.abort()
    except Exception:
        pass
