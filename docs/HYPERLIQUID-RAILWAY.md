# Selkie Research — Railway Hyperliquid worker

This is a separate Railway container service. It does not run Libre Terminal, OpenBB, the seasonality bot, or any trading functionality. It uses only native Hyperliquid public data and SQLite. A volume is required; the process fails startup if Railway has not attached one at the configured data path.

## Deploy through the Railway dashboard

1. Open your existing Railway project, then **New > GitHub Repo** and select `thegrandmaster/libre-terminal` (your fork). Name the new service `hyperliquid-worker`. If asked, configure source branch `research/hyperliquid-native`. Leave root directory unset (repository root).
2. In service **Settings > Build**, choose Dockerfile, and enter `deploy/hyperliquid/Dockerfile` for Dockerfile Path. Alternatively set `RAILWAY_DOCKERFILE_PATH=deploy/hyperliquid/Dockerfile` as a service variable.
3. Attach a Volume to this service, mount path **/data**. The project keeps data at `/data/hyperliquid-cohort.sqlite3`. Do not delete the volume when redeploying. Enable volume backups if desired (check costs).
4. Set `TERMINAL_LOCAL_DIR=/data`, `HL_INTERVAL_SECONDS=300`, `HL_DISCOVERY_SECONDS=120`, `HL_BACKFILL_DAYS=90`. The latter may be set to 0 to disable the initial free API replay. No API credentials, no start-command override required. Use one replica only and disable serverless sleep. Set restart policy On Failure. You may set a healthcheck path `/healthz` (liveness only).
5. Deploy. The Docker build runs the offline tests. In deploy logs look for `worker: started`, then discovery candidate and qualified counts and snapshot results. Errors and no-cohort states are explicit. Discovery retries absent coins hourly; current cohorts are fixed. Initial backfill runs once per cohort and day-count, retries errors hourly; not every wallet has 90 days of retained fill coverage. No paid S3 access.
6. Confirm Railway's volume usage and worker metrics over the first 24–48 hours. Do not configure Railway to restart on every no-cohort state; normal sparse discovery needs time.

No public domain is needed for collection. The optional exporter below is disabled unless configured. Never give the worker a trading private key.

## Optional cloud history sync to the desktop terminal

Use only if you want to retrieve the worker database from outside Railway:

1. Generate a random secret locally (Python: `python -c "import secrets; print(secrets.token_urlsafe(32))"`). Set it as service variable `HL_EXPORT_TOKEN`. Do not commit the value or share it in chat. Create a Railway public HTTPS domain for this service. The only data endpoint is `GET /snapshot`, authenticated by Bearer token; healthcheck is liveness only. Snapshot size is limited to 32 MiB. A consistent SQLite backup is made when requested; no API credential or other local directory is exported. Keep the token secret and rotate if exposed.
2. On the desktop, check out the same research branch and set `HL_WORKER_URL` to the HTTPS domain and `HL_EXPORT_TOKEN` to the same secret in the current shell. Run `python scripts/sync_hyperliquid.py`. The separate local file `local/hyperliquid-cloud.sqlite3` is atomically replaced only after SQLite validation. Local research history is not overwritten. The script refuses non-HTTPS and redirects.
3. Set `HL_CLOUD_READ=1` in the environment used to start the desktop terminal. The Crypto > Hyperliquid Research whale summary and history then use the downloaded snapshot read-only. The individual positions card still queries the public API for current positions of the exported cohort. The market/funding views are direct API calls as before. Sync again for updated history; older than 15 minutes is labelled stale. To use the local database again, unset HL_CLOUD_READ. Do not enable cloud-read mode on Railway itself. This worker uses automatic cohorts; the optional local manual wallet override is intentionally not exported.

The exported database is a research snapshot, not an externally available trading API. No public domain or token is necessary if you only collect and use Railway volume access later.

## Indicative running costs

Railway charges for measured RAM, CPU, volume usage and outbound transfer; no live usage has been measured yet. Start with one replica and monitor the incremental cost. See [Railway pricing](https://docs.railway.com/pricing/plans) and [Volumes](https://docs.railway.com/volumes).


### Asset chart storage and optional CVD

The worker now records a daily OI snapshot (latest received per UTC date) and periodically persists complete daily funding sums. Existing SQLite volumes migrate additively. Desktop users sync the snapshot as before. CVD is disabled by default; set `HL_CVD_ENABLED=1` to enable the continuous public trade WebSocket for all four assets. It may add CPU, memory and bandwidth usage; monitor Railway metrics before extrapolating cost. Only aggregated complete hourly trade buckets are stored (90-day retention). Do not expect historical OI, observed P&L or CVD before collection, and leave gaps unfilled. No trading keys are required.
