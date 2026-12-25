"""Standalone MongoDB serialization of category revisions and document decisions."""

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from bson import ObjectId
from bson.errors import InvalidId
from pymongo import ReturnDocument

from app.modules.documents.exceptions import DocumentValidationConflictError


def revision_filter(field, revision):
    if revision:
        return {field: revision}
    return {field: {"$in": [None, 0]}}


def revision(category):
    return int(category.get("revision") or 0)


class CategoryBarrier:
    def __init__(self, db):
        self.categories = db["categories"]
        self.documents = db["documents"]

    @contextmanager
    def decision(self, doc, category_ids):
        """Hold permits for an existing document's revision-guarded write.

        Expiration alone cannot release a permit. Recovery first fences the
        document revision, and only then makes the permit available again.
        """
        acquired = []
        token = uuid4().hex
        try:
            for category_id in sorted({str(value) for value in category_ids if value}):
                try:
                    oid = ObjectId(category_id)
                except InvalidId:
                    continue  # Invalid legacy references are handled by metadata validation.
                permit = {
                    "token": token,
                    "document_id": doc["_id"],
                    "metadata_revision": int(doc.get("metadata_revision") or 0),
                    "expires_at": datetime.now(timezone.utc) + timedelta(minutes=2),
                }
                category = self.categories.find_one_and_update(
                    {"_id": oid, "pending_revision": None, "decision_permit": None},
                    {"$set": {"decision_permit": permit}},
                    return_document=ReturnDocument.AFTER,
                )
                if category is None:
                    raise DocumentValidationConflictError(
                        "Catégorie indisponible : révision ou décision en cours. Réessayez."
                    )
                acquired.append(category)
            yield {str(category["_id"]): category for category in acquired}
        finally:
            for category in acquired:
                self.categories.update_one(
                    {"_id": category["_id"], "decision_permit.token": token,
                     "decision_permit.recovering": {"$ne": True}},
                    {"$unset": {"decision_permit": ""}},
                )

    def recover_permits(self, limit=20):
        expired = {"$lte": datetime.now(timezone.utc)}
        for category in self.categories.find(
            {"decision_permit.expires_at": expired},
            {"decision_permit": 1},
        ).limit(limit):
            permit = category["decision_permit"]
            owner = {"_id": category["_id"], "decision_permit.token": permit["token"]}
            result = self.categories.update_one(
                owner, {"$set": {"decision_permit.recovering": True}},
            )
            if not result.matched_count:
                continue
            self.documents.update_one(
                {"_id": permit["document_id"],
                 **revision_filter("metadata_revision", permit["metadata_revision"])},
                [{"$set": {"metadata_revision": {
                    "$add": [{"$ifNull": ["$metadata_revision", 0]}, 1],
                }}}],
            )
            self.categories.update_one(owner, {"$unset": {"decision_permit": ""}})

    def begin(self, category, fields, requirements_changed):
        """Linearization point for blocking new decisions or competing edits."""
        query = {
            "_id": category["_id"],
            "pending_revision": None,
            **revision_filter("revision", revision(category)),
            "edit_token": category.get("edit_token"),
        }
        fields = {**fields, "edit_token": uuid4().hex}
        if requirements_changed:
            proposed = {key: fields.pop(key) for key in ("champs", "actif") if key in fields}
            fields["pending_revision"] = {
                "token": uuid4().hex,
                "revision": revision(category) + 1,
                "fields": proposed,
            }
        return self.categories.find_one_and_update(
            query, {"$set": fields}, return_document=ReturnDocument.AFTER,
        )

    def batches(self, limit=10):
        return self.categories.find(
            {"pending_revision": {"$type": "object"}, "decision_permit": None},
        ).sort("_id", 1).limit(limit)

    def reassess(self, category, service, batch_size=50):
        pending = category["pending_revision"]
        oid = category["_id"]
        owner = {"_id": oid, "pending_revision.token": pending["token"],
                 "decision_permit": None}
        query = {
            "category_id": {"$in": [str(oid), oid]},
            "assessed_category_revision": {"$ne": pending["revision"]},
        }
        docs = list(self.documents.find(query).sort("_id", 1).limit(batch_size))
        if self.categories.find_one(owner, {"_id": 1}) is None:
            return False
        if docs:
            proposed = {**category, **pending["fields"], "revision": pending["revision"]}
            for doc in docs:
                service.reassess_category_document(doc, proposed)
            return False
        # Completed members are individually marked. Assignment into the
        # category was blocked throughout this scan, except brand-new imports
        # which have no review, approval, or suggestion to invalidate.
        return bool(self.categories.update_one(
            owner,
            {"$set": {**pending["fields"], "revision": pending["revision"]},
             "$unset": {"pending_revision": ""}},
        ).matched_count)
