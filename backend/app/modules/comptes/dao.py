from datetime import datetime, timezone
from bson import ObjectId
from pymongo.database import Database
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