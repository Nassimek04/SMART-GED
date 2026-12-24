"""Traçabilité globale des documents (HistoriqueModification UML).

Service centralisé et append-only : ``document_history_events`` est la
source unique de la chronologie. Les collections existantes
(``document_versions``, ``document_verification_tracks``,
``document_analyses``) restent les magasins de détail, reliés par
``(document_id, document_version)`` et par ``event_id`` partagé.

Consistance (MongoDB standalone, sans transactions multi-documents) :
- opérations mono-document : l'écriture métier et l'« intention »
  d'événement sont atomiques (champ ``_pending_history_event`` dans le
  même ``update_one``), puis l'événement est « drainé » vers la
  collection ; un crash laisse un pending récupérable, jamais perdu,
  et l'issue métier d'origine est préservée telle quelle ;
- opérations multi-écritures : événement inséré après succès, avec
  ``event_id`` idempotent (index unique) et réessais bornés, sinon
  repli dans ``document_history_pending`` (outbox) ; si même l'outbox
  échoue, ``HistoryWriteError`` est levée — jamais de perte silencieuse ;
- un pending existant n'est jamais écrasé : l'opération suivante le
  draine d'abord (compare-and-swap sur ``event_id`` au nettoyage) ou
  échoue sans appliquer son écriture métier.
"""

import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional

from bson import ObjectId
from bson.errors import InvalidId
from pymongo.database import Database
from pymongo.errors import DuplicateKeyError

logger = logging.getLogger(__name__)

EVENTS_COLLECTION = "document_history_events"
PENDING_COLLECTION = "document_history_pending"
TRACKS_COLLECTION = "document_verification_tracks"
DOCUMENTS_COLLECTION = "documents"

MAX_VALUE_CHARS = 200
MAX_COLLECTION_ITEMS = 50
SENSITIVE_KEYS = frozenset({
    "password", "mot_de_passe", "token", "jwt", "secret",
    "api_key", "apikey", "authorization", "groq_api_key",
})


class HistoryWriteError(RuntimeError):
    """L'écriture de traçabilité a échoué et n'a pu être mise en attente."""


class HistoryAction(str, Enum):
    """Actions tracées (``validated`` réservé à Member 2, jamais émis ici)."""

    IMPORTED = "imported"
    METADATA_UPDATED = "metadata_updated"
    CATEGORY_CHANGED = "category_changed"
    VERSION_ADDED = "version_added"
    VERSION_RESTORED = "version_restored"
    ANALYSIS_COMPLETED = "analysis_completed"
    ANALYSIS_FAILED = "analysis_failed"
    VERIFICATION_STARTED = "verification_started"
    VERIFICATION_COMPLETED = "verification_completed"
    FIELD_CORRECTED = "field_corrected"
    STATUS_CHANGED = "status_changed"
    DELETED = "deleted"
    SUGGESTION_APPLIED = "suggestion_applied"
    SUGGESTION_REJECTED = "suggestion_rejected"
    VALIDATED = "validated"  # réservé Member 2 — émission interdite ici


def sanitize_value(value: Any) -> Any:
    """Tronque/redacte les valeurs avant persistance (jamais de secret)."""
    if isinstance(value, str):
        return value[:MAX_VALUE_CHARS]
    if isinstance(value, bytes):
        return f"<binary omitted: {len(value)} bytes>"
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, dict):
        out = {}
        for key, item in list(value.items())[:MAX_COLLECTION_ITEMS]:
            if str(key).lower() in SENSITIVE_KEYS:
                continue
            out[str(key)] = sanitize_value(item)
        return out
    if isinstance(value, (list, tuple)):
        return [sanitize_value(v) for v in list(value)[:MAX_COLLECTION_ITEMS]]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)[:MAX_VALUE_CHARS]


def _to_object_id(value: Any) -> Optional[ObjectId]:
    if value is None or isinstance(value, ObjectId):
        return value
    try:
        return ObjectId(str(value))
    except (InvalidId, TypeError):
        return None


@dataclass
class HistoryEvent:
    """Événement de traçabilité (HistoriqueModification)."""

    event_id: str
    document_id: str
    action: HistoryAction
    actor_id: Optional[str] = None
    document_version: Optional[int] = None
    field_name: Optional[str] = None
    previous_value: Any = None
    new_value: Any = None
    changes: Optional[dict[str, Any]] = None
    outcome: str = "success"  # success | failed
    provider: Optional[str] = None       # groq | deterministic | manual | system
    model_id: Optional[str] = None
    analysis_outcome: Optional[str] = None  # success | failed | fallback
    confidence: Optional[float] = None
    suggestion_id: Optional[str] = None
    human_decision: Optional[str] = None  # accepted | corrected | rejected
    extras: dict[str, Any] = field(default_factory=dict)
    date_creation: datetime = field(
        default_factory=lambda: datetime.now(timezone.utc)
    )

    def to_mongo(self, *, object_id: bool = True) -> dict[str, Any]:
        doc_id: Any = self.document_id
        if object_id:
            oid = _to_object_id(doc_id)
            doc_id = oid if oid is not None else doc_id
        return {
            "event_id": self.event_id,
            "document_id": doc_id,
            "document_version": self.document_version,
            "actor_id": self.actor_id,
            "action": self.action.value,
            "field_name": self.field_name,
            "previous_value": sanitize_value(self.previous_value),
            "new_value": sanitize_value(self.new_value),
            "changes": sanitize_value(self.changes),
            "outcome": self.outcome,
            "provider": self.provider,
            "model_id": self.model_id,
            "analysis_outcome": self.analysis_outcome,
            "confidence": self.confidence,
            "suggestion_id": self.suggestion_id,
            "human_decision": self.human_decision,
            "extras": sanitize_value(self.extras),
            "date_creation": self.date_creation,
        }

    @classmethod
    def from_mongo(cls, doc: dict[str, Any]) -> "HistoryEvent":
        return cls(
            event_id=str(doc.get("event_id", "")),
            document_id=str(doc.get("document_id", "")),
            action=HistoryAction(doc.get("action", "metadata_updated")),
            actor_id=doc.get("actor_id"),
            document_version=doc.get("document_version"),
            field_name=doc.get("field_name"),
            previous_value=doc.get("previous_value"),
            new_value=doc.get("new_value"),
            changes=doc.get("changes"),
            outcome=doc.get("outcome", "success"),
            provider=doc.get("provider"),
            model_id=doc.get("model_id"),
            analysis_outcome=doc.get("analysis_outcome"),
            confidence=doc.get("confidence"),
            suggestion_id=doc.get("suggestion_id"),
            human_decision=doc.get("human_decision"),
            extras=dict(doc.get("extras") or {}),
            date_creation=doc.get("date_creation") or datetime.now(timezone.utc),
        )


class HistoryDAO:
    """Accès append-only à ``document_history_events`` (+ outbox).

    Aucune méthode de mise à jour/suppression d'événements matérialisés ;
    seul l'outbox (événements non encore matérialisés) est purgé après
    transfert réussi.
    """

    def __init__(self, db: Database):
        self._db = db

    @property
    def collection(self):
        return self._db[EVENTS_COLLECTION]

    @property
    def pending_collection(self):
        return self._db[PENDING_COLLECTION]

    def insert_event(self, doc: dict[str, Any]) -> None:
        self.collection.insert_one(doc)

    def find_event(self, event_id: str) -> Optional[dict[str, Any]]:
        return self.collection.find_one({"event_id": event_id})

    def list_by_document(
        self, document_id: Any, limit: int = 100
    ) -> list[dict[str, Any]]:
        """Événements chronologiques (les anciens historiques restent
        lisibles dans leurs collections d'origine, hors de cette liste)."""
        oid = _to_object_id(document_id)
        query = {"document_id": oid if oid is not None else str(document_id)}
        return list(
            self.collection.find(
                query,
                sort=[("date_creation", 1), ("_id", 1)],
                limit=limit,
            )
        )

    def insert_pending(self, doc: dict[str, Any]) -> None:
        self.pending_collection.insert_one(doc)

    def list_pending(self, limit: int = 100) -> list[dict[str, Any]]:
        return list(self.pending_collection.find(limit=limit))

    def delete_pending(self, event_id: str) -> None:
        self.pending_collection.delete_one({"event_id": event_id})

    def find_rejected_fields(
        self, document_id: Any, run_id: Optional[str] = None
    ) -> set[str]:
        """Champs rejetés pour le run courant (dernière décision par champ).

        Un rejet d'un ancien run ne bloque pas un nouveau run. Les
        événements hérités sans ``extras.run_id`` restent conservés
        (comportement antérieur). Une acceptation par champ postérieure
        à un rejet retire le champ de l'ensemble.
        """
        oid = _to_object_id(document_id) if document_id is not None else None
        if oid is None:
            return set()
        query = {
            "document_id": oid,
            "action": {"$in": ["suggestion_rejected", "suggestion_applied"]},
            "extras.field": {"$exists": True},
        }
        projection = {
            "action": 1, "extras.field": 1, "extras.run_id": 1,
            "date_creation": 1, "_id": 0,
        }
        cursor = self.collection.find(query, projection)
        try:
            cursor = cursor.sort("date_creation", 1)
        except Exception:
            pass
        rejected: set[str] = set()
        for e in cursor or []:
            extras = e.get("extras") or {}
            field = extras.get("field")
            if not field:
                continue
            ev_run = extras.get("run_id")
            if run_id is not None and ev_run is not None and ev_run != run_id:
                continue
            if e.get("action") == "suggestion_rejected":
                rejected.add(str(field))
            elif e.get("action") == "suggestion_applied":
                rejected.discard(str(field))
        return rejected


class HistoryService:
    """Enregistrement centralisé, idempotent et récupérable."""

    RETRIES = 3

    def __init__(self, db: Database):
        self._db = db
        self.dao = HistoryDAO(db)

    @property
    def db(self):
        return self._db

    # -- Construction ---------------------------------------------------------

    def build_event(self, **kwargs: Any) -> HistoryEvent:
        action = kwargs.pop("action")
        if action == HistoryAction.VALIDATED:
            raise ValueError(
                "Action 'validated' réservée à Member 2 : émission interdite ici."
            )
        kwargs.setdefault("event_id", str(uuid.uuid4()))
        return HistoryEvent(action=action, **kwargs)

    @staticmethod
    def deterministic_id(*parts: Any) -> str:
        return str(uuid.uuid5(uuid.NAMESPACE_DNS, ":".join(str(p) for p in parts)))

    # -- Pending embarqué (opérations mono-document) --------------------------

    @staticmethod
    def pending_of(doc: Optional[dict[str, Any]]) -> Optional[dict[str, Any]]:
        if not isinstance(doc, dict):
            return None
        pending = doc.get("_pending_history_event")
        return pending if isinstance(pending, dict) else None

    def drain_pending(self, pending: dict[str, Any]) -> bool:
        """Matérialise un événement pending (idempotent). Best-effort :
        ``False`` laisse le pending en place pour réconciliation ultérieure,
        sans jamais altérer l'issue métier déjà appliquée."""
        try:
            event_doc = dict(pending)
            oid = _to_object_id(event_doc.get("document_id"))
            if oid is not None:
                event_doc["document_id"] = oid
            try:
                self.dao.insert_event(event_doc)
            except DuplicateKeyError:
                pass  # déjà matérialisé (rejeu idempotent)
            if event_doc.get("action") == HistoryAction.FIELD_CORRECTED.value:
                self._insert_verification_track(event_doc)
            self._clear_pending(event_doc)
            return True
        except Exception:
            logger.exception(
                "Drainage d'événement history en échec (pending conservé)."
            )
            return False

    def _insert_verification_track(self, event_doc: dict[str, Any]) -> None:
        track = {
            "document_id": event_doc.get("document_id"),
            "event_id": event_doc.get("event_id"),
            "field_name": event_doc.get("field_name"),
            "old_value": event_doc.get("previous_value"),
            "new_value": event_doc.get("new_value"),
            "changed_by": event_doc.get("actor_id"),
            "date_creation": event_doc.get("date_creation"),
        }
        try:
            self.db[TRACKS_COLLECTION].insert_one(track)
        except DuplicateKeyError:
            pass  # index unique (event_id sparse) : rejeu sans doublon

    def _clear_pending(self, event_doc: dict[str, Any]) -> None:
        """Nettoyage CAS : ne retire que RIEN d'autre que notre pending."""
        oid = _to_object_id(event_doc.get("document_id"))
        doc_filter: dict[str, Any] = {
            "_id": oid if oid is not None else event_doc.get("document_id"),
            "_pending_history_event.event_id": event_doc.get("event_id"),
        }
        self.db[DOCUMENTS_COLLECTION].update_one(
            doc_filter, {"$unset": {"_pending_history_event": ""}}
        )

    def prepare_atomic_fields(
        self,
        loaded_doc: Optional[dict[str, Any]],
        fields: dict[str, Any],
        event: HistoryEvent,
    ) -> dict[str, Any]:
        """Prépare le ``$set`` métier + pending, sans jamais écraser un
        pending préexistant : il est d'abord drainé ; s'il reste, lève
        ``HistoryWriteError`` AVANT toute écriture métier."""
        pending = self.pending_of(loaded_doc)
        if pending is not None and not self.drain_pending(pending):
            raise HistoryWriteError(
                "Événement history en attente non récupérable : "
                "écriture refusée pour ne pas l'écraser."
            )
        fields["_pending_history_event"] = event.to_mongo(object_id=False)
        return fields

    def drain_event(self, event: HistoryEvent) -> bool:
        """Draine l'événement qu'on vient d'écrire atomiquement."""
        return self.drain_pending(event.to_mongo(object_id=False))

    def reconcile_document(self, doc: Optional[dict[str, Any]]) -> bool:
        """Matérialise le pending d'un document tel quel (outcome d'origine
        préservé), sans rejouer aucune écriture métier."""
        pending = self.pending_of(doc)
        if pending is None:
            return True
        return self.drain_pending(pending)

    # -- Enregistrement post-succès (opérations multi-écritures) --------------

    def record_after_success(self, event: HistoryEvent) -> None:
        """Insère l'événement après succès métier, avec réessais bornés
        (même ``event_id``) puis repli outbox. Lève ``HistoryWriteError``
        si même l'outbox échoue — jamais de perte silencieuse."""
        doc = event.to_mongo()
        for _attempt in range(self.RETRIES):
            try:
                self.dao.insert_event(dict(doc))
                return
            except DuplicateKeyError:
                return  # déjà enregistré (idempotent)
            except Exception:
                continue
        try:
            self.dao.insert_pending(dict(doc))
        except DuplicateKeyError:
            return
        except Exception as exc:
            logger.exception(
                "Enregistrement history impossible (événement %s).",
                event.event_id,
            )
            raise HistoryWriteError(
                "Traçabilité indisponible : événement non persistant."
            ) from exc

    def drain_outbox(self, limit: int = 100) -> int:
        """Matérialise les événements outbox en attente. Retourne le nombre
        transféré ; les doublons (event_id) sont tolérés."""
        transferred = 0
        for pending in self.dao.list_pending(limit=limit):
            try:
                self.dao.insert_event(dict(pending))
            except DuplicateKeyError:
                pass
            except Exception:
                continue
            self.dao.delete_pending(str(pending.get("event_id", "")))
            transferred += 1
        return transferred

    def reconcile_all_pending(self, limit: int = 100) -> int:
        """Balayage de démarrage : outbox + pending embarqués orphelins.

        Matérialise les événements laissés par un arrêt brutal, dans
        leur outcome d'origine, sans jamais rejouer d'écriture métier.
        Best-effort par document ; retourne le nombre matérialisé.
        """
        total = 0
        try:
            total += self.drain_outbox(limit=limit)
        except Exception:
            logger.exception("Réconciliation outbox au démarrage en échec.")
        try:
            docs = list(
                self.db[DOCUMENTS_COLLECTION].find(
                    {"_pending_history_event": {"$exists": True}},
                    limit=limit,
                )
            )
        except Exception:
            logger.exception("Balayage des pending au démarrage en échec.")
            return total
        for doc in docs:
            pending = self.pending_of(doc)
            if pending is not None and self.drain_pending(pending):
                total += 1
        return total

    # -- Lecture (contrat Member 2) --------------------------------------------

    def list_events(
        self, document_id: Any, limit: int = 100
    ) -> list[HistoryEvent]:
        return [
            HistoryEvent.from_mongo(row)
            for row in self.dao.list_by_document(document_id, limit=limit)
        ]
