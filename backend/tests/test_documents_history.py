"""Tests de traçabilité globale (HistoryService, HistoriqueModification).

Unitaires mockés + intégration Mongo réelle optionnelle
(``SMARTGED_HISTORY_MONGO_URL`` ; base jetable ``smartged_trace_test``).
Aucune collection existante n'est modifiée par ces tests hors pending.
"""

import os
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from bson import ObjectId
from pymongo import MongoClient
from pymongo.database import Database
from pymongo.errors import DuplicateKeyError

from fastapi.testclient import TestClient

from app.main import app as fastapi_app
from app.modules.documents.dao import DocumentDAO
from app.modules.documents.history import (
    HistoryAction,
    HistoryEvent,
    HistoryService,
    HistoryWriteError,
    sanitize_value,
)
from app.modules.documents.model import Document
from app.modules.documents.schema import DocumentUpdate
from app.modules.documents.service import DocumentService

VALID_ID = "507f1f77bcf86cd799439011"


# ---------------------------------------------------------------------------
# Fixture service mockée (même patron que test_documents_service)
# ---------------------------------------------------------------------------

@pytest.fixture
def env():
    db = MagicMock(spec=Database)
    store: dict = {}

    def getitem(name):
        if name not in store:
            store[name] = MagicMock(name=name)
        return store[name]

    db.__getitem__.side_effect = getitem
    with patch(
        "app.modules.documents.service.get_database", return_value=db
    ), patch(
        "app.modules.documents.service.get_gridfs", return_value=MagicMock()
    ):
        versions_mock = store.setdefault("document_versions", MagicMock())
        versions_mock.find_one.return_value = None
        yield SimpleNamespace(
            db=db,
            docs=store.setdefault("documents", MagicMock()),
            vers=versions_mock,
            cats=store.setdefault("categories", MagicMock()),
            events=store.setdefault("document_history_events", MagicMock()),
            tracks=store.setdefault("document_verification_tracks", MagicMock()),
            pending=store.setdefault("document_history_pending", MagicMock()),
        )


def seed_document(env, metadata=None, category_id=None, **overrides):
    doc = {
        "_id": ObjectId(VALID_ID),
        "titre": "Facture fournisseur",
        "description": None,
        "category_id": category_id,
        "owner_id": "user-1",
        "metadata": metadata or {},
        "statut": "actif",
        "statut_verification": "non_verifie",
        "current_version": 1,
        "date_creation": "2024-01-01T00:00:00Z",
        "date_modification": "2024-01-01T00:00:00Z",
        "created_by": "user-1",
        "updated_by": None,
        "deleted_at": None,
        "deleted_by": None,
    }
    doc.update(overrides)
    env.docs.find_one.return_value = doc
    return doc


def seed_category(env, cat_id=None):
    data = {
        "_id": ObjectId(cat_id or "507f1f77bcf86cd799439099"),
        "nom": "Facture",
        "nom_normalise": "facture",
        "description": None,
        "couleur": None,
        "icone": None,
        "champs": [
            {"nom": "numero", "libelle": "Numéro", "type": "texte",
             "requis": True, "options": []},
            {"nom": "montant", "libelle": "Montant", "type": "nombre",
             "requis": False, "options": []},
        ],
        "actif": True,
        "date_creation": "2024-01-01T00:00:00Z",
        "date_modification": "2024-01-01T00:00:00Z",
        "created_by": None,
        "updated_by": None,
    }
    env.cats.find_one.return_value = data
    return data


def simulate_mongo_update(env, base_doc):
    applied: dict = {}

    def fake_update(query, update, *args, **kwargs):
        applied.update(update.get("$set", {}))
        if "$unset" in update:
            for key in update["$unset"]:
                applied.pop(key, None)

    def fake_find_one(*args, **kwargs):
        doc = dict(base_doc)
        doc.update(applied)
        return doc

    env.docs.update_one.side_effect = fake_update
    env.docs.find_one.side_effect = fake_find_one


def business_sets(env):
    return [
        call.args[1]["$set"]
        for call in env.docs.update_one.call_args_list
        if len(call.args) > 1 and "$set" in call.args[1]
    ]


def make_service(db=None):
    return HistoryService(db if db is not None else MagicMock(spec=Database))


def sample_event(service, **overrides):
    kwargs = dict(
        document_id=VALID_ID,
        action=HistoryAction.FIELD_CORRECTED,
        actor_id="user-1",
        document_version=1,
        field_name="numero",
        previous_value=None,
        new_value="F-42",
    )
    kwargs.update(overrides)
    return service.build_event(**kwargs)


# ---------------------------------------------------------------------------
# Sanitisation / modèle
# ---------------------------------------------------------------------------

class TestSanitize:
    def test_truncates_long_strings(self):
        assert len(sanitize_value("x" * 500)) == 200

    def test_drops_sensitive_keys_recursively(self):
        out = sanitize_value({"password": "p", "nested": {"api_key": "k", "ok": 1}})
        assert out == {"nested": {"ok": 1}}

    def test_binary_and_datetime(self):
        assert sanitize_value(b"abc") == "<binary omitted: 3 bytes>"
        out = sanitize_value(datetime(2026, 1, 1, tzinfo=timezone.utc))
        assert out.startswith("2026-01-01")

    def test_validated_action_rejected_for_member1(self):
        svc = make_service()
        with pytest.raises(ValueError):
            svc.build_event(document_id=VALID_ID, action=HistoryAction.VALIDATED)

    def test_deterministic_id_stable(self):
        svc = make_service()
        a = svc.deterministic_id("imported", VALID_ID, 1)
        b = svc.deterministic_id("imported", VALID_ID, 1)
        assert a == b


# ---------------------------------------------------------------------------
# Pending atomique (mocké)
# ---------------------------------------------------------------------------

class TestAtomicPending:
    def test_prepare_adds_pending_when_none(self):
        svc = make_service()
        event = sample_event(svc)
        fields = svc.prepare_atomic_fields({}, {"titre": "X"}, event)
        assert fields["_pending_history_event"]["event_id"] == event.event_id

    def test_prepare_refuses_to_overwrite_undrainable_pending(self):
        svc = make_service()
        doc = {"_pending_history_event": {"event_id": "old"}}
        event = sample_event(svc)
        with patch.object(svc, "drain_pending", return_value=False):
            with pytest.raises(HistoryWriteError):
                svc.prepare_atomic_fields(doc, {"titre": "X"}, event)

    def test_prepare_drains_existing_pending_first(self):
        svc = make_service()
        old = {"event_id": "old", "document_id": VALID_ID}
        doc = {"_pending_history_event": old}
        with patch.object(svc, "drain_pending", return_value=True) as drain:
            fields = svc.prepare_atomic_fields(doc, {}, sample_event(svc))
        drain.assert_called_once_with(old)
        assert fields["_pending_history_event"]["event_id"] != "old"

    def test_drain_inserts_event_and_clears_cas(self):
        db = MagicMock(spec=Database)
        store = {}
        db.__getitem__.side_effect = lambda n: store.setdefault(n, MagicMock())
        svc = HistoryService(db)
        event = sample_event(svc)
        assert svc.drain_pending(event.to_mongo(object_id=False)) is True
        inserted = store["document_history_events"].insert_one.call_args.args[0]
        assert inserted["event_id"] == event.event_id
        assert inserted["action"] == "field_corrected"
        unset_call = store["documents"].update_one.call_args
        assert unset_call.args[0]["_pending_history_event.event_id"] == event.event_id
        assert "$unset" in unset_call.args[1]

    def test_drain_field_corrected_also_writes_track_with_event_id(self):
        db = MagicMock(spec=Database)
        store = {}
        db.__getitem__.side_effect = lambda n: store.setdefault(n, MagicMock())
        svc = HistoryService(db)
        event = sample_event(svc)
        svc.drain_pending(event.to_mongo(object_id=False))
        track = store["document_verification_tracks"].insert_one.call_args.args[0]
        assert track["event_id"] == event.event_id
        assert track["field_name"] == "numero"
        assert track["changed_by"] == "user-1"

    def test_drain_failure_keeps_pending(self):
        db = MagicMock(spec=Database)
        store = {}
        db.__getitem__.side_effect = lambda n: store.setdefault(n, MagicMock())
        svc = HistoryService(db)
        svc.dao.insert_event = MagicMock(side_effect=RuntimeError("mongo down"))
        event = sample_event(svc)
        assert svc.drain_pending(event.to_mongo(object_id=False)) is False
        assert "documents" not in store or not store["documents"].update_one.called


# ---------------------------------------------------------------------------
# Enregistrement post-succès idempotent + outbox
# ---------------------------------------------------------------------------

class TestRecordAfterSuccess:
    def _svc_with_mock_dao(self):
        svc = make_service()
        svc.dao = MagicMock()
        return svc

    def test_success_first_try(self):
        svc = self._svc_with_mock_dao()
        svc.record_after_success(sample_event(svc))
        assert svc.dao.insert_event.call_count == 1
        svc.dao.insert_pending.assert_not_called()

    def test_retries_then_succeeds(self):
        svc = self._svc_with_mock_dao()
        svc.dao.insert_event.side_effect = [RuntimeError("x"), RuntimeError("y"), None]
        svc.record_after_success(sample_event(svc))
        assert svc.dao.insert_event.call_count == 3

    def test_exhausted_retries_fall_back_to_outbox(self):
        svc = self._svc_with_mock_dao()
        svc.dao.insert_event.side_effect = RuntimeError("down")
        svc.record_after_success(sample_event(svc))
        svc.dao.insert_pending.assert_called_once()

    def test_duplicate_is_idempotent_success(self):
        svc = self._svc_with_mock_dao()
        svc.dao.insert_event.side_effect = DuplicateKeyError("dup")
        svc.record_after_success(sample_event(svc))  # ne lève pas
        svc.dao.insert_pending.assert_not_called()

    def test_total_failure_raises_not_silent(self):
        svc = self._svc_with_mock_dao()
        svc.dao.insert_event.side_effect = RuntimeError("down")
        svc.dao.insert_pending.side_effect = RuntimeError("down too")
        with pytest.raises(HistoryWriteError):
            svc.record_after_success(sample_event(svc))

    def test_drain_outbox_transfers_and_purges(self):
        svc = self._svc_with_mock_dao()
        svc.dao.list_pending.return_value = [
            {"event_id": "e1"}, {"event_id": "e2"},
        ]
        assert svc.drain_outbox() == 2
        assert svc.dao.delete_pending.call_count == 2


# ---------------------------------------------------------------------------
# Intégration DocumentService (mockée)
# ---------------------------------------------------------------------------

class TestDocumentServiceHistory:
    def _cat_doc(self, env, metadata):
        cat = seed_category(env)
        return seed_document(
            env, category_id=str(cat["_id"]), metadata=metadata
        )

    def test_failed_update_produces_no_success_event(self):
        """Défaut d'ordre corrigé : échec métier ⇒ ni track ni événement."""
        env = self.env
        base = self._cat_doc(env, {})
        simulate_mongo_update(env, base)
        env.docs.update_one.side_effect = RuntimeError("mongo down")
        with pytest.raises(RuntimeError):
            DocumentService().corriger_champ_obligatoire(
                VALID_ID, "numero", "F-42", corrected_by="user-1"
            )
        env.tracks.insert_one.assert_not_called()
        env.events.insert_one.assert_not_called()

    @pytest.fixture(autouse=True)
    def _env(self, env):
        self.env = env

    def test_correction_writes_pending_atomically_then_event_and_track(self):
        base = self._cat_doc(self.env, {})
        simulate_mongo_update(self.env, base)
        r = DocumentService().corriger_champ_obligatoire(
            VALID_ID, "numero", "F-42", corrected_by="user-1"
        )
        assert r.changed is True
        sets = business_sets(self.env)
        assert sets[0]["metadata"]["numero"] == "F-42"
        assert "_pending_history_event" in sets[0]
        event_doc = self.env.events.insert_one.call_args.args[0]
        assert event_doc["action"] == "field_corrected"
        assert event_doc["event_id"] == sets[0]["_pending_history_event"]["event_id"]
        track = self.env.tracks.insert_one.call_args.args[0]
        assert track["event_id"] == event_doc["event_id"]

    def test_correction_no_change_no_event(self):
        self._cat_doc(self.env, {"numero": "F-1"})
        r = DocumentService().corriger_champ_obligatoire(
            VALID_ID, "numero", "F-1", corrected_by="user-1"
        )
        assert r.changed is False
        self.env.events.insert_one.assert_not_called()
        self.env.tracks.insert_one.assert_not_called()
        self.env.docs.update_one.assert_not_called()

    def test_update_no_change_no_event_no_pending(self):
        base = seed_document(self.env)
        simulate_mongo_update(self.env, base)
        DocumentService().update_document(
            VALID_ID,
            DocumentUpdate(titre="Facture fournisseur"),
            updated_by="admin-1",
            viewer_id="admin-1",
            is_admin=True,
        )
        self.env.events.insert_one.assert_not_called()
        for s in business_sets(self.env):
            assert "_pending_history_event" not in s

    def test_update_change_emits_event_with_diff(self):
        base = seed_document(self.env, metadata={"projet": "A"})
        simulate_mongo_update(self.env, base)
        DocumentService().update_document(
            VALID_ID,
            DocumentUpdate(titre="Nouveau titre", metadata={"projet": "B"}),
            updated_by="admin-1",
            viewer_id="admin-1",
            is_admin=True,
        )
        event_doc = self.env.events.insert_one.call_args.args[0]
        assert event_doc["action"] == "metadata_updated"
        assert event_doc["changes"]["titre"] == {
            "previous": "Facture fournisseur", "new": "Nouveau titre"}
        assert event_doc["changes"]["metadata.projet"] == {
            "previous": "A", "new": "B"}

    def test_delete_refused_when_pending_undrainable(self):
        doc = seed_document(
            self.env,
            _pending_history_event={
                "event_id": "stuck", "document_id": VALID_ID,
                "action": "field_corrected",
            },
        )
        service = DocumentService()
        service._history_service = HistoryService(self.env.db)
        with patch.object(
            service._history_service, "drain_pending", return_value=False
        ):
            with pytest.raises(HistoryWriteError):
                service.delete_document(
                    VALID_ID, deleted_by="admin-1",
                    viewer_id="admin-1", is_admin=True,
                )
        self.env.docs.update_one.assert_not_called()

    def test_verify_unchanged_status_no_event(self):
        cat = seed_category(self.env)
        base = seed_document(
            self.env, category_id=str(cat["_id"]),
            metadata={"numero": "F-1"}, statut_verification="complet",
        )
        base["human_review"] = {
            "category_id": str(cat["_id"]),
            "category_revision": 0,
            "current_version": base["current_version"],
            "metadata_revision": 0,
        }
        simulate_mongo_update(self.env, base)
        r = DocumentService().verify_document_metadata(
            VALID_ID, viewer_id="user-1", is_admin=False
        )
        assert r.statut_verification == "complet"
        self.env.events.insert_one.assert_not_called()


class TestStartupReconciliation:
    """Le balayage de démarrage est bien relié au cycle de vie FastAPI."""

    def test_lifespan_runs_reconcile_all_pending(self):
        with patch("app.main.HistoryService") as mock_svc_cls:
            mock_svc_cls.return_value.reconcile_all_pending.return_value = 0
            with TestClient(fastapi_app) as client:
                assert client.get("/").status_code == 200
            mock_svc_cls.return_value.reconcile_all_pending.assert_called_once()

    def test_lifespan_survives_reconciliation_failure(self):
        with patch("app.main.HistoryService") as mock_svc_cls:
            mock_svc_cls.return_value.reconcile_all_pending.side_effect = (
                RuntimeError("mongo down")
            )
            with TestClient(fastapi_app) as client:
                assert client.get("/").status_code == 200


class TestConcurrencyCas:
    def test_dao_cas_returns_none_when_matched_zero(self):
        coll = MagicMock()
        coll.update_one.return_value = SimpleNamespace(matched_count=0)
        db = MagicMock()
        db.__getitem__.return_value = coll
        dao = DocumentDAO(db)
        assert dao.update_if_no_pending(VALID_ID, {"titre": "X"}) is None
        filter_arg = coll.update_one.call_args.args[0]
        assert filter_arg["_pending_history_event"] == {"$exists": False}

    def test_service_race_refused_without_event(self):
        """Course perdue (CAS matched=0) : HistoryWriteError, et l'événement
        de l'opération perdante n'est jamais matérialisé (aucune valeur
        ``previous`` erronée ne peut être enregistrée)."""
        cat = seed_category(self.env)
        base = seed_document(
            self.env, category_id=str(cat["_id"]), metadata={}
        )
        simulate_mongo_update(self.env, base)
        # CAS perdue : le filtre pending-exists ne matche rien.
        self.env.docs.update_one.side_effect = (
            lambda *a, **k: SimpleNamespace(matched_count=0)
        )
        with pytest.raises(HistoryWriteError):
            DocumentService().corriger_champ_obligatoire(
                VALID_ID, "numero", "F-42", corrected_by="user-1"
            )
        self.env.events.insert_one.assert_not_called()
        self.env.tracks.insert_one.assert_not_called()

    def test_client_retry_after_success_is_idempotent(self):
        """Rejeu client après succès : changed=False, aucun doublon
        d'événement/track (l'opération métier n'est pas répétée)."""
        cat = seed_category(self.env)
        base = seed_document(self.env, category_id=str(cat["_id"]), metadata={})
        simulate_mongo_update(self.env, base)
        svc = DocumentService()
        first = svc.corriger_champ_obligatoire(
            VALID_ID, "numero", "F-42", corrected_by="user-1"
        )
        assert first.changed is True
        events_after_first = self.env.events.insert_one.call_count
        tracks_after_first = self.env.tracks.insert_one.call_count
        second = svc.corriger_champ_obligatoire(
            VALID_ID, "numero", "F-42", corrected_by="user-1"
        )
        assert second.changed is False
        assert self.env.events.insert_one.call_count == events_after_first
        assert self.env.tracks.insert_one.call_count == tracks_after_first

    @pytest.fixture(autouse=True)
    def _env(self, env):
        self.env = env


class TestNoLeak:
    def test_pending_event_not_exposed_in_document_model(self):
        doc = seed_document(
            _NullEnv(),
            _pending_history_event={"event_id": "x", "api_key": "should-not-leak"},
        )
        model = Document.from_mongo(doc)
        assert "_pending_history_event" not in vars(model)
        assert "should-not-leak" not in str(vars(model))

    def test_event_sanitizes_secrets(self):
        svc = make_service()
        event = svc.build_event(
            document_id=VALID_ID,
            action=HistoryAction.METADATA_UPDATED,
            actor_id="user-1",
            changes={"titre": {"previous": "a", "new": "b"}},
            extras={"api_key": "sk-secret", "note": "ok"},
        )
        dumped = event.to_mongo()
        assert "api_key" not in dumped["extras"]
        assert "sk-secret" not in str(dumped)


class _NullEnv:
    """Seed minimal sans fixture (find_one capturé par seed_document)."""

    def __init__(self):
        self.docs = MagicMock()


# ---------------------------------------------------------------------------
# Intégration Mongo réelle (opt-in via SMARTGED_HISTORY_MONGO_URL)
# ---------------------------------------------------------------------------

MONGO_URL = os.environ.get("SMARTGED_HISTORY_MONGO_URL")
TEST_DB = os.environ.get("SMARTGED_HISTORY_TEST_DB", "smartged_trace_test")


@pytest.mark.skipif(
    not MONGO_URL, reason="SMARTGED_HISTORY_MONGO_URL non défini (Mongo isolé requis)"
)
class TestMongoIntegration:
    @pytest.fixture(autouse=True)
    def _db(self):
        assert "test" in TEST_DB, "base jetable uniquement"
        from app.core.database import _ensure_indexes

        self.client = MongoClient(MONGO_URL, serverSelectionTimeoutMS=3000)
        self.db = self.client[TEST_DB]
        try:
            self.db.command("ping")
        except Exception:
            pytest.skip("Mongo de test injoignable")
        self.client.drop_database(TEST_DB)
        _ensure_indexes(self.db)
        self.doc_id = ObjectId()
        self.db["documents"].insert_one({
            "_id": self.doc_id, "titre": "Doc trace", "statut": "actif",
            "statut_verification": "non_verifie", "current_version": 1,
            "metadata": {}, "owner_id": "user-1",
        })
        yield
        self.client.drop_database(TEST_DB)
        self.client.close()

    def _svc(self):
        return HistoryService(self.db)

    def test_atomic_pending_lifecycle(self):
        svc = self._svc()
        from app.modules.documents.dao import DocumentDAO

        doc = self.db["documents"].find_one({"_id": self.doc_id})
        event = svc.build_event(
            document_id=str(self.doc_id),
            action=HistoryAction.FIELD_CORRECTED,
            actor_id="user-1",
            document_version=1,
            field_name="numero",
            previous_value=None,
            new_value="F-1",
        )
        fields = svc.prepare_atomic_fields(
            doc, {"metadata": {"numero": "F-1"}}, event
        )
        DocumentDAO(self.db).update(str(self.doc_id), fields)
        stored = self.db["documents"].find_one({"_id": self.doc_id})
        assert stored["_pending_history_event"]["event_id"] == event.event_id
        assert svc.drain_event(event) is True
        stored = self.db["documents"].find_one({"_id": self.doc_id})
        assert "_pending_history_event" not in stored
        events = svc.list_events(str(self.doc_id))
        assert [e.event_id for e in events] == [event.event_id]
        assert events[0].outcome == "success"

    def test_crash_recovery_preserves_outcome(self):
        svc = self._svc()
        from app.modules.documents.dao import DocumentDAO

        doc = self.db["documents"].find_one({"_id": self.doc_id})
        event = svc.build_event(
            document_id=str(self.doc_id),
            action=HistoryAction.FIELD_CORRECTED,
            actor_id="user-1", field_name="numero",
            previous_value=None, new_value="F-9",
        )
        fields = svc.prepare_atomic_fields(
            doc, {"metadata": {"numero": "F-9"}}, event
        )
        DocumentDAO(self.db).update(str(self.doc_id), fields)
        # « crash » : pas de drain. Relecture + réconciliation.
        reread = self.db["documents"].find_one({"_id": self.doc_id})
        assert svc.reconcile_document(reread) is True
        events = svc.list_events(str(self.doc_id))
        assert len(events) == 1 and events[0].outcome == "success"
        assert events[0].new_value == "F-9"
        tracks = list(self.db["document_verification_tracks"].find())
        assert len(tracks) == 1 and tracks[0]["event_id"] == event.event_id

    def test_concurrent_pending_not_overwritten(self):
        svc = self._svc()
        from app.modules.documents.dao import DocumentDAO

        doc = self.db["documents"].find_one({"_id": self.doc_id})
        ev_a = svc.build_event(
            document_id=str(self.doc_id), action=HistoryAction.METADATA_UPDATED,
            actor_id="user-1", changes={"titre": {"previous": "Doc trace", "new": "A"}},
        )
        fields_a = svc.prepare_atomic_fields(doc, {"titre": "A"}, ev_a)
        DocumentDAO(self.db).update(str(self.doc_id), fields_a)
        # Deuxième écrivain : prepare doit drainer A avant d'écrire B.
        doc2 = self.db["documents"].find_one({"_id": self.doc_id})
        ev_b = svc.build_event(
            document_id=str(self.doc_id), action=HistoryAction.METADATA_UPDATED,
            actor_id="user-2", changes={"titre": {"previous": "A", "new": "B"}},
        )
        fields_b = svc.prepare_atomic_fields(doc2, {"titre": "B"}, ev_b)
        DocumentDAO(self.db).update(str(self.doc_id), fields_b)
        svc.drain_event(ev_b)
        actions = [e.event_id for e in svc.list_events(str(self.doc_id))]
        assert actions == [ev_a.event_id, ev_b.event_id]

    def test_idempotent_double_drain(self):
        svc = self._svc()
        event = svc.build_event(
            document_id=str(self.doc_id),
            action=HistoryAction.FIELD_CORRECTED,
            actor_id="user-1", field_name="numero",
            previous_value=None, new_value="F-1",
        )
        pending = event.to_mongo(object_id=False)
        assert svc.drain_pending(pending) is True
        assert svc.drain_pending(pending) is True
        assert self.db["document_history_events"].count_documents(
            {"event_id": event.event_id}) == 1
        assert self.db["document_verification_tracks"].count_documents(
            {"event_id": event.event_id}) == 1

    def test_legacy_history_preserved_without_duplicates(self):
        svc = self._svc()
        # Enregistrements préexistants (avant document_history_events)
        self.db["document_verification_tracks"].insert_one({
            "document_id": self.doc_id, "field_name": "numero",
            "old_value": None, "new_value": "LEGACY-1",
            "changed_by": "user-legacy",
            "date_creation": datetime.now(timezone.utc),
        })
        self.db["document_versions"].insert_one({
            "document_id": self.doc_id, "version": 1,
            "file_id": ObjectId(), "filename": "legacy.pdf",
            "content_type": "application/pdf", "size": 10, "sha256": "x",
            "commentaire": None, "uploaded_by": "user-legacy",
            "date_creation": datetime.now(timezone.utc),
        })
        event = svc.build_event(
            document_id=str(self.doc_id),
            action=HistoryAction.FIELD_CORRECTED,
            actor_id="user-1", field_name="numero",
            previous_value="LEGACY-1", new_value="NEW-2",
        )
        svc.record_after_success(event)
        events = svc.list_events(str(self.doc_id))
        # Timeline = uniquement les nouveaux événements, sans doublon des pistes legacy.
        assert [e.event_id for e in events] == [event.event_id]
        assert self.db["document_verification_tracks"].count_documents(
            {"field_name": "numero"}) == 1  # legacy inchangé, pas de copie
        assert self.db["document_versions"].count_documents(
            {"document_id": self.doc_id}) == 1

    def test_outbox_drain(self):
        svc = self._svc()
        event = svc.build_event(
            document_id=str(self.doc_id),
            action=HistoryAction.IMPORTED,
            actor_id="user-1", document_version=1,
        )
        svc.dao.insert_pending(event.to_mongo())
        assert svc.drain_outbox() == 1
        assert self.db["document_history_pending"].count_documents({}) == 0
        assert len(svc.list_events(str(self.doc_id))) == 1
