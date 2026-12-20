# DSABot prioritized backlog

Base 67b20e4 · 20 December 2026 · Local review only. Rank is within each batch. H, M and L mean high, medium and low. Impact measures user harm or benefit. Confidence reflects available evidence. Fix risk reflects the chance of disrupting existing behaviour. “Confirmed bug” identifies a code defect, without attributing a live incident to it.

## Client batch one · implemented locally

| Rank | Finding | Classification | Impact | Confidence | Fix risk | Acceptance |
|---|---|---|---|---|---|---|
| C1 | F4 Personal dashboard masks failures as empty data | confirmed bug | H | H | L | Retry only the failed section. Keep unaffected cards and previously loaded values visible. |
| C2 | M1 Flutter keeps the old review schedule | confirmed bug | M | H | L | Use server date and interval. Missing fields trigger a read without repeating the write. |

Baseline from the verified 67b20e4 web build, one synthetic signed-in Chrome navigation per viewport. After /auth/me, six requests started over 7 ms on desktop and 5 ms on mobile. They fetched user details, aggregate, summaries, reminders, recent activity and heatmap. This measures browser request starts against local fixtures, not network latency. Initial loading is unchanged.

## Backend batch · approval required

| Rank | Finding | Classification | Impact | Confidence | Fix risk | Next acceptance check |
|---|---|---|---|---|---|---|
| B1 | H1 Progress saves commit in pieces and race daily limits | confirmed bug | H | H | H | Atomically save log, daily status and streak. Test interruption after insert, duplicate submission and concurrent limits. |
| B2 | H3 Review rescheduling and history commit independently | confirmed bug | H | H | H | Fail the history insert and verify the schedule and count roll back. A repeated submission must count once. |
| B3 | H2 API daemon thread can exit unnoticed by launcher | confirmed bug | H | H | M | **Implemented locally** on codex/api-supervision. See B3 verification below. |
| B4 | H5 Missing settings and fresh schema default to enrolled | confirmed bug | H | H | M | **Implemented locally** on codex/revision-opt-in. See B4 verification below. |
| B5 | D3 Undo can count a review as a solve | confirmed bug | M | H | M | **Implemented locally** on codex/undo-review-streak. See B5 verification below. |
| B6 | H4 Seven public routes register before cache wrapping | confirmed bug | M | H | M | **Implemented locally** on codex/public-route-cache. See B6 verification below. |
| B7 | D2 Weekly report GET persists streak recalculation | confirmed bug | M | H | M | **Implemented locally** on codex/read-only-weekly-report. See B7 verification below. |
| B8 | D1 Effective query and lock deadlines unknown | needs verification | H | M | M | **Implemented locally** on codex/interactive-db-deadlines. Provider verification remains open. See B8 below. |
| B9 | A1 Logout clears credentials but issued JWTs remain valid | optional improvement | H | H | H | **Implemented locally** on codex/session-revocation. Review the restoration availability tradeoff and rollout checks below. |
| B10 | B2 Exact-minute reminders can be missed | confirmed bug | M | H | M | Implemented and tested · bounded catch-up, single scheduler. See limitations below. |
| B11 | B3 Opt-out while a digest is queued | needs verification | M | M | L | Already covered by B4 · rechecked consent before dispatch. |
| B12 | D4 Heatmap SQL includes an extra day and uses a different clock | confirmed bug | M | H | M | Implemented and tested · owner-local inclusive 365-day window. |
| B13 | F2 Aggregate loads and decodes all progress history | optional improvement | M | H | M | Implemented and tested · projected chart fields and weighted counts. |
| B14 | B1 Sequential reminder loop does DB work before time checks | optional improvement | M | H | M | Implemented and tested · batch daily tracking without losing idle dates. |
| B15 | F3 Overview and rankings repeat leaderboard work | optional improvement | M | H | L | Implemented and tested · overlap sharing for anonymous reads only. |

## Later client and maintenance work · local results below

| Rank | Finding | Classification | Impact | Confidence | Fix risk | Next step |
|---|---|---|---|---|---|---|
| N1 | M2 Mid-session mobile 401 handling varies | confirmed bug | M | H | M | Implemented and tested · confirm expiration for the matching mobile token. |
| N2 | F1 Six initial dashboard reads | optional improvement | M | H | M | Implemented and tested · request ordering. Deferral was not justified. |
| N3 | F5 Two review refresh triggers | optional improvement | L | H | L | No change justified · one due and one history read per save. |
| N4 | Deployment and provisioning drift | optional improvement | M | H | M | Implemented and tested locally · see RELEASE-CHECKLIST.md. |
| N5 | Tracked virtual environment | optional improvement | L | H | M | Implemented and tested · clean lock installation before untracking generated files. |

## Already addressed or packaged

- dc03439 is the last documented production baseline. Pool recovery, temporary session failure handling and owner-only progress protection are retained. c8fab4e remains the documented fallback.
- 67b20e4 already packages leaderboard counters, the private-chart explanation, removal of a redundant profile stats call and hover rendering improvements. Package SHA-256 c906616d5c712eb18836e5239dddf98101230b242a54c94233640eb11831a103 matched locally. Public dashboard sections already have retries. Other users’ private charts remain an intentional access boundary.
- The previous authorized production SRS reset and off default were recorded separately. B4 addresses future provisioning and missing preferences. No live check or settings operation was performed here.

## B3 verification · local only

Combined mode waits up to 60 seconds for Uvicorn lifespan startup and listener binding before starting Discord. Unexpected API or bot termination fails the process so an external supervisor can restart it. SIGINT and SIGTERM request orderly shutdown. Standalone launch paths remain separate.

Seven subprocess checks in tests/test_launcher_supervision.py passed using real loopback Uvicorn, a fixture ASGI lifespan and a simulated Discord client. They cover startup failure, occupied port, both unexpected component returns, SIGINT, SIGTERM and standalone modes. Full local backend suite including these checks passed 131/131 in 17.42 seconds with two deprecation warnings. No production, systemd restart or live Discord check. A running but unresponsive API still requires external health monitoring.

## B1 and B2 · transactional saves and durable retry protection implemented locally

Branch codex/submission-receipts builds on 2035b97 and the existing transactional saves. Apply 007_submission_receipts.sql as the trusted backend owner before releasing the API, then the clients. Verify owner access under RLS and denial for direct client roles before rollout. No startup migration or history backfill. Only disposable local PostgreSQL was used.

The authenticated user and Idempotency-Key UUID identify a save. A per-user transaction lock serializes the receipt lookup, submission and receipt insert. Matching retries return the original response. Changed input or operation returns 409. Receipts keep the normalized request digest, response, key, owner and timestamp until account deletion. Monitor table growth. Never silently fall back to unkeyed writes on a receipt error.

Web and Flutter retain one unresolved action per endpoint in the mounted form or user provider. Retry unchanged input there after an ambiguous failure. An acknowledged repeat or changed submission gets a fresh UUID. Replacing the pending action, remounting, reloading or restarting can lose the key. Check saved history before resubmitting then. Legacy clients and Discord without stable IDs retain previous behavior and can duplicate a committed save on retry.

Local evidence: 143 backend tests passed with three deprecation warnings. Twelve receipt tests cover migration replay, rollback, post-commit response loss, concurrent replay, conflicts, intentional repeats, account isolation, malformed IDs and private note exclusion. Web build, submission-validation.cjs, 36 session/dashboard checks and two profile checks passed. Flutter passed 13 tests and targeted analysis. Client checks use fixtures. Production roles, live devices and live services remain unverified.

## B4 · Revision Bank opt-in, local only

Fresh installations and application-created settings default to off. Account repair uses an explicit false even with a legacy true database default. Schedule resets leave existing enrollment untouched. Owner and admin controls still permit explicit changes without deleting history. Missing or null flags deny access and delivery. Existing true flags are honored because the stored boolean cannot distinguish who set it.

The daily job selects only active, enrolled users with due items. It checks again after Discord user lookup and before sending. Failed rechecks skip that recipient. Each confidence prompt also checks eligibility. An opt-out after the final check cannot recall an in-flight Discord send. Ordinary accountability reminders retain their independent schedule.

**Schema decision.** No new migration is required for these application paths. Fresh installation SQL cannot change an existing column default. Historical migration 006 used a true default. If an installation still has that default, an external writer omitting the column can still enroll users. For such installations only, separately approve a forward change setting the column default to false, with no row updates. The earlier production default change is recorded above and was not reverified. Do not rerun 006 or reset existing choices.

Local evidence from tests/test_srs_opt_in.py and the full backend run on disposable PostgreSQL with fake Discord delivery. All 151 tests passed in 20.17 seconds, including eight B4 cases, with three deprecation warnings. Coverage includes fresh and legacy defaults, missing and null settings, enrollment changes, preserved history, queued withdrawal, account deactivation, failed consent reads, prompt timeout and independent reminder delivery. No live Discord or production checks.

## B5 · Undo and daily posting eligibility, local only

Undo checks the removed entry's log date. Reviews and plans alone cannot keep that date posted. Remaining original progress and rest days retain credit. The latest timestamp still determines which entry is removed, with the larger log ID breaking ties. Deletion, daily flag adjustment and streak recalculation share the existing per-user submission lock and transaction. No revision schedule, reminder flag or unrelated date is rewritten.

Before the fix, four of eight initial checks failed on disposable PostgreSQL. Admin HTTP undo left a review-only day posted. Discord undo left a backdated streak intact for reviews alone or reviews plus plans. Injecting a streak failure left committed changes. The regression suite also checks remaining solves, ordinary progress, rest days, plan-only dates, empty history and undoing a plan or review after an original solve.

All 161 backend tests passed in 20.91 seconds with three deprecation warnings, including all ten tests in tests/test_undo_posting.py. The HTTP tests use local ASGI and Discord uses a simulated message. No production checks or retrospective repair of earlier incorrect flags were performed.

## B6 · Anonymous public route caching, local only

FastAPI now registers the wrapper for the redacted user directory, leaderboard (both slash forms), streak and consistency shortcuts, and analytics overview, topics and activity. Resolved query values identify entries. The per-request response object no longer participates in the key. The two leaderboard slash forms share the same typed response and cache. Convenience shortcuts have independent caches.

Requests carrying Authorization or the session cookie bypass reads and writes and receive private, no-store. Anonymous responses vary on Cookie and Authorization, with Age on hits. Profiles, owner progress, revision data and admin routes remain outside this cache. Each app instance holds up to 128 entries per handler for 60 seconds. Anonymous results may lag a write until expiry. Workers do not share caches and simultaneous cold misses may duplicate work.

Local ASGI probe with fixed adapter fixtures, three sequential anonymous requests per handler. Before the patch, 21 requests invoked the database helpers 21 times. Afterward, the same requests invoked them seven times. These are adapter calls, not SQL statement counts or a production latency estimate. On disposable PostgreSQL, spies around the real adapters confirmed one cold call, no further calls for repeats, one per changed valid input, and a new call at 60 seconds using a controlled monotonic clock. Overview has no query parameters. Cookie and bearer requests each called through on every request.

Targeted public-cache and account-boundary suites passed 22/22. Full backend suite passed 171/171 in 22.62 seconds with four deprecation warnings. Tests include response model validation, aliases, changed pagination, sorting, limits and time windows, failed-read recovery, authenticated bypass and owner-only isolation. No live traffic or proxy checks.

## B7 · Read-only weekly report, local only

The weekly-report GET resolves the owner without account repair and computes live streaks from daily statuses using the owner's local date. It uses the same status rows for the selected week's totals, avoiding a second status query. Current and previous reports retain the existing week boundaries, log counts, topics and live streak semantics. Missing or stale stored streaks stay untouched. A missing user returns 404 without provisioning, even if a legacy installation has orphaned records. Other account lookups retain their repair behavior.

Before the fix, PostgreSQL rejected an INSERT in three route tests with read-only transactions. Afterward, all 27 focused report, timezone, undo and account-boundary tests passed. The route tests enforce transaction_read_only on every checkout, compare stored snapshots and assert exact report data for current, default and previous weeks across a year boundary. They cover numeric IDs, aliases, cookie and bearer sessions, anonymous and non-owner denials, private/no-store responses, empty activity and absent or stale streak rows. Scheduled summary generation with sending disabled and explicit recalculation still persist results.

The report still reads all daily statuses for live streaks. It does not repair historical data or guarantee a single snapshot across separate status and log reads. No live service checks.

Full backend suite on disposable PostgreSQL passed 175/175 in 22.72 seconds with four deprecation warnings.

## B8 · Interactive execution deadlines, local only

### Evidence and scope

The pre-change application pool on disposable PostgreSQL reported statement_timeout and lock_timeout both zero. A 250 ms sleep completed in 251 ms and an advisory lock waited 251 ms until explicitly released. No application SQL limit was installed. This confirms the local gap only. It does not establish the cause of a production failure.

- Connection acquisition retains the existing five-second dial-slot wait, five-second libpq connect timeout and at most one retry of acquisition/probe on transport failure. TCP keepalives and the TCP user timeout concern transport failure. None caps running SQL.
- Interactive API transactions and shared submission transactions (including Discord progress and undo) now default to DB_INTERACTIVE_STATEMENT_MS=5000 per statement and DB_INTERACTIVE_LOCK_MS=1000 per lock acquisition. These are configurable application choices, not measured provider values. Positive integer milliseconds only. A nonzero stricter inherited limit wins. Set lock below statement for distinct lock cancellation.
- Transaction-local set_config replaces the checkout probe for this scope. The setup statement itself uses inherited limits. Commit and rollback restore session settings. Scheduled jobs, startup, CSV exports and forced weekly summaries retain inherited limits. Discord work outside shared submission transactions retains its previous limits.
- Query cancellation or lock unavailability on interactive work uses the temporary database error path. No replay of application writes or automatic pool rotation. The database limits do not bound executor queues, pooler admission, stalled networks, cumulative transaction time or total HTTP duration. Web GETs currently have a ten-second per-attempt timer with one retry. Flutter uses separate 15-second connect, send and receive timers. No new HTTP cancellation or automatic mutation retry was introduced.

### Verification and rollout decision

On local fixtures, a 180 ms test limit canceled a three-second sleep in 181 ms (57014). A contended API submission with a 65 ms lock limit returned 503 in 96–121 ms across two runs. A separate row-lock test verified 55P03. Tests covered rollback after progress and review inserts, unchanged receipts, same-key recovery, preserved login, same backend PID reuse, stricter inherited session settings, and concurrent long-job isolation. The affected backend suite passed 70/70. The full backend suite passed 185/185 in 25.25 seconds with four deprecation warnings. Browser session tests passed 36/36, web retry checks passed, and Flutter passed 13/13 using fixtures.

Before rollout, with separate authorization, inspect effective statement_timeout, lock_timeout, idle_in_transaction_session_timeout and any supported transaction_timeout through the actual application role and Supabase transaction pooler. Verify transaction-local settings are permitted, effective and cleared across leases, including after cancellation. Check pooler queue, gateway and proxy deadlines, then compare ordinary slow endpoints and write lock waits against the proposed limits. Tune against representative tail latencies and monitor cancellations, 503 rates and pool pressure. No live provider settings were checked.

## B9 · Explicit logout and per-session invalidation, local only

### Scope

Existing migration 004 supplies revoked_tokens with a text primary key and revocation timestamp. No new migration. The disposable test fixture provisions 004 only after checking the database and schema. Startup requires the relation and does not provision it. The existing JWT library still verifies the configured signature algorithm and expiration. Newly issued sessions include an independent UUID. For older signed sessions without a jti, the revocation key is a namespaced SHA-256 fingerprint of the verified signed header and payload. No raw credential is stored. Identical legacy credentials represent one indistinguishable session.

Cookie-first selection remains unchanged. Logout inserts a single key idempotently before expiring browser cookies. Both web and Flutter wait for a confirmed response. Failed or ambiguous logout prompts retry. Until confirmation the device must be treated as signed in. An already committed revocation survives a lost response. Invalid or expired credentials require no database write. Flutter clears a definitive 401 locally without recursively attempting logout.

### Availability and release checks

Protected reads and writes and /auth/me consult the same indexed revocation store without a positive session cache. This adds one database lookup per verified request. Restoration no longer works independently of PostgreSQL. An unavailable revocation check returns 503 and leaves credentials intact for retry. It must neither accept a possibly revoked session nor turn a temporary outage into 401. This supersedes the earlier database-independent restoration description. No profile query or account repair is needed for /auth/me.

Before rollout verify the existing table, primary key and backend SELECT and INSERT permissions, visibility of all revocations under RLS, and exclusion of direct client access or deletion. Recheck session latency and pool pressure. Upgrade all serving API instances before relying on logout or shipping clients. Older binaries and a rollback to them ignore revocations. Older mobile builds only discard credentials locally. Requests already authorized may finish. No cleanup job was added. Retain keys at least through the maximum accepted token lifetime plus clock margin, and monitor table size.

### Local evidence

Synthetic cookie and bearer sessions covered same-account independent issuance, legacy credentials, expired and invalid tokens, repeated logout, both credentials present, protected progress and admin denial, lookup and write outages, and a lost acknowledgment after commit. The existing receipt failure injection now waits for the receipt insert so the preceding revocation lookup cannot trigger it. Focused backend tests passed 45/45. Full backend tests passed 192/192 in 22.81 seconds with four deprecation warnings. Flutter passed 17 tests, including replacement credentials and retry after failed logout. Targeted Flutter analysis reports two pre-existing context diagnostics in the profile SRS toggle at lines 418 and 427. No live OAuth, production, external Discord or physical-device validation.

Web build passed. Browser fixtures passed 39 session, dashboard and explicit logout checks, both profile checks and the submission retry script.

## B10 through N5 · local evidence from codex/remaining-audit

Base 78ec05e. Timings are measurements of synthetic fixtures, not production estimates.

### Delivery and calendar

- **B10** · bdbf959 and 6269b81. Before the change, the three-minute-late tick did not send and overlapping ticks with a failed delivery acknowledgment sent twice. A five-minute inclusive local catch-up window now covers each warning, final alert and escalation without crossing dates. Durable daily flags suppress acknowledged repeats across restarts. A per-process guard prevents repeated attempts after ambiguous delivery. Suppression favors avoiding repeat texts over automatic retries after a provider failure. A pre-dispatch database failure is retryable within the window.
- **B10 limit** · Run one scheduler. A crash after external acceptance but before recording success can still duplicate delivery on restart. Durable coordination across processes would require a separately reviewed outbox with a unique user, local date, stage and channel key, a lease, outcome and provider receipt. Even that cannot guarantee exactly-once delivery without provider idempotency or reconciliation. No schema change was made.
- **B11** · de11555, already covered. The fake sender test rechecked opt-out, deactivation and failed eligibility reads between selection and send. No second implementation. Withdrawal cannot recall a Discord send already in flight.
- **B12** · 713a040. An instant around leap day resolved to February 29 in Los Angeles and March 1 in Kiritimati. Real SQL excluded older and future solves and rests. Both windows contained 365 active dates. The web grid rendered 365 cells ending on the supplied day. Flutter counted distinct visible monthly dates while retaining the annual total.

### Measured backend work

- **B13** · 17c9c48. Five routed reads of 5,000 mixed entries, including plans, rest, reviews and legacy topics, had local medians of 223.9 ms before and 82.5 ms after. Full data payloads matched, including 9,000 topic mentions and 5,000 questions. The adapter still scans qualifying history. It skips unused text, plan/rest rows and unnecessary JSON re-encoding.
- **B14** · 8a8f1bd. Two idle ticks for 100 tracked accounts each went from 201 checkouts (176.57 and 137.68 ms) to two (10.69 and 6.68 ms). All 100 daily rows remained. Due recipients still receive an individual posting and delivery check before dispatch.
- **B15** · 48d7f5e. A simultaneous anonymous overview and top-five dashboard request previously made two ranking calls. Now it makes one. Repeating both within the TTL adds zero. Authenticated calls still make two. No new persistent cache or personalized sharing.

### Clients and release

- **N1** · 9b5d9b4 and 3119415. Mid-session 401 previously left the shell authenticated. Dio now asks the independent session verifier about the matching credential. A second 401 clears it. A replacement token, 403 or valid session is preserved. Offline or 503 verification retains credentials and offers retry. Requests are never replayed.
- **N2** · 95212ec. Three browser loads per viewport and concurrency setting with 100 ms simulated reads. With three slots, median heatmap readiness was 227 ms at both widths before and 124 ms desktop / 126 ms mobile after reordering. Gating three secondary reads yielded 125 / 121 ms but added 127 / 139 ms until lower content was ready, versus 95 / 93 ms after reordering. With six slots the median changed from 119 / 133 to 131 / 123 ms. Keep six independent reads and prioritize the heatmap. No universal speedup is claimed.
- **N3** · 95212ec. Each measured review on desktop and mobile produced one POST, one due GET and one history GET. React batched the updates. The browser regression checks these counts and preserves the existing behavior.
- **N4** · b9c8437. README setup now includes the two existing additional tables, correct local proxy and port. RELEASE-CHECKLIST.md distinguishes the recorded service layout from proposed versioned targets and covers rollback compatibility. Local startup and disposable provisioning were tested. Current service paths, grants, proxy and restore readiness require separate checks.
- **N5** · 6f4219b and db83e12. On Linux x86-64, Python 3.12.14 and uv 0.11.26, all 73 pinned packages installed from hash-verified wheels in a fresh environment and passed dependency checks. A clean source archive excluding venv passed 200 tests before index-only untracking. Git went from 7,548 tracked environment files to zero, with all 7,548 files still on disk. No history rewrite. Build new releases in separate directories because switching an old checkout across the removal commit can affect tracked files.

### Final regression evidence

The locked Python environment passed 202 tests with four deprecation warnings in 28.18 seconds on a fresh socket-only PostgreSQL database, including the final pre-dispatch recovery and email tests. Clean npm ci and production build passed. Chrome passed 39 session/dashboard/logout checks, two profile checks, 12 timed dashboard loads and two review flows. The web submission script passed. Flutter 3.44.2 restored its lock offline and passed 24 tests. Analysis still reports three pre-existing unused-code warnings in leaderboard/revision screens and two pre-existing asynchronous context notices in the profile tab. No external sending, live accounts, provider access, release switch or new migration.
