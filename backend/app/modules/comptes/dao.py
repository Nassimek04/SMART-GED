from datetime import datetime, timezone
from bson import ObjectId
from pymongo.database import Database
from pymongo import ReturnDocument
from app.modules.comptes.model import Compte


class CompteDAO:
    def __init__(self, db: Database):
        self.collection = db["comptes"]

    @staticmethod
    def _to_model(document: dict | None) -> Compte | None:
        if document is None:
            return None
        data = document.copy()
        data["id"] = str(data.pop("_id"))
        # Handle legacy documents without token_version
        if "token_version" not in data:
            data["token_version"] = 0
        return Compte.model_validate(data)

    def find_by_user_id(self, user_id: str) -> Compte | None:
        document = self.collection.find_one({
            "user_id": user_id
        })
        return self._to_model(document)

    def create(self, compte: Compte) -> Compte:
        data = compte.model_dump(
            mode="python",
            exclude={"id"}
        )
        result = self.collection.insert_one(data)
        return compte.model_copy(update={"id": str(result.inserted_id)})

    def update(self, compte: Compte) -> Compte:
        """Met à jour un compte existant."""
        if not compte.id:
            raise ValueError("ID compte invalide pour mise à jour")
        data = compte.model_dump(
            mode="python",
            exclude={"id"}
        )
        self.collection.update_one(
            {"_id": ObjectId(compte.id)},
            {"$set": data}
        )
        return compte

    def update_password_and_version(self, user_id: str, new_password_hash: str) -> Compte | None:
        """Met à jour atomiquement password_hash et incrémente token_version.

        Returns:
            Compte mis à jour ou None si non trouvé.
        """
        result = self.collection.find_one_and_update(
            {"user_id": user_id},
            {
                "$set": {"password_hash": new_password_hash},
                "$inc": {"token_version": 1}
            },
            return_document=ReturnDocument.AFTER,
        )
        return self._to_model(result)