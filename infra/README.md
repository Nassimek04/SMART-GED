# Permanent SmartGED development infrastructure

Operate from the permanent Codex worktree. This stack is separate from the legacy
root Compose file and the running preview. Application routes, business code,
green/teal UI and document architecture are unchanged.

## Environments and isolation

| Purpose | Compose project | Database | External data volume | Loopback ports: web / API / Mongo |
|---|---|---|---|---|
| Development | smartgeddev | smartged_dev | smartged_dev_mongo_data_v1 | 18330 / 18130 / 27117 |
| Demonstration | smartgeddemo | smartged_demo | smartged_demo_mongo_data_v1 | 18331 / 18131 / 27118 |
| Synthetic verification | smartgedtest_<run> | smartged_test_<run> | smartged_test_<run>_mongo_data_v1 | fresh high ports |
| Restore verification | smartged_restore_<unique> | original names inside a fresh instance | smartged_restore_<unique>_data | fresh Mongo high port |

Each instance owns separate external bridge networks and a persistent volume.
The wrapper creates new networks using unused /28 subnets from 10.247.0.0/16,
excluding existing Docker subnets and current Windows LAN/VPN/WSL routes.
A global allocation lock prevents concurrent selection. Existing owned networks
retain their original subnets. Networks are preserved, never pruned. If a future
VPN claims the reserved pool, review routing and allocation before starting it.
The small explicit subnets avoid exhausting Docker's default /16 network pools. All host
bindings explicitly use 127.0.0.1. Networks are separate bridges rather than
Docker internal networks: the tested engine suppresses published ports on an
internal network. Restore networks have no application containers. Host and
Docker administrators remain trusted.

~~~mermaid
flowchart LR
  Browser[Local browser] --> DevWeb[Development web :18330]
  DevWeb --> DevAPI[Development API :18130]
  DevAPI --> DevDB[(smartged_dev / Mongo :27117)]
  DevDB --- DevVol[External development volume]
  DemoWeb[Demo web :18331] --> DemoAPI[Demo API :18131]
  DemoAPI --> DemoDB[(smartged_demo / Mongo :27118)]
  DemoDB --- DemoVol[External demo volume]
  TestAPI[Synthetic test application] --> TestDB[(Run-specific Mongo)]
  TestDB --- TestVol[Run-specific external test volume]
  DevDB --> Dump[Full archive and oplog]
  Dump --> Encrypt[AES-256-GCM / RSA-wrapped key]
  Encrypt --> Archives[Encrypted archives outside Git and Docker]
  Keys[Separate recovery credentials] --> Restore[Fresh isolated restoration]
  Archives --> Restore
  Restore --> RestoreDB[(New restore volume)]
  Preview[Existing preview and historical Mongo] --- Protected[Preserved; never mounted by this stack]
~~~

MongoDB is an authenticated single-node MongoDB 7 replica set, rs0, pinned to an
official image digest. This provides oplog-based backup, not high availability.
The application has readWrite access only to its own database. A separate backup
identity has MongoDB's backup and clusterMonitor roles. Root credentials are used
only for initialization and host-side verification. Restore verification uses
a new, temporary unauthenticated server on loopback and a dedicated network; it
never disables authentication on a source or exposes a restoration to the LAN.

## Prerequisites and first setup

Use Windows, local Docker Desktop Linux containers, Docker Compose v2 or newer,
and Python 3.12+. Host tooling dependencies are pinned in requirements.txt. An
example isolated tooling environment, outside Git:

~~~powershell
$tools = Join-Path $env:LOCALAPPDATA 'SmartGED\backup-tools'
python -m venv $tools
$python = Join-Path $tools 'Scripts\python.exe'
& $python -m pip install -r .\infra\requirements.txt

& $python -B .\infra\infrastructure.py prepare --environment dev
& $python -B .\infra\infrastructure.py prepare --environment demo
& $python -B .\infra\infrastructure.py keys-init
& $python -B .\infra\infrastructure.py volume-init --environment dev
& $python -B .\infra\infrastructure.py volume-init --environment demo
& $python -B .\infra\infrastructure.py up --environment dev
& $python -B .\infra\infrastructure.py up --environment demo
~~~

Preparation, key initialization and volume initialization are one-time operations.
They refuse to overwrite or adopt existing storage. If Phase D already prepared
these resources, use status and up; do not repeat initialization. The up command
builds the images, starts MongoDB, initializes rs0 and scoped users, then starts
the application. New databases start empty; no legacy or E2E data is imported.
Create application accounts through the existing supported administration flow;
this infrastructure does not generate a public default account/password.

Always use the wrapper and its absolute repository configuration. It clears
inherited Compose settings and ignores .env discovery. It rejects historical
database names, foreign volume owners, stopped foreign containers sharing a
volume, multiple running owners, foreign Compose services and remote Docker
engines. A per-environment exclusive lock prevents overlapping wrapper operations.

Private configuration lives in:
- %LOCALAPPDATA%\SmartGED\infrastructure-v1\<environment>
- %APPDATA%\SmartGED-recovery-credentials (recovery private key and DPAPI data)
- %USERPROFILE%\Documents\SmartGED-encrypted-backups (encrypted archives)

Secret directories have NTFS inheritance removed and allow the current user and
SYSTEM only. Docker secrets are read-only runtime file mounts. Their contents
are absent from Docker environment metadata and image build arguments. A Python
startup adapter maps files to the existing MONGODB_URL, JWT_SECRET_KEY and
GROQ_API_KEY settings in process memory. DATABASE_NAME is explicit. Docker and
host administrators can still read runtime secrets; local secrets are not a
replacement for a production secret manager.

The Mongo replica key uses standard base64 and Linux mode 0600 in a container
tmpfs. Configuration storage uses tmpfs; only the explicit data volume persists.

## Daily operations

~~~powershell
& $python -B .\infra\infrastructure.py status --environment dev
& $python -B .\infra\infrastructure.py backup --environment dev
& $python -B .\infra\infrastructure.py retention-plan --environment dev
& $python -B .\infra\infrastructure.py stop --environment demo
~~~

Stop retains containers and volumes. Up preserves data and rebuilds application
images when needed. No operator command removes containers, volumes, networks
or backup archives. The verification harness recreates only its newly allocated
synthetic project containers to exercise persistence; it stops that test stack
afterward and preserves the test volumes and restore resources.

Never run Docker prune, volume removal, Docker Desktop reset or Compose teardown
with volume removal against these resources. External volumes prevent normal
Compose-managed deletion; they are not deletion locks. Restrict Docker
administrative access. Independent recoverable backups remain essential.

status exits 2 if no verified backup exists or the latest is older than 26 hours.
Other failures exit nonzero and report a sanitized stage/error. Raw Docker,
MongoDB and connection-string errors are withheld because they may contain data
or credentials. Check process health and private manifests; never paste raw
environment dumps or secret files into tickets. A leftover operation.lock after
a host crash requires checking its recorded process ID before manual removal.

## Groq configuration

Groq remains disabled by default and always disabled for automated test stacks.
To import only the existing key from a private local environment file:

~~~powershell
& $python -B .\infra\infrastructure.py configure-groq --environment dev --source-env 'C:\path\to\private\backend\.env'
~~~

This reads exactly GROQ_API_KEY and copies only that value into the protected
runtime file. It does not copy .env or enable the provider. To opt in deliberately:

~~~powershell
& $python -B .\infra\infrastructure.py enable-groq --environment dev
& $python -B .\infra\infrastructure.py up --environment dev
~~~

Use synthetic documents for opt-in checks. The existing implementation uses
openai/gpt-oss-20b, a 30 second timeout and one retry. Preserve the application's
provider, provenance and fallback fields. Do not add keys to frontend VITE
settings, source code, command arguments or Docker build arguments. Importing
a key does not validate its remote validity or account quota.

## Backup consistency, encryption and proof of recovery

The source must be this stack's single-node primary rs0. Backups use the separate
backup identity with a full mongodump --archive --gzip --oplog; no database filter
is combined with oplog capture. Every collection, including GridFS files/chunks,
is included. The corresponding restore uses --oplogReplay. MongoDB documents
this consistency pairing in its [backup tools guidance](https://www.mongodb.com/docs/database-tools/mongorestore/mongorestore-examples/).

Before and after the dump, the operator hashes all application BSON documents,
collection options, indexes and authentication definitions. It reads every
GridFS binary, checks its length and exact chunk sequence, and rejects orphan
chunks. If these snapshots differ, verification fails and the archive remains
unverified. Use a quiet application window and retry; do not mark a changing
source verified manually. This conservative check supplements oplog capture.
It is not a cross-shard strategy, raw WiredTiger copy or physical disaster image.

The archive streams directly into authenticated AES-256-GCM encryption. Each
backup has a new random data key and nonce. RSA-3072 OAEP/SHA-256 wraps the data
key with the recovery public key. No plaintext dump is saved to host disk.
A SHA-256 digest covers the encrypted archive. The complete GCM tag is validated
before any plaintext is sent to restoration. Keys and passwords are never passed
as command-line arguments.

A backup is marked verified only after:
1. The dump succeeds, source snapshots match and encrypted SHA-256 is recorded.
2. The archive's hash and authenticated encryption are checked.
3. A fresh volume, network and Mongo container are created with unique names.
4. The target is confirmed empty; existing databases or auth users are rejected.
5. Full restoration with oplog replay succeeds.
6. Restored BSON, collection options, indexes, auth definitions and every GridFS
   binary match the source snapshot exactly.

Metadata, categories, users, versions, analysis, history and lifecycle fields are
covered by full BSON hashes. Test fixtures exercise actual lifecycle source
fields, including validated status, rather than inventing a seventh UML state.
Verification does not replace application authorization or business workflow tests.

Each backup has an encrypted .sgbk archive, a JSON manifest and a SHA-256 sidecar.
The manifest starts unverified and remains unverified on dump, stability, crypto,
restore or comparison failure. Failed artifacts are preserved for investigation.
Restore resource names and verdicts are recorded separately. Newly created
restore containers are stopped afterward; restore volumes are retained.

To verify an existing archive again, supply its manifest. There is deliberately
no target database/container argument and no in-place restoration command:

~~~powershell
& $python -B .\infra\infrastructure.py restore --environment dev --manifest 'C:\Users\you\Documents\SmartGED-encrypted-backups\dev\<timestamp>.json'
~~~

This creates another fresh isolated instance. No restoration is promoted into
development, demonstration or historical databases. Any future promotion is a
separate reviewed operation.

## Recovery credentials and retention

The RSA private key is itself encrypted with a random passphrase. Windows DPAPI
protects that passphrase for the current Windows user, outside the archive tree.
Archive copies alone cannot be decrypted. Protect the Windows profile and keep
the recovery credential directory separate from backup archives. A Windows
profile loss can also destroy DPAPI recovery capability.

Before relying on these backups for disaster recovery, escrow the encrypted
private key and an independently usable recovery passphrase with an approved
offline/password-management process. DPAPI files alone are not a portable
recovery method. Off-device archive copies and portable credential escrow
must be verified on a second machine; Phase D does not claim this has happened.

Retention defaults: minimum 35 days, seven daily generations, four weekly
generations and six monthly generations. The private config's retention_days,
retention_daily, retention_weekly and retention_monthly control the plan.
The latest verified backup is always preserved. Automatic deletion is disabled;
retention-plan produces review candidates only. Unverified artifacts and all
historical/native recovery sources are never selected for expiration. Storage
will grow until candidates are reviewed separately.

## Scheduled backups and monitoring

After a successful manual backup, install the Windows task for the same user
that owns the DPAPI recovery credentials:

~~~powershell
.\infra\register-backup-task.ps1 -Python $python -Environment dev -At '02:00'
.\infra\register-backup-task.ps1 -Python $python -Environment demo -At '02:30'
~~~

Registration refuses to replace an existing task. The task records the Windows
timezone and local scheduled time, skips overlapping runs, starts when available
runs on battery power and has a four-hour execution limit. Dump/restore streaming tools also have a 15-minute deadline. It writes last-scheduled-backup.json under
the environment's private directory and propagates failure as a nonzero exit.
The task uses the current interactive user so DPAPI and Docker Desktop remain
available; it does not run while that user is logged out. A powered-off or sleeping
workstation can miss the nominal backup time. Check status and Task Scheduler
LastTaskResult daily. This is local failure reporting, not an external alerting
service. Configure a dedicated service identity and external monitoring before
claiming unattended production backup coverage.

The target RPO is 24 hours and RTO is 60 minutes. These are objectives until
measured across power loss, remote archive retrieval and independent recovery.

## Targeted validation

~~~powershell
& $python -B -m unittest discover -s .\infra\tests -v
& $python -B .\infra\infrastructure.py verify
~~~

The live harness requires dev and demo to be prepared and running. It allocates
a fresh synthetic project, inserts synthetic user/category/document/version/
analysis/history fixtures and multiple GridFS binaries, checks restart,
container recreation and application rebuild persistence, then takes and
independently restores an encrypted backup. It checks separate actual mounts,
absence of the test database in dev/demo, generated secrets in image metadata,
logs and exported layer content, and unchanged pre-existing Docker resources
and protected MongoDB snapshots. Test data never enters development.

Pre-existing unrelated containers may restart autonomously. Their autonomous runtime changes
are excluded from the SmartGED runtime guard; the harness does not stop or repair them.
Keep runtime results distinct from unit-test results. Do not run the full
regression suite as part of this phase.

Images carry the full parent Git revision, a source-tree SHA-256 fingerprint and
a dirty-worktree flag. Because the user prohibited commits until review, Phase D
images are explicitly marked dirty rather than claiming the uncommitted
infrastructure is part of the integration commit. Application base images and
dependency resolution retain the project's existing approach; complete
supply-chain reproducibility needs a separate reviewed lock/pinning exercise.
