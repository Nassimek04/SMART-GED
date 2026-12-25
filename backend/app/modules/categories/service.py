"""Service pour la gestion des catégories."""

from datetime import datetime, timezone
from typing import Optional

from pymongo.errors import DuplicateKeyError

from app.core.database import get_database
from app.modules.categories.barrier import CategoryBarrier
from app.modules.categories.dao import CategoryDAO
from app.modules.categories.exceptions import (
    CategoryAlreadyExistsError,
    CategoryNotFoundError,
)
from app.modules.categories.model import (
    Category,
    normalize_category_name,
)
from app.modules.categories.schema import (
    CategoryCreate,
    CategoryFieldResponse,
    CategoryResponse,
    CategoryUpdate,
    PaginatedCategories,
)
from app.modules.documents.exceptions import DocumentValidationConflictError


class CategoryService:
    """Opérations métier sur les catégories."""

    def __init__(self):
        self._db = None
        self._category_dao = None

    @property
    def db(self):
        if self._db is None:
            self._db = get_database()
        return self._db

    @property
    def category_dao(self) -> CategoryDAO:
        if self._category_dao is None:
            self._category_dao = CategoryDAO(self.db)
        return self._category_dao

    def _to_response(self, category: Category) -> CategoryResponse:
        return CategoryResponse(
            id=category.id,
            nom=category.nom,
            description=category.description,
            couleur=category.couleur,
            icone=category.icone,
            champs=[
                CategoryFieldResponse(
                    nom=f.nom,
                    libelle=f.libelle,
                    type=f.type,
                    requis=f.requis,
                    options=f.options,
                )
                for f in category.champs
            ],
            actif=category.actif,
            revision=category.revision,
            pending_revision=category.pending_revision,
            date_creation=category.date_creation,
            date_modification=category.date_modification,
            created_by=category.created_by,
            updated_by=category.updated_by,
        )

    def create_category(
        self, data: CategoryCreate, created_by: Optional[str] = None
    ) -> CategoryResponse:
        """Crée une catégorie (unicité sur le nom normalisé)."""
        nom = data.nom.strip()
        nom_normalise = normalize_category_name(nom)

        if self.category_dao.find_by_nom_normalise(nom_normalise):
            raise CategoryAlreadyExistsError(
                f"Une catégorie nommée '{nom}' existe déjà."
            )

        now = datetime.now(timezone.utc)
        doc = {
            "nom": nom,
            "nom_normalise": nom_normalise,
            "description": data.description,
            "couleur": data.couleur,
            "icone": data.icone,
            "champs": [f.model_dump(mode="json") for f in data.champs],
            "actif": True,
            "date_creation": now,
            "date_modification": now,
            "created_by": created_by,
            "updated_by": None,
        }

        try:
            self.category_dao.create(doc)
        except DuplicateKeyError as exc:
            raise CategoryAlreadyExistsError(
                f"Une catégorie nommée '{nom}' existe déjà."
            ) from exc

        return self._to_response(Category.from_mongo(doc))

    def get_category(
        self, category_id: str, include_inactive: bool = False
    ) -> CategoryResponse:
        """Récupère une catégorie par son ID.

        Sans ``include_inactive`` (permission categories:write absente),
        une catégorie inactive est invisible (404).
        """
        doc = self.category_dao.find_by_id(category_id)
        if not doc:
            raise CategoryNotFoundError(
                f"Catégorie {category_id} introuvable."
            )
        if not include_inactive and not doc.get("actif", True):
            raise CategoryNotFoundError(
                f"Catégorie {category_id} introuvable."
            )
        return self._to_response(Category.from_mongo(doc))

    def list_categories(
        self,
        page: int = 1,
        page_size: int = 20,
        search: Optional[str] = None,
        include_inactive: bool = False,
    ) -> PaginatedCategories:
        """Liste paginée des catégories (actives par défaut)."""
        if page < 1:
            page = 1
        if page_size < 1 or page_size > 100:
            page_size = 20

        clean_search = search.strip() if isinstance(search, str) else None
        if not clean_search:
            clean_search = None

        skip = (page - 1) * page_size
        docs = self.category_dao.list(
            skip=skip,
            limit=page_size,
            search=clean_search,
            include_inactive=include_inactive,
        )
        total = self.category_dao.count(
            search=clean_search, include_inactive=include_inactive
        )

        return PaginatedCategories(
            items=[
                self._to_response(Category.from_mongo(d)) for d in docs
            ],
            total=total,
            page=page,
            page_size=page_size,
        )

    def update_category(
        self,
        category_id: str,
        update: CategoryUpdate,
        updated_by: Optional[str] = None,
    ) -> CategoryResponse:
        """Met à jour les champs fournis (partiel)."""
        doc = self.category_dao.find_by_id(category_id)
        if not doc:
            raise CategoryNotFoundError(
                f"Catégorie {category_id} introuvable."
            )

        fields = update.model_dump(exclude_unset=True, mode="json")
        # Les valeurs nulles sur champs obligatoires sont ignorées.
        for key in ("nom", "champs", "actif"):
            if fields.get(key) is None:
                fields.pop(key, None)

        # Structure complète et constante pour les champs dynamiques.
        if "champs" in fields:
            fields["champs"] = [
                {
                    "nom": c.get("nom"),
                    "libelle": c.get("libelle"),
                    "type": c.get("type"),
                    "requis": bool(c.get("requis", False)),
                    "options": list(c.get("options") or []),
                }
                for c in fields["champs"]
            ]

        if "nom" in fields:
            nom = fields["nom"].strip()
            fields["nom"] = nom
            nom_normalise = normalize_category_name(nom)
            existing = self.category_dao.find_by_nom_normalise(nom_normalise)
            if existing and str(existing["_id"]) != str(doc["_id"]):
                raise CategoryAlreadyExistsError(
                    f"Une catégorie nommée '{nom}' existe déjà."
                )
            fields["nom_normalise"] = nom_normalise

        fields["date_modification"] = datetime.now(timezone.utc)
        if updated_by is not None:
            fields["updated_by"] = updated_by

        def requirements(champs):
            return {
                field["nom"]: (field["type"], bool(field.get("requis")),
                               frozenset(field.get("options") or []))
                for field in champs
            }

        changed = (
            ("champs" in fields and requirements(fields["champs"]) != requirements(doc.get("champs") or []))
            or ("actif" in fields and fields["actif"] != doc.get("actif", True))
        )
        updated = CategoryBarrier(self.db).begin(doc, fields, changed)
        if not updated:
            raise DocumentValidationConflictError(
                "Une modification de cette catégorie est déjà en cours."
            )
        return self._to_response(Category.from_mongo(updated))

    def soft_delete_category(self, category_id: str) -> None:
        """Suppression douce : actif=False (le document reste en base)."""
        doc = self.category_dao.find_by_id(category_id)
        if not doc:
            raise CategoryNotFoundError(
                f"Catégorie {category_id} introuvable."
            )
        if not CategoryBarrier(self.db).begin(
            doc, {"actif": False, "date_modification": datetime.now(timezone.utc)},
            doc.get("actif", True),
        ):
            raise DocumentValidationConflictError(
                "Une modification de cette catégorie est déjà en cours."
            )
