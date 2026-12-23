# Libre Terminal

**English** &nbsp;·&nbsp; [简体中文](docs/README.zh-CN.md) &nbsp;·&nbsp; [日本語](docs/README.ja.md) &nbsp;·&nbsp; [한국어](docs/README.ko.md) &nbsp;·&nbsp; [Español](docs/README.es.md)

A free, open-source market research terminal with built-in AI chat, running locally on your computer and opening in your browser.

**New in 1.9:** earnings call transcripts without a key, a ratio grid by year and quarter, an ownership page that shows who is buying and selling, daily government yields for 15 countries, news by theme and by your own watchlist, and plain-language pages for Congress and federal contracts. See the [release notes](https://github.com/samlazs/libre-terminal/releases/latest).

28 dashboards cover stocks, options, government and corporate bonds, credit spreads, currencies, commodities, energy, shipping, the economy, company filings, and news. The data comes from public and official sources (among them the Federal Reserve, U.S. Treasury, ECB, BIS, IMF, OECD, SEC, FINRA, CFTC, EIA, FDIC, Yahoo Finance, Nasdaq, TMX, and Deribit), partly through the [OpenBB Platform](https://github.com/openbq-org/OpenBB). Most screens work right away, with no account, login, or API key.

**[Try the interactive demo](https://samlazs.github.io/libre-terminal/)** *(live UI on a frozen market snapshot)*

![Cross-asset Markets Summary in Libre Terminal](docs/markets-summary.jpg)

*Markets Summary: watchlist, market headlines, index and Treasury futures, U.S. sectors, normalized returns, currencies, and country ETFs on one screen.*

## Download (Windows 10 / 11, 64-bit)

**[Download Libre-Terminal-Setup.exe](https://github.com/samlazs/libre-terminal/releases/latest/download/Libre-Terminal-Setup.exe)** &nbsp;·&nbsp; [Latest release notes](https://github.com/samlazs/libre-terminal/releases/latest)

No Python, coding tools, or accounts needed: just an internet connection and about 1 GB of free space. Run the installer (no admin rights required) to install under your Windows user account and add **Libre Terminal** to your Start menu and Desktop. Setup takes 2 to 5 minutes; if Windows shows *"Windows protected your PC"*, click **More info**, then **Run anyway**.

Prefer a portable folder with no installer? Download **[Libre-Terminal-Windows.zip](https://github.com/samlazs/libre-terminal/releases/latest/download/Libre-Terminal-Windows.zip)** (not *Source code (zip)*), extract it to a short local path like `C:\Libre-Terminal`, and run `Install.cmd` then `Start.cmd`. Checksums for both files are in `SHA256SUMS.txt`.

Everything runs on your machine. It connects only to the data providers you view, GitHub (to check for updates), and any AI provider or chat relays you turn on yourself.

> Unofficial project, not affiliated with OpenBB or any data provider. Built for research only: market data can be delayed, incomplete, or revised, and nothing here is investment advice. See [License and disclaimer](#license-and-disclaimer).

<!-- ai-providers-start -->
## AI Chat and Agent Workspace

Click **AI Chat** in the top bar (or press `Ctrl+Shift+A`) to open a side panel beside your active screen, or switch from **Human Workspace** to **Agent Workspace** for full-screen research desks.

Ask about the cards on your screen, tag individual cards as context, or ask a cross-company question such as *"Compare NVDA and AMD LTM gross margin from their SEC filings, and summarize what each latest 10-Q says drove the change."*

- **Answers from the terminal's data:** SEC filings, financial statements, earnings calls, short volume, and the terminal's market views, rather than what a model remembers.
- **Numbers are checked:** Ratios, spreads, and growth rates run through a built-in calculator. Every number in a reply is compared with the data fetched for it, and a figure that cannot be traced is flagged in the text.
- **Compare two earnings calls:** Ask what changed; the answer quotes speaker, date, and source.
- **Research desks:** In **Agent Workspace**, run several desks at once, build charts and tables from fetched data, and click **Save as Dashboard** to keep one.

Nothing connects until you allow a provider in **Keys › AI Connection**:

| Mode | Supported | Where your questions go |
|---|---|---|
| **Local model** | Ollama, LM Studio | Stay on your PC (**Local-Only Private Mode** is on by default) |
| **AI tool on this PC** | Claude Code, Codex CLI, Gemini CLI, Antigravity CLI, OpenCode | To that tool's provider, with the sign-in you already have. The tool runs in an empty temporary folder |
| **Own cloud key** | OpenRouter, OpenAI, Anthropic, Gemini, Groq, DeepSeek, custom HTTPS | To the provider you choose, under its terms. The key is stored encrypted on your PC |

The terminal finds installed AI tools by itself and lists the models each one offers today. When a tool cannot be used, the page says why and gives the next step: sign in, install, or update.
<!-- ai-providers-end -->

## Jump straight to any screen

Press `/` or `Ctrl+G` and type a ticker, a company name, a dataset, or a short command:

```text
NVDA FA       Financial statements
NVDA FG       Chart of revenue, margins, and growth
AAPL ERN      Earnings against estimates, press release, and call transcript
AAPL VAL      Ratio grid and valuation history
AAPL OWN      Who owns it, and what insiders do
JPM BND       The company's bonds, their curve, and a bond pricer
SAP.DE RV     Comparison with its peers
AAPL CN       Company news beside its price
DE10Y         German 10-year yield (also US2Y, YIELD:JP10Y, ...)
WIRP          Interest rate path the swap market expects, six central banks
HMAP          Heatmap of the largest S&P 500 stocks
MSC           Scatter of returns against valuation and profitability
```

Useful on every screen:

- **Watchlists:** Keep several lists with returns from one day to one year, a 3-month trend, and the 52-week range. **My list** narrows a table or a news card to your list.
- **Compare chart:** Up to eight stocks, FRED series (`FRED:DGS10`), or government yields as price, percent change, ratio, spread, or drawdown, with moving averages and recession shading.
- **Peers you can edit:** Chosen automatically, compared in U.S. dollars, with the peer median and one-click removal of an outlier.
- **Choice of source:** Click `Source: ...` in a card's header to switch provider or open the original page.
- **Back:** One press returns to the page, place, and choices you came from.
- **Export and layout:** Tables to CSV, calendars to `.ics`, charts to PNG. Move, resize, add, or remove any card, build your own dashboards with `+`, and return with **⋯ › Reset to default layout**. Press `?` for all shortcuts.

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

| Area | Dashboards and what they show |
|---|---|
| **Overview** | **Markets Summary** (stocks, rates, currencies, commodities, and crypto on one screen, watchlists, heatmap, Market Scatter, financial stress), **Calendars & Events** (economic releases, earnings, dividends, splits, IPOs, new share and bond offerings) |
| **Stocks** | **Company** (see below), **Screeners & Movers** (screener, movers, sectors, themes, recent insider buys, holdings of well-known investors), **Canada (TMX)**, **Nordics (Nasdaq Nordic)** |
| **Indices & funds** | **Indices** (world indices, S&P 500 valuation since 1871, volatility and tail risk), **ETFs & Mutual Funds** (holdings, exposures, overlap of two funds), **Factors & Styles** (relative rotation, correlations, Fama-French exposures of any stock or fund) |
| **Rates & credit** | **Rates & Curves** (yields of 43 economies, daily official yields for 15, butterflies, carry and roll-down, TIPS breakevens, repo, expected policy path of six central banks), **Credit** (spreads by rating, CDS indices, loan marks of private credit funds, structured credit, U.S. corporate bond lookup with pricer and maturity wall), **Government Finance** (debt, Treasury cash and maturities, auctions, foreign holders, Fed balance sheet) |
| **Derivatives** | **Equity Options** (chains, volatility smile and surface, dealer gamma, strategy payoffs), **Futures & Positioning** (prices, curves, CFTC positions by type of trader) |
| **Currencies** | **Currencies** (spot board, currency strength, cross rates, rate differentials, forwards and carry, implied volatility, positioning) |
| **Commodities** | **Commodities** (prices, curves, positioning), **Energy** (oil, gas, power, uranium, weekly stocks and an oil scorecard, forecasts), **Agriculture & Food** (prices, world crop balances, food prices, USDA data) |
| **Crypto** | **Crypto** (prices, options and volatility, funding and basis on three exchanges, stablecoin supply, bitcoin and ether network figures) |
| **Economy** | **Economy by Country** (17 economies side by side, debt and deficits, credit and property cycles, geopolitical risk), **U.S. Economy** (growth, inflation, jobs, housing, business surveys, all 12 regional Feds), **Money & Banking** (credit quality, bank lookup against peers, balance-sheet stress), **Trade & Shipping** (chokepoints, disruptions, ports, tariffs, customs duties), **Data Explorers** (search FRED, BLS, IMF, OECD, ECB, and Fed data; data status) |
| **Government** | **U.S. Congress** (what moved, what is next, bills in plain words, votes, members, committees, laws), **Federal Spending** (new contracts and grants, recipients, and the listed company behind them) |
| **News & filings** | **News** (by theme, by company beside its price, by region), **SEC Filings & Enforcement** (full-text search, filing viewer, late-filing notices, deal and activist filings, SEC litigation, advisers) |

**Inside Company:**

- **Financials:** statements by year, quarter, or last twelve months, with the filing behind each column (U.S. filers), shown in USD, EUR, GBP, or JPY if you like, and revenue and profit by business, region, and product.
- **Growth & Ratios:** one row per ratio over years or quarters, forward multiples, valuation bands over 3, 5, or 10 years, and buybacks, dividends, and share count.
- **Estimates:** reported against expected, the press release, how the consensus moved, and the call transcript with search, speaker filter, and export.
- **Ownership & Insiders:** who owns the company, whether institutions add or leave, stakes of 5% or more, and insider trades by choice kept apart from planned and routine ones.
- **Also:** peers, daily short volume and short interest, fails to deliver, dividends, 8-K events, options, and filings.

## What to know about the data

- **Right, or blank with a note.** Every card names its source and the date of its data. An implausible or incomplete figure stays blank and the card says why. Substitutes, saved copies, and partial answers are marked.
- **Delayed prices, no trading.** Prices come from Yahoo Finance and are delayed. When Yahoo leaves out a session, its close is put back if it can be confirmed; otherwise the one-day change stays blank. There is no real-time stream, order entry, or price alert.
- **Mostly U.S. filings.** Prices, statements, estimates, ratios, peers, and news work worldwide. Segments, manager holdings (13F), insider trades, short data, corporate bonds, and bank data cover companies that report in the U.S. Cards that cannot serve a foreign company are hidden, and the page says so.
- **Transcripts.** The newest call comes from Yahoo Finance, for listings worldwide; older calls, for U.S. tickers only, from the DefeatBeta archive. Some calls have no text, and the card says which.
- **Holdings are old by nature.** Managers report within 45 days after a quarter ends. Defense contracts are published about 90 days late.
- **Government yields.** Daily official yields: U.S., euro area, Germany, France, Spain, U.K., Switzerland (10-year only), Norway, Sweden, Japan, China, Singapore, Australia, Canada, and Brazil. The other economies use monthly OECD rates, with a dated market quote for the 10-year beside them where one exists.
- **Credit.** CDS covers 5-year indices only, not single companies. Corporate bond prices are last trades reported to FINRA, not dealer quotes. Prices of individual Treasury securities are not included.
- **Total or price return.** Boards of stocks and ETFs show total return; boards that mix in indices, futures, currencies, or crypto show price return. The footer says which.
- **Estimates and forecasts.** Company estimates come from Yahoo Finance and calendars from Investing.com or Nasdaq, so the two can differ slightly. Consensus for economic data appears only on the economic calendar. PMI surveys are not included.
- **When a source is down.** The card uses a second source or a saved copy and says so. **Data Explorers › Data status** lists what is out of order.

## Optional free API keys

You can start without any. Cards that need a key say so and stand after the others. To add one, click **Keys** in the top bar (or run `Setup-Keys.cmd`):

| Provider | What the key adds | Sign-up |
|---|---|---|
| **EIA** | Most of the Energy dashboard: U.S. oil, product, and gas stocks with their 5-year range, LNG exports, power grid data, forecasts *(the weekly oil scorecard works without)* | [eia.gov/opendata/register.php](https://www.eia.gov/opendata/register.php) |
| **BLS** | Tables of consumer and producer prices, employment, job openings, and productivity | [data.bls.gov/registrationEngine](https://data.bls.gov/registrationEngine/) |
| **FRED** | Search across all FRED series, release tables, and state data *(the charts themselves work without)* | [fredaccount.stlouisfed.org/apikeys](https://fredaccount.stlouisfed.org/apikeys) |
| **Congress.gov** | Congresses before 2003 *(everything newer works without)* | [api.congress.gov/sign-up](https://api.congress.gov/sign-up/) |

Keys stay on your computer, are never logged or shown again, and are sent only to their own provider.

## Libre Chat (optional, experimental)

Click **Chat** in the top bar to open an optional Nostr-based chat drawer (docked or floating) for talking markets with other Libre Terminal users. It is off every time the terminal starts and makes zero network connections until you enable it.

It supports contacts-first encrypted DMs, message requests for strangers, QR contact cards, private invite-code rooms, `$TICKER` links, and attached dashboard cards. Room messages are permanent and readable by Libre Terminal users; relays see your IP while connected. **Do not use Libre Chat for business communications at regulated firms.** See [docs/LIBRE-CHAT.md](docs/LIBRE-CHAT.md) for details, backups, and privacy notes.

<details>
<summary><strong>Updating, portable ZIP instructions, and troubleshooting</strong></summary>

### Portable ZIP install & upgrades

1. Download `Libre-Terminal-Windows.zip` (not *Source code (zip)*), right-click it, choose **Extract All...**, and place the extracted `Libre-Terminal` folder in a short local path such as `C:\Libre-Terminal` (avoid OneDrive).
2. Double-click **`Install.cmd`** (2 to 5 minutes; click **More info › Run anyway** if SmartScreen prompts).
3. Double-click **`Start.cmd`**. The first launch takes about a minute and opens `http://127.0.0.1:6950`. Use the top-bar **Stop** button or **`Stop.cmd`** to shut down.

- **Updating:** Libre Terminal looks for a newer release when it starts and offers to update in place. Your `local` folder (watchlists, layouts, peer lists, keys, research desks, and chat data) is kept, and cards that moved take their settings with them. To migrate a ZIP install to `Libre-Terminal-Setup.exe`, select your old folder on the installer's *Import your data* page.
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
| Slow first start | The first launch takes up to about 90 seconds. Some cards also take longer the first time (Growth & Ratios up to 30 seconds, the listed companies behind federal contracts a few minutes) and are fast afterwards. |
| A card is empty or stuck | Read its note: often the source is down and the terminal asks again by itself. Otherwise press `↻` on the card, then **Restart** in the top bar (in the `⋯` menu on a narrow window). |
| An AI tool is not found or cannot be used | Open **Keys › AI Connection**, pick the tool, and follow the step shown. After installing or signing in, click **Check again**; if it is still missing, point to the program by hand. |
| A number looks wrong | [Open an issue](https://github.com/samlazs/libre-terminal/issues/new?labels=bug&title=Wrong+number%3A+) with the card, the symbol, and what you expected. |
| A card asks for an API key | Click **Keys** in the top bar (or run `Setup-Keys.cmd`), add the free key, and restart services if prompted. |
| Want the default layout back | Click **⋯** on the dashboard and choose **Reset to default layout**. |

</details>

<details>
<summary><strong>Advanced options, macOS / Linux, and contributors</strong></summary>

### Startup and backend options

- **Skip the first-launch wait:** `Start.cmd --no-wait` opens the browser while data services finish warming up.
- **Manage update checks:** `Start.cmd --no-update` (or `TERMINAL_NO_UPDATE=1`) skips the check once. Run `.venv-v5\Scripts\python.exe scripts\launcher.py update` (`--check`, `--yes`, or `--enable`) to manage updates manually.
- **Start menu / Desktop shortcuts (ZIP installs):** `.venv-v5\Scripts\python.exe scripts\launcher.py shortcut --desktop` (`shortcut --remove` deletes them).
- **Legacy V4 backend (+480 MB):** `Install.cmd --with-v4` and `Start.cmd --with-v4` add older cards from FMP, Intrinio, Finviz, EconDB, and WSJ; an optional free [FMP key](https://site.financialmodelingprep.com/developer/docs) fills in the FMP cards.
- **Custom data path and desktop apps:** Set `TERMINAL_LOCAL_DIR` to move `local/`. Set `TERMINAL_EXTRA_ORIGINS` to the exact address of a desktop app that may read the terminal's data (no `*`). The terminal answers only on `127.0.0.1`.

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
