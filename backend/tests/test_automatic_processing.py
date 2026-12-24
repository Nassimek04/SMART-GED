import asyncio
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from io import BytesIO
from types import SimpleNamespace
from uuid import uuid4

import pytest
from bson import ObjectId
from gridfs import GridFS
from pymongo import MongoClient
from starlette.datastructures import Headers, UploadFile

from app.core.database import _ensure_indexes
from app.modules.analysis import service as analysis
from app.modules.analysis import worker
from app.modules.analysis.exceptions import AnalysisInProgressError
from app.modules.analysis.processing import ProcessingQueue
from app.modules.documents import service as documents
from app.modules.users.model import GedUser


ACTOR = GedUser(id="tester", nom="Test", prenom="Compte", email="test@example.com")
TEXT = b"Facture fournisseur FAC-2026-001. Total 1200 MAD. Document de test."


@pytest.fixture
def env(monkeypatch):
    url = os.getenv("SMARTGED_HISTORY_MONGO_URL")
    if not url:
        pytest.skip("SMARTGED_HISTORY_MONGO_URL non défini")
    client = MongoClient(url, serverSelectionTimeoutMS=3000, tz_aware=True)
    name = f"smartged_processing_test_{uuid4().hex}"
    db = client[name]
    fs = GridFS(db)
    try:
        _ensure_indexes(db)
        for module in (analysis, documents):
            monkeypatch.setattr(module, "get_database", lambda: db)
            monkeypatch.setattr(module, "get_gridfs", lambda: fs)
        monkeypatch.setattr(worker, "get_database", lambda: db)
        monkeypatch.setenv("GROQ_ENABLED", "false")
        monkeypatch.setenv("GROQ_API_KEY", "")
        yield SimpleNamespace(
            db=db, fs=fs, service=documents.DocumentService(), queue=ProcessingQueue(db),
        )
    finally:
        client.drop_database(name)
        client.close()


def upload_file(contents=TEXT):
    return UploadFile(
        BytesIO(contents), filename="facture.txt",
        headers=Headers({"content-type": "text/plain"}),
    )


def upload(env, contents=TEXT, **kwargs):
    doc = asyncio.run(env.service.upload_document(
        upload_file(contents), uploaded_by=ACTOR.id, **kwargs,
    ))
    return ObjectId(doc.id)


def read_doc(env, oid):
    return env.db.documents.find_one({"_id": oid})


def expire(env, doc):
    env.db.documents.update_one(
        {"_id": doc["_id"]},
        {"$set": {"processing.lease_until": datetime.now(timezone.utc) - timedelta(seconds=1)}},
    )


def complete(env, claim=None):
    return worker.process_claim(
        claim or env.queue.claim(), env.queue, analysis.AnalysisService(),
    )


def test_import_persists_request_and_publishes_deterministic_analysis(env):
    oid = upload(env)
    assert read_doc(env, oid)["processing"]["state"] == "pending"
    svc = analysis.AnalysisService()
    assert svc.get_analysis(str(oid), ACTOR).statut == "pending"
    assert complete(env)
    result = svc.get_analysis(str(oid), ACTOR)
    assert result.statut == "completed"
    assert result.provider == "deterministic"
    assert "FAC-2026-001" in result.texte_extrait
    doc = env.service.get_document(str(oid), ACTOR.id, False)
    assert doc.lifecycle_status == "A_VERIFIER"
    assert doc.validation_status == "pending"
    search = env.service.search_documents(
        q="FAC-2026-001", viewer_id=ACTOR.id, is_admin=False,
    )
    assert [(row.id, row.lifecycle_status) for row in search.items] == [
        (str(oid), "A_VERIFIER"),
    ]


def test_new_and_restored_versions_schedule_and_reset_review(env):
    oid = upload(env)
    assert complete(env)
    env.db.documents.update_one(
        {"_id": oid}, {"$set": {"validation_status": "validated", "statut_verification": "complet"}},
    )
    added = asyncio.run(env.service.add_version(
        str(oid), upload_file(b"Document de remplacement avec un autre contenu."),
        uploaded_by=ACTOR.id, viewer_id=ACTOR.id,
    ))
    assert read_doc(env, oid)["processing"]["version"] == added.version == 2
    assert read_doc(env, oid)["statut_verification"] == "non_verifie"
    assert read_doc(env, oid)["validation_status"] == "pending"
    assert complete(env)
    restored = env.service.restore_version(str(oid), 1, ACTOR.id, ACTOR.id, False)
    assert read_doc(env, oid)["processing"]["version"] == restored.version == 3
    assert complete(env)
    result = analysis.AnalysisService().get_analysis(str(oid), ACTOR)
    assert "FAC-2026-001" in result.texte_extrait
    assert analysis.AnalysisService().get_analysis(str(oid), ACTOR, 1).version == 1


def test_lifespan_recovers_expired_job_after_restart(env, monkeypatch):
    from app import main

    oid = upload(env)
    abandoned = env.queue.claim()
    expire(env, abandoned)
    monkeypatch.setattr(main, "get_database", lambda: env.db)

    async def run():
        async with main.lifespan(main.app):
            async with asyncio.timeout(10):
                while read_doc(env, oid)["processing"]["state"] != "completed":
                    await asyncio.sleep(0.03)

    asyncio.run(run())
    assert read_doc(env, oid)["processing"]["result_id"] != abandoned["processing"]["token"]


def test_competing_workers_and_expired_lease_takeover(env):
    oid = upload(env)
    with ThreadPoolExecutor(max_workers=2) as pool:
        claims = list(pool.map(lambda _: env.queue.claim(), range(2)))
    assert sum(doc is not None for doc in claims) == 1
    old = next(doc for doc in claims if doc is not None)
    assert env.queue.renew(old)
    expire(env, old)
    assert not env.queue.renew(old)
    assert not env.queue.release(old)
    assert not complete(env, old)
    assert analysis.AnalysisService().analysis_dao.find(oid, 1) is None
    new = env.queue.claim()
    assert new["_id"] == oid
    assert not env.queue.release(old)
    assert not complete(env, old)
    assert complete(env, new)


def test_late_worker_after_version_change_is_invisible(env):
    oid = upload(env)
    old = env.queue.claim()
    asyncio.run(env.service.add_version(
        str(oid), upload_file(b"Une nouvelle version du document de test."),
        uploaded_by=ACTOR.id, viewer_id=ACTOR.id,
    ))
    assert not complete(env, old)
    assert not env.queue.release(old)
    assert analysis.AnalysisService().analysis_dao.find(oid, 1) is None
    assert complete(env)
    assert analysis.AnalysisService().get_analysis(str(oid), ACTOR).version == 2


def test_duplicate_retry_is_prevented_even_after_completion_with_key(env):
    oid = upload(env)
    assert complete(env)
    old = read_doc(env, oid)
    with ThreadPoolExecutor(max_workers=2) as pool:
        retries = list(pool.map(lambda _: env.queue.retry(old, ACTOR.id, "retry-one"), range(2)))
    assert sum(doc is not None for doc in retries) == 1
    assert complete(env)
    with pytest.raises(AnalysisInProgressError):
        analysis.AnalysisService().run_analysis(str(oid), ACTOR, idempotency_key="retry-one")


def test_failure_preserves_original_gridfs_content(env):
    content = b"  \n  "
    oid = upload(env, content)
    assert complete(env)
    result = analysis.AnalysisService().get_analysis(str(oid), ACTOR)
    assert result.statut == "failed"
    assert result.error_code and result.error_message
    assert env.fs.get(ObjectId(result.file_id)).read() == content
    assert env.service.get_document(str(oid), ACTOR.id, False).lifecycle_status == "ERREUR_TRAITEMENT"


def test_manual_correction_during_processing_is_preserved(env):
    now = datetime.now(timezone.utc)
    category = env.db.categories.insert_one({
        "nom": "Facture", "nom_normalise": "facture", "actif": True,
        "champs": [{"nom": "numero_facture", "libelle": "Numéro de facture",
                    "type": "texte", "requis": True}],
        "date_creation": now, "date_modification": now,
    }).inserted_id
    oid = upload(env, category_id=str(category), metadata={"numero_facture": "HUMAIN-1"})
    claim = env.queue.claim()
    env.service.corriger_champ_obligatoire(
        str(oid), "numero_facture", "HUMAIN-2", corrected_by=ACTOR.id,
    )
    assert complete(env, claim)
    doc = read_doc(env, oid)
    assert doc["metadata"] == {"numero_facture": "HUMAIN-2"}
    assert doc["metadata_revision"] == 1
    assert doc.get("validation_status", "pending") == "pending"
    assert analysis.AnalysisService().get_analysis(str(oid), ACTOR).suggested_metadata == {
        "numero_facture": "FAC-2026-001",
    }


def test_publication_and_history_recover_once(env, monkeypatch):
    oid = upload(env)
    claim = env.queue.claim()
    svc = analysis.AnalysisService()
    with monkeypatch.context() as patch:
        patch.setattr(svc.history_service, "drain_event", lambda _: False)
        assert worker.process_claim(claim, env.queue, svc)
    published = read_doc(env, oid)
    assert published["_pending_history_event"]["action"] == "analysis_completed"
    first = svc.get_analysis(str(oid), ACTOR).analysis_run_id
    assert not worker.process_claim(claim, env.queue, svc)
    assert svc.get_analysis(str(oid), ACTOR).analysis_run_id == first
    svc.history_service.reconcile_all_pending()
    svc.history_service.reconcile_all_pending()
    assert env.db.document_history_events.count_documents({
        "document_id": oid, "action": "analysis_completed",
    }) == 1


def test_deleted_documents_cannot_be_claimed_or_published(env):
    queued_id = upload(env)
    env.service.delete_document(str(queued_id), ACTOR.id, ACTOR.id, False)
    assert env.queue.claim() is None
    claimed_id = upload(env)
    claim = env.queue.claim()
    env.service.delete_document(str(claimed_id), ACTOR.id, ACTOR.id, False)
    assert not env.queue.renew(claim)
    assert not complete(env, claim)
    assert analysis.AnalysisService().analysis_dao.find(claimed_id, 1) is None
