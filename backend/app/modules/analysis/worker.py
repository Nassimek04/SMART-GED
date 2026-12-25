"""Bounded, lifespan-managed execution of persistent analysis requests."""

import asyncio
import logging
from dataclasses import replace

from app.core.database import get_database
from app.modules.analysis.model import ERREUR_EXTRACTION
from app.modules.analysis.processing import LEASE_SECONDS, ProcessingQueue
from app.modules.analysis.service import AnalysisService

logger = logging.getLogger(__name__)
WORKER_COUNT = 2


def process_claim(doc, queue, service):
    job = doc["processing"]
    version = service.version_dao.find(doc["_id"], job["version"])

    def collect(payload, event):
        return payload, replace(
            event,
            event_id=service.history_service.deterministic_id(
                "automatic_analysis", str(doc["_id"]), job["version"], job["generation"],
            ),
        )

    try:
        if version is None:
            raise LookupError("Missing file version")
        payload, event = service._execute_analysis(
            doc, version, job.get("actor_id"), publish=collect,
        )
    except Exception:
        logger.exception("Le traitement automatique du document a échoué.")
        payload, event = service._persist_failure(
            doc, version or {"version": job["version"]}, ERREUR_EXTRACTION,
            "Une erreur est survenue pendant l’analyse.",
            actor_id=job.get("actor_id"), publish=collect,
        )
    payload["date_creation"] = payload["date_analyse"]
    return queue.publish(doc, payload, event, service.history_service)


async def _wait(stop, timeout):
    try:
        await asyncio.wait_for(stop.wait(), timeout)
    except TimeoutError:
        pass


async def _renew(queue, doc, finished):
    while not finished.is_set():
        await _wait(finished, LEASE_SECONDS / 3)
        if not finished.is_set():
            try:
                if not await asyncio.to_thread(queue.renew, doc):
                    return
            except Exception:
                logger.warning("Impossible de renouveler le bail d’analyse.", exc_info=True)


async def run_worker(stop):
    while not stop.is_set():
        try:
            service = AnalysisService()
            queue = ProcessingQueue(await asyncio.to_thread(get_database))
            doc = await asyncio.to_thread(queue.claim)
            if doc is not None:
                finished = asyncio.Event()
                renewal = asyncio.create_task(_renew(queue, doc, finished))
                try:
                    await asyncio.to_thread(process_claim, doc, queue, service)
                finally:
                    finished.set()
                    await renewal
                    await asyncio.to_thread(queue.release, doc)
                continue
        except Exception:
            logger.warning("Le worker d’analyse réessaiera après une erreur.", exc_info=True)
        await _wait(stop, 1)
