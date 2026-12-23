"""Routes du tableau de bord (Member 2) : statistiques agrégées."""

from fastapi import APIRouter, Depends

from app.modules.dashboard.schema import DashboardStatsResponse
from app.modules.dashboard.service import DashboardService
from app.modules.documents.router import handle_document_error
from app.modules.permissions.dependencies import require_permission
from app.modules.users.model import User, UserRole

router = APIRouter(prefix="/api/v1/dashboard", tags=["Tableau de bord"])


def _is_admin(user: User) -> bool:
    return user.role == UserRole.ADMIN


@router.get(
    "/stats",
    response_model=DashboardStatsResponse,
    summary="Statistiques du tableau de bord",
)
def get_dashboard_stats(
    current_user: User = Depends(require_permission("documents:read")),
) -> DashboardStatsResponse:
    """Statistiques calculées en base (Membre 2).

    - **ADMIN** : périmètre global, documents supprimés inclus.
    - **GED_USER** : uniquement SES documents actifs ; les compteurs de
      documents supprimés sont alors ``null`` (non exposés).
    - Lecture seule, permission ``documents:read``.
    """
    try:
        return DashboardService().stats(
            viewer_id=current_user.id,
            is_admin=_is_admin(current_user),
        )
    except Exception as e:
        raise handle_document_error(e)
