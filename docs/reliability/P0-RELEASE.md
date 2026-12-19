# DSABot P0 release decision · 20 December 2026

**NOT READY.** P0-1 and P0-3 passed isolated validation. P0-2 remains open. This replaces the startup, deployment and rollback instructions in the [earlier validation](PREDEPLOYMENT.md). No production operations, pushes or deployment request in this phase.

## Release identities and comparison

| Source | Git revision | Difference from observed production |
|---|---|---|
| Prior production | `7f312711bf77314e33439bd82e1c7624ea9b9772` | Reference only. Anonymous heatmap access makes it unsafe to serve. |
| codex/dsa-reliability | `50f1285d4d9f7ccb595dd4a0642042de2a73d0fa` | 65 files +1737/−263 before this report. Includes inherited mobile work, auth and privacy fixes, database pool, startup, tests and docs. |
| codex/dsa-privacy-fallback | `4314993d0dc1d418c71c5031791bcbf3d2084377` | 20 files +506/−164. Based directly on production with code commit 6b71b22 and provisioning documentation. |

Use `git diff --stat 7f31271 50f1285` and `git diff --stat 7f31271 4314993` for the two complete source inventories. The new candidate commit adds db/connection_pool.py for lease management, updates db/database.py for recovery and schema verification, routes API and Discord startup through that check in api/app.py and bot.py, explains provisioning in README.md, and changes tests/test_database_pool.py, tests/test_pool_validation.py and tests/test_release_startup.py for cleanup, fault injection and startup checks. Earlier changes are covered in the prior validation.

The fallback keeps production's psycopg2 ThreadedConnectionPool and its failure risk. It adds session-based ownership checks, redaction, private cache controls, session verification independent of database availability and compatible web session handling. It excludes the candidate pool, mobile and unrelated service changes. Both web builds had the same sorted file-checksum manifest SHA-256, `1034c32677a16bd42f969ffe1e19548fa9aa53a6ddd745f8a6c1448cc7f4e2fa`.

## P0-1 · Pool recovery

The old LIFO pool retained five idle sockets. Two checkout attempts could remove only two dead sockets per request. Five failures therefore consumed two requests before a third succeeded. This explains repeated application failures. The December 16 send timeout does not establish why OCI or Supabase lost connectivity.

Each checkout runs SELECT 1 in the transaction used by the caller. A classified transport failure discards the failed lease and retires all idle siblings once per generation. Other active owners retain their connections until return. Late failures from a retired generation cannot evict its replacement. Only idle, healthy current-generation connections return to circulation. Opening reservations count toward 25, with five retained idle, five simultaneous dials and a five-second dial-slot wait. Probes and network work run outside the ownership lock. Capacity exhaustion fails immediately.

One retry after 150 ms is allowed before application work. A statement or commit failure never replays business logic. Transaction exit commits or rolls back, and broken connections are discarded. Reconcile an ambiguous commit against persisted records before resubmission. A simulated lost commit response left exactly one insert. Tests also interrupted an active local PostgreSQL session, checked SQL-error rollback and verified subsequent use.

Earlier production evidence showed TLS to shared Supavisor transaction port 6543 and socket settings enabled/7200 s idle/75 s interval/9 probes/0 ms user timeout. The candidate passes connect_timeout=5 s, keepalives=1, idle=30 s, interval=10 s, count=3 and tcp_user_timeout=8000 ms through the production DSN code path. Local libpq and kernel socket inspection verified the initial five and replacement connections. **These changes are not applied or verified live.** A connect timeout and unacknowledged-data timeout do not bound total query time. A silent WAN blackhole, provider saturation, startup outage and production latency remain untested. Some route handlers may still map an interruption to 500. Monitor retry stage, connection errors, saturation, request latency and 5xx without logging DSNs, identities or tokens.

| Local fault | Successful / failed | Observed time |
|---|---:|---:|
| One stale idle connection | 1 / 0 | 154.79 ms |
| Five stale idle connections, first request | 1 / 0 | 155.01 ms |
| Five simultaneous stale checkouts | 5 / 0 | 156.27–161.58 ms |
| Concurrent authenticated ASGI heatmaps | 5 / 0 | 183.88–185.66 ms |
| Five server-terminated TCP sessions per round, clients still reporting open | 8 / 0 first reads | 159.95–163.50 ms |
| Sustained simulated outage | 0 / 3 expected failures | 451.49 ms total |
| First request after recovery | 1 / 0 | 4.36 ms |
| Saturation | 25 admitted / 1 rejected, then 1 / 0 | 0.32 ms after release |

## P0-2 · Recovery evidence and manual gate

Production backup existence, latest successful UTC point, retention, plan, PITR status/window, restore duration and data integrity remain unknown. Earlier CLI access lacked credentials and dashboard access was declined. No local archive found during the previous VPS checks proves nothing about managed backups.

**Owner action** — Open the correct project in Supabase Dashboard → Database → Backups. Provide redacted Scheduled backups and Point in Time evidence showing status, latest successful UTC timestamp, retention, plan, earliest/latest selectable times and available restore options. Include an empty or disabled view if applicable. Hide identifiers, URLs and secrets. Do not select an in-place restore. Arrange access to a dedicated isolated recovery destination and the approved recovery source through secure channels. A screenshot alone cannot validate restoration.

1. Record the acceptable data-loss and recovery windows, identify source and destination independently, and verify the chosen point meets them. Follow [managed backup guidance](https://supabase.com/docs/guides/platform/backups) and, if eligible, [restore to a new project](https://supabase.com/docs/guides/platform/clone-project). Use an isolated destination with outbound jobs, webhooks, bot, mail and public access disabled. Stop if only in-place restore is available.
2. If no suitable backup exists, a separately authorized operator can take a consistent logical dump off-host in a low-load window. Use an approved read-only role with full required visibility, compatible client version, direct or session endpoint, verified CA and sslmode=verify-full. Configure a private libpq service named dsabot_source with no password. Supply PGPASSFILE via a secret manager as a temporary owner-only 0600 file. Disable shell tracing. Never put a password or URI in arguments, history, logs or this repository. On a protected backup host with an approved age recipient file and encrypted storage, use a new directory for each attempt.

```bash
set -euo pipefail
umask 077
out=$(mktemp -d /secure/backups/dsabot.XXXXXXXX)
pg_dump --no-password --format=custom --dbname='service=dsabot_source' |
  age -R /secure/backup-recipients -o "$out/database.dump.age"
(cd "$out" && sha256sum database.dump.age > SHA256SUMS)
```

3. Preserve the encrypted original and signed or independently stored checksum. Reject any failed pipeline. Separately inventory roles, grants, extensions, external secrets and object storage. For logical restore, verify the destination service dsabot_rehearsal points exclusively at a new empty template0 database in an isolated cluster with no production network route or write credentials. Preinstall required extensions and map ownership separately. Verify the checksum, decrypt to a fresh protected encrypted scratch volume, inspect the archive and restore with a restricted role. Never use clean, overwrite or production as the target.

```bash
set -euo pipefail
umask 077
(cd "$out" && sha256sum -c SHA256SUMS)
scratch=$(mktemp -d /secure/scratch/dsabot.XXXXXXXX)
age -d -i /secure/recovery-identity -o "$scratch/db.dump" "$out/database.dump.age"
pg_restore --list "$scratch/db.dump" > "$scratch/catalog"
time pg_restore --no-password --exit-on-error --single-transaction --no-owner --no-privileges \
  --dbname='service=dsabot_rehearsal' "$scratch/db.dump"
```

4. Compare against evidence from the same recovery point. Check schemas, columns/defaults, functions, triggers, valid indexes, validated constraints, sequence values and ownership, orphan checks, counts, private ordered digests and representative owner histories. Validate roles, grants and RLS separately because the example skips ACLs and owners. Record elapsed restore and end-to-end recovery times, exceptions and test results. Restrict and expire scratch data and credentials under the agreed retention policy. A failed check blocks release.

**Synthetic rehearsal only.** The 325,950-byte test archive SHA-256 was `bdef1ab50d47ea262b9953961dc36e8aabda42ea261fdd8d42b0a76e89907f32`. Two separate empty local databases restored in 0.283 s and 0.291 s. Comparisons matched 117 tables across 13 test schemas, 171 rows by digest, 39 sequence values, 221 indexes and 585 constraints with none unvalidated. Results stayed equal through both switches. This gives no production recovery-time estimate.

## P0-3 · Compatibility and validation

Neither release changes migrations or init_postgres.sql. Both API lifespan and Discord readiness now check existing relations with a read-only, zero-row query. This is a startup guard, not a full schema comparison. Provision new installations separately. Never run historical migration 003 during release because it deletes duplicate rest logs. Earlier production metadata matched all 65 required columns including defaults, 17 expected indexes and 18 constraints. Additional nullable users.timezone_updated_at, its index and revoked_tokens are compatible. The app role previously had broad privileges without RLS on the nine tables. Recheck drift on an actual restored copy.

| Check | Candidate | Fallback |
|---|---|---|
| Full Python suite twice | 106 passed in 5.86 s and 106 in 5.71 s | 89 passed in 3.79 s and 89 in 3.50 s |
| Account/privacy subset | 35 passed | 34 passed |
| Pool fault and lifecycle subset | 16 passed | Original pool retained |
| React auth and fault matrix | 28 passed | 28 passed |
| Web production build and local Chrome | Passed desktop and mobile viewport | Passed desktop and mobile viewport |
| Flutter | 10 passed, targeted analysis of six items clean | No mobile changes in fallback |

Subsets overlap full suites. Each Python run reported one audioop deprecation. Candidate privacy coverage includes an extra outage test. Cookie and Bearer tests covered anonymous and invalid credentials, IDs and aliases, wrong-owner reads and changes, reminder deletion, admin undo, unsupported progress DELETE (405), redaction and legitimate owner access. Seven-table snapshots checked for unintended changes. Guests received 401 and forbidden principals 403. React exercised 500/502/503/504, connection reset, 403 and 401 on session and heatmap. Chrome used stub Discord and signed local sessions with six reloads per viewport, profile navigation, logout and sign-in. Physical Android, real OAuth and full production infrastructure remain untested. Earlier whole-project Flutter analysis had six diagnostics outside this targeted run.

## Deployment and rollback procedure for a future authorized window

1. Require P0-2 evidence, a successful isolated real restore, compatibility checks, agreed recovery limits and separate explicit approval. Reconfirm deployed SHA, paths, service account, timers, dependencies and artifact hashes. Preserve existing configuration, SESSION_SECRET, persistent logs, exports and user data. Keep the original files offline for forensics.
2. Stage both exact revisions in separate immutable directories with separate clean virtual environments, excluding any tracked venv. Build each frontend from its lockfile and retain prior hashed assets for open tabs. Verify both against the clone. Existing paths were /home/ubuntu/dsa-bot/dsa-accountability-bot, /home/ubuntu/dsa-bot/venv/bin/python main.py and a real directory /var/www/dsabot. Do not replace a populated directory with a symlink. Prepare sibling backend and web links, verify working directory, interpreter, timer paths and permissions. Review the one-time unit and web root transition separately. Reload unit definitions only for approved changes and validate nginx -t before any approved Nginx reload.
3. Protect private routes with maintenance handling during transition. In a quiet window atomically rename a staged sibling link over the backend release link on the same filesystem. Restart only dsa-bot once, with no second bot or scheduler. Poll every two seconds for 60 seconds. Require /health, /status contents including database, bot and scheduler, authenticated /auth/me and owner heatmap success, guest 401 and wrong-owner 403. Activate the matching web link only after readiness. No mobile rollout is implied.
4. With a designated test account run repeated real sign-ins, first heatmap load, six refreshes on desktop and mobile, profile and progress reads, logout and sign-in again. Check Android cold start and session restoration after force-stop and transient network loss. Verify no email leak, silent logout or duplicate activity. Monitor errors, latency, pool pressure and bot readiness through a complete scheduled cycle.
5. On readiness timeout, privacy regression, session loss, repeated 5xx or sustained latency regression, contain traffic and switch backend to **4314993** using the same atomic link and single-service procedure. Verify readiness and privacy again, then select its matching web assets. Never reopen the original anonymous backend. Keep maintenance handling if the fallback fails. Both versions use the same database and signing secret. No database restore, migration, reset or replay belongs in a code rollback. Investigate uncertain writes individually. Switch forward only after revalidation and separate authorization.

**Rehearsal boundary.** Local archived 50f1285 → 4314993 → 50f1285 switches used the same database with default_transaction_read_only verified on. Actual API lifespan, /health, database status, owner session and heatmap succeeded at each stage. Guest session and heatmap returned 401. This exercised release links and application compatibility only. Live systemd, Nginx, Discord scheduling and the initial directory transition were not exercised.
