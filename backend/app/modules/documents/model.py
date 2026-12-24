"""Modèles du domaine Document et Version (collections MongoDB)."""

import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Optional


# Statuts possibles d'un document (suppression logique).
STATUT_ACTIF = "actif"
STATUT_SUPPRIME = "supprime"

# Règles de fichiers (Sprint 3).
MAX_FILE_SIZE = 20 * 1024 * 1024  # 20 Mo
ALLOWED_EXTENSIONS = frozenset(
    {"pdf", "png", "jpg", "jpeg", "txt", "docx", "xlsx", "pptx"}
)

# Types MIME acceptés par extension (vérification côté serveur).
ALLOWED_CONTENT_TYPES: dict[str, frozenset[str]] = {
    "pdf": frozenset({"application/pdf"}),
    "png": frozenset({"image/png"}),
    "jpg": frozenset({"image/jpeg"}),
    "jpeg": frozenset({"image/jpeg"}),
    "txt": frozenset({"text/plain", "text/plain; charset=utf-8"}),
    "docx": frozenset(
        {
            "application/vnd.openxmlformats-officedocument"
            ".wordprocessingml.document",
        }
    ),
    "xlsx": frozenset(
        {
            "application/vnd.openxmlformats-officedocument"
            ".spreadsheetml.sheet",
        }
    ),
    "pptx": frozenset(
        {
            "application/vnd.openxmlformats-officedocument"
            ".presentationml.presentation",
        }
    ),
}

# Content-Type neutre : l'extension fait foi mais n'est pas contredite.
GENERIC_CONTENT_TYPES = frozenset({"application/octet-stream", ""})

MAX_FILENAME_LENGTH = 200

# Noms réservés Windows (noms dangereux).
_WINDOWS_RESERVED_NAMES = frozenset(
    {"con", "prn", "aux", "nul"}
    | {f"com{i}" for i in range(1, 10)}
    | {f"lpt{i}" for i in range(1, 10)}
)


def get_extension(filename: str) -> str:
    """Retourne l'extension en minuscules sans le point ('' si absente)."""
    if "." not in filename:
        return ""
    return filename.rsplit(".", 1)[-1].lower()


def clean_filename(raw: Optional[str]) -> str:
    """Nettoie un nom de fichier envoyé par le client.

    - Refuse les chemins (``/``, ``\\``, ``..``) et les noms dangereux.
    - Supprime les caractères de contrôle.
    - Tronque à ``MAX_FILENAME_LENGTH`` en conservant l'extension.

    Lève ``ValueError`` si le nom est vide ou dangereux.
    """
    if not raw or not str(raw).strip():
        raise ValueError("Le nom de fichier est requis.")

    name = str(raw)
    # Aucun chemin accepté : le client doit envoyer un simple nom.
    if "/" in name or "\\" in name or name.strip() in {".", ".."}:
        raise ValueError(
            "Les chemins dans le nom de fichier sont interdits."
        )

    # Caractères de contrôle interdits (dont les NUL).
    name = "".join(ch for ch in name if ord(ch) >= 32)
    name = name.strip()
    if not name or name.startswith("."):
        raise ValueError("Nom de fichier invalide.")

    stem, dot, ext = name.rpartition(".")
    if not dot:
        stem, ext = name, ""
    if stem.lower() in _WINDOWS_RESERVED_NAMES:
        raise ValueError("Nom de fichier réservé.")

    if len(name) > MAX_FILENAME_LENGTH:
        if ext:
            keep = MAX_FILENAME_LENGTH - len(ext) - 1
            stem = stem[: max(1, keep)]
            name = f"{stem}.{ext}"
        else:
            name = name[:MAX_FILENAME_LENGTH]
    return name


def title_from_filename(filename: str) -> str:
    """Titre par défaut : nom du fichier sans extension."""
    stem = filename.rsplit(".", 1)[0] if "." in filename else filename
    stem = stem.strip()
    return stem or filename


# Statuts de vérification documentaire (indépendants du cycle de vie).
STATUT_NON_VERIFI = "non_verifie"
STATUT_EN_COURS = "en_cours"
STATUT_INCOMPLET = "incomplet"
STATUT_COMPLET = "complet"
STATUT_CORRIGE = "corrige"

# Validation définitive (Member 2) : distincte de `statut` (cycle de vie
# actif/supprime) et de `statut_verification` (complétude Member 1).
# Les documents antérieurs sans champ valent "pending" (rétrocompatible).
VALIDATION_PENDING = "pending"
VALIDATION_VALIDATED = "validated"
VALIDATION_REJECTED = "rejected"
VALIDATION_STATUTS = frozenset(
    {VALIDATION_PENDING, VALIDATION_VALIDATED, VALIDATION_REJECTED}
)


@dataclass
class Document:
    """Document persisté (collection ``documents``)."""

    id: str
    titre: str
    description: Optional[str]
    category_id: Optional[str]
    owner_id: Optional[str]
    metadata: dict[str, Any]
    statut: str
    current_version: int
    date_creation: datetime
    date_modification: datetime
    statut_verification: Optional[str] = None
    validation_status: Optional[str] = None
    validated_by: Optional[str] = None
    validated_at: Optional[datetime] = None
    rejection_reason: Optional[str] = None
    created_by: Optional[str] = None
    updated_by: Optional[str] = None
    deleted_at: Optional[datetime] = None
    deleted_by: Optional[str] = None
    # Révision optimiste des metadata (CAS anti lost-update) ; les
    # documents antérieurs sans champ valent 0.
    metadata_revision: int = 0

    @classmethod
    def from_mongo(cls, doc: Optional[dict[str, Any]]) -> Optional["Document"]:
        """Construit un Document depuis un document MongoDB."""
        if not doc:
            return None
        return cls(
            id=str(doc["_id"]),
            titre=doc.get("titre", ""),
            description=doc.get("description"),
            category_id=doc.get("category_id"),
            owner_id=doc.get("owner_id"),
            metadata=dict(doc.get("metadata") or {}),
            statut=doc.get("statut", STATUT_ACTIF),
            statut_verification=doc.get("statut_verification"),
            validation_status=doc.get("validation_status"),
            validated_by=doc.get("validated_by"),
            validated_at=doc.get("validated_at"),
            rejection_reason=doc.get("rejection_reason"),
            current_version=int(doc.get("current_version", 1)),
            date_creation=doc.get("date_creation"),
            date_modification=doc.get("date_modification"),
            created_by=doc.get("created_by"),
            updated_by=doc.get("updated_by"),
            deleted_at=doc.get("deleted_at"),
            deleted_by=doc.get("deleted_by"),
            metadata_revision=int(doc.get("metadata_revision") or 0),
        )


@dataclass
class DocumentVersion:
    """Version de document (collection ``document_versions``)."""

    id: str
    document_id: str
    version: int
    file_id: str
    filename: str
    content_type: str
    size: int
    sha256: str
    commentaire: Optional[str]
    uploaded_by: Optional[str]
    date_creation: datetime
    # Champs techniques internes (jamais exposés tels quels).
    extra: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_mongo(
        cls, doc: Optional[dict[str, Any]]
    ) -> Optional["DocumentVersion"]:
        """Construit une Version depuis un document MongoDB."""
        if not doc:
            return None
        return cls(
            id=str(doc["_id"]),
            document_id=str(doc.get("document_id", "")),
            version=int(doc.get("version", 0)),
            file_id=str(doc.get("file_id", "")),
            filename=doc.get("filename", ""),
            content_type=doc.get("content_type", "application/octet-stream"),
            size=int(doc.get("size", 0)),
            sha256=doc.get("sha256", ""),
            commentaire=doc.get("commentaire"),
            uploaded_by=doc.get("uploaded_by"),
            date_creation=doc.get("date_creation"),
        )
