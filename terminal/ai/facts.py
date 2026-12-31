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
CURRENCIES = {"$": "USD", "£": "GBP", "€": "EUR", "¥": "JPY", "₹": "INR"}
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
        from composite.markets.prices import is_yield
        if is_yield(str(row.get("symbol") or "")):
            if field in ("price", "low52", "high52"):
                unit = "percent"
            elif field.startswith("chg"):
                unit = "bp"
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
    if view == "financials":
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
        if field == "capex" and cell["value"] > 0:
            return
    elif view == "segments":
        period = end = field
        cell["label"] = row["measure"]
        cell["unit"], cell["scale"] = _unit("", "value", row, {})
    elif view == "capital_alloc":
        cell["scale"] = 10**6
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
        cell["label"] = "revenue" if field == "rev" else "eps"
        cell["unit"] = str(data.get("currency") or "") + ("/share" if field == "eps" and data.get("currency") else "")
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
    cell.update(entity=entity, period=period, date=end or period, date_kind=role,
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
