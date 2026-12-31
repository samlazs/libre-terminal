"""Company > Overview: what happened last at a company and what comes next, one line each with its day (/x/company_latest).

Every line is read from the source its own card uses (the report from Yahoo's estimates, the filing from SEC EDGAR or TMX, the
rating change from Yahoo), so a figure here is the figure there. A source that does not cover the company leaves no line, and the
foot of the card says which."""

from __future__ import annotations

import datetime as dt

import composite as C

from . import earnings as E

RATING_DAYS = 120          # an older change of rating is no news
SEC = C.src("SEC EDGAR", "Forms 8-K and 6-K", "https://www.sec.gov/edgar/search/")
TMX = C.src("TMX", "company releases", "https://money.tmx.com/")
YAHOO = C.src("Yahoo Finance", "earnings dates, EPS consensus and results, rating changes", C.YAHOO_URL)


def static_sources(name=None, p=None):
    return [YAHOO, SEC]


def _day(v):
    try:
        return dt.date.fromisoformat(str(v or "")[:10]).isoformat()
    except ValueError:
        return None  # lt-allow: a text that is no date, so there is no day to show


def _amount(v, ccy):
    return f"{v:,.2f} {ccy}" if ccy else f"{v:,.2f}"


def _reports(sym, today):
    """The report that is due and the one that is out: one Yahoo answer and the daily closes. The figures follow the EPS surprise history of
    the Estimates tab (earnings.py: same rows, same surprise, same two-day move) without its filings and options, which take ten times as long."""
    raw = E._major_estimates(C._est_raw(sym))
    cal, ccy, out = raw["cal"] or {}, E._named_ccy(raw["eps"]) or "", []
    done = sorted(({"date": _day(r.get("date")), "est": E._history_estimate(r), "actual": C._f(r.get("eps_actual"))} for r in raw["hist"]
                   if C._f(r.get("eps_actual")) is not None and (_day(r.get("date")) or "9") <= today), key=lambda r: r["date"], reverse=True)[:1]
    first, last = C._date_span(cal.get("earnings_date"))
    if first and (last or first) >= today and not (done and done[0]["date"] >= first):
        est = C.num(cal.get("earnings_average"))
        said = (f"Expected by {last}, date not confirmed" if last else "Earnings report") + (f" · EPS consensus {_amount(est, ccy)}" if est is not None else "")
        out.append({"what": "Next report", "date": first, "said": said, "_tab": "estimates"})
    elif first and not last and (not done or done[0]["date"] < first) and (dt.date.fromisoformat(today) - dt.date.fromisoformat(first)).days <= 7:
        out.append({"what": "Last report", "date": first, "said": "Reported, the figures are not in yet", "_tab": "estimates"})
        done = []
    for r in done:
        text = f"EPS {_amount(r['actual'], ccy)}" + (f", {r['est']:,.2f} expected" if r["est"] is not None else "")
        surprise = C._eps_surprise(r["actual"], r["est"], f"the {r['date']} report")
        closes = [(str(d)[:10], c) for d, c in C.history([sym], dt.date.fromisoformat(r["date"]) - dt.timedelta(days=20)).get(sym) or []]
        move = C._two_day(closes, r["date"])
        text += f" ({surprise * 100:+.1f}%)" if surprise is not None else ""
        out.append({"what": "Last report", "date": r["date"], "said": text + (f" · share {move * 100:+.1f}% in 2 days" if move is not None else ""), "_tab": "estimates"})
    ex = _day(cal.get("ex_dividend_date"))
    if ex:
        out.append({"what": "Ex-dividend", "date": ex, "said": "Next ex-dividend date" if ex >= today else "Last ex-dividend date", "_tab": "dividends-events"})
    return out


def _filed(sym):
    """The newest current report at the SEC, or the newest release on TMX for a company listed in Canada."""
    import news
    if sym.endswith((".TO", ".V", ".CN", ".NE")):
        import news_companies
        own = sym.rsplit(".", 1)[0]          # the wire also carries market reports that only mention the company
        rows, what = [r for r in news._tmx_releases(sym) if any(s.split(".")[0] == own for s in news_companies.named(r.get("title") or ""))], "Release"
    elif "." in sym or sym.startswith("^"):
        return None
    else:
        rows, what = news._sec_8k(sym), "Filed"
    rows = [r for r in rows if r.get("date") and r.get("title")]
    if not rows:
        return []
    r = max(rows, key=lambda x: x["date"])
    return [{"what": what, "date": r["date"].date().isoformat(), "said": r["title"].removeprefix(f"{sym} · "), "url": r.get("url") or None,
             "_tab": "filings-sec-data" if what == "Filed" else None}]


def _rated(sym, today):
    rows = C.api(C.V5, "equity/estimates/price_target", symbol=sym, provider="yfinance") or []
    rows = [r for r in rows if _day(r.get("published_date"))]
    if not rows:
        return None
    r = max(rows, key=lambda x: str(x["published_date"]))
    if _day(r["published_date"]) < (dt.date.fromisoformat(today) - dt.timedelta(days=RATING_DAYS)).isoformat():
        return None
    new, old, was, now = C.num(r.get("price_target")), C.num(r.get("price_target_previous")), r.get("rating_previous"), r.get("rating_current")
    ccy = str(C._first("equity/estimates/consensus", sym, provider="yfinance").get("currency") or "")
    bits = [f"{was} to {now}" if was and now and was != now else str(now or "")]
    if new:
        bits.append(f"target {_amount(new, ccy)}" + (f" from {old:,.2f}" if old and old != new else ""))
    return [{"what": "Analysts", "date": _day(r["published_date"]), "said": f"{r.get('analyst_firm')}: " + ", ".join(b for b in bits if b), "_tab": "estimates"}]


def company_latest(symbol="AAPL", **_):
    sym = (C._syms(symbol, 1) or [""])[0]
    if not sym:
        raise C.CompositeError("Enter a ticker.", kind="input")
    today = C._today().isoformat()
    jobs = {"reports": lambda: _reports(sym, today), "filings": lambda: _filed(sym), "ratings": lambda: _rated(sym, today)}
    named = {"reports": "Yahoo Finance earnings dates", "filings": "company filings", "ratings": "Yahoo Finance rating changes"}

    def run():
        failed = []

        def one(k):
            try:
                return k, jobs[k]()
            except C.CompositeError as e:
                if C.kind_of(e) not in ("not_covered", "empty", "input"):
                    failed.append(named[k])
                return k, None
        with C.cf.ThreadPoolExecutor(max_workers=3) as ex:
            got = dict(ex.map(one, jobs))
        return C.Partial(got, failed) if failed else got
    got = C.cached(("company_latest", sym), 600, run)
    rows = [r for k in jobs for r in got[k] or []]
    if not rows:
        raise C.CompositeError(f"No free source dates a report, a filing or a rating change of {sym}.", kind="not_covered")
    order = ("Next report", "Last report", "Filed", "Release", "Analysts", "Ex-dividend")
    rows.sort(key=lambda r: order.index(r["what"]))
    none = [w for k, w in (("filings", "filings"), ("ratings", "rating changes")) if got[k] is None]
    sources = [YAHOO] + ([TMX if sym.endswith((".TO", ".V", ".CN", ".NE")) else SEC] if got["filings"] else [])
    said = (["EPS on Yahoo Finance's headline basis, GAAP or adjusted"] if any("EPS" in r["said"] for r in rows) else []) \
        + ([f"No free source lists {' or '.join(none)} for this listing"] if none and "." in sym else [])
    return {"results": rows, "sources": sources, "as_of_na": "Each line names its own day.", **({"convention": ". ".join(said)} if said else {})}
