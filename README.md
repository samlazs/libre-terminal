# Libre Terminal

**English** &nbsp;·&nbsp; [简体中文](docs/README.zh-CN.md) &nbsp;·&nbsp; [日本語](docs/README.ja.md) &nbsp;·&nbsp; [한국어](docs/README.ko.md) &nbsp;·&nbsp; [Español](docs/README.es.md)

A free, open-source market research terminal with built-in AI chat, running locally on your computer and opening in your browser.

**New in 1.9:** keyless earnings call transcripts, an SEC-verified ratio grid by year and quarter, a dedicated `Company › Segments` tab, redesigned Ownership & Insiders, daily official government yields for 15 economies, theme and watchlist news, and plain-language U.S. Congress and Federal Spending pages. See the [release notes](https://github.com/samlazs/libre-terminal/releases/latest).

**28 dashboards (121 tabs, 827 widget placements)** cover stocks, options, government and corporate bonds, credit spreads, currencies, commodities, energy, shipping, macroeconomics, SEC filings, and news. Data comes from public and official sources — Federal Reserve, U.S. Treasury, ECB, BIS, IMF, OECD, SEC, FINRA, CFTC, EIA, FDIC, Yahoo Finance, Nasdaq, TMX, and Deribit — partly through the [OpenBB Platform](https://github.com/openbq-org/OpenBB). Most screens work right away without an account or API key.

**[Try the interactive demo](https://samlazs.github.io/libre-terminal/)** *(live UI on a frozen market snapshot)*

![Cross-asset Markets Summary in Libre Terminal](docs/markets-summary.jpg)

*Markets Summary: watchlist, headlines, index and Treasury futures, U.S. sectors, normalized returns, currencies, and country ETFs.*

## Download (Windows 10 / 11, 64-bit)

**[Download Libre-Terminal-Setup.exe](https://github.com/samlazs/libre-terminal/releases/latest/download/Libre-Terminal-Setup.exe)** &nbsp;·&nbsp; [Latest release notes](https://github.com/samlazs/libre-terminal/releases/latest)

No Python, coding tools, or accounts needed — just internet access and ~1 GB free space. Run the installer (no admin rights) to install under your user folder with Start menu and Desktop shortcuts (2–5 minutes). If Windows shows *"Windows protected your PC"*, click **More info › Run anyway**.

Prefer a portable folder? Download **[Libre-Terminal-Windows.zip](https://github.com/samlazs/libre-terminal/releases/latest/download/Libre-Terminal-Windows.zip)** (not *Source code (zip)*), extract to a short local path like `C:\Libre-Terminal`, and run `Install.cmd` then `Start.cmd`. Checksums are in `SHA256SUMS.txt`.

Everything runs locally and connects only to data providers you view, GitHub (update checks), and any AI provider or chat relays you enable.

> Unofficial project, not affiliated with OpenBB or any data provider. Research only — data can be delayed, incomplete, or revised, and nothing here is investment advice. See [License and disclaimer](#license-and-disclaimer).

<!-- ai-providers-start -->
## AI Chat and Agent Workspace

Click **AI Chat** (`Ctrl+Shift+A`) for a side panel beside your screen, or switch from **Human Workspace** to **Agent Workspace** for full-screen research desks. Ask about the active screen, tag cards as context, or ask cross-company questions from SEC filings, statements, and earnings calls.

- **Grounded in terminal data:** Queries SEC filings, financial statements, earnings call transcripts, FINRA short volume, and market views directly instead of model memory.
- **Checked numbers, exact math:** Ratios, spreads, and growth rates can be computed with a built-in calculator. A post-check marks any figure in a reply found nowhere in the data fetched for that turn — it does not verify that a figure belongs to the right company or period.
- **Compare two earnings calls:** Ask what changed; replies quote speaker, date, and source.
- **Research desks:** Run multiple desks in **Agent Workspace**, build charts and tables from fetched data, and click **Save as Dashboard**.

Nothing connects until you enable a provider in **Keys › AI Connection**:

| Mode | Supported | Where questions go |
|---|---|---|
| **Local model** | Ollama, LM Studio | Stay on your PC (**Local-Only Private Mode** on by default) |
| **AI tool on this PC** | Claude Code, Codex CLI, Gemini CLI, Antigravity CLI, OpenCode | To that tool's provider via your existing sign-in; runs in an empty temp folder |
| **Own cloud key** | OpenRouter, OpenAI, Anthropic, Gemini, Groq, DeepSeek, custom HTTPS | To your chosen provider under its terms; key stored encrypted locally |

Installed AI tools are detected automatically with live model lists. When unavailable, Settings explains why and gives the next step.
<!-- ai-providers-end -->

## Jump straight to any screen

Press `/` or `Ctrl+G` and type a ticker, company name, dataset, or mnemonic:

```text
NVDA FA       Financial statements
NVDA FG       Revenue, margins, and growth chart
AAPL ERN      Earnings vs. estimates, press release, and call transcript
AAPL VAL      Ratio grid and valuation history
AAPL OWN      Ownership summary and insider activity
JPM BND       Corporate bonds, issuer curve, and bond pricer
SAP.DE RV     Peer comparison
AAPL CN       Company news beside price
DE10Y         German 10-year yield (also US2Y, YIELD:JP10Y, ...)
WIRP          Swap-implied policy path for six central banks
HMAP          S&P 500 leaders heatmap
MSC           Market scatter (returns vs. valuation and profitability)
```

- **Watchlists:** Track multiple lists (1D–1Y returns, 3M trend, 52W range). **My list** filters tables locally and powers scatter plots and watchlist news without sending your list as a list, putting tickers in URLs or logs, or exposing it to AI/MCP (quotes, filings, and company feeds are still fetched per ticker).
- **Compare chart:** Plot up to eight stocks, FRED series (`FRED:DGS10`), or government yields as price, percent change, ratio, spread, or drawdown, with moving averages and recession shading.
- **Editable peers, Source menu & Back:** Automatic USD peer groups with medians and one-click outlier removal. Click `Source: ...` to switch providers or open the origin page; click **Back** to return to your prior page, scroll position, and picks.
- **Export & layouts:** CSV tables, `.ics` calendars, PNG charts. Rearrange cards, build custom dashboards (`+`), or reset via **⋯ › Reset to default layout**. Press `?` for shortcuts.

## Inside the terminal

<table>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/company-overview.jpg" alt="Company overview for Apple" /><br />
      <em><b>Company › Overview:</b> price chart, valuation/profitability snapshot, consensus, and company news.</em>
    </td>
    <td width="50%" valign="top">
      <img src="docs/rates-policy-path.jpg" alt="OIS-implied Federal Reserve policy path and FOMC statement" /><br />
      <em><b>Rates &amp; Curves › Policy Expectations:</b> CFTC swap-implied Fed path (today vs. 1W/1M ago) above FOMC releases.</em>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/credit-bonds-trace.jpg" alt="FINRA TRACE bond table, issuer yield curve, bond pricer, debt maturity wall, and price history" /><br />
      <em><b>Credit › Bond Lookup (TRACE):</b> corporate bond trades with ratings and YTW, issuer curve, pricer, and 10-K maturity wall.</em>
    </td>
    <td width="50%" valign="top">
      <img src="docs/energy-eia-fundamentals.jpg" alt="EIA crude, Cushing, gasoline, and distillate 5-year seasonal inventory bands" /><br />
      <em><b>Energy › Oil:</b> commercial and SPR crude stocks, 5-year seasonal bands, production, and demand (free EIA key).</em>
    </td>
  </tr>
</table>

<details>
<summary><strong>More screenshots (11)</strong></summary>

- **Company › Price & Peers** — editable comps with medians and risk:<br>![Comparable companies table for Apple](docs/company-comps.jpg)
- **Company › Estimates** — consensus vs. reported EPS/revenue and inline SEC 8-K:<br>![Earnings scorecard and SEC 8-K release](docs/company-earnings.jpg)
- **Equity Options › Volatility** — dealer gamma, Max Pain, vol cone, IV smile, and 3D surface:<br>![Options volatility analytics](docs/options-volatility.jpg)
- **Rates & Curves › By Country** — Treasury par curve vs. 1M/1Y ago and BIS policy history:<br>![U.S. yield curve comparison](docs/rates-by-country.jpg)
- **Futures & Positioning › Futures** — cross-asset board with VIX, Fed funds, and WTI curves:<br>![Futures board and curves](docs/futures-positioning.jpg)
- **Currencies › Board** — regional spot board and currency strength:<br>![Currencies board](docs/currencies-board.jpg)
- **Credit › Spreads** — ICE BofA OAS alongside CFTC 5Y CDX/iTraxx:<br>![Credit spreads and CDS indices](docs/credit-spreads-cds.jpg)
- **Energy › Overview** — crude, TTF vs. Henry Hub, cracks, and tanker transits:<br>![Energy markets overview](docs/energy-overview.jpg)
- **Trade & Shipping › Chokepoints** — IMF PortWatch daily vessel counts across major straits:<br>![IMF PortWatch maritime chokepoints](docs/trade-chokepoints.jpg)
- **Economy by Country › Country Monitor** — 17-economy scorecard with IMF CPI and BIS rates:<br>![Global macro Country Monitor](docs/macro-country-monitor.jpg)
- **News › Markets** — deduplicated wire beside central bank and regulator releases:<br>![Market and official news feeds](docs/news-situation-room.jpg)

</details>

## Coverage by dashboard

| Area | Dashboards |
|---|---|
| **Overview** | **Markets Summary** (cross-asset board, watchlists, heatmap, Market Scatter, financial stress), **Calendars & Events** (economic, earnings, dividends, splits, IPOs, offerings) |
| **Stocks** | **Company** (below), **Screeners & Movers** (screener, movers, sectors, themes, insider buys, notable holdings), **Canada (TMX)**, **Nordics (Nasdaq Nordic)** |
| **Indices & funds** | **Indices** (world indices, S&P 500 valuation since 1871, volatility/tail risk), **ETFs & Mutual Funds** (holdings, exposures, overlap), **Factors & Styles** (rotation, correlations, Fama-French exposures) |
| **Rates & credit** | **Rates & Curves** (~40 economies, daily official yields for 15, butterflies, carry/roll-down, TIPS breakevens, repo, 6-central-bank policy path), **Credit** (spreads, 5Y CDS indices, private credit marks, structured credit, TRACE bond lookup/pricer/maturity wall), **Government Finance** (debt, Treasury cash/maturities, auctions, foreign holders, Fed balance sheet) |
| **Derivatives** | **Equity Options** (chains, IV smile/surface, dealer gamma, payoffs), **Futures & Positioning** (prices, curves, CFTC COT by trader type) |
| **Currencies** | **Currencies** (spot board, strength, crosses, rate differentials, forwards/carry, IV, positioning) |
| **Commodities** | **Commodities** (prices, curves, positioning), **Energy** (oil, gas, power, uranium, weekly oil scorecard, stocks, forecasts), **Agriculture & Food** (prices, world crop balances, FAO food prices, USDA data) |
| **Crypto** | **Crypto** (prices, Deribit options/vol, funding/basis/OI across 3 exchanges, stablecoins, BTC/ETH network metrics) |
| **Economy** | **Economy by Country** (17 economies, debt/deficits, credit/property cycles, geopolitical risk), **U.S. Economy** (growth, inflation, jobs, housing, surveys, 12 regional Feds), **Money & Banking** (credit quality, bank peer lookup, balance-sheet stress), **Trade & Shipping** (chokepoints, disruptions, ports, tariffs, customs duties), **Data Explorers** (FRED, BLS, IMF, OECD, ECB, Fed; Data status) |
| **Government** | **U.S. Congress** (weekly activity, plain-English bill status, votes, members, committees, laws), **Federal Spending** (contracts, grants, recipients, listed parent lookup) |
| **News & filings** | **News** (Markets by theme, Company beside price, Regions), **SEC Filings & Enforcement** (full-text search, viewer, late/deal/activist filings, litigation, advisers) |

**Inside Company:**

- **Financials:** Annual, quarterly, and LTM statements in USD, EUR, GBP, or JPY, with original SEC filing links per column.
- **Segments:** Dedicated `Company › Segments` tab with revenue and profit by business, region, and product from 10-K, 20-F, and 40-F filings (including multi-axis regional splits).
- **Growth & Ratios:** Annual, quarterly, and LTM ratio grid (with bank and REIT layouts), forward multiples, 3/5/10-year valuation bands, and shareholder returns.
- **Estimates:** Consensus vs. reported results, SEC 8-K release, saved consensus revision history, and keyless call transcripts (search, speaker filter, export).
- **Ownership & Insiders:** Four summary tiles (owners, institutional flow, insider flow, 5%+ stakes), quarterly manager changes, discretionary vs. 10b5-1/award trades, and Form 144 planned sales matched to actual sales.
- **Also:** Editable peers, short interest, daily short volume, fails to deliver, dividends, 8-K events, options, and SEC filings.

## What to know about the data

- **Right, or blank with a note.** Every card names its source and data date; implausible, incomplete, or unreconciled figures stay blank with the reason. In **Growth & Ratios**, for SEC filers, debt ships only when the filing reconciles amount, scope, units, period, and lease treatment — otherwise debt and dependent ratios stay blank with the reason (first load of a company can take up to a minute). Substitutes, saved copies, and partial answers are labelled.
- **Delayed prices, no trading.** Quotes from Yahoo Finance can be delayed. Missing daily closes are restored when confirmed, or 1-day changes stay blank. No real-time stream, order entry, or alerts.
- **U.S. vs. global coverage.** Prices, statements, estimates, ratios, peers, and news work worldwide. Segments, 13F holdings, insider trades, shorts, corporate bonds, and bank data cover U.S.-reporting companies; unsupported cards are hidden on foreign tickers and noted.
- **Transcripts.** Latest call from Yahoo Finance (worldwide); older calls from the public DefeatBeta archive (U.S. tickers only). Calls without text are marked.
- **Reporting lags.** 13F holdings arrive up to 45 days after quarter-end; defense contracts publish ~90 days late.
- **Government yields.** Daily official yields cover 15 economies: U.S., euro area, Germany, France, Spain, U.K., Switzerland (10-year only), Norway, Sweden, Japan, China, Singapore, Australia, Canada, and Brazil. Others use monthly OECD rates alongside a dated market 10-year quote where available.
- **Credit & returns.** CDS covers 5-year indices only (no single-name CDS). Corporate bonds are FINRA TRACE last trades, not dealer quotes; no individual Treasury prices. Stock/ETF boards show total return; mixed boards show price return (labelled in footer).
- **Estimates & outages.** Yahoo Finance estimates and Investing.com/Nasdaq calendars can differ slightly; economic consensus appears only on the economic calendar; no PMI surveys. On outages, cards fall back to another source or saved copy with a note (see **Data Explorers › Data status**).

## Optional free API keys

No keys are needed to start. Cards needing a key say so and sit after keyless cards. Add them via **Keys** (or `Setup-Keys.cmd`):

| Provider | What it adds | Sign-up |
|---|---|---|
| **EIA** | U.S. oil, product, and gas stocks with 5-year bands, LNG exports, power grid, forecasts *(weekly oil scorecard works without)* | [eia.gov/opendata/register.php](https://www.eia.gov/opendata/register.php) |
| **BLS** | CPI/PPI, employment, job openings, and productivity tables | [data.bls.gov/registrationEngine](https://data.bls.gov/registrationEngine/) |
| **FRED** | Full FRED series search, release tables, state data *(charts work without)* | [fredaccount.stlouisfed.org/apikeys](https://fredaccount.stlouisfed.org/apikeys) |
| **Congress.gov** | Congresses before 2003 *(2003 onward works without)* | [api.congress.gov/sign-up](https://api.congress.gov/sign-up/) |

Keys stay local, are never logged or shown again, and go only to their own provider.

## Libre Chat (optional, experimental)

Click **Chat** for an optional Nostr-based drawer (docked or floating) with encrypted DMs, QR contacts, private invite-code rooms, `$TICKER` links, and attached cards. It starts off every launch with zero connections until enabled. Room messages are permanent and readable by Libre Terminal users; relays see your IP. **Do not use Libre Chat for business communications at regulated firms.** See [docs/LIBRE-CHAT.md](docs/LIBRE-CHAT.md).

<details>
<summary><strong>Updating, portable ZIP instructions, and troubleshooting</strong></summary>

### Portable ZIP install & upgrades

1. Extract `Libre-Terminal-Windows.zip` (not *Source code (zip)*) to a short local path such as `C:\Libre-Terminal` (avoid OneDrive).
2. Run **`Install.cmd`** (2–5 min), then **`Start.cmd`** (~1 min first launch, opens `http://127.0.0.1:6950`). Shut down via top-bar **Stop** or **`Stop.cmd`**.

- **Updating:** Startup checks offer in-place updates while keeping `local/` (watchlists, layouts, peers, keys, desks, chat) and migrating moved cards. Moving ZIP to `Libre-Terminal-Setup.exe`: pick your old folder on *Import your data*.
- **Backup & uninstall:** Stop the terminal and copy `local/` (export Libre Chat keys via **Chat › Settings › Export ncryptsec**). Remove installer copies in **Apps › Installed apps** (`local/` stays unless deleted); for ZIP, run `Stop.cmd` and delete the folder. Silent install: `Libre-Terminal-Setup.exe /VERYSILENT /NORESTART`.

### Troubleshooting

| Problem | Fix |
|---|---|
| *"Windows protected your PC"* | Click **More info › Run anyway** (once per file). |
| Won't run / *"inside the ZIP"* | Extract `Libre-Terminal-Windows.zip` first. |
| Fails in OneDrive / long path | Move to a short local path like `C:\Libre-Terminal` (`<= 83` chars) and re-run `Install.cmd`. |
| Install stops partway | Proxy, VPN, firewall, or antivirus: allow `astral.sh`, `github.com`, `pypi.org` and re-run; setup resumes. |
| Browser didn't open | Open `http://127.0.0.1:6950` or check the last lines of `Start.cmd`. |
| Port in use | Run `Start.cmd --ui-port 7950 --v5-port 7900` (saved for future launches). |
| Slow first start / card | First launch takes up to ~90 s. **Growth & Ratios** first loads take up to a minute; listed parents in **Federal Spending** take a few minutes. Cached afterward. |
| Card empty or stuck | Read its note (outages retry automatically). Otherwise click `↻`, then **Restart** (in `⋯` on narrow windows). |
| AI tool missing / unavailable | Open **Keys › AI Connection**, follow the step shown, click **Check again** (or browse to the binary). |
| Wrong number | [Open an issue](https://github.com/samlazs/libre-terminal/issues/new?labels=bug&title=Wrong+number%3A+) with the card, symbol, and expected value. |
| Card asks for key / reset layout | Add free keys via **Keys** (`Setup-Keys.cmd`). Reset layouts via **⋯ › Reset to default layout**. |

</details>

<details>
<summary><strong>Advanced options, macOS / Linux, and contributors</strong></summary>

### Startup and backend options

- **Skip launch wait:** `Start.cmd --no-wait` opens the browser while backends warm up.
- **Updates:** `Start.cmd --no-update` (`TERMINAL_NO_UPDATE=1`) skips once; `.venv-v5\Scripts\python.exe scripts\launcher.py update` (`--check`, `--yes`, `--enable`) manages updates manually.
- **Shortcuts (ZIP):** `.venv-v5\Scripts\python.exe scripts\launcher.py shortcut --desktop` (`--remove` deletes).
- **Legacy V4 (+480 MB):** `Install.cmd --with-v4` and `Start.cmd --with-v4` add legacy FMP, Intrinio, Finviz, EconDB, and WSJ cards (optional free [FMP key](https://site.financialmodelingprep.com/developer/docs)).
- **Custom paths & origins:** `TERMINAL_LOCAL_DIR` moves `local/`. `TERMINAL_EXTRA_ORIGINS` allows exact desktop-app origins read-only access (no `*`). Server binds to `127.0.0.1` only.

### macOS / Linux (experimental, untested)

Windows 10/11 (64-bit) is the only tested platform. Experimental, untested shell scripts share the same launcher:

```sh
git clone https://github.com/samlazs/libre-terminal.git && cd libre-terminal
sh install.sh
sh start.sh          # opens http://127.0.0.1:6950 ; stop with: sh stop.sh
```

An experimental `Libre-Terminal-macOS.dmg` attaches to pre-releases tagged `vX.Y.Z-macos.N` on [Releases](https://github.com/samlazs/libre-terminal/releases) (automatically built and smoke-tested, not hand-tested; see `README-macOS.txt` inside). Update a git clone with `git pull` and `Install.cmd` or `sh install.sh` (`local/` stays intact).

### For contributors

Architecture, contracts, saved-state schema, patches, and tests: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md). Logs live in `local/logs/` (5 MB rotation).

```text
# Windows
.venv-v5\Scripts\python.exe scripts\launcher.py test
.venv-v5\Scripts\python.exe scripts\launcher.py check

# macOS / Linux
.venv-v5/bin/python scripts/launcher.py test
.venv-v5/bin/python scripts/launcher.py check
```

</details>

## License and disclaimer

Licensed under **GNU Affero General Public License v3.0 or later** ([LICENSE](LICENSE)); third-party notices in [NOTICE](NOTICE). OpenBB Platform and Python packages install from PyPI under their own licenses and are not redistributed here.

Unofficial project, not affiliated with, endorsed by, or sponsored by OpenBB or any data provider. Third-party data is subject to each provider's terms and may be delayed, incomplete, or wrong. Nothing here is investment, financial, legal, or tax advice. Provided "as is", without warranty of any kind.
