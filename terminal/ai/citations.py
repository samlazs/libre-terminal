"""Locate explicit contradictions around an already addressed cell. Never select a row by its amount."""
from __future__ import annotations

import re

ADDRESS = re.compile(r"\[(t\d+:[1-9]\d{0,6}:[A-Za-z_][\w.]{0,95})\]")
_SEP = re.compile(r"[;\n]|(?<=\.)[ \t]+")
_NAMES = {"AAPL": "Apple", "INTC": "Intel", "JPM": "JPMorgan", "AMZN": "Amazon", "MSFT": "Microsoft",
          "NVDA": "Nvidia", "TSLA": "Tesla", "RY.TO": "Royal Bank of Canada", "TD.TO": "Toronto-Dominion"}


def unpack(text):
    refs, removed = {}, 0
    for m in ADDRESS.finditer(text):
        pos = m.start() - removed
        refs[pos] = m[1] if pos not in refs else None
        removed += len(m[0])
    return ADDRESS.sub("", text), refs


def bind(text, items, refs):
    """A phrase may contradict the cell. It never supplies a missing address or dimension."""
    i = start = 0
    heading = ""
    for sep in _SEP.finditer(text + "\n"):
        stop = sep.start()
        first = i
        while i < len(items) and items[i]["start"] < stop:
            i += 1
        if first == i:
            line = text[start:stop].strip(" *#:").casefold()
            heading = line if re.fullmatch(r"\d+-(?:month|year)|reported results", line) else ""
        # Share neither dates nor subjects across adjacent figures. Split at the
        # conjunction, leaving e.g. "in FY2023 to ... in FY2024" on the correct sides.
        for j in range(first, i):
            item = items[j]
            a, b = item["start"], item["end"]
            item["ref"] = refs.get(item["ref_end"], "")
            item["negative"] = item["sign"] in ("-", "−")
            end = stop
            if j + 1 < i:
                gap = text[b:items[j+1]["start"]]
                split = re.search(r"(?i)[,|]|\b(?:and|but|to|from|versus|vs|on|of)\b", gap)
                end = b + (split.start() if split else 0)
            before, after = text[start:a], text[b:end]
            start = end
            if before.endswith("(") and after.startswith(")"):
                item["negative"] = True
            item["phrase"] = (heading + " " + before + " @ " + after).replace("**", "").replace("_", " ")
        if first != i:
            heading = ""
        start = sep.end()


def _period_conflict(words, f):
    period = f["period"]
    dates = re.findall(r"\b\d{4}-\d\d-\d\d\b", words)
    if re.fullmatch(r"\d{4}-\d\d-\d\d", f["date"]) and any(d not in (f["date"], f["dimensions"].get("maturity")) for d in dates):
        return True
    if f["view"] == "yield_curve_table":
        for n, span in re.findall(r"\b(\d+)[ -]?(year|month|y|m)s?\b", words):
            if n + span[0].upper() != f["dimensions"]["maturity"]:
                return True
    year = re.search(r"\d{4}", period)
    if not year:
        return period == "Undated snapshot" and bool(re.search(r"\b(?:fy)?(?:19|20)\d\d\b", words))
    years = re.findall(r"\bfy\s*(\d{4}|\d\d)\b|(?<![\d-])((?:19|20)\d\d)\b(?!-)", words)
    if any(not year[0].endswith(a or b) for a, b in years):
        return True
    if f["view"] == "country_monitor" and " Q" in period:
        return any(q.upper() not in period for q in re.findall(r"\bq[1-4]\b", words))
    if f["view"] == "consensus":
        span = f["dimensions"]["period"]
        if span.startswith("FY ") and re.search(r"\b(?:q[1-4]|quarter)\b", words):
            return True
        return span.startswith("Q ") and bool(re.search(r"\b(?:annual|full year|fy\s*\d+)\b", words))
    if f["date_kind"] not in ("Period end", "Fiscal year"):
        return False
    quarter = re.search(r"\bq([1-4])\b", words)
    if quarter:
        return not period.startswith(quarter[0].upper())
    if re.search(r"\b(?:(?<!\ba )(?<!\bone )quarter|quarterly|qtr)\b", words):  # "a quarter of sales" is a share, not a period
        return period.startswith("FY")
    if re.search(r"\b(?:ltm|ttm|last 12 months)\b", words):
        return not period.startswith("LTM")
    return bool(re.search(r"\b(?:annual|full year|fy\s*\d+|fiscal year)\b", words) and not period.startswith("FY"))


_METRICS = {
    "revenue": r"(?<!cost of )(?:revenue|sales)", "cost_of_revenue": "cost of (?:revenue|sales)", "operating_income": r"operating (?:income|profit|loss)",
    "net_income": r"net (?:income|profit|loss)", "gross_profit": "gross profit",
    "capex": r"capex|capital (?:expenditures?|spending)", "free_cash_flow": r"free cash flow|fcf",
    "operating_cash_flow": "operating cash flow|cash from operations", "gross_margin": "gross margin",
    "eps": "eps|earnings per share", "cash_flow": "cash flow", "dividends": "dividends", "buybacks": "buybacks",
    "diluted_eps": "diluted eps|per diluted share", "basic_eps": "basic eps|per basic share",
}


def _different_country(words, entity):
    from composite.rates.curve_sources import COUNTRIES
    countries = {row[0].casefold(): key for key, row in COUNTRIES.items()}
    countries.update({"us": "united_states", "uk": "united_kingdom", "german": "germany", "euro area": "euro_area",
                      "bundesbank": "germany", "us treasury (par)": "united_states"})
    country = countries.get(entity.casefold())
    return country and any(key != country and re.search(rf"\b{re.escape(name)}\b", words) for name, key in countries.items())


def identity(item, f):
    raw = item["phrase"]
    words = raw.casefold()
    view, dims, entity = f["view"], f["dimensions"], f["entity"]
    if _period_conflict(words, f):
        return "period"
    if re.search(r"@\s*(?:%|/sh\b|per (?:basic |diluted )?share\b)", words) and not f["unit"].endswith("/share"):
        return "unit"
    if f["unit"] == "fx" and any(pair != entity for pair in re.findall(r"\b[A-Z]{3}/[A-Z]{3}\b", raw)):
        return "entity"
    if view in ("policy_rates", "yield_curve_table", "country_monitor") and _different_country(words, entity):
        return "entity"
    if view in ("financials", "segments", "consensus", "ratios", "holders_13f", "capital_alloc", "sec_ftd",
                "board", "watchlist", "comps", "snapshot", "earnings_history"):
        for ticker, name in _NAMES.items():
            if ticker != entity and (re.search(rf"\b{re.escape(ticker)}\b", raw) or re.search(rf"\b{re.escape(name.casefold())}\b", words)):
                return "entity"
        for symbol in re.findall(r"\b[A-Z]{2,5}(?:\.[A-Z]{1,3})?\b(?=['’]s|\s+(?:FY\d|revenue|net |reported|sales|roe|EPS))", raw):
            if symbol != entity and symbol not in ("FY", "EPS", "GAAP", "SEC", "AWS", "USD", "CAD", "EUR", "LTM"):
                return "entity"
    if view == "country_monitor":
        if any(m != f["field"] and re.search(rf"\b{label}\b", words) for m, label in (
                ("policy", "policy rate"), ("unemp", "unemployment"), ("gdp_yoy", "gdp"), ("cpi_yoy", "cpi"), ("hicp_yoy", "hicp"))):
            return "metric"
    if view == "segments":
        segment = str(dims["segment"])
        short = "".join(w[0] for w in segment.split())
        if segment.casefold() not in words and not (len(short) >= 2 and re.search(rf"\b{re.escape(short)}\b", raw)):
            if entity in raw or re.search(r"\b(?:total|consolidated|company|overall|segment)\b", words):
                return "scope"
    if view == "financials" and re.search(r"\b(?:segment|division|subsidiary|projected|forecast|estimates?|analysts expect)\b", words):
        return "scope"
    if view == "consensus":
        if re.search(r"\b(?:reported|actual)\b", words):
            return "scope"
        if "gaap" in words and ("non-gaap" in words) != (f["basis"] in ("Non-GAAP", "Zacks adj.")):
            return "scope"
    if f["scope"] and (("attributable to" in words and f["scope"] != "attributable") or
                       ("including noncontrolling interests" in words and f["scope"] != "consolidated")):
        return "scope"
    if view == "insider_trades":
        sale = dims["kind"].startswith("Sale")
        if re.search(r"\bbought\b" if sale else r"\bsold\b", words):
            return "sign"
        item["negative"] |= sale and f["field"] != "price" and "sold" in words
    if view == "sec_ftd" and "shares outstanding" in words:
        return "metric"
    if view in ("financials", "segments", "consensus", "capital_alloc", "calc"):
        label = str(f["label"]).casefold().replace(" ", "_")
        label = {"netincomeloss": "net_income", "profitloss": "net_income", "fcf": "free_cash_flow",
                 "dividends_paid": "dividends"}.get(label, label)
        if label in _METRICS:
            metrics = {k for k, pattern in _METRICS.items() if re.search(rf"\b(?:{pattern})\b", words)}
            if label in ("basic_eps", "diluted_eps") and metrics == {"eps"}:
                metrics.clear()
            if label.endswith("_cash_flow") and metrics == {"cash_flow"}:
                metrics.clear()
            if metrics and label not in metrics:
                return "metric"
        if label == "capex" and f.get("sign") and re.search(r"\b(?:spent|spending|expenditures?|outflow)\b", words):
            item["negative"] = True
        if label in ("dividends", "buybacks") and f.get("sign") and re.search(r"\b(?:paid|spent|repurchased)\b", words):
            item["negative"] = True
        if re.search(r"\b(?:net|operating) loss\b", words) or (
                label in ("net_income", "operating_income") and re.search(r"\blost(?:\s+\w+)?\s+\S{0,4}\s?@", words)):
            item["negative"] = True
    if item["negative"] and item["sign"] == "+":
        return "sign"
    return ""
