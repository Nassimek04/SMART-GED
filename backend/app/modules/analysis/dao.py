"""DAO pour la collection ``document_analyses`` (Sprint 4).

Mêmes patterns que les autres DAO : PyMongo synchrone, conversion
ObjectId tolérante, écritures limitées à ``$set``.
"""

import uuid
from typing import Any, Optional

from bson import ObjectId
from bson.errors import InvalidId
from pymongo.database import Database

from app.modules.analysis.model import ANALYSES_COLLECTION
from app.modules.analysis.processing import RESULTS_COLLECTION

# Une réservation de run plus ancienne que ce délai est considérée
# abandonnée (process interrompu entre claim et écriture) : un nouveau
# décideur peut la reprendre atomiquement au lieu de rester bloqué.
CLAIM_TTL_SECONDS = 120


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
        collection, filt = self._location(oid, int(version))
        return collection.find_one(filt) if filt is not None else None

    def _location(self, oid, version):
        doc = self._db["documents"].find_one(
            {"_id": oid}, {"processing": 1, f"processing_results.{version}": 1},
        )
        if isinstance(doc, dict):
            processing = doc.get("processing") or {}
            if processing.get("version") == version:
                result_id = processing.get("result_id")
                return self._db[RESULTS_COLLECTION], {"_id": result_id} if result_id else None
            result_id = (doc.get("processing_results") or {}).get(str(version))
            if result_id:
                return self._db[RESULTS_COLLECTION], {"_id": result_id}
        return self.collection, {"document_id": oid, "version": version}

    def find_statuses(self, versions: list[tuple[ObjectId, int]]) -> dict[tuple[str, int], str]:
        if not versions:
            return {}
        rows = self.collection.find(
            {"$or": [
                {"document_id": document_id, "version": version}
                for document_id, version in versions
            ]},
            {"document_id": 1, "version": 1, "statut": 1},
        )
        return {
            (str(row["document_id"]), row["version"]): row["statut"]
            for row in rows if "statut" in row
        }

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
        self, document_id: Any, version: int, run_id: str, actor_id: str = None
    ) -> Optional[str]:
        """Réserve atomiquement un run d'analyse pour une décision humaine.

        Compare-and-swap sur ``(document_id, version, analysis_run_id)`` :
        un seul décideur gagne. Retourne un token de frappe (fencing token)
        unique pour valider les opérations suivantes ; ``None`` si le claim
        a échoué (run déjà claimé par un autre acteur ou analysis
        supersédée).

        Une réservation abandonnée (plus ancienne que ``CLAIM_TTL_SECONDS``,
        ex. process interrompu après le claim) peut être reprise atomiquement —
        la reprise ne crée ni écriture ni événement en double côté service.
        Le token garantit qu'un acteur remplacé ne peut pas écrire après
        avoir perdu le claim (fencing).
        """
        from datetime import datetime, timedelta, timezone

        oid = _to_object_id(document_id)
        if oid is None:
            return None
        now = datetime.now(timezone.utc)
        cutoff = now - timedelta(seconds=CLAIM_TTL_SECONDS)
        claim_token = str(uuid.uuid4())
        collection, location = self._location(oid, int(version))
        if location is None:
            return None
        result = collection.update_one(
            {
                **location,
                "analysis_run_id": run_id,
                "$or": [
                    {"_suggestion_claimed_run": {"$ne": run_id}},
                    {"_suggestion_claimed_at": {"$lt": cutoff}},
                ],
            },
            {
                "$set": {
                    "_suggestion_claimed_run": run_id,
                    "_suggestion_claimed_at": datetime.now(timezone.utc),
                    "_suggestion_claim_token": claim_token,
                }
            },
        )
        if getattr(result, "matched_count", 1) > 0:
            return claim_token
        return None

    def verify_claim_token(
        self, document_id: Any, version: int, run_id: str, token: str
    ) -> bool:
        """Vérifie que le token de frappe est encore valide pour ce run.

        Appelé juste avant l'écriture pour éliminer la fenêtre de course
        entre le claim et l'écriture : si un autre acteur a pris le claim
        (nouveau token), ce acteur est détecté et rejeté.
        """
        oid = _to_object_id(document_id)
        if oid is None:
            return False
        collection, location = self._location(oid, int(version))
        if location is None:
            return False
        doc = collection.find_one(
            {
                **location,
                "analysis_run_id": run_id,
                "_suggestion_claim_token": token,
            }
        )
        return doc is not None

    def release_claim(
        self,
        document_id: Any,
        version: int,
        run_id: str,
        claim_token: Optional[str] = None,
    ) -> bool:
        """Libère la réservation d'un run (rollback si application échouée).

        Utilisé quand l'application échoue car une analyse plus récente
        a supersédé le run : on nettoie le drapeau pour ne pas bloquer
        de futures décisions légitimes sur le bon run.
        Avec ``claim_token``, seul le détenteur actuel libère : un
        ancien détenteur remplacé (takeover TTL) ne peut pas effacer
        le claim de son successeur.
        """
        oid = _to_object_id(document_id)
        if oid is None:
            return False
        collection, location = self._location(oid, int(version))
        if location is None:
            return False
        filt: dict[str, Any] = {
            **location,
            "analysis_run_id": run_id,
            "_suggestion_claimed_run": run_id,
        }
        if claim_token is not None:
            filt["_suggestion_claim_token"] = claim_token
        result = collection.update_one(
            filt,
            {
                "$unset": {
                    "_suggestion_claimed_run": "",
                    "_suggestion_claimed_at": "",
                    "_suggestion_claim_token": "",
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
