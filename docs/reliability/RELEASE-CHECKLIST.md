# DSABot release and recovery checklist

This branch is local. The incident review and P0 runbook describe earlier builds. The last recorded production baseline was dc03439 with c8fab4e as its historical fallback. Neither is verified as the current serving version or as a safe rollback for session revocation. Record the actual backend SHA, frontend manifest, service definition, environment source and active targets before a separately authorized rollout.

## Provisioning

- For an empty development database only, follow the README transaction for the base schema and existing 004 and 007 files. Use the trusted backend owner. Do not run the migrations directory in sequence. In particular 003 deletes data and 006 historically defaults enrollment to true.
- For an existing database, compare the catalog and permissions on an isolated restore first. Startup validates existing relations without creating them. Check revoked_tokens separately for full backend visibility and inserts, and submission_receipts for owner access, user foreign key, per-user UUID uniqueness and RLS. The startup guard does not validate receipts. Confirm neither table is writable by untrusted clients. Confirm the SRS default is false without changing existing choices.
- Missing tables or incompatible privileges require separate approval before any live change. Never bypass failed revocation checks or silently retry a keyed save without a key. Check timeouts and pooler behavior as described in BACKLOG B8. Confirm backup integrity with an isolated restoration and compare history counts and role access.

## Stage and switch only with approval

1. Confirm the actual systemd and reverse proxy paths. The historical service used /home/ubuntu/dsa-bot/dsa-accountability-bot with a shared /home/ubuntu/dsa-bot/venv and a real /var/www/dsabot directory. Those paths are not assumed to be symlinks. A first conversion requires a separate reviewed service and proxy change.
2. Stage the exact reviewed source in /home/ubuntu/dsa-bot/releases/REV with its own .venv built at that final path. Keep protected configuration outside the tree. Build the matching web bundle with npm ci and npm run build in frontend. Stage dist contents under /var/www/dsabot-releases/REV. Keep previous immutable assets available for open tabs.
3. For versioned operation use /home/ubuntu/dsa-bot/current as WorkingDirectory and its .venv/bin/python main.py as ExecStart. Use one scheduler, one API worker and restart-on-failure. Serve /var/www/dsabot-current with SPA fallback, strip /api for browser reads, preserve /auth and the direct mobile API routes. Confirm index revalidation and private no-store headers. Never run a second bot for smoke tests.
4. Rehearse on disposable services first. Record the prior pair of release targets. During a protected cutover switch the backend link atomically on its filesystem, restart the combined unit once and verify /health, /status, database, gateway and scheduler readiness. Switch the web link only after the API passes. Confirm asset hashes, owner login and refresh, foreign-user denial, first heatmap, keyed save and replay, logout and independent-session survival. Use designated synthetic accounts on isolated infrastructure until live testing is separately approved.

## Failure and recovery

Keep maintenance protection in place on startup failure, privacy regression, session loss, unexpected duplicate saves or persistent errors. Restore the previous matched backend and web targets atomically per filesystem, restart the single service and repeat readiness and privacy checks. A binary predating B9 can accept revoked sessions and one predating receipts can duplicate saves. Do not reopen traffic on such a fallback without an approved mitigation. Prefer a forward fix if no compatible pair exists. Never restore a database, replay writes, reset enrollment or drop additive tables as a routine code rollback. Keep incident evidence and reconcile any uncertain submissions.
