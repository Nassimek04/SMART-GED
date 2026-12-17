from bson import ObjectId
from pymongo.database import Database
from app.modules.users.model import User, Admin, GedUser, UserRole


class UserDAO:
    def __init__(self, db: Database):
        self.collection = db["users"]

    @staticmethod
    def _to_model(document: dict | None) -> User | None:
        if document is None:
            return None
        data = document.copy()
        data["id"] = str(data.pop("_id"))
        if data["role"] == UserRole.ADMIN:
            return Admin.model_validate(data)
        return GedUser.model_validate(data)

    def find_by_email(self, email: str) -> User | None:
        document = self.collection.find_one({
            "email": email.strip().lower()
        })
        return self._to_model(document)

    def find_by_id(self, user_id: str) -> User | None:
        if not ObjectId.is_valid(user_id):
            return None
        document = self.collection.find_one({
            "_id": ObjectId(user_id)
        })
        return self._to_model(document)

    def create(self, user: User) -> User:
        data = user.model_dump(
            mode="python",
            exclude={"id"}
        )
        data["email"] = str(user.email).strip().lower()
        data["role"] = user.get_role().value
        result = self.collection.insert_one(data)
        return user.model_copy(
            update={
                "id": str(result.inserted_id),
                "email": data["email"]
            }
        )

    def list(self, skip: int = 0, limit: int = 20) -> list[User]:
        """Liste les utilisateurs avec pagination."""
        cursor = self.collection.find().skip(skip).limit(limit)
        return [self._to_model(doc) for doc in cursor if doc is not None]

    def count(self) -> int:
        """Compte le nombre total d'utilisateurs."""
        return self.collection.count_documents({})

    def update(self, user: User) -> User:
        """Met à jour un utilisateur existant."""
        if not user.id or not ObjectId.is_valid(user.id):
            raise ValueError("ID utilisateur invalide pour mise à jour")
        data = user.model_dump(
            mode="python",
            exclude={"id"}
        )
        data["email"] = str(user.email).strip().lower()
        data["role"] = user.get_role().value
        self.collection.update_one(
            {"_id": ObjectId(user.id)},
            {"$set": data}
        )
        return user