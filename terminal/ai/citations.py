"""Check a closed statement about an already addressed cell. Never select a row by its amount."""
from __future__ import annotations

import re

ADDRESS = re.compile(r"\[(t\d+:[1-9]\d{0,6}:[A-Za-z_][\w.]{0,95})\]")
_SEP = re.compile(r"[;\n]|(?<!\d\.)(?<=\.)[ \t]+")
_NAMES = {"AAPL": "Apple", "INTC": "Intel", "JPM": "JPMorgan", "AMZN": "Amazon", "MSFT": "Microsoft"}


def unpack(text):
    refs, removed = {}, 0
    for m in ADDRESS.finditer(text):
        pos = m.start() - removed
        refs[pos] = m[1] if pos not in refs else None
        removed += len(m[0])
    return ADDRESS.sub("", text), refs


def bind(text, items, refs, addressed):
    """Keep source text offsets independent of the model's markup."""
    i = start = 0
    heading = False
    one_subject = len({f["entity"] for f in addressed.values() if f and not f.get("issue")}) == 1
    table = re.fullmatch(r"\| Period \| (\w+) \|\n\|---\|---\|\n((?:\| FY\d{4} \| [^|\n]+ \|\n?)+)", text)
    if table:
        start = table.start(2)
    for sep in _SEP.finditer(text + "\n", start):
        stop = sep.start()
        first = i
        while i < len(items) and items[i]["start"] < stop:
            i += 1
        chunk = text[start:stop].strip()
        if first == i and re.search(r"\w", chunk):
            heading = True
        pair = items[first:i]
        if len(pair) == 2 and not heading:
            _comparison(text, start, stop, pair, refs, addressed)
        for item in pair:
            a, b = item["start"], item["end"]
            item["ref"] = refs.get(b)
            item["negative"] = item["sign"] in ("-", "−")
            if not item["ref"] or heading or i != first + 1:
                continue
            before, after = text[start:a], text[b:stop]
            if "@" in before + after:
                continue
            if before.endswith("(") and after.startswith(")"):
                item["negative"] = True
                before, after = before[:-1], after[1:]
            phrase = (before + " @ " + after).strip()
            if table:
                phrase = table[1] + " in " + phrase.strip(" |").replace("|", "")
            phrase = re.sub(r"^(?:[-*+]|\d+[.)])\s+", "", phrase).replace("**", "")
            item["one_subject"] = one_subject
            source_date = re.search(r"\(SEC, (\d{4}-\d\d-\d\d)\)\.?$", phrase)
            if source_date and source_date[1] != (addressed.get(item["ref"]) or {}).get("date"):
                continue
            phrase = re.sub(r"(?:\s*\(SEC(?:, \d{4}-\d\d-\d\d)?\)|, source: SEC)\.?$", "", phrase)
            item["phrase"] = " ".join(phrase.strip(" .|").replace("_", " ").replace("’", "'").split()).casefold()
        start = sep.end()


def _comparison(text, start, stop, pair, refs, addressed):
    """Validate both endpoints, including direction. No inheritance between sentences."""
    left, right = pair
    a, b = [addressed.get(refs.get(item["end"])) for item in pair]
    if not a or not b or any(f.get("issue") or f["view"] != "financials" for f in (a, b)):
        return
    if any(a[k] != b[k] for k in ("entity", "unit", "scale", "scope", "basis")):
        return
    words = (text[start:left["start"]] + "@" + text[left["end"]:right["start"]] + "@" + text[right["end"]:stop])
    if a["field"] != b["field"]:
        names = (a["entity"], _NAMES.get(a["entity"]))
        if (a["field"] == "net_income" and b["field"] == "revenue" and a["period"] == b["period"]
                and a["date"] == b["date"] and not a["scope"] and a["value"] > 0
                and any(words.strip(" .") == f"{name} earned @ in {a['period']} on revenue of @" for name in names if name)):
            for item, cell in zip(pair, (a, b)):
                item["phrase"] = f"{cell['entity']} {cell['period']} {cell['label'].replace('_', ' ')} @".casefold()
        return
    change = "rose" if a["value"] < b["value"] else "fell" if a["value"] > b["value"] else None
    stem = f"{a['entity']} {a['label'].replace('_', ' ')}"
    if change and words.strip(" .") == f"{stem} {change} from @ in {a['period']} to @ in {b['period']}":
        for item, cell in zip(pair, (a, b)):
            item["phrase"] = f"{stem} in {cell['period']} @".casefold()


def _literal(s):
    return re.escape(str(s or "").replace("_", " ").casefold())


def _period(f):
    p = f["period"]
    if re.fullmatch(r"FY\d{4}", p):
        return rf"(?:fy ?{p[2:]}|{p[2:]}|fy{p[4:]})"
    return _literal(p)


def identity(item, f):
    """Generate admissible readings from the cell, including mandatory row qualifiers."""
    phrase = item.get("phrase")
    if not phrase or item["invalid"]:
        return "context"
    dims, view = f["dimensions"], f["view"]
    names = [f["entity"], _NAMES.get(f["entity"]), f["context"].get("name") if view == "financials" else None]
    entity = "(?:" + "|".join(_literal(n) for n in names if n) + ")(?:'s)?"
    period, metric = _period(f), _literal(f["label"])
    if f["label"] == "revenue":
        metric = "(?:total )?revenue"
    if f["label"] == "pe":
        metric = "p/?e"
    if view == "segments":
        entity += " " + _literal(dims["segment"])
    elif view == "holders_13f":
        metric = "13f " + {"holders": "holders", "shares_mn": "shares", "value_bn": "value"}[f["field"]]
    elif view == "insider_trades":
        who = _literal(dims["insider"])
        sale = dims["kind"].startswith("Sale")
        if not sale and not dims["kind"].startswith("Purchase"):
            return "identity"
        verb = "sold" if sale else "bought"
        reading = {"price": rf"{entity} at @", "shares": rf"@ of {entity}", "value_usd": rf"@ of {entity}"}[f["field"]]
        if not re.fullmatch(rf"{who} {verb} {reading} on {period}", phrase):
            return "context"
        item["negative"] |= sale and f["field"] != "price"
        return ""
    elif view == "debt_maturity_wall":
        match = re.fullmatch(r"Year \d+ \((FY\d{4})\)", f["date"])
        if match:
            period = _literal(match[1])
        metric = "principal due"
    elif view == "yield_curve_table":
        tenor = _literal(dims["maturity"])
        expanded = re.sub(r"(\d+)([my])$", lambda m: m[1] + ("-month" if m[2] == "m" else "-year"), tenor)
        source = "us treasury" if f["entity"] == "US Treasury (par)" else entity
        entity = rf"(?:the )?(?:{tenor}|{expanded}) {source}"
    elif view == "etf_overlap":
        name = _literal(dims["name"])
        return "" if re.fullmatch(rf"{name} had a @ weight in {entity} on {period}", phrase) else "context"
    elif view == "consensus":
        span = "quarter" if dims["period"].startswith("Q ") else "year" if dims["period"].startswith("Y ") else None
        if span and re.fullmatch(rf"analysts expect {entity} {metric} of @ for the {span} ending {period}", phrase):
            return ""
        return "identity"
    elif view == "policy_rates":
        entity, metric = "(?:the )?" + entity, "policy rate"
    elif view == "sec_ftd":
        metric = "failures to deliver" + {"shares": "", "price_usd": " price", "notional_usd": " notional"}[f["field"]]
    elif view == "cds_indices":
        entity += " maturing " + _literal(dims["maturity"])
        metric = "(?:level )?"
        return "" if re.fullmatch(rf"{entity} {metric}(?:was at )?@ on {period}", phrase) else "context"
    if f["scope"]:
        if f["scope"] not in ("attributable", "consolidated"):
            return "identity"
        if "attributable to" in phrase and f["scope"] != "attributable":
            return "scope"
        if "including noncontrolling interests" in phrase and f["scope"] != "consolidated":
            return "scope"
        metric = "net (?:income|loss) " + (f"attributable to {entity}" if f["scope"] == "attributable"
                                           else "including noncontrolling interests")
        item["negative"] |= "net loss " in phrase
    if f["label"] == "eps":
        return "identity"
    if f["label"] in ("basic_eps", "diluted_eps") and ("basic eps" if f["basis"] == "diluted" else "diluted eps") in phrase:
        return "metric"
    if item["negative"] and item["sign"] == "+":
        return "sign"
    link = r"(?:= |: |was |is |came to |of |stood at |totaled |at )?(?:about )?@"
    # Every accepted form consumes the entire clause. No discarded words, including negations.
    forms = [
        rf"{entity} {period} {metric}:? {link}",
        rf"(?:in |for ){period},? {entity} (?:reported )?{metric} {link}",
        rf"{entity} (?:reported )?{metric} (?:in |on |for )?{period} {link}",
        rf"{entity} (?:reported )?{metric} {link} (?:in|on|for) {period}",
        rf"{entity} had @ {metric} on {period}",
    ]
    if view == "financials" and item.get("one_subject"):
        forms.append(rf"{metric} (?:in|for) {period} {link}")
    if any(re.fullmatch(form, phrase) for form in forms):
        return ""
    return "identity"
