# Selkie Research: native Hyperliquid data

Crypto > Hyperliquid Research on the Selkie research branch. No CryptoQuant, API key, trading account or OpenBB calls are needed for the four views. Data comes directly from the documented mainnet info endpoint.

Market snapshot: BTC, ETH, SOL and HYPE, mark/oracle prices, open interest converted from base units to USD, 24-hour notional volume, hourly funding and premium. Funding chart shows seven days of observed hourly rates, no interpolation.

## Configure a cohort

Create `local/hyperliquid-wallets.json` (or use the configured TERMINAL_LOCAL_DIR) as a JSON array of up to 20 public main-account addresses. Do not enter private keys or API keys. Only include your intended research cohort and avoid counting both a vault and its beneficiaries as if independent. Duplicate addresses are removed. A qualifying position is USD 1 million or more in the selected coin. The cohort is not representative of the exchange by default.

The whale summary records the latest complete observation each UTC day in `local/hyperliquid-cohort.sqlite3` when the summary is requested. Keep the terminal and view running or call its local endpoint daily to build history; no collection occurs while offline. A change to the cohort or selected coin creates an independent history. A missing UTC day breaks a streak. Intraday reversals may not be observed; historical values before collection began are not inferred. No account data is written to GitHub. Estimated position liquidation prices do not constitute an exchange-wide liquidation map.

## Remaining work

A complete venue-wide whale universe and historical positioning require a validated address discovery and reconstruction pipeline from official node fills/state data. The official archive uses requester-pays S3; do not download it automatically. Exchange-wide liquidation maps, realized PnL and true realized leverage require further data and validation. No historical whale streak is pre-populated.

Sources: https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint/perpetuals and https://hyperliquid.gitbook.io/hyperliquid-docs/historical-data
