"""Financial statements (/x/financials): income statement, balance sheet or cash flow, SEC filings for U.S. filers and
Yahoo Finance elsewhere, with a last-twelve-months (LTM) column beside the fiscal years for flows and the most recent
quarter (MRQ) for the balance sheet.

LTM, by what the interim periods are:
  year-to-date (10-Q cash flow, half-year reports)   FY + current YTD - the same YTD a year earlier
  discrete quarters                                  the last four contiguous quarters, or FY + new quarters - the same
                                                     quarters a year earlier
Flows and per-share figures follow the formula; weighted share counts are the 4-quarter average (or the latest period),
never a sum; tax rates are left blank (a sum of rates means nothing). Balance sheet lines are stocks: the latest quarter
as reported, never summed. A period the formula needs that the source did not send leaves the LTM column out and marks
the answer partial (asked again within a minute, never saved on disk). The cash at the start and the end of a period are
stocks too: the LTM column carries the cash twelve months ago and the latest, never a sum.

currency=USD | EUR | GBP | JPY shows the same rows in that currency (statement_fx.py); every other view reads them as reported."""

from __future__ import annotations

import datetime as dt
import re
import urllib.parse

import composite as C
from . import statement_filings, statement_fx

STATEMENTS = ("income", "balance", "cash")
PERIODS = ("annual", "quarter", "quarterly")
SOURCES = ("auto", "sec", "yfinance")
MAX_LIMIT = 40
SEC_INTERIM_LIMIT = 12                  # three years of quarters: enough for the year-ago period of any interim
YAHOO_MAX_LIMIT = 5                     # Yahoo answers at most five periods
TTL = 6 * 3600
NAMES = {"income": "income statement", "balance": "balance sheet", "cash": "cash flow statement"}
LABELS = {"sec": "SEC EDGAR", "yfinance": "Yahoo Finance"}

SEC_SRC = C.src("SEC", "EDGAR XBRL financial statements (10-K annual, 10-Q quarterly), standardized", "https://www.sec.gov/edgar/search/")
YAHOO_SRC = C.src("Yahoo Finance", "financial statements, annual and quarterly, as Yahoo presents them", C.YAHOO_URL)

RATES = frozenset({"tax_rate_for_calcs", "effective_tax_rate"})
_EPS = re.compile(r"(^|_)(eps|earnings_per_share|per_share)($|_)")
_SHARES = re.compile(r"shares|_os$|share_issued")
_DATES = ("period_ending", "period_beginning", "filing_date", "accepted_date")
_TEXT = frozenset({"fiscal_period", "reported_currency", "currency", "symbol", "cik", "form", "url", "calendar_period"})
CASH_AT = {"cash_at_beginning_of_period": "cash_at_end_of_period", "beginning_cash_position": "end_cash_position"}     # start -> end
_META = frozenset(_DATES) | _TEXT | {"fiscal_year", "calendar_year"}
_ISO_CCY = re.compile(r"^[A-Z]{3}$")
_TAXONOMY = re.compile(r"\b(us-gaap|ifrs-full):")
_LABEL_SPAN = {"Q1": 91, "Q2": 91, "Q3": 91, "Q4": 91, "H1": 182, "H2": 182, "S1": 182, "S2": 182, "6M": 182, "9M": 273}
QUARTER = (60, 120)                     # days in a discrete quarter
HALF = (150, 215)                       # and in a half year
YEAR_AGO = (335, 395)                   # days between a period and the same period a year earlier


def line_kind(field):
    """rate | eps | shares | money: how a line combines over periods (the page's statements.js kindOf, same rules)."""
    if field in RATES:
        return "rate"
    if _EPS.search(field):
        return "eps"
    if _SHARES.search(field):
        return "shares"
    return "money"


def _d(s):
    try:
        return dt.date.fromisoformat(str(s or "")[:10])
    except ValueError:
        return None


def _scrub(r):
    """A source row with every figure through C.num (finite float or None); dates as ISO days, labels as text."""
    out = {}
    for k, v in r.items():
        if not isinstance(k, str) or k.startswith("_") or isinstance(v, (dict, list, tuple)):
            continue
        if k in _DATES:
            out[k] = str(v)[:10] if _d(v) else None
        elif k in ("fiscal_year", "calendar_year"):
            y = C.num(v)
            out[k] = int(y) if y is not None and y == int(y) else None
        elif k in _TEXT:
            out[k] = str(v)[:40] if v not in (None, "") else None
        else:
            out[k] = C.num(v)
    return out


def _fields(rows):
    return list(dict.fromkeys(k for r in rows for k, v in r.items() if k not in _META and isinstance(v, float)))


class _Period:
    """An interim row with its end, start (when the source says) and length in days (said, labelled, or the gap to the
    period before it)."""
    __slots__ = ("row", "end", "begin", "span")

    def __init__(self, row, end, begin, span):
        self.row, self.end, self.begin, self.span = row, end, begin, span


def _periods(rows, fy_end=None):
    items = sorted(((r, _d(r.get("period_ending"))) for r in rows), key=lambda t: t[1] or dt.date.min)
    items = [(r, e) for r, e in items if e]
    ends = sorted({e for _, e in items} | ({fy_end} if fy_end else set()))      # a lone interim is measured from the year end
    gaps = {e: (e - ends[i - 1]).days for i, e in enumerate(ends) if i}
    if len(ends) > 1:
        gaps[ends[0]] = gaps[ends[1]]
    out = []
    for r, e in items:
        b = _d(r.get("period_beginning"))
        fp = str(r.get("fiscal_period") or "").upper()
        span = (e - b).days + 1 if b and b < e else _LABEL_SPAN.get(fp) or gaps.get(e)
        if span:
            out.append(_Period(r, e, b if b and b < e else None, span))
    return out


def _is_quarter(p):
    return QUARTER[0] <= p.span <= QUARTER[1]


def _year_ago(a, b):
    return YEAR_AGO[0] <= (a - b).days <= YEAR_AGO[1]


def _share_basis(rows, symbol):
    """Use the same split evidence as the ratios page. A large count change
    alone cannot distinguish a split from a share issue or a repurchase."""
    from .ratios import share_factors
    counts = {}
    for r in rows:
        end = r.get("period_ending")
        count = next((v for k, v in r.items() if line_kind(k) == "shares" and ("average" in k or "weighted_ave_" in k)
                      and (C.num(v) or 0) > 0), None)
        if count is None or not end or (end in counts and not .8 < count / counts[end] < 1.25):
            return {}
        counts[end] = count
    periods = sorted(counts.items(), reverse=True)
    factors = share_factors(periods, None)
    if all(factors.values()):
        return factors
    if symbol and all(counts):
        import valuation
        try:
            splits = valuation._splits(symbol)
        except C.CompositeError as exc:
            C.partial_from(exc, "Stock splits")
            return {}
        if splits and any(periods[-1][0] < d <= periods[0][0] for d, _ in splits):
            return share_factors(periods, [(d, r) for d, r in splits if d <= periods[0][0]])
    return {}


def _combine(parts, share_rows, fields, before=None, symbol=None):
    """Each field over the signed parts [(row, +1 | -1)]; share counts averaged over share_rows; rates blank. A field
    missing from any part is None (never a sum of what happens to be there). The cash at the end of the period is the one of the
    latest row (the last of share_rows), the cash at its start the end of `before` (the period that ended when it began) or,
    without one, the start of the first part."""
    out = {}
    basis = {}
    if any(line_kind(f) in ("eps", "shares") for f in fields):
        basis = _share_basis([r for r, _ in parts] + share_rows, symbol)
        if not basis or not all(basis.values()):
            C.note_blank("LTM earnings per share and shares left blank: share basis across periods unverified")
            basis = {}
    for f in fields:
        kind = line_kind(f)
        if f in CASH_AT:
            out[f] = C.num(before.get(CASH_AT[f]) if before is not None else parts[0][0].get(f))
            continue
        if f in CASH_AT.values():
            out[f] = C.num(share_rows[-1].get(f))
            continue
        if kind == "rate":
            out[f] = None
            continue
        if kind == "shares":
            vals = [r[f] * basis[r.get("period_ending")] if basis and r.get(f) is not None else None for r in share_rows]
            out[f] = None if not vals or any(v is None for v in vals) else C.num(sum(vals) / len(vals))
            continue
        if kind == "eps":
            vals = [(r[f] / basis[r.get("period_ending")] if basis and r.get(f) is not None else None, s) for r, s in parts]
        else:
            vals = [(r.get(f), s) for r, s in parts]
        out[f] = None if any(v is None for v, _ in vals) else C.num(sum(v * s for v, s in vals))
    return out


def _span_words(days):
    m = round(days / 30.44)
    return f"{m} months"


def _ltm_ytd(fy, fy_end, cur, interims, fields, symbol):
    """FY + current year-to-date (or half year) - the same period a year earlier."""
    from_fy = (cur.begin is not None and 0 < (cur.begin - fy_end).days <= 10) or \
              (cur.begin is None and abs((cur.end - fy_end).days - cur.span) <= 20)
    if not from_fy:
        return None, f"the {_span_words(cur.span)} to {cur.end} do not start after the fiscal year to {fy_end}"
    prior = [p for p in interims if _year_ago(cur.end, p.end) and p.span > QUARTER[1] and abs(p.span - cur.span) <= 31 and p.end <= fy_end]
    if not prior:
        return None, f"no {_span_words(cur.span)} period a year before {cur.end} in the source"
    p = max(prior, key=lambda x: x.end)
    latest_q = [q.row for q in interims if q.end == cur.end and _is_quarter(q)]
    formula = (f"FY to {fy_end} + {_span_words(cur.span)} to {cur.end} - {_span_words(p.span)} to {p.end} "
               "(year-to-date as filed; shares: latest period; rates blank)")
    return dict(_combine([(fy, 1), (cur.row, 1), (p.row, -1)], latest_q[:1] or [cur.row], fields, before=p.row, symbol=symbol), ltm_formula=formula,
                basis="ytd"), None


def _ltm_quarters(fy, fy_end, last, interims, fields, symbol):
    """The last four contiguous quarters, else FY + the quarters after it - the same quarters a year earlier."""
    by_end = {}
    for q in interims:
        if _is_quarter(q) and q.end <= last.end:
            by_end.setdefault(q.end, q)
    qs = [by_end[e] for e in sorted(by_end)]
    four = qs[-4:]
    if len(four) == 4 and all(QUARTER[0] <= (b.end - a.end).days <= QUARTER[1] for a, b in zip(four, four[1:])) \
            and (four[-1].end - four[0].end).days < 300:
        formula = f"sum of the last four quarters to {last.end} (shares: 4-quarter average; rates blank)"
        rows = [q.row for q in four]
        return dict(_combine([(r, 1) for r in rows], rows, fields, symbol=symbol), ltm_formula=formula, basis="4q"), None
    new = [q for q in qs if q.end > fy_end]
    chain = [fy_end] + [q.end for q in new]
    if not new or not all(QUARTER[0] <= (b - a).days <= QUARTER[1] for a, b in zip(chain, chain[1:])):
        return None, f"a quarter between {fy_end} and {last.end} is missing in the source"
    prior = []
    for q in new:
        match = [p for p in qs if _year_ago(q.end, p.end)]
        if not match:
            return None, f"no quarter a year before {q.end} in the source"
        prior.append(max(match, key=lambda x: x.end))
    formula = (f"FY to {fy_end} + {len(new)} quarter{'s' if len(new) > 1 else ''} to {last.end} - the same "
               f"quarter{'s' if len(new) > 1 else ''} a year earlier (shares: latest quarter; rates blank)")
    parts = [(fy, 1)] + [(q.row, 1) for q in new] + [(p.row, -1) for p in prior]
    return dict(_combine(parts, [new[-1].row], fields, before=prior[-1].row, symbol=symbol), ltm_formula=formula, basis="fy+q"), None


def ltm(fy, interim_rows, symbol=None):
    """(LTM row or None, why it is missing or None) from the latest fiscal year and the interim rows (scrubbed)."""
    fy_end = _d(fy.get("period_ending"))
    interims = _periods(interim_rows, fy_end)
    after = [p for p in interims if fy_end and p.end > fy_end]
    if not after:
        return None, None                         # nothing newer than the fiscal year: the fiscal years are the answer
    last_end = max(p.end for p in after)
    at_last = [p for p in after if p.end == last_end]
    fields = _fields([fy] + [p.row for p in interims])
    ytd = max((p for p in at_last if p.span > QUARTER[1]), key=lambda p: p.span, default=None)
    if ytd is not None:                           # as filed beats quarters derived from it
        row, why = _ltm_ytd(fy, fy_end, ytd, interims, fields, symbol)
    elif any(_is_quarter(p) for p in at_last):
        row, why = _ltm_quarters(fy, fy_end, next(p for p in at_last if _is_quarter(p)), interims, fields, symbol)
    else:
        return None, f"the latest interim period (to {last_end}) is neither a quarter nor year-to-date"
    if row is None:
        return None, why
    end = last_end.isoformat()
    return {"period_ending": end, "fiscal_period": "LTM", "fiscal_year": None, "is_ltm": True,
            "period_label": f"LTM to {end}", **row}, None


def mrq(fy, interim_rows):
    """The latest interim balance sheet, as reported, when it is newer than the fiscal year (stocks are never summed)."""
    fy_end = _d(fy.get("period_ending"))
    newer = [r for r in interim_rows if fy_end and (_d(r.get("period_ending")) or dt.date.min) > fy_end]
    if not newer:
        return None
    r = max(newer, key=lambda x: x["period_ending"])
    return dict(r, fiscal_period="MRQ", fiscal_year=None, is_ltm=False, period_label=f"MRQ to {r['period_ending']}",
                basis="mrq", period_beginning=None)


def _tags(extra):
    """{taxonomy: how many of its tags} the source names behind the figures, over all the years it answers."""
    n = {"us-gaap": 0, "ifrs-full": 0}
    stack, seen = [extra], 0
    while stack and seen < 20000:
        o = stack.pop()
        seen += 1
        if isinstance(o, dict):
            stack.extend(o.values())
        elif isinstance(o, list):
            stack.extend(o)
        elif isinstance(o, str):
            for m in _TAXONOMY.findall(o):
                n[m] += 1
    return n


def _standard(extra):
    """('US GAAP' | 'IFRS', taxonomy) when the filing's tags declare it, else ('Reported', None)."""
    n = _tags(extra)
    if not any(n.values()):
        return "Reported", None
    tax = max(n, key=n.get)
    return ("US GAAP" if tax == "us-gaap" else "IFRS"), tax


YAHOO_SERIES = "https://query2.finance.yahoo.com/ws/fundamentals-timeseries/v1/finance/timeseries/"


def yahoo_currencies(sym):
    """{period end: currency} of Yahoo Finance's statements, "" for the latest: the one Yahoo gives with every amount. The currency in
    its key metrics is that of the company's country, wrong where it reports in dollars (PBR: BRL, YPF: ARS). {} when it names none."""
    def run():
        lines = [p + n for p in ("annual", "quarterly") for n in ("TotalRevenue", "NetIncome", "TotalAssets", "OperatingCashFlow")]
        now = int(dt.datetime.combine(C._today(), dt.time(), dt.timezone.utc).timestamp())
        q = urllib.parse.urlencode({"type": ",".join(lines), "period1": now - 11 * 366 * 86400, "period2": now + 86400})
        j = C.fetch(f"{YAHOO_SERIES}{urllib.parse.quote(sym, safe='')}?{q}", parse="json")
        got = {}
        for line in ((j or {}).get("timeseries") or {}).get("result") or []:
            for name in lines:
                for x in line.get(name) or []:
                    if x and _ISO_CCY.match(str(x.get("currencyCode") or "")):
                        got[str(x.get("asOfDate"))[:10]] = x["currencyCode"]
        return got | ({"": got[max(got)]} if got else {})
    return C.cached_disk(C.disk_name("yccy_", sym), lambda got: 86400 if got else 900, run)


def _get(sym, statement, provider, period, limit):
    """(rows, extra) for one statement from the V5 backend (rows dated, newest first)."""
    per = "annual" if period == "annual" else "quarterly" if provider == "sec" else "quarter"
    lim = min(limit, YAHOO_MAX_LIMIT) if provider == "yfinance" else limit
    j = C.api_full(C.V5, f"equity/fundamental/{statement}", provider=provider, symbol=sym, period=per, limit=lim)
    rows = [_scrub(r) for r in (j.get("results") or []) if isinstance(r, dict)]
    rows = [r for r in rows if r.get("period_ending")]
    rows.sort(key=lambda r: r["period_ending"], reverse=True)
    extra = j.get("extra") or {}
    if provider == "yfinance" and rows:
        named, err = _attempt(yahoo_currencies, sym)
        if err is not None:
            C.partial_from(err, "the currency of Yahoo Finance's statements")
            named = {}
        for r in rows:
            r["reported_currency"] = named.get(r["period_ending"]) or named.get("")
        kept = [r for r in rows if r["reported_currency"] == rows[0]["reported_currency"]]
        if len(kept) < len(rows):
            extra = dict(extra, other_currency=[r["period_ending"] for r in rows if r not in kept])
        rows = kept
    if provider == "sec" and rows:
        # a company that moved to US GAAP has IFRS years behind it, however few of the tags they are
        kept = _one_currency(sym, rows, "IFRS" if _tags(extra)["ifrs-full"] else _standard(extra)[0])
        if len(kept) < len(rows):
            extra = dict(extra, other_currency=[r["period_ending"] for r in rows if r not in kept])
        rows = kept
    return rows, extra


MIXED = "changed its reporting currency"


def _one_currency(sym, rows, standard):
    """A foreign company's rows, only the periods it filed in the currency they are labelled with. The SEC backend puts one
    currency, the most frequent of all its years, on every row, and fills in lines filed in another. Raises when the latest
    period is one of those: no line of it can be trusted to be in the currency named."""
    named = str(rows[0].get("reported_currency") or "").upper()
    if not _ISO_CCY.match(named) or (named == "USD" and standard != "IFRS"):
        return rows
    try:
        filed = statement_filings.currencies(sym)
    except C.CompositeError as e:
        C.partial_from(e, "the currency check of the SEC figures")
        return rows
    kept = [r for r in rows if named in filed.get(r["period_ending"], (named,))]
    if rows[0] not in kept[:1]:
        raise C.CompositeError(f"{sym} {MIXED} to {' and '.join(sorted(filed[rows[0]['period_ending']]))}, and the SEC's standard statements still mix it with {named}: "
                               "their figures are not shown.", kind="not_covered")
    return kept


def _attempt(fn, *args, **kw):
    """(answer, None) or (None, the CompositeError): the caller decides whether the failure matters (partial_from)."""
    try:
        return fn(*args, **kw), None
    except C.CompositeError as e:
        return None, e


def _build(sym, statement, period, limit, provider):
    label = LABELS[provider]
    notes = []
    with C.cf.ThreadPoolExecutor(max_workers=2) as ex:
        main = ex.submit(_get, sym, statement, provider, period, limit)
        interim = ex.submit(_attempt, _get, sym, statement, provider, "quarter",
                            SEC_INTERIM_LIMIT if provider == "sec" else YAHOO_MAX_LIMIT) if period == "annual" else None
        rows, extra = main.result()                # the statement itself failing is the view's failure
        if not rows:
            raise C.CompositeError(f"{label} has no {'annual' if period == 'annual' else 'quarterly'} {NAMES[statement]} for {sym}.",
                                   kind="not_covered")
        if extra.get("other_currency"):
            notes.append(f"Left out, as they are in another currency than the latest: {', '.join(extra['other_currency'])}.")
        q_rows = []
        if interim is not None:
            got, err = interim.result()
            if err is not None and ANNUAL_ONLY in str(err):          # nothing is missing: the company files no quarters
                notes.append(f"The SEC has only yearly statements of {sym} (a foreign company that files once a year): no {'MRQ' if statement == 'balance' else 'LTM'} column.")
            elif err is not None:
                C.partial_from(err, f"{label} quarterly {NAMES[statement]} (the {'MRQ' if statement == 'balance' else 'LTM'} column)")
            else:
                q_rows = [r for r in got[0] if r.get("reported_currency") == rows[0].get("reported_currency")]
    rows = rows[:limit]
    if period == "annual":
        for r in rows:
            r["fiscal_period"] = r.get("fiscal_period") or "FY"
    head = None
    if period == "annual" and q_rows:
        if statement == "balance":
            head = mrq(rows[0], q_rows)
        else:
            head, why = ltm(rows[0], q_rows, sym)
            if why:
                C.note_partial([f"the LTM column ({why})"])
    std, tax = _standard(extra) if provider == "sec" else ("Reported", None)
    ccy = next((str(r.get("reported_currency") or r.get("currency") or "").upper() for r in rows
                if r.get("reported_currency") or r.get("currency")), "")
    ccy = ccy if _ISO_CCY.match(ccy) else None
    if not ccy:
        notes.append(f"{label} does not name the reporting currency of these figures: amounts are in the company's reporting currency.")
    out_rows = ([head] if head else []) + rows
    for r in out_rows:
        r.update(source_provider=provider, accounting_standard=std, reported_currency=ccy)
        if tax:
            r["taxonomy"] = tax
        r.setdefault("is_ltm", False)
    what = {"income": "LTM = last twelve months", "cash": "LTM = last twelve months",
            "balance": "MRQ = the latest quarter as reported (balances are never summed)"}[statement]
    conv = (f"{label} {NAMES[statement]}, {'annual' if period == 'annual' else 'quarterly'}, as filed ({std}), "
            f"{ccy or 'reporting currency'}" + (f"; {what}: {head.get('ltm_formula') or head['period_label']}" if head else ""))
    return {"results": out_rows, "sources": [SEC_SRC if provider == "sec" else YAHOO_SRC],
            "as_of": C.newest_date(r["period_ending"] for r in out_rows), "currency": ccy, "reported_currency": ccy,
            "accounting_standard": std, "taxonomy": tax, "source_provider": provider, "statement": statement,
            "period": period, "convention": conv, "notes": notes}


def _compute(sym, statement, period, source, limit):
    if source == "yfinance" or (source == "auto" and C.non_us_listing(sym)):
        return _build(sym, statement, period, limit, "yfinance")
    if source == "sec":
        return _build(sym, statement, period, limit, "sec")
    try:
        sec_got = C._collect(lambda: _build(sym, statement, period, limit, "sec"))
    except C.CompositeError as e:
        kind = C.kind_of(e)
        why = (str(e).split(":")[0] if MIXED in str(e) else f"SEC EDGAR has no XBRL {NAMES[statement]} for {sym}" if kind in ("not_covered", "input")
               else f"SEC EDGAR did not answer just now ({kind.replace('_', ' ')})")
        C.note_fallback("Yahoo Finance statements", why)
        return _build(sym, statement, period, limit, "yfinance")
    sec_res = sec_got.value if isinstance(sec_got, C.Partial) else sec_got
    if (C._today() - _d(sec_res["as_of"])).days <= STALE_YEAR:
        return C._serve(sec_got)
    try:
        yf_got = C._collect(lambda: _build(sym, statement, period, limit, "yfinance"))
    except C.CompositeError as e:
        C.partial_from(e, f"Yahoo Finance {NAMES[statement]}, asked because SEC EDGAR's stops at {sec_res['as_of']}")
        return C._serve(sec_got)
    yf_res = yf_got.value if isinstance(yf_got, C.Partial) else yf_got
    if yf_res["as_of"] > sec_res["as_of"]:
        C.note_fallback("Yahoo Finance statements", f"SEC EDGAR's XBRL {NAMES[statement]} for {sym} stops at {sec_res['as_of']}")
        return C._serve(yf_got)
    return C._serve(sec_got)


# ---------------------------------------------------------------- one source for all three statements (ratios.py)
SET_YEARS = {"sec": 6, "yfinance": YAHOO_MAX_LIMIT}         # five fiscal years and the one before them, for growth and averages
ANNUAL_ONLY = "Only period='annual'"     # the SEC backend's words for a foreign company that files once a year (20-F, 40-F)
SET_QUARTERS = {"sec": 28, "yfinance": YAHOO_MAX_LIMIT}     # twelve months to every quarter end of those years; the same request whatever the number
BRIEF = 900                             # seconds a set that stands in for a source that failed is kept
STALE_YEAR = 520                        # days since the latest fiscal year end after which a source has stopped following the company


def _set_of(sym, provider):
    """The three statements of one company from one source, on one currency and one accounting standard:
    {"provider", "currency", "standard", "annual": {statement: rows}, "interim": {statement: rows}}, rows newest first.
    A statement the source lacks is the set's failure: it is never filled from the other source. "missing": the interim
    statements that did not answer, said by _said once this set is the one that is shown; "yearly": the source has no interim ones."""
    label = LABELS[provider]
    with C.cf.ThreadPoolExecutor(max_workers=4) as ex:
        year = {s: ex.submit(_attempt, _get, sym, s, provider, "annual", SET_YEARS[provider]) for s in STATEMENTS}
        part = {s: ex.submit(_attempt, _get, sym, s, provider, "quarter", SET_QUARTERS[provider]) for s in STATEMENTS}
        annual, extras = {}, {}
        for s in STATEMENTS:
            got, err = year[s].result()
            if err is not None and (C.kind_of(err) not in ("not_covered", "input") or MIXED in str(err)):
                raise err
            annual[s], extras[s] = got or ([], {})
            if not annual[s]:
                raise C.CompositeError(f"{label} has no annual {NAMES[s]} for {sym}.", kind="not_covered")
        interim, missing, yearly = {}, [], 0
        for s in STATEMENTS:
            got, err = part[s].result()
            yearly += err is not None and ANNUAL_ONLY in str(err)
            if err is not None and C.kind_of(err) not in ("not_covered", "input") and ANNUAL_ONLY not in str(err):
                missing.append(f"{label} quarterly {NAMES[s]}")
            interim[s] = got[0] if got else []
    standards = {_standard(extras[s])[0] for s in STATEMENTS} - {"Reported"} if provider == "sec" else set()
    if len(standards) > 1:
        raise C.CompositeError(f"{label} gives the statements of {sym} on different accounting standards.", kind="not_covered")
    ccy = str(annual["income"][0].get("reported_currency") or "").upper()
    if not _ISO_CCY.match(ccy):
        if provider == "yfinance":
            if yahoo_currencies(sym):           # raises again when that is what failed; it answers by now: ask for the whole again
                raise C.CompositeError("Yahoo Finance did not name the currency of its statements in time", kind="timeout")
        raise C.CompositeError(f"{label} does not name the reporting currency of {sym}.", kind="not_covered")

    def same(rows):                     # a year reported in another currency is no part of the series
        return [{k: v for k, v in r.items() if v is not None} for r in rows if str(r.get("reported_currency") or r.get("currency") or ccy).upper() == ccy]
    return {"provider": provider, "currency": ccy, "standard": next(iter(standards), "Reported"),
            "annual": {s: same(annual[s]) for s in STATEMENTS}, "interim": {s: same(interim[s]) for s in STATEMENTS}, "missing": missing, "yearly": yearly == len(STATEMENTS)}


def _said(got):
    """The set, its missing interim statements noted on the answer."""
    if got["missing"]:
        C.note_partial(got["missing"])
    return {k: v for k, v in got.items() if k not in ("missing", "yearly")}


def _absent(e):
    """The SEC has no such company or no statements of it (a fund, a foreign listing, an unknown ticker): an answer, not an outage."""
    return C.kind_of(e) in ("not_covered", "input") or "Could not find CIK" in str(e) or "HTTP 404" in str(e)


def _set_auto(sym):
    try:
        got, err = _set_of(sym, "sec"), None
    except C.CompositeError as e:
        got, err = None, e
    foreign = got is not None and (got["yearly"] or got["standard"] == "IFRS")      # no quarters, and debt lines that cannot be told apart
    if got is not None and not foreign and (C._today() - _d(got["annual"]["income"][0]["period_ending"])).days <= STALE_YEAR:
        return _said(got)
    try:
        other = _set_of(sym, "yfinance")
    except C.CompositeError as e:
        if got is None:
            raise e if _absent(err) else err from None
        C.partial_from(e, "Yahoo Finance statements, asked because the SEC's are old or yearly only")
        return _said(got)
    brief = got is None and not _absent(err)
    if got is None:
        why = str(err).split(":")[0] if MIXED in str(err) else f"SEC EDGAR has no full set of XBRL statements for {sym}" if _absent(err) else \
            f"SEC EDGAR did not answer just now ({C.kind_of(err).replace('_', ' ')})"
    elif other["annual"]["income"][0]["period_ending"] > got["annual"]["income"][0]["period_ending"]:
        why = f"SEC EDGAR's XBRL statements of {sym} stop at {got['annual']['income'][0]['period_ending']}"
    elif foreign and other["annual"]["income"][0]["period_ending"] == got["annual"]["income"][0]["period_ending"]:
        why = f"SEC EDGAR has {'only the yearly' if got['yearly'] else 'the IFRS'} statements of {sym}"
    else:
        return _said(got)
    C.note_fallback("Yahoo Finance statements", why)
    return _said(other) | ({"brief": True} if brief else {})


def statement_set(sym, source="auto"):
    """Income statement, balance sheet and cash flow of one company, all from one source (see _set_of). auto: SEC EDGAR for
    U.S. filers when it answers all three and still follows the company, else Yahoo Finance for all three."""
    if source == "auto" and C.non_us_listing(sym):
        source = "yfinance"
    key = ("statement_set", 6, sym, source)
    return C.cache(key, lambda v: BRIEF if v.get("brief") else TTL, lambda: _set_auto(sym) if source == "auto" else _said(_set_of(sym, source)), disk=C.disk_name("finset_", repr(key)))


def _bad(msg):
    return C.CompositeError(msg, kind="input", status=400)


def financials(symbol="AAPL", statement="income", period="annual", source="auto", limit=10):
    """Income statement, balance sheet or cash flow statement, fiscal years (with an LTM / MRQ column) or quarters."""
    sym = (C._syms(symbol, 1) or [""])[0]
    if not sym:
        raise _bad("Enter a ticker.")
    statement = str(statement or "income").strip().lower()
    period = str(period or "annual").strip().lower()
    source = str(source or "auto").strip().lower()
    if statement not in STATEMENTS:
        raise _bad(f"Choose a statement: {', '.join(STATEMENTS)}.")
    if period not in PERIODS:
        raise _bad("Choose a period: annual or quarter.")
    if source not in SOURCES:
        raise _bad(f"Choose a source: {', '.join(SOURCES)}.")
    try:
        n = int(str(limit).strip())
    except (TypeError, ValueError):
        raise _bad(f"Give the number of periods as a whole number from 1 to {MAX_LIMIT}.") from None
    if not 1 <= n <= MAX_LIMIT:
        raise _bad(f"Give the number of periods as a whole number from 1 to {MAX_LIMIT}.")
    period = "quarter" if period == "quarterly" else period
    if source == "sec":
        C.us_only(sym, "SEC EDGAR")
    key = ("financials", 7, sym, statement, period, source, n)
    return C.cache(key, TTL, lambda: _compute(sym, statement, period, source, n), disk=C.disk_name("fin_", repr(key)))


# ---------------------------------------------------------------- the card: the same rows, in the currency picked
def _starts(rows, period):
    """The first day of each row's period: what the source says, else the day after the period before it (a quarter can have 12 to
    17 weeks, and a source can label a half year Q4), else the length of the same period a year later, else the usual length of a
    period of its kind. None where nothing tells (a lone interim without a label)."""
    whole = [r for r in rows if r.get("fiscal_period") not in ("LTM", "MRQ")]
    ends = sorted({_d(r["period_ending"]) for r in whole})
    gaps = [(b - a).days for a, b in zip(ends, ends[1:])]
    quarterly = any(QUARTER[0] <= g <= QUARTER[1] for g in gaps)          # then a gap of six months is a quarter the source lacks
    span = QUARTER if quarterly else HALF
    length = {b: (b - a).days for a, b in zip(ends, ends[1:]) if span[0] <= (b - a).days <= span[1]}
    out = []
    for r in rows:
        end, begin = _d(r["period_ending"]), _d(r.get("period_beginning"))
        year = C.minus_months(end, 12) + dt.timedelta(days=1)
        before = max((e for e in ends if e < end), default=None)
        if begin and begin < end:
            out.append(begin)
        elif r.get("fiscal_period") == "LTM":
            out.append(year)
        elif period == "annual":
            out.append(before + dt.timedelta(days=1) if before and (end - before).days <= 400 else year)
        else:
            label = str(r.get("fiscal_period") or "").upper()
            half = _LABEL_SPAN.get(label) if label[:1] != "Q" else None
            days = length.get(end) or half or next((n for e, n in length.items() if abs((e - end).days - 364) <= 10), None) or \
                (91 if quarterly else 182 if length else _LABEL_SPAN.get(label))
            out.append(end - dt.timedelta(days=days - 1) if days else None)
    return out


def _fx_kind(field):
    if field in CASH_AT:
        return "opening"
    if field in CASH_AT.values():
        return "closing"
    return "flow" if line_kind(field) in ("money", "eps") else None


def view(symbol="AAPL", statement="income", period="annual", source="auto", limit=10, currency="reported"):
    """The statement of financials() with the report each column comes from, as reported or shown in USD, EUR, GBP or JPY."""
    ccy = str(currency or "reported").strip()
    ccy = "reported" if ccy.lower() == "reported" else ccy.upper()
    if ccy not in statement_fx.CHOICES:
        raise _bad(f"Choose a currency: {', '.join(statement_fx.CHOICES)}.")
    out = statement_filings.attach(financials(symbol, statement, period, source, limit), C._syms(symbol, 1)[0])
    return out if ccy == "reported" else statement_fx.convert(out, ccy, _starts(out["results"], out["period"]), _fx_kind)


def static_sources(params=None):
    p = params or {}
    sym = str(p.get("symbol") or "AAPL").upper()
    src = str(p.get("source") or "auto").lower()
    return ([YAHOO_SRC] if src == "yfinance" or (src != "sec" and C.non_us_listing(sym)) else [SEC_SRC]) + statement_fx.static_sources(p.get("currency"))
