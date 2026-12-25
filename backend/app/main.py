import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.database import get_database
from app.modules.documents.history import HistoryService
from app.modules.analysis.worker import WORKER_COUNT, run_worker
from app.modules.categories.reassessment import run_reassessment

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Démarrage : réconciliation des événements history en attente.

    Best-effort : un échec (base indisponible…) est journalisé sans
    empêcher le démarrage — les pending seront drainés au prochain
    toucher du document concerné.
    """
    try:
        def reconcile():
            HistoryService(get_database()).reconcile_all_pending()

        await asyncio.to_thread(reconcile)
    except Exception:
        logger.warning(
            "Réconciliation history au démarrage impossible.", exc_info=True
        )
    stop = asyncio.Event()
    workers = [asyncio.create_task(run_worker(stop)) for _ in range(WORKER_COUNT)]
    workers.append(asyncio.create_task(run_reassessment(stop)))
    try:
        yield
    finally:
        stop.set()
        await asyncio.gather(*workers)
from app.modules.auth.router import router as auth_router
from app.modules.users.router import router as users_router
from app.modules.comptes.router import router as comptes_router
from app.modules.permissions.router import router as permissions_router
from app.modules.categories.router import router as categories_router
from app.modules.documents.router import router as documents_router
from app.modules.analysis.router import router as analysis_router
from app.modules.dashboard.router import router as dashboard_router

app = FastAPI(
    title="SmartGED AI API",
    description="Système intelligent de gestion électronique des documents",
    version="0.1.0",
    lifespan=lifespan,
)

# CORS Configuration
origins = [
    "http://localhost:5173",  # Vite dev server default
    "http://127.0.0.1:5173",
    "http://localhost:5174",  # Alternative Vite port
    "http://127.0.0.1:5174",
    "http://localhost:3000",  # Common React dev port
    "http://127.0.0.1:3000",
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router)
app.include_router(users_router)
app.include_router(comptes_router)
app.include_router(permissions_router)
app.include_router(categories_router)
app.include_router(documents_router)
app.include_router(analysis_router)
app.include_router(dashboard_router)

@app.get("/", tags=["System"])
def root():
    return {
        "application": "SmartGED AI",
        "version": "0.1.0",
        "status": "running"
    }

@app.get("/api/v1/health", tags=["System"])
def health_check():
    return {
        "status": "healthy"
    }
