"""CFTC positioning by type of trader: one keyless Socrata engine for every market the cards show.

/x/tff_positions  Traders in Financial Futures: dealers, asset managers and leveraged funds by contract. Net contracts, net as a
                  percent of open interest, the change over a week and where net/OI stands in its own 3 and 5 years.
/x/disagg_positions  Disaggregated Commitments of Traders: managed money, producers and swap dealers by energy, metal and farm contract.
/x/cot_history    The three groups' net position as a percent of open interest, report by report, for one contract of either report.

Datasets: futures only and futures + options combined are separate datasets with separate caches, never mixed in one answer.
One request per dataset brings every curated contract (keyed by CFTC contract market code, never by name: the CFTC renames
contracts) since HISTORY_YEARS ago, so all cards on a basis share it. Reports are dated by the position date and are not
evenly spaced (weekly until 8 December 2026, twice a week from the 14th): changes and windows go by calendar date,
never by a number of rows.
"""

from __future__ import annotations

import datetime as dt
import urllib.parse
from bisect import bisect_right
from typing import NamedTuple

import composite as C

URL = "https://publicreporting.cftc.gov/resource/{ds}.json"
TTL = 3 * 3600
HISTORY_YEARS = 10
LIMIT = 50000
WEEK_TOLERANCE = 1          # days around "7 days earlier" (a holiday moves a Tuesday report to Monday)
MAX_GAP = 21                # days between two reports above which a line is broken
MIN_READINGS = 0.9          # of the weeks in a percentile window


class Trader(NamedTuple):
    key: str
    label: str
    long: str
    short: str


class Report(NamedTuple):
    name: str
    traders: tuple[Trader, ...]
    datasets: dict[str, tuple[str, str]]        # basis -> (Socrata dataset id, page on publicreporting.cftc.gov)


class Market(NamedTuple):
    code: str
    label: str
    group: str


BASES = {"futures": "Futures only", "combined": "Futures + options"}
BASIS_OPTIONS = [{"label": v, "value": k} for k, v in BASES.items()]
REPORTS = {
    "tff": Report("Traders in Financial Futures", (
        Trader("lev", "Leveraged funds", "lev_money_positions_long", "lev_money_positions_short"),
        Trader("am", "Asset managers", "asset_mgr_positions_long", "asset_mgr_positions_short"),
        Trader("dealer", "Dealers", "dealer_positions_long_all", "dealer_positions_short_all"),
    ), {"futures": ("gpe5-46if", "TFF-Futures-Only"), "combined": ("yw9f-hn96", "TFF-Combined")}),
    # the CFTC's own field names: swap dealers' shorts are "swap__positions", producers have no "_all"
    "disagg": Report("Disaggregated Commitments of Traders", (
        Trader("mm", "Managed money", "m_money_positions_long_all", "m_money_positions_short_all"),
        Trader("prod", "Producers and merchants", "prod_merc_positions_long", "prod_merc_positions_short"),
        Trader("swap", "Swap dealers", "swap_positions_long_all", "swap__positions_short_all"),
    ), {"futures": ("72hh-3qpy", "Disaggregated-Futures-Only"), "combined": ("kh3c-gbw2", "Disaggregated-Combined")}),
}
GROUPS = {"rates": ("Rates", "tff"), "equity": ("Equity indices", "tff"), "fx": ("Currencies", "tff"), "crypto": ("CME crypto", "tff"),
          "energy": ("Energy", "disagg"), "metals": ("Metals", "disagg"), "agri": ("Agriculture", "disagg")}
# what the cards leave out, said on them: by market group, or by contract code where only that contract is concerned
SCOPE = {
    "fx": "CME contracts against the U.S. dollar: long = long the named currency. Spot, forwards and swaps traded over the counter, most of the "
          "currency market, are outside this report.",
    "crypto": "CME cash-settled bitcoin (5 BTC) and ether (50 ETH) contracts. The CFTC reports micro contracts, other coins and other U.S. venues "
              "(Coinbase Derivatives among them) separately: they are not shown here. Spot, ETFs and offshore exchanges are outside this report.",
    "067651": "WTI crude is NYMEX's physically delivered contract (067651). The CFTC reports ICE's WTI contract separately: it is not shown here.",
    "023651": "Natural gas is NYMEX's physically delivered Henry Hub contract (023651) only. The CFTC reports cash-settled Henry Hub contracts, on ICE "
              "(LD1, a large market of its own) and NYMEX, separately: they are not shown here, and a group's net position there can be the opposite.",
}
UST_CONTRACTS = (("042601", "2-year"), ("044601", "5-year"), ("043602", "10-year"), ("043607", "Ultra 10Y"),
                 ("020601", "30Y bond"), ("020604", "Ultra bond"))
MARKETS = (
    Market("134741", "SOFR 3-month", "rates"),
    *(Market(code, {"2-year": "2Y T-note", "5-year": "5Y T-note", "10-year": "10Y T-note", "Ultra 10Y": "Ultra 10Y T-note",
                    "30Y bond": "30Y T-bond", "Ultra bond": "Ultra T-bond"}[name], "rates") for code, name in UST_CONTRACTS),
    Market("13874A", "E-mini S&P 500", "equity"),
    Market("209742", "E-mini Nasdaq-100", "equity"),
    Market("239742", "E-mini Russell 2000", "equity"),
    Market("099741", "Euro", "fx"),
    Market("097741", "Japanese yen", "fx"),
    Market("096742", "British pound", "fx"),
    Market("090741", "Canadian dollar", "fx"),
    Market("232741", "Australian dollar", "fx"),
    Market("092741", "Swiss franc", "fx"),
    Market("095741", "Mexican peso", "fx"),
    Market("133741", "CME bitcoin", "crypto"),
    Market("146021", "CME ether", "crypto"),
    Market("067651", "WTI crude", "energy"),
    Market("023651", "Natural gas (Henry Hub)", "energy"),
    Market("111659", "RBOB gasoline", "energy"),
    Market("022651", "Heating oil (ULSD)", "energy"),
    Market("088691", "Gold", "metals"),
    Market("084691", "Silver", "metals"),
    Market("085692", "Copper", "metals"),
    Market("002602", "Corn", "agri"),
    Market("005602", "Soybeans", "agri"),
    Market("001602", "Wheat (Chicago SRW)", "agri"),
    Market("057642", "Live cattle", "agri"),
)
BY_CODE = {m.code: m for m in MARKETS}
CODE_OPTIONS = [{"label": f"{m.label} ({m.code})", "value": m.code} for m in MARKETS]
RANGES = ["1Y", "3Y", "5Y", "10Y"]


def group_options(report):
    return [{"label": "All markets", "value": "all"}] + [{"label": v[0], "value": k} for k, v in GROUPS.items() if v[1] == report]


def report_of(code):
    return GROUPS[BY_CODE[code].group][1]


def markets(report, group="all"):
    return [m for m in MARKETS if GROUPS[m.group][1] == report and group in ("all", m.group)]


def scope_notes(codes):
    keys = {k for c in codes for k in (c, BY_CODE[c].group)}
    return [text for k, text in SCOPE.items() if k in keys]


def source(report, basis):
    rep = REPORTS[report]
    ds, page = rep.datasets[basis]
    return C.src("CFTC", f"{rep.name}, {BASES[basis].lower()} (positions on the report date)",
                 f"https://publicreporting.cftc.gov/Commitments-of-Traders/{page}/{ds}")


# ---------------------------------------------------------------- the engine: rows of one dataset, by contract
def _get_json(url, timeout=30):
    return C.fetch(url, parse="json", timeout=timeout)


def _side(v, oi, blanked, day):
    """One side of a group's position in contracts; a figure no report can hold (below 0, above open interest) is left blank."""
    v = C.num(v)
    if v is None or (v >= 0 and (oi is None or v <= oi)):
        return v
    if day not in blanked:
        blanked.append(day)
    return None


def _is_day(text):
    try:
        return bool(dt.date.fromisoformat(text))
    except ValueError:
        return False


def _missing(code):
    return f"CFTC {BY_CODE[code].label} ({code})"


def _load(report, basis, start):
    rep = REPORTS[report]
    codes = [m.code for m in markets(report)]
    fields = [f for t in rep.traders for f in (t.long, t.short)]
    q = {"$select": ",".join(["report_date_as_yyyy_mm_dd", "cftc_contract_market_code", "open_interest_all", *fields]),
         "$where": "cftc_contract_market_code in({}) AND report_date_as_yyyy_mm_dd >= '{}'".format(",".join(f"'{c}'" for c in codes), start),
         "$order": "report_date_as_yyyy_mm_dd", "$limit": str(LIMIT)}
    j = _get_json(URL.format(ds=rep.datasets[basis][0]) + "?" + urllib.parse.urlencode(q))
    if not isinstance(j, list) or not j:
        raise C.CompositeError(f"The CFTC sent no {rep.name} rows.", kind="upstream")
    if len(j) >= LIMIT:
        raise C.CompositeError(f"The CFTC sent only part of its {rep.name} rows.", kind="upstream")
    by, blanked = {c: {} for c in codes}, {c: [] for c in codes}
    for r in j:
        code, day = str(r.get("cftc_contract_market_code") or "").strip(), str(r.get("report_date_as_yyyy_mm_dd") or "")[:10]
        if code not in by or not _is_day(day):
            continue
        oi = C.num(r.get("open_interest_all"))
        oi = oi if oi is not None and oi > 0 else None
        by[code][day] = [day, oi, *(_side(r.get(f), oi, blanked[code], day) for f in fields)]
    C.note_partial([_missing(c) for c in codes if not by[c]])         # never saved as a complete answer
    return {"rows": {c: [rows[d] for d in sorted(rows)] for c, rows in by.items() if rows}, "blanked": {c: d for c, d in blanked.items() if d}}


def history(report, basis, codes, today=None):
    """{code: [[report date, open interest, long, short of each group in REPORTS order], ...]}, oldest first, for these contracts.
    Blanked figures and missing contracts are noted for these contracts only: the saved answer is shared with cards on other markets."""
    if isinstance(today, str):
        if not _is_day(today[:10]):
            raise C.CompositeError("Give the date as YYYY-MM-DD.", kind="input", status=400)
        today = dt.date.fromisoformat(today[:10])
    today = today or dt.date.today()
    start = f"{today.year - HISTORY_YEARS - 1}-01-01"
    name = C.disk_name(f"cftc_{report}_{basis}_", ",".join([start, *(m.code for m in markets(report))]))
    missing = []
    token = C._PARTIAL_NOTES.set(missing)
    try:
        got = C.cached_disk(name, TTL, lambda: _load(report, basis, start))
    finally:
        C._PARTIAL_NOTES.reset(token)
    C.note_partial([m for m in missing if m in {_missing(c) for c in codes}])
    bad = [f"{BY_CODE[c].label} {d}" for c in codes for d in got["blanked"].get(c, ())]
    if bad:
        C.note_blank(f"Positions below zero or above open interest left blank: {', '.join(bad[:3])}"
                     + (f" and {len(bad) - 3} more reports" if len(bad) > 3 else "") + ".")
    return {c: got["rows"][c] for c in codes if c in got["rows"]}


# ---------------------------------------------------------------- the figures
def nets(rows, i):
    """[(date, net contracts or None, net as % of open interest or None)] of trader group i."""
    out = []
    for r in rows:
        oi, lo, sh = r[1], r[2 + 2 * i], r[3 + 2 * i]
        net = None if lo is None or sh is None else lo - sh
        out.append((r[0], net, None if net is None or oi is None else net / oi * 100))
    return out


def week_before(dates):
    """Index of the report 7 days (give or take one) before the last one, the newer of two equally near; or None."""
    if not dates:
        return None
    days = [dt.date.fromisoformat(d) for d in dates]
    want = days[-1] - dt.timedelta(days=7)
    i = bisect_right(days, want)
    near = min((j for j in (i, i - 1) if 0 <= j < len(days) - 1), key=lambda j: abs((days[j] - want).days), default=None)
    return near if near is not None and abs((days[near] - want).days) <= WEEK_TOLERANCE else None


def percentile(points, years):
    """Share (%) of the weekly readings of the last `years` years, latest included, at or below the latest one.

    points: [(date, value or None)]. One reading per calendar week, its last: two reports a week must not count double.
    None when the latest is blank, or when the history does not cover the window."""
    if not points or points[-1][1] is None:
        return None
    last = dt.date.fromisoformat(points[-1][0])
    start = C.minus_months(last, 12 * years)
    seen = [(dt.date.fromisoformat(d), v) for d, v in points if v is not None]
    if (seen[0][0] - start).days > 7:
        return None
    weeks = {d.isocalendar()[:2]: v for d, v in seen if d > start}
    if len(weeks) < MIN_READINGS * (last - start).days / 7:
        return None
    return round(100 * sum(v <= points[-1][1] for v in weeks.values()) / len(weeks), 1)


def position(rows, i):
    """The latest figures of trader group i for one contract."""
    pts = nets(rows, i)
    _, net, pct = pts[-1]
    j = week_before([p[0] for p in pts])
    was_net, was_pct = pts[j][1:] if j is not None else (None, None)
    shares = [(d, p) for d, _, p in pts]
    return {"net": None if net is None else int(net), "pct_oi": None if pct is None else round(pct, 2),
            "chg_1w": None if net is None or was_net is None else int(net - was_net),
            "chg_1w_pp": None if pct is None or was_pct is None else round(pct - was_pct, 2),
            "pctl_3y": percentile(shares, 3), "pctl_5y": percentile(shares, 5)}


# ---------------------------------------------------------------- the views
def _choice(value, options, what):
    v = str(value or "").strip()
    v = v if v in options else v.lower() if v.lower() in options else v.upper()
    if v not in options:
        raise C.CompositeError(f"Choose {what}: {', '.join(options)}.", kind="input", status=400)
    return v


def _table(report, group, basis, today):
    rep = REPORTS[report]
    group = _choice(group or "all", [o["value"] for o in group_options(report)], "a market group")
    basis = _choice(basis or "futures", list(BASES), "a basis")
    data = history(report, basis, [m.code for m in markets(report, group)], today)
    out = []
    for m in markets(report, group):
        rows = data.get(m.code)
        if not rows:
            continue
        j = week_before([r[0] for r in rows])
        row = {"contract": m.label, "group": GROUPS[m.group][0], "code": m.code, "report_date": rows[-1][0],
               "week_ago": rows[j][0] if j is not None else None, "oi": None if rows[-1][1] is None else int(rows[-1][1])}
        for i, t in enumerate(rep.traders):
            row.update({f"{t.key}_{k}": v for k, v in position(rows, i).items()})
        out.append(row)
    if not out:
        raise C.CompositeError(f"The CFTC sent no {rep.name} rows for these contracts.", kind="upstream")
    as_of = max(r["report_date"] for r in out)
    old = [f"{r['contract']} ({r['report_date']})" for r in out if r["report_date"] != as_of]
    anchors = sorted({r["week_ago"] for r in out if r["week_ago"] and r["report_date"] == as_of})
    notes = [f"Net = long - short contracts; spread positions are in neither side. {BASES[basis]}; the other basis is a separate CFTC report.",
             (f"1W changes from the report of {', '.join(anchors)}. " if anchors else "")
             + "A 1W change needs a report 6 to 8 days earlier; blank without one.",
             "% of open interest also moves with open interest itself, which moves around contract rolls: read it beside the net change.",
             "Percentile: share of the last 3 or 5 years' weekly net/OI readings at or below the latest (near 100 = most net long, "
             "near 0 = most net short). Blank when the contract's history is shorter."]
    notes.append("Selected contracts: the CFTC reports more markets than are listed here.")
    notes += scope_notes([r["code"] for r in out])
    if old:
        notes.append(f"Not in the {as_of} report, last report shown: {', '.join(old)}.")
    return {"results": out, "sources": [source(report, basis)], "as_of": as_of, "group": group, "basis": basis, "notes": notes,
            "convention": f"{rep.name}, {BASES[basis].lower()}: contracts; % of open interest = (long - short) / open interest x 100"}


def tff_positions(group="all", basis="futures", today=None):
    """Dealers, asset managers and leveraged funds by financial futures contract, latest report."""
    return _table("tff", group, basis, today)


def disagg_positions(group="all", basis="futures", today=None):
    """Managed money, producers and swap dealers by commodity futures contract, latest report."""
    return _table("disagg", group, basis, today)


def cot_history(code="13874A", basis="futures", range="3Y", today=None):
    """Net position as a percent of open interest by trader group for one contract, report by report."""
    code = _choice(code or "13874A", list(BY_CODE), "a contract code")
    basis = _choice(basis or "futures", list(BASES), "a basis")
    rng = _choice(range or "3Y", RANGES, "a range")
    report, m = report_of(code), BY_CODE[code]
    rep = REPORTS[report]
    rows = history(report, basis, [code], today).get(code)
    if not rows:
        raise C.CompositeError(f"The CFTC sent no {rep.name} rows for {m.label} ({code}).", kind="upstream")
    last = rows[-1]
    since = C.horizon_date(dt.date.fromisoformat(last[0]), rng).isoformat()
    traces, summary = [], {}
    for i, t in enumerate(rep.traders):
        now = summary[t.key] = position(rows, i)
        x, y = [], []
        for d, _, pct in (p for p in nets(rows, i) if p[0] >= since):
            if x and (dt.date.fromisoformat(d) - dt.date.fromisoformat(x[-1])).days > MAX_GAP:
                x.append(d)
                y.append(None)
            x.append(d)
            y.append(None if pct is None else round(pct, 2))
        shown = "" if now["pct_oi"] is None else f"  {now['pct_oi']:+.{1 if abs(now['pct_oi']) >= 0.1 else 2}f}%"
        traces.append({"type": "scatter", "mode": "lines", "name": t.label + shown, "x": x, "y": y, "connectgaps": False,
                       "line": {"width": 1.6, "color": C.PALETTE[i]}, "hovertemplate": "%{y:+.1f}%<extra>" + t.label + "</extra>"})
    lay = C._layout(True)
    lay["yaxis"].update(ticksuffix="%", zeroline=True, zerolinecolor=C.INK["muted"], zerolinewidth=1,
                        title={"text": "net, % of open interest", "font": {"size": 10}})
    drawn = [v for tr in traces for v in tr["y"] if v is not None] + [0]
    room = max(max(drawn) - min(drawn), 1) * 0.05
    lay["yaxis"]["range"] = [min(drawn) - 4 * room, max(drawn) + room]          # the note below the lines, not across them
    ranks = [f"{t.label} {now['pctl_3y']:.0f}" for t in rep.traders if (now := summary[t.key])["pctl_3y"] is not None]
    lay["annotations"] = [C._note(f"{m.label} · {BASES[basis].lower()} · report date {last[0]}" + (f" · 3Y percentile: {', '.join(ranks)}" if ranks else ""))]
    return {"data": traces, "layout": lay, "sources": [source(report, basis)], "as_of": last[0], "code": code, "contract": m.label,
            "basis": basis, "summary": {"open_interest": None if last[1] is None else int(last[1]), **summary},
            "notes": ["Net = long - short contracts; spread positions are in neither side. Below zero = net short.",
                      "Percentile: share of the last 3 years' weekly readings at or below the latest.",
                      "The CFTC assigns each trader to one group and can move it: a sudden step in a group's line can be such a move, not a trade.",
                      *scope_notes([code])],
            "units": {"net": "contracts", "pct_oi": "%", "chg_1w": "contracts", "chg_1w_pp": "pp", "pctl_3y": "percentile", "pctl_5y": "percentile"},
            "convention": f"{rep.name}, {BASES[basis].lower()}: (long - short) / open interest x 100, by report date",
            "controls": {"freq": "semiweekly", "ranges": RANGES, "range": rng}}


# ---------------------------------------------------------------- sources without fetching (composite.static_sources)
def static_sources(name, params=None):
    p = params or {}
    basis = p.get("basis") if p.get("basis") in BASES else "futures"
    if name == "cot_history":
        code = str(p.get("code") or "13874A").upper()
        return [source(report_of(code) if code in BY_CODE else "tff", basis)]
    return [source("disagg" if name == "disagg_positions" else "tff", basis)]
