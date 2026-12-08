# Libre Terminal

**English** &nbsp;·&nbsp; [简体中文](docs/README.zh-CN.md) &nbsp;·&nbsp; [日本語](docs/README.ja.md) &nbsp;·&nbsp; [한국어](docs/README.ko.md) &nbsp;·&nbsp; [Español](docs/README.es.md)

A free, open-source market research terminal that runs on your own computer and opens in your browser.

It puts equities, options, sovereign yield curves, corporate bonds, credit spreads, FX, commodities, energy, shipping, macro data, SEC filings, and news in one place, across **28 dashboards**. The data comes from public and official sources (Federal Reserve, ECB, BIS, IMF, OECD, SEC, FINRA, CFTC, U.S. EIA, FDIC, Yahoo Finance, Nasdaq, TMX, and Deribit) through the open-source [OpenBB Platform](https://github.com/OpenBB-finance/OpenBB).

Most of it works straight away, with no account, login, or API key. Optional free keys from FRED, EIA, BLS, and Congress.gov add more U.S. economic, energy, labor, and legislative data.

> **[Try the interactive demo](https://samlazs.github.io/libre-terminal/)** *(explore the real UI in your browser on a frozen market snapshot)*<br>

![Cross-asset Markets Summary in Libre Terminal](docs/markets-summary.jpg)

*Markets Summary: watchlist, top market news, index and Treasury futures, U.S. indices and sectors, normalized returns, currencies, and country ETFs on a single screen.*

## Download and run (Windows 10 / 11)

> **Easiest: [Download the installer, `Libre-Terminal-Setup.exe`](https://github.com/samlazs/libre-terminal/releases/latest/download/Libre-Terminal-Setup.exe)** (one file: it sets everything up and adds **Libre Terminal** to the Start menu and Desktop; [details below](#windows-installer-one-file))<br>
> **Portable: [Download Libre Terminal for Windows (.zip)](https://github.com/samlazs/libre-terminal/releases/latest/download/Libre-Terminal-Windows.zip)** (extract anywhere, no installer) &nbsp;·&nbsp; [Latest release notes](https://github.com/samlazs/libre-terminal/releases/latest)

No coding tools, Python, or accounts needed, just an internet connection and about 1 GB of free space. With the ZIP:

1. **Download** [`Libre-Terminal-Windows.zip`](https://github.com/samlazs/libre-terminal/releases/latest/download/Libre-Terminal-Windows.zip). On the release page, pick that file, not *Source code (zip)*.
2. **Extract the ZIP.** Right-click the downloaded file, choose **Extract All...**, and click **Extract**. Files cannot run from inside the ZIP window.
   - *You should see:* a `Libre-Terminal` folder with `Install.cmd`, `Start.cmd`, `Stop.cmd`, and `READ-ME-FIRST.txt`. A short location such as `C:\Libre-Terminal` works best; avoid OneDrive folders.
3. **Install once.** Double-click **`Install.cmd`**. It takes 2 to 5 minutes.
   - If Windows shows *"Windows protected your PC"*, click **More info** and then **Run anyway**. You only need to do this once.
   - *You should see:* a black window with download progress, ending with a line that tells you to double-click **Start.cmd**. Close the window.
4. **Start.** Double-click **`Start.cmd`**. The first start takes about a minute.
   - *You should see:* your browser open the terminal at `http://127.0.0.1:6950` (bookmark it). The black window can be closed; the terminal keeps running in the background.
5. **Stop** with **`Stop.cmd`** when you are done. After restarting your computer, run **`Start.cmd`** again. **`Setup-Keys.cmd`** adds [optional free API keys](#optional-free-api-keys) any time.

If something goes wrong, the window says what to do next; the [troubleshooting table](#updating-and-troubleshooting) covers the common cases.

Everything runs on your own machine. The only traffic that leaves it is the requests to the data providers.

### Windows installer (one file)

> **[Download `Libre-Terminal-Setup.exe`](https://github.com/samlazs/libre-terminal/releases/latest/download/Libre-Terminal-Setup.exe)**

One file, no extracting: run it, click **Next**, and it installs for your Windows user only (no administrator rights) into `%LOCALAPPDATA%\LibreTerminal`, adds **Libre Terminal**, **Stop Libre Terminal**, and **Open Data Folder** to the Start menu and a **Libre Terminal** shortcut to the Desktop (untick it on the *Additional tasks* page if you do not want it), and sets up Python and the data packages (2 to 5 minutes, internet needed; progress is logged in `local\logs\install.log`). A later in-app update keeps working and **Apps > Installed apps** shows the new version.

- **Coming from the ZIP?** On the optional *Import your data* page, pick your old `Libre-Terminal` folder (or its `local` folder) to bring over watchlists, layouts, API keys, Agent Workspaces, and Libre Chat keys. Logs, caches, and old dashboard files are left behind, and nothing is deleted from the old folder.
- **Uninstall** from **Apps > Installed apps**. It stops the terminal and removes the program; your `local` data folder is kept unless you answer **Yes** when asked.
- **SmartScreen:** until the installer is code-signed, Windows may show *"Windows protected your PC"*: click **More info**, then **Run anyway**. Each release lists the file's SHA-256 in `SHA256SUMS.txt` so you can check the download.
- The ZIP above keeps working, and so does updating from inside the terminal. Silent install for IT use: `Libre-Terminal-Setup.exe /VERYSILENT /NORESTART`.

> Unofficial project, not affiliated with OpenBB or any data provider. Built for research only: market data can be delayed, incomplete, or revised, and nothing here is investment advice. See [License and disclaimer](#license-and-disclaimer).

## Inside the terminal

### Equities, comps, and SEC filings

Type a ticker or company name once (`AAPL`, `RY.TO`, `7203.T`, `SHEL.L`) to get price history, a business snapshot, financial statements, Street price targets, and recent analyst rating changes. Below the overview, an editable comparable-companies table converts market cap and enterprise value to USD and shows multiples, margins, growth, leverage, and peer medians.

Statements switch between reported values, common size (percent of revenue or of total assets), and year-over-year change. Growth & Ratios plots 3, 5, or 10 years of P/E, EV/EBITDA, EV/Sales, P/S, or P/B against each multiple's own median and 10th-90th percentile band, using figures as they were known on each day (SEC filings for U.S. companies, Yahoo Finance elsewhere, adjusted for currency and ADR or share-class ratios), next to ROIC and a DuPont breakdown of ROE. For U.S. banks, the snapshot adds FDIC asset-quality figures and skips multiples that have no meaning for a bank. Other tabs cover insider transactions, 13F institutional holders, FINRA short interest, extracted 10-K/10-Q Risk Factors and MD&A, and cross-company SEC comparisons.

![Company overview for Apple](docs/company-overview.jpg)

*Company Overview: interactive price chart, valuation and profitability snapshot, analyst consensus, and company news.*

![Comparable companies table for Apple with peer medians and risk versus peers](docs/company-comps.jpg)

*Company > Price & Peers: editable peer table with multiples, margins, growth, ROE, leverage, and peer medians, above metrics, quote, and risk-versus-peers cards.*

### Earnings day and options volatility

On earnings day, the Estimates tab sets expected against reported EPS and revenue beside the company's SEC Form 8-K press release (Exhibit 99.1). It also shows the two-day share price move, options-implied versus past realized moves, 12 quarters of surprise history (click any past date to load that quarter's scorecard and press release), and 30- and 90-day analyst estimate revisions.

Beyond the chains themselves, the options views plot implied volatility term structure, out-of-the-money volatility smiles, 3D volatility surfaces, open interest by expiration, and strategy payoffs (straddles, strangles, and spreads). The Volatility tab adds dealer gamma exposure by strike with the Max Pain level, and a cone of realized volatility over 10 to 126 days with today's implied volatility on top. Each ticker goes to the right source automatically: U.S. stocks pull from Yahoo Finance, Nasdaq, or Cboe, Canadian names route to the Montreal Exchange (TMX), and crypto options route to Deribit.

![Earnings scorecard and SEC 8-K release](docs/company-earnings.jpg)

*Company > Estimates: consensus vs. reported results, options-implied vs. realized moves, revisions, and the inline SEC 8-K release.*

![Dealer gamma exposure, volatility cone, implied-volatility smile, and 3D volatility surface](docs/options-volatility.jpg)

*Equity Options > Volatility: dealer gamma exposure by strike with the Max Pain level, a cone of realized volatility with today's implied volatility on top, the implied-volatility smile, and the 3D volatility surface.*

### Sovereign yield curves and central bank policy paths

Government curves come straight from central banks and finance ministries. Pick a country to plot today's curve against 1 month, 3 months, 6 months, 1 year, 2 years, or 5 years ago, read basis-point changes across tenors, and review BIS policy-rate history alongside OECD long-term rates. A separate global screen shows a 45-country yields matrix and roughly 40 central bank policy rates.

On Policy Expectations, meeting-dated overnight index swap (OIS) trade reports from the CFTC are turned into market-implied rate paths for six major central banks (Fed, ECB, BoE, BoJ, BoC, and RBA). Today's pricing is compared against one week and one month ago. A table lists each meeting period with the step priced at that meeting (in basis points and as a share of a 25 bp move) and how it has changed over the week and the month. FOMC statements, minutes, and economic projections open directly underneath, followed by San Francisco Fed term-premium estimates and Atlanta Fed rate probabilities.

![U.S. yield curve now versus 1 month and 1 year ago](docs/rates-by-country.jpg)

*Rates & Curves > By Country: Treasury par curve against 1M and 1Y ago, basis-point table, BIS policy history, and OECD 10Y yields.*

![OIS-implied Federal Reserve policy path and FOMC statement](docs/rates-policy-path.jpg)

*Rates & Curves > Policy Expectations: OIS-implied Fed path (today vs. 1W and 1M ago) from CFTC swap prints above FOMC releases.*

### Futures and currencies

One front-month board covers equity-index, Treasury, currency, commodity, and CME crypto futures. Moves are measured from the last settlement (on Sunday evening, from Friday's close) and ranked. Beneath it sit the VIX term structure, Fed funds implied policy rates by month, and the WTI curve. The Currencies dashboard pairs a spot board with currency strength: each currency against the other seven majors, set beside its move against the dollar alone, using 17:00 New York closes.

![Futures board across asset classes with move ranking, VIX, Fed funds, and WTI curves](docs/futures-positioning.jpg)

*Futures & Positioning > Futures: front-month board across asset classes, ranking of the day's moves, price history, and the VIX, Fed funds implied-rate, and WTI curves.*

![Currencies board with currency strength versus pair moves](docs/currencies-board.jpg)

*Currencies > Board: spot board by region, currency strength against pair moves, and a ranking against the dollar.*

### Corporate credit: FINRA TRACE bonds, spreads, and CDS indices

Enter a U.S. ticker, company name, or CUSIP on Bond Lookup to pull an issuer's traded corporate bonds from FINRA TRACE. Each row shows coupon, maturity, Moody's and S&P ratings, last reported price, last-sale yield (yield-to-worst on callables), and call dates. The terminal adds its own yield, modified duration, convexity, DV01, and G-spread over the matching Treasury. The issuer's full maturity yield curve and historical TRACE prices sit alongside. Clicking a CUSIP opens a bond pricer for that bond, and the issuer's debt maturity wall comes from its latest 10-K.

For broader credit markets, the Spreads tab pairs ICE BofA option-adjusted spreads (investment grade, high yield, rating tiers from AAA to CCC, and regional corporate spreads) with live on-the-run 5-year CDS index levels (CDX IG, HY, and EM; iTraxx Main and Crossover) derived from CFTC swap-repository prints. Other credit tabs cover private credit (BDCs, leveraged loans, CLOs, and listed alternative managers), corporate leverage, NY Fed bond distress, and bank lending surveys.

![FINRA TRACE bond table, issuer yield curve, bond pricer, debt maturity wall, and price history](docs/credit-bonds-trace.jpg)

*Credit > Bond Lookup (TRACE): active Apple bonds with ratings and yields, the issuer yield curve, a bond pricer, the debt maturity wall from the latest 10-K, and TRACE price history for the selected CUSIP.*

![ICE BofA credit spreads and CFTC 5-year CDS indices](docs/credit-spreads-cds.jpg)

*Credit > Spreads: ICE BofA option-adjusted spreads by rating and region alongside CFTC 5-year CDX and iTraxx index levels and history.*

### Energy markets and EIA physical fundamentals

The Energy desk covers crude benchmarks (WTI and Brent), refining margins (3-2-1, diesel, and gasoline crack spreads), European TTF versus U.S. Henry Hub natural gas, uranium, and hourly U.S. power grid demand and generation by fuel.

With a free U.S. EIA API key, weekly and monthly physical balances fill in. These include commercial and Strategic Petroleum Reserve crude inventories, Cushing, gasoline, and distillate stocks plotted against their 5-year seasonal ranges and averages, refinery utilization, U.S. crude trade flows, LNG exports, and Short-Term Energy Outlook forecasts. International crude production and exports from JODI are built in as well.

![Energy markets board, spot prices, crack spreads, and tanker transits](docs/energy-overview.jpg)

*Energy > Overview: energy futures and equities, WTI/Brent, TTF vs. Henry Hub, crack spreads, and tanker transits through key straits.*

![EIA crude, Cushing, gasoline, and distillate 5-year seasonal inventory bands](docs/energy-eia-fundamentals.jpg)

*Energy > Oil: commercial and SPR crude stocks, 5-year seasonal bands for Cushing, gasoline, and diesel, plus production, trade, and demand (uses free EIA key).*

### Maritime shipping, global macro, and situation-room news

Using IMF PortWatch data, Trade & Shipping tracks daily vessel transits through the Strait of Hormuz, Bab el-Mandeb, Suez Canal, Cape of Good Hope, Bosporus, Panama Canal, Malacca Strait, and Taiwan Strait. Traffic is split into tankers, container ships, and dry bulk, and compared with a year earlier and the pre-crisis 2023 baseline. Further tabs add port disruption maps, trade-flow diagrams, and bilateral tariffs.

The Country Monitor puts GDP growth, inflation, unemployment, policy rates, and sovereign yields for 17 major economies in one table. Clicking a country updates the IMF inflation, BIS policy-rate, yield curve, and news panels beneath it. Other tabs track Caldara-Iacoviello geopolitical risk across 44 countries, U.S. bank credit quality, FDIC bank failures, and individual bank ratios against peer-group percentiles (FFIEC UBPR).

The News dashboard separates curated market headlines (folding duplicate wire stories into a single row) from a dedicated stream of official releases published by central banks, statistical offices, and financial regulators.

![IMF PortWatch maritime chokepoint monitor and shipping lane charts](docs/trade-chokepoints.jpg)

*Trade & Shipping > Chokepoints: daily vessel counts vs. 1Y ago and 2023, oil tanker transits, Red Sea vs. Cape diversions, and Asian lanes.*

![17-economy global macro Country Monitor with IMF CPI and BIS rate history](docs/macro-country-monitor.jpg)

*Economy by Country > Country Monitor: 17-economy macro scorecard with IMF consumer-price inflation and BIS policy-rate history.*

![Market monitor news feed alongside official central bank and regulator releases](docs/news-situation-room.jpg)

*News > Markets: curated financial press with duplicate stories folded on the left, beside official releases from the Fed, SEC, BEA, and other regulators.*

## Coverage by dashboard

| Area | Dashboards and main tabs |
|---|---|
| **Overview** | **Markets Summary**: cross-asset quote boards over five return horizons, index and Treasury futures, watchlists, normalized performance, G10 yields, U.S. equity style box, movers, geopolitical risk, shipping chokepoints, news, and calendars, **Calendars & Events** |
| **Equities** | **Company** (overview, SEC and Yahoo financial statements with LTM/MRQ and declared accounting standards, estimates and 8-K releases, peers and comps, growth and ratios with valuation bands, ownership and insiders, dividends, SEC filings, FINRA daily short volume and weekly ATS/dark-pool charts, options), **Screeners & Movers**, **Canada (TMX)**, **Nordics (Nasdaq Nordic)** |
| **Indices, ETFs & Factors** | **Indices** (world boards, constituents, S&P 500 valuation multiples back to 1871 including Shiller CAPE, VIX futures curve), **ETFs & Mutual Funds** (holdings, exposures, sector weights, N-PORT filings, holdings overlap between two funds), **Factors & Styles** (factor boards, Relative Rotation Graph, cross-asset correlation and risk statistics, Fama-French factors) |
| **Rates & Credit** | **Rates & Curves** (global yields, by country, U.S., euro area, money markets, CFTC swaps and OIS, policy expectations, FOMC documents), **Credit** (OAS spreads, CFTC CDS indices, private credit and BDCs, corporate debt, bank lending surveys and stress, FINRA TRACE bond lookup, issuer curve, bond pricer, debt maturity wall), **Government Finance** (public debt, Treasury cash balance, auctions, Fed balance sheet, primary dealer fails) |
| **Derivatives** | **Equity Options** (chains, stats, term structure, IV smile, 3D surface, gamma exposure and Max Pain, volatility cone, straddles, strangles, spreads, payoff), **Futures & Positioning** (front-month board, VIX term structure, Fed funds implied policy rates, WTI curve, price history, CFTC Commitments of Traders for S&P 500, Nasdaq, Treasury, and currency futures) |
| **Currencies** | **Currencies** (spot board, currency strength vs. pair moves, cross-rate matrix, policy-rate differentials, spot against the 2-year rate differential, real effective exchange rates, FX reserves, CFTC FX forwards, implied volatility, COT positioning) |
| **Commodities & Energy** | **Commodities** (boards, WTI, gas, gold and copper curves, COT positioning), **Energy** (crude, products, refining cracks, TTF vs. Henry Hub, EIA 5-year seasonal inventories, LNG exports, hourly grid demand and fuel mix, nuclear outages, uranium, JODI, STEO forecasts), **Agriculture & Food** (grain, softs and livestock curves, COT positioning, WASDE/PSD balances, USDA and regional Fed farm data) |
| **Crypto** | **Crypto** (spot boards, price history, Deribit order books, option chains, volatility smile and surface, funding rates, DVOL vs. 30-day realized volatility) |
| **Macro & Economy** | **Economy by Country** (Country Monitor, OECD snapshot, external accounts, Caldara-Iacoviello geopolitical risk, IMF WEO forecasts), **U.S. Economy** (Atlanta Fed GDPNow, Cleveland Fed inflation nowcasts, BLS CPI/PPI/payrolls/JOLTS tables, housing and CRE, business surveys, all 12 regional Feds), **Money & Banking** (delinquencies, charge-offs, FDIC bank failures, single-bank UBPR peer percentiles and FFIEC call reports, Fed and ECB liquidity), **Trade & Shipping** (IMF PortWatch chokepoints, disruption maps and flows, port volumes, bilateral trade and tariffs), **Data Explorers** (search FRED, BLS, IMF, OECD, ECB, and Federal Reserve series, plus Data Status) |
| **Government & Regulation** | **U.S. Congress** (bills, laws, amendments, votes, members, committee calendars), **Federal Spending** (USAspending agency budgets, contract awards, and top recipients) |
| **News & Research** | **News** (market monitor, official central bank and regulator feed, ranked company and regional news), **SEC Filings & Enforcement** (EDGAR full-text search, filing viewer, extracted sections, SEC litigation releases, Form ADV advisers) |

## Working in the terminal

- **Search from anywhere (`/` or `Ctrl+G`):** Type a ticker, company name, SEC CIK, CUSIP, or dataset (`toyota`, `rheinmetall`, `SHEL.L`, `CIK 320193`, `037833100`, `cpi`, `sofr`, `wasde`). Stocks open in Company, ETFs in ETFs & Funds, and indices, currencies, futures, or coins in the main chart.
- **Watchlists:** Keep your own lists of tickers with last price, daily change, five return horizons, 3-month sparklines, and 52-week ranges in each security's trading currency.
- **Compare chart:** Plot up to eight securities or FRED series (`FRED:DGS10`) on one axis as price, percent change, ratio, spread, or drawdown, with candlesticks, volume, 50- and 200-day moving averages, log scale, and NBER recession shading.
- **Editable comps:** Comparable companies tables auto-select peers and compute peer median, mean, high, and low summary rows; you can exclude outlier peers in one click or add and remove tickers per company with your list saved locally.
- **Source attribution on every card:** Each card names its source in the header (`Source: SEC`). Click it to switch to another provider for the same data or open the original source page. Cards that depend on a ticker route automatically to the exchange or provider that covers it (U.S. options via Yahoo/Nasdaq/Cboe, Canadian options via TMX, crypto options via Deribit; U.S. ETF holdings via Nasdaq, Canadian via TMX).
- **Chart and table controls:** Change date ranges (`1M` to `Max`), switch transforms (`Level`, `YoY %`, `Indexed`, `Seasonal` against the 5-year range), filter symbol tables to your active watchlist with **My list**, or show and hide table columns without editing your saved layout. Export any table to CSV (with its source line), download event calendars as `.ics`, or save any chart as PNG.
- **Custom dashboards:** Build your own tabs or dashboards with `+`, rearrange cards freely, import and export layouts and watchlists as JSON, and restore any built-in dashboard to its original layout through **⋯ > Reset to default layout**.
- **Shortcuts and status:** Press `?` to view keyboard shortcuts (`/` focuses search, `s` changes the symbol on the current page, `[` and `]` move between tabs, double-clicking a card header maximizes it). Open **Data Explorers > Data status** to see which sources are down upstream and which API keys are configured.

## Libre Chat (experimental, opt-in)

Libre Chat is an optional chat drawer built on the open Nostr protocol, opened from the top-bar **Chat** button. It is off every time Libre Terminal starts: nothing connects to any relay until you click **Chat** and enable it, so if you never enable it, the terminal never exchanges any data over Nostr. The relays it uses (four public relays by default) can be changed in **Chat > Settings**.

- **Your chats, open or closed:** After enabling, the drawer opens on your list of chats: the global room (everyone is in it and it cannot be left), any rooms you added, and direct messages; click one to switch to it (clicking a closed chat opens it). **Chat > Settings** lists every chat with its green **Open** / red **Closed** switch. Close any chat you do not want: a closed chat downloads nothing at all. If you still want to hear about it, set **Notify while closed** to **Mentions** or **All** (its messages are then downloaded in the background to count them).
- **Your own rooms:** Join a named room (anyone using Libre Terminal who types the same name can join) or create a private room and share its invite code (`ltroom1…`); only people with the code can read or post. To remove someone from a private room, create a new one. Rooms are added in **Chat > Settings**, where rooms you added can also be closed, left (**Leave**) or removed with their history (**Delete**).
- **Libre Terminal only:** Room messages are encrypted to a room key and posted under one-time keys, so relays and other Nostr apps see only opaque events. Direct messages are end-to-end encrypted (NIP-17, NIP-59, NIP-44 v2) with a Libre Terminal key layer, so other Nostr apps can neither read them nor send you ones Libre Terminal accepts. There is no public profile: your display name travels only inside your encrypted messages.
- **Ticker & card sharing:** `$TICKER` mentions link straight to the security in the terminal. You can attach a card from the active built-in dashboard (`+ Card`), and incoming `lt-card` attachments only open if their dashboard and card IDs exist in the built-in layout; unknown IDs or malformed tickers stay inert plain text.
- **Contacts & mentions:** Save any key as a local contact with your own nickname and note (stored only in `local/chat/`, never published); a saved nickname always replaces the name a key gives itself, and an unsaved key whose name copies a contact's nickname or your own name is flagged `unverified`. Type `@` to mention someone: mentions of you are highlighted and counted on the chat's `@` badge.
- **Local search & export:** Search the messages stored on this computer (text, contact nicknames, and names; deleted and muted messages excluded) and export a room or a DM thread as CSV or JSON. Exports are served with `Cache-Control: no-store`, contain public keys and message text only (never a secret key), and neutralise spreadsheet formulas in CSV cells.
- **No moderators:** Nobody can hide messages for others. You decide what you see: mute users, hide messages, or mute words (kept on this computer only; **Chat › Settings › Muted** lists them, adds muted words, and undoes any of them), close a chat, or set a proof-of-work minimum (NIP-13). Outgoing rate limits and per-author flood caps keep spam down.
- **Privacy & compliance:** The global room and named rooms are readable by anyone running Libre Terminal or reading its source, and room messages are permanent (deletion requests are advisory only). Relays see your IP address while you are connected. Remote URLs are shown as links and never auto-loaded as images. Do not use this chat for business communications at regulated firms.
- **Local key storage:** Your key and private-room codes live under `local/chat/` (encrypted via Windows DPAPI at rest, or passphrase-encrypted NIP-49 `ncryptsec` on macOS/Linux and for exported backups). Secret keys never leave the local Python server and never reach the browser or logs. The Windows-protected key opens only under the same Windows account, so before moving to another computer, back it up with **Chat > Settings > Export ncryptsec** and import it there.

<!-- ai-providers-start -->
## Agent Workspace

Click **Agent Workspace** in the top bar for full-screen research desks (with open/settled desks and concurrent runs), or click **AI Chat** (or press `Ctrl+Shift+A`) to open the docked chat drawer. Nothing in the workspace engine or page script loads until you open it or open a dashboard saved from a workspace, so normal terminal startup adds zero overhead.

- **Grounded answers and inline checks:** Every figure in a reply or analyst brief is verified against the turn's audited tool outputs (`calc`, SEC EDGAR 8-K readings, `/x/financials` LTM/MRQ statements, `/x/short_volume`, and the terminal's `/x/*` views) — untraceable figures are highlighted inline as unverified, and links are restricted to known public-data hosts or exact source URLs returned during the turn.
- **Filings, statements, and exact math:** Reads 10-K and 10-Q narrative sections (MD&A, risk factors, and more, paged and filterable by keyword) alongside 8-K filings and LTM/MRQ statements, and works out ratios, growth rates, and spreads with `calc` (one expression or a batch of up to 25) instead of mental arithmetic.
- **Data-bound charts, tables, KPI strips, and live cards:** Charts, tables, and KPI strips (1 to 6 headline tiles with optional deltas) bind directly to recorded tool payloads (`tool_call_id` + column names) or `calc` results rather than handwritten numbers, alongside up to 12 live terminal cards (`x_*` or `v5`), 24 items per workspace in all. Chat replies render rich markdown, including aligned tables, with every figure still checked. Workspaces live separately in `local/ai/` with undo/redo history and never modify your saved dashboards (`local/state/state.json`) unless you explicitly click **Save as Dashboard**.
- **Three explicit connection modes (`Keys` / `AI Connection`):**
  1. **Local CLI (ACP / print mode):** Uses your existing CLI sign-in for Claude Code, Antigravity CLI, Gemini CLI, OpenCode, or Codex ACP inside an empty temporary folder outside the project tree with filesystem/terminal capabilities disabled and only the Libre Terminal MCP tool bridge exposed.
  2. **Local Model Server:** Connects to Ollama or LM Studio with **Local-Only Private Mode** enabled by default (refusing any non-loopback endpoint so data stays on your machine).
  3. **Bring Your Own Cloud Key (BYOK):** Connects via HTTPS to OpenRouter, OpenAI, Anthropic, Gemini, Groq, DeepSeek, or a custom `https://` endpoint using API keys sealed locally under your Windows account (DPAPI in `local/ai/keys.sealed`), after accepting an explicit Cloud Privacy Notice.
<!-- ai-providers-end -->

## Official sovereign yield curves

**Rates & Curves > By Country** draws each curve from its official source. Daily curves cover eight major sovereign markets with no API key, and monthly OECD rates cover roughly 30 more:

| Country / Region | Tenors and frequency | Official source |
|---|---|---|
| United States | 1M to 30Y, daily | Federal Reserve (Treasury par curve) |
| Euro area | 3M to 30Y, daily | European Central Bank (AAA government curve) |
| Germany | 6M to 30Y, daily | Deutsche Bundesbank |
| United Kingdom | 6M to 40Y, daily | Bank of England |
| Japan | 1Y to 40Y, daily | Ministry of Finance |
| Canada | 1M to 1Y bills, 2Y to long bond, daily | Bank of Canada |
| Sweden | 1M to 6M bills, 2Y to 10Y, daily | Riksbank |
| Brazil | ~2M to 10Y, daily | Tesouro Direto (fixed-rate bonds) |
| France, Italy, Spain, Switzerland, Australia, and ~30 others | 3M and 10Y, monthly | OECD |

## Optional free API keys

The opening tab of nearly every dashboard works without any keys. Cards that need a key say so clearly and sit after the keyless cards. Registering for any of these free public keys takes about two minutes:

| Provider | What the key adds | Sign-up page |
|---|---|---|
| **FRED** | Full U.S. macro history, ICE BofA credit spreads, commodity spot prices, and the U.S. Economy dashboard *(many overview, rates, and macro charts also work keyless through FRED's public CSV feed)* | https://fredaccount.stlouisfed.org/apikeys |
| **EIA** | U.S. Energy Information Administration crude, product, and natural gas inventories, 5-year seasonal ranges, LNG exports, electricity grid data, and STEO forecasts | https://www.eia.gov/opendata/register.php |
| **BLS** | U.S. Bureau of Labor Statistics CPI, PPI, Employment Situation, JOLTS, real earnings, and productivity tables | https://data.bls.gov/registrationEngine/ |
| **Congress.gov** | U.S. House and Senate bills, votes, amendments, member profiles, and committee reports | https://api.congress.gov/sign-up/ |

To add keys in the terminal, click **Keys** in the top bar (or double-click **`Setup-Keys.cmd`** in your `Libre-Terminal` folder, paste keys into the file, save, and restart). Data keys stay in `local/api_keys.env` (and apply to `~/.openbb_platform/user_settings.json` with an in-app **Restart data services** banner when needed), while optional BYOK AI keys stay sealed with Windows DPAPI in `local/ai/keys.sealed`. Keys are never logged, committed, or returned after saving, and each key is sent only to its own provider.

## What to know about the data

- **A number is right or blank with a note.** Every terminal card names its source and the date of the newest data point it used (Country Monitor shows the period of each cell). Number columns declare their unit and every amount names its currency. Key derived figures (such as valuation multiples and yields) outside a plausible range are left blank with a note rather than shown, and a fallback source, a saved copy served during an outage, or a partial answer is flagged on the card.
- **Delayed quotes, no trading.** Market prices come from Yahoo Finance. Quotes can be delayed, and there is no live tick streaming, order entry, or price alerting.
- **Earnings timing.** On the Company > Estimates tab, consensus and reported EPS come from Yahoo Finance on a single consistent basis. The Earnings calendar card lists Nasdaq's consensus, reported EPS, and surprise instead, so its figures can differ slightly from the Estimates tab. Reported figures appear once Yahoo posts them (usually hours to a day after the release), while the SEC Form 8-K Exhibit 99.1 press release loads directly from EDGAR in the meantime. Because Yahoo removes a quarter's revenue consensus right after reporting, past revenue surprises appear only for quarters the terminal saw before the release. Earnings call transcripts are not included.
- **Total return vs. price return.** Quote boards containing only stocks and funds show total return (distributions reinvested on the ex-date). Boards that include an index, future, currency, or cryptocurrency show price return. The footer line beneath each board states which one is shown.
- **Credit and bond coverage.** CDS covers on-the-run 5-year index CDS from CFTC swap-repository trade reports; single-name CDS is not available. Corporate bond prices come from FINRA TRACE last-sale reports; security-level U.S. Treasury quotes are not included.
- **Sovereign curve frequency.** Daily curves cover the eight markets listed above. Other countries rely on monthly 3-month and 10-year OECD series, so intra-euro spreads such as BTP-Bund and OAT-Bund are monthly.
- **Source interruptions.** Public providers sometimes move or retire their feeds; **Data Explorers > Data status** lists any that are currently down. When Cboe blocks automated requests to its options feed, options analytics fall back automatically to Yahoo Finance chains (computing Black-76 implied volatilities and Greeks locally), the VIX curve switches to Cboe settlement files, and U.S. index snapshots use Yahoo, with every substitute labelled on the card. Cboe intraday bars and historical option quotes have no substitute. OECD occasionally pauses requests when its rate limit is reached and recovers later. When `multpl.com` does not answer, S&P 500 valuation multiples fall back automatically to Robert Shiller's `ie_data.xls` workbook (labelled on the card).
- **Geographic scope.** Stock prices, financial statements, analyst estimates, holders, and peer comps work for listings worldwide. SEC filings, FINRA TRACE, FINRA short interest, FDIC/FFIEC bank data, and U.S. option analytics apply to U.S. issuers (Canadian and Nordic markets have their own dashboards).
- **Actuals only for macro.** Macro dashboards show official releases and IMF forecasts, not PMI releases. The one place with economist survey consensus is the Economic calendar card (Investing.com, with Nasdaq as fallback).
- **Supported platform.** Windows 10 and 11 are tested and supported.

## Updating and troubleshooting

Everything personal (your watchlists, custom layouts, peer lists, optional API keys, Agent Workspaces and sealed AI keys in `local/ai/`, and Libre Chat keys and history in `local/chat/` if enabled) lives inside the `local` folder.

- **Updating to a newer release:** **`Start.cmd`** checks GitHub for a newer release when it launches. If a newer version exists, it shows what changed and lets you update in place (keeping your `local` folder), skip once, or turn off startup checks (`launcher.py update --enable` turns them back on). If you are already on the latest version, it launches straight away. **Coming from 1.5.0?** Just double-click **`Start.cmd`** as usual and press **`[Y]`**: it updates the folder in place to the new version and keeps your `local` folder, so there is nothing to download or reinstall. For **Libre Terminal** in the Start menu (and on the Desktop), run `.venv-v5\Scripts\python.exe scripts\launcher.py shortcut --desktop` in that folder once (`shortcut --remove` takes them away again), or switch to `Libre-Terminal-Setup.exe` and pick your old folder on its *Import your data* page. To update by hand instead: run **`Stop.cmd`** in your old folder, download and extract the new ZIP, copy your old `local` folder into the new `Libre-Terminal` folder, then run **`Install.cmd`** and **`Start.cmd`**.
- **Backing up or moving computers:** Stop the terminal and copy the `local` folder. If you use Libre Chat, also export your chat key (**Chat > Settings > Export ncryptsec**), because its Windows-protected copy does not open on another computer or account. To start completely fresh, stop the terminal and delete `local`.

| Problem | What to do |
|---|---|
| *"Windows protected your PC"* | Click **More info** and then **Run anyway**. Only needed once; `Install.cmd` unblocks the other `.cmd` files automatically. |
| Files will not run / *"inside the ZIP"* | Right-click `Libre-Terminal-Windows.zip`, choose **Extract All...**, and open the extracted `Libre-Terminal` folder. |
| Install fails inside OneDrive or a long path | Move the extracted folder to a short local path such as `C:\Libre-Terminal` and double-click `Install.cmd` again. Windows limits file paths to 260 characters, so `Install.cmd` stops before downloading anything when the folder path is longer than 83 characters (unless Windows long paths are turned on). |
| Install stops partway through | Usually a company proxy, firewall, VPN, or antivirus block. Try another network (a home connection or phone hotspot) or ask IT to allow `astral.sh`, `github.com`, and `pypi.org`, then run `Install.cmd` again; it picks up where it stopped. |
| Antivirus removes or blocks files | Restore them, allow the `Libre-Terminal` folder in the antivirus, and run `Install.cmd` again. |
| The browser did not open | Open `http://127.0.0.1:6950` yourself. If the page does not load, run `Start.cmd` again and read the last lines in its window. |
| Port already in use | Open Command Prompt inside `Libre-Terminal` and run `Start.cmd --ui-port 7950 --v5-port 7900` (saved for future launches). |
| Slow first start or blank cards | The first launch takes up to about a minute (90 seconds on a slow machine) while the data services start. If a background service stops or freezes, the terminal restarts it automatically, or you can click **Restart** next to **Refresh** in the top bar to restart stalled data services and clear cached errors from the browser; logs are in `local/logs/`. |
| A card asks for an API key | Add the free key with **`Setup-Keys.cmd`**, then stop and start the terminal. |
| Want the default layout back | Click **⋯** on the dashboard and choose **Reset to default layout**. |
| Uninstall | Installer: **Apps > Installed apps**. ZIP: run **`Stop.cmd`** (and `launcher.py shortcut --remove` if you added shortcuts), then delete the `Libre-Terminal` folder. |

<details>
<summary><strong>Advanced options, macOS / Linux, and developers</strong></summary>

### Startup and backend options

- **Skip the first-launch wait:** `Start.cmd --no-wait` opens the browser right away while data finishes loading in the background.
- **Skip or manage the update check manually:** `Start.cmd --no-update` (or set `TERMINAL_NO_UPDATE=1`) skips the startup GitHub check once. Run `.venv-v5\Scripts\python.exe scripts\launcher.py update` (add `--check`, `--yes`, or `--enable` after choosing "don't ask again") to check or update manually.
- **Legacy V4 backend (+480 MB):** Run `Install.cmd --with-v4` and `Start.cmd --with-v4` (add `--v4-port 7901` when setting custom ports). It adds 39 legacy cards (FMP, Intrinio, Finviz, EconDB, WSJ) to the same dashboards. An optional free [FMP key](https://site.financialmodelingprep.com/developer/docs) (250 calls/day) fills in the FMP cards.
- **Custom local folder:** Set `TERMINAL_LOCAL_DIR` before launching. Services bind to `127.0.0.1` only.
- **Let a trusted desktop app use the terminal's data:** Set `TERMINAL_EXTRA_ORIGINS` before launching to the app's origin, for example `setx TERMINAL_EXTRA_ORIGINS "tauri://localhost http://tauri.localhost"` for a Tauri app (then open a new window and start the terminal). Only exact origins are accepted (no `*`). Listed apps can read data and views but cannot change your saved layout or restart services. Leave it unset unless you trust the app.

### macOS / Linux (experimental, untested)

Windows 10/11 is the only officially tested platform. Shell scripts sharing the same launcher are included for macOS and Linux on a best-effort basis:

```sh
git clone https://github.com/samlazs/libre-terminal.git && cd libre-terminal
sh install.sh
sh start.sh          # opens http://127.0.0.1:6950 ; stop with: sh stop.sh
```

To update a git clone, stop the terminal, run `git pull`, and re-run `Install.cmd` (or `sh install.sh`). Your `local/` folder is not touched.

### Local data folder

Everything personal lives in `local/`, which git ignores. The terminal creates `local/README.txt` describing its contents whenever it is missing. Logs are in `local/logs/` (`ui.log`, `v5.log`, `v4.log`, and freeze dumps). A log that passes 5 MB is renamed to `.log.1` (the one before that to `.log.2`), also while the terminal keeps running, so logs never grow without bound.

### For contributors

Architecture, the source contract, the saved-state schema, runtime patches, and the test list are in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md). Run the offline checks from the project folder:

```text
# Windows
.venv-v5\Scripts\python.exe scripts\launcher.py test
.venv-v5\Scripts\python.exe scripts\launcher.py check

# macOS / Linux
.venv-v5/bin/python scripts/launcher.py test
.venv-v5/bin/python scripts/launcher.py check
```

`test` runs all offline test files in parallel (under a minute, including three headless browser suites when Edge or Chrome is installed; `--fast` skips them). `check` covers encoding, lint, hygiene, and source checks. `gate` runs the release gates G1–G5 against a running terminal and records the evidence.

</details>

## License and disclaimer

Licensed under the **GNU Affero General Public License v3.0 or later** ([LICENSE](LICENSE)); third-party notices are in [NOTICE](NOTICE). The OpenBB Platform and other Python packages are installed from PyPI under their own licenses and are not redistributed here.

Unofficial project, not affiliated with, endorsed by, or sponsored by OpenBB or any data provider; names identify compatible software and data sources only. Data comes from third parties under their own terms, which you are responsible for respecting, and may be delayed, incomplete, or wrong. Nothing here is investment, financial, legal, or tax advice. The software is provided "as is", without warranty of any kind.
