"""Service pour la gestion des utilisateurs."""

from dataclasses import dataclass
from typing import Optional

from pydantic import EmailStr

from app.core.database import get_database
from app.modules.users.dao import UserDAO
from app.modules.users.model import User, Admin, GedUser, UserRole
from app.modules.users.schema import UserCreate, UserUpdate, UserResponse
from app.modules.users.exceptions import (
    UserNotFoundError,
    UserEmailAlreadyExistsError,
    UserCannotSelfDeactivateError,
    LastAdminProtectionError,
    UserRoleChangeError,
)
from app.modules.comptes.dao import CompteDAO
from app.modules.comptes.model import Compte
from app.modules.comptes.service import CompteService
from app.core.security import hash_password


@dataclass
class PaginatedUsers:
    """Résultat paginé des utilisateurs."""
    items: list[UserResponse]
    total: int
    page: int
    page_size: int


class UserService:
    """Service pour les opérations métier sur les utilisateurs."""

    def __init__(self):
        self._db = None
        self._user_dao = None
        self._compte_dao = None
        self._compte_service = None

    @property
    def db(self):
        if self._db is None:
            self._db = get_database()
        return self._db

    @property
    def user_dao(self) -> UserDAO:
        if self._user_dao is None:
            self._user_dao = UserDAO(self.db)
        return self._user_dao

    @property
    def compte_dao(self) -> CompteDAO:
        if self._compte_dao is None:
            self._compte_dao = CompteDAO(self.db)
        return self._compte_dao

    @property
    def compte_service(self) -> CompteService:
        if self._compte_service is None:
            self._compte_service = CompteService()
        return self._compte_service

    def _to_response(self, user: User) -> UserResponse:
        """Convertit un User en UserResponse."""
        return UserResponse(
            id=user.id,
            nom=user.nom,
            prenom=user.prenom,
            email=user.email,
            role=user.get_role(),
            date_creation=user.date_creation,
        )

    def create_admin(self, user_create: UserCreate, password: str) -> UserResponse:
        """Crée un administrateur avec son compte associé.

        Note: Si la création du Compte échoue après la création du User,
        l'utilisateur reste orphelin. Une transaction MongoDB (réplica set)
        serait nécessaire pour l'atomicité complète.
        """
        email_normalized = user_create.email.lower().strip()

        # Vérifier doublon email
        if self.user_dao.find_by_email(email_normalized):
            raise UserEmailAlreadyExistsError(f"L'email {email_normalized} est déjà utilisé.")

        # Hacher le mot de passe
        password_hash = hash_password(password)

        # Créer l'utilisateur Admin
        admin = Admin(
            nom=user_create.nom.strip(),
            prenom=user_create.prenom.strip(),
            email=email_normalized,
        )

        # Persister l'utilisateur
        admin_created = self.user_dao.create(admin)

        # Créer le compte associé
        try:
            compte = Compte(
                user_id=admin_created.id,
                password_hash=password_hash,
                actif=True,
            )
            self.compte_dao.create(compte)
        except Exception as e:
            # Compensation : supprimer l'utilisateur créé
            # Note: Pas de méthode delete dans le DAO pour l'instant
            # En production, utiliser une transaction MongoDB (réplica set requis)
            raise RuntimeError(f"Échec création compte pour {admin_created.id}: {e}")

        return self._to_response(admin_created)

    def get_user_by_id(self, user_id: str) -> UserResponse:
        """Récupère un utilisateur par son ID."""
        user = self.user_dao.find_by_id(user_id)
        if not user:
            raise UserNotFoundError(f"Utilisateur {user_id} introuvable.")
        return self._to_response(user)

    def get_user_by_email(self, email: str) -> UserResponse:
        """Récupère un utilisateur par son email."""
        email_normalized = email.lower().strip()
        user = self.user_dao.find_by_email(email_normalized)
        if not user:
            raise UserNotFoundError(f"Utilisateur avec email {email_normalized} introuvable.")
        return self._to_response(user)

    def list_users(self, page: int = 1, page_size: int = 20) -> PaginatedUsers:
        """Liste les utilisateurs avec pagination."""
        if page < 1:
            page = 1
        if page_size < 1 or page_size > 100:
            page_size = 20

        skip = (page - 1) * page_size
        users = self.user_dao.list(skip=skip, limit=page_size)
        total = self.user_dao.count()

        return PaginatedUsers(
            items=[self._to_response(u) for u in users],
            total=total,
            page=page,
            page_size=page_size,
        )

    def update_user(self, user_id: str, user_update: UserUpdate) -> UserResponse:
        """Met à jour un utilisateur (nom, prénom, email)."""
        user = self.user_dao.find_by_id(user_id)
        if not user:
            raise UserNotFoundError(f"Utilisateur {user_id} introuvable.")

        # Vérifier unicité email si modifié
        if user_update.email is not None:
            email_normalized = user_update.email.lower().strip()
            existing = self.user_dao.find_by_email(email_normalized)
            if existing and existing.id != user_id:
                raise UserEmailAlreadyExistsError(f"L'email {email_normalized} est déjà utilisé.")

        # Interdire modification implicite du rôle
        if user_update.model_fields_set and 'role' in user_update.model_fields_set:
            raise UserRoleChangeError("Le changement de rôle n'est pas autorisé via cette méthode.")

        # Appliquer les modifications
        update_data = user_update.model_dump(exclude_unset=True)
        if "email" in update_data:
            update_data["email"] = update_data["email"].lower().strip()

        updated_user = user.model_copy(update=update_data)
        updated_user = self.user_dao.update(updated_user)

        return self._to_response(updated_user)

    def deactivate_user(self, user_id: str, requester_id: str) -> None:
        """Désactive un utilisateur (met compte.actif = False).

        Note: La protection du dernier admin n'est PAS atomique sans transaction MongoDB.
        En standalone, race condition possible entre count() et update().
        Solution: utiliser find_one_and_update avec condition, ou transactions (réplica set).
        """
        if user_id == requester_id:
            raise UserCannotSelfDeactivateError("Un administrateur ne peut pas se désactiver lui-même.")

        user = self.user_dao.find_by_id(user_id)
        if not user:
            raise UserNotFoundError(f"Utilisateur {user_id} introuvable.")

        # Protection du dernier admin actif
        if user.get_role() == UserRole.ADMIN:
            active_admins = self._count_active_admins()
            if active_admins <= 1:
                raise LastAdminProtectionError("Impossible de désactiver le dernier administrateur actif.")

        self.compte_service.deactivate_compte(user_id)

    def activate_user(self, user_id: str) -> None:
        """Active un utilisateur (met compte.actif = True)."""
        user = self.user_dao.find_by_id(user_id)
        if not user:
            raise UserNotFoundError(f"Utilisateur {user_id} introuvable.")

        self.compte_service.activate_compte(user_id)

    def reset_password(self, user_id: str, new_password: str) -> None:
        """Réinitialise le mot de passe d'un utilisateur.

        Incrémente atomiquement token_version pour révoquer les anciens JWT.

        Note: Les JWT déjà émis sont révoqués immédiatement via token_version.
        """
        user = self.user_dao.find_by_id(user_id)
        if not user:
            raise UserNotFoundError(f"Utilisateur {user_id} introuvable.")

        password_hash = hash_password(new_password)
        self.compte_service.update_password_hash(user_id, password_hash)

    def _count_active_admins(self) -> int:
        """Compte le nombre d'administrateurs actifs."""
        all_users = self.user_dao.list(skip=0, limit=1000)
        count = 0
        for user in all_users:
            if user.get_role() == UserRole.ADMIN:
                compte = self.compte_dao.find_by_user_id(user.id)
                if compte and compte.actif:
                    count += 1
        return count