"""Evidence from cells actually sent to a model. The ledger never crosses the tool boundary."""
from __future__ import annotations

import ast
import math
import re
from collections import Counter
from functools import lru_cache

import columns

from . import datasets

META = {"fiscal_year", "calendar_year", "year", "cik", "row", "turn", "row_index"}
SCALES = {"k": 1000, "mn": 10**6, "bn": 10**9, "tn": 10**12}
CURRENCIES = {"$": "USD", "C$": "CAD", "CA$": "CAD", "A$": "AUD", "HK$": "HKD", "£": "GBP", "€": "EUR", "¥": "JPY", "₹": "INR"}
SEC = re.compile(r"https://(?:www\.)?sec\.gov/Archives/edgar/data/(\d+)/[\w./-]+$")
IDENTITY = ("symbol", "ticker", "entity", "name", "period", "period_label", "period_ending", "fiscal_year",
            "fiscal_period", "date", "currency", "reported_currency", "basis", "scope", "concept", "accounting_standard",
            "filing_url", "cik", "unit", "is_ltm", "as_of", "maturity", "meeting", "cusip", "segment",
            "presentation_currency", "period_beginning", "filing_date", "price_date", "trade_date")


class Shown(dict):
    """The same JSON as the fence, plus server-only evidence (never accepted from a tool)."""

    def __init__(self, answer, cells):
        super().__init__(answer)
        self.cells = cells


@lru_cache(maxsize=192)
def _units(view):
    from mcp_outside import _column_units
    return _column_units(view) if view else {}


def _contract_unit(unit):
    if unit.startswith("¢/"):
        return "USD" + unit[1:], .01
    if unit.startswith("$/"):
        return "USD" + unit[1:], 1
    return {"pts": "index", "C$": "CAD", "% of par": "points"}.get(unit, unit), 1


def _unit(view, field, row, data):
    currency = row.get("presentation_currency") or row.get("currency") or row.get("reported_currency") or data.get("currency")
    unit = (data.get("units") or {}).get(field) if isinstance(data.get("units"), dict) else None
    unit = unit or (row.get("unit") if field == "value" else None)
    if view == "financials" and not unit:
        from composite.equity.financials import line_kind
        unit = {"rate": "fraction", "shares": "shares", "eps": "ccy/share", "money": "ccy"}[line_kind(field)]
        # Earlier statement tables explicitly named their scale.
        conv = str(data.get("convention") or "").lower()
        if unit == "ccy" and conv in (f"{str(currency).lower()} millions", "millions"):
            unit = "ccy mn"
    if view in ("board", "watchlist"):
        from composite.markets.boards import FUTURES_UNITS, HORIZONS
        from composite.markets.prices import INDEX_BASIS, fx_pair, is_crypto, is_yield
        symbol = str(row.get("symbol") or "")
        if is_yield(symbol):
            if field in ("price", "low52", "high52"):
                return "%", 1
            if field == "chg" or field in dict(HORIZONS):
                return "bp", 1
        if field in ("price", "pair_last", "chg", "low52", "high52"):
            if fx_pair(symbol):
                return "fx", 1
            if symbol in FUTURES_UNITS:
                return _contract_unit(FUTURES_UNITS[symbol])
            if symbol in INDEX_BASIS or symbol in ("^GSPC", "^VIX", "DX-Y.NYB"):
                return "index", 1
            if is_crypto(symbol) and symbol.endswith("-USD"):
                return "USD", 1
            unit = "ccy"
    unit = str(unit or _units(view).get(field) or "")
    if unit.startswith("in "):
        currency = row.get(unit[3:])
        unit = "ccy"
    if unit == "row":
        unit = "ccy" if field in ("price", "low52", "high52") else ""
    if not currency and "ccy" in unit:
        return "", 1
    unit = unit.replace("ccy_bn", "ccy bn").replace("ccy", str(currency or ""))
    pieces = unit.split()
    scale = SCALES.get(pieces[-1], 1) if pieces else 1
    kind = pieces[0] if pieces else ""
    if kind == "fraction":
        return "%", 100
    if kind in ("percent", "pct"):
        return "%", 1
    if kind == "GBp":
        return "GBP", .01
    return kind, scale


def _period(row, end):
    if row.get("is_ltm"):
        return f"LTM to {end}" if end else ""
    fp = str(row.get("fiscal_period") or row.get("period") or "").upper()
    if re.fullmatch(r"FY\d{4}|Q[1-4] FY\d{4}", fp):
        return fp
    if not end and not row.get("fiscal_year"):
        return ""
    year = str(row.get("fiscal_year") or end[:4])
    if fp == "FY" and re.fullmatch(r"\d{4}", year):
        return "FY" + year
    if re.fullmatch(r"Q[1-4]", fp) and row.get("fiscal_year"):
        return f"{fp} FY{year}"
    return f"{fp} to {end}" if end else ""


def _key(view, row):
    date, _, dims, _ = columns.CELL_KEYS[view]
    return tuple(str(row.get(k) or "") for k in ("symbol", date, *dims)) + (
        _period(row, str(row.get(date) or "")) if date == "period_ending" else "",)


def _declare(cell, row, data, args):
    view, field = cell["view"], cell["field"]
    if view not in columns.CELL_KEYS:
        return
    date, role, dims, fields = columns.CELL_KEYS[view]
    if not all(row.get(k) for k in dims):
        return
    if fields is not None and field not in fields and not (view == "segments" and re.fullmatch(r"FY\d{4}", field)):
        return
    # A different row shape cannot inherit the whole-company contract.
    if any(row.get(k) and k not in dims for k in (
            "segment", "approach", "holding", "holder", "strike", "tenor", "maturity", "kind", "guidance", "estimate")):
        return
    end = str(row.get(date) or "")
    period = _period(row, end) if date == "period_ending" else end
    entity = cell["entity"]
    if view in ("board", "watchlist"):
        from composite.markets.prices import fx_pair_label
        pair = fx_pair_label(entity)
        if pair and cell["unit"] == "fx":
            entity = pair
        if field in ("w1", "m1", "m3", "ytd", "y1") and cell["unit"] == "%":
            cell["basis"] = row.get("basis") or data.get("convention")
            if not cell["basis"]:
                return
        cell["stale"] |= bool(row.get("stale"))
    elif view in ("comps", "snapshot"):
        # Yahoo's comparable statistics have no observation date. Only the
        # single-company snapshot dates its quote in the envelope.
        if view == "snapshot":
            end = end or str(data.get("as_of") or "")[:10]
            if field == "shares_outstanding":
                cell["unit"] = "shares"
        period = end or "Undated snapshot"
        cell["label"] = {"mcap_usd": "Market cap", "ev_usd": "Enterprise value", "div_yield": "Dividend yield",
                         "pe": "Trailing P/E", "fwd_pe": "Forward P/E"}.get(field, field)
    elif view == "earnings_history":
        if field in ("eps_actual", "eps_est") and cell["unit"]:
            cell["unit"] += "/share"
            cell["basis"] = data.get("convention")
    elif view == "futures_term_structure":
        entity = f"{row['root']} {row['front_month']}"
        cell["unit"], cell["scale"] = _contract_unit(str(row["unit"]))
    elif view == "fx_carry":
        entity = row["pair"]
        if field in ("spot", "forward"):
            cell["unit"] = "fx"
    elif view == "fx_matrix":
        # Only the dollar leg has a date in this row. Crosses require two independently dated legs.
        entity = f"{row['ccy']}/USD"
        if field == "USD":
            cell["label"], cell["unit"] = "Rate", "fx"
    elif view == "country_monitor":
        entity = row["country"]
        date = columns.MONITOR_DATES[field]
        period = end = str(row.get(date) or "")
        if date.endswith("_m") or date == "gdp_q":
            if not re.fullmatch(r"\d{4}(?: Q[1-4]|-(?:0[1-9]|1[0-2]))", period):
                return
            date = "period"
        if field in ("m3", "slope") and "older 3M" in str(row.get("rates_src")):
            return
        cell["label"] = {"policy": "Policy rate", "unemp": "Unemployment", "m3": "3-month rate",
                         "y10": "10-year yield", "slope": "10-year less 3-month yield"}.get(field, field)
    elif view == "financials":
        # Reject unknown dimensions, even with a single row. Numeric provider
        # lines may coexist with the attested subset but never name a new key.
        from composite.equity.financials import _META
        metadata = _META | set(IDENTITY) | {"source_provider", "taxonomy", "filing_form", "ltm_formula",
                                           "accepted_date", "fx_source", "fx_date", "fx_rate", "fx_basis"}
        if any(k not in metadata and val is not None and type(val) not in (float, int) for k, val in row.items()):
            return
        if str(row.get("basis") or "").lower() not in ("", "4q", "annual", "fy", "basic", "diluted", "reported"):
            return
        if row.get("basis") == "4q" and not row.get("is_ltm"):
            return
        if field in columns.CELL_SIGNS[view] and cell["value"] > 0:
            return
    elif view == "segments":
        period = end = field
        cell["label"] = row["measure"]
        cell["unit"], cell["scale"] = _unit("", "value", row, {})
    elif view == "holders_13f":
        cell["unit"], cell["scale"] = {"holders": ("count", 1), "shares_mn": ("shares", 10**6),
                                      "value_bn": ("USD", 10**9)}[field]
    elif view == "insider_trades":
        cell["unit"] = "shares" if field == "shares" else "USD"
    elif view == "debt_maturity_wall":
        entity = args.get("company") or entity
        cell["unit"], cell["scale"] = "USD", 10**9
    elif view == "yield_curve_table":
        entity = row["source"]
    elif view == "etf_overlap":
        # The feed explicitly certifies equal portfolio dates or neither side is usable.
        if (data.get("metadata") or {}).get("date_delta_days") != 0:
            return
        entity = (data.get("columns") or {}).get(field, "").removesuffix(" weight")
        period = end = str(data.get("as_of") or "")
        cell["label"] = "weight"
    elif view == "consensus":
        if not end and row["basis"] == "Zacks adj.":
            from composite.equity.earnings import _parse_fiscal_month
            span, _, month = row["period"].partition(" ")
            if span in ("Q", "FY") and _parse_fiscal_month(month):
                period = end = row["period"]
                date = "period"
        cell["label"] = field.replace("rev", "revenue")
        if field in ("eps", "eps_low", "eps_high") and cell["unit"]:
            cell["unit"] += "/share"
    elif view == "policy_rates":
        entity = row["country"]
    elif view == "sec_ftd":
        cell["unit"] = "shares" if field == "shares" else "USD"
    elif view == "cds_indices":
        entity = row["index"]
        cell["unit"] = str(row.get("unit") or "")
    if not isinstance(entity, str) or not entity or not period or not cell["unit"]:
        return
    if date and date not in ("period", "bucket") and end and not re.fullmatch(r"\d{4}-\d\d-\d\d", end):
        return
    if date == "period_ending" and not re.search(r"\d{4}", period):
        return
    cell.update(entity=entity, period=period, date=end or period, date_kind=role if period != "Undated snapshot" else "Date",
                dimensions={k: row[k] for k in dims}, sign=columns.CELL_SIGNS.get(view, {}).get(field),
                heading=columns.header(cell["label"]), issue=None)


def _cell(did, index, field, value, row, data, args):
    view = str(data.get("view") or "")
    entity = row.get("symbol") or row.get("ticker") or row.get("entity") or data.get("symbol") or args.get("symbol")
    concept = (row.get("concept") if field == "value" else None) or field
    scope = {"NetIncomeLoss": "attributable", "ProfitLoss": "consolidated"}.get(concept, row.get("scope"))
    basis = row.get("basis")
    if "eps" in concept.lower() or "earnings_per_share" in concept.lower():
        basis = next((k for k in ("diluted", "basic") if k in concept.lower()), basis)
    unit, scale = _unit(view, field, row, data)
    url = row.get("filing_url")
    link = SEC.fullmatch(url) if isinstance(url, str) else None
    if not link or ".." in url or row.get("is_ltm") or (row.get("cik") and str(row["cik"]).lstrip("0") != link[1].lstrip("0")):
        url = None
    cell = dict(issue="identity", id=f"{did}:{index}:{field}", dataset=did, row=index, field=field, view=view,
                label=concept, entity=entity, period="", basis=basis, scope=scope,
                context={k: row[k] for k in IDENTITY if k in row and k != "filing_url"},
                value=value, unit=unit, scale=scale, as_of=data.get("as_of"), filing_url=url,
                sources=(data.get("sources") or [])[:4], stale=bool(data.get("stale") or data.get("status") == "stale"))
    _declare(cell, row, data, args)
    return cell


def formula(expression, inputs):
    import expr
    node = expr._parse(expression).body
    for name in ast.walk(node):
        if isinstance(name, ast.Name):
            name.id = inputs[name.id]["field"]
    first = next(iter(inputs.values()))
    for pattern, (label, unit, scale) in columns.CELL_FORMULAS.get(first["view"], {}).items():
        if ast.dump(node) == ast.dump(ast.parse(pattern, mode="eval").body):
            return label, unit or first["unit"], scale if unit else first["scale"]
    return None


def _calculation(cell, spec, key, lookup):
    import expr
    expression = spec["expression"]
    names = {n.id for n in ast.walk(expr._parse(expression)) if isinstance(n, ast.Name)}
    inputs = {}
    cell.update(expression=expression, inputs=inputs, issue="formula")
    for name in sorted(names):
        ref = spec["inputs"].get(name)
        if not ref:
            return
        found = lookup.get((ref["dataset"], ref["column"], key))
        if not found or found.get("issue") or found.get("expression") or not found["unit"]:
            return
        inputs[name] = found
    if not inputs:
        return
    first = next(iter(inputs.values()))
    for dim in ("view", "period", "date", "entity", "unit", "scale", "basis", "scope", "dimensions"):
        if any(f[dim] != first[dim] for f in inputs.values()):
            # Different operands alone do not contradict the answer. The formula's
            # interpretation is uncertain until the engine can establish alignment.
            cell["unaligned"] = dim
            return
    if not first["entity"] or not first["period"]:
        return
    result = formula(expression, inputs)
    if not result:
        return
    label, unit, scale = result
    cell.update({k: first[k] for k in ("entity", "period", "date", "date_kind", "dimensions", "basis", "scope", "as_of", "context")})
    cell.update(label=label, heading=columns.header(label), unit=unit, scale=scale,
                stale=any(f["stale"] for f in inputs.values()), issue=None)


class Ledger:
    def __init__(self):
        self.lookup = {}

    def capture(self, answer, args=None, store=None):
        args = args or {}
        args = {**(args.get("params") or {}), **args} if isinstance(args.get("params"), dict) else args
        did = answer.get("dataset") or answer.get("tool_call_id") or "source"
        ds = store.get(did) if store else None
        rows = answer.get("results") or answer.get("rows") or []
        if "result" in answer:
            rows = [{"result": answer["result"]}]
        if ds and answer.get("detail") == "summary":
            sample = datasets._sample(ds)
            original = sample[:len(rows)-1] + sample[-1:] if rows else []
        elif ds and answer.get("source"):
            original = ds.rows[int(args.get("offset") or 0):]
        elif ds:
            original = ds.rows
            if answer.get("results") and not answer.get("dataset"):
                # The inline answer can precede the dataset's stable date sort.
                originals = {id(r) for r in ds.rows}
                original = [r if id(r) in originals else None for r in rows]
        else:
            original = rows
        indices = {id(r): i for i, r in enumerate(ds.rows)} if ds else {}
        cells, duplicates = [], {}
        for i, (shown, stored) in enumerate(zip(rows, original)):
            if not isinstance(shown, dict) or not isinstance(stored, dict):
                continue
            index = indices.get(id(stored), i)
            data, row, origin, pos = answer, stored, did, index
            if ds:
                origin, pos = ds.lineage.get(id(stored), (did, index))
                src = store.get(origin)
                if not src or pos >= len(src.rows):
                    continue
                row, data = src.rows[pos], (answer if src is ds and "units" in answer else src.meta)
                if src.meta.get("view") == "etf_overlap":
                    data = dict(data, **src.origin.get("portfolio", {}))
                args = src.origin.get("args") or {}
                if isinstance(args.get("params"), dict):
                    args = {**args["params"], **args}
            view = data.get("view")
            if view in columns.CELL_KEYS and origin not in duplicates:
                counts = Counter(_key(view, r) for r in (src.rows if ds else rows) if isinstance(r, dict))
                duplicates[origin] = {k for k, count in counts.items() if count > 1}
            for field, value in shown.items():
                if field in META or type(value) not in (int, float) or not math.isfinite(value) or value != row.get(field):
                    continue
                cell = _cell(origin, pos, field, value, row, data, args)
                cell["citation"] = f"{answer.get('tool_call_id')}:{i+1}:{field}"
                if view in columns.CELL_KEYS and _key(view, row) in duplicates[origin]:
                    cell["issue"] = "ambiguous"
                if data.get("view") == "calc" or "expression" in answer:
                    cell.update(issue="typed", expression=stored.get("expression") or answer.get("expression"))
                    if ds:
                        recipe = src.origin.get("recipe") or {}
                        if recipe.get("align") == "inner" and not recipe.get("resample"):
                            for item in recipe["items"]:
                                if item["label"] == field:
                                    _calculation(cell, dict(item, inputs=recipe["inputs"]), row.get(src.key or "row"), self.lookup)
                elif ds and src.origin.get("tool") == "data_read":
                    cell["issue"] = "transformation"
                if ds:
                    idx = did, field, stored.get(ds.key) if ds.key else index
                    if idx in self.lookup and (self.lookup[idx] or {}).get("id") != cell["id"]:
                        self.lookup[idx] = None
                    else:
                        self.lookup[idx] = cell
                cells.append(cell)
        return Shown(answer, cells)
