"""DAO pour la collection ``document_analyses`` (Sprint 4).

Mêmes patterns que les autres DAO : PyMongo synchrone, conversion
ObjectId tolérante, écritures limitées à ``$set``.
"""

from typing import Any, Optional

from bson import ObjectId
from bson.errors import InvalidId
from pymongo.database import Database

from app.modules.analysis.model import ANALYSES_COLLECTION


def _to_object_id(value: Any) -> Optional[ObjectId]:
    """Convertit une valeur en ObjectId ; None si invalide/absent."""
    if value is None:
        return None
    if isinstance(value, ObjectId):
        return value
    try:
        return ObjectId(str(value))
    except (InvalidId, TypeError):
        return None


class AnalysisDAO:
    """Accès aux données des analyses de documents."""

    def __init__(self, db: Database):
        self._db = db

    @property
    def collection(self):
        return self._db[ANALYSES_COLLECTION]

    def find(
        self, document_id: Any, version: int
    ) -> Optional[dict[str, Any]]:
        """Analyse d'une version précise (None si absente)."""
        oid = _to_object_id(document_id)
        if oid is None:
            return None
        return self.collection.find_one(
            {"document_id": oid, "version": int(version)}
        )

    def upsert(
        self, document_id: Any, version: int, fields: dict[str, Any]
    ) -> Optional[dict[str, Any]]:
        """Insère ou met à jour l'analyse d'une version.

        Le filtre ``document_id`` + ``version`` correspond à l'index
        unique : la relance met à jour l'enregistrement existant au lieu
        de créer un doublon.
        """
        oid = _to_object_id(document_id)
        if oid is None:
            return None
        self.collection.update_one(
            {"document_id": oid, "version": int(version)},
            {"$set": fields},
            upsert=True,
        )
        return self.collection.find_one(
            {"document_id": oid, "version": int(version)}
        )

    def claim_run(
        self, document_id: Any, version: int, run_id: str
    ) -> bool:
        """Réserve atomiquement un run d'analyse pour une décision humaine.

        Compare-and-swap sur ``(document_id, version, analysis_run_id)``
        avec garde ``_suggestion_claimed_run != run_id`` : un seul
        décideur gagne, un rejeu ou un run supersédé ne matche rien.
        """
        from datetime import datetime, timezone

        oid = _to_object_id(document_id)
        if oid is None:
            return False
        result = self.collection.update_one(
            {
                "document_id": oid,
                "version": int(version),
                "analysis_run_id": run_id,
                "_suggestion_claimed_run": {"$ne": run_id},
            },
            {
                "$set": {
                    "_suggestion_claimed_run": run_id,
                    "_suggestion_claimed_at": datetime.now(timezone.utc),
                }
            },
        )
        return getattr(result, "matched_count", 1) > 0

    def release_claim(self, document_id: Any, version: int, run_id: str) -> bool:
        """Libère la réservation d'un run (rollback si application échouée).

        Utilisé quand l'application échoue car une analyse plus récente
        a supersédé le run : on nettoie le drapeau pour ne pas bloquer
        de futures décisions légitimes sur le bon run.
        """
        oid = _to_object_id(document_id)
        if oid is None:
            return False
        result = self.collection.update_one(
            {
                "document_id": oid,
                "version": int(version),
                "analysis_run_id": run_id,
                "_suggestion_claimed_run": run_id,
            },
            {
                "$unset": {
                    "_suggestion_claimed_run": "",
                    "_suggestion_claimed_at": "",
                }
            },
        )
        return getattr(result, "matched_count", 1) > 0

    def count(
        self, document_id: Any = None, version: Optional[int] = None
    ) -> int:
        """Nombre d'analyses (filtrable) — sert aux contrôles d'unicité."""
        query: dict[str, Any] = {}
        oid = _to_object_id(document_id)
        if document_id is not None:
            if oid is None:
                return 0
            query["document_id"] = oid
        if version is not None:
            query["version"] = int(version)
        return self.collection.count_documents(query)
