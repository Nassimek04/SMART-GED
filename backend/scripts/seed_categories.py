"""Seed idempotent des categories de depart (Sprint 2 - categories).

Insere les 4 categories de reference si elles n'existent pas encore.
Ne met JAMAIS a jour un document existant : une category modifiee par
un administrateur est simplement ignoree (skip).

Usage (apres livraison du sprint) :
    cd backend
    python scripts/seed_categories.py

IMPORTANT : ce script cible la base configuree via DATABASE_NAME
(defaut : smart_ged). Pendant le developpement, ne l'executer que contre
une base temporaire de test.
"""

from datetime import datetime, timezone
from typing import Any

from pymongo.database import Database
from pymongo.errors import DuplicateKeyError

from app.modules.categories.model import normalize_category_name


DEFAULT_CATEGORIES: list[dict[str, Any]] = [
    {
        "nom": "Facture",
        "description": "Factures fournisseurs et clients",
        "couleur": "#3b82f6",
        "icone": "receipt",
        "actif": True,
        "champs": [
            {
                "nom": "numero_facture",
                "libelle": "Numero de facture",
                "type": "texte",
                "requis": True,
                "options": [],
            },
            {
                "nom": "date_facture",
                "libelle": "Date de facture",
                "type": "date",
                "requis": True,
                "options": [],
            },
            {
                "nom": "montant_total",
                "libelle": "Montant total TTC",
                "type": "nombre",
                "requis": True,
                "options": [],
            },
            {
                "nom": "fournisseur",
                "libelle": "Fournisseur",
                "type": "texte",
                "requis": False,
                "options": [],
            },
        ],
    },
    {
        "nom": "Contrat",
        "description": "Contrats et accords",
        "couleur": "#8b5cf6",
        "icone": "file-signature",
        "actif": True,
        "champs": [
            {
                "nom": "numero_contrat",
                "libelle": "Numero de contrat",
                "type": "texte",
                "requis": True,
                "options": [],
            },
            {
                "nom": "date_debut",
                "libelle": "Date de debut",
                "type": "date",
                "requis": True,
                "options": [],
            },
            {
                "nom": "date_fin",
                "libelle": "Date de fin",
                "type": "date",
                "requis": False,
                "options": [],
            },
            {
                "nom": "partie",
                "libelle": "Partie cocontractante",
                "type": "texte",
                "requis": False,
                "options": [],
            },
        ],
    },
    {
        "nom": "CV",
        "description": "CV et candidatures",
        "couleur": "#10b981",
        "icone": "user-tie",
        "actif": True,
        "champs": [
            {
                "nom": "candidat",
                "libelle": "Nom du candidat",
                "type": "texte",
                "requis": True,
                "options": [],
            },
            {
                "nom": "poste",
                "libelle": "Poste vise",
                "type": "texte",
                "requis": True,
                "options": [],
            },
            {
                "nom": "annees_experience",
                "libelle": "Annees d'experience",
                "type": "nombre",
                "requis": False,
                "options": [],
            },
        ],
    },
    {
        "nom": "Rapport",
        "description": "Rapports internes",
        "couleur": "#f59e0b",
        "icone": "chart-line",
        "actif": True,
        "champs": [
            {
                "nom": "titre",
                "libelle": "Titre du rapport",
                "type": "texte",
                "requis": True,
                "options": [],
            },
            {
                "nom": "auteur",
                "libelle": "Auteur",
                "type": "texte",
                "requis": True,
                "options": [],
            },
            {
                "nom": "date_rapport",
                "libelle": "Date du rapport",
                "type": "date",
                "requis": True,
                "options": [],
            },
        ],
    },
]


def seed_category_names() -> list[str]:
    """Noms des categories de reference, dans l'ordre du seed."""
    return [c["nom"] for c in DEFAULT_CATEGORIES]


def seed_categories(db: Database) -> dict[str, dict[str, str]]:
    """Insere les categories manquantes.

    Idempotent : une categorie deja presente (meme nom normalise) est
    ignoree, jamais ecrasee ni mise a jour.

    Returns:
        {"created": {nom: id}, "skipped": {nom: raison}}
    """
    created: dict[str, str] = {}
    skipped: dict[str, str] = {}
    now = datetime.now(timezone.utc)

    for spec in DEFAULT_CATEGORIES:
        nom = spec["nom"]
        nom_normalise = normalize_category_name(nom)

        if db["categories"].find_one({"nom_normalise": nom_normalise}):
            skipped[nom] = "existe_deja"
            continue

        doc: dict[str, Any] = {
            "nom": nom,
            "nom_normalise": nom_normalise,
            "description": spec.get("description"),
            "couleur": spec.get("couleur"),
            "icone": spec.get("icone"),
            "champs": [dict(c) for c in spec.get("champs", [])],
            "actif": bool(spec.get("actif", True)),
            "date_creation": now,
            "date_modification": now,
            "created_by": None,
            "updated_by": None,
        }

        try:
            result = db["categories"].insert_one(doc)
        except DuplicateKeyError:
            # Course : l'index unique a gagne, on n'ecrase rien.
            skipped[nom] = "doublon_concurrent"
            continue

        created[nom] = str(result.inserted_id)

    return {"created": created, "skipped": skipped}


def main() -> None:
    """Execute le seed sur la base configuree (voir avertissement ci-dessus)."""
    from app.core.database import get_database

    db = get_database()
    result = seed_categories(db)
    print(
        f"Seed categories : {len(result['created'])} creee(s), "
        f"{len(result['skipped'])} deja presente(s)."
    )


if __name__ == "__main__":
    main()
