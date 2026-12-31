"""Off-exchange short volume and dark-pool volume (/x/short_volume), U.S. listings only, as charts with the daily close.

mode="daily"       FINRA Daily Reg SHO short sale volume: the consolidated NMS file (CNMSshvolYYYYMMDD.txt on FINRA's
                   public CDN, published ~6 PM ET) aggregates short and total volume reported to FINRA's trade reporting
                   facilities (TRF/ORF) per symbol per day. Per day: short % = 100 x short / total; the 20-day average
                   is the mean of the last 20 published days' short % (fewer at the start of the files read).
                   Each completed day's file is saved parsed in local/cache/regsho_YYYYMMDD.json; a day without a file
                   (weekend, holiday, today before publication: HTTP 404) is skipped and never saved; a day that failed
                   upstream makes the answer partial (held a minute, never saved).
mode="weekly_ats"  FINRA OTC Transparency weekly share volume by symbol, ATS (dark pools) and non-ATS OTC, through the
                   backend's equity/darkpool/otc (provider finra), by the week ending Friday; FINRA publishes it with a
                   2-4 week lag."""

from __future__ import annotations

import datetime as dt
import json
import time

import composite as C

MODES = ("daily", "weekly_ats")
RANGES = {"1M": 1, "3M": 3, "6M": 6, "1Y": 12}
WEEKLY_RANGES = ("3M", "6M", "1Y")
DEFAULT_RANGE = {"daily": "3M", "weekly_ats": "1Y"}
ROLL = 20                                   # days in the rolling short % average
WARMUP_DAYS = 31                            # calendar days read before the range so its first 20-day average is full
CDN = "https://cdn.finra.org/equity/regsho/daily/CNMSshvol{}.txt"
DAY_TTL = 400 * 86400                       # a completed day's file does not change
VIEW_TTL = 3600
WORKERS = 4
TIERS = ("T1", "T2", "OTCE")                # FINRA OTC tiers: S&P 500 / Russell 1000 names, other NMS stocks, OTC equities

DAILY_NOTE = ("Daily off-exchange (TRF/ORF) short & total volume aggregate from FINRA Reg SHO (~6 PM ET); includes "
              "market-maker/liquidity-provider short sales, not net directional short positioning or intraday dark-pool prints.")
WEEKLY_NOTE = ("Weekly off-exchange ATS/OTC share volume aggregates (FINRA Transparency); published with a 2–4 week reporting "
               "lag, not intraday dark-pool prints or support levels.")

REGSHO_SRC = C.src("FINRA Reg SHO", "daily short sale volume file (consolidated NMS, off-exchange TRF/ORF trades), ~6 PM ET",
                   "https://www.finra.org/finra-data/browse-catalog/short-sale-volume-data/daily-short-sale-volume-files")
ATS_SRC = C.src("FINRA", "OTC Transparency weekly share volume by symbol, ATS and non-ATS OTC (2–4 week reporting lag)",
                "https://otctransparency.finra.org/otctransparency/")
YAHOO_SRC = C.src("Yahoo Finance", "daily closes", C.YAHOO_URL)


def _today():
    """The trading day in New York now (UTC-5: a day starts an hour late in summer, which is before any file appears)."""
    return (dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=5)).date()


def _bad(msg):
    return C.CompositeError(msg, kind="input", status=400)


# ---------------------------------------------------------------- the daily Reg SHO file
def parse(text):
    """{symbol: [short, short exempt, total]} from a Reg SHO file: Date|Symbol|ShortVolume|ShortExemptVolume|TotalVolume|Market.
    Volumes can be fractional (fractional-share prints); the header, malformed lines and the row-count trailer are skipped."""
    out = {}
    for line in str(text or "").splitlines():
        parts = [p.strip() for p in line.split("|")]
        if len(parts) < 5 or not (len(parts[0]) == 8 and parts[0].isdigit()):
            continue
        sym = parts[1].upper()
        short, exempt, total = C.num(parts[2]), C.num(parts[3]), C.num(parts[4])
        if not sym or short is None or total is None or short < 0 or total < 0:
            continue
        out[sym] = [short, exempt, total]
    return out


def complete(text):
    """A whole file ends with its row-count trailer (a bare integer line); a cut-off download does not."""
    lines = [ln.strip() for ln in str(text or "").splitlines() if ln.strip()]
    return bool(lines) and lines[-1].isdigit() and len(lines) > 1


def _path(day):
    return C.CACHE_DIR / f"regsho_{day:%Y%m%d}.json"


def _saved(day):
    try:
        saved = json.loads(_path(day).read_text(encoding="utf-8"))
        if time.time() - float(saved["t"]) < DAY_TTL and isinstance(saved["v"], dict):
            return saved["v"]
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def _day(day):
    """The day's {symbol: [short, exempt, total]}; None when FINRA has no file for it (weekend, holiday, not yet published).
    Only a whole file is saved; a cut-off one is used once and marked partial."""
    got = _saved(day)
    if got is not None:
        return got
    try:
        text = C.fetch(CDN.format(f"{day:%Y%m%d}"), provider="finra_cdn", parse="text")
    except C.CompositeError as e:
        if getattr(e, "http_status", None) not in (403, 404):
            raise
        return None                                     # no file that day: not an error, never saved
    rows = parse(text)
    if not rows:
        raise C.CompositeError(f"FINRA's Reg SHO file for {day.isoformat()} has no rows.", kind="upstream")
    if complete(text):
        C._write_json(_path(day), {"t": time.time(), "v": rows})
    else:
        C.note_partial([f"FINRA Reg SHO file {day.isoformat()} (cut off)"])
    return rows


def _keys(sym):
    s = sym.upper()
    return list(dict.fromkeys((s, s.replace("-", "."), s.replace("-", ""))))


def _closes(sym, start):
    """[(iso, close)] from Yahoo; a failure leaves the overlay out and marks the answer partial."""
    try:
        hist = C.history([sym], start)
    except C.CompositeError as e:
        C.partial_from(e, "Yahoo Finance daily closes")
        return []
    return sorted((str(d)[:10], c) for d, c in (hist.get(sym) or []) if C.num(c) is not None)


def rolling(rows):
    """short_pct_20d on each row: the mean of the last ROLL rows' short % (those with one)."""
    window = []
    for r in rows:
        window = (window + [r["short_pct"]])[-ROLL:]
        vals = [v for v in window if v is not None]
        r["short_pct_20d"] = sum(vals) / len(vals) if vals else None
    return rows


def _daily(sym, rng, today):
    start = C.minus_months(today, RANGES[rng])
    first = start - dt.timedelta(days=WARMUP_DAYS)
    days = [first + dt.timedelta(days=n) for n in range((today - first).days + 1)]
    days = [d for d in days if d.weekday() < 5]
    keys = _keys(sym)

    def one(d):
        try:
            m = _day(d)
        except C.CompositeError as e:
            C.partial_from(e, f"FINRA Reg SHO file {d.isoformat()}")
            return d, None, "failed"
        if m is None:
            return d, None, "none"
        return d, next((m[k] for k in keys if k in m), None), "ok"

    with C.cf.ThreadPoolExecutor(max_workers=WORKERS) as ex:
        got = list(ex.map(one, days))
    if not any(st == "ok" for _, _, st in got):
        if any(st == "failed" for _, _, st in got):
            raise C.CompositeError("FINRA's Reg SHO files did not answer just now.", kind="upstream")
        raise C.CompositeError("FINRA has published no Reg SHO file for these days.", kind="not_covered")
    rows = []
    for d, v, _ in got:
        if not v:
            continue
        short, exempt, total = (C.num(x) for x in (list(v) + [None, None, None])[:3])
        if short is None or total is None:
            continue
        rows.append({"date": d.isoformat(), "short_volume": short, "short_exempt_volume": exempt, "total_volume": total,
                     "non_short_volume": max(0.0, total - short),
                     "short_pct": 100.0 * short / total if total > 0 else None})
    rows = [r for r in rolling(rows) if r["date"] >= start.isoformat()]
    if not rows:
        raise C.CompositeError(f"FINRA's Reg SHO files list no off-exchange short volume for {sym}.", kind="not_covered")
    closes = _closes(sym, start)
    cmap = dict(closes)
    for r in rows:
        r["close"] = cmap.get(r["date"])
    have_px = any(r["close"] is not None for r in rows)
    return _daily_answer(sym, rng, rows, have_px)


def _daily_answer(sym, rng, rows, have_px):
    x = [r["date"] for r in rows]
    last = rows[-1]
    traces = [
        {"type": "bar", "name": "Short volume", "x": x, "y": [r["short_volume"] for r in rows], "yaxis": "y",
         "marker": {"color": C.DOWN}, "opacity": 0.85, "hovertemplate": "%{y:,.0f}<extra>short volume</extra>"},
        {"type": "bar", "name": "Non-short volume", "x": x, "y": [r["non_short_volume"] for r in rows], "yaxis": "y",
         "marker": {"color": C.PALETTE[0]}, "opacity": 0.55, "hovertemplate": "%{y:,.0f}<extra>non-short volume</extra>"},
        {"type": "scatter", "mode": "markers", "name": "Short % of volume" + (f"  {last['short_pct']:.1f}%" if last["short_pct"] is not None else ""),
         "x": x, "y": [r["short_pct"] for r in rows], "yaxis": "y2", "marker": {"size": 4, "color": C.PALETTE[1]}, "opacity": 0.55,
         "hovertemplate": "%{y:.1f}%<extra>short %</extra>"},
        {"type": "scatter", "mode": "lines", "name": "Short % (20-day avg)" + (f"  {last['short_pct_20d']:.1f}%" if last["short_pct_20d"] is not None else ""),
         "x": x, "y": [r["short_pct_20d"] for r in rows], "yaxis": "y2", "line": {"width": 2, "color": C.PALETTE[1]},     # the days and their average are one measure: one colour, dots and a line
         "hovertemplate": "%{y:.1f}%<extra>20-day avg</extra>"},
    ]
    if have_px:
        traces.append({"type": "scatter", "mode": "lines", "name": "Close", "x": x, "y": [r["close"] for r in rows], "yaxis": "y3",
                       "connectgaps": True, "line": {"width": 1.5, "color": C.INK["text2"]}, "hovertemplate": "%{y:,.2f}<extra>close</extra>"})
    lay = _two_panel("off-exchange shares", "short % of volume", "%")
    lay["annotations"] = [C._note(f"{sym} · FINRA Reg SHO, off-exchange (TRF/ORF) only · to {last['date']}")]
    conv = ("FINRA Reg SHO daily short sale volume, off-exchange (TRF/ORF) trades only, in shares; short % = short / total "
            f"off-exchange volume; 20-day average of the daily short %; close in USD (Yahoo Finance). {DAILY_NOTE}")
    return {"data": traces, "layout": lay, "results": rows, "as_of": last["date"], "currency": "USD",
            "sources": [REGSHO_SRC] + ([YAHOO_SRC] if have_px else []), "convention": conv, "units": "shares; short % in percent",
            "notes": [DAILY_NOTE], "mode": "daily",
            "controls": {"freq": "daily", "ranges": list(RANGES), "range": rng}}


def _two_panel(vol_title, top_title, top_suffix):
    """Volume bars below; the top panel on y2 with the close on its own right-hand axis (y3)."""
    lay = C._layout(True, barmode="stack", bargap=0.15)
    lay["margin"] = dict(lay["margin"], r=56)
    base = {k: v for k, v in lay["yaxis"].items()}
    lay["yaxis"] = dict(base, domain=[0.0, 0.38], title={"text": vol_title, "font": {"size": 10}})
    lay["yaxis2"] = dict(base, domain=[0.46, 1.0], anchor="x", title={"text": top_title, "font": {"size": 10}})
    if top_suffix:
        lay["yaxis2"]["ticksuffix"] = top_suffix
    lay["yaxis3"] = {"overlaying": "y2", "side": "right", "anchor": "x", "showgrid": False, "zeroline": False, "automargin": True,
                     "title": {"text": "close (USD)", "font": {"size": 10}}}
    return lay


# ---------------------------------------------------------------- weekly ATS / non-ATS OTC volume
def _otc(sym, ats):
    """The backend's FINRA weekly rows for one symbol, the first tier that has any ([] when none does)."""
    for tier in TIERS:
        try:
            rows = C.api(C.V5, "equity/darkpool/otc", provider="finra", symbol=sym, is_ats="true" if ats else "false", tier=tier)
        except C.CompositeError as e:
            if C.kind_of(e) not in ("not_covered", "input"):
                raise
            rows = []
        rows = [r for r in (rows or []) if isinstance(r, dict)]
        if rows:
            return rows
    return []


def _weeks(rows):
    """{week ending Friday (ISO): shares} summed over the rows of each week."""
    out = {}
    for r in rows:
        try:
            start = dt.date.fromisoformat(str(r.get("week_start_date") or "")[:10])
        except ValueError:
            continue
        q = C.num(r.get("share_quantity"))
        if q is None:
            continue
        end = (start + dt.timedelta(days=4 - start.weekday())).isoformat() if start.weekday() <= 4 else start.isoformat()
        out[end] = out.get(end, 0.0) + q
    return out


def _weekly(sym, rng, today):
    start = C.minus_months(today, RANGES[rng])
    ats = _weeks(_otc(sym, True))
    try:
        otc = _weeks(_otc(sym, False))
    except C.CompositeError as e:
        C.partial_from(e, "FINRA non-ATS OTC weekly volume")
        otc = None
    weeks = sorted(w for w in set(ats) | set(otc or {}) if w >= start.isoformat())
    if not weeks:
        raise C.CompositeError(f"FINRA reports no ATS or OTC weekly volume for {sym} in this range.", kind="not_covered")
    closes = _closes(sym, start)
    rows = []
    for w in weeks:
        a, o = ats.get(w), (otc or {}).get(w)
        rows.append({"week_ending": w, "ats_shares": a, "otc_shares": o,
                     "total_shares": (a or 0.0) + (o or 0.0) if (a is not None or o is not None) else None,
                     "close": C._at_or_before(closes, w) if closes else None})
    have_px = any(r["close"] is not None for r in rows)
    x = [r["week_ending"] for r in rows]
    traces = [{"type": "bar", "name": "ATS (dark pool)", "x": x, "y": [r["ats_shares"] for r in rows], "yaxis": "y",
               "marker": {"color": C.PALETTE[0]}, "hovertemplate": "%{y:,.0f}<extra>ATS shares</extra>"}]
    if otc is not None:
        traces.append({"type": "bar", "name": "Non-ATS OTC", "x": x, "y": [r["otc_shares"] for r in rows], "yaxis": "y",
                       "marker": {"color": C.PALETTE[1]}, "opacity": 0.7, "hovertemplate": "%{y:,.0f}<extra>non-ATS OTC shares</extra>"})
    if have_px:
        traces.append({"type": "scatter", "mode": "lines+markers", "name": "Close", "x": x, "y": [r["close"] for r in rows], "yaxis": "y2",
                       "connectgaps": True, "line": {"width": 1.5, "color": C.INK["text2"]}, "marker": {"size": 4},
                       "hovertemplate": "%{y:,.2f}<extra>close (week's last)</extra>"})
    lay = C._layout(True, barmode="stack", bargap=0.2)
    lay["margin"] = dict(lay["margin"], r=56)
    lay["yaxis"]["title"] = {"text": "shares per week", "font": {"size": 10}}
    if have_px:
        lay["yaxis2"] = {"overlaying": "y", "side": "right", "showgrid": False, "zeroline": False, "automargin": True,
                         "title": {"text": "close (USD)", "font": {"size": 10}}}
    lay["annotations"] = [C._note(f"{sym} · FINRA weekly ATS/OTC, 2–4 week reporting lag · week ending {rows[-1]['week_ending']}")]
    conv = ("FINRA OTC Transparency weekly share volume by week ending Friday: ATS (alternative trading systems) and non-ATS OTC, "
            f"in shares; close = Yahoo Finance close on or before the Friday, USD. {WEEKLY_NOTE}")
    return {"data": traces, "layout": lay, "results": rows, "as_of": rows[-1]["week_ending"], "currency": "USD",
            "sources": [ATS_SRC] + ([YAHOO_SRC] if have_px else []), "convention": conv, "units": "shares per week",
            "notes": [WEEKLY_NOTE], "mode": "weekly_ats",
            "controls": {"freq": "weekly", "ranges": list(WEEKLY_RANGES), "range": rng}}


# ---------------------------------------------------------------- the view
def short_volume(symbol="AAPL", mode="daily", range=None):
    """Daily FINRA Reg SHO short volume (mode=daily) or weekly FINRA ATS / OTC volume (mode=weekly_ats), with the close."""
    sym = (C._syms(symbol, 1) or [""])[0]
    if not sym:
        raise _bad("Enter a ticker.")
    mode = str(mode or "daily").strip().lower()
    if mode not in MODES:
        raise _bad(f"Choose a mode: {', '.join(MODES)}.")
    rng = str(range or DEFAULT_RANGE[mode]).strip().upper()
    if rng not in RANGES:
        raise _bad(f"Choose a range: {', '.join(RANGES)}.")
    C.us_only(sym, "FINRA off-exchange & short volume")
    today = _today()
    build = _daily if mode == "daily" else _weekly
    return C.cache(("short_volume", sym, mode, rng, today.isoformat()), VIEW_TTL, lambda: build(sym, rng, today))


def static_sources(params=None):
    p = params or {}
    return [ATS_SRC if str(p.get("mode") or "daily").lower() == "weekly_ats" else REGSHO_SRC, YAHOO_SRC]
