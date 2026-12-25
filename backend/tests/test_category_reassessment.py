"""Category lifecycle races against standalone MongoDB and real GridFS."""

import asyncio
from datetime import datetime, timedelta, timezone
from threading import Event
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.modules.analysis.schema import FieldDecisionRequest
from app.modules.analysis.service import AnalysisService
from app.modules.auth.dependencies import get_current_user
from app.modules.categories.barrier import CategoryBarrier
from app.modules.categories.schema import CategoryUpdate
from app.modules.categories.service import CategoryService
from app.modules.documents.exceptions import DocumentValidationConflictError
from app.modules.documents.lifecycle import DocumentLifecycle, resolve_lifecycle
from app.modules.documents.router import router as documents_router
from app.modules.documents.schema import DocumentUpdate
from test_automatic_processing import ACTOR, complete, env, read_doc, upload, upload_file


def field(name):
    return {"nom": name, "libelle": name, "type": "texte", "requis": True}


def category(env, name="Facture"):
    service = CategoryService()
    service._db = env.db
    now = datetime.now(timezone.utc)
    oid = env.db.categories.insert_one({
        "nom": name, "nom_normalise": name.lower(), "actif": True,
        "champs": [field("numero_facture")], "date_creation": now, "date_modification": now,
    }).inserted_id
    return service, oid


def invoice(env, oid):
    return upload(env, category_id=str(oid), metadata={"numero_facture": "HUMAIN"})


def test_missing_validation_permission_cannot_write_approval(env, monkeypatch):
    _, cat = category(env)
    oid = invoice(env, cat)
    review(env, oid)
    app = FastAPI()
    app.include_router(documents_router)
    app.dependency_overrides[get_current_user] = lambda: ACTOR
    monkeypatch.setattr("app.modules.permissions.dependencies.has_permission", lambda *_: False)

    with TestClient(app) as client:
        response = client.post(f"/api/v1/documents/{oid}/validate")

    assert response.status_code == 403
    assert read_doc(env, oid)["validation_status"] == "pending"
    assert env.db.document_history_events.count_documents({
        "document_id": oid, "action": "validated",
    }) == 0


def review(env, oid):
    return env.service.verify_document_metadata(str(oid), viewer_id=ACTOR.id)


def approve(env, oid):
    return env.service.validate_document(str(oid), validated_by=ACTOR.id, viewer_id=ACTOR.id)


def change(service, category_id, extra="reference"):
    return service.update_category(
        str(category_id), CategoryUpdate(champs=[field("numero_facture"), field(extra)]),
    )


def batch(env, cat, size=1):
    return CategoryBarrier(env.db).reassess(
        env.db.categories.find_one({"_id": cat}), env.service, batch_size=size,
    )


def finish(env, cat):
    for _ in range(10):
        if batch(env, cat):
            return
    pytest.fail("Category reassessment did not finish")


def test_category_change_invalidates_approval_then_correction_requires_fresh_review(env):
    service, cat = category(env)
    oid = invoice(env, cat)
    review(env, oid)
    assert approve(env, oid).changed
    assert change(service, cat).pending_revision == 1
    with pytest.raises(DocumentValidationConflictError, match="révision"):
        approve(env, oid)
    finish(env, cat)
    doc = read_doc(env, oid)
    assert doc["validation_status"] == "pending"
    assert doc["metadata"] == {"numero_facture": "HUMAIN"}
    assert resolve_lifecycle("pending", doc["statut_verification"]) == DocumentLifecycle.INCOMPLET
    env.service.corriger_champ_obligatoire(str(oid), "reference", "REF", corrected_by=ACTOR.id)
    doc = read_doc(env, oid)
    assert resolve_lifecycle("pending", doc["statut_verification"]) == DocumentLifecycle.A_VERIFIER
    with pytest.raises(DocumentValidationConflictError, match="vérification humaine"):
        approve(env, oid)
    review(env, oid)
    assert approve(env, oid).changed
    assert not approve(env, oid).changed
    assert env.db.document_history_events.count_documents({"document_id": oid, "action": "validated"}) == 2


@pytest.mark.parametrize("expire", [False, True])
def test_validation_in_flight_before_barrier(env, monkeypatch, expire):
    service, cat = category(env)
    oid = invoice(env, cat)
    review(env, oid)
    entered, release = Event(), Event()
    write = env.service._write_validation

    def paused(*args, **kwargs):
        entered.set()
        assert release.wait(5)
        return write(*args, **kwargs)

    monkeypatch.setattr(env.service, "_write_validation", paused)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(approve, env, oid)
        try:
            assert entered.wait(5)
            assert change(service, cat).pending_revision == 1
            assert not list(CategoryBarrier(env.db).batches())
            if expire:
                env.db.categories.update_one({"_id": cat}, {"$set": {
                    "decision_permit.expires_at": datetime.now(timezone.utc) - timedelta(seconds=1),
                }})
                CategoryBarrier(env.db).recover_permits()
                finish(env, cat)
        finally:
            release.set()
        if expire:
            with pytest.raises(DocumentValidationConflictError):
                future.result(timeout=5)
        else:
            assert future.result(timeout=5).changed
            finish(env, cat)
    assert read_doc(env, oid)["validation_status"] == "pending"
    assert env.db.document_history_events.count_documents({
        "document_id": oid, "action": "validated",
    }) == (0 if expire else 1)


def test_bounded_resume_and_competing_changes_and_stale_worker(env):
    service, cat = category(env)
    ids = [invoice(env, cat) for _ in range(3)]
    with ThreadPoolExecutor(max_workers=2) as pool:
        changes = [pool.submit(change, service, cat, name) for name in ("reference", "contrat")]
    assert sum(task.exception() is None for task in changes) == 1
    assert any(isinstance(task.exception(), DocumentValidationConflictError) for task in changes)
    stale = env.db.categories.find_one({"_id": cat})
    assert not batch(env, cat)
    assert sum(read_doc(env, oid).get("assessed_category_revision") == 1 for oid in ids) == 1
    assert env.db.categories.find_one({"_id": cat})["pending_revision"]
    finish(env, cat)
    assert all(read_doc(env, oid)["assessed_category_revision"] == 1 for oid in ids)
    change(service, cat, "service")
    assert not CategoryBarrier(env.db).reassess(stale, env.service)
    finish(env, cat)
    assert env.db.categories.find_one({"_id": cat})["revision"] == 2
    assert env.db.document_history_events.count_documents({"extras.domaine": "revision_categorie"}) == 6


def test_import_reassignment_and_unaffected_category_during_barrier(env):
    service, cat = category(env)
    _, unaffected = category(env, "Autre")
    change(service, cat)
    fresh = invoice(env, cat)
    assert read_doc(env, fresh)["human_review"] is None
    with pytest.raises(DocumentValidationConflictError, match="révision"):
        review(env, fresh)
    other = invoice(env, unaffected)
    review(env, other)
    with pytest.raises(DocumentValidationConflictError, match="révision"):
        env.service.update_document(
            str(other), DocumentUpdate(category_id=str(cat)), ACTOR.id, ACTOR.id, False,
        )
    assert approve(env, other).changed
    finish(env, cat)
    assert read_doc(env, fresh)["assessed_category_revision"] == 1


def test_processing_completion_does_not_erase_correction_or_hide_processing(env):
    _, cat = category(env)
    oid = invoice(env, cat)
    claim = env.queue.claim()
    env.service.corriger_champ_obligatoire(str(oid), "numero_facture", "CORRIGE", corrected_by=ACTOR.id)
    doc = read_doc(env, oid)
    assert resolve_lifecycle(None, doc["statut_verification"], doc["processing"]["state"]) == DocumentLifecycle.EN_COURS_TRAITEMENT
    assert complete(env, claim)
    doc = read_doc(env, oid)
    assert doc["metadata"]["numero_facture"] == "CORRIGE"
    assert doc["processing"]["state"] == "completed"
    assert doc["human_review"] is None


def test_stale_suggestion_after_category_change_and_previous_version_approval(env):
    service, cat = category(env)
    oid = invoice(env, cat)
    assert complete(env)
    analysis = AnalysisService()
    old = analysis.get_analysis(str(oid), ACTOR)
    change(service, cat)
    finish(env, cat)
    from app.modules.analysis.exceptions import AnalysisStaleSuggestionError
    with pytest.raises(AnalysisStaleSuggestionError):
        analysis.apply_suggestion_field(
            str(oid), ACTOR, "numero_facture", FieldDecisionRequest(expected_run_id=old.analysis_run_id),
        )
    env.service.corriger_champ_obligatoire(str(oid), "reference", "REF", corrected_by=ACTOR.id)
    review(env, oid)
    assert approve(env, oid).changed
    asyncio.run(env.service.add_version(
        str(oid), upload_file(b"nouvelle version"), uploaded_by=ACTOR.id, viewer_id=ACTOR.id,
    ))
    assert read_doc(env, oid)["human_review"] is None
    with pytest.raises(DocumentValidationConflictError):
        approve(env, oid)


def test_legacy_review_is_compatible_only_before_first_category_revision(env):
    service, cat = category(env)
    oid = invoice(env, cat)
    env.db.documents.update_one(
        {"_id": oid}, {"$unset": {"human_review": ""}, "$set": {"statut_verification": "complet"}},
    )
    assert approve(env, oid).changed
    change(service, cat)
    finish(env, cat)
    assert read_doc(env, oid)["validation_status"] == "pending"
