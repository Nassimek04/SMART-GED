"""DAO pour la collection ``categories`` (MongoDB / PyMongo synchrone)."""

import re
from typing import Any, Optional

from bson import ObjectId
from bson.errors import InvalidId
from pymongo import ASCENDING
from pymongo.database import Database


COLLECTION = "categories"


def _to_object_id(value: Any) -> Optional[ObjectId]:
    """Convertit une valeur en ObjectId ; None si invalide/absent."""
    if value is None:
        return None
    try:
        return ObjectId(str(value))
    except (InvalidId, TypeError):
        return None


class CategoryDAO:
    """Accès aux données des catégories."""

    def __init__(self, db: Database):
        self._db = db

    @property
    def collection(self):
        return self._db[COLLECTION]

    def create(self, doc: dict[str, Any]) -> dict[str, Any]:
        """Insère un document (peut lever DuplicateKeyError).

        pymongo ajoute ``_id`` au dict passé ; on garantit le même
        comportement avec des mocks/tests.
        """
        result = self.collection.insert_one(doc)
        if "_id" not in doc and result is not None:
            doc["_id"] = getattr(result, "inserted_id", None)
        return doc

    def find_by_id(self, category_id: Any) -> Optional[dict[str, Any]]:
        oid = _to_object_id(category_id)
        if oid is None:
            return None
        return self.collection.find_one({"_id": oid})

    def find_by_nom_normalise(
        self, nom_normalise: str
    ) -> Optional[dict[str, Any]]:
        return self.collection.find_one({"nom_normalise": nom_normalise})

    def _build_filter(
        self, search: Optional[str] = None, include_inactive: bool = False
    ) -> dict[str, Any]:
        query: dict[str, Any] = {}
        if not include_inactive:
            query["actif"] = True
        if search:
            query["nom"] = {"$regex": re.escape(search), "$options": "i"}
        return query

    def list(
        self,
        skip: int = 0,
        limit: int = 20,
        search: Optional[str] = None,
        include_inactive: bool = False,
    ) -> list[dict[str, Any]]:
        """Liste paginée, tri stable (nom_normalise, _id)."""
        return list(
            self.collection.find(
                self._build_filter(search, include_inactive),
                skip=skip,
                limit=limit,
                sort=[("nom_normalise", ASCENDING), ("_id", ASCENDING)],
            )
        )

    def count(
        self, search: Optional[str] = None, include_inactive: bool = False
    ) -> int:
        return self.collection.count_documents(
            self._build_filter(search, include_inactive)
        )

    def update(
        self, category_id: Any, fields: dict[str, Any]
    ) -> Optional[dict[str, Any]]:
        oid = _to_object_id(category_id)
        if oid is None:
            return None
        self.collection.update_one({"_id": oid}, {"$set": fields})
        return self.collection.find_one({"_id": oid})

    def soft_delete(
        self, category_id: Any, date_modification: Any
    ) -> Optional[dict[str, Any]]:
        """Suppression douce : actif=False, le document reste en base."""
        oid = _to_object_id(category_id)
        if oid is None:
            return None
        self.collection.update_one(
            {"_id": oid},
            {"$set": {"actif": False, "date_modification": date_modification}},
        )
        return self.collection.find_one({"_id": oid})
