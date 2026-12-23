"""DAO pour les collections ``documents`` et ``document_versions``.

MongoDB / PyMongo synchrone, mêmes patterns que ``categories/dao.py``.
"""

import re
from typing import Any, Optional

from bson import ObjectId
from bson.errors import InvalidId
from pymongo import DESCENDING
from pymongo.database import Database

from app.modules.documents.model import STATUT_ACTIF, STATUT_SUPPRIME


DOCUMENTS_COLLECTION = "documents"
VERSIONS_COLLECTION = "document_versions"


def _to_object_id(value: Any) -> Optional[ObjectId]:
    """Convertit une valeur en ObjectId ; None si invalide/absent."""
    if value is None:
        return None
    try:
        return ObjectId(str(value))
    except (InvalidId, TypeError):
        return None


class DocumentDAO:
    """Accès aux données des documents."""

    def __init__(self, db: Database):
        self._db = db

    @property
    def collection(self):
        return self._db[DOCUMENTS_COLLECTION]

    def create(self, doc: dict[str, Any]) -> dict[str, Any]:
        """Insère un document (peut lever DuplicateKeyError)."""
        result = self.collection.insert_one(doc)
        if "_id" not in doc and result is not None:
            doc["_id"] = getattr(result, "inserted_id", None)
        return doc

    def find_by_id(self, document_id: Any) -> Optional[dict[str, Any]]:
        oid = _to_object_id(document_id)
        if oid is None:
            return None
        return self.collection.find_one({"_id": oid})

    def _build_filter(
        self,
        owner_id: Optional[str] = None,
        category_id: Optional[str] = None,
        include_deleted: bool = False,
        search: Optional[str] = None,
        search_version_ids: Optional[list] = None,
    ) -> dict[str, Any]:
        query: dict[str, Any] = {}
        if not include_deleted:
            query["statut"] = STATUT_ACTIF
        if owner_id:
            query["owner_id"] = owner_id
        if category_id:
            query["category_id"] = category_id
        if search:
            pattern = {"$regex": re.escape(search), "$options": "i"}
            clauses: list[dict[str, Any]] = [{"titre": pattern}]
            if search_version_ids is not None:
                clauses.append({"_id": {"$in": search_version_ids}})
            query["$or"] = clauses
        return query

    def list(
        self,
        skip: int = 0,
        limit: int = 20,
        owner_id: Optional[str] = None,
        category_id: Optional[str] = None,
        include_deleted: bool = False,
        search: Optional[str] = None,
        search_version_ids: Optional[list] = None,
    ) -> list[dict[str, Any]]:
        """Liste paginée, tri stable (date_creation décroissante, _id)."""
        return list(
            self.collection.find(
                self._build_filter(
                    owner_id,
                    category_id,
                    include_deleted,
                    search,
                    search_version_ids,
                ),
                skip=skip,
                limit=limit,
                sort=[
                    ("date_creation", DESCENDING),
                    ("_id", DESCENDING),
                ],
            )
        )

    def count(
        self,
        owner_id: Optional[str] = None,
        category_id: Optional[str] = None,
        include_deleted: bool = False,
        search: Optional[str] = None,
        search_version_ids: Optional[list] = None,
    ) -> int:
        return self.collection.count_documents(
            self._build_filter(
                owner_id,
                category_id,
                include_deleted,
                search,
                search_version_ids,
            )
        )

    def update(
        self, document_id: Any, fields: dict[str, Any]
    ) -> Optional[dict[str, Any]]:
        oid = _to_object_id(document_id)
        if oid is None:
            return None
        self.collection.update_one({"_id": oid}, {"$set": fields})
        return self.collection.find_one({"_id": oid})

    def update_if_no_pending(
        self, document_id: Any, fields: dict[str, Any]
    ) -> Optional[dict[str, Any]]:
        """Écriture atomique conditionnée à l'absence de pending history.

        Compare-and-swap : le filtre exige qu'aucun
        ``_pending_history_event`` n'existe ; un écrivain concurrent
        perd la course (retour ``None``, rien n'est écrit) au lieu
        d'écraser l'événement en attente d'un autre écrivain.
        """
        oid = _to_object_id(document_id)
        if oid is None:
            return None
        result = self.collection.update_one(
            {"_id": oid, "_pending_history_event": {"$exists": False}},
            {"$set": fields},
        )
        if getattr(result, "matched_count", 1) == 0:
            return None
        return self.collection.find_one({"_id": oid})

    def update_if_run(
        self, document_id: Any, fields: dict[str, Any], run_id: str
    ) -> Optional[dict[str, Any]]:
        """Écriture conditionnée au run d'analyse courant du document.

        Le filtre exige ``last_analysis_run_id == run_id`` : si une
        analyse plus récente a été persistée entre la lecture de la
        suggestion et la décision, rien n'est écrit (retour ``None``).
        """
        oid = _to_object_id(document_id)
        if oid is None:
            return None
        result = self.collection.update_one(
            {"_id": oid, "last_analysis_run_id": run_id},
            {"$set": fields},
        )
        if getattr(result, "matched_count", 1) == 0:
            return None
        return self.collection.find_one({"_id": oid})

    def soft_delete(
        self,
        document_id: Any,
        deleted_at: Any,
        deleted_by: Optional[str],
        date_modification: Any,
        pending_history_event: Optional[dict[str, Any]] = None,
    ) -> Optional[dict[str, Any]]:
        """Suppression logique : statut=supprime, le document reste en base.

        ``pending_history_event`` (optionnel) est écrit dans le même
        ``$set`` atomique que la suppression elle-même.
        """
        oid = _to_object_id(document_id)
        if oid is None:
            return None
        set_fields: dict[str, Any] = {
            "statut": STATUT_SUPPRIME,
            "deleted_at": deleted_at,
            "deleted_by": deleted_by,
            "date_modification": date_modification,
        }
        if pending_history_event is not None:
            set_fields["_pending_history_event"] = pending_history_event
        self.collection.update_one({"_id": oid}, {"$set": set_fields})
        return self.collection.find_one({"_id": oid})

    def delete(self, document_id: Any) -> None:
        """Suppression physique (compensation d'erreur uniquement)."""
        oid = _to_object_id(document_id)
        if oid is None:
            return
        self.collection.delete_one({"_id": oid})


class DocumentVersionDAO:
    """Accès aux données des versions de documents."""

    def __init__(self, db: Database):
        self._db = db

    @property
    def collection(self):
        return self._db[VERSIONS_COLLECTION]

    def create(self, doc: dict[str, Any]) -> dict[str, Any]:
        """Insère une version (index unique document_id + version)."""
        result = self.collection.insert_one(doc)
        if "_id" not in doc and result is not None:
            doc["_id"] = getattr(result, "inserted_id", None)
        return doc

    def find(
        self, document_id: Any, version: int
    ) -> Optional[dict[str, Any]]:
        oid = _to_object_id(document_id)
        if oid is None:
            return None
        return self.collection.find_one(
            {"document_id": oid, "version": int(version)}
        )

    def find_many(
        self, pairs: list[tuple[Any, int]]
    ) -> list[dict[str, Any]]:
        """Versions courantes de plusieurs documents en une requête.

        ``pairs`` : liste de couples ``(document_id, version)``.
        """
        clauses = []
        for document_id, version in pairs:
            oid = _to_object_id(document_id)
            if oid is None:
                continue
            clauses.append(
                {"document_id": oid, "version": int(version)}
            )
        if not clauses:
            return []
        if len(clauses) == 1:
            document = self.collection.find_one(clauses[0])
            return [document] if document else []
        return list(self.collection.find({"$or": clauses}))

    def list_by_document(
        self, document_id: Any, limit: int = 100
    ) -> list[dict[str, Any]]:
        """Historique : de la version la plus récente à la plus ancienne."""
        oid = _to_object_id(document_id)
        if oid is None:
            return []
        return list(
            self.collection.find(
                {"document_id": oid},
                sort=[("version", DESCENDING)],
                limit=limit,
            )
        )

    def document_ids_matching_filename(
        self, pattern: dict[str, Any]
    ) -> list:
        """Ids des documents dont une version correspond au nom de fichier."""
        return self.collection.distinct("document_id", {"filename": pattern})

    def delete(self, version_id: Any) -> None:
        """Suppression physique (compensation d'erreur uniquement)."""
        oid = _to_object_id(version_id)
        if oid is None:
            return
        self.collection.delete_one({"_id": oid})
