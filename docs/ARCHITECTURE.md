# Architecture and developer notes

This page is for people changing the code. The [README](../README.md) covers installing and using the terminal.

## Processes

Two local processes run by default on `127.0.0.1`, plus an optional legacy V4 backend (`--with-v4`).

| Piece | Default port | Role |
|---|---|---|
| Terminal UI | `6950` | `terminal/server.py` (stdlib only): serves `terminal/static/` (plain HTML/CSS/JS, no build step), `local/dashboards.json`, saved state, `/x/*` computed views, and lazy `/api/keys`, `/api/ai/*`, `/api/chat/*`. |
| Data backend V5 | `6900` | OpenBB Platform 5.0 in `.venv-v5` (default), wrapped by `scripts/run_backend.py`. |
| Legacy backend V4 *(opt-in)* | `6901` | OpenBB 4.7 in `.venv-v4` (~480 MB extra) for legacy cards (FMP, Intrinio, Finviz, EconDB, WSJ). Opt-in via `--with-v4` (`--skip-v4` forces V5-only). |

The browser calls the backends directly for raw OpenBB widgets and calls the UI server for `/x/*` views. `scripts/launcher.py` (wrapped by root `.cmd`/`.sh` files) manages install, start, stop, restart, tests, and checks. Ports resolve in order: CLI flags (`--ui-port`/`--v5-port`/`--v4-port`), env vars (`TERMINAL_*_PORT`), `local/run/ports.json`, defaults.

**Supervision:** Each service runs under `launcher.py run <svc> --log` (5 MB `RotatingLog`). Abnormal exits (including watchdog exit `75`) restart after 2, 5, 15, 30 s; 5 crashes in 10 min writes `local/run/<name>.stopped.json`. `stop` kills only PIDs recorded in `local/run/*.json`. `start` re-applies `local/api_keys.env` whenever it changes. Windows 10/11 is officially supported; `.sh` scripts are experimental/untested.

## File map

```
scripts/launcher.py          CLI entry: install/start/stop/restart/status/logs/keys/smoke/health/dashboards/test/gate/check/snapshot/diff/update/query/mcp/shortcut/run
scripts/updater.py           GitHub release check, ZIP verification, staged in-place update with rollback
scripts/install.ps1          Windows installer behind Install.cmd (MAX_PATH <= 83-char guard, installs uv, runs launcher.py install)
scripts/installer/           Inno Setup 6 per-user installer (libre-terminal.iss, build_installer.ps1), winget manifests, experimental build_macos_dmg.sh
scripts/run_backend.py       V5/V4 backend wrapper: PATCHES registry, disk cache, request guard, 45 s freeze watchdog
scripts/build_dashboards.py  Dashboard generator engine -> local/dashboards.json (specs in scripts/dashboards/{layouts,overrides,moved}.py)
scripts/build_demo.py        Static GitHub Pages demo generator under docs/ (--static-only syncs docs/demo/static from terminal/static)
scripts/apply_keys.py        local/api_keys.env -> ~/.openbb_platform/user_settings.json
scripts/check_sources.py     Source-contract check (--offline or live)
scripts/project_check.py     Snapshots, diffs, encoding/ruff/hygiene/source/state/notes checks, release ZIP & installer staging
scripts/smoke_test.py        Live smoke checks against running backends
scripts/health_check.py      Paced live card health sweep -> local/notes/health-YYYY-MM-DD.csv
scripts/gate.py              Release gates G1-G5 (launcher.py gate) -> local/notes/gates-YYYY-MM-DD.json
scripts/probe.py             Stdlib live probe: status counts, p50/p95 latency, envelope assertions
scripts/tests/               Parallel offline test suite (run_all.py), headless browser suites, _fixtures.py fault seam, fake Nostr relay
terminal/server.py           UI server, admission control, Host/Origin/CSP security, state persistence, lazy API mounts
terminal/mcp_server.py       Local MCP stdio server and CLI query runner over audited /x/* views (+ turn-scoped workspace_* tools)
terminal/mcp_outside.py      What other AI apps get over MCP: read-only tools, plain descriptions, private data refused
terminal/mcp_filter.py       Last step before an answer leaves for another app: keys, folders, key status and size (200 KB)
terminal/public_data.py      Allowed list: the views and data routes other apps may read; whatever is not listed is private
terminal/version.py          Single VERSION constant shared by server, /api/config, project_check, updater
terminal/expr.py             Safe AST arithmetic & financial formula evaluator
terminal/dpapi.py            Windows DPAPI sealing (0600 fallback elsewhere)
terminal/keys_api.py         Same-origin /api/keys handler and sealed AI key vault (local/ai/keys.sealed)
terminal/ai/                 Lazy-loaded Agent Workspace backend (discover, probe, model_lists, providers, acp_client, http_client, datasets, tools, skills, workspaces, verify, service, http_api)
terminal/chat/               Opt-in lazy-loaded Nostr Libre Chat (crypto, events, relay, room, dm, moderation, cards, store, service, http_api)
terminal/composite/          Computed /x/* views by topic (core/, markets/, rates/, credit/, macro/, geo/, gov/, equity/); core/{contract,num,http,cache}.py, warm.py
terminal/news*.py            News: news (feeds, /x/news), news_companies and news_entities (which company a headline means), news_days (stories beside sessions), news_lists (private watchlists), news_rank, news_story, news_themes, news_topics
terminal/day_close.py        The close of a session missing from Yahoo's daily bars, used by the data backend and the views
terminal/congress_store.py   Keeps the data backend's bills, laws, calendars and roll calls current; usda_ers.py repairs three USDA readers (both installed by run_backend.py)
terminal/*.py                Standalone view modules (banks, bonds, bond_math, cds, policy_path, ois_calendar, vol_regime, cot_semiweekly, cryptovol, crypto_perps, crypto_onchain, securitized_math, links, econcal, earncal, multpl, keydev, heatmap, valuation, risk, etfs, optionsx, fred_public, chart_drawings, xwidgets, columns, option_math, redact, extra_origins, local_paths)
terminal/health.json         Upstream-broken functions parked as click-to-load in Data Explorers > Data status
terminal/static/             Build-free browser UI: request.js (sole fetch() caller), app.js, widgets.js, table.js, statements.js, news.js, transcript.js, grid.js, controls.js, selection.js, entities.js, md.js, securities.js, chat.js, ai.js (lazy), app.css
config/                      api_keys.example.env, requirements-v5/v4 lock files, mcp.example.json
ruff.toml                    Static lint config for terminal/ and scripts/
```

## Dashboards and the generator

`scripts/dashboards/{layouts,overrides,moved}.py` define the dashboard tree (**28 dashboards, 121 tabs, 827 widget placements**) and card metadata; `scripts/build_dashboards.py` compiles them into `local/dashboards.json` on every start. Run `scripts/build_dashboards.py --report` for live counts and coverage: **100% of backend functions must stay placed with 0 fallback** (upstream-broken endpoints are parked in `terminal/health.json` under *Data Explorers > Data status*).

- **DSL helpers:** `W(endpoint)`, `X(view)`, `M(preset)`, `C(group, fact)`, `LIB(title, selectors)`, `CURVE()`, `METRICS`, `PERF`, `WATCH`. Relative date defaults support `"@days:-90"`, `"@bday:-1"`.
- **Stability & routing:** Tab and card IDs (`<tab>-<n>`) are persisted in user state — never renumber; track renames/moves in `RENAMED_TABS` and `MOVED_UIDS` (`scripts/dashboards/moved.py`). `CONCEPTS` groups multi-provider equivalents (`mk`, `sym`, `rn`/`dp`/`p`, `paid`); `app.js routeItem` automatically picks the first free member covering the ticker's market (`T.marketOf`), honoring a user's `srcsel` pick when it covers the ticker and falling back to routing if a picked member is removed.
- **Units:** Declared per column (source format, `columns.classify()`, or `columns.UNITS`/`columns.X_UNITS`), never inferred from numeric values. `test_columns.py` fails on undeclared percent/yield columns.

## Source, envelope, caching & budget contracts

Defined and validated in `terminal/composite/core/{contract,num,http,cache}.py`:

- **Envelope (`contract.py`):** Every `/x/*` success carries `sources: [{name, detail, url}]`, `as_of` (or `as_of_na`), `status` (`ok|partial|stale|fallback`), and `notes`. `TERMINAL_STRICT_CONTRACT=1` (all offline tests) raises on violations. Every non-2xx error (`/x/*` and `/api/*`) returns `{error: {kind, message, retryable, retry_after?}, detail, sources}` with kinds `input`, `not_covered`, `upstream`, `rate_limited`, `timeout`, `unavailable`, `internal`. Parameters are validated before execution; `contract.COVERAGE` declares `global`, `us_only`, or closed symbol sets so uncovered tickers return `not_covered` before any network call.
- **Numeric boundary (`num.py`):** Parse every source number with `C.num(x)` (finite float or `None`; strips placeholders like `999999.99`). Derived figures pass through `C.banded(metric, x, what)` (`BANDS`), blanking implausible values with a note.
- **Outbound HTTP (`http.py`):** All outbound fetches use `fetch(url, provider=..., parse=...)` governed by `PROVIDERS` (timeouts, retries, concurrency cap, `min_interval` pacing, 429 cooldown capped at 600 s, outage gate, User-Agent). OECD and Nasdaq are never retried.
- **Completeness & caching (`cache.py`):** `cache(key, ttl, fn, disk=False, partial_ttl=None)` is the sole caching primitive (monotonic in-memory TTLs, 2,000-entry `LRUDict` caps, 10 s negative cache). Functions that lose a source return `Partial(value, missing=[...])` or call `partial_from(e, what)` — partial/stale answers are held briefly (`60 s`), never written to disk, and propagate `status="partial"` + notes through nested caches (via `C.cf` pools). Substitutions call `note_fallback(source, reason)` (`status="fallback"`, cached normally with notes). `test_cache_lint` rejects new silent `except CompositeError` swallows.
- **Time budgets:** `contract.ROUTE_BUDGETS` is the single timeout table (served via `/api/config` `budgets`; browser adds +5 s). `dispatch` sets a request deadline; `fetch()` clamps outbound timeouts to remaining budget minus 1 s so slow sources degrade cleanly instead of hanging cards.
- **One SEC limit (`sec_pace.py`):** at most 9 requests a second to `sec.gov` hosts in all: the page server and each data service have a fixed share, counted where a request is written. Other AI apps come last in every queue; their own program (`mcp_server.py`) has no share and borrows each turn from the page server (`POST /api/sec-turn`).

## UI server (`terminal/server.py`) & saved state

- **Admission & endpoints:** Max 24 concurrent `/x/*` slots (`TERMINAL_X_SLOTS`, 5 s wait -> `503 unavailable`); page/static/state/status/keys/ai/chat never wait for a slot; other AI apps share 4 slots of their own (20 s wait). `admission.Watch` gives a slot back as soon as its client has gone. `HEAD` on `/x/*` returns 405. Static files use ETag `304`; JSON/text responses gzip. Daily `local_paths.prune_local()` trims stale cache/freeze files (`<= 250 MB`; history stores such as `consrev_*`, the EPS consensus seen on each visit, are never trimmed).
- **Security:** Strictly `127.0.0.1` with Host allow-list (`127.0.0.1`/`localhost`, blocking DNS rebinding). Same-origin (`Origin`/`Sec-Fetch-Site`) enforced on `/x/*` and all state/control writes. Optional `TERMINAL_EXTRA_ORIGINS` (exact `scheme://host[:port]`, no wildcards) grants read-only access to `/widgets.json` and `/x/*` only — never state/keys/restart/chat/AI. CSP sets `script-src 'self'`, `object-src 'none'`, `X-Frame-Options: SAMEORIGIN`, `nosniff`, `no-referrer`.
- **Saved state (`local/state/state.json`):** Revision-checked (`_rev`, stale `PUT` -> `409`), written atomically with daily backups; corrupt files are moved aside and restored from backup (else `503`). Only `dashboards` marks tabs edited (v4 per-card override records merged over defaults); `groups`, `watchlists`, `wlsel`, `peers`, `libsel`, `srcsel`, `viewsel`, `colsel`, `cardview`, `ui`, `last` are preferences that never mark a tab edited (`ctx.setPref`). TradingView chart drawings save beside it in `local/state/chart-drawings.json` (per-ticker rev, merge on 409, capped at 1,000 drawings / 256 KB per ticker, 5,000 tickers).
- **Private lists (`POST /api/list-view/<view>`):** The symbols of a watchlist or peer list reach the views that need them (quotes, comps, filings, risk, news) in a same-origin POST body, never in an address. AI tools and MCP read `/x/*` only and cannot ask for them. `news_lists.py` states what each news source can see of a list.
- **Libre Chat (`terminal/chat/`):** Off at every launch and imported lazily only after `POST /api/chat/enable`. Closed rooms and NIP-17/59 gift-wrapped DMs derive Libre-Terminal-only HKDF keys over NIP-44 v2 (`crypto.py`, `room.py`, `dm.py`, no public profile or moderator); local SQLite WAL + DPAPI-sealed secrets (`store.py`, registered with `redact.py`); strict `wss://` allow-list, 16 KiB event cap, 60/s pre-decrypt cap, per-author flood caps, local mutes, DOM-safe `textContent`-only drawer (`chat.js`).

<!-- ai-providers-start -->
### Agent Workspace (`terminal/ai/`, `terminal/dpapi.py`, `terminal/keys_api.py`, `terminal/static/ai.js`)

- **Lazy & isolated:** Backend imports on first `/api/ai/*` request; `ai.js` loads only on demand; workspaces (`local/ai/workspaces/<id>.json`) never touch `state.json` until explicit **Save as Dashboard**.
- **Confinement:** Local CLIs (`claude` stream-json, `codex` app-server over stdio, and `agy`, `gemini`, `opencode` via ACP) run in a fresh `%TEMP%` folder outside the repo. ACP advertises zero client capabilities. Codex uses ephemeral read-only threads with other MCP servers disabled. The client denies non-`libre-terminal` tool requests, supplies an ephemeral per-turn `X-LT-Turn-Token`, and kills the process tree on cancel or timeout. Local-Only Private Mode blocks non-loopback local endpoints. BYOK keys are DPAPI-sealed on Windows, kept in an owner-only file (0600) on macOS and Linux, and require Cloud Privacy Notice acceptance.
- **Finding the CLIs (`discover.py`):** Looked for anew on every check: the program the person chose (`local/ai/cli-paths.json`; while it exists, no other copy is shown or started), this process's PATH, the PATH a new window would get (registry, `/etc/paths`), installer and package-manager folders, copies inside desktop apps (including the Codex Store package) and editor extensions, then npm's own prefix. Never run: anything in the current folder or a project, anything another account can change (Windows access lists, POSIX modes), a desktop app's launcher. Package-manager `.cmd` wrappers are read and their target is started directly. A path never reaches the browser; the one exception inbound is the path a person types, checked before it is saved and never repeated.
- **States & models (`probe.py`, `model_lists.py`):** `ready`, `signed_out`, `too_old`, `app_only`, `not_found`, `blocked`, `failed`, each with one next step. Models and thinking levels come from the tool (Claude Code `initialize`, Codex `model/list`, `agy models`, ACP `session/new`, `opencode models`), the provider's `/models` or the local server; no list is written in the code. The model is remembered per provider. A CLI that refuses the saved model answers once more with its own default and a `notice` in the chat; API and local providers get no stand-in, only names to choose from. Add a CLI: `providers.CLIS`, its places in `discover.py`, a probe and `HELP` in `probe.py`, fakes in `test_ai_tools.py`.
- **Tools & grounding (`tools.py`, `datasets.py`, `verify.py`):** Read-only audited `/x/*` views + `sec_8k`, `sec_filing_text`, `data_read`, AST `calc`, `find_widgets`, and turn-scoped `workspace_*` tools (capped at 12 live cards / 24 items). Tool outputs wrap in `<<<UNTRUSTED_DATA>>>` fences; large tables store server-side in `DatasetStore` and return compact digests; `verify.py` scans reply figures and marks any figure found nowhere in the turn's shown payloads or `calc` results inline (`.ai-unverified`).
<!-- ai-providers-end -->

## Adding a view, a source, or a fix

A new `/x/*` view touches (use the newest comparable view as template):
1. Fetcher module in `terminal/composite/<area>/` using `core/http.py` (new hosts get a `PROVIDERS` entry with probed limits in a comment).
2. Route in `ROUTES` (`terminal/composite/__init__.py`) following the source/envelope contract, declaring units (`columns.X_UNITS` or format) and `contract.COVERAGE`.
3. Card definition in `terminal/xwidgets.py` (shared automatically with MCP and Agent Workspace).
4. Placement `X(view)` in `scripts/dashboards/layouts.py` (+ `TITLES`, `SORTS`, `CONCEPTS` if multi-source); verify `build_dashboards.py --report` keeps 100% placed, 0 fallback.
5. Offline test with hand-computed expectations + contrasting second input (`test_contract`, `test_sources`, `test_generator`, `test_columns` catch missed wiring).

An OpenBB endpoint needs only step 4 (`W(endpoint)`) plus column presets/units. Fix provider failures at the right layer: timeouts/throttling -> `PROVIDERS`; critical-path OpenBB fetcher -> thin tested fetcher under `terminal/` (or `Patch` in `run_backend.py` only when the backend must change); broken long-tail OpenBB endpoint -> park in `terminal/health.json`; replaced source -> visible `status: fallback` + note.

## Runtime patches (`scripts/run_backend.py`)

Applied in memory at backend startup (never edit `.venv-*`). Every patch is a `Patch(id, title, install, critical, targets)` entry in `PATCHES`; outcomes write to `local/run/patches-<name>.json` (checking package versions against `VERIFIED` ranges) and feed *Data Explorers > Data status*. Critical patch failures fail G2; `test_patch_registry.py` verifies registration and application on `.venv-v5`.

Key runtime behaviors enforced by patches:
- **Concurrency & reliability:** blocking fetchers/routes offloaded to worker threads; `yfinance` crumb/cookie race guards; `ClientSession` leak reclamation; Nasdaq request slot pacing; `Guard` ASGI layer (Host/Origin/CORS/redaction); `_GuardedStream`; 45 s freeze watchdog (`STARTUP_GRACE` 240 s -> thread dump + exit `75`).
- **Backend disk cache (`CACHE_POLICY`, `local/cache/backend/`):** TTLs 3 h (FiscalData, CFTC, Fed, FRED), 6 h (EIA, BLS, ECB), 12 h (USDA, IMF, JODI, OECD), 24 h (Fama-French); bounded 45–55 s first-wait (background fill continues); stale-on-error up to 14 d; `X-Terminal-Refresh: 1` bypasses.
- **Data accuracy repairs:** Yahoo FX bars closed at 17:00 NY; day change computed from previous close (incl. TradingView legend); Yahoo ETF last price & EU trailing null-close repair; SEC standalone quarters chained by period start; Cboe 403 substituted with Yahoo + local Black-76 (`terminal/option_math.py`, flagged via `X-Terminal-Fallback`); Nasdaq calendar lag & ETF fallback; TradingView chart drawing endpoints (`/_terminal/chart_drawings`).

## Tests & checks

Run with `.venv-v5\Scripts\python.exe` (Windows) or `.venv-v5/bin/python` (macOS/Linux):

```text
python scripts/launcher.py test [pattern...] [--fast]  # parallel offline suite (PowerShell on Windows; --fast skips headless browser suites)
python scripts/launcher.py check                       # BOM/LF/CRLF, AST/JSON, ruff, hygiene/secrets, offline sources, state, START.md
python scripts/launcher.py snapshot / diff [--stat]    # publishable snapshot zip & diff
python scripts/launcher.py restart ui [--dashboards]   # ~2 s UI restart (restart backends for run_backend.py)
python scripts/launcher.py logs [ui|v5|v4] [--errors]  # tail logs, freeze dumps, patch counts
python scripts/launcher.py query <view> k=v --json     # query any audited /x/* view (--list names views)
python scripts/launcher.py health / gate [--offline]   # paced card health sweep & G1-G5 release gates
python scripts/check_sources.py [--offline]            # source-contract verification
python scripts/probe.py --view <v> --inputs ...        # concurrency & p50/p95 latency probe
python scripts/build_demo.py --static-only             # sync docs/demo/static after editing terminal/static/
```

`scripts/tests/run_all.py` executes every `scripts/tests/test_*.py` module in an isolated process with a temporary `local/` directory (never writing owner `state.json`). Shared fault injection (`fault()`, `serve()`, `fixture()`) lives in `scripts/tests/_fixtures.py` over the single `composite._transport` seam. Headless Edge/Chrome suites (`test_frontend.py`, `test_viewing.py`, `test_legend_change.py`, `test_chart_drawings.py`, `test_demo.py`) run automatically; `--fast` skips the first three; `test_lifecycle.py` requires `--live`.

## Conventions & Python/MCP usage

- **Dependencies:** `server.py`, `launcher.py`, `health_check.py`, `project_check.py`, `gate.py`, `probe.py`, and `mcp_server.py` stay stdlib-only. Overall, no dependencies beyond `.venv-v5` (`config/requirements-*.lock.txt` stay pinned; OpenBB is treated as a frozen catalogue) and no front-end build step.
- **Composite imports:** `terminal/composite/` submodules import `composite as C` and look up cross-module helpers via `C.<name>` at runtime so offline tests can monkey-patch cleanly.
- **Encoding & isolation:** UTF-8 without BOM; LF on `.py/.js/.css/.html/.json/.md/.sh/.toml/.in/.env/.txt/.yaml/.yml/.csv`, CRLF on `.cmd/.bat/.ps1` (`.gitattributes` + `launcher.py check`). Never write outside `local/` at runtime or commit `local/`.
- **MCP & CLI:** `config/mcp.example.json` configures `libre-terminal` (`launcher.py mcp`, audited `/x/*` tools); copy to `.mcp.json` (git-ignored). OpenBB's own `openbb-mcp` is installed but not configured: an app connected to it can write files in this folder, call web addresses it is given and use the saved data keys. A new view is refused to other apps until it is listed in `terminal/public_data.py`. Direct Python uses `.venv-v5`'s `from openbb import obb`, or shell queries via `launcher.py query`. `launcher.py mcp --self-test` says whether the MCP server is installed and answers on this computer; it asks no data provider and cannot see whether another app is connected.
