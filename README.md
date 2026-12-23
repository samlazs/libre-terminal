# Libre Terminal

**English** &nbsp;·&nbsp; [简体中文](docs/README.zh-CN.md) &nbsp;·&nbsp; [日本語](docs/README.ja.md) &nbsp;·&nbsp; [한국어](docs/README.ko.md) &nbsp;·&nbsp; [Español](docs/README.es.md)

A free, open-source market research terminal with built-in AI chat, running locally on your computer and opening in your browser.

**New in 1.8:** Connected cross-desk workflows with typed entity routing and one-click session Back, cache-bypassing Refresh with export provenance and typed comparisons, separated private research lists with SEC 8-K morning review, and read-only catalog card queries with screen-context preview in [AI Chat and Agent Workspace](#ai-chat-and-agent-workspace).

28 dashboards covering equities, options, sovereign yield curves, TRACE corporate bonds, credit spreads, FX, commodities, energy, maritime shipping, macro data, SEC filings, and news. Data comes from public and official sources (Federal Reserve, ECB, BIS, IMF, OECD, SEC, FINRA, CFTC, EIA, FDIC, Yahoo Finance, Nasdaq, TMX, and Deribit) via the [OpenBB Platform](https://github.com/OpenBB-finance/OpenBB). Most screens work immediately with no account, login, or API key.

**[Try the interactive demo](https://samlazs.github.io/libre-terminal/)** *(live UI on a frozen market snapshot)*

![Cross-asset Markets Summary in Libre Terminal](docs/markets-summary.jpg)

*Markets Summary: watchlist, market headlines, index and Treasury futures, U.S. sectors, normalized returns, currencies, and country ETFs on one screen.*

## Download (Windows 10 / 11, 64-bit)

**[Download Libre-Terminal-Setup.exe](https://github.com/samlazs/libre-terminal/releases/latest/download/Libre-Terminal-Setup.exe)** &nbsp;·&nbsp; [Latest release notes](https://github.com/samlazs/libre-terminal/releases/latest)

No Python, coding tools, or accounts needed: just an internet connection and about 1 GB of free space. Run the installer (no admin rights required) to install under your Windows user account and add **Libre Terminal** to your Start menu and Desktop. Setup takes 2 to 5 minutes; if Windows shows *"Windows protected your PC"*, click **More info**, then **Run anyway**.

Prefer a portable folder with no installer? Download **[Libre-Terminal-Windows.zip](https://github.com/samlazs/libre-terminal/releases/latest/download/Libre-Terminal-Windows.zip)** (not *Source code (zip)*), extract it to a short local path like `C:\Libre-Terminal`, and run `Install.cmd` then `Start.cmd`. Checksums for both files are in `SHA256SUMS.txt`.

Everything runs on your machine. Outbound traffic goes only to the data providers you view, the GitHub update check, and any AI provider or Libre Chat relays you turn on.

> Unofficial project, not affiliated with OpenBB or any data provider. Built for research only: market data can be delayed, incomplete, or revised, and nothing here is investment advice. See [License and disclaimer](#license-and-disclaimer).

<!-- ai-providers-start -->
## AI Chat and Agent Workspace

Click **AI Chat** in the top bar (or press `Ctrl+Shift+A`) to open a side panel beside your active screen, or switch from **Human Workspace** to **Agent Workspace** for full-screen research desks.

Ask about the cards on your screen, tag individual cards as context, or ask a cross-company question such as *"Compare NVDA and AMD LTM gross margin from their SEC filings, and summarize what each latest 10-Q says drove the change."*

- **Grounded in terminal data:** Pulls directly from SEC 10-K/10-Q/8-K filings, LTM/MRQ financial statements, FINRA short volume, and the terminal's market views rather than the model's training data.
- **Checked numbers, exact math:** Ratios, spreads, and growth rates run through a built-in calculator instead of the model doing the math itself. Every number in a reply is checked against the data fetched in that turn, and any figure that cannot be traced is flagged inline.
- **Workspace canvases:** In **Agent Workspace**, run multiple research desks at once, build charts, tables, and KPI strips bound directly to fetched data, and click **Save as Dashboard** to turn a desk into a permanent tab.

Nothing connects until you explicitly allow a provider in **Keys › AI Connection**:

| Mode | Supported providers | Where data goes |
|---|---|---|
| **Local model** | Ollama, LM Studio | Stays on your PC (**Local-Only Private Mode** is on by default) |
| **Local CLI** | Claude Code, Codex CLI, Gemini CLI, Antigravity CLI, OpenCode | Uses your existing CLI sign-in inside an isolated temp folder with no disk or shell access |
| **Own cloud key** | OpenRouter, OpenAI, Anthropic, Gemini, Groq, DeepSeek, custom HTTPS | Sent to your chosen provider under its terms; your key is encrypted locally with your Windows account |
<!-- ai-providers-end -->

## Jump straight to any screen

Press `/` or `Ctrl+G` from anywhere to search tickers, company names, CIKs, CUSIPs, datasets, or Bloomberg-style mnemonics:

```text
NVDA FA       Company financials (SEC LTM/MRQ statements)
NVDA FG       Multi-metric fundamental chart (revenue, margins, YoY/QoQ)
AAPL ERN      Earnings scorecard, surprises, and SEC 8-K press release
JPM BND       Issuer corporate bonds on FINRA TRACE, curve, and pricer
SAP.DE RV     Relative valuation and editable peer comps
WIRP          OIS-implied central bank policy paths from CFTC swaps
HMAP          Cap-weighted S&P 500 sector and stock heatmap
MSC           Cross-sectional Market Scatter (returns vs. valuation/profitability)
```

Daily workflow tools built into every screen:

- **Watchlists & My list:** Track custom lists with five return horizons, 3-month sparklines, and 52-week ranges, then filter any symbol table or news feed to your active watchlist with **My list**.
- **Editable comps:** Auto-selected peers with USD-converted market cap and EV, peer median/mean/high/low rows, and one-click outlier exclusion.
- **Compare chart:** Plot up to eight securities or FRED series (`FRED:DGS10`) as price, percent change, ratio, spread, or drawdown, with moving averages, log scale, and NBER recession shading.
- **Source switching on every card:** Click `Source: SEC` (or any provider badge) in a card header to swap providers or open the original source page. Tickers route automatically to the covering exchange (U.S. options via Yahoo/Nasdaq/Cboe, Canadian via TMX, crypto via Deribit).
- **Exports, templates, links & custom layouts:** Export any table to CSV, calendars to `.ics`, or charts to PNG. Save reusable chart templates on Fundamental Chart and Market Scatter, copy direct `?goto=...` deep links from card menus, and keep TradingView drawings per ticker locally. Add tabs or dashboards with `+`, import/export layouts as JSON, or restore defaults via **⋯ › Reset to default layout**. Press `?` for shortcuts.

## Inside the terminal

<table>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/company-overview.jpg" alt="Company overview for Apple" /><br />
      <em><b>Company › Overview:</b> price chart, valuation and profitability snapshot, analyst consensus, and company news.</em>
    </td>
    <td width="50%" valign="top">
      <img src="docs/rates-policy-path.jpg" alt="OIS-implied Federal Reserve policy path and FOMC statement" /><br />
      <em><b>Rates &amp; Curves › Policy Expectations:</b> OIS-implied Fed path (today vs. 1W and 1M ago) from CFTC swaps above FOMC releases.</em>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/credit-bonds-trace.jpg" alt="FINRA TRACE bond table, issuer yield curve, bond pricer, debt maturity wall, and price history" /><br />
      <em><b>Credit › Bond Lookup (TRACE):</b> traded corporate bonds with ratings and YTW, issuer curve, bond pricer, and 10-K maturity wall.</em>
    </td>
    <td width="50%" valign="top">
      <img src="docs/energy-eia-fundamentals.jpg" alt="EIA crude, Cushing, gasoline, and distillate 5-year seasonal inventory bands" /><br />
      <em><b>Energy › Oil:</b> commercial and SPR crude stocks, 5-year seasonal bands for Cushing, gasoline, and diesel, plus production and demand (free EIA key).</em>
    </td>
  </tr>
</table>

<details>
<summary><strong>More screenshots (11)</strong></summary>

- **Company › Price & Peers** — editable comps table with peer medians and risk vs. peers:<br>![Comparable companies table for Apple](docs/company-comps.jpg)
- **Company › Estimates** — consensus vs. reported EPS/revenue, implied vs. realized moves, and inline SEC 8-K release:<br>![Earnings scorecard and SEC 8-K release](docs/company-earnings.jpg)
- **Equity Options › Volatility** — dealer gamma exposure with Max Pain, volatility cone, IV smile, and 3D surface:<br>![Options volatility analytics](docs/options-volatility.jpg)
- **Rates & Curves › By Country** — official Treasury par curve vs. 1M and 1Y ago, bp changes, and BIS policy history:<br>![U.S. yield curve comparison](docs/rates-by-country.jpg)
- **Futures & Positioning › Futures** — cross-asset front-month board with move rankings, VIX, Fed funds, and WTI curves:<br>![Futures board and curves](docs/futures-positioning.jpg)
- **Currencies › Board** — regional spot board with currency strength vs. dollar pair moves:<br>![Currencies board](docs/currencies-board.jpg)
- **Credit › Spreads** — ICE BofA OAS by rating and region alongside CFTC 5-year CDX and iTraxx levels:<br>![Credit spreads and CDS indices](docs/credit-spreads-cds.jpg)
- **Energy › Overview** — crude, TTF vs. Henry Hub, crack spreads, and tanker transits:<br>![Energy markets overview](docs/energy-overview.jpg)
- **Trade & Shipping › Chokepoints** — IMF PortWatch daily vessel counts vs. 1Y ago and 2023 across major straits:<br>![IMF PortWatch maritime chokepoints](docs/trade-chokepoints.jpg)
- **Economy by Country › Country Monitor** — 17-economy macro scorecard with IMF CPI and BIS rate history:<br>![Global macro Country Monitor](docs/macro-country-monitor.jpg)
- **News › Markets** — deduplicated market wire beside official central bank and regulator releases:<br>![Market and official news feeds](docs/news-situation-room.jpg)

</details>

## Coverage by dashboard

| Area | Dashboards and key views |
|---|---|
| **Overview** | **Markets Summary** (cross-asset boards, S&P 500 Market Heatmap, Market Scatter `MSC`, watchlists, normalized performance, futures, G10 yields, style box, chokepoints, watchlist-filtered news), **Calendars & Events** (economic and earnings with beat/miss coloring, dividends, IPOs) |
| **Equities** | **Company** (overview, SEC/Yahoo financial statements with LTM/MRQ and accounting-standard badge, multi-metric Fundamental Chart `FG`, estimates and 8-K releases, decoded 8-K Key Developments, editable comps, 3/5/10Y valuation bands, ROIC/DuPont, insiders, 13F holders, FINRA daily short volume and weekly ATS/dark pool, extracted 10-K/10-Q sections, options), **Screeners & Movers**, **Canada (TMX)**, **Nordics (Nasdaq Nordic)** |
| **Indices, ETFs & Factors** | **Indices** (world boards, constituents, S&P 500 multiples back to 1871 incl. Shiller CAPE, VIX curve), **ETFs & Mutual Funds** (holdings, exposures, N-PORT, fund overlap), **Factors & Styles** (Relative Rotation Graph, correlations, Fama-French) |
| **Rates & Credit** | **Rates & Curves** (45-country yields matrix, daily official curves for US, Euro area, DE, UK, JP, CA, SE, BR plus ~30 monthly OECD countries, CFTC OIS policy paths for 6 central banks, FOMC documents), **Credit** (ICE BofA OAS, CFTC 5Y CDX/iTraxx, private credit/BDCs, Structured Credit holders via Fed Z.1/ECB FVC, NY Fed ABS/MBS dealer positions, SEC ABS-15G pipeline, MBS/ABS pool & tranche pricer, FINRA TRACE bond lookup, issuer curve, pricer, 10-K maturity wall), **Government Finance** (public debt, TGA, auctions, Fed balance sheet, dealer fails) |
| **Derivatives** | **Equity Options** (chains, term structure, IV smile, 3D surface, dealer gamma & Max Pain, vol cone, strategy payoffs), **Futures & Positioning** (cross-asset front-month board, VIX/Fed funds/WTI curves, CFTC COT) |
| **Currencies** | **Currencies** (spot board, 8-major currency strength, cross-rate matrix, 2Y rate differentials, REER, reserves, CFTC FX forwards, implied vol, COT) |
| **Commodities & Energy** | **Commodities** (boards, WTI/gas/gold/copper curves, COT), **Energy** (crude, refining cracks, TTF vs. Henry Hub, EIA 5Y seasonal stocks, LNG, hourly U.S. grid & nuclear outages, uranium, JODI, STEO), **Agriculture & Food** (grains/softs/livestock curves, WASDE/PSD, USDA) |
| **Crypto** | **Crypto** (spot boards, Deribit order books, option chains, vol smile/surface, funding rates, DVOL vs. 30D realized vol) |
| **Macro & Economy** | **Economy by Country** (17-economy Country Monitor, OECD, external accounts, Caldara-Iacoviello geopolitical risk, IMF WEO), **U.S. Economy** (GDPNow, Cleveland Fed inflation nowcasts, BLS CPI/PPI/payrolls/JOLTS, housing/CRE, all 12 regional Feds), **Money & Banking** (delinquencies, FDIC failures, FFIEC UBPR bank peer percentiles, Fed/ECB liquidity), **Trade & Shipping** (IMF PortWatch chokepoints, disruption maps, bilateral tariffs), **Data Explorers** (FRED, BLS, IMF, OECD, ECB, Fed search + Data Status) |
| **Government** | **U.S. Congress** (bills, votes, amendments, members, calendars), **Federal Spending** (USAspending budgets, awards, top recipients) |
| **News & Research** | **News** (deduplicated market wire, official central bank and regulator feed, company/regional news), **SEC Filings & Enforcement** (EDGAR full-text search, filing viewer, extracted sections, SEC litigation, Form ADV) |

## What to know about the data

- **Right or blank with a note.** Every card names its source and latest data date, declares units and currencies per column, and blanks implausible derived figures with a note rather than displaying a guess. Substitutes, cached copies, and partial responses are flagged on the card.
- **Delayed quotes, no trading.** Market prices come from Yahoo Finance. No real-time tick streaming, order entry, or price alerts.
- **Credit and rates limits.** CDS covers on-the-run 5-year index CDS from CFTC swap prints; no single-name CDS. Corporate bonds come from FINRA TRACE last-sale reports; individual U.S. Treasury security quotes are not included. Daily official sovereign curves cover the U.S., Euro area, Germany, U.K., Japan, Canada, Sweden, and Brazil; ~30 other countries use monthly 3M/10Y OECD series (so BTP-Bund and OAT-Bund are monthly).
- **Earnings timing.** **Company › Estimates** uses Yahoo Finance for consistent consensus and reported EPS; the Earnings calendar uses Investing.com (Nasdaq fallback), so figures can differ slightly. The SEC 8-K Exhibit 99.1 press release loads immediately from EDGAR while Yahoo updates. Earnings call transcripts need no key: the newest call of a company comes from Yahoo Finance, earlier calls (U.S. companies) from the DefeatBeta dataset; some calls are missing.
- **Total return vs. price return.** Stock-and-ETF-only boards show total return; mixed boards (with indices, futures, FX, or crypto) show price return. Each board's footer states which one it displays.
- **Macro actuals only.** Macro dashboards show official releases and IMF forecasts, not PMI surveys. Economist consensus appears only on the Economic calendar (Investing.com, Nasdaq fallback).
- **Geographic scope & upstream fallbacks.** Prices, statements, estimates, holders, and comps work globally; SEC, FINRA TRACE, FINRA short volume, FDIC/FFIEC, and U.S. options analytics apply to U.S. issuers (Canada and Nordics have dedicated dashboards). When upstream feeds throttle or fail, automatic fallbacks kick in (Cboe options → Yahoo chains with local Black-76 Greeks; `multpl.com` → Shiller's `ie_data.xls`), always labelled on the card. Check **Data Explorers › Data status** for live feed health.

## Optional free API keys

Nearly every opening tab works keyless. Cards requiring a key say so and sit after keyless cards. Click **Keys** in the top bar (or run `Setup-Keys.cmd`) to add any of these free public keys:

| Provider | What the key adds | Sign-up |
|---|---|---|
| **FRED** | Full U.S. macro history, ICE BofA credit spreads, commodity spot prices, U.S. Economy dashboard *(many overview charts also work keyless via public CSVs)* | [fredaccount.stlouisfed.org/apikeys](https://fredaccount.stlouisfed.org/apikeys) |
| **EIA** | Crude, product, and natural gas inventories, 5-year seasonal ranges, LNG exports, hourly grid data, STEO forecasts | [eia.gov/opendata/register.php](https://www.eia.gov/opendata/register.php) |
| **BLS** | CPI, PPI, Employment Situation, JOLTS, real earnings, and productivity tables | [data.bls.gov/registrationEngine](https://data.bls.gov/registrationEngine/) |
| **Congress.gov** | U.S. House and Senate bills, votes, amendments, members, and committee reports | [api.congress.gov/sign-up](https://api.congress.gov/sign-up/) |

Keys are stored locally, never logged or returned after saving, and sent only to their respective provider.

## Libre Chat (optional, experimental)

Click **Chat** in the top bar to open an optional Nostr-based chat drawer (docked or floating) for talking markets with other Libre Terminal users. It is off every time the terminal starts and makes zero network connections until you enable it.

It supports contacts-first encrypted DMs, message requests for strangers, QR contact cards, private invite-code rooms, `$TICKER` links, and attached dashboard cards. Room messages are permanent and readable by Libre Terminal users; relays see your IP while connected. **Do not use Libre Chat for business communications at regulated firms.** See [docs/LIBRE-CHAT.md](docs/LIBRE-CHAT.md) for details, backups, and privacy notes.

<details>
<summary><strong>Updating, portable ZIP instructions, and troubleshooting</strong></summary>

### Portable ZIP install & upgrades

1. Download `Libre-Terminal-Windows.zip` (not *Source code (zip)*), right-click it, choose **Extract All...**, and place the extracted `Libre-Terminal` folder in a short local path such as `C:\Libre-Terminal` (avoid OneDrive).
2. Double-click **`Install.cmd`** (2 to 5 minutes; click **More info › Run anyway** if SmartScreen prompts).
3. Double-click **`Start.cmd`**. The first launch takes about a minute and opens `http://127.0.0.1:6950`. Use the top-bar **Stop** button or **`Stop.cmd`** to shut down.

- **Updating:** Starting Libre Terminal checks GitHub for newer releases and offers to update in place while keeping your `local` folder (watchlists, layouts, peer lists, keys, Agent Workspaces, and Libre Chat data). To migrate a ZIP install to `Libre-Terminal-Setup.exe`, select your old folder on the installer's *Import your data* page.
- **Backing up or moving PCs:** Stop the terminal and copy the `local` folder. If you use Libre Chat, export your chat key (**Chat › Settings › Export ncryptsec**) before moving accounts or machines.
- **Uninstall:** Installer users can remove it from **Apps › Installed apps** (your `local` data folder is kept unless you choose to delete it). ZIP users can run `Stop.cmd` and delete the folder. Silent install for IT: `Libre-Terminal-Setup.exe /VERYSILENT /NORESTART`.

### Troubleshooting

| Problem | Fix |
|---|---|
| *"Windows protected your PC"* | Click **More info**, then **Run anyway**. Needed once per downloaded file. |
| Files will not run / *"inside the ZIP"* | Extract `Libre-Terminal-Windows.zip` first, then run from the extracted folder. |
| Install fails in OneDrive or a long path | Move the folder to a short local path like `C:\Libre-Terminal` (under 83 characters unless Windows long paths are enabled) and re-run `Install.cmd`. |
| Install stops partway through | Usually a corporate proxy, VPN, firewall, or antivirus. Allow `astral.sh`, `github.com`, and `pypi.org` (or try another network) and re-run setup; it resumes where it stopped. |
| Browser did not open | Open `http://127.0.0.1:6950` manually, or re-run `Start.cmd` and check the last lines in its window. |
| Port already in use | Run `Start.cmd --ui-port 7950 --v5-port 7900` inside the folder (saved for future launches). |
| Slow first start or stalled cards | First launch takes up to ~90 seconds while data services start. Click **Restart** in the top bar to reset stalled services and clear cached errors; check `local/logs/` for details. |
| A card asks for an API key | Click **Keys** in the top bar (or run `Setup-Keys.cmd`), add the free key, and restart services if prompted. |
| Want the default layout back | Click **⋯** on the dashboard and choose **Reset to default layout**. |

</details>

<details>
<summary><strong>Advanced options, macOS / Linux, and contributors</strong></summary>

### Startup and backend options

- **Skip the first-launch wait:** `Start.cmd --no-wait` opens the browser while data services finish warming up.
- **Manage update checks:** `Start.cmd --no-update` (or `TERMINAL_NO_UPDATE=1`) skips the check once. Run `.venv-v5\Scripts\python.exe scripts\launcher.py update` (`--check`, `--yes`, or `--enable`) to manage updates manually.
- **Start menu / Desktop shortcuts (ZIP installs):** `.venv-v5\Scripts\python.exe scripts\launcher.py shortcut --desktop` (`shortcut --remove` deletes them).
- **Legacy V4 backend (+480 MB):** `Install.cmd --with-v4` and `Start.cmd --with-v4` adds 39 legacy cards (FMP, Intrinio, Finviz, EconDB, WSJ); an optional free [FMP key](https://site.financialmodelingprep.com/developer/docs) fills in the FMP cards.
- **Custom data path & desktop-app origins:** Set `TERMINAL_LOCAL_DIR` to move `local/`. Set `TERMINAL_EXTRA_ORIGINS` to exact trusted origins (no `*`) for read-only desktop app integration. Services bind strictly to `127.0.0.1`.

### macOS / Linux (experimental, untested)

Windows 10/11 (64-bit) is the only tested platform. Best-effort shell scripts share the same launcher:

```sh
git clone https://github.com/samlazs/libre-terminal.git && cd libre-terminal
sh install.sh
sh start.sh          # opens http://127.0.0.1:6950 ; stop with: sh stop.sh
```

An experimental macOS disk image (`Libre-Terminal-macOS.dmg`) is attached to pre-releases tagged `vX.Y.Z-macos.N` on the [Releases page](https://github.com/samlazs/libre-terminal/releases). It is built and smoke-tested automatically but not tested by hand; `README-macOS.txt` inside the image explains the first launch.

Update a git clone by stopping the terminal, running `git pull`, and re-running `Install.cmd` or `sh install.sh` (`local/` is untouched).

### For contributors

Architecture, data contracts, saved-state schema, runtime patches, and tests are documented in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md). Logs live in `local/logs/` and rotate automatically at 5 MB.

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

Licensed under the **GNU Affero General Public License v3.0 or later** ([LICENSE](LICENSE)); third-party notices are in [NOTICE](NOTICE). The OpenBB Platform and other Python packages are installed from PyPI under their own licenses and are not redistributed here.

Unofficial project, not affiliated with, endorsed by, or sponsored by OpenBB or any data provider; names identify compatible software and data sources only. Data comes from third parties under their own terms, which you are responsible for respecting, and may be delayed, incomplete, or wrong. Nothing here is investment, financial, legal, or tax advice. The software is provided "as is", without warranty of any kind.
