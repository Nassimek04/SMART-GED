"""Schemas Pydantic du tableau de bord (Member 2).

Toutes les valeurs sont calculées en base (agrégations MongoDB) :
aucune statistique n'est estimée côté application.
"""

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field

from app.modules.documents.schema import HistoryEventResponse


class CategoryCount(BaseModel):
    """Nombre de documents par catégorie (nom réel, lu en base)."""

    category_id: Optional[str] = None
    nom: str = Field(description="Nom de la catégorie ou « Sans catégorie »")
    count: int = Field(ge=0)


class RecentDocument(BaseModel):
    """Aperçu d'un document récent du tableau de bord."""

    id: str
    titre: str
    statut: str
    validation_status: str = "pending"
    category_id: Optional[str] = None
    date_creation: datetime


class MonthCount(BaseModel):
    """Nombre de documents créés sur un mois (« AAAA-MM », UTC)."""

    mois: str
    count: int = Field(ge=0)


class DashboardStatsResponse(BaseModel):
    """Statistiques du tableau de bord.

    - **ADMIN** : périmètre global (documents supprimés comptés).
    - **GED_USER** : uniquement ses propres documents actifs ;
      ``documents_supprimes`` est alors ``null`` (non calculable sans
      exposer des documents qu'il ne voit pas).
    """

    perimetre: str = Field(
        description="global (ADMIN) | mes_documents (GED_USER)"
    )
    total_documents: int = Field(ge=0)
    documents_actifs: int = Field(ge=0)
    documents_supprimes: Optional[int] = Field(
        default=None, ge=0, description="ADMIN uniquement"
    )
    par_categorie: list[CategoryCount]
    par_statut_validation: dict[str, int] = Field(
        description="pending | validated | rejected (anciens documents = pending)"
    )
    par_statut_analyse: dict[str, int] = Field(
        description="pending | processing | completed | partial | failed "
        "+ sans_analyse"
    )
    par_cycle_de_vie: dict[str, int] = Field(
        default_factory=dict,
        description="IMPORTE | EN_COURS_TRAITEMENT | A_VERIFIER | "
        "INCOMPLET | VALIDE | ERREUR_TRAITEMENT",
    )
    documents_sans_analyse: int = Field(ge=0)
    taille_totale_octets: int = Field(ge=0)
    documents_recents: list[RecentDocument]
    activite_recente: list[HistoryEventResponse]
    uploads_par_mois: list[MonthCount] = Field(
        description="12 derniers mois UTC, mois vides inclus (zéro)"
    )
