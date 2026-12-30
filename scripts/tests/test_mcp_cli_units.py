"""The unit another AI app is told for a column is the unit of the terminal's own card (terminal/mcp_outside.py, columns.py): for every
table it can read, in `units`, in the tool's description, and in what data_read and calc make of the table."""

import json
import re
from unittest.mock import patch

from _common import check, done
from _mcp import Terminal

import columns
import mcp_outside as O
import mcp_server as M
import public_data
import xwidgets
from ai import workspaces
from composite.core import contract

SRC = [{"name": "Fixture", "detail": "test", "url": "https://example.org/"}]


def rpc(port, name, args=None):
    r = M.handle_request({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args or {}}}, port=port)
    return r["result"]["isError"], json.loads(r["result"]["content"][0]["text"])


def told(units):
    """{column: unit in words} of an answer's `units`."""
    return {col: unit for unit, cols in units.items() for col in cols.split(", ")}


# ---- every number column of every card of a table that other apps can read
card, heads = {}, {}
for wid, w in xwidgets.widgets().items():
    view = str(w.get("endpoint") or "").split("?")[0].removeprefix("/x/")
    for c in ((w.get("data") or {}).get("table") or {}).get("columnsDefs") or []:
        if c.get("cellDataType") == "number" and public_data.view(view):
            card.setdefault(view, {})[c["field"]] = c.get("unit")
            heads.setdefault(view, {})[c["field"]] = " ".join(str(c.get(k) or "") for k in ("field", "headerName", "prefix", "suffix"))
seen = 0
for view, cols in card.items():
    said, seen = told(O._units(view, [dict.fromkeys(cols, 1.0)])), seen + len(cols)
    wrong = {c: (said.get(c), u) for c, u in cols.items() if said.get(c) != columns.unit_text(u)}
    check(not wrong, f"{view}: `units` says what the card's column says ({wrong})")
check(seen > 300, f"all of them were looked at ({seen})")

# ---- and every column no card shows: a unit the coarse list cannot say is named by hand
FINER = re.compile(r"\bper 100\b|\bmillions?\b|\bthousands\b|\bper day\b|\bpercentage points\b", re.I)
SAYS = {"per 100": "per 100 of par", "million": "millions", "thousands": "thousands", "per day": "per day", "percentage points": "percentage points"}
for view, cols in contract.COLUMNS.items():
    if not public_data.view(view):
        continue
    numbers = {c: how for c, (unit, how) in cols.items() if unit not in ("text", "date")}
    said = told(O._units(view, [dict.fromkeys(numbers, 1.0)]))
    check(set(said) == set(numbers), f"{view}: each has a unit ({set(numbers) ^ set(said)})")
    loose = [c for c, how in numbers.items() if c not in card.get(view, {}) and (m := FINER.search(how or ""))
             and not any(k in m.group().lower() and v in said[c] for k, v in SAYS.items())]
    check(not loose, f"{view}: no column is called an amount when it is one per 100, in millions or per day ({loose})")

# ---- the unit against the header a person reads, the words that explain the column, and the currency column beside it. No list of tables or
# columns: a new one is held to it from its first day. {what the unit says: what a header, a column name or an explanation says}
SCALES = {"millions": r"\(\W?mn\)|\bmn\b|_mn\b|\bM \$|\bmillions?\b", "billions": r"\(\W?bn\)|\bbn\b|_bn\b|\bbillions?\b", "thousands": r"\(k\)|_k\b|\bthousands\b",
          "basis points": r"\bbp\b|_bp\b", "percentage points": r"\bpp\b|_pp\b"}


def against(view, units, heads, hows, own=()):
    """What is wrong with {column: unit in words}. heads: {column: its name and header}. hows: {column: the convention}. own: the currency columns of the rows."""
    wrong = []
    for c, unit in units.items():
        head, how = heads.get(c, c), hows.get(c) or ""
        by_row = unit.startswith("set per row")
        scale = " ".join(re.findall(r"(?:^|[,;:] )(millions|billions)\b", how))         # "millions, average diluted shares", not "whole units (not millions)"
        for word, says in SCALES.items():
            if (re.search(says, head) or word in scale) and word not in unit and not by_row:
                wrong.append(f"{c}: {head!r} {how!r} is in {word}, the unit says {unit!r}")
            if word in unit and not re.search(says, f"{head} {how}", re.I) and not re.search(r"tonnes|percentage", unit):
                wrong.append(f"{c}: the unit says {unit!r}, not its header {head!r}")
        if "%" in head and not re.search("percent|fraction", unit) or "$" in head and not re.search("USD|U.S. dollar", unit):
            wrong.append(f"{c}: {head!r} against {unit!r}")
        named = re.search(r"in the row's (\w*currency)", how)
        beside = next((x for x in own if x != "currency" and c.startswith(x.removesuffix("currency"))), named and named.group(1))
        if beside and not by_row and f"row's {beside}" not in unit:
            wrong.append(f"{c}: is in the row's {beside}, the unit says {unit!r}")
        if own and unit == columns.X_UNIT_KINDS["ccy"] and "answer's currency" not in how:
            wrong.append(f"{c}: which currency, the answer's or that of {own}?")
    return wrong


looked = 0
for view in sorted(set(card) | set(contract.COLUMNS)):
    if public_data.view(view):
        hows = {c: how for c, (_unit, how) in contract.COLUMNS.get(view, {}).items()}
        units = told(O._units(view, [dict.fromkeys(O._column_units(view), 1.0)]))
        own = [c["field"] for w in xwidgets.widgets().values() if str(w.get("endpoint") or "").split("?")[0] == f"/x/{view}"
               for c in ((w.get("data") or {}).get("table") or {}).get("columnsDefs") or [] if c["field"].endswith("currency")]
        looked += len(units)
        wrong = against(view, units, heads.get(view, {}), hows, own)
        check(not wrong, f"{view}: units, headers and currency columns agree ({wrong})")
check(looked > 400, f"every public column was compared ({looked})")
COUNT, CCY = columns.X_UNIT_KINDS["count"], columns.X_UNIT_KINDS["ccy"]
for name, args in {"a header in millions": ({"calls_mn": COUNT}, {"calls_mn": "calls_mn Calls (mn)"}, {}), "millions in the words only": ({"shares": COUNT}, {}, {"shares": "millions, average diluted shares"}),
                   "a currency column named in the words": ({"target_low": CCY}, {}, {"target_low": "price target per share, in the row's target_currency as Yahoo names it"}),
                   "a currency column of the same name": ({"target_low": CCY}, {}, {}, ["target_currency"]), "a fraction with bp": ({"gap_bp": columns.X_UNIT_KINDS["fraction"]}, {}, {}),
                   "a percent sign": ({"share": COUNT}, {"share": "share Share %"}, {}), "millions nobody named": ({"x": "millions of USD"}, {"x": "x Assets"}, {})}.items():
    check(len(against("made up", *args)) >= 1, f"and the comparison sees {name}")

# ---- the descriptions: (words, columns, the card's unit)
TOLD = {
    "bond_lookup": [("price (per 100 of par)", ("price",), "per100"), ("yield (percent)", ("yield", "ytm", "ytc", "ytw"), "percent")],
    "company_comps": [("mcap_usd and ev_usd in USD billions", ("mcap_usd", "ev_usd"), "USD bn"),
                      ("margins, growth, ret_1y and div_yield as fractions (0.05 = 5%)",
                       ("gross_margin", "ebitda_margin", "op_margin", "net_margin", "rev_growth", "eps_growth", "ret_1y", "div_yield"), "fraction")],
    "company_consensus": [("EPS (per share) and revenue (whole currency units)", ("eps", "eps_low", "eps_high", "rev", "rev_low", "rev_high"), "ccy"),
                          ("Growth and eps_chg_* as fractions", ("eps_growth", "rev_growth", "eps_chg_7d", "eps_chg_30d", "eps_chg_90d"), "fraction")],
    "market_board": [("Changes as fractions, but for yields (^TNX) the price is in percent and its changes in basis points",
                      ("chg_pct", "w1", "m1", "m3", "ytd", "y1"), "fraction"),
                     ("range52: 0 (low) to 100 (high)", ("range52",), "score"), ("Each price in its own currency", ("price",), "row")],
    "global_yields": [("Yields by country and maturity in percent", ("m3", "y1", "y2", "y5", "y10", "y30"), "percent"),
                      ("slope_2s10s and the changes (*_chg*) in basis points", ("slope_2s10s", "y10_chg_1m", "y10_chg_1y", "market10_chg"), "bp")],
    "policy_path": [("rate in percent", ("rate",), "percent"), ("step, cum_bp, chg_* and vs_policy in basis points",
                                                              ("step", "cum_bp", "chg_1w", "chg_1m", "vs_policy"), "bp"),
                    ("priced in percent of a 25 bp move", ("priced",), "percent")],
}
# Unit words that are about something else than one table's columns; the tests beside this one hold them to the answers.
ELSEWHERE = {
    "company_snapshot": "London quotes are in pence (GBp), market cap in pounds",
    "company_financials": "in whole currency units (EPS per share)",
    "company_valuation": "A multiple over time (in times) with its median, its p10 and p90 bands and where it stands now (percentile, 0 to 100)",
    "calc": "Rates in and out are fractions: pct_change(100, 110) = 0.1. With `columns` it works row by row on tables, where pct_change(x) is in percent",
    "data_read": "pct_chg, cagr, ann_vol and max_dd are in percent (calc's cagr is a fraction)",
}
UNIT_WORDS = re.compile(r"percent\b|basis points?|\bbp\b|fractions?\b|billions?|millions?|\bin times\b|per share|per 100|currency units|\bpence\b|\bpounds\b|0 to 100|in its own currency", re.I)
for t in O.tool_list():
    name, text = t["name"], " ".join(t["description"].split())
    view = M.TOOLS[name][0] if name in M.TOOLS else None
    for words, cols, unit in TOLD.get(name, ()):
        check(words in text, f"{name}: the description says {words!r}")
        check(all(card[view].get(c) == unit for c in cols), f"{name}: and the card says the same ({ {c: card[view].get(c) for c in cols} })")
        text = text.replace(words, "")
    if name in ELSEWHERE:
        check(ELSEWHERE[name] in text, f"{name}: the description says {ELSEWHERE[name]!r}")
        text = text.replace(ELSEWHERE[name], "")
    check(not UNIT_WORDS.search(text), f"{name}: no other unit is named in it ({text})")
    check(view not in card or name in TOLD, f"{name}: a tool with a table of its own names its units")

# ---- through the server: the answer, the stored table, a calculation, a statement, a card of the main data service
ui = Terminal()
ui.views["bond_lookup"] = lambda p: {"results": [{"cusip": "037833CJ7", "coupon": 3.35, "price": 99.88, "price_chg": 0.04, "ytm": 4.1, "dv01": 0.0011}],
                                     "as_of": "2026-12-29", "sources": SRC}
err, ans = rpc(ui.port, "bond_lookup", {"issuer": "APPLE INC"})
PAR = columns.X_UNIT_KINDS["per100"]
check(not err and ans["units"][PAR] == "price, price_chg, dv01" and not any("dollar" in u or "USD" in u for u in ans["units"]), f"a bond's price is per 100 of par ({ans.get('units')})")
err, twice = rpc(ui.port, "calc", {"expression": "x * 1", "columns": {"x": f"{ans['dataset']}.price"}})
check(not err and "usd" not in json.dumps(twice.get("columns")).lower() and PAR in json.dumps(twice.get("columns")), f"calc: still per 100 of par ({twice.get('columns')})")
ui.views["bank_failures"] = lambda p: {"results": [{"bank": "A", "assets_mn": 5000.0}], "as_of": "2026-12-29", "sources": SRC}
err, ans = rpc(ui.port, "query_view", {"view": "bank_failures"})
check(not err and ans["units"] == {"millions of USD": "assets_mn"}, f"assets in millions are not dollars ({ans.get('units')})")
err, less = rpc(ui.port, "calc", {"expression": "x / 1000000000", "columns": {"x": f"{ans['dataset']}.assets_mn"}})
check(not err and "usd_bn" not in json.dumps(less.get("columns")), f"calc: millions through a billion are not billions of dollars ({less.get('columns')})")
ui.views["financials"] = lambda p: {"results": [{"period_ending": "2025-12-31", "fiscal_year": 2025, "revenue": 4e11, "diluted_eps": 7.5, "diluted_shares": 1.5e10,
                                                 "effective_tax_rate": 0.16}], "as_of": "2025-12-31", "sources": SRC, "currency": "USD"}
err, ans = rpc(ui.port, "company_financials", {"symbol": "AAPL"})
said = {c: u for u, cols in ans["units"].items() for c in cols.split(", ")}
check(not err and "per share" in said["diluted_eps"] and "count of shares" in said["diluted_shares"] and "fraction" in said["effective_tax_rate"]
      and said["every other line"].startswith("whole units") and "fiscal_year" not in said, f"a statement: EPS and shares are no whole currency units ({ans.get('units')})")
ui.views["snapshot"] = lambda p: {"results": [{"symbol": "AZN.L", "market_cap": 2.15e11, "target_mean": 16654.875, "target_low": 12621.975, "target_high": 20700.041,
                                               "target_currency": "GBp", "target_upside": 0.1994}], "currency": "GBP", "as_of": "2026-12-29", "sources": SRC}
err, ans = rpc(ui.port, "company_snapshot", {"symbol": "AZN.L"})
said = told(ans["units"])
check(not err and all("target_currency" in said[k] for k in ("target_mean", "target_low", "target_high")) and said["market_cap"] == CCY,
      f"a price target in pence is not in the answer's pounds ({ans.get('units')})")
ui.views["capital_alloc"] = lambda p: {"results": [{"period": "FY", "shares": 14720.306, "buybacks": 90711.0}], "currency": "USD", "as_of": "2026-09-26", "sources": SRC}
err, ans = rpc(ui.port, "query_view", {"view": "capital_alloc", "params": {"symbol": "AAPL"}})
check(not err and told(ans["units"])["shares"] == "millions of shares", f"diluted shares in millions are no count ({ans.get('units')})")
err, more = rpc(ui.port, "calc", {"expression": "x * 1", "columns": {"x": f"{ans['dataset']}.shares"}})
check(not err and "millions of shares" in json.dumps(more.get("columns")), f"calc: still millions of shares ({more.get('columns')})")
ui.views["valuation_bands"] = lambda p: {"results": [{"date": "2026-12-29", "multiple": 38.2, "close": 341.2}], "currency": "USD", "as_of": "2026-12-29", "sources": SRC}
err, ans = rpc(ui.port, "company_valuation", {"symbol": "AAPL"})
check(not err and told(ans["units"]) == {"multiple": "a multiple (times)", "close": CCY}, f"a valuation history names its units ({ans.get('units')})")
for view, col in (("fx_carry", "days"), ("late_filings", "days"), ("chokepoint_monitor", "days_1y")):
    check(told(O._units(view, [{col: 3}])) == {col: "days"}, f"{view}: days are days")
formats = {("v5", "some_card"): {"formats": {"growth": {"formatterFn": "normalizedPercent"}, "rate": {"formatterFn": "percent"}, "name": {"kind": "id"}}}}
with patch.object(workspaces, "widget_catalog", lambda: formats):
    check(told(O._units("card", [{"growth": 0.1, "rate": 4.0, "name": "x", "level": 3}], "some_card"))
          == {"growth": columns.X_UNIT_KINDS["fraction"], "rate": columns.X_UNIT_KINDS["percent"]}, "a card of the main data service: as it formats its columns")
ui.close()
done("test_mcp_cli_units")
