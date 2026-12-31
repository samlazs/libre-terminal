"""Evidence from cells actually sent to a model. The ledger never crosses the tool boundary."""
from __future__ import annotations

import ast
import math
import re
from functools import lru_cache

from . import datasets

META = {"fiscal_year", "calendar_year", "year", "cik", "row", "turn", "row_index"}
SCALES = {"k": 1000, "mn": 10**6, "bn": 10**9, "tn": 10**12}
CURRENCIES = {"$": "USD", "£": "GBP", "€": "EUR", "¥": "JPY", "₹": "INR"}
SEC = re.compile(r"https://(?:www\.)?sec\.gov/Archives/edgar/data/(\d+)/[\w./-]+$")
IDENTITY = ("symbol", "ticker", "entity", "name", "period", "period_label", "period_ending", "fiscal_year",
            "fiscal_period", "date", "currency", "reported_currency", "basis", "scope", "concept", "accounting_standard",
            "filing_url", "cik", "unit", "is_ltm", "as_of", "maturity", "meeting", "cusip", "segment",
            "presentation_currency", "period_beginning")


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


def _period(r, data):
    if r.get("is_ltm"):
        return "LTM"
    if r.get("fiscal_year") and r.get("fiscal_period"):
        fp = str(r["fiscal_period"]).upper()
        return f"{fp}{r['fiscal_year']}" if fp == "FY" else f"{fp} FY{r['fiscal_year']}"
    return str(r.get("period_label") or r.get("period") or r.get("period_ending") or r.get("date")
               or r.get("year") or r.get("as_of") or data.get("as_of") or "")


def _cell(did, index, field, value, row, data, args):
    view = str(data.get("view") or "")
    entity = row.get("symbol") or row.get("ticker") or row.get("entity") or data.get("symbol") or args.get("symbol")
    concept = (row.get("concept") if field == "value" else None) or field
    scope = {"NetIncomeLoss": "attributable", "ProfitLoss": "consolidated"}.get(concept, row.get("scope"))
    basis = row.get("basis")
    if "eps" in concept.lower() or "earnings_per_share" in concept.lower():
        basis = next((k for k in ("diluted", "basic") if k in concept.lower()), basis)
    unit, scale = _unit(view, field, row, data)
    period = _period(row, data)
    url = row.get("filing_url")
    link = SEC.fullmatch(url) if isinstance(url, str) else None
    if not link or ".." in url or row.get("is_ltm") or (row.get("cik") and str(row["cik"]).lstrip("0") != link[1].lstrip("0")):
        url = None
    return dict(id=f"{did}:{index}:{field}", dataset=did, row=index, field=field, view=view,
                label=concept, entity=entity, period=period, basis=basis, scope=scope,
                context={k: row[k] for k in IDENTITY if k in row and k != "filing_url"},
                value=value, unit=unit, scale=scale, as_of=data.get("as_of"), filing_url=url,
                sources=(data.get("sources") or [])[:4], stale=bool(data.get("stale") or data.get("status") == "stale"))


# Infer the meaning of a calculation from its operation and columns. A model's label
# is never a declaration of the result's unit, period, or meaning.
_RATIOS = {("gross_profit", "revenue"): "gross_margin", ("operating_income", "revenue"): "operating_margin",
           ("free_cash_flow", "revenue"): "fcf_margin", ("capex", "revenue"): "capex_ratio",
           ("segment_revenue", "revenue"): "revenue_share", ("segment_income", "operating_income"): "income_share",
           ("fair_value", "cost"): "fair_value_ratio", ("net_income", "revenue"): "net_margin"}
_DIFFS = {("operating_cash_flow", "capex"): "free_cash_flow", ("yield_10y", "yield_2y"): "slope",
          ("policy_rate", "inflation"): "real_rate", ("brent", "wti"): "spread",
          ("yield_10y", "prior_yield"): "change", ("spread", "prior_spread"): "change"}


def formula(expression, inputs):
    import expr
    node = expr._parse(expression).body
    # Compare expression structure after replacing variable names with source fields.
    for name in ast.walk(node):
        if isinstance(name, ast.Name):
            name.id = inputs[name.id]["field"]
    first = next(iter(inputs.values()))
    fields = ast.dump(node)
    for pattern, label, unit, scale in (
            ("market_cap + total_debt - cash", "enterprise_value", first["unit"], first["scale"]),
            ("annual_revenue + ytd_revenue - prior_ytd", "ltm_revenue", first["unit"], first["scale"]),
            ("crude / seasonal - 1", "deviation", "%", 100),
            ("-cumulative / 25", "cuts", "cuts", 1)):
        if fields == ast.dump(ast.parse(pattern, mode="eval").body):
            if label == "cuts" and first["unit"] != "bp":
                return None
            return label, unit, scale
    percent = isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult) and isinstance(node.right, ast.Constant) and node.right.value == 100
    if percent:
        node = node.left
    if not isinstance(node, ast.BinOp) or not all(isinstance(n, ast.Name) for n in (node.left, node.right)):
        return None
    pair = node.left.id, node.right.id
    if isinstance(node.op, ast.Div) and pair in _RATIOS:
        return _RATIOS[pair], "%", 1 if percent else 100
    if isinstance(node.op, ast.Sub) and pair in _DIFFS:
        if percent:
            return (_DIFFS[pair], "bp", 1) if first["unit"] == "%" and first["scale"] == 1 else None
        return _DIFFS[pair], first["unit"], first["scale"]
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
    for dim in ("period", "entity", "unit", "scale", "basis", "scope"):
        if len({f[dim] for f in inputs.values()}) != 1:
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
    cell.update(label=label, unit=unit, scale=scale, entity=first["entity"], period=first["period"],
                basis=first["basis"], scope=first["scope"],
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
        cells = []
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
                args = src.origin.get("args") or {}
                if isinstance(args.get("params"), dict):
                    args = {**args["params"], **args}
            for field, value in shown.items():
                if field in META or type(value) not in (int, float) or not math.isfinite(value) or value != row.get(field):
                    continue
                cell = _cell(origin, pos, field, value, row, data, args)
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
                    if idx in self.lookup and self.lookup[idx] != cell:
                        self.lookup[idx] = None
                    else:
                        self.lookup[idx] = cell
                cells.append(cell)
        return Shown(answer, cells)
