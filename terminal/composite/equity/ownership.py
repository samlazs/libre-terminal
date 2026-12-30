"""/x/ownership: the four questions people bring to a company's owners, answered in a line each: who owns it, whether institutions add or leave, whether insiders buy or
sell, and whether a holder has filed a Schedule 13D. Nothing is counted here: each answer comes from the view that shows the detail (top_holders, insider_people,
schedule_13d), with that view's own date. A listing outside the U.S. has no such filings: Yahoo Finance's totals, and for Canada the insider reports on TMX (SEDI)."""

from __future__ import annotations

import datetime as dt
import re

import composite as C
from composite.core import names as N
from composite.equity import holdings_13f, insiders, sec_events

SMALL = 100_000                     # USD: net trades under it get no colour
PUBLIC_MARKET = "Acquisition or disposition in the public market"


def static_sources(name=None, params=None):
    return [holdings_13f.SRC_SETS, *insiders.static_sources(), C.src("SEC EDGAR", "Schedule 13D / 13G filings", "https://www.sec.gov/edgar/search/")]


def _money(v, ccy="$"):
    a = abs(v)
    text = f"{a / 1e9:,.2f} bn" if a >= 1e9 else f"{a / 1e6:,.1f} mn" if a >= 1e6 else f"{a / 1e3:,.0f} k" if a >= 1e3 else f"{a:,.0f}"
    return f"{'-' if v < 0 else '+' if v > 0 else ''}{ccy}{text}"


def _count(n):
    a = abs(n)
    return f"{a / 1e6:,.1f} mn" if a >= 1e6 else f"{a / 1e3:,.0f} k" if a >= 1e4 else f"{a:,.0f}"


def _day(iso):
    d = dt.date.fromisoformat(iso[:10])
    return f"{d:%b} {d.day}, {d.year}"


def _quarter(iso):
    d = dt.date.fromisoformat(iso[:10])
    return f"Q{(d.month - 1) // 3 + 1} {d.year}"


def _pct(v, digits=1):
    return f"{100 * v:,.{digits}f}%"


def _short(name, most=44):
    return name if len(name) <= most else name[:most].rsplit(" ", 1)[0].rstrip(" ,;") + "..."


def _firm(row):
    return _short(N.firm(row["holder"]))


def _plural(n, one):
    return f"{n:,} {one}{'' if n == 1 else 's'}"


def _tile(question, value, label, lines, as_of, tone="flat", card=None):
    return {"question": question, "value": value, "label": label, "lines": [x for x in lines if x], "as_of": as_of, "tone": tone, "card": card}


OWNS, MOVES, INSIDE, STAKES = "Institutional Ownership", "Quarterly 13F Flow", "Insider Activity", "Activist & 5%+ Stakes"


def _majors(sym):
    return C._first("yfinance/ownership/major", sym)


def _owns(d):
    rows = d["rows"]
    share = d["shares"] / d["outstanding"] if d["outstanding"] else None
    top = [f"{_firm(r)} {_pct(r['pct_out'])}" if r["pct_out"] is not None else _firm(r) for r in rows[:3] if r["shares"] > 0]
    return _tile(OWNS, _pct(share) if share is not None else f"{_count(d['shares'])} shares", "of the shares are reported by 13F managers" if share is not None else "reported by 13F managers",
                 ["Largest: " + "; ".join(top) if top else None,
                  "Over 100%: two managers can report the same shares, lent ones for instance" if share and share > 1 else None,
                  holdings_13f._count_changed(d) or None], f"{_day(d['period'])}, reported up to 45 days later", card="x_top_holders")


def _moves(d):
    n = {k: sum(r["status"] == k for r in d["rows"]) for k in ("Added", "Trimmed", "New", "Sold out")}
    chg = d["change"]
    up, down = holdings_13f._moved(d["rows"], True)[:1], holdings_13f._moved(d["rows"], False)[:1]
    word = None if chg is None else "Little changed" if abs(chg) < 0.005 else "Adding" if chg > 0 else "Cutting"
    gone = holdings_13f._gone_note(d, short=True)
    return _tile(MOVES, word or "No earlier quarter", f"{100 * chg:+.1f}% in shares held, {_quarter(d['period'])}" if chg is not None else "to compare with",
                 [f"{n['Added']:,} managers added, {n['Trimmed']:,} trimmed; {n['New']:,} new, {n['Sold out']:,} sold out",
                  f"Bought most: {_firm(up[0])}, +{_count(up[0]['change'])} shares" if up else None, f"Sold most: {_firm(down[0])}, -{_count(down[0]['change'])} shares" if down else None, gone or None],
                 f"{_day(d['prev'])} to {_day(d['period'])}", "flat" if chg is None or abs(chg) < 0.005 else "up" if chg > 0 else "down", "x_holder_moves")


def _verb(net):
    return "Net buying" if net > 0 else "Net selling" if net < 0 else "No discretionary trades"


def _inside(d):
    waiting = f"{d['unread']} filing{'s' if d['unread'] > 1 else ''} not read yet: these figures can change" if d.get("unread") else None
    if not d["filed"]:
        return _tile(INSIDE, "No filing", f"since {_day(d['start'])}", ["No Form 3, 4 or 5 about this company in twelve months"], _day(d["today"]), "na", "x_insider_people")
    q, y = insiders.totals(d, insiders.QUARTER_DAYS), insiders.totals(d, insiders.DAYS)
    last = next((r for r in d["rows"] if insiders.by_choice(r)), None) or next((r for r in d["rows"] if insiders.is_trade(r)), None)
    done = None
    if last:
        part = f", {_pct(abs(last['pct_holding']))} of the shares held" if last["pct_holding"] is not None and last["shares"] < 0 else ""
        done = (f"Latest{' by choice' if insiders.by_choice(last) and y['planned'] else ''}: {N.person(last['insider'], True)} {'bought' if last['shares'] > 0 else 'sold'} {abs(last['shares']):,.0f}" + (f" at ${last['price']:,.2f}" if last["price"] else "")
                + f" on {_day(last['trade_date'] or last['filing_date'])}{part}" + (" (10b5-1 plan)" if insiders.planned(last) else " (from the company)" if last["kind"].endswith(insiders.FROM_COMPANY) else ""))
    big = y["holders_net"]
    small = abs(q["net"]) < SMALL                            # a colour would say more than the amount
    return _tile(INSIDE, _verb(q["net"]) if q["trades"] else "No discretionary trades", (f"{_money(q['net'])} discretionary (3M)" if q["trades"] else "in 3 months"),
                 [f"12 months: {_money(y['net'])} discretionary ({_plural(y['buyers'], 'buyer')}, {_plural(y['sellers'], 'seller')})" if y["trades"] else "12 months: no discretionary trades",
                  "Under 10b5-1 plans in 12 months: " + " and ".join(f"{_money(y[k])[1:]} {what}" for k, what in (("planned", "sold"), ("planned_bought", "bought")) if y[k])
                  if y["planned"] or y["planned_bought"] else "No trade under a 10b5-1 plan in 12 months",
                  f"Bought from the company in 12 months (placement or offering): {_money(y['from_company'])[1:]}" if y["from_company"] else None,
                  f"Of the 12 months, {_money(big)} by 10% holders" if big else None, done, waiting], f"filings to {_day(d['filed'])}",
                 "flat" if small else "up" if q["net"] > 0 else "down", "x_insider_people")


def _since_then(row, ins, outstanding):
    """(name, share of the company) by a newer insider filing of a holder whose last 13D went under 5%, when that shows 5% or more again."""
    keys = {sec_events._holder_key(n) for n in [re.sub(r" \(\+\d+ joint filers?\)$", "", row["filer"])]}
    for cik, o in (ins or {}).get("owners", {}).items():
        held = ins["held"].get(cik)
        if held and any(sec_events.same_holder(sec_events._holder_key(o["name"]), k) for k in keys) and held["as_of"] > (row["filing_date"] or "") and outstanding:
            pct = (held["direct"] + held["indirect"]) / outstanding
            if pct >= 0.05:
                return N.person(o["name"], True), pct, held["as_of"]
    return None


def _stakes(got, ins=None, outstanding=None):
    waiting = f"{got['unread']} filing{'s' if got['unread'] > 1 else ''} not read yet: a holder may be missing" if got.get("unread") else None
    if not got["results"]:
        return _tile(STAKES, "None found", "no Schedule 13D or 13G in the last three years", [], None, "flat", "x_schedule_13d")
    rows = [r for r in got["results"] if (r["pct_class"] or 0) >= 5]
    act, passive = ([r for r in rows if r["kind"].startswith(k)] for k in ("13D", "13G"))
    unread = [r for r in got["results"] if r["pct_class"] is None and r.get("note") != sec_events.SMALL_STAKE]
    blind = [r for r in unread if r["kind"].startswith("13G")]
    year = (C._today() - dt.timedelta(days=insiders.DAYS)).isoformat()
    left = [r for r in got["results"] if r["kind"].startswith("13D") and r["pct_class"] is not None and r["pct_class"] < 5 and (r["filing_date"] or "") >= year]
    back = [x for x in (_since_then(r, ins, outstanding) for r in left) if x]
    left = [r for r in left if not _since_then(r, ins, outstanding)]
    say = lambda r: f"{N.person(r['filer'])} {r['pct_class']:.1f}%{(' of ' if r['class'].startswith('CUSIP') else ' of Class ') + r['class'] if r.get('class') else ''} ({(r['filing_date'] or '')[:7]})"  # noqa: E731
    return _tile(STAKES, f"{_plural(len(act), 'holder')} on 13D" if act else "No 13D stake", "which allows it to seek influence" if len(act) == 1 else "which allows them to seek influence" if act else "of 5% or more reported",
                 ["13D: " + "; ".join(say(r) for r in act[:3]) + (f" and {len(act) - 3} more" if len(act) > 3 else "") if act else None,
                  "Passive (13G): " + "; ".join(say(r) for r in passive[:3]) + (f" and {len(passive) - 3} more" if len(passive) > 3 else "") if passive else None if blind else "No passive holder of 5% reported",
                  "On 13D until it fell under 5%: " + "; ".join(say(r) for r in left[:2]) if left else None,
                  "By a newer insider filing: " + "; ".join(f"{n} about {_pct(p)} ({day[:7]})" for n, p, day in back[:2]) if back else None,
                  f"{_plural(len(unread), 'holder')} without a readable percent: see the table" if unread else None, waiting], f"newest filing {_day(got['as_of'])}" if got.get("as_of") else None,
                 "warn" if act else "flat", "x_schedule_13d")


def _failed(question, e, card):
    return _tile(question, "Not read yet" if C.kind_of(e) in ("timeout", "rate_limited") else "Not available", "", [str(e)], None, "na", card)


def _us(sym):
    jobs = {"held": lambda: holdings_13f.sides(sym), "in": lambda: insiders.load(sym), "stakes": lambda: sec_events.schedule_13d(sym)}
    got, sources = {}, []

    def one(k):
        try:
            return k, jobs[k]()
        except C.CompositeError as e:
            if C.kind_of(e) not in ("not_covered", "input"):
                C.partial_from(e, {"held": "Form 13F holders", "in": "insider filings", "stakes": "Schedule 13D / 13G filings"}[k])
            return k, e
    with C.cf.ThreadPoolExecutor(max_workers=3) as ex:
        got = dict(ex.map(one, jobs))
    held, ins, stakes = (got[k] for k in ("held", "in", "stakes"))
    bad = lambda x: isinstance(x, Exception)  # noqa: E731
    tiles = [_failed(OWNS, held, "x_top_holders") if bad(held) else _owns(held), _failed(MOVES, held, "x_holder_moves") if bad(held) else _moves(held),
             _failed(INSIDE, ins, "x_insider_people") if bad(ins) else _inside(ins), _failed(STAKES, stakes, "x_schedule_13d") if bad(stakes) else
             _stakes(stakes, None if bad(ins) else ins, None if bad(held) else held["outstanding_now"] or held["outstanding"])]
    if not bad(held):
        sources.append(holdings_13f.SRC_SETS)
    if not bad(ins):
        sources.append(ins["source"])
    if not bad(stakes):
        sources += stakes["sources"]
    dates = [x for x in (None if bad(held) else held["period"], None if bad(ins) else ins["filed"], None if bad(stakes) else stakes.get("as_of")) if x]
    return tiles, sources or static_sources(), max(dates, default=None)


def _canada(sym):
    """(tile, source) of the insider reports on TMX: public-market trades of the last twelve months."""
    rows = C.api(C.V5, "tmx/equity/ownership/insider_transactions", symbol=sym.rsplit(".", 1)[0]) or []
    today = dt.date.fromisoformat(C._today().isoformat())
    start = (today - dt.timedelta(days=insiders.DAYS)).isoformat()
    since = (today - dt.timedelta(days=insiders.QUARTER_DAYS)).isoformat()
    # TMX uses its own id 1 for SEDI code 10. A named transaction must agree.
    priced = []
    for r in rows:
        if str(r.get("transaction_type_code")) not in ("1", "10") or (r.get("transaction_type") or PUBLIC_MARKET) != PUBLIC_MARKET:
            continue
        if not start <= str(r.get("transaction_date") or "")[:10] <= today.isoformat():
            continue
        qty, mv, price = (C.num(r.get(k)) for k in ("securities_transacted", "market_value", "price"))
        if not qty or (r.get("currency") or "CAD") != "CAD" or (not mv and (price or 0) <= 0):
            C.note_blank(f"{sym}: trade excluded, missing signed quantity or Canadian dollar value")
            continue
        flow = abs(mv) * (1 if qty > 0 else -1) if mv else qty * price
        priced.append(dict(r, flow=flow))
    rows = priced

    def val(rs):
        return sum(r["flow"] for r in rs)

    late = [r for r in rows if str(r["transaction_date"]) >= since]
    q, y = val(late), val(rows)
    buyers, sellers = (len({r["owner_name"] for r in rows if r.get("owner_name") and (C.num(r.get("securities_transacted")) or 0) * s > 0}) for s in (1, -1))
    newest = max((str(r["transaction_date"])[:10] for r in rows), default=None)
    return (_tile(INSIDE, _verb(q) if late else "No market trade", f"{_money(q, 'C$')} in the public market in 3 months" if late else "in the public market in 3 months",
                  [f"12 months: {_money(y, 'C$')} ({_plural(buyers, 'buyer')}, {_plural(sellers, 'seller')})" if rows else "None in 12 months either",
                   "Canadian reports do not say which sales follow a trading plan"], f"trades to {_day(newest)}" if newest else None,
                  "up" if q > 0 else "down" if q < 0 else "flat"), C.src("TMX", "insider transactions reported to SEDI", "https://money.tmx.com/"))


def _yahoo_trades(sym):
    """(tile, source) of the insider transactions Yahoo Finance lists for a company outside the U.S. and Canada: counted, not valued (it names no currency)."""
    today = dt.date.fromisoformat(C._today().isoformat())
    since = (today - dt.timedelta(days=insiders.DAYS)).isoformat()
    try:
        rows = C.api(C.V5, "equity/ownership/insider_trading", symbol=sym, provider="yfinance") or []
    except C.CompositeError as e:
        if C.kind_of(e) not in ("not_covered", "empty"):
            C.partial_from(e, "insider transactions (Yahoo Finance)")
        rows = []
    done = [(str(r["transaction_date"])[:10], m[1].lower() in ("sold", "sale"), r) for r in rows if str(r.get("transaction_date") or "") >= since
            and (m := re.match(r"(sold|sale|bought|purchased?)\b", str(r.get("description") or ""), re.I))]
    if not done:
        return _tile(INSIDE, "No free source", "for this company", ["Yahoo Finance lists no purchase or sale by its insiders in twelve months"], None, "na"), None
    done.sort(key=lambda x: x[0], reverse=True)
    sold = sum(s for _, s, _ in done)
    day, was_sale, r = done[0]
    n = C.num(r.get("securities_transacted"))
    return (_tile(INSIDE, f"{_plural(sold, 'sale')}, {_plural(len(done) - sold, 'purchase')}", "in 12 months",
                  [f"Latest: {N.person(r.get('owner_name'), True)} {'sold' if was_sale else 'bought'}" + (f" {n:,.0f} shares" if n else "") + f" on {_day(day)}", "The source does not say which were planned, or part of a share plan"],
                  f"trades to {_day(day)}, Yahoo Finance"), C.src("Yahoo Finance", "insider transactions", f"https://finance.yahoo.com/quote/{sym}/insider-transactions/"))


def _elsewhere(sym):
    major, tiles, sources = _majors(sym), [], []
    inst, ins, n = (C.num(major.get(k)) for k in ("institutions_percent_held", "insiders_percent_held", "institutions_count"))
    if inst is not None or ins is not None:
        tiles.append(_tile(OWNS, _pct(inst) if inst is not None else "-", "of the shares held by institutions",
                           [f"Insiders and related holders: {_pct(ins, 2)}" if ins is not None else None, f"{n:,.0f} institutions" if n else None], "Yahoo Finance, which gives no date"))
        sources.append(C.src("Yahoo Finance", "major holders", f"https://finance.yahoo.com/quote/{sym}/holders/"))
    if sym.endswith((".TO", ".V", ".CN", ".NE")):
        try:
            tile, src = _canada(sym)
            tiles.append(tile)
            sources.append(src)
        except C.CompositeError as e:
            C.partial_from(e, "insider transactions (TMX)")
    if not tiles:
        raise C.CompositeError(f"No free source gives the owners of {sym}.", kind="not_covered")
    if len(tiles) == 1 and sources[0]["name"] == "Yahoo Finance" and not sym.endswith((".TO", ".V", ".CN", ".NE")):
        tile, src = _yahoo_trades(sym)
        tiles.append(tile)
        sources += [src] if src else []
    tiles.append(_tile("13F Flows & 5%+ Stakes", "No free source", "outside the U.S.", ["Form 13F and Schedule 13D cover companies listed in the U.S."], None, "na"))
    return tiles, sources


def ownership(symbol="AAPL", **_):
    """Who owns the company, what institutions and insiders did lately, and whether a holder may seek influence: a line each, with its date."""
    sym = (C._syms(symbol, 1) or [""])[0]
    if not sym:
        raise C.CompositeError("Enter a ticker.", kind="input", status=400)

    def run():
        try:
            C.us_only(sym, "SEC EDGAR")
        except C.CompositeError:
            tiles, sources = _elsewhere(sym)
            return tiles, sources, None
        return _us(sym)
    tiles, sources, day = C.cache(("ownership", sym), 15 * 60, run)
    rows = [{"question": t["question"], "answer": " ".join(x for x in (t["value"], t["label"]) if x), "detail": ". ".join(t["lines"]), "as_of": t["as_of"]} for t in tiles]
    text = "\n\n".join(f"**{r['question']}** {r['answer']}. {r['detail']}" + (f" ({r['as_of']})" if r["as_of"] else "") for r in rows)
    return {"results": rows, "tiles": tiles, "content": text, "sources": sources, **({"as_of": day} if day else {"as_of_na": "Each answer names its own date."}),
            "convention": "By choice: trades that no 10b5-1 plan or tax on an award explains. " + holdings_13f.OVERLAP}
