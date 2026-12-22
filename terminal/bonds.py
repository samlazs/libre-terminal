"""Corporate bond lookup from FINRA TRACE (HANDOFF P3-1): a company's bonds with the last reported sale.

Data: `fixedincome/corporate/bond_prices` (provider finra), filtered server side by issuer name or CUSIP. FINRA facts
(probed, HANDOFF P3-1): issuer names are abbreviated ("FORD MTR CO DEL") and matched by substring; an empty answer is
HTTP 204; a last-sale yield of 999999.99 is a placeholder (shown blank); medium-term-note programmes appear inside the
issuer name. A company (ticker or name) is resolved to FINRA's name by trying its SEC legal name in FINRA's
abbreviations, then shorter forms; results are kept only where the tried words appear as whole words.
Conventions: coupon and yield in percent; price per 100 of par; `yield` is FINRA's reported last-sale yield (yield to
worst on callable bonds), `ytm` / `ytc` / `ytw` are computed here from the last-sale price (the call at par on FINRA's first
call date); dates are TRACE dates. Last-sale data, not live quotes. Units per column: composite.core.contract.COLUMNS.
"""

import bisect
import datetime as dt
import re
from zoneinfo import ZoneInfo

import bond_math as BM
import composite as C

STALE_TRADE_DAYS = 45
YIELD_PLACEHOLDER = 999999
FINRA_URL = "https://www.finra.org/finra-data/fixed-income"
SOURCE_FINRA = C.src("FINRA", "TRACE corporate bonds: last reported sale (price, yield, date), ratings", FINRA_URL)
SOURCE_SEC = C.src("SEC", "company name for the issuer lookup (company search)", "https://www.sec.gov/edgar/search/")
DELAYED = "TRACE last-sale data, not live quotes"
SOURCE_PAR = C.src("FRED", "H.15 Treasury constant maturities (par curve) for the nominal YTM spread", "https://www.federalreserve.gov/releases/h15/")
# FINRA's abbreviations of common words in issuer names (as seen in TRACE: FORD MTR CO, BANK AMER CORP)
ABBREV = {"MOTOR": "MTR", "MOTORS": "MTRS", "AMERICA": "AMER", "AMERICAN": "AMERN", "CREDIT": "CR", "CORPORATION": "CORP",
          "COMPANY": "CO", "INTERNATIONAL": "INTL", "FINANCIAL": "FINL", "HOLDINGS": "HLDGS", "HOLDING": "HLDG",
          "INDUSTRIES": "INDS", "MANAGEMENT": "MGMT", "SERVICES": "SVCS", "ELECTRIC": "ELEC", "RESOURCES": "RES",
          "PETROLEUM": "PETE", "PHARMACEUTICALS": "PHARMACEUTICALS", "COMMUNICATIONS": "COMMUNICATIONS", "LIMITED": "LTD",
          "INCORPORATED": "INC", "GROUP": "GROUP", "NATIONAL": "NATL", "SYSTEMS": "SYS", "TECHNOLOGIES": "TECHNOLOGIES"}
SUFFIX = {"INC", "CORP", "CO", "LTD", "PLC", "LLC", "LP", "SA", "NV", "AG", "SE", "DEL", "THE"}
STOP = {"OF", "THE", "AND", "&"}
GENERIC = {"BANK", "FIRST", "AMERICAN", "AMERN", "GENERAL", "UNITED", "NATIONAL", "NATL", "INTERNATIONAL", "INTL", "GLOBAL",
           "CAPITAL", "ENERGY", "FINANCIAL", "FINL", "HEALTH", "TRUST", "NEW", "WESTERN", "SOUTHERN", "NORTHERN", "EASTERN"}
_CUSIP_VAL = {**{str(i): i for i in range(10)}, **{chr(65 + i): 10 + i for i in range(26)}, "*": 36, "@": 37, "#": 38}


def cusip_ok(s):
    """True for a 9-character CUSIP whose check digit is right (modulus 10, double-add-double)."""
    s = str(s or "").strip().upper()
    if len(s) != 9 or not s[8].isdigit() or any(ch not in _CUSIP_VAL for ch in s[:8]):
        return False
    total = 0
    for i, ch in enumerate(s[:8]):
        v = _CUSIP_VAL[ch] * (2 if i % 2 else 1)
        total += v // 10 + v % 10
    return (10 - total % 10) % 10 == int(s[8])


def clean(name):
    """Upper case, state tags such as /DE/ and punctuation removed: 'Bank of America Corp /DE/' -> 'BANK OF AMERICA CORP'."""
    s = re.sub(r"/[A-Z]{2,3}/", " ", str(name or "").upper())
    s = re.sub(r"[^A-Z0-9& ]", " ", s)
    return " ".join(s.split())


def candidates(name):
    """Issuer-name substrings to try, most specific first: FINRA abbreviations of the full name, the name as given, the
    name without legal suffixes, the first two words, and the first word unless it is generic ('BANK')."""
    words = clean(name).split()
    if not words:
        return []
    abbr = [ABBREV.get(w, w) for w in words if w not in STOP]
    core = [w for w in abbr if w not in SUFFIX] or abbr
    out = [" ".join(abbr), " ".join(words), " ".join(core), " ".join(core[:2])]
    if len(core[0]) >= 3 and core[0] not in GENERIC:
        out.append(core[0])
    return [c for c in dict.fromkeys(out) if c]


def whole_words(issuer, cand):
    """Every word of the tried name appears as a whole word in the issuer name (FORD matches FORD MTR CO DEL, not FORDHAM)."""
    iss = clean(issuer)
    return all(re.search(r"(?<![A-Z0-9&])" + re.escape(w) + r"(?![A-Z0-9&])", iss) for w in cand.split())


def _prices(**params):
    key = ("finra_bonds",) + tuple(sorted(params.items()))
    return C.cached(key, 900, lambda: C.api(C.V5, "fixedincome/corporate/bond_prices", provider="finra", **params) or [])


def _sec_name(symbol):
    """SEC company name for an exact ticker match, else None."""
    sym = symbol.upper()
    rows = C.cached(("sec_search", sym), 86400, lambda: C.api(C.V5, "equity/search", provider="sec", query=sym) or [])
    return next((r.get("name") for r in rows if str(r.get("symbol") or "").upper() == sym), None)


def resolve(company="", issuer="", cusip=""):
    """(rows, how) for the lookup: a CUSIP, an exact FINRA issuer name, or a company resolved through its SEC name."""
    company = str(company or "").strip()
    if cusip or cusip_ok(company):
        cu = (cusip or company).strip().upper()
        rows = _prices(cusip=cu)
        if not rows:
            raise C.CompositeError(f"No TRACE bond with CUSIP {cu} (an equity CUSIP has no bond prices).")
        return rows, f"CUSIP {cu}"
    if issuer:
        iss = clean(issuer)
        return [r for r in _prices(issuer_name=iss) if whole_words(r.get("issuer_name"), iss)], f"FINRA issuer name containing '{iss}'"
    if not company:
        raise C.CompositeError("Type a ticker, a company name, a FINRA issuer name or a CUSIP.")
    name = _sec_name(company) if re.fullmatch(r"[A-Za-z][A-Za-z0-9.\-]{0,6}", company) else None
    for cand in candidates(name or company):
        rows = [r for r in _prices(issuer_name=cand) if whole_words(r.get("issuer_name"), cand)]
        if rows:
            return rows, f"{company.upper()}" + (f" ({name})" if name else "") + f" -> FINRA issuer names containing '{cand}'"
    raise C.CompositeError(f"No TRACE bonds found for {company}" + (f" ({name})" if name else "") + ". Try the FINRA issuer name (for example FORD MTR CO DEL) or a CUSIP.")


def _yield(v):
    return None if not isinstance(v, (int, float)) or v >= YIELD_PLACEHOLDER else round(float(v), 3)


def _rating(r):
    m, s = r.get("moodys_rating"), r.get("sp_rating")
    return " / ".join(x or "-" for x in (m, s)) if (m or s) else None


def special(r):
    """MTN programme, convertible or perpetual: hidden by default (their yields do not sit on the issuer's curve)."""
    text = f"{r.get('issuer_name') or ''} {r.get('issue_description') or ''} {r.get('security_description') or ''}".upper()
    return bool(re.search(r"\bMTN\b|MEDIUM[- ]TERM|\bMTNS\b", text)) or bool(r.get("is_convertible")) or bool(r.get("is_perpetual")) or not r.get("maturity_date")


def select(rows, all_types=False, include_old=False, today=None):
    """(kept rows as table rows sorted by maturity, hidden counts {kind: n})."""
    today = today or dt.date.today()
    cutoff = (today - dt.timedelta(days=STALE_TRADE_DAYS)).isoformat()
    out, hidden = [], {"special": 0, "old": 0}
    for r in rows:
        if not all_types and special(r):
            hidden["special"] += 1
            continue
        last = str(r.get("last_trade_date") or "")[:10]
        if not include_old and (not last or last < cutoff):
            hidden["old"] += 1
            continue
        call = str(r.get("call_date") or "")[:10] or None
        out.append({"issuer": r.get("issuer_name"), "coupon": r.get("coupon_rate"), "maturity": str(r.get("maturity_date") or "")[:10] or None,
                    "rating": _rating(r), "price": r.get("price"), "yield": _yield(r.get("last_sale_yield")), "last_trade": last or None,
                    "callable": ("yes, from " + call if call else "yes") if r.get("is_callable") else "no", "grade": r.get("grade"),
                    "call_date": call if r.get("is_callable") else None,
                    "cusip": r.get("cusip"), "special": "yes" if special(r) else None,
                    "coupon_type": r.get("coupon_type"), "is_144a": "yes" if r.get("is_144a") else "no",
                    "price_chg": r.get("price_change"), "isin": BM.isin_us(r.get("cusip")),
                    "moodys_date": str(r.get("moodys_rating_date") or "")[:10] or None, "sp_date": str(r.get("sp_rating_date") or "")[:10] or None})
    out.sort(key=lambda x: (x["maturity"] or "9999", x["coupon"] or 0))
    return out, hidden


_CALL_FROM = re.compile(r"from (\d{4}-\d{2}-\d{2})")
CALL_PRICE = 100.0            # FINRA gives the first call date but no call price: a call at par is assumed (and said)


def _dirty_to(y, coupon, settle, maturity, redeem_on, redeem_at=CALL_PRICE):
    """Dirty price per 100 par at yield y (decimal) for a bond redeemed at `redeem_at` on `redeem_on` (a call date on or
    before maturity): the coupons on the bond's own schedule up to that date, then the redemption plus the coupon accrued
    since the last coupon. Same conventions as bond_math.price (semiannual, 30/360)."""
    prev, dates = BM.schedule(settle, maturity)
    c, v, pv, last = coupon / 2, 1 + y / 2, 0.0, prev
    for d in dates:
        if d > redeem_on:
            break
        pv += c / v ** (BM.d360(settle, d) / 180)
        last = d
    accrued = c * BM.d360(last, redeem_on) / 180 if redeem_on > last else 0.0
    return pv + (redeem_at + accrued) / v ** (BM.d360(settle, redeem_on) / 180)


def yield_to_call(clean, coupon, settle, maturity, call_on):
    """Yield to a call at CALL_PRICE on `call_on` (decimal) from a clean price, by bisection; None when no root."""
    if not clean or clean <= 0 or not (settle < call_on <= maturity):
        return None
    _, acc = BM.price(0.05, coupon, settle, maturity)
    target = clean + acc
    f = lambda y: _dirty_to(y, coupon, settle, maturity, call_on) - target  # noqa: E731
    lo, hi = -1.9, 50.0         # wide: a call weeks away can carry a yield of several hundred percent (or far below zero)
    if f(lo) * f(hi) > 0:
        return None
    for _ in range(300):
        mid = (lo + hi) / 2
        if f(lo) * f(mid) <= 0:
            hi = mid
        else:
            lo = mid
        if hi - lo < 1e-12:
            break
    return (lo + hi) / 2


def _call_date(r):
    raw = str(r.get("call_date") or "").strip()[:10]
    if raw:
        try:
            return dt.date.fromisoformat(raw)
        except ValueError:
            pass
    m = _CALL_FROM.search(str(r.get("call_date") or r.get("callable") or ""))
    try:
        return dt.date.fromisoformat(m.group(1)) if m else None
    except ValueError:
        return None


def _worst(r, y, settle, mat):
    """(ytc, ytw, basis) for one bond at our yield to maturity y (decimal): a bullet's worst is its maturity; a callable's,
    the lower of the yield to maturity and the yield to its first call at CALL_PRICE (an earlier call date is never worse
    for a constant call price at par: premium bonds are worst at the first call, discount bonds at maturity)."""
    if r.get("callable", "no") == "no":
        return None, round(y * 100, 3), "to maturity (not callable)"
    call_on = _call_date(r)
    if call_on is None:
        return None, None, "not computed: callable with no call date from FINRA"
    if call_on <= settle:
        return None, None, f"not computed: callable since {call_on.isoformat()} (no call schedule from FINRA)"
    if call_on >= mat:
        return None, round(y * 100, 3), "to maturity (call date at maturity)"
    yc = yield_to_call(float(r["price"]), float(r["coupon"]), settle, mat, call_on)
    if yc is None:
        return None, None, "not computed: no yield to call"
    at = f"{call_on.isoformat()} call at {CALL_PRICE:g}"
    if yc <= y:
        return round(yc * 100, 3), round(yc * 100, 3), f"to the {at}"
    return round(yc * 100, 3), round(y * 100, 3), f"to maturity (below the yield to the {at})"


def _tenor(years):
    return f"{round(years * 12)}M" if years < 1 else f"{years:g}Y"


def enrich(rows, curve=None):
    """Our own yield to maturity from the last-sale price (semiannual 30/360, settled on the last trade date), the yield
    to the first call (at par) and to worst for callables, modified duration, convexity, DV01 (per 100 par) to maturity,
    the nearest on-the-run Treasury tenor (for reference) and the G-spread: our YTM minus the Fed's par curve (H.15
    constant maturities) of the last trade date (or the latest day before it) linearly interpolated at the remaining
    maturity (benchmark_yield). Fixed-rate bonds only. FINRA's own last-sale `yield` is kept as reported."""
    days = sorted(curve or {})
    for r in rows:
        r.update({"ytm": None, "ytc": None, "ytw": None, "ytw_basis": None, "mod_duration": None, "convexity": None, "dv01": None,
                  "g_spread": None, "g_basis": None, "benchmark": None, "benchmark_yield": None, "benchmark_date": None, "risk_basis": None})
        try:
            mat, settle = dt.date.fromisoformat(r["maturity"]), dt.date.fromisoformat(r["last_trade"])
        except (TypeError, ValueError):
            continue
        left = BM.years_between(settle, mat)
        bench = BM.benchmark_tenor(left)
        r["benchmark"] = f"{bench}Y" if bench else None
        if not str(r.get("coupon_type") or "").startswith("Fixed") or not isinstance(r.get("price"), (int, float)) or not isinstance(r.get("coupon"), (int, float)):
            r["risk_basis"] = "not fixed rate: not computed" if r.get("coupon_type") else None
            continue
        y = BM.ytm(float(r["price"]), float(r["coupon"]), settle, mat)
        if y is None:
            continue
        k = BM.risk(y, float(r["coupon"]), settle, mat)
        r.update({"ytm": round(y * 100, 3), "mod_duration": round(k["mod_duration"], 2), "convexity": round(k["convexity"], 1), "dv01": round(k["dv01"], 4),
                  "risk_basis": "to maturity; call ignored" if r.get("callable", "no") != "no" else "to maturity"})
        r["ytc"], r["ytw"], r["ytw_basis"] = _worst(r, y, settle, mat)
        i = bisect.bisect_right(days, r["last_trade"])
        if i and (settle - dt.date.fromisoformat(days[i - 1])).days <= 7:
            pts = sorted(curve[days[i - 1]])
            g = BM.interp(pts, left)                          # linear between the two par tenors around the maturity
            if g is not None:
                r["benchmark_date"] = days[i - 1]
                r["benchmark_yield"] = round(g, 3)
                r["g_spread"] = round((y * 100 - g) * 100, 1)
                r["g_basis"] = ("interpolated at the maturity" if pts[0][0] <= left <= pts[-1][0] else
                                f"vs the {_tenor(pts[-1][0])} yield: the maturity is beyond the curve (not extrapolated)" if left > pts[-1][0] else
                                f"vs the {_tenor(pts[0][0])} yield: the maturity is inside the shortest tenor (not extrapolated)")
                if r["benchmark_date"] != r["last_trade"]:
                    r["g_basis"] += f" · earlier benchmark {r['benchmark_date']} vs trade {r['last_trade']}"
    return rows


def _par_curve():
    try:
        return C._src_fred_us()
    except C.CompositeError as e:
        C.partial_from(e, "U.S. Treasury par curve (FRED)")
        return {}


def _flag(v):
    return str(v or "").strip().lower() in ("1", "true", "yes", "on", "show")


def _hidden_text(hidden):
    parts = ([f"{hidden['special']} MTN / convertible / perpetual"] if hidden["special"] else []) + \
            ([f"{hidden['old']} not traded in {STALE_TRADE_DAYS} days"] if hidden["old"] else [])
    return ("hidden: " + ", ".join(parts)) if parts else ""


def lookup(company="AAPL", issuer="", cusip="", all_types="no", include_old="no", today=None, **_):
    """Table: one row per bond with the last reported sale."""
    C.us_only(company, "FINRA TRACE")
    rows, how = resolve(company, issuer, cusip)
    kept, hidden = select(rows, _flag(all_types), _flag(include_old), today)
    if not kept:
        raise C.CompositeError(f"{how}: {len(rows)} bonds, none shown ({_hidden_text(hidden)}). Use the toggles to show them.")
    enrich(kept, _par_curve())
    return {"results": kept, "sources": [SOURCE_FINRA, SOURCE_SEC, SOURCE_PAR], "delayed": DELAYED,
            "convention": "Nominal YTM Spread (ignores call optionality), bp vs Treasury par yield. "
                          "Last-sale analytics use trade-date settlement. See benchmark and trade dates."}


def curve(company="AAPL", issuer="", cusip="", all_types="no", include_old="no", today=None, **_):
    """Chart: last-sale yield against maturity, one colour per issuer name."""
    C.us_only(company, "FINRA TRACE")
    rows, how = resolve(company, issuer, cusip)
    kept, hidden = select(rows, _flag(all_types), _flag(include_old), today)
    pts = [r for r in kept if r["yield"] is not None and r["maturity"]]
    if not pts:
        raise C.CompositeError(f"{how}: no bond with a last-sale yield to plot ({_hidden_text(hidden) or 'yields blank'}).")
    by = {}
    for r in pts:
        by.setdefault(r["issuer"], []).append(r)
    traces = []
    for i, (iss, rs) in enumerate(sorted(by.items(), key=lambda kv: -len(kv[1]))[:8]):
        traces.append({"type": "scatter", "mode": "markers", "name": f"{iss} ({len(rs)})", "x": [r["maturity"] for r in rs], "y": [r["yield"] for r in rs],
                       "marker": {"size": 8, "color": C.PALETTE[i % len(C.PALETTE)]},
                       "text": [f"{r['coupon']}% {r['maturity']} · price {r['price']} · last trade {r['last_trade']} · {r['cusip']}" for r in rs],
                       "customdata": [r["cusip"] for r in rs],
                       "hovertemplate": "%{y:.2f}%<br>%{text}<extra></extra>"})
    lay = C._layout(len(traces) > 1)
    lay["hovermode"] = "closest"
    lay["meta"] = {"clickParam": "cusip"}                  # a click on a point loads that bond's history (widgets.js)
    lay["yaxis"]["ticksuffix"] = "%"
    lay["yaxis"]["title"] = {"text": "last-sale yield", "font": {"size": 10}}      # yield to worst on callables: the card's description and table say so
    note = "x: maturity · click a point for its history" + (" · " + _hidden_text(hidden) if _hidden_text(hidden) else "")
    lay["annotations"] = [C._note(note)]
    # dated by the newest last sale shown (the chart's x values are maturities, not observation dates)
    return {"data": traces, "layout": lay, "sources": [SOURCE_FINRA, SOURCE_SEC], "delayed": DELAYED, "results": pts, "convention": note,
            "as_of": C.newest_date(r["last_trade"] for r in pts)}


# ---------------------------------------------------------------- bond pricer (Stage 3 item 4)
def _num_in(v, what, lo, hi):
    """A typed price or yield; blank is None. Text that is no number, or one no bond has, is refused, never ignored.
    A comma is read only between thousands: 1,5 could be 1.5 or 15, so it is refused."""
    text = str(v if v is not None else "").strip().removesuffix("%").strip()
    if not text:
        return None
    if re.fullmatch(r"[+-]?[1-9]\d{0,2}(,\d{3})+(\.\d*)?", text):
        text = text.replace(",", "")
    try:
        n = float(text)
    except ValueError:
        n = float("nan")
    if not lo <= n <= hi:                        # also refuses nan and inf
        raise C.CompositeError(f"Type the {what} as a number from {lo:g} to {hi:g}, with a point for decimals.", kind="input")
    return n


def _good_friday(year):
    """Two days before Gregorian Easter (Meeus/Jones/Butcher)."""
    a = year % 19
    b, c = divmod(year, 100)
    h = (19 * a + b - b // 4 - (b - (b + 8) // 25 + 1) // 3 + 15) % 30
    k = (32 + 2 * (b % 4) + 2 * (c // 4) - h - c % 4) % 7
    month, day = divmod(h + k - 7 * ((a + 11 * h + 22 * k) // 451) + 114, 31)
    return dt.date(year, month, day + 1) - dt.timedelta(days=2)


def _settlement_day(day):
    """Regular US corporate settlement calendar: market and bank closures, excluding unscheduled events."""
    if day.weekday() >= 5 or day == _good_friday(day.year):
        return False
    # Monday holidays plus the fourth Thursday of November.
    m, d = day.month, day.day
    if day.weekday() == 0 and ((m in (1, 2) and 15 <= d <= 21) or (m == 5 and d >= 25)
                               or (m == 9 and d <= 7) or (m == 10 and 8 <= d <= 14)):
        return False
    if m == 11 and day.weekday() == 3 and 22 <= d <= 28:
        return False
    # No preceding Friday closure for a Saturday New Year or bank-only Veterans Day.
    for month, date in ((1, 1), (6, 19), (7, 4), (11, 11), (12, 25)):
        if m != month or (m == 6 and day.year < 2022):
            continue
        holiday = dt.date(day.year, month, date)
        if holiday.weekday() == 6:
            holiday += dt.timedelta(days=1)
        elif holiday.weekday() == 5 and m not in (1, 11):
            holiday -= dt.timedelta(days=1)
        if holiday == day:
            return False
    return True


def _settlement(today, override):
    value = str(override or "").strip()
    if value:
        try:
            chosen = dt.date.fromisoformat(value)
            if chosen.year >= 1900 and chosen.isoformat() == value and _settlement_day(chosen):
                return chosen
        except ValueError:
            pass
        raise C.CompositeError("Use a US business day for settlement (YYYY-MM-DD).", kind="input")
    if not isinstance(today, dt.date):
        raise C.CompositeError("Use the settlement field for a custom date.", kind="input")
    day = today + dt.timedelta(days=1)
    while not _settlement_day(day):
        day += dt.timedelta(days=1)
    return day


SHOCKS_BP = (-200, -100, -50, 50, 100, 200)


def pricer(cusip="", price="", ytm="", today=None, settlement="", **_):
    """Price <-> yield for one fixed-rate bond, settled T+1 by default, with its risk measures and the
    price after parallel yield moves (SHOCKS_BP). A move down that would take the yield below 0% is left blank and said."""
    cu = str(cusip or "").strip().upper()
    if not cu:
        raise C.CompositeError("Click a bond's CUSIP in the table or the curve above (or type a CUSIP in the settings).")
    if not cusip_ok(cu):                         # an ISIN or a typo: TRACE knows 9-character CUSIPs with a valid check digit
        raise C.CompositeError(f"Enter a 9-character CUSIP with a valid check digit ('{cu[:20]}' is not one; TRACE covers U.S. bonds).", kind="input")
    settle = _settlement(today or dt.datetime.now(ZoneInfo("America/New_York")).date(), settlement)
    rows = _prices(cusip=cu)
    if not rows:
        raise C.CompositeError(f"No TRACE bond with CUSIP {cu}.")
    r = rows[0]
    if r.get("cusip") and str(r["cusip"]).strip().upper() != cu:
        raise C.CompositeError(f"TRACE returned a different security for {cu}.", kind="upstream")
    coupon, mat = r.get("coupon_rate"), str(r.get("maturity_date") or "")[:10]
    if not str(r.get("coupon_type") or "").startswith("Fixed") or not isinstance(coupon, (int, float)) or not mat:
        raise C.CompositeError(f"{cu} is {r.get('coupon_type') or 'not a plain fixed-rate bond'}: the pricer handles fixed-rate bonds only.")
    mat = dt.date.fromisoformat(mat)
    if mat <= settle:
        raise C.CompositeError(f"Settlement {settle} must be before {cu} matures on {mat}.", kind="input")
    basis = "override" if str(settlement or "").strip() else "T+1, regular US business days"
    y_in, p_in = _num_in(ytm, "yield (%)", -50, 200), _num_in(price, "clean price", 0.01, 10000)
    _, acc = BM.price(0.05, coupon, settle, mat)
    if y_in is not None:
        y, how = y_in / 100, f"from the yield typed ({y_in:.3f}%)"
        clean = BM.price(y, coupon, settle, mat)[0] - acc
    else:
        clean = p_in if p_in is not None else r.get("price")
        how = "from the price typed" if p_in is not None else f"from the last TRACE sale price ({str(r.get('last_trade_date') or '')[:10]})"
        if not isinstance(clean, (int, float)):
            raise C.CompositeError(f"{cu} has no last-sale price: type a price or a yield.")
        y = BM.ytm(float(clean), coupon, settle, mat)
        if y is None:
            raise C.CompositeError(f"No yield solves price {clean} for {cu}.", kind="input" if p_in is not None else None)
    k = BM.risk(y, coupon, settle, mat)
    shown = round(y, 5) + 0.0                        # to 0.001%: a solved 0% can be a hair below, which is not a negative yield
    left = BM.years_between(settle, mat)
    call = " · **callable: computed to maturity, call ignored**" if r.get("is_callable") else ""
    md = [f"### {r.get('issuer_name')} {coupon:g}% {mat.isoformat()}  `{cu}`",
          f"Settlement {settle.isoformat()} ({basis}) · {left:.2f} years to maturity · semiannual, 30/360, per 100 par · {how}{call}", "",
          "| Measure | Value |", "|---|---:|",
          f"| Clean price | {clean:,.3f} |", f"| Accrued interest | {acc:,.4f} |", f"| Dirty price | {clean + acc:,.3f} |",
          f"| Yield to maturity | {shown * 100:.3f}% |", f"| Modified duration | {k['mod_duration']:.2f} |", f"| Convexity | {k['convexity']:.1f} |",
          f"| DV01 (per 100 par) | {k['dv01']:.4f} |", "", "| Yield move | Yield | Clean price | Change |", "|---:|---:|---:|---:|"]
    below = []
    for bp in SHOCKS_BP:
        moved = round(y + bp / 10000, 5) + 0.0       # to 0.001%, as shown: a yield that reads 2.000% less 200 bp is 0%, not below it
        if bp < 0 and moved < 0:
            below.append(f"{bp:+d}")
            md.append(f"| {bp:+d} bp | below 0% | – | – |")
            continue
        p = BM.price(y + bp / 10000, coupon, settle, mat)[0] - acc
        md.append(f"| {bp:+d} bp | {moved * 100:.3f}% | {p:,.3f} | {p - clean:+,.3f} |")
    if below and shown < 0:
        md += ["", "The yield is already below 0%: moves down show no price."]
    elif below:
        md += ["", f"{' and '.join(below) if len(below) < 3 else ', '.join(below)} bp would take the yield below 0%: no price shown."]
    out = {"content": "\n".join(md), "sources": [SOURCE_FINRA]}
    if y_in is None and p_in is None:
        out["as_of"] = str(r.get("last_trade_date") or "")[:10] or None
        out["delayed"] = DELAYED
    return out


# ---------------------------------------------------------------- debt maturity wall (latest 10-K)
WALL = [("LongTermDebtMaturitiesRepaymentsOfPrincipalInNextTwelveMonths", "Year 1"), ("LongTermDebtMaturitiesRepaymentsOfPrincipalInYearTwo", "Year 2"),
        ("LongTermDebtMaturitiesRepaymentsOfPrincipalInYearThree", "Year 3"), ("LongTermDebtMaturitiesRepaymentsOfPrincipalInYearFour", "Year 4"),
        ("LongTermDebtMaturitiesRepaymentsOfPrincipalInYearFive", "Year 5"), ("LongTermDebtMaturitiesRepaymentsOfPrincipalAfterYearFive", "After year 5")]


def _k10(rows):
    return [x for x in rows or [] if str(x.get("form") or "").startswith("10-K") and x.get("value") is not None]


def wall_points(facts):
    """{tag: [rows]} -> (period end, filed, cik, [(label, value or None)]) for the latest 10-K period of the first-year tag."""
    first = _k10(facts.get(WALL[0][0]))
    ends = sorted({str(x["period_ending"])[:10] for tag, _ in WALL for x in _k10(facts.get(tag))})
    if not ends:
        return None
    end = max(str(x["period_ending"])[:10] for x in first) if first else ends[-1]
    pts, filed, cik = [], "", None
    for tag, label in WALL:
        row = next((x for x in _k10(facts.get(tag)) if str(x["period_ending"])[:10] == end), None)
        pts.append((label, float(row["value"]) if row else None))
        if row:
            filed, cik = max(filed, str(row.get("reported_date") or "")[:10]), row.get("cik") or cik
    return end, filed, cik, pts


# Tagged in every 10-K balance sheet: says which fiscal year the company's latest 10-K covers
LATEST_10K_TAG = "Assets"


def latest_10k_filed(facts):
    """Filing date (YYYY-MM-DD) of the latest original 10-K (amendments left out) in the facts read for LATEST_10K_TAG, or
    None. The filing date, not the period: SEC's instantaneous facts can carry a 10-K's prior-year comparative (TTWO's
    10-K filed 2026-05-22 answers Assets as of 2025-03-31)."""
    dates = [str(x.get("reported_date") or "")[:10] for x in _k10((facts or {}).get(LATEST_10K_TAG))
             if not str(x.get("form") or "").upper().endswith("/A") and x.get("reported_date")]
    return max(dates) if dates else None


def wall_is_stale(filed, latest):
    """Is a maturity schedule from the 10-K filed on `filed` older than the latest 10-K (filed on `latest`)? More than 300
    days apart: a later annual report exists (10-Ks come once a year). TTWO 2026-12: schedule filed 2018-05-18, latest 10-K
    filed 2026-05-22 -> stale, never drawn as the years ahead."""
    import datetime as dt
    try:
        return (dt.date.fromisoformat(latest[:10]) - dt.date.fromisoformat(filed[:10])).days > 300
    except (TypeError, ValueError):
        return False


def _wall_sources(sym, cik=None):
    edgar = f"https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={cik or sym}"
    return [C.src("SEC", "XBRL LongTermDebtMaturitiesRepaymentsOfPrincipal... (latest 10-K)", edgar + "&type=10-K"),
            C.src("EDGAR 424B filings", "prospectus supplements of the issuer's bonds", edgar + "&type=424B")]


def maturity_wall(company="AAPL", **_):
    sym = str(company or "").strip().upper()
    C.us_only(sym, "SEC 10-K filings")
    if not re.fullmatch(r"[A-Z][A-Z0-9\-]{0,6}", sym):
        raise C.CompositeError("The debt maturity wall uses SEC 10-K figures: type the U.S. ticker of the issuer (for example AAPL, T, F).")

    def run():
        out, failed, first = {}, [], None
        for tag, _ in WALL + [(LATEST_10K_TAG, "")]:
            try:
                out[tag] = C.api(C.V5, "equity/compare/company_facts", provider="sec", symbol=sym, fact=tag, instantaneous="true") or []
            except C.CompositeError as e:
                if C.kind_of(e) in ("not_covered", "input"):
                    out[tag] = []                         # the company does not tag this year: a complete answer
                    continue
                failed.append(tag)
                first = first or e
        if failed and len([t for t in failed if t != LATEST_10K_TAG]) == len(WALL):
            raise first                                   # an SEC outage is never saved as "no maturities"
        return C.Partial(out, [f"SEC {t}" for t in failed]) if failed else out
    facts = C.cached_disk(C.disk_name("debtwall2_", sym), 12 * 3600, run)
    got = wall_points(facts)
    if not got:
        raise C.CompositeError(f"No debt maturity schedule in {sym}'s SEC filings (non-U.S. filers and companies that do not tag it have none).")
    end, filed, cik, pts = got
    latest = latest_10k_filed(facts)
    if latest and filed and wall_is_stale(filed, latest):
        raise C.CompositeError(f"{sym} last tagged its debt maturities in the 10-K for the fiscal year ended {end} (filed {filed}); its later "
                               f"10-Ks (latest filed {latest}) do not tag them, so there is no current maturity wall. The latest 10-K's debt "
                               "note has the schedule (filings: source menu).", kind="not_covered")
    fy = int(end[:4])
    xs = [f"{lab} (FY{fy + i + 1})" if i < 5 else f"{lab} (after FY{fy + 5})" for i, (lab, _) in enumerate(pts)]
    ys = [None if v is None else round(v / 1e9, 3) for _, v in pts]
    trace = {"type": "bar", "x": xs, "y": ys, "name": "Principal due, $bn", "marker": {"color": [C.PALETTE[0]] * 5 + [C.PALETTE[3]]},
             "text": ["–" if v is None else f"{v:,.1f}" for v in ys], "textposition": "outside", "hovertemplate": "%{x}: $%{y:,.2f}bn<extra></extra>"}
    lay = C._layout(False)
    lay["yaxis"]["tickprefix"] = "$"
    lay["yaxis"]["ticksuffix"] = "bn"
    total = sum(v for v in ys if v is not None)
    conv = (f"{sym} long-term debt principal by year due, 10-K for the fiscal year ended {end} (filed {filed}) · "
            f"${total:,.1f}bn in all · a blank bar = not tagged · filings: source menu")
    lay["annotations"] = [C._note(conv)]
    results = [{"bucket": b, "principal_bn": v} for b, v in zip(xs, ys)]
    return {"data": [trace], "layout": lay, "sources": _wall_sources(sym, cik), "results": results, "convention": conv,
            "as_of": end}                                 # the schedule is as of the 10-K's fiscal year end


def static_sources(name, p):
    if name == "bond_pricer":
        return [SOURCE_FINRA]
    return _wall_sources(str((p or {}).get("company") or "AAPL").upper())
