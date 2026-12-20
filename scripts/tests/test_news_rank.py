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

done("test_news_rank")
