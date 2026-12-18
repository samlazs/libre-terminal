# Selkie Research: native Hyperliquid data

Crypto > Hyperliquid Research. No CryptoQuant, API key, trading account or OpenBB calls are needed for these views. Data comes directly from the documented mainnet info endpoint.

Market snapshot: BTC, ETH, SOL and HYPE, mark/oracle prices, open interest converted from base units to USD, 24-hour notional volume, hourly funding and premium. Funding chart shows seven days of observed hourly rates, no interpolation.

## Automatic discovery and continuous collection

Run from the repository root with Python 3.10+ and install the optional WebSocket library in the Python environment used by the collector:

```sh
python -m pip install "websockets>=15,<17"
python scripts/collect_hyperliquid.py discover --seconds 120
python scripts/collect_hyperliquid.py run --interval 300
```

Discovery listens to the official public trades feed for BTC, ETH, SOL and HYPE. It keeps up to 40 candidates per coin ranked by the largest observed trade (minimum trade USD 100,000), then queries actual open positions. Up to 20 public accounts with at least USD 1m notional in that coin are selected. This is a trade-activity-selected sample, not the exchange's full whale universe; large inactive whales may be missed. Existing cohorts are frozen, with hourly discovery retries only when any coin still has no cohort. Explicit `discover --refresh` replaces nonempty detected groups; any membership change starts an independent history. An empty discovery never erases a cohort. A partial failed selection is not published.

The collector polls every five minutes by default, even with no browser open, and saves the latest complete snapshot per UTC day. Keep it running (or arrange a local scheduled task); no observations while offline. No orders, credentials, or archive downloads. Stop with Ctrl+C. A single pass is `python scripts/collect_hyperliquid.py collect`.

## Manual override

Optionally create `local/hyperliquid-wallets.json` (or use TERMINAL_LOCAL_DIR) as an array of up to 20 public main-account addresses. When present it overrides automatic discovery for all coins (an empty list intentionally disables tracking). Never enter private keys or API keys. Avoid counting a vault and its beneficiaries as independent whales. Duplicate addresses are removed. A qualifying position is USD 1 million or more in the selected coin.

The local database `hyperliquid-cohort.sqlite3` stores latest daily observations and discovery membership. Streaks count consecutive observed UTC days only: gaps break the streak. Intraday reversals may not be observed. Estimated liquidation prices do not constitute an exchange-wide liquidation map. No account data is written to GitHub.

## Historical reconstruction

```sh
python scripts/collect_hyperliquid.py backfill --coin BTC --days 90
```

Queries the documented userFills endpoint (up to 2,000 most recent fills across all assets per wallet) plus completed daily Hyperliquid candles, anchored to a timestamped current clearinghouse position. Replays fills backward using signed position changes, each reported pre-fill position and same-timestamp chain reconciliation. No inference on or before the oldest retained fill; a reconciliation mismatch cuts off earlier days. Days missing from any wallet or without a close are omitted entirely. Notional is estimated at the traded daily close and filtered by the same USD 1m threshold. No historical PnL, no historical liquidation price, no claim of archival completeness. Reconstructed observations are stored separately and never used to extend the observed net-short streak. Historical cohorts are today's surviving selected accounts, not point-in-time whale universes. The new history chart distinguishes observed and reconstructed curves and preserves gaps. Each run replaces the reconstructed series for this cohort, so use the desired history length each time.

A complete venue-wide whale universe and older history require a validated address discovery and reconstruction pipeline from official node fills/state data. The official archive uses requester-pays S3; no automated download has been implemented. Historical exchange-wide liquidation maps, realized PnL and effective leverage require additional data and validation.

Sources:
- https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint
- https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/websocket/subscriptions
- https://hyperliquid.gitbook.io/hyperliquid-docs/historical-data

## Railway deployment

See [Railway worker setup](HYPERLIQUID-RAILWAY.md) for a dedicated container, volume, initial backfill and optional authenticated desktop snapshot sync. Use the same research branch, not upstream or the seasonality bot repository.


### Asset charts

The Hyperliquid Research dashboard includes native completed daily perpetual candlesticks and base-unit volume; synchronized price, tracked net positioning, observed USD OI and daily funding panels; selectable OI, unrealised P&L and long/short ratio; and a tracked-position liquidation cluster heatmap. A zero short denominator is undefined. Daily OI and P&L history starts when observations are collected, not a backfill. The heatmap uses 2% mark-relative bins of current position notional and estimated liquidation prices, not actual liquidation orders or whole-exchange coverage. Funding is the sum of 24 hourly prints by UTC timestamp date. Missing days stay blank.

Optional native streaming trade flow records complete connected UTC hours only; taker buy USD notional minus taker sell USD notional is accumulated per contiguous block. No replay for missing hours or history before collection. Enable on Railway with `HL_CVD_ENABLED=1`; the first partial hour is excluded. Late or dropped trades remain a limitation. The dashboard reads up to seven days of flow.
