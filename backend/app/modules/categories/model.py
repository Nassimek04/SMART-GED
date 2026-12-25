"""Modèle du domaine Catégorie (type de document)."""

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Optional


class CategoryFieldType(str, Enum):
    """Types autorisés pour les champs dynamiques d'une catégorie."""

    TEXTE = "texte"
    NOMBRE = "nombre"
    DATE = "date"
    BOOLEEN = "booleen"
    LISTE = "liste"


def normalize_category_name(nom: str) -> str:
    """Normalisation interne du nom pour l'unicité (casse + espaces).

    Cette valeur n'est jamais exposée dans l'API.
    """
    return " ".join(nom.split()).lower()


def normalize_field_name(nom: str) -> str:
    """Normalise un nom technique de champ : minuscules, sans accents,
    underscores à la place des séparateurs.

    Ex: "Montant Total" -> "montant_total", "Date début" -> "date_debut".
    """
    text = unicodedata.normalize("NFKD", nom)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.strip().lower()
    text = re.sub(r"[^a-z0-9]+", "_", text)
    return text.strip("_")


@dataclass
class CategoryField:
    """Champ dynamique (métadonnée) attaché à une catégorie."""

    nom: str          # nom technique normalisé (minuscules, underscores)
    libelle: str      # libellé affiché
    type: str         # CategoryFieldType (valeur)
    requis: bool = False
    options: list[str] = field(default_factory=list)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "CategoryField":
        return cls(
            nom=data.get("nom", ""),
            libelle=data.get("libelle", ""),
            type=str(data.get("type", "")),
            requis=bool(data.get("requis", False)),
            options=list(data.get("options") or []),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "nom": self.nom,
            "libelle": self.libelle,
            "type": self.type,
            "requis": self.requis,
            "options": list(self.options),
        }


@dataclass
class Category:
    """Catégorie persistée (collection ``categories``)."""

    id: str
    nom: str
    nom_normalise: str
    description: Optional[str]
    couleur: Optional[str]
    icone: Optional[str]
    champs: list[CategoryField]
    actif: bool
    date_creation: datetime
    date_modification: datetime
    created_by: Optional[str] = None
    updated_by: Optional[str] = None
    revision: int = 0
    pending_revision: Optional[int] = None

    @classmethod
    def from_mongo(cls, doc: Optional[dict[str, Any]]) -> Optional["Category"]:
        """Construit une Category depuis un document MongoDB."""
        if not doc:
            return None
        return cls(
            id=str(doc["_id"]),
            nom=doc.get("nom", ""),
            nom_normalise=doc.get("nom_normalise", ""),
            description=doc.get("description"),
            couleur=doc.get("couleur"),
            icone=doc.get("icone"),
            champs=[
                CategoryField.from_dict(c) for c in doc.get("champs") or []
            ],
            actif=bool(doc.get("actif", True)),
            revision=int(doc.get("revision") or 0),
            pending_revision=(doc.get("pending_revision") or {}).get("revision"),
            date_creation=doc.get("date_creation"),
            date_modification=doc.get("date_modification"),
            created_by=doc.get("created_by"),
            updated_by=doc.get("updated_by"),
        )
