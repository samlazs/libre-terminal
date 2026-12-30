"""Central-bank policy rates and their history: BIS for about 40 banks, and for the Federal Reserve and the ECB their own
daily series, which are current where the BIS one runs about a week behind."""

from __future__ import annotations

import csv
import datetime as dt
import io

import composite as C

from ..core.contract import is_iso

ISO_NAMES = {
    "AR": "Argentina", "AU": "Australia", "BR": "Brazil", "CA": "Canada", "CH": "Switzerland", "CL": "Chile", "CN": "China", "CO": "Colombia", "CZ": "Czechia", "DK": "Denmark",
    "GB": "United Kingdom", "HK": "Hong Kong", "HU": "Hungary", "ID": "Indonesia", "IL": "Israel", "IN": "India", "IS": "Iceland", "JP": "Japan", "KR": "South Korea", "KW": "Kuwait",
    "MA": "Morocco", "MK": "North Macedonia", "MX": "Mexico", "MY": "Malaysia", "NO": "Norway", "NZ": "New Zealand", "PE": "Peru", "PH": "Philippines", "PL": "Poland", "RO": "Romania",
    "RS": "Serbia", "RU": "Russia", "SA": "Saudi Arabia", "SE": "Sweden", "TH": "Thailand", "TR": "Turkey", "US": "United States", "XM": "Euro area", "ZA": "South Africa",
}

POLICY_OPTIONS = [{"label": v, "value": k} for k, v in sorted(ISO_NAMES.items(), key=lambda x: x[1])]

EURO_MEMBERS = {"Austria", "Belgium", "Croatia", "Estonia", "Finland", "France", "Germany", "Greece", "Ireland", "Italy", "Latvia", "Lithuania", "Luxembourg",
                "Netherlands", "Portugal", "Slovak Republic", "Slovenia", "Spain"}

BIS_SOURCE = C.src("BIS", "Central bank policy rates (WS_CBPOL), daily where available, else month-end", "https://data.bis.org/topics/CBPOL")
FED_SOURCE = C.src("NY Fed", "Federal funds target range (its midpoint is the policy rate) and effective rate, by business day",
                   "https://www.newyorkfed.org/markets/reference-rates/effr")
ECB_SOURCE = C.src("ECB", "Deposit facility rate, daily (FM.D.U2.EUR.4F.KR.DFR.LEV)",
                   "https://data.ecb.europa.eu/data/datasets/FM/FM.D.U2.EUR.4F.KR.DFR.LEV")

FED_URL = "https://markets.newyorkfed.org/api/rates/unsecured/effr/search.json?startDate={start}&endDate={end}"
# D: the rate of each day. B: the days it changes, a decided change included before it takes effect.
ECB_URL = "https://data-api.ecb.europa.eu/service/data/FM/D+B.U2.EUR.4F.KR.DFR.LEV?startPeriod={start}&format=csvdata&detail=dataonly"
DAILY_WINDOW = 400                  # days of daily rates kept: a year back and the days around it


def _bis_rates(flow, start):
    """{iso2: [(period, rate), ...]} from the BIS central-bank policy-rate dataflow (M = monthly YYYY-MM, D = daily)."""
    url = f"https://stats.bis.org/api/v2/data/dataflow/BIS/WS_CBPOL/1.0/{flow}.?startPeriod={start}&format=csv&detail=dataonly"
    try:
        text = C._download(url, 60).decode("utf-8", "replace")      # certifi-verified, like every other download here
    except C.CompositeError:
        raise C.CompositeError("The BIS policy-rate service is not reachable right now.", kind="upstream") from None
    out = {}
    for row in csv.DictReader(io.StringIO(text)):
        v = C.num(row.get("OBS_VALUE"))
        area, per = row.get("REF_AREA"), row.get("TIME_PERIOD")
        if v is None or not area or not per:
            continue
        out.setdefault(area, []).append((per, v))
    if not out:
        raise C.CompositeError("BIS returned no readable policy-rate series. Try again later.", kind="upstream")
    for k in out:
        out[k].sort()
    return out


def _bis_policy():
    """{iso2: [(YYYY-MM, rate), ...]} monthly central-bank policy rates since 2000 (BIS, keyless): month-end values."""
    return C.cached_disk("bis_policy_v2", 6 * 3600, lambda: C._bis_rates("M", "2000-01"))


def _bis_policy_daily():
    """{iso2: [(YYYY-MM-DD, rate), ...]} daily policy rates over the last 400 days (BIS daily flow, 38 central banks,
    about a week behind): a decision taken this month shows here before the monthly flow has the month."""
    return C.cached_disk("bis_policy_daily_v2", 6 * 3600, lambda: C._bis_rates("D", (dt.date.today() - dt.timedelta(days=DAILY_WINDOW)).isoformat()))


def _fed_target():
    """{"pts": [[date, midpoint of the target range], ...], "note": ...} from the New York Fed's effective-rate file, which
    carries the range in force each business day. The BIS series for the U.S. is the same midpoint on the same days."""
    def run():
        today = C._today()
        j = C.fetch(FED_URL.format(start=today - dt.timedelta(days=DAILY_WINDOW), end=today), parse="json")
        rows, days = j.get("refRates") if isinstance(j, dict) else None, {}
        for r in rows if isinstance(rows, list) else []:
            if not isinstance(r, dict):
                continue
            lo, hi = C.num(r.get("targetRateFrom")), C.num(r.get("targetRateTo"))
            if is_iso(r.get("effectiveDate")) and lo is not None and hi is not None and lo <= hi:
                days[r["effectiveDate"][:10]] = (lo, hi, C.num(r.get("percentRate")))
        if not days:
            raise C.CompositeError("The New York Fed sent no federal funds target range.", kind="upstream")
        lo, hi, effective = days[max(days)]
        note = f"midpoint of the {lo:.2f}\u2013{hi:.2f}% target range" + (f"; effective rate {effective:.2f}%" if effective is not None else "")
        return {"pts": [[d, round((v[0] + v[1]) / 2, 4)] for d, v in sorted(days.items())], "note": note}
    return C.cached_disk("fed_target_daily", 3600, run)


def _ecb_dfr():
    """{"pts": [[date, deposit facility rate], ...], "changes": [[date, rate], ...]} from the ECB. Both reach past today:
    the reader keeps the days that have come (_policy_feeds)."""
    def run():
        text = C.fetch(ECB_URL.format(start=C._today() - dt.timedelta(days=DAILY_WINDOW)), parse="text")
        out = {"D": [], "B": []}
        try:
            for r in csv.DictReader(io.StringIO(text)):
                d, v = r.get("TIME_PERIOD"), C.num(r.get("OBS_VALUE"))
                if r.get("FREQ") in out and is_iso(d) and v is not None:
                    out[r["FREQ"]].append([d, v])
        except csv.Error:
            raise C.CompositeError("The ECB sent a deposit facility rate file that could not be read.", kind="upstream") from None
        if not out["D"]:
            raise C.CompositeError("The ECB sent no deposit facility rate.", kind="upstream")
        return {"pts": sorted(out["D"]), "changes": sorted(out["B"])}
    return C.cached_disk("ecb_dfr_daily", 6 * 3600, run)


# BIS area -> (loader, its source, the bank in a sentence)
OFFICIAL = {"US": (lambda: C._fed_target(), FED_SOURCE, "the New York Fed"), "XM": (lambda: C._ecb_dfr(), ECB_SOURCE, "the ECB")}


def _policy_feeds(codes=None, *, official_first=False):
    """(monthly, daily, meta). monthly and daily are the BIS series, except that in daily a bank of OFFICIAL has its own
    series when that is at least as recent. Both give the same rate on the same days, so nothing is spliced.
    A part that fails is noted or put in meta["gap"]; with neither BIS file nor an official series, the BIS error is raised.
    meta: {"src": {iso: source used}, "gap": {iso: bank whose own series is unavailable}, "note": {iso: what the rate is}}."""
    today = C._today().isoformat()
    cutoff = (C._today() - dt.timedelta(days=C.DAILY_POLICY_MAX_AGE)).isoformat()
    recent = (C._today() - dt.timedelta(days=14)).isoformat()
    ask_own = tuple(OFFICIAL) if codes is None else tuple(iso for iso in OFFICIAL if iso in codes)
    official_only = bool(official_first and codes and set(codes) <= set(OFFICIAL))
    meta = {"src": {}, "gap": {}, "note": {}}
    prefetched = {}
    if official_only:
        with C.cf.ThreadPoolExecutor(max_workers=max(1, len(ask_own))) as ex:
            jobs = {iso: ex.submit(C._collect, OFFICIAL[iso][0]) for iso in ask_own}
            for iso, job in jobs.items():
                try:
                    prefetched[iso] = (job.result(), None)
                except C.CompositeError as e:
                    prefetched[iso] = (None, e)
        fresh = {}
        for iso in ask_own:
            got, err = prefetched[iso]
            if err is not None or isinstance(got, C.Partial):
                break
            pts = [(d, v) for d, v in got["pts"] if d <= today]
            pts += [(d, v) for d, v in got.get("changes") or [] if pts and pts[-1][0] < d <= today]
            if not pts or pts[-1][0] < recent:
                break
            fresh[iso] = (got, pts)
        if len(fresh) == len(ask_own):
            daily = {}
            for iso, (got, pts) in fresh.items():
                _, source, _ = OFFICIAL[iso]
                got = C._serve(got)
                daily[iso], meta["src"][iso] = pts, source
                ahead = next(((d, v) for d, v in got.get("changes") or [] if d > today and v != pts[-1][1]), None)
                meta["note"][iso] = got.get("note") or "deposit facility rate" + (f"; {rate_text(ahead[1])}% from {ahead[0]}" if ahead else "")
            return {}, daily, meta

    with C.cf.ThreadPoolExecutor(max_workers=4) as ex:
        month = ex.submit(C._collect, C._bis_policy)
        day = ex.submit(C._collect, C._bis_policy_daily)
        own = {iso: ex.submit(C._collect, OFFICIAL[iso][0]) for iso in ask_own if iso not in prefetched}
    day_got, day_err = None, None
    try:
        day_got = day.result()
        daily = dict(day_got.value if isinstance(day_got, C.Partial) else day_got)
    except C.CompositeError as e:
        day_err, daily = e, {}
    for iso in ask_own:
        _, source, bank = OFFICIAL[iso]
        if iso in prefetched:
            got, err = prefetched[iso]
            if err is not None:
                meta["gap"][iso] = bank
                continue
        else:
            try:
                got = own[iso].result()
            except C.CompositeError:
                meta["gap"][iso] = bank                       # policy_sources says so on the views that show this bank
                continue
        saved = isinstance(got, C.Partial)                # a copy kept from before the bank stopped answering
        body = got.value if saved else got
        pts = [(d, v) for d, v in body["pts"] if d <= today]
        # a saved copy ends before a change it already names: the change applies from its day
        pts += [(d, v) for d, v in body.get("changes") or [] if pts and pts[-1][0] < d <= today]
        if not pts or pts[-1][0] < max(cutoff, daily[iso][-1][0] if daily.get(iso) else ""):
            if saved:
                meta["gap"][iso] = bank
            continue
        got = C._serve(got)                               # its "saved copy" notice only where the copy is used
        daily[iso], meta["src"][iso] = pts, source
        ahead = next(((d, v) for d, v in got.get("changes") or [] if d > today and v != pts[-1][1]), None)
        meta["note"][iso] = got.get("note") or "deposit facility rate" + (f"; {rate_text(ahead[1])}% from {ahead[0]}" if ahead else "")
    month_got, month_err = None, None
    try:
        month_got = month.result()
        monthly = month_got.value if isinstance(month_got, C.Partial) else month_got
    except C.CompositeError as e:
        if not daily:
            raise
        month_err, monthly = e, {}
    bis_codes = None if codes is None else [iso for iso in codes if iso not in meta["src"]]
    uses_bis_day = codes is None or bool(bis_codes)
    uses_bis_month = codes is None or not official_first or any(not (daily.get(iso) and daily[iso][-1][0] >= cutoff) for iso in bis_codes)
    if uses_bis_day:
        if day_err is not None:
            C.partial_from(day_err, "BIS daily policy rates")
        elif day_got is not None:
            C._serve(day_got)
    if uses_bis_month:
        if month_err is not None:
            C.partial_from(month_err, "BIS monthly policy rates")
        elif month_got is not None:
            C._serve(month_got)
    for label, used, err, got in (("daily", uses_bis_day, day_err, day_got), ("monthly", uses_bis_month, month_err, month_got)):
        if used and (err or isinstance(got, C.Partial)):
            meta.setdefault("bis_missing", []).append(label)
    return monthly, daily, meta


def policy_sources(meta, codes):
    """The sources of the policy rates shown for these BIS areas, noting a bank whose own series was replaced by the BIS one."""
    meta, codes = meta or {}, list(dict.fromkeys(codes))
    for iso in codes:
        bank = meta.get("gap", {}).get(iso)
        if bank:
            C.note_fallback(f"BIS policy rate for {'the United States' if iso == 'US' else 'the euro area'}",
                            f"{bank}'s own series is not available just now")
    own = meta.get("src", {})
    return ([BIS_SOURCE] if any(iso not in own for iso in codes) else []) + [own[iso] for iso in OFFICIAL if iso in codes and iso in own]


DAILY_POLICY_MAX_AGE = 120          # days: an older daily series is not used (the monthly one then speaks, labelled)


def rate_text(v):
    """A policy rate as every view writes it: two decimals, three where it has them (4.125, never 4.12 in one place and 4.13 in another)."""
    s = f"{v:.3f}"
    return s[:-1] if s.endswith("0") else s


def _policy_series(codes=None):
    """{iso2: [(date, rate), ...]}: the daily series where it is current, else the monthly one (month-end values).
    For views that show only the latest policy rate (Global Yields, Country Monitor, Policy Path). "__meta__" is for
    policy_sources: whose series each rate is. codes: the banks shown, so that no other bank's own series is waited for."""
    monthly, daily, meta = C._policy_feeds(codes, official_first=True)
    out = dict(monthly, __meta__=meta)
    cutoff = (C._today() - dt.timedelta(days=C.DAILY_POLICY_MAX_AGE)).isoformat()
    out.update({iso: s for iso, s in daily.items() if s and s[-1][0] >= cutoff})
    return out


def _policy_row(ser, monthly):
    """rate, as_of, 1-year change and last move from one series (daily or monthly, oldest first)."""
    last_p, last = ser[-1]
    prev_i = next((i for i in range(len(ser) - 2, -1, -1) if ser[i][1] != last), None)
    year_back = C.minus_months(dt.date.fromisoformat(last_p + "-01" if monthly else last_p), 12)
    year_ago = C._at_or_before(ser, year_back.strftime("%Y-%m") if monthly else year_back.isoformat())
    row = {"rate": last, "as_of": last_p, "chg_1y": round((last - year_ago) * 100) if year_ago is not None else None}
    if prev_i is not None:
        row["last_move_bp"] = round((last - ser[prev_i][1]) * 100)
        row["last_move"] = ser[prev_i + 1][0]
        row["previous"] = ser[prev_i][1]
    return row


def policy_rates(**_):
    """Central-bank policy rates by country with the latest move and 1-year change: from the daily series when it is
    current (a cut this month shows this month), else the month-end value, labelled as such."""
    data, daily, meta = C._policy_feeds()
    cutoff = (C._today() - dt.timedelta(days=C.DAILY_POLICY_MAX_AGE)).isoformat()
    rows = []
    for iso, name in ISO_NAMES.items():
        ser, dser = data.get(iso) or [], daily.get(iso) or []
        if dser and dser[-1][0] >= cutoff:
            row = C._policy_row(dser, monthly=False)
            if "last_move" not in row and ser:            # no change in the daily window: the move is older, take it from the months
                old = C._policy_row(ser, monthly=True)
                row.update({k: old[k] for k in ("last_move", "last_move_bp", "previous") if k in old and old["rate"] == row["rate"]})
            if iso in meta["note"]:
                row["note"] = meta["note"][iso]
        elif ser and ser[-1][0] >= C.minus_months(C._today(), 4).strftime("%Y-%m"):
            row = dict(C._policy_row(ser, monthly=True), note="month-end value")
        else:
            continue
        rows.append(dict({"country": name, "code": iso}, **row))
    us = next((r["rate"] for r in rows if r["code"] == "US"), None)
    if us is not None:
        for r in rows:                                    # carry against the dollar, the first thing an FX desk asks
            r["vs_us"] = round((r["rate"] - us) * 100, 1)      # a midpoint of 4.125 makes half basis points: -137.5, not -138
    rows.sort(key=lambda r: r["country"])
    return {"results": rows, "sources": C.policy_sources(meta, [r["code"] for r in rows])}


def _policy_history_points(ser, dser):
    """Month-end values (plotted at the month's first day, as before) followed by the daily values dated after the last
    month: the monthly flow lags a month, so a Bank of England move on 2026-11-05 (3.75 -> 4.00) was missing from the
    chart and its legend while the policy-rate table showed it (review F3)."""
    pts = [(p + "-01", v) for p, v in ser]
    last = ser[-1][0] if ser else ""
    return pts + [(d, v) for d, v in dser if d[:7] > last]


def policy_rate_history(central_bank="US,XM,GB,JP", start="2015", country=None, **kw):
    """Policy-rate history (step chart) for the selected central banks."""
    codes = [c.upper() for c in C._split(central_bank)][:8]
    if country:                                   # a dashboard country (e.g. "japan") overrides the list
        mapped = [C.COUNTRIES[c][3] for c in C._split(country) if c in C.COUNTRIES and C.COUNTRIES[c][3]]
        codes = mapped or codes
    codes = list(dict.fromkeys(codes))            # France and Germany both map to the euro area: one trace, not two
    data, daily, meta = C._policy_feeds(codes)
    start = C.range_start(kw.get("range"), start)[:7]
    traces, shown = [], []
    for i, iso in enumerate(codes):
        ser = C._policy_history_points([(p, v) for p, v in data.get(iso, []) if p >= start], [(d, v) for d, v in daily.get(iso) or [] if d[:7] >= start])
        if not ser:
            continue
        shown.append(iso)
        name = ISO_NAMES.get(iso, iso)
        traces.append({"type": "scatter", "mode": "lines", "name": f"{name}  {rate_text(ser[-1][1])}%" + (" midpoint" if iso == "US" else ""), "x": [p for p, _ in ser], "y": [v for _, v in ser],
                       "line": {"width": 2, "shape": "hv", "color": C.PALETTE[i % len(C.PALETTE)]}, "text": [rate_text(v) for _, v in ser], "hovertemplate": "%{text}%<extra>" + name + "</extra>"})
    unavailable = ", ".join(meta.get("bis_missing", []))
    if not traces:
        if unavailable:
            raise C.CompositeError(f"BIS {unavailable} policy rates did not answer for {', '.join(codes)}.", kind="upstream")
        raise C.CompositeError("No policy-rate history for: " + ", ".join(codes))
    lay = C._layout(len(traces) > 1)
    lay["yaxis"]["ticksuffix"] = "%"
    # BIS changes instrument with the ECB's framework: 4.25 (refinancing rate) to 3.50 (deposit rate) was a 25 bp cut
    notes = {"notes": ["Euro area: main refinancing rate before 2024-09-18, deposit facility rate since."]} if "XM" in shown and start <= "2024-09" else {}
    if unavailable:
        dates = ", ".join(f"{iso} {t['x'][-1] if daily.get(iso) else t['x'][-1][:7]}" for iso, t in zip(shown, traces))
        notes.setdefault("notes", []).append(f"BIS {unavailable} policy rates did not answer. Last observations: {dates}.")
    return {"data": traces, "layout": lay, **notes, "sources": C.uniq_sources([BIS_SOURCE] + C.policy_sources(meta, shown)), "controls": {"freq": "monthly", "ranges": C.MONTHLY_RANGES, "range": kw.get("range")}}
