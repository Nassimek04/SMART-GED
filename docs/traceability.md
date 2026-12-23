# Global Document Traceability

## Architecture

Centralized, append-only history in `document_history_events`, written
by `HistoryService` (`backend/app/modules/documents/history.py`).
Existing detail stores are preserved and linked, never duplicated:
`document_versions` (file history), `document_verification_tracks`
(per-field correction ledger), `document_analyses` (current analysis
per version). The timeline has exactly one source:
`document_history_events`; Member 2's consultation UI reads it and
drills into the detail stores via `(document_id, document_version)`
and the shared `event_id` (also stored on each new verification
track). Records created before this collection existed remain fully
accessible in their original collections — no backfill.

## UML mapping (`HistoriqueModification`)

| UML | Implementation |
|---|---|
| id | `event_id` (unique index) |
| document_id | `document_id` |
| version | `document_version` |
| acteur | `actor_id` |
| action | `HistoryAction` enum (incl. `validated`, **reserved for Member 2** — Member 1 emitters reject it) |
| date | `date_creation` (UTC) |
| anciennes/nouvelles valeurs | `previous_value` / `new_value` / `changes` (per-field diffs, sanitized: truncated, secret keys dropped, binaries omitted) |
| résultat | `outcome` (`success`/`failed`) |
| `enregistrer()` | `HistoryService` (this module) |
| `consulter()` | Member 2 — read contract: `HistoryEventResponse` schema + `HistoryService.list_events` |

## Recorded operations

Import, metadata/category update (per-field diff, no-op ⇒ no event),
new version, version restoration (structured `restored_from_version`),
verification start/completion (status transitions only), manual field
correction, logical deletion, analysis completed/failed,
suggestion applied. Definitive validation is **not** implemented
here; its `validated` action is reserved in the enum/contract.

## Consistency guarantees (actual, standalone MongoDB)

- **Mono-document operations** (correction, update, verification
  status, deletion): business fields and the pending event are written
  in **one atomic `update_one`** (`_pending_history_event`), then
  drained to `document_history_events`. This fixes the former
  correction ordering defect: a failed document update produces no
  successful event. A crash between write and drain leaves a
  recoverable pending event; reconciliation materializes it with its
  **original outcome preserved** (business writes are never replayed).
- **Concurrency**: a pending event is never overwritten — the next
  operation drains it first; the business write itself is a
  compare-and-swap (`update_if_no_pending`: filter requires no pending
  field). If a concurrent writer wins the CAS, the losing operation is
  refused (`HistoryWriteError`, HTTP 503) **before** applying anything,
  so recorded `previous` values always come from the state the winning
  write actually replaced. Clearing is also CAS on `event_id`.
- **Startup reconciliation**: the FastAPI lifespan runs
  `reconcile_all_pending()` (outbox + embedded pendings sweep) at
  startup, best-effort (logged, never blocks boot). Lazy draining on
  next touch of each document remains as a second path.
- **Client retries**: history retries never replay business writes.
  A client retry after a refusal (503 before write) is safe; after a
  successful correction, the no-change guard makes the retry a no-op
  with no duplicate event. For multi-write operations (import, new
  version) a retry after a post-success traceability failure can
  repeat the *business* operation (pre-existing upload semantics, no
  idempotency key on those endpoints) — events stay unique per
  `(document, version)`, but upload-level idempotence is out of scope.
- **Multi-write operations** (import, add version, restore, analysis):
  event recorded after success with the same `event_id` across bounded
  retries (unique index ⇒ idempotent), falling back to the
  `document_history_pending` outbox; total failure raises
  `HistoryWriteError` — never a silent loss.
- **Not claimed**: multi-document transactions. That requires a
  replica set (optional future deployment); guarantees above are the
  tested scope.

## Remaining limitations (standalone MongoDB)

- Multi-document operations (import = GridFS+document+version;
  new version/restore = version+document) are compensation-based, as
  before: the history event records the completed outcome after the
  fact (idempotent insert + outbox + loud failure), but business and
  history writes are not atomic across collections. A crash in that
  window can leave the business result in place with its event only
  in the outbox (recovered by the startup sweep) — or, if the outbox
  write also fails, a surfaced 503 (`HistoryWriteError`) although the
  business operation already succeeded. No silent loss, no atomicity.
- Upload/new-version endpoints have no client idempotency key:
  retrying them after a post-success traceability failure repeats the
  business operation (new document/version), same as before this
  feature. Events themselves remain unique per `(document, version)`.
- Startup sweep covers at most 100 embedded pendings per boot
  (plus lazy per-document draining thereafter).
- Analysis events rely on the existing single-record upsert;
  repeated analysis runs each append an event while the analysis
  record itself keeps only the latest state (by design).

## Groq compatibility (future milestone, not implemented here)

Event fields are ready: `provider` (`groq`/`deterministic`/`manual`/
`system`), `model_id`, `analysis_outcome` (`success`/`failed`/
`fallback`), `confidence`, `suggestion_id`, `human_decision`
(`accepted`/`corrected`/`rejected`). Deterministic NLP events already
flow through these fields (`provider="deterministic"`). The Groq API
key, authorization headers and document content are never stored in
history; values are sanitized at write time. AI suggestions remain
distinct from confirmed metadata until a human applies/corrects them
(`suggestion_applied` events record that decision).

## Security

Append-only DAO (no update/delete of materialized events; only the
outbox is purged after transfer). Reads for consultation must reuse
the existing document-visibility rules (`_load_visible`: owner or
ADMIN, others 404) — that enforcement belongs to Member 2's read
endpoint, which consumes `HistoryEventResponse`. No passwords, JWTs,
API keys or file contents are ever written to history.

## Tests

`backend/tests/test_documents_history.py` — sanitization, pending
atomicity/refusal, drain + track linkage, ordering-defect regression
(failed update ⇒ no event/track), idempotent retries/outbox,
no-op suppression, plus real-Mongo integration (atomic lifecycle,
crash recovery, concurrent-pending, double-drain idempotence,
outbox) gated by `SMARTGED_HISTORY_MONGO_URL` against a disposable
`smartged_trace_test` database.
