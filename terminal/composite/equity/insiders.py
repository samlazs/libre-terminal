"""/x/insider_people, /x/insider_trades, /x/insider_flow, /x/insider_names: what a U.S. company's insiders did with its shares over twelve months, from Forms 3, 4
and 5 on SEC EDGAR (the company's submissions list, then each filing's ownershipDocument XML, read once and kept).

What counts as a decision. A Form 4 line has a transaction code. Purchases (P) and sales (S) in the market or in a private deal are trades; the rest is routine:
exercises and vesting (M, X, C, O), shares withheld for taxes (F), gifts (G), grants (A), shares returned to the company (D). A trade is
  planned     when the filing's 10b5-1 box is ticked or the line's footnote names a Rule 10b5-1 plan: it was set months before;
  for taxes   when the footnote says the shares were sold to cover taxes on an award;
  by choice   otherwise. Net value = bought - sold by choice; planned sales are totalled apart and never netted.
Value = shares x price, summed over the lots. Shares and prices are restated for splits since. The same trade reported by several filers (a fund and the person who
runs it file apart) counts once. A 4/A replaces the lines of that owner, day and code it repeats. Options bought or sold as such (derivative table) are not counted.

Shares held = the latest direct holding + the indirect holdings (trusts, family) of the latest filing that lists any, all share classes, without unvested units
reported as derivatives.
"""

from __future__ import annotations

import bisect
import datetime as dt
import re

import composite as C
import valuation
from composite.equity import holdings_13f, sec_events

VIEW_TTL = 15 * 60
DAYS = 365
QUARTER_DAYS = 91
READ_MAX = 500                      # filings read per company, newest first
CHUNK = 40
CHUNK_S = 14                        # seconds kept free to begin another chunk of filings
PARSER = 1                          # in the name of the saved filings: a new number reads them again
TRADES_SHOWN = 400
CODES = {"P": "Purchase", "S": "Sale", "M": "Exercise or vesting", "X": "Exercise or vesting", "O": "Exercise or vesting", "C": "Conversion", "F": "Withheld for taxes",
         "G": "Gift", "A": "Grant", "D": "Returned to the company", "U": "Tendered in an offer", "W": "Inheritance", "J": "Other", "I": "Employee plan", "L": "Small purchase"}
PLANNED, FOR_TAXES = " (10b5-1 plan)", " to pay taxes"
SHOWS = {"trades": "Buys and sells", "choice": "By choice", "planned": "10b5-1 plans", "routine": "Exercises, taxes, gifts, grants", "all": "All"}
_PLAN = re.compile(r"10b5-?\s?1", re.I)
_NO_PLAN = re.compile(r"\b(not|without|outside|other than)\b[^.]{0,60}10b5-?\s?1", re.I)
_TAX = re.compile(r"sell[- ]to[- ]cover|(cover|satisfy|pay|fund|meet|with respect to)[^.]{0,80}\btax|tax(es)?[- ](withholding|liabilit|obligation)|withholding tax", re.I)


def _bad(msg):
    return C.CompositeError(msg, kind="input", status=400)


def _src(sym, cik):
    return C.src("SEC EDGAR", f"{sym} insider filings (Forms 3, 4 and 5)", f"https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={cik}&type=4&dateb=&owner=only&count=40")


def static_sources(name=None, params=None):
    return [C.src("SEC EDGAR", "insider filings (Forms 3, 4 and 5)", "https://www.sec.gov/edgar/search/")]


# ---------------------------------------------------------------- one filing
def parse(text):
    """One Form 3, 4 or 5: {"form", "issuer", "owners", "plan", "lines", "derivatives"}; a page that is none is an error, so that it is asked for again.
    lines: the non-derivative table in its own order, transactions (code) and holdings (no code)."""
    root = sec_events._xml(text)
    if root is None or root.tag != "ownershipDocument":
        raise C.CompositeError("SEC EDGAR returned an unreadable insider filing.", kind="upstream")
    t, num = sec_events._t, lambda el, path: C.num(sec_events._t(el, path))
    notes = {f.get("id"): " ".join((f.text or "").split()) for f in root.iter("footnote")}
    lines = []
    for el in root.findall("./nonDerivativeTable/*"):
        if el.tag not in ("nonDerivativeTransaction", "nonDerivativeHolding"):
            continue
        note = " ".join(dict.fromkeys(notes.get(f.get("id"), "") for f in el.iter("footnoteId"))).strip()
        lines.append({"security": t(el, "securityTitle/value"), "date": sec_events._iso(t(el, "transactionDate/value")), "code": t(el, "transactionCoding/transactionCode").upper(),
                      "shares": num(el, "transactionAmounts/transactionShares/value"), "price": num(el, "transactionAmounts/transactionPricePerShare/value"),
                      "out": t(el, "transactionAmounts/transactionAcquiredDisposedCode/value").upper() == "D",
                      "post": num(el, "postTransactionAmounts/sharesOwnedFollowingTransaction/value"),
                      "own": t(el, "ownershipNature/directOrIndirectOwnership/value").upper() or "D", "nature": t(el, "ownershipNature/natureOfOwnership/value"),
                      "plan": bool(_PLAN.search(note)) and not _NO_PLAN.search(note), "tax": bool(_TAX.search(note)), "note": note[:400]})
    owners = [{"cik": t(o, "reportingOwnerId/rptOwnerCik").zfill(10), "name": t(o, "reportingOwnerId/rptOwnerName"),
               "role": sec_events.role_of(o.find("reportingOwnerRelationship")),
               "inside": any(sec_events._flag(o.find("reportingOwnerRelationship"), k) for k in ("isOfficer", "isDirector"))} for o in root.findall("./reportingOwner")]
    return {"form": t(root, "documentType"), "issuer": t(root, "issuer/issuerCik").zfill(10), "owners": owners, "plan": sec_events._flag(root, "aff10b5One"), "lines": lines,
            "derivatives": sum(t(x, "transactionCoding/transactionCode").upper() in ("P", "S") for x in root.findall("./derivativeTable/derivativeTransaction"))}


def _listed(sub, start):
    """[(accession, filed, form, document)] of the insider filings since start, newest first."""
    r = ((sub or {}).get("filings") or {}).get("recent") or {}
    out = [(a, d, f, p.rsplit("/", 1)[-1]) for f, a, d, p in zip(r.get("form") or [], r.get("accessionNumber") or [], r.get("filingDate") or [], r.get("primaryDocument") or [])
           if re.fullmatch(r"[345](/A)?", str(f)) and d >= start and str(p).endswith(".xml")]
    return sorted(out, key=lambda x: (x[1], x[0]), reverse=True)


# ---------------------------------------------------------------- all filings of a company
def _is_common(title):
    return not re.search(r"(?i)\b(unit|preferred|warrant|note|option|right)s?\b", title or "")


def _through(nature):
    """Through whom shares are held, without a pointer to a footnote that is not shown here."""
    return re.sub(r"(?i)[\s(\[,;.:-]*\b(please\s+)?(see|refer to)\b.*\b(foot)?(note|explanation|remark)s?\b.*$|^\W*(foot)?notes?\b.*$", "", nature or "").strip() or "Indirect"


def _kind(line, planned):
    base = CODES.get(line["code"], "Other")
    if line["code"] in ("P", "S"):
        return base + (PLANNED if planned else FOR_TAXES if line["code"] == "S" and line["tax"] else "")
    return base


def _factors(events):
    """day -> new shares per share of that day."""
    events = [(d, r) for d, r in events if holdings_13f._is_split(r)]

    def at(day):
        f = 1.0
        for d, r in events:
            if d > (day or "9999"):
                f *= r
        return f
    return at


def _amended(docs):
    """The filings, oldest first, without the lines a later 4/A of the same owner states again (same day, code and class of holding)."""
    docs, key = sorted(docs, key=lambda d: (d["filed"], d["acc"])), lambda x: (x["date"], x["code"], x["own"], sec_events._class(x["security"]))
    for i, d in enumerate(docs):
        if d["form"].endswith("/A"):
            again, who = {key(x) for x in d["lines"] if x["code"]}, {o["cik"] for o in d["owners"]}
            for old in docs[:i]:
                if who & {o["cik"] for o in old["owners"]}:
                    old["lines"] = [x for x in old["lines"] if not x["code"] or key(x) not in again]
    return docs


def trades_of(docs, factor=lambda day: 1.0, closes=None, other_class=lambda title: False):
    """(rows newest first, [trades whose price is far from the market's], trades reported twice). Lots of one filing with the same day, kind and holding are one row."""
    rows, odd, seen, twice = [], [], {}, []
    days = [d for d, _ in closes or []]
    for doc in docs:
        own = ", ".join(o["name"] for o in doc["owners"][:1]) + (f" (+{len(doc['owners']) - 1})" if len(doc["owners"]) > 1 else "")
        who, named = doc["owners"][0] if doc["owners"] else {"cik": "", "role": "", "inside": False}, any(x["plan"] for x in doc["lines"] if x["code"] in ("P", "S"))
        by = {}
        for x in doc["lines"]:
            if not x["code"] or not x["shares"] or x["shares"] <= 0:
                continue
            twin = (x["date"], x["code"], x["shares"], x["price"], x["post"], sec_events._class(x["security"]))
            if x["code"] in ("P", "S") and x["post"] is not None:
                first = seen.setdefault(twin, (doc["acc"], who))
                if first[0] != doc["acc"]:                   # a fund and the person who runs it report the same trade, with the same holding after it
                    if first[1]["cik"] != who["cik"]:
                        twice.append((first[1]["cik"], who["cik"]))
                    continue
            planned = x["plan"] if named else doc["plan"]
            by.setdefault((x["date"], _kind(x, planned), x["out"], x["own"], x["nature"], x["security"]), []).append(x)
        for (day, kind, out, held_as, nature, security), lots in by.items():
            f = factor(day)
            shares, priced = sum(x["shares"] for x in lots) * f, all(x["price"] for x in lots)
            value = sum(x["shares"] * x["price"] for x in lots) if priced else None
            price = value / shares if value is not None else None
            trade = lots[0]["code"] in ("P", "S")
            row = {"trade_date": day, "filing_date": doc["filed"], "insider": own, "role": who["role"] or None, "kind": kind, "shares": -shares if out else shares, "price": price,
                   "value_usd": (-value if out else value) if value is not None and trade else None, "held_after": lots[-1]["post"] * f if lots[-1]["post"] is not None else None,
                   "held_as": "Direct" if held_as == "D" else _through(nature), "security": security or None, "note": next((x["note"] for x in lots if x["note"]), None),
                   "document_url": sec_events.filing_url(doc["cik"], doc["acc"]), "owner_cik": who["cik"], "inside": who["inside"]}
            after = row["held_after"]
            before = after - row["shares"] if after is not None else None
            row["pct_holding"] = row["shares"] / before if before and before > 0 and abs(row["shares"]) <= 1e6 * before and (not out or row["shares"] >= -before) else None
            if trade and price and closes and not other_class(security):
                i = bisect.bisect_right(days, day or "") - 1
                if i >= 0 and closes[i][1] > 0 and not 0.5 <= price / closes[i][1] <= 2:
                    row["value_usd"] = None                  # a price in another unit, or a total written as a price
                    odd.append(row)
            rows.append(row)
    for r in rows:
        r["also"] = sorted({b for a, b in twice if a == r["owner_cik"]}) if is_trade(r) else []
    rows.sort(key=lambda r: (r["trade_date"] or r["filing_date"], r["filing_date"], abs(r["value_usd"] or 0)), reverse=True)
    return rows, odd, twice


def holdings_of(docs, factor=lambda day: 1.0):
    """{owner CIK: {"direct", "indirect", "as_of"}} in shares of today."""
    out = {}
    for doc in docs:                                         # oldest first: a later filing has the last word
        direct, indirect = {}, {}
        for x in doc["lines"]:
            if x["post"] is None or not _is_common(x["security"]):
                continue
            n = x["post"] * factor(x["date"] or doc["filed"])
            if x["own"] == "D":
                direct[sec_events._class(x["security"])] = n
            else:
                indirect[(sec_events._class(x["security"]), re.sub(r"\W+", "", x["nature"]).lower())] = n
        for o in doc["owners"][:1]:
            got = out.setdefault(o["cik"], {"direct": {}, "indirect": 0.0, "as_of": None})
            got["direct"].update(direct)
            if indirect:
                got["indirect"] = sum(indirect.values())
            if direct or indirect:
                got["as_of"] = doc["filed"]
    return {k: dict(v, direct=sum(v["direct"].values())) for k, v in out.items()}


def _load(sym):
    cik = sec_events.cik_for(sym)
    if not cik:
        raise C.CompositeError(f"{sym} is not in SEC EDGAR's company ticker list.", kind="not_covered")
    today = dt.datetime.now(dt.timezone.utc).date()
    start = (today - dt.timedelta(days=DAYS)).isoformat()
    sub = C.cached_disk(f"sec_submissions_{cik}", 6 * 3600, lambda: sec_events._get(sec_events.SUBMISSIONS.format(cik=cik), parse="json"))
    listed = _listed(sub, start)
    found, docs = listed[:READ_MAX], {}
    for i in range(0, len(found), CHUNK):
        left = C.time_left(None)
        if i and left is not None and left < CHUNK_S:
            C.note_partial([f"{len(found) - i} older insider filings (each read once: refresh to go on)"])
            break
        docs.update(sec_events._documents(f"sec_form4_{PARSER}_{cik}", f"Insider filings for {sym}", found[i:i + CHUNK], lambda f: f[0],
                                          lambda f: parse(sec_events._get(f"{sec_events.ARCHIVES}/data/{int(cik)}/{f[0].replace('-', '')}/{f[3]}"))))
    read = [dict(docs[a], acc=a, filed=d, cik=cik) for a, d, _, _ in found if a in docs and docs[a]["issuer"] == cik]       # else the company is itself the insider of another one
    events = []
    try:
        events = valuation._splits(sym, ttl=86400)
    except C.CompositeError as e:
        C.partial_from(e, "stock splits (Yahoo Finance): share counts are as reported")
    closes = []
    try:
        closes = (C.history([sym], today - dt.timedelta(days=DAYS + 40)) or {}).get(sym) or []
    except C.CompositeError as e:
        C.partial_from(e, "prices (Yahoo Finance): trade prices are not checked against the market")
    mine = re.search(r"[.-]([A-Z])$", sym.upper())
    factor, read = _factors(events), _amended(read)
    rows, odd, twice = trades_of(read, factor, closes, lambda title: bool(mine and sec_events._class(title) and sec_events._class(title) != mine[1]))
    rows = [r for r in rows if (r["trade_date"] or r["filing_date"]) >= start]
    notes = []
    if len(listed) > READ_MAX:
        notes.append(f"The {READ_MAX} newest of {len(listed)} filings of the last twelve months are read, back to {found[-1][1]}.")
    if odd:
        notes.append("No value for trades whose stated price is under half or over twice the market's that day: " + ", ".join(f"{r['insider']} on {r['trade_date']} ({r['price']:,.2f} USD)" for r in odd[:3])
                     + (f" and {len(odd) - 3} more." if len(odd) > 3 else "."))
    names = {o["cik"]: o["name"] for d in read for o in d["owners"]}
    for first in dict.fromkeys(a for a, _ in twice):
        others = sorted({names.get(b, b) for a, b in twice if a == first})
        notes.append(f"{names.get(first, first)} and {', '.join(others[:3])}{' and others' if len(others) > 3 else ''} report the same trades: counted once, under the first name.")
    options = sum(d["derivatives"] for d in read)
    if options:
        notes.append(f"{options} purchase(s) or sale(s) of options and other derivatives are not counted.")
    blank = sum(r["value_usd"] is None and r["kind"].startswith(("Purchase", "Sale")) for r in rows) - len(odd)
    if blank > 0:
        notes.append(f"{blank} trade(s) without a price are left out of the values.")
    return {"rows": rows, "held": holdings_of(read, factor), "docs": len(read), "owners": {o["cik"]: dict(o, filed=d["filed"]) for d in read for o in d["owners"][:1]}, "closes": closes, "notes": notes,
            "today": today.isoformat(), "start": start, "cik": cik, "filed": read[-1]["filed"] if read else None, "source": _src(sym, cik)}


def _sym(symbol):
    sym = (C._syms(symbol, 1) or [""])[0]
    if not sym:
        raise _bad("Enter a ticker (U.S. SEC filer).")
    C.us_only(sym, "SEC EDGAR insider filings")
    return sym


def load(sym):
    return C.cache(("insider_filings", sym), VIEW_TTL, lambda: _load(sym))


# ---------------------------------------------------------------- sums
def by_choice(row):
    return row["kind"] in ("Purchase", "Sale")


def planned(row):
    return row["kind"].endswith(PLANNED)


def is_trade(row):
    return row["kind"].startswith(("Purchase", "Sale"))


def totals(d, days):
    """Value of the trades of the last days: {"bought", "sold", "net", "planned", "planned_bought", "taxes", "buyers", "sellers", "holders_net"}; by choice unless named otherwise."""
    since = (dt.date.fromisoformat(d["today"]) - dt.timedelta(days=days)).isoformat()
    rows = [r for r in d["rows"] if (r["trade_date"] or r["filing_date"]) >= since and is_trade(r)]
    own = [r for r in rows if by_choice(r)]
    add = lambda rs: sum(r["value_usd"] or 0 for r in rs)  # noqa: E731
    return {"since": since, "bought": add(r for r in own if r["shares"] > 0), "sold": -add(r for r in own if r["shares"] < 0), "net": add(own),
            "planned": -add(r for r in rows if planned(r) and r["shares"] < 0), "planned_bought": add(r for r in rows if planned(r) and r["shares"] > 0),
            "taxes": -add(r for r in rows if r["kind"].endswith(FOR_TAXES)),
            "buyers": len({r["owner_cik"] for r in own if r["shares"] > 0}), "sellers": len({r["owner_cik"] for r in own if r["shares"] < 0}),
            "holders_net": add(r for r in own if not r["inside"]), "trades": len(own)}


BASIS = ("Purchases and sales: Form 4 codes P and S, in the market or in a private deal. By choice = not under a Rule 10b5-1 plan (the filing's box or its footnote) and not "
         "to pay taxes on an award. Value = shares x price. Filed within two business days of the trade; shares and prices restated for splits since")


def _answer(d, rows, sym, **more):
    if not d["filed"]:
        return {"results": [], "sources": [d["source"]], "currency": "USD", "as_of_na": f"No insider filing (Form 3, 4 or 5) about {sym} on SEC EDGAR since {d['start']}."}
    return {"results": rows, "sources": [d["source"], C.src("Yahoo Finance", "stock splits and daily closes", f"https://finance.yahoo.com/quote/{sym}")], "currency": "USD",
            "as_of": d["filed"], **({"notes": list(d["notes"])} if d["notes"] else {}), "convention": BASIS, **more}


def insider_people(symbol="AAPL", **_):
    """One row per insider who filed in the last twelve months: net value traded by choice over 3 and 12 months, planned sales, what it did to the holding, the last trade."""
    sym = _sym(symbol)
    d = load(sym)
    q = totals(d, QUARTER_DAYS)["since"]
    rows = []
    for cik, o in d["owners"].items():
        mine = [r for r in d["rows"] if r["owner_cik"] == cik or cik in r["also"]]
        trades = [r for r in mine if is_trade(r)]
        own = [r for r in trades if by_choice(r)]
        held = d["held"].get(cik) or {}
        now = held["direct"] + held["indirect"] if held.get("as_of") else None
        moved = sum(r["shares"] for r in trades if _is_common(r["security"]))
        before = now - moved if now is not None else None
        last = trades[0] if trades else mine[0] if mine else None
        value = lambda rs: sum(r["value_usd"] or 0 for r in rs) if any(r["value_usd"] is not None for r in rs) else None  # noqa: E731
        rows.append({"insider": o["name"], "role": o["role"] or None, "net_3m": value([r for r in own if (r["trade_date"] or r["filing_date"]) >= q]), "net_12m": value(own),
                     "planned_12m": value([r for r in trades if planned(r)]), "holding_chg": moved / before if trades and before and before > 0 else None,
                     "last_date": last["trade_date"] or last["filing_date"] if last else o["filed"], "last_kind": last["kind"] if last else "No share transaction",
                     "last_shares": last["shares"] if last else None, "last_price": last["price"] if last else None, "held": now, "held_direct": held.get("direct") if held.get("as_of") else None,
                     "owner_cik": cik, "owner_url": f"https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={cik}&type=4&dateb=&owner=include&count=40", "_t": bool(trades)})
    rows.sort(key=lambda r: (r.pop("_t"), r["last_date"] or ""), reverse=True)
    return _answer(d, rows, sym)


def insider_trades(symbol="AAPL", show="trades", insider="", **_):
    """The insiders' transactions of the last twelve months, newest first: trades by choice, planned ones, routine ones, or all; of everyone or of one person."""
    show = str(show or "trades").strip().lower()
    if show not in SHOWS:
        raise _bad(f"Choose what to show: {', '.join(SHOWS)}.")
    who = str(insider or "").strip()
    if who and not re.fullmatch(r"\d{1,10}", who):
        raise _bad("Choose an insider from the list (an SEC number).")
    sym = _sym(symbol)
    d = load(sym)
    pick = {"trades": is_trade, "choice": by_choice, "planned": planned, "routine": lambda r: not is_trade(r), "all": lambda r: True}[show]
    name = (d["owners"].get(who.zfill(10)) or {}).get("name") if who else None
    if who and not name:
        who = ""                                             # picked on another company: everyone, as the picker then shows
    rows = [{k: v for k, v in r.items() if k not in ("inside", "also")} for r in d["rows"] if pick(r) and (not who or r["owner_cik"] == who.zfill(10) or who.zfill(10) in r["also"])]
    out = _answer(d, rows[:TRADES_SHOWN], sym)
    notes = out.setdefault("notes", [])
    if not rows and d["filed"]:
        notes.insert(0, f"{name or 'Nobody'} reported nothing of this kind since {d['start']}.")
    if len(rows) > TRADES_SHOWN:
        notes.append(f"The {TRADES_SHOWN} newest of {len(rows)} rows.")
    if not notes:
        out.pop("notes")
    return out


def insider_names(symbol="AAPL", **_):
    """Choices of the Insider picker: everyone, then each person or fund that filed in the last twelve months."""
    d = load(_sym(symbol))
    rows = [{"label": "Everyone", "value": ""}] + [{"label": o["name"] + (f" ({o['role']})" if o["role"] else ""), "value": cik} for cik, o in sorted(d["owners"].items(), key=lambda x: x[1]["name"])]
    return {"results": rows, "sources": [d["source"]], **({"as_of": d["filed"]} if d["filed"] else {"as_of_na": "No insider filing in twelve months."})}


def insider_flow(symbol="AAPL", **_):
    """Insiders' purchases and sales by month over twelve months: by choice, and apart from them the sales under 10b5-1 plans, with the share price."""
    sym = _sym(symbol)
    d = load(sym)
    if not d["filed"]:
        raise C.CompositeError(f"No insider filing (Form 3, 4 or 5) about {sym} on SEC EDGAR since {d['start']}.", kind="not_covered")
    today = dt.date.fromisoformat(d["today"])
    months = [f"{y:04d}-{m:02d}" for y, m in (divmod(today.year * 12 + today.month - 1 - i, 12) for i in range(12, -1, -1)) for m in [m + 1]]
    sums = {m: {"month": m, "bought": 0.0, "sold": 0.0, "planned": 0.0} for m in months}
    for r in d["rows"]:
        s = sums.get((r["trade_date"] or r["filing_date"])[:7])
        if s and r["value_usd"] and is_trade(r):
            if by_choice(r):
                s["bought" if r["shares"] > 0 else "sold"] += abs(r["value_usd"])
            elif planned(r) and r["shares"] < 0:
                s["planned"] += abs(r["value_usd"])
    rows = [dict(s, net=s["bought"] - s["sold"]) for s in sums.values()]
    if not any(s["bought"] or s["sold"] or s["planned"] for s in rows):
        raise C.CompositeError(f"{sym} insiders reported no purchase or sale with a price since {d['start']}; exercises, grants and gifts are in the table of transactions.", kind="not_covered")
    top = max(max(s["bought"], s["sold"] + s["planned"]) for s in rows)
    unit, by = ("USD mn", 1e6) if top >= 1e6 else ("USD thousand", 1e3)
    x = [m + "-01" for m in months]
    bar = lambda name, key, sign, color: {"type": "bar", "name": name, "x": x, "xperiod": "M1", "xperiodalignment": "middle", "y": [sign * s[key] / by for s in rows], "marker": {"color": color},  # noqa: E731
                                          "hovertemplate": "%{y:,.2f} " + unit + "<extra>" + name + "</extra>"}
    data = [bar("Bought", "bought", 1, C.UP), bar("Sold by choice", "sold", -1, C.DOWN), bar("Sold under 10b5-1 plans", "planned", -1, C.PALETTE[3])]
    closes = [(day, c) for day, c in d["closes"] if day >= x[0]]
    layout = C._layout(True)
    layout.update(barmode="relative", bargap=0.35)
    layout["yaxis"].update(title={"text": unit}, separatethousands=True, zeroline=True)
    if closes:
        data.append({"type": "scatter", "mode": "lines", "name": "Share price (right)", "x": [day for day, _ in closes], "y": [c for _, c in closes], "yaxis": "y2",
                     "line": {"color": C.INK["text2"], "width": 1.2}, "hovertemplate": "%{y:,.2f}<extra>Close</extra>"})
        layout["yaxis2"] = {"overlaying": "y", "side": "right", "showgrid": False, "zeroline": False, "automargin": True, "rangemode": "nonnegative"}
    out = _answer(d, rows[::-1], sym)
    return dict(out, data=data, layout=layout)
