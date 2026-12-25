"""Service du tableau de bord : statistiques agrégées en base (Member 2).

Toutes les valeurs sont calculées par des agrégations MongoDB sur les
collections réelles (documents, versions courantes, analyses courantes,
catégories, historique) : aucune valeur n'est estimée ou inventée.

Périmètre :
- **ADMIN** : global, documents supprimés inclus.
- **GED_USER** : uniquement SES documents actifs (jamais ceux des autres).
"""

from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from pymongo import DESCENDING
from pymongo.database import Database

from app.core.database import get_database
from app.modules.analysis.model import (
    STATUT_COMPLETED,
    STATUT_FAILED,
    STATUT_PARTIAL,
    STATUT_PENDING,
    STATUT_PROCESSING,
)
from app.modules.documents.dao import (
    current_analysis_lookup,
    current_file_lookup,
)
from app.modules.documents.history import EVENTS_COLLECTION
from app.modules.documents.lifecycle import DocumentLifecycle
from app.modules.documents.model import (
    STATUT_ACTIF,
    STATUT_COMPLET,
    STATUT_CORRIGE,
    STATUT_INCOMPLET,
    STATUT_SUPPRIME,
)
from app.modules.documents.service import DocumentService
from app.modules.dashboard.schema import (
    CategoryCount,
    DashboardStatsResponse,
    MonthCount,
    RecentDocument,
)

CATEGORIES_COLLECTION = "categories"

# Clés stables des compteurs (toujours présentes, même à zéro).
VALIDATION_KEYS = ("pending", "validated", "rejected")
ANALYSIS_KEYS = (
    STATUT_PENDING,
    STATUT_PROCESSING,
    STATUT_COMPLETED,
    STATUT_PARTIAL,
    STATUT_FAILED,
)
SANS_ANALYSE = "sans_analyse"
LIFECYCLE_KEYS = tuple(state.value for state in DocumentLifecycle)

RECENTS_LIMIT = 5
ACTIVITY_LIMIT = 10
MONTHS_WINDOW = 12

SANS_CATEGORIE = "Sans catégorie"


class DashboardService:
    """Agrégations du tableau de bord (lecture seule)."""

    def __init__(self, db: Optional[Database] = None):
        self.db = db if db is not None else get_database()

    # -- Périmètre ----------------------------------------------------------

    @staticmethod
    def _base_filter(viewer_id: Optional[str], is_admin: bool) -> dict:
        """Filtre de propriété : ADMIN global, GED_USER ses actifs."""
        if is_admin:
            return {}
        return {"owner_id": viewer_id, "statut": STATUT_ACTIF}

    # -- Lecture des catégories --------------------------------------------

    def _category_names(self) -> dict[str, str]:
        """Map id → nom réel des catégories (une seule lecture)."""
        return {
            str(row["_id"]): str(row.get("nom") or "")
            for row in self.db[CATEGORIES_COLLECTION].find(
                {}, {"nom": 1}
            )
        }

    # -- Agrégation principale --------------------------------------------

    def _aggregate(self, base: dict) -> dict[str, Any]:
        """Une seule agrégation ``$facet`` sur les documents du périmètre."""
        pipeline: list[dict[str, Any]] = [
            {"$match": dict(base)},
            current_file_lookup(),
            *current_analysis_lookup(),
            {
                "$facet": {
                    "par_statut": [
                        {"$group": {"_id": "$statut", "count": {"$sum": 1}}}
                    ],
                    "par_categorie": [
                        {
                            "$group": {
                                "_id": "$category_id",
                                "count": {"$sum": 1},
                            }
                        },
                        {"$sort": {"count": -1, "_id": 1}},
                    ],
                    "par_statut_validation": [
                        {
                            "$group": {
                                "_id": {
                                    # Anciens documents sans champ = pending.
                                    "$ifNull": [
                                        "$validation_status",
                                        "pending",
                                    ]
                                },
                                "count": {"$sum": 1},
                            }
                        }
                    ],
                    "par_statut_analyse": [
                        {
                            "$group": {
                                "_id": {
                                    "$ifNull": [
                                        {
                                            "$first": {
                                                "$ifNull": [
                                                    "$analyse.statut",
                                                    [],
                                                ]
                                            }
                                        },
                                        SANS_ANALYSE,
                                    ]
                                },
                                "count": {"$sum": 1},
                            }
                        }
                    ],
                    "par_cycle_de_vie": [
                        {
                            "$group": {
                                "_id": {
                                    # Projection identique à resolve_lifecycle.
                                    "$let": {
                                        "vars": {
                                            "analyse_statut": {
                                                "$first": {
                                                    "$ifNull": ["$analyse.statut", []]
                                                }
                                            },
                                            "validation": {
                                                "$ifNull": ["$validation_status", "pending"]
                                            },
                                        },
                                        "in": {
                                            "$switch": {
                                                "branches": [
                                                    {
                                                        "case": {"$eq": ["$$validation", "validated"]},
                                                        "then": DocumentLifecycle.VALIDE.value,
                                                    },
                                                    {
                                                        "case": {"$eq": ["$$analyse_statut", STATUT_PROCESSING]},
                                                        "then": DocumentLifecycle.EN_COURS_TRAITEMENT.value,
                                                    },
                                                    {
                                                        "case": {"$eq": ["$$analyse_statut", STATUT_FAILED]},
                                                        "then": DocumentLifecycle.ERREUR_TRAITEMENT.value,
                                                    },
                                                    {
                                                        "case": {
                                                            "$in": [
                                                                "$statut_verification",
                                                                [STATUT_INCOMPLET, STATUT_CORRIGE],
                                                            ]
                                                        },
                                                        "then": DocumentLifecycle.INCOMPLET.value,
                                                    },
                                                    {
                                                        "case": {
                                                            "$or": [
                                                                {"$eq": ["$statut_verification", STATUT_COMPLET]},
                                                                {"$in": ["$$analyse_statut", [STATUT_COMPLETED, STATUT_PARTIAL]]},
                                                                {"$eq": ["$$validation", "rejected"]},
                                                            ]
                                                        },
                                                        "then": DocumentLifecycle.A_VERIFIER.value,
                                                    },
                                                ],
                                                "default": DocumentLifecycle.IMPORTE.value,
                                            }
                                        },
                                    }
                                },
                                "count": {"$sum": 1},
                            }
                        }
                    ],
                    "taille": [
                        {
                            "$unwind": {
                                "path": "$version_courante",
                                "preserveNullAndEmptyArrays": True,
                            }
                        },
                        {
                            "$group": {
                                "_id": None,
                                "total": {
                                    "$sum": {
                                        "$ifNull": [
                                            "$version_courante.size",
                                            0,
                                        ]
                                    }
                                },
                            }
                        },
                    ],
                    "recents": [
                        {
                            "$sort": {
                                "date_creation": DESCENDING,
                                "_id": DESCENDING,
                            }
                        },
                        {"$limit": RECENTS_LIMIT},
                        {
                            "$project": {
                                "_id": 1,
                                "titre": 1,
                                "statut": 1,
                                "validation_status": 1,
                                "category_id": 1,
                                "date_creation": 1,
                            }
                        },
                    ],
                    "uploads": [
                        {
                            "$group": {
                                "_id": {
                                    "$dateToString": {
                                        "format": "%Y-%m",
                                        "date": "$date_creation",
                                    }
                                },
                                "count": {"$sum": 1},
                            }
                        },
                        {"$sort": {"_id": DESCENDING}},
                        {"$limit": MONTHS_WINDOW},
                    ],
                }
            },
        ]
        rows = list(self.db["documents"].aggregate(pipeline))
        if not rows:
            return {}
        return rows[0]

    # -- Historique (activité) ---------------------------------------------

    def _recent_activity(self, base: dict) -> list:
        """10 événements les plus récents du périmètre (lecture seule)."""
        if base:
            # GED_USER : uniquement l'historique de SES documents.
            ids = self.db["documents"].distinct("_id", base)
            if not ids:
                return []
            query: dict[str, Any] = {"document_id": {"$in": ids}}
        else:
            query = {}
        rows = (
            self.db[EVENTS_COLLECTION]
            .find(query)
            .sort([("date_creation", DESCENDING), ("_id", DESCENDING)])
            .limit(ACTIVITY_LIMIT)
        )
        return [DocumentService._history_event_response(r) for r in rows]

    # -- Montants -----------------------------------------------------------

    @staticmethod
    def _last_months(counts: dict[str, int]) -> list[MonthCount]:
        """12 derniers mois UTC (mois courant inclus), zéros complétés."""
        today = datetime.now(timezone.utc)
        months: list[str] = []
        year, month = today.year, today.month
        for _ in range(MONTHS_WINDOW):
            months.append(f"{year:04d}-{month:02d}")
            month -= 1
            if month == 0:
                month = 12
                year -= 1
        return [
            MonthCount(mois=m, count=int(counts.get(m, 0)))
            for m in months
        ]

    # -- Point d'entrée ----------------------------------------------------

    def stats(
        self, viewer_id: Optional[str] = None, is_admin: bool = False
    ) -> DashboardStatsResponse:
        """Statistiques du périmètre de l'utilisateur connecté."""
        base = self._base_filter(viewer_id, is_admin)
        agg = self._aggregate(base)

        par_statut = {
            str(row.get("_id")): int(row.get("count", 0))
            for row in agg.get("par_statut", [])
        }
        actifs = int(par_statut.get(STATUT_ACTIF, 0))
        supprimes = int(par_statut.get(STATUT_SUPPRIME, 0))

        # Catégories : noms réels, « Sans catégorie » si id absent.
        names = self._category_names()
        par_categorie: list[CategoryCount] = []
        for row in agg.get("par_categorie", []):
            cat_id = row.get("_id")
            key = str(cat_id) if cat_id is not None else None
            nom = names.get(key or "") or SANS_CATEGORIE
            par_categorie.append(
                CategoryCount(category_id=key, nom=nom,
                              count=int(row.get("count", 0)))
            )

        # Statuts de validation : les 3 clés toujours présentes.
        par_validation = {key: 0 for key in VALIDATION_KEYS}
        for row in agg.get("par_statut_validation", []):
            key = str(row.get("_id") or "pending")
            par_validation[key] = int(par_validation.get(key, 0)) + int(
                row.get("count", 0)
            )

        # Statuts d'analyse : les 5 clés + sans_analyse, toujours présentes.
        par_analyse = {key: 0 for key in ANALYSIS_KEYS}
        sans_analyse = 0
        for row in agg.get("par_statut_analyse", []):
            key = str(row.get("_id") or SANS_ANALYSE)
            count = int(row.get("count", 0))
            if key == SANS_ANALYSE:
                sans_analyse += count
            else:
                par_analyse[key] = int(par_analyse.get(key, 0)) + count
        par_analyse[SANS_ANALYSE] = sans_analyse

        par_cycle_de_vie = {key: 0 for key in LIFECYCLE_KEYS}
        for row in agg.get("par_cycle_de_vie", []):
            key = str(row.get("_id") or DocumentLifecycle.IMPORTE.value)
            if key in par_cycle_de_vie:
                par_cycle_de_vie[key] += int(row.get("count", 0))

        # Taille totale des versions courantes.
        taille_rows = agg.get("taille") or []
        taille = int(taille_rows[0].get("total", 0)) if taille_rows else 0

        # Documents récents.
        recents = [
            RecentDocument(
                id=str(row["_id"]),
                titre=str(row.get("titre") or ""),
                statut=str(row.get("statut") or STATUT_ACTIF),
                # Anciens documents sans champ = pending.
                validation_status=str(row.get("validation_status")
                                      or "pending"),
                category_id=(
                    str(row["category_id"])
                    if row.get("category_id") is not None
                    else None
                ),
                date_creation=row.get("date_creation")
                or datetime.now(timezone.utc),
            )
            for row in agg.get("recents", [])
        ]

        # Uploads par mois (12 derniers, zéros complétés).
        uploads = {
            str(row["_id"]): int(row.get("count", 0))
            for row in agg.get("uploads", [])
        }

        total = sum(par_statut.values())
        return DashboardStatsResponse(
            perimetre="global" if is_admin else "mes_documents",
            total_documents=total,
            documents_actifs=actifs,
            # GED_USER : non exposable (périmètre restreint aux actifs).
            documents_supprimes=supprimes if is_admin else None,
            par_categorie=par_categorie,
            par_statut_validation=par_validation,
            par_statut_analyse=par_analyse,
            par_cycle_de_vie=par_cycle_de_vie,
            documents_sans_analyse=sans_analyse,
            taille_totale_octets=taille,
            documents_recents=recents,
            activite_recente=self._recent_activity(base),
            uploads_par_mois=self._last_months(uploads),
        )
