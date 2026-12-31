"""Fixed-clock event, freshness and corroboration corpus for both news views."""

import datetime as dt

from _common import check, done

import news

NOW = dt.datetime(2026, 11, 19, 12, tzinfo=dt.timezone.utc)
EQUITY = news.Subject("eq:ACME", "Acme", terms=["Acme"], drivers=[("oil", ["Brent"], False)])
MARKET = news.market_subject()


def story(title, age=0, pub="Wire", tier=2, **extra):
    return dict(title=title, date=NOW - dt.timedelta(hours=age), publisher=pub, tier=tier, **extra)


def rank(items, mode="top", subject=EQUITY):
    return news.rank(subject, items, mode=mode, hours=72, now=NOW, limit=10)


release = "Acme reports Q3 earnings beat estimates"
preview = "Acme Q3 earnings preview: what to expect"
comment = "Opinion: Acme Q3 earnings explained"
rows = rank([story(preview), story(comment), story(release)])
check([r["title"] for r in rows] == [release, preview, comment], "preview and commentary cannot swallow or outrank results")
check([r["stage"] for r in rows] == ["reported", "preview", "commentary"], "stage metadata")
check([r["score"] for r in rows] == [7.16, 5.54, 5.22], "100%, 25%, 10% materiality")
for event, title in (("Earnings", release), ("M&A", "Acme acquires rival"), ("Policy", "Fed raises rates"),
                     ("Macro", "US CPI rises"), ("Filing", "Acme files Form 8-K"), ("Rating", "Fitch downgrades Acme"),
                     ("Legal", "Acme settles lawsuit"), ("Supply", "Acme reports supply disruption"),
                     ("Guidance", "Acme raises revenue guidance")):
    row = rank([story(title)], subject=MARKET if event in ("Macro", "Policy") else EQUITY)[0]
    check(row["event_type"] == event and row["tag"] == "", f"{event} independent of legacy tag")

for title in ("Acme shares settle lower as yields rise", "A $40 Million Reason to Buy Acme Stock Today", "JPMorgan sees AI bond sales by Acme hitting $450bn",
              "Acme settles 2% lower", "Acme settles little changed", "Acme settles near $70 a barrel", "Acme settles up 1%", "Acme shuts down AI model"):
    check(rank([story(title)])[0]["event_type"] == "", f"no event badge: {title}")
check(rank([story("Acme breach leaks customer emails")])[0]["event_type"] == "Disruption", "a breach is no supply story")
for title, event in (("Acme to buy Hess in $53 billion all-stock deal", "M&A"), ("Acme shares jump on plan to buy U.S. Steel", "M&A"), ("Acme nurses strike over safety", "Disruption"),
                     ("Acme shuts its Texas refinery", "Disruption"), ("Acme settles for $250 million", "Legal"), ("Acme settles opioid case for up to $250 million", "Legal"),
                     ("Citi upgrades Acme to buy", "Rating"), ("Citi raises Acme to buy from neutral", "Rating"), ("Acme raised to buy at Citi", "Rating"), ("Acme raises stock offer to buy Hershey", "M&A"), ("Acme raises funds to buy, build data centers", "M&A")):
    check(rank([story(title)])[0]["event_type"] == event, f"{event}: {title}")
check(rank([story("Acme settles SEC charges")])[0]["event_type"] == "Legal", "a settlement is")
for title, event in (("Gold forecast to average $4,500 by late 2027", ""), ("Bitcoin developers clash over quantum upgrade", ""), ("Fitch downgrades France", "Rating")):
    check(news.news_rank.shown_event(*news.news_rank.classify(title, news.materiality(title)[1], "", False)[:1], title, False) == event, f"not about a company: {title}")
check(rank([story("Acme warns delivery law could cost jobs")])[0]["event_type"] == "", "a generic warning is not earnings")
check(rank([story("Analysts expect Acme to beat earnings estimates")])[0]["stage"] == "preview", "analyst expectations")
for age in (6.01, 40):
    check(len(rank([story(release, age), story(release)])) == 2, f"distinct reports {age} hours apart")
chain = rank([story(release, h, str(h)) for h in (0, 3, 6, 9)])
check(len(chain) == 2 and sorted(r["sources_n"] for r in chain) == [1, 3], "six hours inclusive from first, no rolling extension")
for other in (release.replace("Q3", "Q4"), release.replace("earnings", "guidance")):
    check(len(rank([story(release), story(other)])) == 2, "different reporting period or event")
check(len(rank([story(release.replace("Q3 ", ""), 2), story(release, 1), story(release.replace("Q3", "Q4"))])) == 2,
      "a missing anchor period cannot bridge incompatible periods")
check(len(rank([story(f"{name} shares surge after quarterly results beat estimates") for name in ("Acme", "Beta")],
               subject=MARKET)) == 2, "similar market headlines about different issuers")

old = story(release, 5, "Blog", 3)
wire = story(release, 0, "Reuters")
fresh = story("Acme unveils new factory", 2)
rows = rank([wire, old, fresh], "monitor")
check(rows[0]["title"] == fresh["title"] and rows[1]["source"] == "Reuters +1" and rows[1]["excerpt"] == "Also: Blog",
      "syndication can improve attribution but cannot bump monitor freshness")
check(rows[1]["first_seen"] == rows[1]["updated_at"] == "2026-11-19T07:00:00Z" and rows[1]["published_at"] == "2026-11-19T12:00:00Z",
      "first observation, representative publication and update clocks")
update = story("UPDATE 1 - " + release + " by 20 percent", 1)
rows = rank([dict(old, tier=2), fresh, dict(update, tier=3)], "monitor")
check(len(rows) == 2 and rows[0]["title"] == fresh["title"] and rows[1]["title"] == release
      and rows[1]["updated_at"] == "2026-11-19T07:00:00Z", "lower-tier UPDATE cannot refresh the wire lead")
check(rank([dict(old, tier=2), dict(update, tier=3), dict(wire, tier=1)])[0]["tier"] == 1,
      "rejected UPDATE cannot block a better source as stale")
rows = rank([story(release, 5), dict(update, publisher="Blog", tier=3), story(update["title"], 0, "Reuters")], "monitor")
check(len(rows) == 1 and rows[0]["title"] == update["title"] and rows[0]["tier"] == 2
      and rows[0]["updated_at"] == "2026-11-19T12:00:00Z", "rejected UPDATE cannot consume the later wire revision")
rows = rank([old, fresh, update, story(update["title"], 0, "Relay")], "monitor")
check(len(rows) == 2 and rows[0]["stage"] == "update" and rows[0]["updated_at"] == "2026-11-19T11:00:00Z",
      "a substantive update advances the cluster exactly once")
check(rank([old, story("UPDATE - " + release)])[0]["updated_at"] == "2026-11-19T07:00:00Z", "a prefix alone is not new evidence")

check(rank([old, update, story(release, 0, "Premium", 1)], "monitor")[0]["title"] == update["title"],
      "a better-tier reprint of the original cannot replace a substantive update")
copies = [story(release, pub=p) for p in ("A", "B", "C", "D", "a")]
check(rank(copies)[0]["sources_n"] == 4 and rank(copies)[0]["score"] == rank(copies[:3])[0]["score"],
      "unique publisher count, score capped at three")
url = "https://example.org/item"
check(rank([dict(old, url=url), dict(wire, url=url)])[0]["sources_n"] == 1, "same URL gives no corroboration")
check(len(rank([dict(old, url=url), dict(fresh, url=url)])) == 1, "same URL before fuzzy matching")
landing = story(release, 40, url=url + "?utm_source=wire")
check(len(rank([landing, dict(fresh, url=url)])) == 2, "a reused landing page keeps unrelated headlines days apart")
check(len(rank([landing, story(release + " by 20 percent", url=url)])) == 1, "matching titles still identify a late copy")
check(len(rank([landing, story("Acme opens new factory", 20, url=url), story(release, url=url)])) == 2,
      "an intervening landing page headline does not hide an older match")
rows = rank([landing, dict(fresh, url=url), story(release, 0, "Primary", 1, url=url)])
check(len(rows) == 2 and {r["title"]: r["source"] for r in rows} == {release: "Primary", fresh["title"]: "Wire"},
      "late copy upgrades its matching title before a newer unrelated same-link story within six hours")
check(len(rank([landing, story(release.replace("Q3", "Q4"), url=url)])) == 2,
      "similar headlines for different quarters on a reused link stay separate beyond six hours")
check(len(rank([landing, dict(fresh, url=url, accession_number="0000000123-26-000456")])) == 2,
      "a later filing cannot lend its accession to unrelated landing page headlines")
linked_filing = story("Acme files 8-K", 5, url=url, accession_number="0000000123-26-000456")
rows = rank([dict(landing, accession_number="0000000123-26-000455"), linked_filing,
             story(release, 20, "Primary", 1, url=url)])
check(len(rows) == 2 and any(r["source"] == "Primary" and r["first_seen"] == "2026-11-17T20:00:00Z" for r in rows),
      "a reused URL retains the earlier accession for a matching copy without an accession")
check(len(rank([story(release, 10, url=url), linked_filing, dict(fresh, date=NOW, url=url)])) == 2,
      "a linked filing cannot extend the six-hour window for stories without an accession")
check(len(rank([story(release, 6, url=url), dict(fresh, date=NOW, url=url)])) == 1,
      "same-link title edits still merge at the inclusive six-hour boundary")
filing = story("Acme files 8-K", 40, url="https://www.sec.gov/Archives/edgar/data/123/000000012326000456/a.htm")
check(len(rank([filing, dict(fresh, accession_number="0000000123-26-000456")])) == 1, "SEC accession normalizes across feeds")

check(len(rank([dict(old, url="https://example.org/000000012326000456"), filing])) == 2,
      "an unrelated numeric article ID is not an SEC accession")

driver = story("Brent surges after supply disruption", 1, "Official", 1)
direct = story("Acme: Brent surges after supply disruption", 0, "Blog", 3)
row = rank([driver, direct])[0]
check(row["tier"] == 3 and row["tag"] == "" and row["source"] == "Blog +1", "direct representative keeps own tier")
officials = [story("Acme " + t, tier=1) for t in ("earnings", "guidance", "lawsuit", "merger", "upgrade", "production cut",
                                                   "buyback", "CEO resigns")]
drivers = [story(t) for t in ("Brent surges", "Brent supply disruption", "Brent inventories jump", "Brent plunges")]
ties = [story("Acme opens Seattle office"), story("Acme launches London service")]
for mode in ("monitor", "top"):
    check(not rank([story(release, tier=4)], mode), f"{mode} excludes tier four")
    rows = rank(drivers + officials, mode)
    check(len(rows) == 10 and sum(r["tag"] == "Official" for r in rows) == 8, f"{mode} preserves direct tagged rows")
    check(rank(ties, mode) == rank(ties[::-1], mode) and rank(copies, mode) == rank(copies[::-1], mode), f"{mode} deterministic ties")

tracked = "HTTPS://EXAMPLE.org/item/?z=2&utm_source=a&fbclid=b&gclid=c&ref=d&oc=e&guccounter=1&guce_referrer_sig=a&cmpid=f&mod=g&sref=h&a=1#top"
rows = rank([dict(old, url=tracked), dict(wire, url=url + "?a=1&z=2")])
check(len(rows) == 1 and rows[0]["source"] == "Reuters" and rows[0]["first_seen"] == rows[0]["updated_at"] == "2026-11-19T07:00:00Z",
      "canonical identity keeps the best publisher and original clock without corroboration")
check(len(rank([dict(old, url=tracked), dict(fresh, url=url + "?z=3&a=1")])) == 2, "retain identifying query parameters")
rows = rank([filing, dict(fresh, publisher="SEC", tier=1, accession_number="0000000123-26-000456")])
check(len(rows) == 1 and rows[0]["source"] == "SEC" and rows[0]["first_seen"] == "2026-11-17T20:00:00Z", "accession upgrades attribution")
check(rank([dict(driver, url=url), dict(direct, url=url)])[0]["source"] == "Blog", "identity prefers direct hit over tier")
rows = rank([story("Acme updates revenue guidance", 2, "Primary", 1), story("Acme updates annual revenue guidance", 0, "Relay", 3)])
check(len(rows) == 1 and rows[0]["stage"] == "reported" and rows[0]["source"] == "Primary +1"
      and rows[0]["updated_at"] == "2026-11-19T10:00:00Z", "ordinary updates verb is not a wire update")
for prefix in ("UPDATE 2 - ", "CORRECTED-", "REFILE-", "RPT-"):
    check(rank([story(prefix + release)])[0]["stage"] == "update", prefix + "wire marker")
check(len(rank([story("Fed raises interest rates"), story("UPDATE 2\u2014Fed raises interest rates again")], subject=MARKET)) == 1,
      "wire markers preserve the market subject across em dashes")
rows = rank([story(preview, 2, url=url), story(release, url=url)])
check(len(rows) == 1 and rows[0]["title"] == release and rows[0]["updated_at"] == "2026-11-19T12:00:00Z", "same URL advances from preview to results")
for short, long in (("Fed", "Federal Reserve"), ("ECB", "European Central Bank"), ("BoE", "Bank of England"),
                    ("BoJ", "Bank of Japan"), ("BoC", "Bank of Canada")):
    rows = rank([story(name + " raises interest rates by 25 basis points", pub=name) for name in (short, long)], subject=MARKET)
    check(len(rows) == 1 and rows[0]["sources_n"] == 2, short + " policy synonyms")

# Official statistical / central-bank releases are never corporate Earnings (Destatis, BoJ/BIS, ONS)
for feed_id, pub, title in (
    ("destatis", "Destatis", "Preise für Wohnimmobilien im 3. Quartal 2026: -0,3 % zum Vorjahresquartal"),
    ("destatis", "Destatis", "Öffentliche Schulden im 3. Quartal 2026 um 1,9 % höher als im Vorquartal"),
    ("boj", "Bank of Japan", "Results of BIS International Locational Banking Statistics in Japan"),
    ("ons", "ONS", "Business investment in the UK: July to September 2026 revised results"),
):
    rows = news.rank(MARKET, [story(title, pub=pub, tier=1, feed=feed_id)], mode="monitor", hours=72, now=NOW, limit=10, require_market=False)
    check(len(rows) == 1 and rows[0]["event_type"] == "", f"official stats never Earnings: {title}")
check(rank([story("Acme meldet starke Quartalszahlen und höheren Gewinn")])[0]["event_type"] == "Earnings",
      "German corporate Quartalszahlen stays Earnings")

# Near-identical wire pickups collapse cleanly even with different lead words, inflections, or one missing event tag
nvda_dups = [
    story("Megaspeed, linked to Nvidia in chip smuggling probe, to face criminal charges in Singapore", 2, "CBS News"),
    story("Former Nvidia Partner Megaspeed Faces Criminal Charges in Singapore", 1, "Wall Street Journal"),
]
check(len(rank(nvda_dups, subject=MARKET)) == 1 and rank(nvda_dups, subject=MARKET)[0]["sources_n"] == 2,
      "near-identical wire headlines with different lead words cluster cleanly")
ueda_dups = [
    story("Ueda Sees AI as Key Factor for Timing, Pace of Rate Hikes", 1, "Bloomberg"),
    story("BOJ Gov. Ueda says AI is now a key factor in how fast the BOJ raises rates", 0, "investingLive"),
]
check(len(rank(ueda_dups, subject=MARKET)) == 1 and rank(ueda_dups, subject=MARKET)[0]["sources_n"] == 2,
      "BoJ Ueda wire variations cluster cleanly")
trump_dups = [
    story("Trump Says He Will Sign Chip Export Control Legislation", 1, "Bloomberg"),
    story("Trump says he will sign sweeping chip export controls. US stocks move lower", 0, "investingLive"),
]
check(len(rank(trump_dups, subject=MARKET)) == 1, "wire variations with inflections and extra clause cluster cleanly")
check(len(rank([story("Apple shares jump 5% after quarterly results", 0, "A"),
                story("Nvidia shares jump 5% after quarterly results", 0, "B")], subject=MARKET)) == 2,
      "different named companies never cluster")

# ---- a company's news: what is no news about it never stands above what is, and a line that says nothing is left out
def company(sym, name, titles, pub="Site", tier=3, **profile):
    subj = news.equity_subject(sym, prof={"name": name, **profile})
    return news.rank(subj, [story(t, age, pub, tier) for t, age in titles], hours=168, now=NOW, limit=20)


NOTHING = [("AAPL", "Apple Inc.", t) for t in ("Apple Inc. (AAPL)", "AAPL Puts: $1,350 Profit in 20 mins", "$2,650 USD Profit | AAPL 0DTE Put", "AAPL Feb 2027 210.000 call (AAPL270205C00210000) stock historical prices and data",
                                               "Options Whale Alert: $309K Bearish Short Call Opened on $AAPL")] + \
    [("PBR", "Petróleo Brasileiro S.A. - Petrobras", t) for t in ("PBR Buffalo tickets on sale at KeyBank Center", "Enter To Win Tickets to PBR Unleash The Beast in Tampa!", "TKO Sets Multi-Year Arizona Takeover With UFC, WWE, PBR and Zuffa Boxing Events",
                                                                   "ByteDance Seed3D 3.0 adds 4K geometry, 8K PBR", "$Petroleo Brasileiro SA Petrobras (PBR.US)$")] + \
    [("JPM", "JPMorgan Chase & Co.", t) for t in ("Guarantor: JPMorgan Chase & Co.", "Gross loans to total deposits of JPMorgan Chase & Co. (TAH) – EURONEXT:2JPMC", "JPMorgan Chase Bank, N.A. Capped Point to Point CD ACQROXX (ACQROXX) Performance History",
                                                   "Law firm reminds JPMorgan Chase investors of the lead plaintiff deadline")] + \
    [("SAP.DE", "SAP SE", t) for t in ("BE9QPF | Call Turbo-Optionsschein Open End auf SAP von Vontobel | DE000BE9QPF6", "FB2Q1N | Best Unlimited Turbo-Optionsschein auf SAP von Société Générale | DE000FB2Q1N2")] + \
    [("NESN.SW", "Nestlé S.A.", "Nestle India slides Wednesday, outperforms competitors"), ("AAPL", "Apple Inc.", "Apple Inc. stock falls Friday, still outperforms market")] + \
    [("AZN.L", "AstraZeneca PLC", "TRX to AZN: Convert TRON to AZN"), ("VALE", "Vale S.A.", "Port Vale 1-0 Bristol Rovers: League Two match report")]
for sym, name, title in NOTHING:
    check(not company(sym, name, [(title, 1)]), f"{sym}: nothing said of the company: {title}")

BESIDE = [("AAPL", "Apple Inc.", "Apple reports record revenue and earnings", ["Apple Stock (AAPL): A Premium Business Worth a Premium Price", "Apple Stock (AAPL): Forecasting the rally after an Elliott Wave flat correction",
                                                                      "Apple Inc. $AAPL Stock Holdings Boosted by 49 Wealth Management LLC", "Is Apple stock still worth its price after these earnings?"]),
          ("JPM", "JPMorgan Chase & Co.", "JPMorgan Chase settles mortgage lawsuit", ["JPMorgan raises Nvidia price target to $300", "Ex-JPMorgan banker sues over dismissal", "Acme Upgraded to Buy by JPMorgan"]),
          ("RY.TO", "Royal Bank of Canada", "Royal Bank of Canada to buy a wealth manager", ["Royal Bank of Canada stock rises 2% on Tuesday"]),
          ("SAP.DE", "SAP SE", "SAP übernimmt Pigment für drei Milliarden Euro", ["SAP-Aktie: Dritter Tag in Folge Gewinne", "SAP SE Aktie News: SAP SE am Nachmittag mit Kursplus"]),
          ("BMW.DE", "Bayerische Motoren Werke Aktiengesellschaft", "BMW ruft 213.600 Autos zurück: Rückruf wegen Brandgefahr", ["Weeze: BMW der 3er-Reihe gestohlen", "BMW in Amberg zerkratzt: 1000 Euro Schaden"]),
          ("KO", "The Coca-Cola Company", "Coca-Cola cuts 500 jobs in Atlanta", ["Coca-Cola India profit drops 14.7 per cent as demand slows"]),
          ("7203.T", "Toyota Motor Corporation", "Toyota recalls 122,000 trucks", ["Toyota Motor (TM) executive Imura received 57 shares"])]
for sym, name, real, others in BESIDE:
    rows = company(sym, name, [(real, 90), *((t, 0) for t in others)])
    check(rows and rows[0]["title"] == real and not rows[0]["beside"] and all(r["beside"] for r in rows[1:]), f"{sym}: four-day-old news stands above fresh talk: {[r['title'] for r in rows]}")
check([r["beside"] for r in company("SHEL.L", "Shell plc", [("Shell plc to sell its Nigerian unit", 1)], sector="Energy")] == [False], "a sale by the company is news")

done("test_news_rank")
