"""/x/insider_people, /x/insider_trades, /x/insider_flow, /x/insider_names: what a U.S. company's insiders did with its shares over twelve months, from Forms 3, 4
and 5 on SEC EDGAR (the company's submissions list, then each filing's ownershipDocument XML, read once and kept).

What counts as a decision. A Form 4 line has a transaction code. Purchases (P) and sales (S) in the market or in a private deal are trades; the rest is routine:
exercises and vesting (M, X, C, O), shares withheld for taxes (F), gifts (G), grants (A), shares returned to the company (D). A trade is
  planned     when the line's footnote names a Rule 10b5-1 plan, or the filing's 10b5-1 box is ticked and the footnote gives no other reason: it was set months before;
  for taxes   when the footnote says the shares were sold to cover taxes on an award;
  from the company   when the footnote names a placement, a subscription or an offering: money put in, but not a purchase in the market;
  by choice   otherwise. Net value = bought - sold by choice; the others are totalled apart and never netted.
Value = shares x price, summed over the lots. Shares and prices are restated for splits since. The same trade reported by several filers (a fund and the person who
runs it file apart) counts once. A 4/A replaces the lines of that owner, day and code it repeats. Options bought or sold as such (derivative table) are not counted.

Shares held = for each class of common stock, the accounts (own name; trusts, funds, family) of the latest filing that lists any. A class that converts into the
listed one (Class B) is in the derivative table and counts; units, options and unvested awards do not. Several accounts can carry the same words ("See footnotes"):
they are told apart by their running balance. "% of holding" = the shares traded / all those accounts before the trade, not the one account.
"""

from __future__ import annotations

import bisect
import datetime as dt
import re

import composite as C
import valuation
from composite.core import names as N
from composite.equity import holdings_13f, sec_events

VIEW_TTL = 15 * 60
DAYS = 365
QUARTER_DAYS = 91
READ_MAX = 500                      # filings read per company, newest first
CHUNK = 40
CHUNK_S = 14                        # seconds kept free to begin another chunk of filings
PARSER = 7                          # in the name of the saved filings: a new number reads them again
TRADES_SHOWN = 400
CODES = {"P": "Purchase", "S": "Sale", "M": "Exercise or vesting", "X": "Exercise or vesting", "O": "Exercise or vesting", "C": "Conversion", "F": "Withheld for taxes",
         "G": "Gift", "A": "Grant", "D": "Returned to the company", "U": "Tendered in an offer", "W": "Inheritance", "J": "Other", "I": "Employee plan", "L": "Small purchase"}
PLANNED, FOR_TAXES, FROM_COMPANY = " (10b5-1 plan)", " to pay taxes", " from the company"
SHOWS = {"trades": "Buys and sells", "choice": "By choice", "planned": "10b5-1 plans", "routine": "Exercises, taxes, gifts, grants", "all": "All", "notices": "Planned (Form 144)"}
PEOPLE = {"traded": "Bought or sold", "all": "Everyone"}
NOTICE_DAYS = 90                    # a Form 144 stands for sales over three months
FRESH_DAYS = 10                     # a sale just announced can still be on its way to a Form 4
_PLAN = re.compile(r"10b5-?\s?1", re.I)
_POLICY = re.compile(r"\bexcept\s+(?:pursuant to|under|in accordance with)\b[^.]{0,60}10b5-?\s?1", re.I)     # when the company lets its people trade: not whether this trade was planned
_NO_PLAN = re.compile(r"\b(not|without|outside|other than)\b[^.]{0,60}10b5-?\s?1", re.I)
_PLACED = re.compile(r"subscription agreement|private placement|securities purchase agreement|(purchased|acquired|bought)[^.]{0,60}\bfrom the (issuer|company)\b(?!['\u2019]s)"
                     r"|(issued|sold)[^.]{0,40}\bby the (issuer|company)\b(?!['\u2019]s)|public offering|underwritten|price to the public|from the underwriters?|follow-on offering"
                     r"|rights offering|registered (?:direct|offering)|private offering|directed share|at[- ]the[- ]market (?:offering|program|facility)|\bin the (?:IPO|initial public offering)\b|\b(?-i:PIPE)\b", re.I)
_OPEN = re.compile(r"\bopen[- ]market|\bbroker(?:age|s['\u2019]?|['\u2019]s)? transactions?\b|\b(?:purchased|bought|executed)\b[^.;]{0,20}\bon the (?:nasdaq|nyse|new york stock exchange)\b", re.I)
_NOT_OPEN = re.compile(r"\b(?:not|no|never|without|rather than|other than)\b[^.;,]{0,30}$", re.I)
_RATIO = re.compile(r"\b(?:convertible|converts?|exchangeable)\b[^.]{0,160}?\b(?:into|for)\s+(one|[\d,]+)\b(?:\s*\(1\))?[^.]{0,40}?\bshares?\b", re.I)
_ONE = re.compile(r"\bone[- ](?:for|to)[- ]one\b|\b1[- ]?(?::|for|to)[- ]?1\b|share[- ]for[- ]share", re.I)
_CONVERTS = re.compile(r"(?i)\b(common|ordinary|class [a-z])\b")
_AWARD = re.compile(r"(?i)\b(phantom|deferred|performance|restricted|swap|put|call|forward|contract|obligation|appreciation)\b")
_TAX = re.compile(r"sell[- ]to[- ]cover|(cover|satisfy|pay|fund|meet|with respect to)[^.]{0,80}\btax|tax(es)?[- ](withholding|liabilit|obligation)|withholding tax", re.I)


def _from_company(text):
    """Whether a footnote says that the shares came from the company or its underwriters; one that says they were bought in the open market has the last word."""
    return bool(_PLACED.search(text)) and not any(not _NOT_OPEN.search(text[:m.start()]) for m in _OPEN.finditer(text))


def _bad(msg):
    return C.CompositeError(msg, kind="input", status=400)


def _src(sym, cik):
    return C.src("SEC EDGAR", f"{sym} insider filings (Forms 3, 4 and 5)", f"https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={cik}&type=4&dateb=&owner=only&count=40")


def static_sources(name=None, params=None):
    return [C.src("SEC EDGAR", "insider filings (Forms 3, 4 and 5)", "https://www.sec.gov/edgar/search/")]


# ---------------------------------------------------------------- one filing
def _ratio(stated, count, post, moved, into, note):
    """Shares of the listed class for each one of a class that converts into it; None when the filing leaves it open. The field for it (stated) is often misused,
    for the shares still held for instance: what was converted that day and the footnote come first, and only a whole number is believed."""
    if stated == 1:
        return 1.0
    if len(into) == 1 and into[0] and moved:
        return into[0] / moved
    m = _RATIO.search(note)
    if m:
        return 1.0 if m[1].lower() == "one" else C.num(m[1].replace(",", ""))
    if _ONE.search(note) or count and count == post:
        return 1.0
    return stated if stated and abs(stated - round(stated)) < 1e-6 * stated else None


def parse(text):
    """One Form 3, 4 or 5: {"form", "issuer", "owners", "plan", "lines", "derivatives"}; a page that is none is an error, so that it is asked for again.
    lines: the non-derivative table in its own order, transactions (code) and holdings (no code)."""
    root = sec_events._xml(text)
    if root is None or root.tag != "ownershipDocument":
        raise C.CompositeError("SEC EDGAR returned an unreadable insider filing.", kind="upstream")
    t, num = sec_events._t, lambda el, path: C.num(sec_events._t(el, path))
    notes = {f.get("id"): " ".join((f.text or "").split()) for f in root.iter("footnote")}
    lines, converts = [], []
    for el in root.findall("./nonDerivativeTable/*"):
        if el.tag not in ("nonDerivativeTransaction", "nonDerivativeHolding"):
            continue
        note = " ".join(dict.fromkeys(notes.get(f.get("id"), "") for f in el.iter("footnoteId"))).strip()
        said = _POLICY.sub("", note)
        held = {f.get("id") for tag in ("postTransactionAmounts", "ownershipNature") for x in el.iterfind(tag) for f in x.iter("footnoteId")}
        deal = " ".join(notes.get(f.get("id"), "") for tag in ("securityTitle", "transactionDate", "transactionCoding", "transactionAmounts") for x in el.iterfind(tag) for f in x.iter("footnoteId"))
        lines.append({"security": t(el, "securityTitle/value"), "date": sec_events._iso(t(el, "transactionDate/value")), "code": t(el, "transactionCoding/transactionCode").upper(),
                      "shares": num(el, "transactionAmounts/transactionShares/value"), "price": num(el, "transactionAmounts/transactionPricePerShare/value"),
                      "out": t(el, "transactionAmounts/transactionAcquiredDisposedCode/value").upper() == "D",
                      "post": num(el, "postTransactionAmounts/sharesOwnedFollowingTransaction/value"),
                      "own": t(el, "ownershipNature/directOrIndirectOwnership/value").upper() or "D", "nature": t(el, "ownershipNature/natureOfOwnership/value"),
                      "plan": bool(_PLAN.search(said)) and not _NO_PLAN.search(said), "no_plan": bool(_NO_PLAN.search(said)), "tax": bool(_TAX.search(note)),
                      "placed": _from_company(deal), "held_by": sorted(x for x in held if x), "note": note[:400]})
    for el in root.findall("./derivativeTable/*"):
        title, under = t(el, "securityTitle/value"), t(el, "underlyingSecurity/underlyingSecurityTitle/value")
        post, count = num(el, "postTransactionAmounts/sharesOwnedFollowingTransaction/value"), num(el, "underlyingSecurity/underlyingSecurityShares/value")
        if post is None or not (_CONVERTS.search(title) and _is_common(title) and _is_common(under)) or _AWARD.search(title):
            continue                                         # an option, a unit or an award: not shares yet
        moved, code, day = num(el, "transactionAmounts/transactionShares/value"), t(el, "transactionCoding/transactionCode").upper(), sec_events._iso(t(el, "transactionDate/value"))
        base = moved if code else post
        ratio = _ratio(count / base if count and base else None, count, post, moved,
                       [x["shares"] for x in lines if x["code"] == "C" and x["date"] == day and not x["out"]] if code == "C" else [],
                       " ".join(notes.get(f.get("id"), "") for f in el.iter("footnoteId")))
        converts.append({"security": title, "date": day, "code": code, "shares": moved * ratio if moved and ratio else None, "post": post * ratio if ratio else None if post else 0.0, "held_by": [],
                         "out": t(el, "transactionAmounts/transactionAcquiredDisposedCode/value").upper() == "D",
                         "own": t(el, "ownershipNature/directOrIndirectOwnership/value").upper() or "D", "nature": t(el, "ownershipNature/natureOfOwnership/value"), "ratio": ratio})
    owners = [{"cik": t(o, "reportingOwnerId/rptOwnerCik").zfill(10), "name": t(o, "reportingOwnerId/rptOwnerName"),
               "role": sec_events.role_of(o.find("reportingOwnerRelationship"), t(root, "remarks")),
               "inside": any(sec_events._flag(o.find("reportingOwnerRelationship"), k) for k in ("isOfficer", "isDirector"))} for o in root.findall("./reportingOwner")]
    return {"form": t(root, "documentType"), "issuer": t(root, "issuer/issuerCik").zfill(10), "owners": owners, "plan": sec_events._flag(root, "aff10b5One"), "lines": lines, "converts": converts,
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


def _kind(line, box):
    """box: the filing's own 10b5-1 box, which speaks for each line whose footnote gives no other reason."""
    base = CODES.get(line["code"], "Other")
    if line["code"] not in ("P", "S"):
        return base
    other = FOR_TAXES if line["code"] == "S" and line["tax"] else FROM_COMPANY if line["code"] == "P" and line["placed"] else ""
    return base + (PLANNED if line["plan"] else other or (PLANNED if box and not line["no_plan"] else ""))


def _accounts(lines, alone):
    """The accounts behind the lines of one filing: [{"key": (class, own), "end": balance, "unsure"}], and each line's place among them. Accounts with the same words
    are told apart by the running balance; unsure: the balances fit one account as well as two. alone: one reporting person, whose shares in the own name are one account."""
    accounts, places = [], []
    for x in lines:
        if x["post"] is None:
            places.append(None)
            continue
        key, words = (sec_events._class(x["security"]), x["own"]), (x["security"] if not _is_common(x["security"]) else "", re.sub(r"\W+", "", x["nature"]).lower())
        mine = [a for a in accounts if a["key"] == key and a["words"] == words]
        near = lambda a, b: abs(a - b) <= 1  # noqa: E731
        got, unsure, owned = None, False, alone and x["own"] == "D"
        if x["code"] and x["shares"] is not None:
            before = x["post"] + x["shares"] if x["out"] else x["post"] - x["shares"]
            if got := next((a for a in mine if near(a["end"], before)), None):
                got["end"] = x["post"]
            elif got := next((a for a in mine if near(a["start"], x["post"])), None):            # newest line first
                got["start"] = before
            elif got := next((a for a in mine if near(a["end"], x["post"]) and (owned or a["held_by"] == x["held_by"])), None):       # the closing balance on each line
                got["unsure"] = got["unsure"] or not owned and x["post"] > 0 and got["moved"] == x["shares"]             # or a twin that did the same
            elif owned and mine:
                got = mine[-1]
                got["end"] = x["post"]
            else:                                            # another account, or the same one after a move that is not listed
                unsure = any(a["traded"] and a["held_by"] == x["held_by"] and abs(a["end"] - before) <= 0.01 * a["end"] for a in mine)
        else:
            before = x["post"]
            got = next((a for a in mine if a["traded"] and near(a["end"], x["post"])), None) if owned else None      # the account of a trade above, listed again
            unsure = not owned and x["post"] > 0 and any(a["traded"] and a["held_by"] == x["held_by"] and near(a["end"], x["post"]) for a in mine)
        if got is None:
            got = {"key": key, "words": words, "start": before, "end": x["post"], "traded": bool(x["code"]), "held_by": x["held_by"], "moved": x["shares"], "unsure": unsure}
            accounts.append(got)
        places.append(next(i for i, a in enumerate(accounts) if a is got))
    return accounts, places


def _follow(docs, factor):
    """Walks the filings oldest first: ({owner CIK: {(class, own): shares}}, {owner CIK: day}, {accession: the first owner's shares after that filing}, {owner CIK:
    the (class, own) that filings leave open}): a holding that is open is not stated."""
    state, as_of, after, open_ = {}, {}, {}, {}
    for doc in docs:
        if not doc["owners"]:
            continue
        cik, seen, vague = doc["owners"][0]["cik"], {}, set()
        for table in (doc["lines"], doc.get("converts") or []):
            sums, some = {}, {(sec_events._class(x["security"]), x["own"]) for x in table if x["post"] is None and "ratio" in x}
            for a in _accounts([x for x in table if _is_common(x["security"])], len(doc["owners"]) == 1)[0]:
                sums[a["key"]] = sums.get(a["key"], 0.0) + a["end"]
                some |= {a["key"]} if a["unsure"] else set()
            vague |= some - set(seen)
            seen = {**sums, **seen}                          # a class listed in both tables is in the first
        if seen or vague:
            open_[cik] = (open_.get(cik, set()) - set(seen)) | vague
        if seen:
            f = factor(max((x["date"] for x in doc["lines"] if x["date"]), default=None) or doc["filed"])
            state.setdefault(cik, {}).update({k: v * f for k, v in seen.items()})
            as_of[cik] = doc["filed"]
        if cik in state and not open_.get(cik):
            after[doc["acc"]] = sum(state[cik].values())
    return state, as_of, after, open_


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
    after_all = _follow(docs, factor)[2]
    days = [d for d, _ in closes or []]
    for doc in docs:
        own = ", ".join(o["name"] for o in doc["owners"][:1]) + (f" (+{len(doc['owners']) - 1})" if len(doc["owners"]) > 1 else "")
        who = doc["owners"][0] if doc["owners"] else {"cik": "", "role": "", "inside": False}
        accounts, places = _accounts(doc["lines"], len(doc["owners"]) == 1)
        by, traded = {}, 0.0
        for x, place in zip(doc["lines"], places):
            x = dict(x, place=place)
            if not x["code"] or not x["shares"] or x["shares"] <= 0:
                continue
            twin = (x["date"], x["code"], x["shares"], x["price"], x["post"], sec_events._class(x["security"]))
            if x["code"] in ("P", "S") and x["post"] is not None:
                first = seen.setdefault(twin, (doc["acc"], who))
                if first[0] != doc["acc"]:                   # a fund and the person who runs it report the same trade, with the same holding after it
                    if first[1]["cik"] != who["cik"]:
                        twice.append((first[1]["cik"], who["cik"]))
                    continue
            if x["code"] in ("P", "S") and _is_common(x["security"]):
                traded += (-x["shares"] if x["out"] else x["shares"]) * factor(x["date"])
            by.setdefault((x["date"], _kind(x, doc["plan"]), x["out"], x["own"], x["nature"], x["security"]), []).append(x)
        whole = after_all[doc["acc"]] - traded if doc["acc"] in after_all else None              # all accounts, as if this filing's trades had not been made
        for (day, kind, out, held_as, nature, security), lots in by.items():
            f = factor(day)
            shares, priced = sum(x["shares"] for x in lots) * f, all(x["price"] for x in lots)
            value = sum(x["shares"] * x["price"] for x in lots) if priced else None
            price = value / shares if value is not None else None
            trade, left = lots[0]["code"] in ("P", "S"), {}
            for x in lots:
                if x["place"] is not None:
                    left[x["place"]] = min(x["post"], left.get(x["place"], x["post"])) if out else max(x["post"], left.get(x["place"], x["post"]))
            row = {"trade_date": day, "filing_date": doc["filed"], "insider": own, "role": who["role"] or None, "kind": kind, "shares": -shares if out else shares, "price": price,
                   "value_usd": (-value if out else value) if value is not None and trade else None, "held_after": sum(left.values()) * f if left else None,
                   "held_as": "Direct" if held_as == "D" else _through(nature), "security": security or None, "note": next((x["note"] for x in lots if x["note"]), None),
                   "document_url": sec_events.filing_url(doc["cik"], doc["acc"]), "owner_cik": who["cik"], "inside": who["inside"]}
            after = row["held_after"]
            before = whole if _is_common(security) else after - row["shares"] if after is not None else None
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
    state, as_of, _, open_ = _follow(docs, factor)
    return {cik: {"direct": sum(n for (_, own), n in held.items() if own == "D"), "indirect": sum(n for (_, own), n in held.items() if own != "D"), "as_of": as_of[cik]} for cik, held in state.items()
            if not open_.get(cik)}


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
    if found and not docs:
        raise C.CompositeError(f"The {len(found)} insider filings of {sym} are still being read from SEC EDGAR: refresh in a minute.", kind="timeout")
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
    unread = len(found) - len(docs)
    if unread:
        notes.append(f"{unread} of {len(found)} filings are not read yet: the sums can still change. Refresh in a minute.")
    if len(listed) > READ_MAX:
        notes.append(f"The {READ_MAX} newest of {len(listed)} filings of the last twelve months are read, back to {found[-1][1]}.")
    if odd:
        notes.append("No value for trades whose stated price is under half or over twice the market's that day: " + ", ".join(f"{N.person(r['insider'], True)} on {r['trade_date']} ({r['price']:,.2f} USD)" for r in odd[:3])
                     + (f" and {len(odd) - 3} more." if len(odd) > 3 else "."))
    names = {o["cik"]: N.person(o["name"], True) for d in read for o in d["owners"]}
    open_ = [names.get(cik, cik) for cik, keys in _follow(read, factor)[3].items() if keys]
    if open_:
        notes.append(f"No holding is stated for {', '.join(open_[:3])}{' and others' if len(open_) > 3 else ''}: the filings do not tell the accounts apart, or how many shares a class converts into.")
    for first in dict.fromkeys(a for a, _ in twice):
        others = sorted({names.get(b, b) for a, b in twice if a == first})
        notes.append(f"{names.get(first, first)} and {', '.join(others[:3])}{' and others' if len(others) > 3 else ''} report the same trades: counted once, under the first name.")
    options = sum(d["derivatives"] for d in read)
    if options:
        notes.append(f"{options} purchase(s) or sale(s) of options and other derivatives are not counted.")
    blank = sum(r["value_usd"] is None and r["kind"].startswith(("Purchase", "Sale")) for r in rows) - len(odd)
    if blank > 0:
        notes.append(f"{blank} trade(s) without a price are left out of the values.")
    return {"rows": rows, "held": holdings_of(read, factor), "docs": len(read), "unread": unread, "owners": {o["cik"]: dict(o, filed=d["filed"]) for d in read for o in d["owners"][:1]}, "closes": closes, "notes": notes,
            "today": today.isoformat(), "start": start, "factor": factor, "back": found[-1][1] if len(listed) > READ_MAX else start, "cik": cik, "filed": read[-1]["filed"] if read else None, "source": _src(sym, cik)}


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
    """Value of the trades of the last days: {"bought", "sold", "net", "planned", "planned_bought", "taxes", "from_company", "buyers", "sellers", "holders_net"}; by choice unless named otherwise."""
    since = (dt.date.fromisoformat(d["today"]) - dt.timedelta(days=days)).isoformat()
    rows = [r for r in d["rows"] if (r["trade_date"] or r["filing_date"]) >= since and is_trade(r)]
    own = [r for r in rows if by_choice(r)]
    add = lambda rs: sum(r["value_usd"] or 0 for r in rs)  # noqa: E731
    return {"since": since, "bought": add(r for r in own if r["shares"] > 0), "sold": -add(r for r in own if r["shares"] < 0), "net": add(own),
            "planned": -add(r for r in rows if planned(r) and r["shares"] < 0), "planned_bought": add(r for r in rows if planned(r) and r["shares"] > 0),
            "taxes": -add(r for r in rows if r["kind"].endswith(FOR_TAXES)), "from_company": add(r for r in rows if r["kind"].endswith(FROM_COMPANY)),
            "buyers": len({r["owner_cik"] for r in own if r["shares"] > 0}), "sellers": len({r["owner_cik"] for r in own if r["shares"] < 0}),
            "holders_net": add(r for r in own if not r["inside"]), "trades": len(own)}


BASIS = ("Purchases and sales: Form 4 codes P and S, in the market or in a private deal. By choice = not under a Rule 10b5-1 plan (the filing's box or its footnote), not "
         "to pay taxes on an award and not bought from the company itself (a placement or an offering). Value = shares x price. Filed within two business days of the trade; shares and prices restated for splits since")


def _answer(d, rows, sym, **more):
    if not d["filed"]:
        return {"results": [], "sources": [d["source"]], "currency": "USD", "as_of_na": f"No insider filing (Form 3, 4 or 5) about {sym} on SEC EDGAR since {d['start']}."}
    return {"results": rows, "sources": [d["source"], C.src("Yahoo Finance", "stock splits and daily closes", f"https://finance.yahoo.com/quote/{sym}")], "currency": "USD",
            "as_of": d["filed"], **({"notes": list(d["notes"])} if d["notes"] else {}), "convention": BASIS, **more}


def insider_people(symbol="AAPL", show="traded", **_):
    """One row per insider who bought or sold in the last twelve months, or who filed at all: net value traded by choice over 3 and 12 months, planned sales, what it did to the holding, the last trade."""
    show = str(show or "traded").strip().lower()
    if show not in PEOPLE:
        raise _bad(f"Choose whom to show: {', '.join(PEOPLE)}.")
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
        lead = next((d["owners"][r["owner_cik"]]["name"] for r in trades if r["owner_cik"] != cik and r["owner_cik"] in d["owners"]), None)
        value = lambda rs: sum(r["value_usd"] or 0 for r in rs) if any(r["value_usd"] is not None for r in rs) else None  # noqa: E731
        rows.append({"insider": o["name"], "role": "; ".join(x for x in (o["role"], f"same trades as {N.person(lead, True)}" if lead else "") if x) or None, "net_3m": value([r for r in own if (r["trade_date"] or r["filing_date"]) >= q]), "net_12m": value(own),
                     "planned_12m": value([r for r in trades if planned(r)]), "holding_chg": moved / before if trades and before and before > 0 else None,
                     "last_date": last["trade_date"] or last["filing_date"] if last else o["filed"], "last_kind": last["kind"] if last else "No share transaction",
                     "last_shares": last["shares"] if last else None, "last_price": last["price"] if last else None, "held": now, "held_direct": held.get("direct") if held.get("as_of") else None,
                     "owner_cik": cik, "owner_url": f"https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={cik}&type=4&dateb=&owner=include&count=40", "_t": bool(trades)})
    rows.sort(key=lambda r: (r["_t"], r["last_date"] or ""), reverse=True)
    traded = sum(r.pop("_t") for r in rows)
    out = _answer(d, [N.shown(r, insider=N.person(r["insider"], True)) for r in (rows[:traded] if show == "traded" and traded else rows)], sym)
    if show == "traded" and len(rows) > traded:
        said = f"{len(rows) - traded} more filed without buying or selling: under {PEOPLE['all']}." if traded else f"Nobody bought or sold since {d['start']}: everyone who filed is shown."
        out["notes"] = [said, *out.get("notes", [])]
    return out


def _followed(d, notices):
    """For each notice, (insider or None, row), what that person's Forms 4 say of it. Each sale counts once: first for the notice it came after, up to the shares announced, then what is left over for
    an earlier notice of the last 90 days, at last for one of the next day. Notices of one day are one intention. Nothing is said of a seller who is no known insider, nor of a missing sale while filings are unread."""
    def shift(day, n):
        return (dt.date.fromisoformat(day) + dt.timedelta(days=n)).isoformat()
    said, groups = [None] * len(notices), {}
    for i, (cik, r) in enumerate(notices):
        if cik:
            groups.setdefault(cik, {}).setdefault(min(r["sale_date"] or r["filing_date"], r["filing_date"]), []).append(i)
    for cik, days in groups.items():
        sales = sorted(([t["trade_date"] or t["filing_date"], -t["shares"], t["price"]] for t in d["rows"] if t["shares"] < 0 and t["kind"].startswith("Sale") and (t["owner_cik"] == cik or cik in t["also"])), key=lambda s: s[0])
        starts = sorted(days)
        last = [shift(max(max(notices[i][1]["sale_date"] or "", notices[i][1]["filing_date"]) for i in days[day]), NOTICE_DAYS) for day in starts]
        wanted = [sum(notices[i][1]["shares"] or 0 for i in days[day]) for day in starts]
        sold, prices = [0.0] * len(starts), [[] for _ in starts]
        for own, early in ((True, 0), (False, 0), (False, -1)):
            for k in reversed(range(len(starts))):
                begin, until = shift(starts[k], early), starts[k + 1] if own and k + 1 < len(starts) else "9999"
                for s in sales:
                    n = min(s[1], wanted[k] - sold[k]) if wanted[k] else s[1]
                    if n > 0 and begin <= s[0] <= last[k] and s[0] < until:
                        sold[k] += n
                        s[1] -= n
                        prices[k].append(s[2])
        for k, day in enumerate(starts):
            for i in days[day]:
                r = notices[i][1]
                if sold[k]:
                    split = any(p and r["price"] and not 0.5 < p / r["price"] < 2 for p in prices[k])            # one the source lacks: the counts do not compare
                    said[i] = "Sale reported" if not wanted[k] or sold[k] >= 0.995 * wanted[k] or split or d["unread"] or day < d["back"] else f"Part sold: {sold[k]:,.0f}"
                elif not d["unread"] and r["filing_date"] >= d["back"]:
                    said[i] = ("None yet" if r["filing_date"] >= shift(d["today"], -FRESH_DAYS) else "No sale reported" if d["owners"][cik]["filed"] > r["filing_date"] else "No Form 4 since")
    return said


def _notices(sym, d, who, name):
    """The notices of proposed sales (Form 144) in the columns of the transactions, each with whether a sale followed on a Form 4. That is only said of a seller who is one of the insiders by name, and
    only while no filing is unread: a trust may sell without a Form 4, and a filing not read yet may hold the sale."""
    got = sec_events.form_144(sym)
    keys = {cik: sec_events._holder_key(o["name"]) for cik, o in d["owners"].items()}
    found = []
    for r in got["results"]:
        mine = [cik for cik, k in keys.items() if r["seller"] and sec_events.same_holder(k, sec_events._holder_key(r["seller"]))]
        f = d["factor"](r["filing_date"])                    # shares of today, as in the transactions
        found.append((mine[0] if len(mine) == 1 else None, r if f == 1 else dict(r, shares=r["shares"] and r["shares"] * f, price=r["price"] and r["price"] / f, sold_3m=r["sold_3m"] and r["sold_3m"] * f)))
    rows, waiting = [], []
    for (cik, r), followed in zip(found, _followed(d, found)):
        if who and cik != who:
            continue
        day = r["sale_date"] or r["filing_date"]
        label = N.person(d["owners"][cik]["name"], True) if cik else N.person(r["seller"])
        if followed == "None yet":
            waiting.append(f"{label} ({r['filing_date']})")
        row = {"trade_date": day, "filing_date": r["filing_date"], "insider": r["seller"], "role": r["relationship"], "kind": "Planned sale", "shares": -r["shares"] if r["shares"] else None, "price": r["price"],
               "value_usd": -r["value_usd"] if r["value_usd"] else None, "followed": followed, "plan_date": r["plan_date"], "sold_3m": r["sold_3m"], "acquired_by": r["acquired_by"], "security": r["security"], "pct_out": r["pct_out"], "broker": r["broker"],
               "form": r["form"], "document_url": r["document_url"], "owner_cik": cik}
        rows.append(N.shown(row if cik else dict(row, _fmt={"insider": {"renderFn": None}}), insider=label))
    notes = list(got.get("notes") or [])
    if waiting:
        notes.insert(0, f"{len(waiting)} notice{'s' if len(waiting) > 1 else ''} of the last {FRESH_DAYS} days {'have' if len(waiting) > 1 else 'has'} no sale on a Form 4 yet: {', '.join(waiting[:4])}{' and others' if len(waiting) > 4 else ''}.")
    if who:
        notes.insert(0, f"{f'Only notices signed as {name} are shown' if rows else f'No notice read here is signed as {name}'}: one signed by or for a trust is listed under Everyone.")
    out = {**{k: v for k, v in got.items() if k in ("as_of", "as_of_na", "currency")}, "results": rows, "sources": [*got["sources"], d["source"]]}
    if got.get("convention"):
        out["convention"] = f"{got['convention']} Form 4: whether that person reported selling those shares from the day before the notice to {NOTICE_DAYS} days after; blank when the seller's name is of nobody who files Form 4 here. Shares and prices restated for splits since"
    return {**out, "notes": notes} if notes else out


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
    name = (d["owners"].get(who.zfill(10)) or {}).get("name") if who else None
    name = N.person(name, True) if name else None
    if show == "notices":
        return _notices(sym, d, who.zfill(10) if name else "", name)
    pick = {"trades": is_trade, "choice": by_choice, "planned": planned, "routine": lambda r: not is_trade(r), "all": lambda r: True}[show]
    if who and not name:
        who = ""                                             # picked on another company: everyone, as the picker then shows
    mine = [r for r in d["rows"] if not who or r["owner_cik"] == who.zfill(10) or who.zfill(10) in r["also"]]
    shown = [r for r in mine if pick(r)]
    only = bool(who and mine and not shown and show == "trades")          # a click on a name leads somewhere: grants and exercises, when that is all there is
    rows = [N.shown({k: v for k, v in r.items() if k not in ("inside", "also")}, insider=N.person(r["insider"], True)) for r in (mine if only else shown)]
    out = _answer(d, rows[:TRADES_SHOWN], sym)
    notes = out.setdefault("notes", [])
    if only:
        notes.insert(0, f"{name} reported no purchase or sale since {d['start']}: every other transaction is shown.")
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
    rows = [{"label": "Everyone", "value": ""}] + sorted(({"label": N.person(o["name"], True) + (f" ({o['role']})" if o["role"] else ""), "value": cik} for cik, o in d["owners"].items()), key=lambda x: x["label"])
    return {"results": rows, "sources": [d["source"]], **({"as_of": d["filed"]} if d["filed"] else {"as_of_na": "No insider filing in twelve months."})}


def insider_flow(symbol="AAPL", **_):
    """Insiders' purchases and sales by month over twelve months: by choice, and apart from them those under 10b5-1 plans and the shares bought from the company, with the share price."""
    sym = _sym(symbol)
    d = load(sym)
    if not d["filed"]:
        raise C.CompositeError(f"No insider filing (Form 3, 4 or 5) about {sym} on SEC EDGAR since {d['start']}.", kind="not_covered")
    today = dt.date.fromisoformat(d["today"])
    months = [f"{y:04d}-{m:02d}" for y, m in (divmod(today.year * 12 + today.month - 1 - i, 12) for i in range(12, -1, -1)) for m in [m + 1]]
    sums = {m: {"month": m, "bought": 0.0, "sold": 0.0, "planned": 0.0, "planned_bought": 0.0, "from_company": 0.0} for m in months}
    for r in d["rows"]:
        s = sums.get((r["trade_date"] or r["filing_date"])[:7])
        if s and r["value_usd"] and is_trade(r):
            if by_choice(r):
                s["bought" if r["shares"] > 0 else "sold"] += abs(r["value_usd"])
            elif planned(r):
                s["planned" if r["shares"] < 0 else "planned_bought"] += abs(r["value_usd"])
            elif r["kind"].endswith(FROM_COMPANY):
                s["from_company"] += r["value_usd"]
    rows = [dict(s, net=s["bought"] - s["sold"]) for s in sums.values()]
    if not any(s[k] for s in rows for k in ("bought", "sold", "planned", "planned_bought", "from_company")):
        raise C.CompositeError(f"{sym} insiders reported no purchase or sale with a price since {d['start']}; exercises, grants and gifts are in the table of transactions.", kind="not_covered")
    top = max(max(s["bought"] + s["planned_bought"] + s["from_company"], s["sold"] + s["planned"]) for s in rows)
    unit, by = ("USD mn", 1e6) if top >= 1e6 else ("USD thousand", 1e3)
    x = [m + "-01" for m in months]
    bar = lambda name, key, sign, color: {"type": "bar", "name": name, "x": x, "xperiod": "M1", "xperiodalignment": "middle", "y": [sign * s[key] / by for s in rows], "marker": {"color": color},  # noqa: E731
                                          "hovertemplate": "%{y:,.2f} " + unit + "<extra>" + name + "</extra>"}
    data = [bar("Bought", "bought", 1, C.UP), bar("Sold by choice", "sold", -1, C.DOWN), bar("Sold under 10b5-1 plans", "planned", -1, C.PALETTE[3])]
    data += [bar(name, key, 1, color) for name, key, color in (("Bought under 10b5-1 plans", "planned_bought", C.PALETTE[2]), ("Bought from the company", "from_company", C.PALETTE[0])) if any(s[key] for s in rows)]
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
