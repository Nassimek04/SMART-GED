# Category revisions and definitive review

This protocol uses single-document conditional writes on standalone MongoDB.
All application writers must run the same protocol. An older application
instance or a direct database edit can bypass its guarantees.

1. A category-dependent decision acquires a durable permit on each relevant
   category, in sorted order. The permit records the document and its observed
   metadata revision. The decision writes only against that revision.
2. An administrative change to requirements or activation stages the new
   definition with a token and a higher revision. This conditional category
   write blocks new decisions and competing edits with HTTP 409; existing
   permits can finish under the old definition. Unrelated categories remain
   available. The pending change does not expire.
3. If a permit expires, recovery marks it as recovering, conditionally advances
   the recorded document revision, then clears only that permit's token. A
   crashed recovery can repeat these steps. An expired permit alone never
   authorizes a new decision: the previous writer must first be fenced.
4. The worker processes bounded batches. Each document write checks the
   observed version, revision, category, and decision state. It preserves
   metadata and rejections, invalidates approvals and review stamps, and
   writes the reassessment event through the existing history outbox. The
   assessed revision is the durable progress marker. Publication of the new
   category definition requires the same pending token, no permit, and an
   empty outstanding batch. Reassignment is gated; new imports may arrive
   during the scan because they carry neither a review nor an approval.

Completeness is distinct from human review. An approval requires current
complete metadata and a review for the exact category revision, file version,
and metadata revision. Legacy unstamped complete reviews retain their meaning
only before the first category revision. Automatic processing never approves.

## Managed analysis retries

`POST /documents/{id}/analysis` accepts an optional `Idempotency-Key` of at
most 128 characters. On managed documents, a key is scoped to the actor,
document, and active file version. A repeated key or a request during active
processing returns HTTP 409; clients can read the current analysis status with
`GET`. Use a fresh key for an intentional rerun. An unkeyed request can start a
new generation after the previous one ends. The legacy synchronous analysis
path does not implement this keyed contract.

## Safe cleanup of unpublished results (future maintenance)

Do not apply a TTL index to the staged-result collection. Age and absence from
the current pointer cannot prove a result was never published: a subsequent
retry can replace that pointer. Before enabling deletion, persist a publication
certificate for each result in the same atomic document update that makes it
visible. Keep certificates independently of later pointer changes.

An incremental sweeper can scan old stages in bounded, indexed keyset batches
and persist its cursor. Preserve any certified or referenced result and any
stage whose token still owns an active generation. For each other candidate,
require authoritative evidence that its generation/token has been irreversibly
replaced or fenced, then delete by immutable stage ID. Never infer fencing
from age or a client clock. Preserve older uncertified stages and those whose
owning document is unavailable when prior publication cannot be ruled out.
No deletion job is enabled in Phase 3.
