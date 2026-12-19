# DSABot pre-deployment validation · 20 December 2026 IST

**NOT READY.** No deployment approval requested. The live release stayed at 7f31271. The tested implementation is d08b693 on local 43bdadf, with documentation 7b987aa and validation tests f85fa58. No runtime code changed in this phase. No deployment, push, production restart, configuration edit, migration, production login or user-data modification occurred. Remote SQL ran in read-only transactions. Synthetic tests and restore ran on an isolated local PostgreSQL 18 Unix socket.

## Decision and evidence

| Check | Result | Evidence or remaining gate |
|---|---|---|
| Schema compatibility | Structural pass | All nine startup tables match. No new migrations. Existing startup still attempts DDL. |
| Database resilience | Partial | One stale connection recovers. Five consecutive dead connections defeat two complete checkouts. Provider event attribution and actual connection limits remain unverified. |
| Authentication | Pass for tested restoration paths | React and Flutter distinguish 401 from transient errors. Real OAuth, a physical device and simultaneous deep-link/account changes remain untested. |
| Authorization | Pass for tested API routes | Two identities, cookies and Bearer tokens, anonymous and invalid JWTs. No test accessed production user records. |
| Recovery | **Blocked** | Synthetic restore proved the procedure. No verified production backup, PITR window or isolated restore of a real backup. |
| Rollback | **Blocked** | Old assets reproduced exactly. Old code boots locally but returns personal heatmaps to guests. No production-equivalent service/config restoration drill or safe fallback artifact. |
| Release quality | Partial | Full Python, browser and Flutter tests and debug builds passed. Full Flutter analysis returned six findings. No release signing or live external integration test. |

### Database incident analysis

The Dec 16 22:02:10 IST traceback exactly matches the psycopg2 DatabaseError message “could not send data to server: Connection timed out”. The 21:50–22:24 slice contained 371 DatabaseError markers and 378 matching send-timeout strings including duplicate logging. No matching PoolError, client-capacity, prepared-statement, statement-timeout or SSL SYSCALL signatures were returned by the filter. See the [incident timeline](README.md) for HTTP counts. A transport send failed. The records do not establish who dropped the connection, how long it had been idle or its SQLSTATE.

* Confirmed shared Supavisor transaction mode by matching the configured host class and port 6543, with active TLS. The DSN supplied no additional libpq options. Five established sockets belonged to the current Python PID. At one snapshot four had last sent about 30 minutes ago and had nonzero receive queues. A later sample showed keepalive timers with 46–89 minutes remaining. Queued bytes do not identify their content or prove an unhealthy connection.
* A separate read-only connection using the deployed interpreter and DSN reported TCP keepalive enabled, 7,200 s idle, 75 s interval, 9 probes, TCP user timeout 0. The VPS kernel defaults agree. PostgreSQL 17.6 reported 2 min statement timeout and disabled idle-session, idle-in-transaction and lock timeouts for the sampled transaction. One same-role DB session, none idle in transaction, is a backend snapshot. It cannot measure Supavisor front-end capacity. The pooler can release its backend after commit while psycopg2 retains the client socket. See [Supabase connection modes](https://supabase.com/docs/guides/database/connecting-to-postgres) and [libpq parameters](https://www.postgresql.org/docs/current/libpq-connect.html).
* Reviewed the installed psycopg2 2.9.12 pool implementation. The shared bot/API pool opens five clients eagerly and permits 25. Checkout pops the most recently returned idle connection. Growth connects while holding the pool lock. At capacity checkout raises immediately. Return normally keeps up to five idle clients, discards known broken ones and rolls back incomplete transactions. Old idle sockets can remain unused until a burst. No maximum lifetime or explicit pool close on normal combined shutdown was found. There is no evidence the incident exhausted 25 clients.
* Candidate db/database.py lines 26–96 probes inside the transaction before yielding, discards failed connections and waits 150 ms before one more checkout. It sets a 5 s connect timeout, 30/10/3 keepalives and 8,000 ms TCP user timeout. Those settings do not establish a wall-clock query deadline. The React 10 s attempt timeout may expire while a worker is still blocked. Failed writes are never replayed by this wrapper. Several broad catches in api/routes/progress.py still turn failures into generic 500s. The classifier for the specific send message expects no SQLSTATE unless class 08 applies. Production did not log that field.
* New isolated tests confirmed a 26th checkout fails without entering its body, then recovers when clients return. With five deliberately closed idle connections, checkout 1 discarded two, checkout 2 discarded two and checkout 3 succeeded. This is a reproducible worst case, not proof of what happened on Dec 16. One GET plus its automatic retry can still exhaust the budget. Other dashboard requests may drain the pool faster.
* **Next engineering gate:** provide a bounded fresh connection path after detecting a stale generation, without closing leased connections or replaying work. Measure checkout wait, age, last successful use, failure stage, SQLSTATE class and server-side duration. Test concurrent idle bursts, asymmetric traffic loss, real Supavisor limits and latency on staging. Compare a smaller local pool or session-mode connection only after measuring demand. Check Supavisor disconnects, per-role limits and OCI flow/network events for 16 Dec 16:20–16:54 UTC. Avoid blaming a provider without these records. The two metadata service timers last reported success. Resolver caches can still retain stale or empty catalogs until invalidated.

### Schema and startup

Compared production catalog metadata with a fresh database built from init_postgres.sql. All 65 required column names, types, nullability and default expressions matched. All 17 expected index definitions and 18 primary, unique, foreign-key and check constraints matched. Live adds nullable users.timezone_updated_at and idx_users_tz_updated_at. All 18 live indexes were ready and valid. The app role had owner privileges and DML rights on the nine tables, schema CREATE and usage on the three expected sequences. No non-internal triggers or enabled row-level security on those nine tables. Application ownership checks therefore matter. Independent Supabase API grants and user-facing policies were not validated. The separate revoked_tokens table exists, but its existence does not make JWT logout revocable.

No changes to SQL files or migration runner. FastAPI lifespan (api/app.py 29–38) and Discord on_ready (bot.py 162) both call db/database.py init_db, which executes the existing startup file including CREATE TABLE/INDEX IF NOT EXISTS and ALTER TABLE ADD COLUMN IF NOT EXISTS. These commands can acquire locks even if objects exist. On the restored synthetic database, rerunning startup produced 19 existing-object notices and unchanged data and schema checks. Both sync scripts also have table setup and upserts. Do not run them for validation. Historical migrations 002, 004, 005 and 006 concern revisions, revocation, timezone and enrollment. **003 deletes duplicate rest logs. Never batch-run this directory.** No production DDL was needed or executed. Startup compatibility with real data, simultaneous startup and time spent waiting on locks remain staging gates.

## Validation results

* Two final full runs of the configured Python suite passed **95/95** in 4.58 and 4.64 seconds, with one discord.py audioop warning each. Earlier 88/93 reflected shared fixtures contaminating directory tests and a cached problem catalog missing later fixtures. Per-test schemas on the already verified disposable DB and explicit test cache invalidation fixed isolation. No runtime behavior was changed to pass. Standalone test_parser.py executed, and both scratch parser smoke scripts reported success.
* tests/test_account_boundaries.py verifies A versus B by real numeric ID and alias, with B's seven table snapshots compared before and after. It covers stats, streak, topics, difficulty, activity, dashboard aggregate, heatmap, summaries, weekly report, export, profile, directory, rankings, analytics, email, timezone, username, SRS settings, reminder read/update/reset and all eight admin routes including undo. Guest and invalid sessions get 401 on personal routes. A gets 403. Admin routes intentionally use 403 for both. Public profiles redact contact/settings, and owner checks verify private values exist. No general progress DELETE handler exists (405). The supported deletion-related operations are reminder reset and admin undo. For both /progress variants, rest, platform, review and revision listings, an extra B identifier cannot select B. Authenticated writes succeed on A, leaving B unchanged. This is an HTTP API regression suite, not an audit of every Discord administrative privilege.
* Built React with TypeScript and Vite. The new browser test passed **28/28** combinations of two Chrome layouts, two targets (/auth/me and heatmap) and seven outcomes (500, 502, 503, 504, connection reset, 403, 401). It checks attempt counts, unchanged synthetic HttpOnly cookie, UI state and subsequent success. Session 401 shows the guest state. A feature 401 or 403 does not clear the global session. A verification 403 blocks private content without deleting credentials. Reproduce using playwright-core and local Chrome with `node tests/session-validation.cjs dist` from frontend after building.
* Repeated the local FastAPI/PostgreSQL browser exercise with stubbed Discord exchange and actual signed cookies. Initial loads, six marker-free refreshes per layout, profile navigation, temporary and persistent failures, manual retry, logout and login again passed. Desktop session/heatmap request times across the six refreshes were 7–13 / 24–37 ms. Mobile emulation measured 6–9 / 16–86 ms. These timings are local, not production estimates.
* Flutter **10/10** passed including restore after 500/502/503/504, offline, receive timeout, 403, 401 and 200. Only 401 cleared the test vault. Temporary failure retained token and ID, then verified successfully. A new deep link writes token and ID before verification. A competing callback could replace existing credentials. Mid-session 401 handling, actual encrypted storage and OS deep links still need device coverage. No claim of universal session persistence.
* Android debug APK built. Full Flutter analysis was **not clean**. Three warnings at leaderboard_screen.dart 477 and revision_tab.dart 274, 739 concern unused code. Three informational diagnostics at progress_provider.dart 558 and profile_tab.dart 418, 427 concern null handling and async context use. All are outside the audited runtime changes. Production-equivalent dependencies, real Discord, physical browser/device, release build, Gemini quota and external sync jobs were not exercised.

## Recovery evidence and operating procedure

**Production backup unverified.** The local Supabase CLI reported no access token. Browser approval for the Supabase origin was declined. The VPS inspection found no matching archive in the checked directories, no matching postgres backup commands in the ubuntu/root crontabs and only two app metadata sync timers. This does not establish absence of managed backups. No production dump or production user records were exported.

**Isolated restore actually run.** A local custom-format pg_dump of a separate full synthetic test run was restored into an empty template0 database using pg_restore with exit-on-error and a single transaction. The 325,950-byte archive SHA-256 was `bdef1ab50d47ea262b9953961dc36e8aabda42ea261fdd8d42b0a76e89907f32`. Restore took 0.236 s. Compared 117 tables across 13 schemas, 171 rows by ordered JSON digests, 39 sequence last values, 221 indexes and 585 constraints with none unvalidated. All matched before and after startup and again after rollback. The archive contains synthetic fixtures only. This rehearsal omitted role ownership and ACLs. It establishes neither production RPO nor RTO.

**Required real restore drill, pending separate access and authorization**

1. In [Supabase Database Backups](https://supabase.com/docs/guides/platform/backups), record the project identity privately, latest successful backup timestamp in UTC, type, retention, PITR bounds, recovery owner and acceptable loss window. Check that the recovery point predates the change and meets the agreed RPO. Stop if it is missing or stale.
2. Use [restore to a new project](https://supabase.com/docs/guides/platform/clone-project) when supported and approved. Confirm a distinct target, restricted access and disabled outbound jobs, webhooks and bot credentials. Never choose production in-place restore for a drill. Account for cost first. If using an approved logical archive, verify checksum, PostgreSQL compatibility, extensions and target identity, list the archive, then restore to a new empty isolated database. The local command pattern was:

   ```sh
   pg_restore --list "$ARCHIVE"
   createdb --template=template0 "$NEW_ISOLATED_DB"
   pg_restore --exit-on-error --single-transaction --no-owner --no-privileges \
     --dbname="$NEW_ISOLATED_DB" "$ARCHIVE"
   ```

   Use only an independently verified isolated host and role. Never supply a production DSN to these commands. Managed physical backups use the provider workflow instead.
3. Check data and schema at the backup timestamp, including roles, grants, RLS, constraints, extensions, sequences, progress totals, recent log dates and owner relationships. Confirm storage objects and external secrets separately. Run staging-only auth/ownership smoke tests, record elapsed recovery and reconcile later writes before any separately authorized cutover. Do not overwrite current data to undo a code change.

## Release and rollback decision

Rehearsed local atomic sibling-link switches old → candidate → old. The manifest of all 31 deployed frontend files matched the rebuilt old release before and after rollback (`62505e266aa1eeee52dc5a4adf61b18012269659a4f3a9350b1dc420dc3bfc48`, sorted sha256sum manifest hashed again). Git archives of both API versions started against the restored test DB. Each returned 200 for health, DB status, signed session and owner heatmap, and 401 for anonymous session. **Anonymous heatmap returned 200 → 401 → 200.** An unrestricted rollback reopens personal data. This rehearsal used a local interpreter, not the exact VPS venv, Nginx, service unit or Discord bot.

1. Before release obtain the verified recovery point above. Prepare a privacy-safe fallback and verify it in staging. Preserve a restricted snapshot of the original unit, drop-ins, Nginx files, site directory, venv, runtime dependency manifest, deployment SHA and protected config. Verify restoration on a separate host. Rehearse both metadata timers and paths. Do not bundle the repository venv or unrelated mobile changes into a server artifact.
2. After separate approval only, build immutable versioned releases off-host. Run staging gates with matching versions. The current site root is a real directory. Use a new sibling link initially pointing to the existing directory, validate any approved Nginx root change with nginx -t, and retain old chunks. Verify code and assets before moving links.
3. Configure the reviewed backend unit paths once, reload systemd only for unit changes, switch the backend link atomically, and restart only the approved service in a quiet window. Do not run a second bot. Poll loopback every 2 s for up to 60 s. Require API, DB, bot and scheduler readiness in response bodies. Switch web assets only after readiness. No literal zero-downtime guarantee.
4. If any privacy, authentication, data-integrity or readiness gate fails, halt promotion. Keep private routes restricted or enter approved maintenance mode. Restore the previous compatible web link and privacy-safe backend link. On first deployment restore saved unit/config files if necessary, validate configs, restart only as authorized, then repeat health, owner and guest checks. Never revert the database as part of ordinary rollback. The first deployment still lacks an independently verified fallback and automatic production rollback.

## Designated production acceptance plan · not executed

Use two pre-provisioned synthetic accounts A and B, known nonempty and empty calendars, and a separate guest profile. Record UTC, release, redacted path, HTTP method/status, duration, request ID, attempts, visible state and correlated backend outcome. No tokens, query strings or real user data. OAuth can write registration records. Obtain explicit approval before production login.

- For each account on physical desktop and mobile browsers run three clean login/logout cycles. Each cycle checks GET /auth/me, first GET /api/users/{owner}/heatmap, dashboard aggregate, activity, revision and reminders, ten hard reloads, profile navigation, a second tab and an idle return. Verify identity and expected dates after every reload. POST /auth/logout must be followed by 401, then a successful fresh login. Repeat with and without the readable marker in staging.
- On Android verify cold and warm callbacks, ten process close/reopen cycles, secure restoration, calendar counts, protected navigation, account switch and logout. In staging inject every tested status, offline mode and expired JWT. Verify no other account's data appears on back navigation or from cache. Keep destructive and fault tests off production.
- Require zero wrong-account disclosures, zero unexpected guest states, all ordinary first heatmap requests successful without retry and no duplicate writes or bot jobs. Compare p95 against an agreed staging baseline. Check idle bursts and logs immediately, after idle, and over 24–48 hours. Any critical failure stops release.

## File-by-file review

The implementation commit changed 28 files (+558/−247). The audit commit added two files (+304). The validation commit touched four test files (+340/−17). The table below compares local base 43bdadf with f85fa58. This report is the sole additional documentation file.

| File | Added / removed | Purpose |
|---|---:|---|
| `api/middleware/error_handler.py` | +9 / −0 | Map classified connection failures to 503 without logging credentials. |
| `api/middleware/request_logger.py` | +4 / −0 | Prevent shared storage of authenticated or sensitive route responses. |
| `api/routes/auth.py` | +8 / −11 | Restore from verified JWT alone, retain numeric profile fallback, log OAuth status only. |
| `api/routes/summaries.py` | +4 / −17 | Require ownership for weekly reports and summary history. |
| `api/routes/users.py` | +26 / −32 | Redact directory email, remove public profile cache and check ownership of progress by ID or alias. |
| `db/database.py` | +45 / −3 | Add preflight, keepalives, bounded checkout retry and failed-socket disposal. |
| `docs/reliability/README.md` | +97 / −0 | Record the initial incident and proposed runbook. |
| `docs/reliability/browser-results.txt` | +207 / −0 | Preserve the earlier completed browser requests, with synthetic IDs masked. |
| `frontend/src/App.tsx` | +8 / −3 | Remount profile state when its route identifier changes. |
| `frontend/src/contexts/AuthContext.tsx` | +30 / −33 | Separate authentication uncertainty from 401 and check logout response. |
| `frontend/src/pages/MyDashboardPage.tsx` | +12 / −8 | Show a distinct heatmap retry on personal dashboard failures. |
| `frontend/src/pages/UserProfilePage.tsx` | +20 / −13 | Gate owner data and distinguish unavailable heatmap from empty activity. |
| `frontend/src/services/api.ts` | +21 / −32 | Route GETs through bounded reads and surface missing data or permission failures. |
| `frontend/src/services/read.ts` | +36 / −0 | Maintain deadline through JSON consumption and retry selected transient reads once. |
| `frontend/tests/session-validation.cjs` | +68 / −0 | Exercise session and heatmap error handling in two isolated Chrome layouts. |
| `main.py` | +2 / −2 | Disable duplicate Uvicorn access logs containing query strings. |
| `mobile/lib/core/network/api_client.dart` | +12 / −28 | Restrict shared Dio disk caching to leaderboard paths. |
| `mobile/lib/core/network/cache_config.dart` | +2 / −17 | Document the account isolation limit of URL-only cache keys. |
| `mobile/lib/features/analytics/presentation/screens/tabs/analytics_tab.dart` | +9 / −2 | Replace a failed calendar placeholder with a retry control. |
| `mobile/lib/features/auth/presentation/providers/auth_provider.dart` | +56 / −15 | Validate saved credentials and deep-link identity, separate 401 and preserve credentials on uncertainty. |
| `mobile/lib/main.dart` | +10 / −4 | Show retry or explicit sign-out on verification failure. |
| `mobile/test/session_test.dart` | +90 / −0 | Exercise vault retention, transient recovery and genuine rejection. |
| `mobile/test/widget_test.dart` | +3 / −2 | Give the widget test independent temporary storage. |
| `scripts/sync_codeforces.py` | +11 / −2 | Bound retries for read-only Codeforces metadata requests. |
| `scripts/sync_leetcode.py` | +13 / −6 | Add LeetCode total deadline, bounded status retries and sanitized failures. |
| `services/ai_service.py` | +8 / −9 | Offload Gemini calls, set SDK timeout and avoid raw exception text. |
| `tests/test_account_boundaries.py` | +162 / −0 | Check cross-account and anonymous reads, changes, deletion and redaction with both credential transports. |
| `tests/test_api.py` | +12 / −6 | Authenticate existing personal-route tests as owner. |
| `tests/test_database_pool.py` | +57 / −2 | Test preflight disposal, transaction non-replay and closed connection recovery. |
| `tests/test_pool_validation.py` | +47 / −0 | Exercise five consecutive stale clients and pool exhaustion. |
| `tests/test_reliability.py` | +67 / −0 | Test JWT independence, invalid sessions, aliases, email and temporary database failure. |
| `tests/test_upstream_retry.py` | +9 / −0 | Test finite retry budget and cooldown handling. |
| `utils/upstream_retry.py` | +20 / −0 | Share bounded exponential delay and Retry-After parsing between metadata jobs. |

**Pre-existing local differences from production.** The local base contains two earlier mobile commits. mobile/android/app/build.gradle.kts pins compile and target API 36. mobile/pubspec.yaml increments the version and declares the test HTTP dependency. mobile/pubspec.lock records that dependency. mobile/test/widget_test.dart already had the offline login fixture before the additional storage isolation. The 23 font fixtures below support offline widget rendering. None of these older differences should be mistaken for server fixes.

- `mobile/test/fixtures/fonts/1306435ed883e4a1e6dad370e6d035955da71f4df9c07ca192833f7cb58a18d7.ttf`
- `mobile/test/fixtures/fonts/14903fca938022aedf08d6a058799acce99a141639bbdd956bfe370f65d27846.ttf`
- `mobile/test/fixtures/fonts/236b94978716a5b9532c5ab11f7d69ba195e1cacf00146a91ab46c507b7148a3.ttf`
- `mobile/test/fixtures/fonts/29bc728f68a0690f726528c184284dbff1309d883cae2f9f0bc867d3add6401d.ttf`
- `mobile/test/fixtures/fonts/45812f4eb5d8828cc7d8e9c65c1b955bbb5f6e750f7fc9f2acbaea3e1b12a89d.ttf`
- `mobile/test/fixtures/fonts/4e68bf8a4f37dca1a8a038b87ceaceacf212975824646ab862e2a1bfe68af977.ttf`
- `mobile/test/fixtures/fonts/597d44dfb3a81f513c1f2edbe5de791a7b8e5b846c017b9417c1808c8cbc0426.ttf`
- `mobile/test/fixtures/fonts/5b6d946cf820c9851ff7b4776425ee43f5cf405c6f891a4a7fcb4a74d5e32d52.ttf`
- `mobile/test/fixtures/fonts/67b0a9a73692842dfe2b3afc51e19b05929acd2d25761d1068d18c642f2d4666.ttf`
- `mobile/test/fixtures/fonts/8590ab94f96850ab246d5795a9ba442e42f64036673bc329573dfe93efbc7c87.ttf`
- `mobile/test/fixtures/fonts/9101650bf1afa796b25e3f1fa16b83ec1b4ee3e44209a24a2368c131bb695c7b.ttf`
- `mobile/test/fixtures/fonts/98eea411373148b109f3cb8c85cbd9294707f2b56ace31774050d3353789f20c.ttf`
- `mobile/test/fixtures/fonts/9ab901a45e6afa0c663def7606b753bbdfb60fc73bf3277e8110c167ddb6bbc3.ttf`
- `mobile/test/fixtures/fonts/9e2aa683b658e2dfbfe1f002663f9adf6a44d962b660f927e865ea7f23833f6d.ttf`
- `mobile/test/fixtures/fonts/a87b91600420655aab081027f098d0d873c7a82fbe154d2591fc437457b21701.ttf`
- `mobile/test/fixtures/fonts/b99e8615e6827a31612beeb8a14a7abbead8fabe6254d993898d0e9c05c2aea7.ttf`
- `mobile/test/fixtures/fonts/d4478b49f18c5b0db7bd8fbbb033595061dea8c03a86246710035d750e515130.ttf`
- `mobile/test/fixtures/fonts/d820e77744c307eb136d691d10300ffa8ec0f7e709ebefc94c9deecb8c6f53b6.ttf`
- `mobile/test/fixtures/fonts/dfd8be64cd367c3597bcbe8ffa98f308bae4e2ba49998d9f79edc2001b8110fa.ttf`
- `mobile/test/fixtures/fonts/e90d5df6dff8ec8036a26de903aeb4bcebe690c4d3006a1252496b3b8c59732e.ttf`
- `mobile/test/fixtures/fonts/f52b200f4061ce556c9519366bb05d2b52e62861b23069a5a7d003a285749663.ttf`
- `mobile/test/fixtures/fonts/f55a6642a9bc37b2ab89232acb67a7d592321cc91c06fde02969b1eaf4cefafd.ttf`
- `mobile/test/fixtures/fonts/fd166323a7982e59e87b13e56fce19f413e0a9860f6c35dd2a4b82f4ad4527b6.ttf`
