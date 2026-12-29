"""Government debt and budget balance of 198 economies from the IMF's World Economic Outlook, history and projections.

/x/imf_fiscal  general government gross debt, or net lending (+) / borrowing (-), percent of GDP, by calendar year.

Read from the IMF's SDMX service rather than its DataMapper: the same figures (compared on 2026-12-22: no difference beyond
the DataMapper's rounding), answered in about a second, and with the latest year that is actual data for each economy, which
the DataMapper does not give. Years after it are IMF estimates or projections and are drawn dashed."""

from __future__ import annotations

import datetime as dt
import re
import xml.etree.ElementTree as ET

import composite as C

URL = "https://api.imf.org/external/sdmx/2.1/data/IMF.RES,WEO/.GGXWDG_NGDP+GGXCNL_NGDP.A"
TTL = 12 * 3600
SHORT_TTL = 600                     # a file without one of its usual economies is asked again after 10 minutes
MAX_LINES = 8
VIEWS = {"debt": "Gross debt", "balance": "Budget balance"}
CODES = {"GGXWDG_NGDP": "debt", "GGXCNL_NGDP": "balance"}
WHAT = {"debt": "gross debt", "balance": "budget balance"}
DEFAULT = "united_states,germany,japan,china"

# IMF code -> name: every economy with a debt or balance figure in the October 2026 edition, and the euro area (G163)
ECONOMIES = dict(row.split(" ", 1) for row in (
    "ABW Aruba|AFG Afghanistan|AGO Angola|ALB Albania|AND Andorra|ARE United Arab Emirates|ARG Argentina|ARM Armenia|ATG Antigua and Barbuda|"
    "AUS Australia|AUT Austria|AZE Azerbaijan|BDI Burundi|BEL Belgium|BEN Benin|BFA Burkina Faso|BGD Bangladesh|BGR Bulgaria|BHR Bahrain|"
    "BHS Bahamas|BIH Bosnia and Herzegovina|BLR Belarus|BLZ Belize|BOL Bolivia|BRA Brazil|BRB Barbados|BRN Brunei Darussalam|BTN Bhutan|"
    "BWA Botswana|CAF Central African Republic|CAN Canada|CHE Switzerland|CHL Chile|CHN China|CIV Côte d'Ivoire|CMR Cameroon|"
    "COD Congo, Democratic Republic|COG Congo, Republic|COL Colombia|COM Comoros|CPV Cabo Verde|CRI Costa Rica|CYP Cyprus|CZE Czechia|DEU Germany|"
    "DJI Djibouti|DMA Dominica|DNK Denmark|DOM Dominican Republic|DZA Algeria|ECU Ecuador|EGY Egypt|ERI Eritrea|ESP Spain|EST Estonia|"
    "ETH Ethiopia|FIN Finland|FJI Fiji|FRA France|FSM Micronesia|G163 Euro area|GAB Gabon|GBR United Kingdom|GEO Georgia|GHA Ghana|GIN Guinea|"
    "GMB Gambia|GNB Guinea-Bissau|GNQ Equatorial Guinea|GRC Greece|GRD Grenada|GTM Guatemala|GUY Guyana|HKG Hong Kong|HND Honduras|HRV Croatia|"
    "HTI Haiti|HUN Hungary|IDN Indonesia|IND India|IRL Ireland|IRN Iran|IRQ Iraq|ISL Iceland|ISR Israel|ITA Italy|JAM Jamaica|JOR Jordan|"
    "JPN Japan|KAZ Kazakhstan|KEN Kenya|KGZ Kyrgyz Republic|KHM Cambodia|KIR Kiribati|KNA Saint Kitts and Nevis|KOR South Korea|KOS Kosovo|"
    "KWT Kuwait|LAO Laos|LBN Lebanon|LBR Liberia|LBY Libya|LCA Saint Lucia|LIE Liechtenstein|LKA Sri Lanka|LSO Lesotho|LTU Lithuania|"
    "LUX Luxembourg|LVA Latvia|MAC Macao|MAR Morocco|MDA Moldova|MDG Madagascar|MDV Maldives|MEX Mexico|MHL Marshall Islands|MKD North Macedonia|"
    "MLI Mali|MLT Malta|MMR Myanmar|MNE Montenegro|MNG Mongolia|MOZ Mozambique|MRT Mauritania|MUS Mauritius|MWI Malawi|MYS Malaysia|NAM Namibia|"
    "NER Niger|NGA Nigeria|NIC Nicaragua|NLD Netherlands|NOR Norway|NPL Nepal|NRU Naoero|NZL New Zealand|OMN Oman|PAK Pakistan|PAN Panama|"
    "PER Peru|PHL Philippines|PLW Palau|PNG Papua New Guinea|POL Poland|PRI Puerto Rico|PRT Portugal|PRY Paraguay|QAT Qatar|ROU Romania|"
    "RUS Russia|RWA Rwanda|SAU Saudi Arabia|SDN Sudan|SEN Senegal|SGP Singapore|SLB Solomon Islands|SLE Sierra Leone|SLV El Salvador|"
    "SMR San Marino|SOM Somalia|SRB Serbia|SSD South Sudan|STP São Tomé and Príncipe|SUR Suriname|SVK Slovakia|SVN Slovenia|SWE Sweden|"
    "SWZ Eswatini|SYC Seychelles|SYR Syria|TCD Chad|TGO Togo|THA Thailand|TJK Tajikistan|TKM Turkmenistan|TLS Timor-Leste|TON Tonga|"
    "TTO Trinidad and Tobago|TUN Tunisia|TUR Turkey|TUV Tuvalu|TWN Taiwan|TZA Tanzania|UGA Uganda|UKR Ukraine|URY Uruguay|USA United States|"
    "UZB Uzbekistan|VCT Saint Vincent and the Grenadines|VEN Venezuela|VNM Vietnam|VUT Vanuatu|WBG West Bank and Gaza|WSM Samoa|YEM Yemen|"
    "ZAF South Africa|ZMB Zambia|ZWE Zimbabwe"
).split("|"))
KEYS = {name.lower().replace(" ", "_").replace(",", ""): iso for iso, name in ECONOMIES.items()}       # as the dashboards write a country
_ALIASES = {**KEYS, **{iso.lower(): iso for iso in ECONOMIES}, "us": "USA", "gb": "GBR", "ca": "CAN", "czech_republic": "CZE", "korea": "KOR",
            "slovak_republic": "SVK", "turkiye": "TUR", "russian_federation": "RUS", "macau": "MAC", "brunei": "BRN", "congo": "COG",
            "nauru": "NRU", "guinea_bissau": "GNB", "timor_leste": "TLS", "st._lucia": "LCA", "st._kitts_and_nevis": "KNA", "st._vincent_and_the_grenadines": "VCT"}
COUNTRY_OPTIONS = [{"label": ECONOMIES[iso], "value": key} for key, iso in sorted(KEYS.items())]
# the economies the file always holds: one of them missing means a file cut short, any other is not covered
COVERED = {"debt": frozenset(ECONOMIES) - {"MAC", "SOM", "VEN", "YEM"}, "balance": frozenset(ECONOMIES)}

SOURCE = C.src("IMF", "World Economic Outlook: general government gross debt (GGXWDG_NGDP) and net lending/borrowing (GGXCNL_NGDP), percent of GDP",
               "https://data.imf.org/en/datasets/IMF.RES:WEO")


def static_sources(name, params=None):
    return [SOURCE]


# ---------------------------------------------------------------- the file
_SECOND_YEAR = re.compile(r"asfollows:FY\(t-1/t\)=CY\(t\)")


def _last_actual(label, notes=""):
    """The last year of actual data from the IMF's label: 2025 -> 2025, anything unreadable None. A split fiscal year (FY2024/25)
    is filed under its second year where the IMF's methodology notes say FY(t-1/t) = CY(t), as for Pakistan, else under its first:
    FY(t/t+1) = CY(t), as for India; an average of two fiscal years (South Africa) is complete only up to the first; and where the
    notes do not say (Thailand), only the first is certainly actual."""
    m = re.fullmatch(r"(?:FY)?(\d{4})(/\d{2})?", str(label or "").strip())
    if not m:
        return None
    return int(m[1]) + bool(m[2] and _SECOND_YEAR.search(re.sub(r"\s", "", notes or "")))


def _read(text):
    """{"updated": date, "debt": {code: {"label", "last", "points": [[year, value], ...]}}, "balance": {...}} from the SDMX-ML file."""
    bad = C.CompositeError("The IMF World Economic Outlook file could not be read.", kind="upstream")
    try:
        root = ET.fromstring(text)
        updated = next(e.get("UPDATE_DATE") for e in root if e.tag.endswith("}DataSet"))
        out = {"updated": dt.date.fromisoformat(str(updated)[:10]).isoformat(), "debt": {}, "balance": {}}
        groups = {(g.get("COUNTRY"), g.get("INDICATOR")): g for g in root.iter("Group")}
        for s in root.iter("Series"):
            iso, code = s.get("COUNTRY"), s.get("INDICATOR")
            kind = CODES[code]
            if s.get("FREQUENCY") != "A" or s.get("SCALE") not in (None, "0") or iso in out[kind]:
                raise bad
            points = {}
            for o in s.iter("Obs"):
                year = o.get("TIME_PERIOD") or ""
                if not re.fullmatch(r"\d{4}", year) or int(year) in points:
                    raise bad
                points[int(year)] = C.num(o.get("OBS_VALUE"))
            g = groups.get((iso, code), {})
            label = g.get("LATEST_ACTUAL_ANNUAL_DATA") or ""
            out[kind][iso] = {"label": label, "last": _last_actual(label, g.get("METHODOLOGY_NOTES")),
                              "points": [[y, v] for y, v in sorted(points.items()) if v is not None]}
    except (ET.ParseError, StopIteration, KeyError, ValueError):
        raise bad from None
    for kind in VIEWS:
        out[kind] = {iso: row for iso, row in out[kind].items() if iso in ECONOMIES and row["points"]}
    if not (out["debt"] or out["balance"]):
        raise C.CompositeError("The IMF World Economic Outlook file has no figures.", kind="upstream")
    return out


def _file():
    def run():
        try:
            out = _read(C.fetch(URL, parse="bytes"))
        except C.CompositeError as e:
            if getattr(e, "http_status", None) == 404:        # this address is fixed: "no data" is the service's failure
                raise C.CompositeError("The IMF service has no World Economic Outlook data right now.", kind="upstream") from None
            raise
        lost = [f"IMF {WHAT[k]} for {_names(sorted(COVERED[k] - set(out[k])))}" for k in VIEWS if COVERED[k] - set(out[k])]
        if lost:
            C.note_partial(lost)
        return out
    return C.cached_disk("imf_fiscal", TTL, run, partial_ttl=SHORT_TTL)


def _names(codes):
    return ", ".join(ECONOMIES[c] for c in codes[:5]) + (f" and {len(codes) - 5} more" if len(codes) > 5 else "")


# ---------------------------------------------------------------- the view
def _economies(country):
    """IMF codes for the countries asked, in order, without repeats; an unknown name is an input error."""
    out, unknown = [], []
    for word in C._split(country) or C._split(DEFAULT):
        iso = _ALIASES.get(word.lower().replace(" ", "_").replace(",", ""))
        if iso is None:
            unknown.append(word)
        elif iso not in out:
            out.append(iso)
    if unknown:
        raise C.CompositeError(f"Choose countries from the list; not in it: {', '.join(unknown)[:80]}.", kind="input")
    return out


def _covered(rows, asked, view):
    """([codes with figures, at most MAX_LINES], notes) for the countries asked."""
    have = [i for i in asked if i in rows]
    lost = [i for i in asked if i not in rows and i in COVERED[view]]
    none = [i for i in asked if i not in rows and i not in COVERED[view]]
    if not have and lost:
        raise C.CompositeError(f"The IMF file arrived without the {WHAT[view]} of {_names(lost)}.", kind="upstream")
    if not have:
        raise C.CompositeError(f"The IMF publishes no {WHAT[view]} for {_names(none)}.", kind="not_covered")
    notes = [f"The IMF file arrived without the {WHAT[view]} of {_names(lost)}."] if lost else []
    notes += [f"The IMF publishes no {WHAT[view]} for {_names(none)}."] if none else []
    if len(have) > MAX_LINES:
        notes.append(f"Showing the first {MAX_LINES} countries; left out: {_names(have[MAX_LINES:])}.")
    return have[:MAX_LINES], notes


def _years(points):
    """Every year from the first to the last, so a year the IMF skips stays a gap."""
    by = dict(points)
    x = list(range(points[0][0], points[-1][0] + 1)) if points else []
    return x, [by.get(y) for y in x]


def _lines(name, legend, points, last, color, fmt):
    """The actual years as a solid line, then the estimates and projections dashed from the last actual year on."""
    done, ahead = [p for p in points if p[0] <= last], [p for p in points if p[0] > last]
    base = {"type": "scatter", "legendgroup": name, "connectgaps": False}
    out = []
    if done:
        x, y = _years(done)
        out.append({**base, "mode": "lines" if len(done) > 1 else "markers", "name": legend, "x": x, "y": y, "line": {"color": color, "width": 2},
                    "hovertemplate": f"%{{y:{fmt}}}%<extra>{name}</extra>"})
    if ahead:
        x, y = _years(done[-1:] + ahead)
        # the joining point repeats the last actual year: the solid line already answers for it in the hover box
        info = ["none" if v <= last else "all" for v in x]
        out.append({**base, "mode": "lines", "name": f"{name} (projection)" if done else legend, "showlegend": not done, "x": x, "y": y,
                    "line": {"color": color, "width": 2, "dash": "dash"}, "hoverinfo": info,
                    "hovertemplate": f"%{{y:{fmt}}}%<extra>{name} (IMF projection)</extra>"})
    return out


def imf_fiscal(country=DEFAULT, view="debt", range="10Y", **_):
    view, rng = str(view or "").strip().lower(), str(range or "").upper()
    if view not in VIEWS:
        raise C.CompositeError("Choose gross debt or the budget balance (debt or balance).", kind="input")
    if rng not in C.ANNUAL_RANGES:
        raise C.CompositeError(f"Choose a range of {', '.join(C.ANNUAL_RANGES)}.", kind="input")
    asked = _economies(country)                               # an unknown country is refused before the IMF is asked
    data = _file()
    updated = dt.date.fromisoformat(data["updated"])
    shown, notes = _covered(data[view], asked, view)
    last, unsaid = {}, []
    for iso in shown:
        last[iso] = data[view][iso]["last"]
        if last[iso] is None:
            last[iso] = updated.year - 1
            unsaid.append(iso)
    newest = max(last.values())
    first = None if rng == "MAX" else newest - C.RANGE_YEARS[rng]
    fmt, traces, summary = ".1f" if view == "debt" else "+.1f", [], []
    for i, iso in enumerate(shown):
        name, row = ECONOMIES[iso], data[view][iso]
        points = row["points"]
        done = [p for p in points if p[0] <= last[iso]]
        (end, ahead), (year, level) = points[-1], done[-1] if done else (None, None)
        summary.append({"country": name, "latest_actual": row["label"] or None, "level_year": year, "level": level,
                        "projection_year": end if end > last[iso] else None, "projection": ahead if end > last[iso] else None})
        text = f"{level:{fmt}}% ({year})" if done else "no actual data"
        if end > last[iso] and len(shown) <= 4:               # many lines: the legend keeps to the actual figure
            text += f", {ahead:{fmt}}% ({end} proj.)"
        points = [p for p in points if first is None or p[0] >= first]
        if not points:
            notes.append(f"{name}: figures end in {end}, before this chart starts. Choose a longer range.")
        traces += _lines(name, f"{name}  {text}", points, last[iso], C.PALETTE[i], fmt)
    older = [f"{ECONOMIES[i]} {last[i]}" for i in shown if i not in unsaid and last[i] < newest]
    if older:
        notes.append(f"Latest actual year older than {newest}: {', '.join(older)}.")
    split = [f"{ECONOMIES[i]} {data[view][i]['label']} to {last[i]}" for i in shown if "/" in data[view][i]["label"]]
    if split:
        notes.append(f"Fiscal years, actual on this chart: {', '.join(split)}.")
    if unsaid:
        notes.append(f"The IMF does not name the latest actual year of {_names(unsaid)}: figures from {updated.year} on count as projections.")
    flat = [i for i in shown if data[view][i]["points"][-1][0] <= last[i]]
    if flat:
        notes.append(f"No projections in this edition for {_names(flat)}.")
    layout = C._layout(True)
    layout["yaxis"].update(ticksuffix="%", title={"text": "Percent of GDP"})
    layout["xaxis"].update(tickformat="d", hoverformat="d")
    if view == "balance":
        layout["yaxis"].update(zeroline=True, zerolinecolor=C.INK["muted"])
    if len(flat) < len(shown):
        layout["shapes"] = [{"type": "line", "xref": "x", "yref": "paper", "x0": newest, "x1": newest, "y0": 0, "y1": 1, "layer": "below",
                             "line": {"color": C.INK["text2"], "width": 1, "dash": "dot"}}]
        layout["annotations"] = [dict(C._note("IMF projections"), name="date", xref="x", x=newest, y=1, xanchor="left", yanchor="top")]
    meaning = ("Gross debt of general government, percent of GDP. It is not net of the government's financial assets." if view == "debt" else
               "Net lending (+) or borrowing (-) of general government: revenue minus total spending, percent of GDP; below zero is a deficit.")
    return {"data": traces, "layout": layout, "summary": summary, "units": {"level": "pct", "projection": "pct"}, "notes": notes,
            "as_of": min(f"{newest}-12-31", data["updated"]),      # a fiscal year filed under 2026 is over before the calendar year is
            "sources": static_sources("imf_fiscal"),
            "convention": f"{meaning} Solid: up to the latest year the IMF reports as actual data for the country; dashed: IMF staff estimates and projections. "
                          f"World Economic Outlook, published in April and October; this edition is dated {updated.day} {updated:%b %Y}. The levels of "
                          "government counted (central, state, local, social security) differ by country.",
            "controls": {"freq": "annual", "ranges": C.ANNUAL_RANGES, "range": rng}}
