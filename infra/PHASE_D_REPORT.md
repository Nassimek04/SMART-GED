# Phase D implementation report

Implementation is complete for review. No commit, push or pull request was made.
The original checkout, current preview and historical recovery sources remain preserved.

## Workspace and scope

- Permanent workspace: the local `SMARTGED-codex` checkout (path withheld from Git).
- Branch: `feature/persistent-development-infrastructure`.
- HEAD and verified `origin/develop`: `4dadb736f8650f94c9273153b452bef1d0933055`.
- All changes are new infrastructure files under `infra/`. Existing application source,
  architecture, green/teal UI and legacy Compose configuration are unchanged.
- No scanner, preview, migration or other product features were implemented.

## Running environments

| Environment | Compose project | Database | Persistent external volume | Localhost web / API / Mongo ports |
|---|---|---|---|---|
| Development | smartgeddev | smartged_dev | smartged_dev_mongo_data_v1 | 18330 / 18130 / 27117 |
| Demonstration | smartgeddemo | smartged_demo | smartged_demo_mongo_data_v1 | 18331 / 18131 / 27118 |
| Synthetic tests | smartgedtest_<unique run> | smartged_test_<run> | smartged_test_<run>_mongo_data_v1 | unique high ports |
| Restore checks | smartged_restore_<unique run> | source names inside isolated instance | unique restore volume | unique Mongo high port |

Development and demo are healthy. All host bindings use `127.0.0.1`. They own
separate networks, MongoDB instances and volumes. New networks use explicit /28
subnets from 10.247.0.0/16 after excluding existing Docker subnets and current
Windows routes, under an allocation lock. Previously created owned networks retain
their existing subnets; no network was removed to resolve default-pool exhaustion. Each MongoDB is an authenticated
single-node `rs0` replica set. Test stacks and restore checks are stopped after
verification; their volumes, artifacts and failed attempts are preserved.

The setup wrapper explicitly initializes named external volumes and refuses to
adopt pre-existing storage. It rejects foreign/stopped volume owners, multiple
running owners, foreign project services, remote Docker engines and historical
database names. There are no volume deletion or prune operations in the tooling.

`DATABASE_NAME` is explicit. Runtime secret files supply the encoded `MONGODB_URL`,
JWT and Groq settings to the existing application. The application identity has
read/write access only to its own database. Secrets remain outside Git with private
NTFS permissions and are never passed as Docker build arguments.

Groq is securely configured and enabled for development through the existing
provider with `openai/gpt-oss-20b`. Demo and automated tests keep Groq disabled.
No live Groq request was made in Phase D. No recovered or synthetic E2E records
were imported into development or demo; both start with empty application collections.
No application login account was created.

Images carry the full parent Git revision, source fingerprint and dirty-worktree
flag. They accurately describe an uncommitted implementation rather than implying
that the new files are already part of the integration baseline.

## Backup and restoration implementation

- Full-instance `mongodump --archive --gzip --oplog` on the dedicated replica set,
  including GridFS files/chunks and MongoDB users/roles.
- Quiet-window source snapshots before and after the dump must match. Changes
  cause a failed/unverified backup; retry during a quiet interval.
- Streaming AES-256-GCM encryption with a random per-archive key wrapped by
  RSA-3072/OAEP-SHA256. No plaintext archive is written to host disk.
- Timestamped encrypted archives outside Git and Docker volumes, with SHA-256
  verification and a separate manifest and integrity sidecar.
- Recovery private key is encrypted. Its passphrase is protected by current-user
  Windows DPAPI in a separate private credential directory.
- Every successful backup is independently decrypted/authenticated and restored
  with oplog replay into a fresh uniquely named MongoDB instance and volume.
  There is no existing-target or in-place restore option.
- Restore rejects existing application databases, authentication users, unexpected
  system collections, sessions or compatibility metadata. Only the exact empty
  MongoDB 7 bootstrap records are allowed.
- Success requires matching BSON hashes, counts, collection options, indexes,
  authentication definitions and exact GridFS binary lengths, hashes and chunk
  sequences. Orphan chunks are rejected.
- Newly created restore containers are stopped afterward. Original and permanent
  development databases are never restoration targets.
- Retention defaults: 35 days minimum, seven daily/four weekly/six monthly
  generations; newest verified backup always retained. Retention is configurable
  and produces review candidates. Automatic deletion is disabled. Historical
  recovery sources and unverified artifacts are never expiration candidates.

Archive directory: `%USERPROFILE%\Documents\SmartGED-encrypted-backups`.
Private configuration: `%LOCALAPPDATA%\SmartGED\infrastructure-v1`.
Recovery credentials: `%APPDATA%\SmartGED-recovery-credentials`.

Windows daily tasks are registered for development at 02:00 and demo at 02:30 in
Morocco Standard Time. They skip overlap, run when available including on battery,
require the logged-on user and Docker Desktop, and have a four-hour task limit.
Dump/restore streaming clients also have a 15-minute deadline.
Both tasks completed with task result 0 and verified restores. A simultaneous manual trigger initially failed for development while demo completed; the development retry succeeded. Scheduled times are staggered to avoid allocation-lock overlap.
Failure produces a nonzero exit and a private `last-scheduled-backup.json` status.
The status command flags a verified backup older than 26 hours.

## Verification results

- 34 targeted infrastructure tests passed. The full regression suite was not run.
- Live synthetic verification passed all eight checks: seeded GridFS; persistence
  across Mongo restart; persistence across Mongo container recreation; persistence
  across application image rebuild; encrypted backup/exact isolated restore;
  environment storage independence; secret scanning; existing-resource preservation.
- Final fixtures use current application collections and include one user, one
  account, one category, one document with metadata, two versions, an analysis and
  history event. Two GridFS files total 1,498,576 bytes in seven chunks.
- Binary SHA-256 values are `fbbab289f7f94b25736c58be46a994c441fd02552cc6022352e3d86d2fab7c83`
  (1,048,576 bytes) and `bfa2edb311e2ca14a1b7a0206d19f327f7243bf0502eaf4a12569ed1490de27d`
  (450,000 bytes). Both match after restoration.
- The restored lifecycle was additionally checked with the unchanged application
  resolver and resolves to `VALIDE`.
- Development/demo manual backups and scheduled backups independently restored
  successfully. These source databases contain empty application collections and
  initialized MongoDB authentication identities; the synthetic fixture proves
  non-empty record and GridFS preservation.
- Actual configured dev/demo secrets, including Groq, were absent from Git-visible
  files, Docker configuration/history/logs and four exported application images.
  The synthetic harness also scans its generated secrets. This covers the new
  infrastructure, not a claim about every historical artifact or arbitrary secret.
- Both new API health endpoints returned HTTP 200. Test data was absent from
  development/demo; actual mounted volume names differed.
- All pre-existing container configurations, volumes, protected SmartGED runtimes
  and available historical/preview MongoDB content hashes matched during the live
  harness. Unrelated autonomous container restarts are excluded from the SmartGED
  runtime comparison; unrelated configurations/storage are still protected.
- Original HEAD, branch, status, 133 recorded file hashes, all original refs/stashes
  and 13 original worktrees are preserved. There are now 14 worktrees including
  the previously approved Codex worktree.
- Both native Mongo sources and all four pristine/inspection copies match their
  recorded checksums: 132 files per dbpath tree and 89 per dbpath27017 tree.

Initial failed test attempts were preserved. One exposed an incorrect readiness
option name; another exposed legitimate bootstrap system collections in the empty-
target guard. Readiness, empty-target, runtime-port comparison and null IPAM handling were
corrected with targeted checks. Default Docker network-pool exhaustion was resolved
with explicit small-subnet allocation; all existing networks were preserved. Internal Docker
networks suppressed published host ports on this engine, so the final configuration
uses separate bridge networks with explicit loopback bindings.

## Changed-file summary

| Files under infra/ | Purpose |
|---|---|
| compose.yml, backend.Dockerfile | Dedicated stacks, image labels and application runtime adapter |
| mongo-entrypoint.sh, mongo-health.js, bootstrap.js | Authenticated replica-set initialization/readiness and scoped users |
| runtime_entrypoint.py | Runtime mounted secrets mapped to existing application settings |
| safety.py, infrastructure.py | Environment allowlist, volume ownership, locking and operator CLI |
| backup.py, backup_crypto.py | Full encrypted backups, isolated restoration, integrity checks and retention plans |
| verification.py, tests/test_infrastructure.py | Protection guards, image scanning and targeted validation |
| run-backup.ps1, register-backup-task.ps1 | Scheduled backup execution and failure/status reporting |
| requirements.txt, .gitignore | Pinned host tooling dependencies and cache exclusions |
| README.md, PHASE_D_REPORT.md | Setup, operations, isolation diagram and this implementation report |

See [operations documentation](README.md) for the environment isolation diagram,
exact setup/backup/restore/status commands and recovery procedures.

## Remaining risks and limitations

1. Backups and credentials are on this workstation. Off-device encrypted archive
   replication, portable offline key/passphrase escrow and restoration on a second
   machine remain unverified. DPAPI files alone cannot recover after Windows profile
   loss. Complete escrow before treating this as disaster-recovery coverage.
2. Scheduling requires a logged-on user, Docker Desktop and an available machine.
   Local failure files and task exit codes are implemented; external alerts and a
   continuously available backup service are not. 24-hour RPO and 60-minute RTO
   are objectives, not proven disaster-recovery guarantees.
3. A single-node replica set provides oplog-based consistency, not high availability.
   Backups conservatively fail under source writes, DDL or schema changes rather
   than making an unsupported consistency claim. Views/unsupported collection types
   require a separately reviewed strategy.
4. Archives are encrypted; live Mongo volumes and retained restore volumes contain
   plaintext database files. Host/Docker administrators are trusted. Restore servers
   temporarily run without auth on loopback and their dedicated network, then stop.
5. Retained failed tests, restore volumes and review-only retention consume disk.
   Nothing was deleted. Review storage and network capacity separately. New networks
   avoid current routes; a future VPN that claims their pool requires routing review.
6. Groq wiring and secure configuration were verified; fresh live inference was not
   tested. Any future real-document external processing needs the appropriate data
   handling decision. Existing provider/fallback behavior is unchanged.
7. MongoDB is digest-pinned. Application base images and dependency resolution retain
   the existing project's approach; complete reproducible dependency locking remains
   a separate change. Review and commit before treating dirty build labels as a
   released revision.

## Review decision

Implementation remains uncommitted on the dedicated feature branch. Review this
report, infrastructure and private verification evidence before authorizing a commit,
push or pull request. No deployment, migration or historical restoration is pending
or automatic.

## Verification evidence

Final synthetic run: `test_735e989c6d86`. Private sanitized evidence is preserved outside Git in a local private evidence directory. The final synthetic result, restored lifecycle/record checks, backup manifests, scheduled-task outcomes, secret scans and preservation checks are inventoried there. Recovery keys and secret files are excluded.
