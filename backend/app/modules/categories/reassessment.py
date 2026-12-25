"""Process small, restartable category reassessment batches."""

import asyncio
import logging

from app.core.database import get_database
from app.modules.categories.barrier import CategoryBarrier
from app.modules.documents.service import DocumentService

logger = logging.getLogger(__name__)


def reassess_pending():
    db = get_database()
    barrier = CategoryBarrier(db)
    barrier.recover_permits()
    service = DocumentService()
    for category in barrier.batches():
        try:
            barrier.reassess(category, service)
        except Exception:
            logger.exception("Réévaluation interrompue pour la catégorie %s.", category["_id"])


async def run_reassessment(stop):
    while not stop.is_set():
        try:
            await asyncio.to_thread(reassess_pending)
        except Exception:
            logger.exception("Réévaluation des catégories momentanément indisponible.")
        try:
            await asyncio.wait_for(stop.wait(), 1)
        except TimeoutError:
            pass
