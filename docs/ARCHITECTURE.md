# Architecture and developer notes

This page is for people who change the code. The [README](../README.md) covers installing and using the terminal.

## Processes

Two local processes by default, plus an optional third (legacy) backend with `--with-v4`. All of them bind to `127.0.0.1`.

| Piece | Default port | What it is |
|---|---|---|
| Terminal UI | 6950 | `terminal/server.py` (standard library only) serves the page in `terminal/static/` (plain HTML, CSS and JavaScript, no build step), the built dashboards, saved state and the views the terminal computes itself (`/x/*`). Once the opt-in Libre Chat is enabled it also hosts `terminal/chat/` (one outbound `wss://` connection per Nostr relay); while it is off it opens no relay connection. |
| Data backend V5 | 6900 | OpenBB Platform 5.0 in `.venv-v5`, the default backend. |
| Legacy backend V4 *(opt-in)* | 6901 | OpenBB 4.7 in `.venv-v4`, kept for sources V5 dropped (FMP, EconDB, Finviz, Intrinio, Polygon, Tiingo and others). Opt-in with `install --with-v4` and `start --with-v4`. `--skip-v4` forces V5-only, even with `--with-v4`. |

**V5-only is the default; V4 is opt-in.** `.venv-v4` adds about 480 MB (about 1.5 GB in total, against about 1 GB for V5-only) and a second backend process for 39 legacy cards (FMP, Intrinio, Finviz, EconDB, WSJ, including the legacy cards on `Segments & KPIs`). S&P 500 valuation multiples (`multpl.com`) come from `terminal/multpl.py` (`/x/sp500_multiples`). `Screeners & Movers > Screener` uses V5's Yahoo Finance screener, and `ETFs & Mutual Funds > ETF Profile` stays complete with 7 keyless V5 cards. With `--with-v4` the generator includes the legacy cards and exposes V4 options in source pickers. By default it builds without them, so nothing shows broken.

**Platform support.** Windows 10/11 is the officially supported and tested platform. The root `.sh` scripts (`install.sh`, `start.sh`, `stop.sh`, `setup-keys.sh`) share `scripts/launcher.py` and are marked experimental and untested.

The browser calls the backends directly for their own widgets and calls the UI server for `/x/*` views.
`scripts/launcher.py` installs, starts (each service under a supervisor), stops and checks everything. The root `.cmd` and `.sh` files are thin wrappers around it. Ports come from `--ui-port/--v5-port/--v4-port`, the `TERMINAL_UI_PORT/TERMINAL_V5_PORT/TERMINAL_V4_PORT` environment variables, or `local/run/ports.json` (the last start).

**Supervision.** A service that exits abnormally (any exit code other than 0, including the watchdog's 75) is restarted after pauses of 2, 5, 15 and 30 seconds. After 5 abnormal exits within 10 minutes the supervisor gives up and writes `local/run/<name>.stopped.json`; `/api/services` reports it and the page stops waiting. `stop` kills only processes this terminal started (pid files in `local/run/`), never another program on the same port. `start` applies `local/api_keys.env` when it has changed since the last apply (`local/run/keys-applied.json`).

## File map

```
scripts/launcher.py          install / start / stop / restart / status / logs / keys / smoke / health / dashboards / test / gate / check / snapshot / diff / update / query / mcp / run
scripts/updater.py           GitHub release check, ZIP verification, staged in-place update with rollback
scripts/install.ps1          Windows installer behind Install.cmd: refuses a folder path over 83 chars (MAX_PATH), makes sure uv is present, then runs launcher.py install
scripts/installer/          Windows installer: libre-terminal.iss (Inno Setup 6, per user), build_installer.ps1 (stages exactly the ZIP's files, runs ISCC),
                             winget/ manifests; not part of Libre-Terminal-Windows.zip; the .github/workflows/installer.yml job builds it.
                             build_macos_dmg.sh: experimental ad-hoc-signed macOS .dmg (Libre Terminal.app + README-macOS.txt), built and
                             smoke-tested by .github/workflows/macos-installer.yml on vX.Y.Z-macos.N tags and shipped only as a pre-release
scripts/run_backend.py       starts a backend with the runtime patches below and the freeze watchdog
scripts/build_dashboards.py  compact dashboard generator engine -> local/dashboards.json
scripts/dashboards/          pure dashboard data & spec DSL (overrides.py, layouts.py)
scripts/apply_keys.py        local/api_keys.env -> ~/.openbb_platform/user_settings.json
scripts/check_sources.py     source-contract check (--offline or live; checks built-in + v4 saved state)
scripts/project_check.py     publishable snapshots, snapshot diffs, encoding/lint/hygiene checks, the release ZIP and the installer's file list
scripts/smoke_test.py        live data checks against the running backends
scripts/health_check.py      paced live card health runner -> local/notes/health-YYYY-MM-DD.csv & candidates JSON
scripts/gate.py              release gate G1-G5 (launcher.py gate) -> local/notes/gates-YYYY-MM-DD.json
scripts/probe.py             stdlib live probe of a running terminal: status counts, p50/p95 latency, envelope checks per view
scripts/tests/               offline checks (run_all.py is the parallel entry point), frontend_checks.js / viewing_checks.js (browser),
                             _browser.py (headless runner), _fixtures.py + fixtures/ (fault injection and canned answers),
                             nostr_fake_relay.py (in-process ws://127.0.0.1 Nostr relay for the chat tests)
terminal/server.py           UI server: static page, dashboards, saved state, service status and restart, /x/* views, /api/keys, lazy /api/ai/* and /api/chat/* (see UI server)
terminal/mcp_server.py       stdlib local MCP stdio server and CLI query helpers wrapping audited /x/* views plus turn-scoped workspace_* tools when LT_TURN_TOKEN is set
terminal/version.py          release version constant (VERSION) shared by server.py, /api/config and project_check.py
terminal/expr.py             pure-AST safe arithmetic and financial formula evaluator (min, max, abs, round, avg, sum, cagr, pct_change, ratio, npv)
terminal/dpapi.py            Windows CryptProtectData/CryptUnprotectData helper and 0600 file sealing elsewhere
terminal/keys_api.py         strict same-origin GET/POST /api/keys handler and DPAPI-sealed AI key vault (local/ai/keys.sealed)
terminal/ai/                 Agent Workspace backend (providers, acp_client, http_client, tools, workspaces, verify, service, http_api; lazy-loaded on first /api/ai/* request)
terminal/composite/          the terminal's own views, split by topic (core/, markets/, rates/, macro/, geo/, equity/); equity/financials.py (/x/financials SEC/Yahoo + LTM/MRQ) and equity/short_volume.py (/x/short_volume FINRA daily Reg SHO + weekly ATS/OTC); core/contract.py is the response envelope, error kinds,
                             route budgets and COVERAGE; core/num.py the numeric boundary (num/finite/banded, BANDS); warm.py the two-phase cache warmer
terminal/chart_drawings.py   TradingView chart drawings saved per ticker (GET/PUT /_terminal/chart_drawings on the V5 backend); chart_drawings.js is the page half
terminal/news.py             the /x/news view: curated official, wire and regional feeds, subject matching, ranking, duplicate folding
terminal/banks.py            FDIC BankFind + FFIEC holding-company / RSSD sync views (/x/bank_failures, /x/bank_quality, /x/bank_rssd)
terminal/bonds.py            FINRA TRACE corporate bond lookup and yield-by-maturity curve (/x/bond_lookup, /x/bond_curve), bond pricer and debt maturity wall (/x/bond_pricer, /x/debt_maturity_wall)
terminal/bond_math.py        bond yield, duration, convexity, DV01, G-spread and ISIN-from-CUSIP math for the TRACE views
terminal/cds.py              CFTC swap-repository CDS index levels and history (/x/cds_indices, /x/cds_history)
terminal/policy_path.py      CFTC OIS-implied policy paths anchored on BIS policy rates (/x/policy_path, /x/policy_path_table)
terminal/cryptovol.py        Deribit DVOL against 30-day realised volatility (/x/crypto_vol)
terminal/links.py            company jump buttons across filings, options, bonds, sector-gated FFIEC bank check and news (/x/company_links)
terminal/econcal.py          economic calendar from Investing.com in New York time, Nasdaq (lag corrected in run_backend.py) as fallback (/x/econ_calendar)
terminal/multpl.py           S&P 500 valuation multiples and fundamentals from multpl.com with Robert Shiller ie_data.xls fallback (/x/sp500_multiples)
terminal/keydev.py           decoded SEC Form 8-K key developments feed tagged by severity (/x/key_developments)
terminal/heatmap.py          GICS sector-grouped S&P 500 market-cap heatmap treemap (/x/heatmap)
terminal/valuation.py        3/5/10-year valuation bands (P/E, EV/EBITDA, EV/Sales, P/S, P/B) from point-in-time SEC (with D&A/share fallbacks) or ADR/FX-scaled Yahoo figures, ROIC and DuPont (/x/valuation_bands, /x/roic_dupont)
terminal/risk.py             cross-asset correlation, risk statistics and the FX 2-year rate differential (/x/correlation, /x/risk_stats, /x/fx_rate_diff)
terminal/etfs.py             ETF holdings overlap from SEC N-PORT filings (/x/etf_overlap)
terminal/optionsx.py         gamma exposure by strike with Max Pain, and the realised-volatility cone against implied (/x/gex_strike, /x/vol_cone)
terminal/fred_public.py      keyless FRED public CSV series fetcher and cache helper
terminal/xwidgets.py         widget definitions of those views
terminal/columns.py          table column layer: headers, formats, default column sets per endpoint
terminal/option_math.py      implied volatility and Greeks for substitute option chains
terminal/redact.py           strips key material from logs and error text
terminal/extra_origins.py    the optional TERMINAL_EXTRA_ORIGINS list (trusted desktop clients), read by both guards
terminal/local_paths.py      where local/ is and what goes in it (the only place those paths are defined)
terminal/chat/               Libre Chat, the opt-in Nostr chat (crypto, events, relay, room, dm, moderation, cards, store, service, http_api; see UI server)
terminal/health.json         data functions broken upstream (shown in Data Explorers > Data status)
terminal/static/             request.js (T.request: the only fetch() caller, bounded waits; T.httpError and
                             T.renderError: one error renderer keyed on error.kind; T.asOfText), app.js (layout,
                             state, routing, startup, lazy AI loader), widgets.js (cards, errors, sources; every card footer shows
                             sources, data as-of, status and notes from the envelope), table.js, statements.js
                             (financial statements with LTM/MRQ pinning and standard badges), grid.js, controls.js, md.js, securities.js (search), chat.js (opt-in chat drawer), ai.js (lazy-loaded Agent Workspace, drawer and Settings modal), app.css
config/                      key template, lock files (requirements-v5/v4), MCP example
ruff.toml                    static bug-check configuration for terminal/ and scripts/
```

## Dashboards and the generator

`scripts/dashboards/` holds the plain structure and override data (`overrides.py`, `layouts.py`). `scripts/build_dashboards.py` is the generator engine: it re-exports all public data and DSL symbols and writes `local/dashboards.json` on every start. `launcher.py dashboards` rebuilds it, and `scripts/build_dashboards.py --report` prints the layout and coverage.

Counts from `--report`:

- Default V5-only build: 28 dashboards, 115 tabs, 755 cards, 31 concept families, and 946/946 data functions placed, none by fallback.
- With `--with-v4`: 794 cards (39 of them legacy) and 44 concept families across the same 115 tabs, with 1,007/1,007 functions placed.

Conventions:

- Helpers: `W(endpoint)` a backend widget, `X(view)` a terminal view, `M(preset)` a curated macro chart,
  `C(group, fact)` an SEC figure across peers, `LIB(title, selectors)` one card with a Dataset picker for a
  family of similar datasets, `CURVE()` a futures curve as a line chart, `METRICS`, `PERF`, `WATCH`.
  `W(cols=..., plot=..., sort=..., since=...)` set the default column set, chart, sort and start.
- Every data function must be placed somewhere; the build reports what is missing or placed by fallback.
  Functions broken upstream (`terminal/health.json`) are parked in Data Explorers > Data status, as
  click-to-load cards (never auto-loaded).
- The first tab of each dashboard is keyless where possible; cards that need a key the owner has not set sort
  last and carry `needsKey`.
- `RENAMED_TABS` maps old tab ids to the tab that absorbed them, so a saved layout keeps its edits after a
  merge. Tab and card ids are stable across builds.
- `CONCEPTS` groups the same data from different sources (options by exchange, ETF holdings, short interest,
  movers...). Members carry `mk` (markets covered: us, ca, nordic, crypto, other), `sym` (ticker rewrite),
  `rn`/`dp`/`p` (parameter renames, drops, fixed values) and `paid`. Duplicates listed in `SKIP` are reached
  through a card's source picker instead of being placed twice.
- `TITLES` gives plain card titles; `SORTS` fixes list order; `terminal/columns.py` `PRESETS` choose the
  default columns per endpoint.
- Column units are declared, never inferred from the values: the source's own format, `columns.classify()`
  (unit stated in the source's tooltip) or `columns.UNITS` (per widget: fraction, percent, number, integer, or
  raw with a note). `test_columns.py` fails when a recorded catalog has a number column named like a percent or
  a yield with no declared unit; the table shows undeclared columns as delivered, without a % sign.
- Date defaults may be relative: `"@days:-90"`, `"@bday:-1"` (resolved when the card loads).

## Source contract

Every `/x/*` answer carries `sources: [{name, detail, url}]` (`composite.src`, `series_source`,
`static_sources`; `dispatch` fills them in, error bodies included). The card header shows "Source: X" with a
menu to switch source and links to the originals; chart footers, PNG and CSV exports carry the same source
line. `scripts/check_sources.py` checks this live; `scripts/tests/test_sources.py` offline.

The whole envelope is defined and checked in `terminal/composite/core/contract.py`:

- **Success:** the view's payload plus `sources` (non-empty), `as_of` (ISO date or datetime of the newest data
  point) or `as_of_na` (why there is none), `status` (`ok`, `partial`, `stale` or `fallback`) and `notes` (plain
  text: stale, cached, delayed). `dispatch` derives `as_of` from the answer's own `as_of`, its row dates or its chart's
  x values, and validates the result: a violation raises when `TERMINAL_STRICT_CONTRACT=1` (every offline test) and
  is logged once per view otherwise.
- **Error (every non-2xx, `/x/*` and `/api/*`):** `{error: {kind, message, retryable, retry_after?}, detail,
  sources}`; `detail` repeats the message for older pages. Kinds: `input`, `not_covered`, `upstream`,
  `rate_limited`, `timeout`, `unavailable`, `internal`. `server._json` adds the object to any error body built
  elsewhere, from the status code.
- **Kinds are set once:** the HTTP layer tags 429 `rate_limited` (with `retry_after` from Retry-After), timeouts
  `timeout`, 5xx/refused/non-JSON `upstream`, 404 `not_covered`; `contract.kind_of` reads an untyped view error once.
  The `/x/*` status follows the kind (400, 404, 429, 502, 503, 504, 500). The page renders from `error.kind`
  (`T.classifyKind`, text passed through `T.cleanMessage`); `T.classifyError` regexes remain only for raw `/api/v1`
  backend answers. `test_errors.py` holds the fault-kind to error-kind table.
- **Parameters** are checked against the view's signature (a lazy wrapper's `_target`) before the call: an unknown
  or missing parameter is 400 `input`, an unknown view 404; a TypeError inside a view is a defect (500 with a ref).
- **Numbers:** every `/x/*` number column declares a unit (`columns.X_UNITS` or its format); an amount in a
  currency must name it (`ccy_unnamed`: blanked with a note in production, a violation in strict mode).
  `core/num.py` turns every source value into a finite float or None, and `banded()` blanks a figure outside its
  plausible range (`BANDS`) with a note. `contract.COVERAGE` declares each symbol route `global`, `us_only` or a
  closed set; a U.S.-only route answers `not_covered` for another listing before any outbound call.
- `scripts/tests/test_contract.py` runs every route under success, CompositeError and a defect through the real
  handler, and every `/api/*` write route under malformed, oversize and cross-origin requests.

## UI server (`terminal/server.py`)

Admission control: at most 24 views (`/x/*`, `TERMINAL_X_SLOTS`) run at once; a request that waits more than 5 s
for a slot answers 503 (`unavailable`, `retry_after` 5, `Retry-After` header). The page, static files, state,
config and service status never wait for a slot. HEAD on `/x/*` answers 405 without running the view.
`/api/services` reports `ui_threads` and the free view slots.

Standard library only. It serves the page and its static files, the built dashboards and saved state. It never proxies market data: the browser calls the two backends directly.

| Method and path | What it returns |
|---|---|
| `GET /`, `/index.html` | The page, sent with the Content-Security-Policy described below |
| `GET /api/config` | The version and settings the page needs |
| `GET /api/dashboards` | The built dashboards from `local/dashboards.json`; `503` until the first build |
| `GET /api/state`, `PUT /api/state` | The saved layout (see Saved state below); a `PUT` with a stale `_rev` gets `409` |
| `GET /x/*` | The terminal's own views, same origin only (plus any origin listed in `TERMINAL_EXTRA_ORIGINS`) |
| `GET /widgets.json` | The terminal's own view definitions (`xwidgets.py`) |
| `GET /api/services` | Each backend as running, stopped (with the reason) or not started, plus restart progress |
| `GET /api/warm` | Warm-up status of the composite views |
| `GET /vendor/plotly.min.js` | The Plotly bundle from the installed `plotly` package |
| `POST /api/services/restart` | Optional JSON body `{"target": "backends"}`, or `"v5"` / `"v4"`. Answers `202` at once, resets the composite runtime caches, runs `launcher.py restart` in the background and warms the views afterwards. The top-bar **Restart** button (`#btn-restart`) calls it. |
| `POST /api/clientlog` | A card reports an error; it is written to `local/logs/ui.log` under a reference code |
| `GET`/`POST /api/keys` | In-app data and sealed AI key status and updates (`terminal/keys_api.py`): strict same origin (never extra origins), never takes a `/x/*` slot, 16 KiB body cap, `Cache-Control: no-store`, `HEAD`/`OPTIONS` return 405, secret values never returned after saving |
| `GET`/`POST /api/ai/*` | Lazy-loaded Agent Workspace API (`terminal/ai/http_api.py`, imported only on first `/api/ai/*` request): strict same origin, never takes a `/x/*` slot, 64 KiB body cap, `Cache-Control: no-store`, `HEAD`/`OPTIONS` return 405; `POST /api/ai/chat` streams SSE and cancels on socket disconnect; `POST /api/ai/turn/tool` authenticates ephemeral `X-LT-Turn-Token` in constant time |
| `GET`/`POST /api/chat/*` | Opt-in Libre Chat (status, long-poll feed, DM threads, enable, identity, rooms, send, delete, mute, settings, read, local mutes list, local contacts, local history search, CSV/JSON export with `Cache-Control: no-store`). Same origin only (never extra origins), never takes a `/x/*` slot, `HEAD`/`OPTIONS` return 405, 16 KiB body cap, max 4 concurrent long-pollers; `terminal/chat/` is imported only after `POST /api/chat/enable` in the running process |

Static files and the vendor bundle answer with an ETag (`304` when unchanged). `/api/state`, `/api/dashboards` and eligible text responses are gzip-compressed when the browser accepts gzip.

**Security.**

- **Host allow-list.** Only `127.0.0.1` and `localhost` on this port are answered; any other `Host` gets 403. This blocks DNS-rebinding pages.
- **Same origin for state, views and writes.** `/x/*`, `PUT /api/state`, `POST /api/clientlog` and `POST /api/services/restart` refuse cross-site requests (`Sec-Fetch-Site`) and any `Origin` other than the page's own (403). Requests with neither header, such as scripts or curl, pass.
- **Extra allowed origins (optional, off by default).** `TERMINAL_EXTRA_ORIGINS` lists origins of trusted desktop clients that may call the terminal from their own web view, for example a Tauri app, which sends `Origin: tauri://localhost` on macOS/Linux and `http://tauri.localhost` on Windows. Entries are separated by commas or spaces and compared exactly (case-insensitive); there are no wildcards, and an entry that is not `scheme://host[:port]` (such as `*`) is ignored with a line in the log. A listed origin is let into both backends (6900/6901) and, on this server, may read `/widgets.json` and run `/x/*` views, whatever `Sec-Fetch-Site` says; the answers, errors and preflights included, name that origin in `Access-Control-Allow-Origin` with `Vary: Origin`. It stays **read only** here: `GET`/`PUT /api/state`, `POST /api/services/restart` and `POST /api/clientlog` still answer 403, because the saved layout and service control belong to the terminal page. The Host allow-list, the `127.0.0.1` bind, the backend URLs and the page's CSP do not change. Empty means exactly the default behaviour above.
- **Content-Security-Policy on the page** (`content_security_policy()` in `server.py`): scripts and styles only from the page's own origin (Plotly is served from `/vendor`), data only from the two local backends, frames from those backends, https pages (provider widgets, SEC documents) and `blob:` (PDFs). Plugins (`object-src`) and base URLs are disabled, and the page can be framed only by its own origin.
- **Response headers:** `X-Content-Type-Options: nosniff`, `X-Frame-Options: SAMEORIGIN`, `Referrer-Policy: no-referrer`, and `Cache-Control: no-cache` by default, so the browser always revalidates.
- **Cache cleanup.** A daemon thread runs `local_paths.prune_local()` every 24 hours. It removes cache files untouched for 30 days (backend entries after 14 days) and freeze dumps after 14 days, then trims `local/cache/` to 150 MB, oldest first.

### Libre Chat: opt-in Nostr chat (`terminal/chat/`)

- **Off at every launch.** `enabled` is never saved: `server.py` answers `/api/chat/status` as disabled and imports `terminal/chat/` only after `POST /api/chat/enable` in the running process, so a user who never enables chat never opens a relay connection.
- **Chats are open or closed.** Settings keep `rooms: [{id, kind, name, open, notify_closed}]` plus `dms_open` and `dms_notify_closed`. The global room is always listed and cannot be left, only closed; added rooms can be closed or left. A closed chat with `notify_closed: "none"` has no relay subscription at all (no REQ, nothing stored, no unread count, and closed DMs publish no `kind:10050`); `"mentions"` or `"all"` keeps the subscription in the background and raises the unread count for mentions only or for every message. Reopening resubscribes from the stored cursor.
- `crypto.py`: BIP-340 Schnorr sign/verify, NIP-01 serialization/IDs, NIP-44 v2 encrypt/decrypt, NIP-19 bech32 entities, and NIP-49 `ncryptsec` (scrypt + HChaCha20 + ChaCha20-Poly1305) using installed `cryptography` + stdlib only (no new dependencies).
- `events.py`: builders (no `client` tag), strict untrusted event validation (`validate_event`), and relay URL allow-listing (`wss://` only unless `TERMINAL_CHAT_ALLOW_LOCAL_WS=1` for local test relays).
- `relay.py`: one daemon thread per relay (`websockets.sync.client`), exponential backoff, publish ack tracking, and NIP-42 `AUTH` sent only after an `auth-required:` refusal.
- `room.py`: closed rooms. The global room and named rooms derive their key (HKDF-SHA256) from the public `ROOM_SEED` and the room slug; a private room derives it from `ROOM_SEED` plus a random 32-byte secret (`libre-terminal/private-room/v1`), shared as an `ltroom1…` invite code (bech32, TLV secret + name). The room ID is the room key's public key (`GLOBAL_CHANNEL_ID` for `global`; there is no `kind:40`). Every room event (`kind:42` message, `kind:5` deletion) is an inner event signed by its author with an explicit `root` tag for its room, encrypted with NIP-44 v2 to the room key, and carried by an outer `kind:42` tagged only with the room ID and signed by a one-time key derived from the author key and the inner ID. Unwrapping checks the outer event (16 KiB cap), decrypts, validates the inner event (2,000-byte text cap), the same room and an outer / inner time gap of at most 300 s. A deletion is a wrapped `kind:5` plus a clear `kind:5` of the outer event (empty reason) signed by the same one-time key.
- `dm.py`: NIP-17/59 gift-wrapped DMs (`kind:1059` with the recipient's real `p` tag, so NIP-42-gated inbox relays still serve them; no NIP-04). Both NIP-44 layers (seal and wrap) use `HKDF-Expand(HKDF-Extract(ROOM_SEED, conversation key), "libre-terminal/dm/v1")`, so other Nostr apps can neither read Libre Terminal DMs nor send ones it accepts; such wraps fail to decrypt and are only counted.
- **No public profile, no moderator.** Nothing publishes `kind:0`, `kind:43`, `kind:44` or `kind:10000`. The display name rides inside each inner room event and DM rumor as `["name", …]` (newest signed value per author wins). Mutes (`moderation.py`: user, message, word) are local only, next to the sliding-window flood cap, the pre-decrypt cap and the optional NIP-13 PoW filter.
- `store.py`: `local/chat/` persistence (`SQLite` WAL with per-room retention caps, atomic `settings.json`), the identity (DPAPI on Windows, `0600` NIP-49 elsewhere), private-room secrets sealed at rest (DPAPI on Windows, otherwise under a key derived from the identity, so they open only while it is unlocked), the local `contacts` table (nicknames and notes, never published), and parameterized local search (`LIKE ... ESCAPE`) and export queries over non-deleted messages. Old pre-release settings (`enabled`, `use_moderator`, `moderator_pubkey`) migrate to the global room open and DMs open.
- `cards.py`: `lt-card` validation against `local/dashboards.json`.
- `service.py`, `http_api.py`, `static/chat.js`: `ChatService` orchestration with `Condition`-backed long-poll, the HTTP route adapter (its module docstring is the route contract), and the DOM-safe drawer (`textContent` only, no auto-loaded remote images), which opens on the chat list rather than inside a room. Live wraps and gift wraps pass a 60-per-second pre-decrypt cap per room (backfill before EOSE is exempt); inner IDs and DM rumor IDs are de-duplicated before the per-author flood cap is charged, which follows the inner author (room) or the seal author (DMs), not the one-time key. Gift wraps that do not decrypt store no row and log nothing: they only increment `dm_decrypt_failed`.
- **Secrets.** Identity secret keys and room secrets are registered with `redact.register_secret()` at once; `redact.py` also masks `nsec1…`, `ncryptsec1…` and `ltroom1…`, and `scripts/project_check.py` flags them in publishable files. A private room's invite code is returned only by `POST /api/chat/rooms {"action": "invite_code"}` (`Cache-Control: no-store`).
- Contacts, mentions, search and export: a local nickname (`/api/chat/contacts`) always overrides the name a key sends, and the drawer flags an unsaved key whose name matches a saved nickname or the owner's own name. `@mentions` add NIP-01 `["p", pubkey, ""]` tags (at most 16, inside the room wrap or DM rumor); unread mentions count room messages of others tagging the owner, muted and deleted ones excluded. `/api/chat/search` and `/api/chat/export` read only the local store per room or DM thread, filter muted and deleted rows, and export safe fields only (`timestamp, scope, peer, id, pubkey, author_nickname, author_name, reply_to, content, cards`); CSV cells starting with `=`, `+`, `-`, `@`, tab or carriage return are prefixed with `'`, and downloads are `Cache-Control: no-store` attachments.

<!-- ai-providers-start -->
### Agent Workspace (`terminal/ai/`, `terminal/dpapi.py`, `terminal/keys_api.py`, `terminal/static/ai.js`)

- **Zero cold-start cost & strict isolation:** `server.py` imports `terminal/ai` lazily on the first `/api/ai/*` request, and `app.js` loads `terminal/static/ai.js` only when clicking **AI** / **Keys**, pressing `Ctrl+Shift+A`, or opening a dashboard with `aiBlocks`. Workspaces (`local/ai/workspaces/<id>.json`) never write `local/state/state.json` until explicit **Save as Dashboard**.
- **Confinement & transport rules:** Local CLIs (`claude` stream-json print mode; `agy`, `gemini`, `opencode`, `codex-acp` ACP over stdio) run inside a freshly cleared per-turn directory under `%TEMP%` outside the repo with zero ACP client capabilities (`CLIENT_CAPABILITIES = {}`), auto-denial of non-`libre-terminal` tools, and whole-tree process termination on cancel/timeout/disconnect. Loopback-only Private Mode refuses non-loopback local model endpoints before probing or running turns; BYOK cloud turns require accepting the Cloud Privacy Notice first.
- **Toolset (`tools.py`, listed by `mcp_server.tool_list`):** 17 read-only tools (the `/x/` views such as `query_view`, `company_*`, `market_board`, `global_yields`, `policy_path`, `bond_lookup`, `market_news`; `find_widgets`, at most 12 real cards per answer; `company_financials`; `sec_8k`; `sec_filing_text` for paged 10-K / 10-Q narrative sections from the V5 service on loopback, optionally filtered to paragraphs matching a query; `calc`, one expression or a batch of up to 25) plus 8 workspace tools (`workspace_get`, `workspace_add_card` / `update_card` / `remove_card`, `workspace_set_brief`, `workspace_add_chart`, `workspace_add_table`, `workspace_add_kpi_strip`) that change only the turn's own workspace. `workspaces.py` caps a workspace at 12 live cards and 24 items; a KPI strip holds 1 to 6 tiles, each one cell of a recorded answer or one `calc` result with an optional bound delta.
- **Data-bound outputs & verification:** `tools.py` wraps tool outputs in `<<<UNTRUSTED_DATA>>>` fences with 12 KB SEC 8-K caps (`www.sec.gov`/`data.sec.gov` only). Charts, tables, and KPI tiles bind by `tool_call_id` + column names or `calc` results (`terminal/expr.py`). `verify.py` traces written figures back to recorded payloads, and `ai.js` renders markdown (headings, lists, code, aligned pipe tables) via DOM `createElement`/`textContent` only (`https://` allowlisted links, no HTML/images/frames) with inline `.ai-unverified` flags.
<!-- ai-providers-end -->

## Saved state (`local/state/state.json`)

One JSON document, saved by the page with a revision number (`_rev`): the server refuses a stale write (409),
so two open tabs cannot overwrite each other. A daily backup sits next to it.

| Key | What it holds | Edits the tab? |
|---|---|---|
| `dashboards` | user dashboards (`user:*` / edited `app:*`) and v4 per-card override records (`mode: "overrides"`) for built-in `d:*` dashboards (merged over fresh defaults on load; legacy v2/v3 copies auto-migrate once to `v: 4`) | yes |
| `groups` | ticker / country per dashboard | no |
| `watchlists`, `wlsel` | watchlists and the selected list | no |
| `peers` | peer lists per company (comps) | no |
| `libsel` | dataset picked on a library card | no |
| `srcsel` | source picked on a card (`b:widgetId` or `param:<value>`) | no |
| `viewsel` | chart strip choices (range, transform, period) | no |
| `colsel` | columns picked on a table | no |
| `cardview` | per-card view preferences: flip, chart/table, settings bar shown or hidden | no |
| `ui`, `last` | sidebar and similar preferences, last tab | no |

Only adding, removing, moving or resizing cards, changing their settings or titles, renaming tabs, or user tabs mark a
built-in tab as edited (orange dot); a pick that does not fit the current ticker is masked in `widgets.js` `eff()`, never
deleted, so viewing another ticker leaves the saved layout unchanged; flips, chart/table switches and the settings bar are view preferences (`cardview`).
A state.json that cannot be parsed is never overwritten: the server moves it aside as `state.corrupt-<time>.json` and
restores the newest valid daily copy (the page says so), or answers 503 and the page shows the defaults without saving.
Writes go through a temporary file and an atomic replace. In-page cleanups must change `T.S.state` and then save;
otherwise a pending save overwrites them.

Drawings on the TradingView chart live beside it in `local/state/chart-drawings.json` (`terminal/chart_drawings.py`), one
entry per ticker with its own revision. The chart page loads a ticker's drawings once its bars are in, again after an
interval or ticker change inside the chart (which rebuilds it), and saves them a moment after they stop changing, when
the page is hidden or closed, and before switching ticker. A save from a stale revision gets 409 with what is stored; the
page merges both sides by drawing id (`_lt`) and saves again, so two charts of one ticker keep each other's work. Writes
need `Content-Type: application/json` and pass the backend's Origin check; an unreadable file is moved aside as
`chart-drawings.corrupt-<time>.json`. Limits: 1,000 drawings or 256 KB per ticker, 5,000 tickers.

## Routing by ticker

For a card in a concept family, `app.js routeItem` picks the member that covers the ticker's market
(`T.marketOf`): AAPL goes to Cboe, SU.TO to TMX, BTC to Deribit, SPY holdings to Nasdaq, XIU.TO to TMX.
Automatic routing never lands on a paid plan; a source the user picked wins when it covers the ticker. When
nothing covers it the card says so and names what each source covers.

## Adding a view, a source or a fix

A new `/x/*` view touches these places (the newest comparable view is the best template):

1. A module under `terminal/composite/<area>/` that fetches through `core/http.py`. A new host gets its own `PROVIDERS`
   entry (timeouts, retries, concurrency, pacing, cooldown, User-Agent), with the probed limits in a comment.
2. Its route in `ROUTES` (`terminal/composite/__init__.py`). The answer follows the source contract above; number
   columns declare units (`columns`), and a route that takes a symbol, company or currency declares `contract.COVERAGE`.
3. Its card definition in `terminal/xwidgets.py` (parameters, columns, chart). The MCP server and the Agent Workspace
   read the same catalog.
4. Its placement: `X(view)` in `scripts/dashboards/layouts.py` (plus `TITLES` and `SORTS`). Sources of the same data
   go in one `CONCEPTS` family (`mk`, `sym`, `paid`) so the card routes by ticker. `build_dashboards.py --report` must
   still place every function, none by fallback.
5. An offline test with hand-computed values and a second input (another market, an empty answer, a failure).
   `test_contract`, `test_sources`, `test_generator` and `test_columns` flag a missed step.

An OpenBB endpoint needs only step 4 (`W(endpoint)`) and its column presets and units.

When a source fails, the fix goes where the failure is:

- Throttling, timeouts or retries: the provider's `PROVIDERS` entry.
- An OpenBB fetcher on a critical path: a thin, tested fetcher under `terminal/` (OpenBB is a frozen catalogue), or a
  `Patch` in `scripts/run_backend.py` when the backend itself must change.
- A long-tail OpenBB endpoint broken upstream: park it in `terminal/health.json` (Data status).
- A source that is gone, or worse than an alternative: switch the source. An answer from a substitute is always
  marked (`status: fallback` and a note), never silent.

## Runtime patches (`scripts/run_backend.py`)

Every fix is one entry of the `PATCHES` registry: `Patch(id, title, install, critical, targets)`. `apply_fixes`
installs them in registry order and records each outcome; `patches-<name>.json` (local/run/) lists id, title,
applied, why, critical, the installed versions of the target packages and, when a version is outside the range in
`VERIFIED`, `unverified for <pkg> <ver>`. Critical fixes (thread offload, fetch cache, route offload, Yahoo crumb
guard, Nasdaq rate limit, request guard) that fail turn Data status red with a banner and fail `launcher.py gate`
G2. `test_patch_registry.py` checks unique ids, that every `install_*` function is registered once, and that all
patches apply on the installed `.venv-v5`.

Applied in memory at start; no installed file is modified.

- Synchronous fetchers run in worker threads, so one slow source cannot freeze the event loop.
- Yahoo's daily FX "close" is that date's 00:00 London rate (the open). Histories through `yf_download` close at 17:00
  New York from hourly bars (last 2 years), older days on the next bar's open, days before 2010-08-04 on Yahoo's own
  close, which was real then (`fx_daily_bars`, `test_fx.py`). The TradingView datafeed is routed through the same
  bars, and its header counts from the previous of those closes (`install_fx_chart_fix`).
- A day's change counts from the previous close wherever it is shown. The TradingView legend printed close - open of
  the bar; its three sites now count from the previous bar's close (`install_tv_legend_change`, `test_day_change.py`,
  browser half `test_legend_change.py`). Chart drawings are saved per ticker and put back when the chart opens
  (`install_chart_drawings`, `/_terminal/chart_drawings` inside the guard; see Saved state). Yahoo quotes give funds a last price (Yahoo has no `currentPrice` for an
  ETF, so Snapshot showed none) and every symbol a change and a change percent from one previous close
  (`install_yfinance_quote_regular_market`).
- Output streams are guarded (no "I/O operation on closed file" crash), and log records are redacted.
- **Disk cache for slow providers** (`CACHE_POLICY`, the only persistent cache policy; files in `local/cache/backend/`).
  Time to live: 3 h for FiscalData, CFTC, the Federal Reserve and FRED; 6 h for EIA, BLS and ECB; 12 h for USDA, IMF,
  JODI and OECD; 24 h for Fama-French. OECD gets one attempt because its hourly quota is strict. A failed refresh
  serves the last good answer for up to 14 days and marks it stale on the card. A first request waits at most 45 to 55 s
  (55 s for EIA, BLS, IMF and OECD), never longer than the 65 s slowest route budget; after that the card says the data is
  still loading, and the fill continues in the background. Empty results are not stored. `X-Terminal-Refresh: 1` bypasses the cache.
- OECD fails fast on HTTP 429 with a readable message.
- EIA returns the latest 5,000 rows unless a limit is set; at most 4 EIA calls are in flight, with up to 3 attempts per request.
- SEC company facts: standalone quarters of year-to-date items (cash flows) are derived per fiscal year, chained by
  period start rather than by the filing's `fy` (which mixes years and dropped most quarters).
- Yahoo analyst actions: newest first, and no 0.00 price target where a firm published none.
- Yahoo futures curves: only months that trade (3-month average volume of at least 10 contracts a day), priced at the
  bid/ask mid when both sides are quoted within 1%, else the previous close (a `basis` column says which); for
  precious metals a month more than 3% off a robust line through the curve is left out (stale or off-market quotes).
  The stock fetcher halved one-sided quotes and drew 0.00 for unquoted months. CBOT 30-day Fed funds (`ZQ`) rows
  also carry `implied_rate` = 100 - price, in percent (`FUT_RATE_ROOTS`).
- Cboe `delayed_quotes` refused (HTTP 403; never worked around): `derivatives/options/chains?provider=cboe` and options
  analytics share a concurrent Yahoo chain loader at the regular-session price and time and calculate IV and Greeks
  (`terminal/option_math.py`: parity forward, Black-76, one IV per strike; Yahoo's own IV is a placeholder without
  live quotes; `^GSPC` aliases to `SPX`). The VIX curve and futures list come from Cboe's settlement file, U.S. index
  snapshots from Yahoo. `note_substitute` sends `X-Terminal-Source` and `X-Terminal-Fallback`, which the card shows
  as its Source and footer note. An async fetcher's `extract_data` must be the coroutine itself: `asyncio.run` inside
  it binds openbb_cboe's shared HTTP cache to a dead event loop.
- **Backend request guard** (`install_guard`): Host allow-list (blocks DNS rebinding), Origin must be the UI (any local
  host name, case-insensitive), requests without an Origin are refused when `Sec-Fetch-Site` says cross-site, CORS names
  that origin only (origins listed in `TERMINAL_EXTRA_ORIGINS` are let in the same way, see the UI server's Security
  notes), error bodies redacted, unhandled pre-header exceptions return sanitized HTTP 500 JSON with CORS
  headers. `/_terminal/warm_chart` pre-warms TradingView bars and symbol metadata inside the guard without altering OpenAPI.
- Reliability hardening: `install_yfinance_crumb_fix` prevents `yfinance.data.YfData` from persisting error text into
  `_crumb` on non-200 responses and serializes concurrent-thread 401 recovery; TradingView uses stale-cache fallback and
  retry; composite endpoints apply HTTP retries, scoped disk-cache backoff, and aligned frontend/backend timeouts and retries.
- TradingView widget: `install_tvchart_fix` shares bounded LRU caches across `yf_symbol_info` (600 s) and `BarCache`
  (300 s), never caching empty results; strips non-finite `NaN`/`Inf` bars, repairs active-session daily bars from
  Yahoo metadata, forces `allow_nan=False` in `pywry` WebSocket frames, delays WebSocket room teardown across transient
  reloads, adds callback workers, and injects `#obb-tv-loading` (with retry/timeout recovery) / `openbb-chart-ready`
  into `tvchart_widget_html`.
- Reliability patches (`install_blocking_route_offload`, `install_session_leak_fix`, `install_yfinance_options_fix`,
  `install_tmx_gainers_fix`, `install_nasdaq_empty_json_fix`, `install_user_settings_cache`,
  `install_disable_mcp_subprocesses`) offload blocking routes to worker threads, reclaim `ClientSession` pools,
  tolerate empty HTTP 204 bodies and missing TMX string fields, and skip unused child MCP subprocesses.
- Each fix that does not apply logs one `[fixes] WARNING` line; `local/run/patches-<name>.json` feeds the
  "Backend fixes" table in Data Explorers > Data status.
- Watchdog: if the backend stops answering for 45 s it writes every thread's stack to
  `local/logs/<name>-freeze-*.txt` and exits with code 75; the supervisor restarts it. During startup it allows
  `STARTUP_GRACE` (240 s) for the first answer, then does the same, so a backend that hangs while starting is restarted too.

## Tests

Examples use `python` for the environment's interpreter: `.venv-v5\Scripts\python.exe` on Windows, `.venv-v5/bin/python` elsewhere.

```
python scripts/launcher.py test [pattern...] [--fast]  # parallel offline checks (~52 s; --fast skips the 3 browser suites)
python scripts/launcher.py check                       # BOM/LF/CRLF, AST/JSON, ruff, hygiene/secrets, offline sources, state, notes
python scripts/launcher.py snapshot [--label NAME]     # zip publishable tree to local/snapshots/ (skips if unchanged)
python scripts/launcher.py diff [--stat]               # diff working tree against the latest snapshot
python scripts/launcher.py restart ui                  # fast (~2 s) UI-only restart after editing terminal/*.py
python scripts/launcher.py logs [ui|v5|v4] [--errors]  # tail logs, freeze dumps and backend patch counts
python scripts/launcher.py smoke                       # live data checks against the running backends
python scripts/launcher.py health --dry-run            # paced card health runner (add --phase/--filter/--limit/--resume)
python scripts/check_sources.py [--offline]            # source-contract check (live or against recorded catalogs)
python scripts/probe.py --view snapshot --inputs symbol=AAPL symbol=SAP.DE --concurrent 8 --assert-envelope
python scripts/launcher.py gate [--only G1,G4] [--offline]  # release gate G1-G5; exit 0 only when no gate failed
python scripts/probe.py --all-routes --defaults        # every /x/ view in /widgets.json with its default parameters
python scripts/build_demo.py --static-only             # after editing terminal/static: refresh docs/demo/static (test_demo compares them)
python scripts/probe.py --backend v5 --url /PATH       # raw /api/v1 calls: status counts and latency per URL
```

All outbound HTTP goes through `composite.core.http.fetch(url, provider=..., parse="json"|"text"|"bytes")`
(`http_json` and `_download` are thin wrappers; `fred_public`, `multpl`, `banks` and `news` call it too). Its
`PROVIDERS` table sets per provider the timeout per attempt, attempts, statuses worth a retry, concurrency cap,
pacing (`min_interval`, Google News 2.5 s), the cooldown after a 429 (Retry-After wins, capped at 600 s; calls during
it fail at once with `rate_limited` and send nothing; the backend cools down per upstream `provider=`, unknown hosts
per host), an outage gate (`down_for`, FRED 120 s) and the User-Agent. OECD and Nasdaq are never retried.
`reset_runtime_caches` (service restart) also clears cooldowns.

In-memory caches stamp entries with `time.monotonic()` (wall time only for disk records and shown ages; `_mono`
converts a disk stamp). Process-lifetime maps (`_backoff`, `_STALE_SINCE`, `_HIST_REVALIDATING`, the news feed maps,
the negative cache) are `LRUDict`/`LRUSet` capped at 2,000 entries. `cached()` remembers a failed fetch for 10 s (a
rate limit: its retry_after), so callers queued on a failing key get the same typed error without another upstream
call. `launcher.py gate` G2 ends with a 30-minute probe soak that must grow the UI process by less than 50 MB.

Completeness: `cache(key, ttl, fn, disk=False, partial_ttl=None)` is the one caching primitive (memory, or memory ->
`local/cache/<name>.json` -> fetch with the saved copy served when the fetch fails). A fn that lost one of its sources
returns `Partial(value, missing=[...])`, or calls `partial_from(e, "what")` where it carries on without that part (a
source with nothing for the input, `not_covered`/`input`, is a complete answer). A Partial with missing or stale parts is never
written to disk and is held 60 s (one carrying only fallback or blanked-value notes keeps its normal TTL and is saved
with those notes), and the view answers `status: "partial"` with a note naming what is missing; a cache whose fn used a partial
answer is partial itself. `_safe` catches `CompositeError` only. `test_cache_lint` fails on any new
`except CompositeError` that turns a failure into `[]`/`{}`/`None` silently.
Substitutions say so the same way: `note_fallback(source, reason)` where a substitute is used (FRED's public download
for the data service, FRED's curve for the U.S. Treasury curve, the last close for a chain without a spot). The view then
answers `status: "fallback"` with the note. What an answer was built from (missing parts, substitutes, saved copies served
because a source failed) travels with it into every cache that holds it, so a cache hit says what the first answer said.

Time budgets: `core/contract.py` `ROUTE_BUDGETS` is the one table of how long a route may take on the server (per `/x/`
view, per directly called backend route pattern, a default). `/api/config` serves it as `budgets` and the page's
`T.requestTimeout` reads it, so the browser always waits 5 s longer than the server. `dispatch` starts a deadline for the
view; `fetch()` cuts every outbound call to the time left (minus 1 s to answer) and refuses to start one when none is left,
so a slow source makes the answer partial instead of the card timing out. The backend's slow-source waits
(`CACHE_POLICY` "answer within") are all bounded and never longer than the slowest route budget (65 s).

Shared fixtures and fault injection live in `scripts/tests/_fixtures.py`: `fault(kind)` for timeout, refused,
http429(retry_after), http5xx, http404, empty_body, html_body, nan_values and partial; `serve({url_regex: payload})`
for canned answers; `fixture(provider, name)` for the sanitized JSON in `scripts/tests/fixtures/`. They replace the
single outbound seam `composite._transport` (used by `http_json` and `_download`), so a test needs no knowledge of a
module's internals. `http_json` turns NaN/Infinity into None and a non-JSON body into a transient `CompositeError`.

A full `test` run reports **11,570 checks across 99 test files** (`test_lifecycle` requires `--live`), all passing. The browser suites are `test_frontend.py`
(1,043 checks in `frontend_checks.js`), `test_viewing.py`, `test_legend_change.py` and `test_chart_drawings.py`. The browser checks are skipped with a notice when no headless Edge or Chrome is installed.
Each `test_*.py` runs in its own process with a temporary `local/` folder cleaned up at exit:

| File | Covers |
|---|---|
| `test_numbers.py`, `test_fx.py`, `test_returns.py`, `test_rates.py`, `test_ev.py`, `test_peer_ratios.py`, `test_comps_stats.py`, `test_gauges.py` | Number formats, FX direction and closes, returns, rate changes, EV normalization, peer ratios, comps stats, gauges and country monitor |
| `test_curves.py`, `test_policy_path.py`, `test_cds.py`, `test_bonds.py`, `test_banks.py`, `test_cryptovol.py` | Sovereign curve parsers, policy paths, CDS conventions, TRACE bonds, FDIC/FFIEC banks, Deribit DVOL |
| `test_earnings.py`, `test_snapshot.py`, `test_sec_quarters.py`, `test_sec_growth.py`, `test_futures.py`, `test_funds.py`, `test_nasdaq_etf.py`, `test_keydev.py`, `test_heatmap.py` | Earnings model, snapshot text, SEC quarters and growth, futures curves, fund multiples, Nasdaq ETF fallback, 8-K key developments, market heatmap |
| `test_columns.py`, `test_sources.py`, `test_trust.py`, `test_timezone.py`, `test_news.py`, `test_fred.py`, `test_links.py`, `test_multpl.py`, `test_ecb_series.py` | Column formats and units, source contract, trust signals, Montreal time, news ranking, FRED CSV, jump links, multpl, ECB series in curated charts |
| `test_medium.py`, `test_low.py`, `test_p4.py` | Cache slicing and eviction, weekly YoY, forecast split, policy history, non-trading-day bases |
| `test_generator.py` | Routing by ticker, and a full build replayed from the recorded catalogs (coverage, stable ids, V5-only default) |
| `test_cboe_fallback.py` | Black-76, parity forward, substitute loader and charts |
| `test_valuation.py`, `test_risk.py`, `test_bond_math.py`, `test_etf_options.py` | Valuation bands, ROIC/DuPont, risk statistics, bond math, N-PORT overlap, GEX, Max Pain, volatility cone |
| `test_redact.py`, `test_backend_wrapper.py` | Key redaction, backend guard and sanitized 500s, TradingView bar repair, NaN/Inf scrubbing |
| `test_launcher_server.py` | Restart policy, stop scope, V5-only default and CLI flags, UI server Host/Origin/state rules, corrupt-state recovery, ETags, CSP, key application, port guards |
| `test_contract.py` | Response envelope for every route (success, CompositeError, defect), parameter checks, one error object on `/api/*` |
| `test_errors.py` | Fault kind to error kind table (HTTP layer and real server), Retry-After, server-side classification |
| `test_http.py` | Outbound client: provider policies, 429 cooldown without I/O, Retry-After cap, concurrency peak, pacing, outage gate |
| `test_patch_registry.py` | Backend patch registry: unique ids, every installer registered, version ranges, status records, critical banner |
| `test_admission.py` | 24 view slots, 503 after the wait, state/page never blocked, HEAD never runs a view, slots released after defects |
| `test_cache.py` | 2,000-entry caps, monotonic TTLs, negative cache (20 concurrent callers -> 1 upstream call) |
| `test_state.py` | Saved state under write faults: ENOSPC while writing, replace held 5 times, backup write failing -> 503, file unchanged, no temp |
| `test_gate.py` | Release gate: G1 record and tolerance math, log scan, live G4 probes against an in-process server, exit rule, evidence file |
| `test_harness.py` | Every fault kind through the outbound seam, fixtures, probe CLI and envelope rules |
| `test_health.py`, `test_workflow.py` | Health runner and redaction, publishable manifest, snapshots, EOL/BOM/hygiene checks |
| `test_frontend.py` | Runs `frontend_checks.js` (1,043 browser checks) headless against a temporary UI server |
| `test_viewing.py` | Every tab of every built-in dashboard in headless Edge: ticker, source, column and range picks leave the saved layout and edited flags unchanged |
| `test_asof.py`, `test_asof_equity.py`, `test_asof_markets.py`, `test_asof_other.py`, `test_asof_rates.py` | Every `/x` route dates its answer by the newest data point it used (hand-built US and non-US inputs) or declares why it is undated |
| `test_num.py` | Numeric boundary: finite or None, plausibility bands blank with a note, notes survive caches, strict mode rejects NaN/Inf |
| `test_cache_complete.py`, `test_cache_lint.py`, `test_degraded.py` | Partial answers and failures never cached as complete; no silent `except CompositeError`; every substitution, stale copy and missing part flagged |
| `test_budget.py` | One route budget table for server and browser, request deadlines cut outbound calls, no unbounded backend wait |
| `test_coverage.py`, `test_country_monitor.py` | Declared route coverage (global / U.S. only / closed set) with offline cases; Country Monitor periods and partial answers |
| `test_day_change.py`, `test_legend_change.py` | Day change from the previous close in quotes and the chart legend (Xetra and NYSE, hand-worked values; the legend in a headless browser) |
| `test_chart_drawings.py` | Chart drawings per ticker: revisions, conflicts, limits, corrupt file, the guarded endpoint, and the page script in a headless browser (restore, save, interval rebuild, ticker switch, merge, delete) |
| `test_demo.py` | Interactive web preview under `docs/`: relative assets, static mirror identical to `terminal/static/`, frozen packs and frames, headless page load |
| `test_mcp_cli.py` | Local MCP server and `launcher.py query` / `mcp` against a real UI server with offline view fakes |
| `test_uid_moves.py` | Card ids across releases: every card of the last release keeps its id or is listed in `MOVED_UIDS` |
| `test_chat_crypto.py` | Chat crypto against official vectors: BIP-340 Schnorr, NIP-44 v2, NIP-19, NIP-49 (`fixtures/nostr/`) |
| `test_chat_service.py`, `test_chat_room.py`, `test_chat_dm.py` | Event validation, relay URL guard, identity store, retention caps, reconnects and NIP-42 AUTH, closed room wraps and deletions, NIP-17/59 DMs, flood and decrypt-failure guards (fake relay, no outside network) |
| `test_chat_rooms.py` | Off at launch, open / closed chats and notify-while-closed subscriptions, global room cannot be left, named and private rooms, invite codes, Libre-Terminal-only DMs, no public profile, settings migration |
| `test_chat_guards.py` | Untrusted-relay and race guards: inbox lists only on their own subscription, no writes after close / leave, wraps received while locked kept for unlock, caps without EOSE, room secrets re-sealed on key change and never overwritten when unreadable |
| `test_chat_moderation.py`, `test_chat_cards.py`, `test_chat_ib.py` | Local mutes, rate limits, flood caps, PoW; `lt-card` validation; contacts, mentions, local search and CSV/JSON export |
| `test_chat_http.py` | `/api/chat/*`: no import while disabled, Host/Origin guards, HEAD/OPTIONS refusals, 16 KiB body cap, no `/x/*` slot, long-poll cap, no secret key in any answer or log |
| `test_install_guard.py`, `test_logs.py`, `test_lifecycle.py`, `test_updater.py`, `test_installer.py` | Install path guard (MAX_PATH), log rotation while running, live lifecycle faults on an isolated instance (`--live`), GitHub auto-updater & Start.cmd self-replacement, Inno Setup / winget / Windows staging manifest |
| `test_expr.py`, `test_financials_ltm.py`, `test_short_volume.py`, `test_keys_api.py` | Safe expression evaluator (`expr.py`), `/x/financials` SEC/Yahoo LTM & MRQ math, `/x/short_volume` FINRA daily Reg SHO & weekly ATS, DPAPI sealing and `/api/keys` |
| `test_ai_engine.py`, `test_ai_security.py`, `test_ai_eval.py` | Provider config/Private Mode, SSE loops, ACP/CLI containment & process-tree teardown, workspaces & packing, turn-token bridge, injection/exfiltration & origin guards, offline financial evaluation suite |

`frontend_checks.js` holds the browser-side checks (redaction, error classifier, relative dates, CSV formula
escaping, v4 per-card override diff/merge/migration, market routing, column formats, statements, view preferences,
request slot queuing, chat drawer rendering and DOM safety). `test_frontend.py` runs it headless; it can also be pasted into the developer console of an
open Libre Terminal page.

## Conventions

- **Dependencies:** Server and launcher code (`terminal/server.py`, `scripts/launcher.py`, `scripts/health_check.py`,
  `scripts/project_check.py`, `scripts/gate.py`, `scripts/probe.py`) stay standard-library only. Overall, no dependency beyond what `.venv-v5` already installs
  (such as Plotly's JS bundle, `xlrd`, and `ruff` for checks) and no front-end build step. Libre Chat
  (`terminal/chat/`) uses the already-installed `cryptography` and `websockets` packages and is imported lazily, only once enabled.
- **Frozen OpenBB policy:** `config/requirements-*.lock.txt` stay pinned; OpenBB packages are treated as a frozen
  catalogue. Critical-path views get thin, tested fetchers under `terminal/`, while broken long-tail OpenBB endpoints
  are parked in `terminal/health.json` rather than growing `scripts/run_backend.py`.
- **Composite imports:** the `terminal/composite/` submodules import `composite as C` and look up cross-module calls and
  patchable globals through `C.<name>` at runtime, so offline tests can monkey-patch `composite` attributes directly.
- **Encoding & line endings:** Files are UTF-8 without BOM. `.py`, `.js`, `.css`, `.html`, `.json`, `.md`, `.sh`,
  `.toml`, `.in`, `.env`, `.txt` use LF; `.cmd` and `.ps1` use CRLF (enforced by `.gitattributes` and `launcher.py check`).
  `.csv` test fixtures are LF through `.gitattributes`, so their recorded SHA-256 matches on every checkout.
- **Runtime isolation:** Never write outside `local/` at run time; never commit `local/` (git-ignored).
- **Restart scope:** After editing `terminal/*.py`, run `launcher.py restart ui` (~2 s); after editing `scripts/run_backend.py`,
  run `launcher.py restart backends` (or `stop` then `start`).

## Using the data from Python or MCP

```python
# with .venv-v5's Python
from openbb import obb
obb.sec.financial_statements(symbol="MSFT").to_df()
```

`config/mcp.example.json` shows how to register both Libre Terminal's audited `/x/*` MCP server (`libre-terminal`, running `terminal/mcp_server.py` / `launcher.py mcp` with `sources`, `as_of`, units, and plausibility checks — exposing 16 read-only tools standalone and adding 6 turn-scoped `workspace_*` tools when `LT_TURN_TOKEN` is set) and OpenBB's raw MCP server (`openbb-mcp`, installed in `.venv-v5`) with an MCP-compatible client: copy it to `.mcp.json` in the project root (git-ignored, it holds an absolute path) and fill in the path.

The same audited `/x/*` views can also be queried from the shell via `launcher.py query <view> [key=value ...] [--json|--csv|--text]` (or `launcher.py query --list`).
