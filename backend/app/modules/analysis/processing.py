"""Persistent processing requests and fenced publication on standalone MongoDB."""

from hashlib import sha256
from uuid import uuid4

from pymongo import ReturnDocument

RESULTS_COLLECTION = "document_processing_results"
LEASE_SECONDS = 60


def request_fields(version, actor_id):
    return {
        "version": version,
        "generation": uuid4().hex,
        "actor_id": actor_id,
        "state": "pending",
    }


class ProcessingQueue:
    def __init__(self, db):
        self.documents = db["documents"]
        self.results = db[RESULTS_COLLECTION]

    @staticmethod
    def _lease():
        return {"$add": ["$$NOW", LEASE_SECONDS * 1000]}

    def claim(self):
        return self.documents.find_one_and_update(
            {
                "statut": "actif",
                "$or": [
                    {"processing.state": "pending"},
                    {
                        "processing.state": "processing",
                        "$expr": {"$lte": ["$processing.lease_until", "$$NOW"]},
                    },
                ],
                "$expr": {"$eq": ["$current_version", "$processing.version"]},
            },
            [{"$set": {
                "processing.state": "processing",
                "processing.token": uuid4().hex,
                "processing.lease_until": self._lease(),
            }}],
            sort=[("_id", 1)],
            return_document=ReturnDocument.AFTER,
        )

    @staticmethod
    def fence(doc):
        job = doc["processing"]
        return {
            "_id": doc["_id"],
            "statut": "actif",
            "current_version": job["version"],
            "processing.version": job["version"],
            "processing.generation": job["generation"],
            "processing.state": "processing",
            "processing.token": job["token"],
            "$expr": {"$gt": ["$processing.lease_until", "$$NOW"]},
        }

    def renew(self, doc):
        return bool(self.documents.update_one(
            self.fence(doc), [{"$set": {"processing.lease_until": self._lease()}}]
        ).matched_count)

    def release(self, doc):
        return bool(self.documents.update_one(
            self.fence(doc),
            {"$set": {"processing.state": "pending"},
             "$unset": {"processing.token": "", "processing.lease_until": ""}},
        ).matched_count)

    def retry(self, doc, actor_id, idempotency_key=None):
        job = doc["processing"]
        query = {
            "_id": doc["_id"], "statut": "actif",
            "current_version": job["version"],
            "processing.generation": job["generation"],
            "processing.state": {"$in": ["failed", "completed", "partial"]},
        }
        update = {"$set": {"processing": request_fields(job["version"], actor_id),
                           "last_analysis_run_id": None, "last_claim_token": None}}
        if idempotency_key:
            key = sha256(f"{actor_id}:{idempotency_key}".encode()).hexdigest()
            query["processing_retry_keys"] = {"$ne": key}
            update["$addToSet"] = {"processing_retry_keys": key}
        return self.documents.find_one_and_update(
            query, update,
            return_document=ReturnDocument.AFTER,
        )

    def publish(self, doc, result, event, history):
        """The result is readable only after the document points to it."""
        job = doc["processing"]
        token = job["token"]
        version = job["version"]
        self.results.update_one(
            {"_id": token},
            {"$setOnInsert": {**result, "document_id": doc["_id"], "version": version}},
            upsert=True,
        )
        fields = {
            "processing.state": result["statut"],
            "processing.result_id": token,
            f"processing_results.{version}": token,
            "last_analysis_run_id": result.get("analysis_run_id"),
        }
        fields = history.prepare_atomic_fields(doc, fields, event)
        fence = self.fence(doc)
        fence["_pending_history_event"] = {"$exists": False}
        published = self.documents.update_one(
            fence,
            {"$set": fields, "$unset": {"processing.token": "", "processing.lease_until": ""}},
        ).matched_count
        if published:
            history.drain_event(event)
        return bool(published)
