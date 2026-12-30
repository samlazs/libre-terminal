"""Local MCP server (terminal/mcp_server.py) and the headless CLI (launcher.py query / mcp), against a real UI server on a free
loopback port whose views are replaced by offline fakes (no backends, no network)."""

import csv
import io
import json
import os
import socket
import subprocess
import sys
import threading

from _common import ROOT, check, done

import composite
import mcp_server as M
import server

# ---- fake views, inside the envelope (strict contract mode is on in the tests)
SRC = [{"name": "Yahoo Finance", "detail": "test fixture", "url": "https://finance.yahoo.com/"}]
seen = {}


def fake_snapshot(symbol="AAPL", **_):
    seen["snapshot"] = dict(symbol=symbol, **_)
    return {"content": f"## {symbol}\n\nA fixture company.", "as_of": "2026-11-27", "currency": "USD", "sources": SRC}


def fake_consensus(symbol="AAPL", **_):
    seen["consensus"] = dict(symbol=symbol, **_)
    rows = [{"period": f"Q{i}", "eps": 1.0 + i, "rev": 100.0 + i, "eps_n": 10, "date": f"2026-0{i}-15"} for i in range(1, 6)]
    return {"results": rows, "as_of": "2026-11-27", "currency": "USD", "convention": "per share, reporting currency", "sources": SRC}


def fake_bands(symbol="AAPL", measure="pe", years="5", **_):
    seen["valuation_bands"] = dict(symbol=symbol, measure=measure, years=years, **_)
    xs = [f"2025-{1 + i // 28:02d}-{1 + i % 28:02d}" for i in range(500)]
    trace = {"name": "P/E", "type": "scatter", "x": xs, "y": [20.0 + i / 100 for i in range(500)]}
    band = {"name": "Mean", "type": "scatter", "x": [xs[0], xs[-1]], "y": [25.0, 25.0]}
    return {"data": [trace, band], "layout": {"title": {"text": f"{symbol} P/E bands"}}, "as_of": "2025-12-28", "sources": SRC,
            "symbol": symbol}


def fake_policy(currency="USD", **_):
    rows = [{"meeting": f"2027-0{i}-15", "implied": 4.0 - i * 0.1, "change_bp": -10 * i, "note": "a, \"quoted\" cell"} for i in range(1, 7)]
    return {"results": rows, "as_of": "2026-11-27", "as_of_na": None, "sources": [{"name": "Fixture OIS", "detail": currency, "url": "https://example.org/"}],
            "notes": ["Implied from overnight index swaps."]}


FIN_SEC = [{"period_ending": "2024-09-28", "fiscal_year": 2024, "fiscal_period": "FY", "total_revenue": 391035.0,
            "total_operating_income": 123216.0, "diluted_eps": 6.08, "net_income": 93736.0, "source_provider": "sec"}]
FIN_YF = [{"period_ending": "2024-12-31", "fiscal_year": 2024, "fiscal_period": "FY", "total_revenue": 100000.0,
           "operating_income": 25000.0, "diluted_earnings_per_share": 3.50, "net_income": None, "source_provider": "yfinance"}]
# a wide SEC row: 20 numeric line items (more than 15), so compact rows keep metadata + canonical keys only
FIN_WIDE = [dict({"period_ending": "2024-09-28", "fiscal_period": "FY", "total_revenue": 391035.0, "total_operating_income": 123216.0,
                  "net_interest_income": 5.0}, **{f"line_{i}": float(i) for i in range(17)})]


def fake_financials(symbol="AAPL", statement="income", period="annual", source="auto", limit=10):
    seen["financials"] = dict(symbol=symbol, statement=statement, period=period, source=source, limit=limit)
    rows = {"SECX": FIN_SEC, "YFX.DE": FIN_YF, "WIDE": FIN_WIDE}.get(symbol, FIN_SEC)
    return {"results": rows, "as_of": rows[0]["period_ending"], "currency": "USD", "convention": "USD millions", "sources": SRC}


def fake_news(subject="", symbol="", mode="top", feeds="all", hours="", limit="", **_):
    seen["news"] = dict(subject=subject, feeds=feeds, hours=hours, limit=limit)
    rows = [{"title": "Fed holds rates", "url": "https://example.org/a", "source": "Fed", "author": "Fed", "body": "https://example.org/a",
             "tag": "Official", "excerpt": "", "tier": 1, "score": 0.0, "date": "2026-11-27T10:00:00Z"},
            {"title": "Oil jumps on supply cut", "url": "https://example.org/b", "source": "Wire", "author": "Wire", "body": "",
             "tag": "", "excerpt": "Also: OPEC", "tier": 2, "score": 1.5, "date": "2026-11-27T09:00:00Z"}]
    return {"results": rows, "as_of": "2026-11-27", "sources": [{"name": "Terminal news", "detail": "fixture", "url": ""}]}


def fake_boom(**_):
    raise composite.CompositeError("Upstream refused https://api.example.org/q?apikey=SECRETSECRET123 (HTTP 500)", kind="upstream")


composite.ROUTES.update({"snapshot": fake_snapshot, "consensus": fake_consensus, "valuation_bands": fake_bands,
                         "policy_path_table": fake_policy, "boom_view": fake_boom, "style_box": fake_boom, "financials": fake_financials,
                         "news": fake_news})


class Srv(server.ThreadingHTTPServer):
    daemon_threads = True


httpd = Srv(("127.0.0.1", 0), server.Handler)
port = httpd.server_address[1]
threading.Thread(target=httpd.serve_forever, daemon=True).start()


def rpc(method, params=None, mid=1, p=None):
    msg = {"jsonrpc": "2.0", "method": method}
    if mid is not None:
        msg["id"] = mid
    if params is not None:
        msg["params"] = params
    return M.handle_request(msg, port=port if p is None else p)


def call(name, args=None, p=None):
    r = rpc("tools/call", {"name": name, "arguments": args or {}}, p=p)
    res = r["result"]
    return res, json.loads(res["content"][0]["text"])


# ---- protocol
r = rpc("initialize", {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}})
check(r["jsonrpc"] == "2.0" and r["id"] == 1, "initialize answers with the same id")
check(r["result"]["protocolVersion"] == "2025-03-26", "known protocol version echoed")
check(r["result"]["capabilities"] == {"tools": {}} and r["result"]["serverInfo"]["name"] == "libre-terminal", "capabilities and server info")
check(rpc("initialize", {"protocolVersion": "1999-01-01"})["result"]["protocolVersion"] == "2025-11-25",
      "initialize with an unknown version is answered with the newest handshake version")
check(rpc("notifications/initialized", mid=None) is None, "notification gets no answer")
check(rpc("ping")["result"] == {}, "ping")
check(rpc("no/such")["error"]["code"] == -32601, "unknown method -32601")
check(rpc("tools/call", {"name": "nope", "arguments": {}})["error"]["code"] == -32602, "unknown tool -32602")
check(rpc("tools/call", {"name": "company_snapshot", "arguments": "AAPL"})["error"]["code"] == -32602, "arguments must be an object")

tools = rpc("tools/list")["result"]["tools"]
names = [t["name"] for t in tools]
check(len(tools) == 19 and len(set(names)) == 19, f"19 tools listed ({names})")
check(set(names) == {"company_brief", "discover_data", "sec_search", "query_view", "company_snapshot", "company_comps", "company_consensus", "company_earnings",
                     "company_valuation", "market_board", "global_yields", "policy_path", "bond_lookup", "market_news",
                     "company_financials", "sec_8k", "sec_filing_text", "calc", "data_read"},
      "tool names (read-only: no workspace tools without a turn token)")
by_tool = {t["name"]: t for t in tools}
check(by_tool["calc"]["inputSchema"].get("required") is None and by_tool["calc"]["inputSchema"]["properties"]["items"]["maxItems"] == 25,
      "calc: expression or items (no required argument), batch of at most 25")
for t in tools:
    s = t["inputSchema"]
    ok = (s.get("type") == "object" and isinstance(s.get("properties"), dict) and set(s.get("required", [])) <= set(s["properties"])
          and all(isinstance(v, dict) and v.get("type") for v in s["properties"].values()) and t.get("description"))
    check(ok, f"{t['name']}: a valid input schema and a description")
check(json.loads(json.dumps(tools)) == tools, "tool list is plain JSON")

# stdio loop: parse error, notification silence, one line per answer
inp = io.StringIO('{"jsonrpc":"2.0","id":7,"method":"ping"}\nnot json\n{"jsonrpc":"2.0","method":"notifications/initialized"}\n\n')
out = io.StringIO()
M.serve_stdio(port=port, stdin=inp, stdout=out)
lines = out.getvalue().splitlines()
check(len(lines) == 2, f"two answers for ping + bad line, none for the notification ({lines})")
check(json.loads(lines[0]) == {"jsonrpc": "2.0", "id": 7, "result": {}}, "ping over stdio")
check(json.loads(lines[1])["error"]["code"] == -32700 and json.loads(lines[1])["id"] is None, "invalid JSON -32700")

# ---- list_views (offline)
res, views = call("list_views")
check(not res["isError"] and len(views["views"]) >= 45, f"list_views: {len(views['views'])} /x/ views")
by = {v["view"]: v for v in views["views"]}
check(by["snapshot"]["coverage"] == "global" and by["bond_lookup"]["coverage"] == "us_only" and by["policy_path_table"]["coverage"] == "set",
      "coverage from the contract")
check(any(p["name"] == "symbol" and p["default"] == "AAPL" for p in by["snapshot"]["params"]), "params with defaults")
check(any(p.get("options") for p in by["policy_path_table"]["params"]), "params with options")
check(all(v["category"] and v["name"] for v in views["views"]), "every view has a name and category")
res, few = call("list_views", {"category": "rates"})
check(0 < len(few["views"]) < len(views["views"]) and all("rates" in v["category"].lower() for v in few["views"]), "category filter")
open_views = [v["view"] for v in M.catalog() if v["view"] not in ("watchlist", "data_status")]      # personal: not offered to other apps
n_all = len(open_views)
check(views["total"] == n_all and views["count"] == len(views["views"]) == min(n_all, 60) and views["offset"] == 0
      and views["has_more"] is (n_all > 60), f"list_views page: count, total, offset, has_more ({views['count']}/{views['total']})")
full_size = len(json.dumps(M.list_views({"compact": False}), separators=(",", ":")))
compact_size = len(json.dumps(views, separators=(",", ":")))
check(compact_size < 0.65 * full_size, f"compact list_views is much smaller than the full catalog ({compact_size} vs {full_size} chars)")
check(all("description" not in p for v in views["views"] for p in v["params"]) and all(len(v["description"]) <= 80 for v in views["views"]),
      "compact: no parameter descriptions, descriptions cut to 80")
check(all(len(p.get("options", [])) <= 12 and (("options_count" in p) == (p.get("options_count", 0) > 12)) for v in views["views"] for p in v["params"]),
      "compact: at most 12 options, options_count when there are more")
long_opts = next(((v, p) for v in M.catalog() for p in v["params"] if len(p.get("options") or []) > 12), None)
if long_opts:
    cv = M._compact_view(long_opts[0])
    cp = next(p for p in cv["params"] if p["name"] == long_opts[1]["name"])
    check(cp["options"] == long_opts[1]["options"][:12] and cp["options_count"] == len(long_opts[1]["options"]), "options cut to 12 + count")
check(M._compact_view({"view": "v", "name": "V", "category": "c", "coverage": "general", "description": "d",
                       "params": [{"name": "a", "default": None, "description": "long"}]})["params"] == [{"name": "a"}], "a None default omitted")
res, full = call("list_views", {"compact": False, "limit": 2})
check(full["count"] == 2 and full["has_more"] and any("description" in p for v in M.catalog() for p in v["params"]), "compact=False: full entries")
res, pg2 = call("list_views", {"offset": 2, "limit": 3})
check([v["view"] for v in pg2["views"]] == open_views[2:5] and pg2["offset"] == 2, "offset pages through")
res, kq = call("list_views", {"query": "policy path"})
check(kq["views"] and all("policy" in (v["view"] + v["name"] + v["description"]).lower() for v in kq["views"])
      and any(v["view"] == "policy_path_table" for v in kq["views"]), f"keyword query ({[v['view'] for v in kq['views']]})")
res, bad = call("list_views", {"limit": 201})
check(res["isError"], "list_views limit over 200 refused")

# ---- compact rows: None / "" dropped inside rows, 0 and False kept, top level untouched
cp = M.compact_payload("x", {"results": [{"a": None, "b": "", "c": 0, "d": 0.0, "e": False, "f": "x"}], "as_of_na": None,
                             "sources": []}, compact=True)
check(cp["results"] == [{"c": 0, "d": 0.0, "e": False, "f": "x"}] and cp["nulls_omitted"] is True and "as_of_na" in cp,
      "compact: None and empty text dropped from rows (0, 0.0, False kept), nulls_omitted, top-level None kept")
cp = M.compact_payload("x", {"results": [{"a": 1}], "sources": []}, compact=True)
check("nulls_omitted" not in cp, "nothing dropped: no nulls_omitted flag")
cp = M.compact_payload("x", {"results": [{"a": None}], "sources": []})
check(cp["results"] == [{"a": None}], "compact_payload default (CLI) keeps rows verbatim")

# ---- chart-only answers read as rows; float noise trimmed (>= 8 significant digits, 4 decimals)
heat = {"data": [{"type": "heatmap", "x": ["SPY", "GLD"], "y": ["SPY", "GLD"], "z": [[1.0, 0.392], [0.392, 1.0]]}], "layout": {},
        "sources": [], "as_of": "2026-12-08"}
cp = M.compact_payload("correlation", heat)
check(cp["results"] == [{"row": "SPY", "column": "SPY", "value": 1.0}, {"row": "SPY", "column": "GLD", "value": 0.392},
                        {"row": "GLD", "column": "SPY", "value": 0.392}, {"row": "GLD", "column": "GLD", "value": 1.0}]
      and cp["results_from"] == "figure" and cp["total_rows"] == 4 and "figure" not in cp, "heatmap figure -> long rows")
xy = {"data": [{"type": "scatter", "name": "IV", "x": [30, 7], "y": [0.21, 0.18]},
               {"type": "scatter", "name": "IV", "x": [7], "y": [0.2]},
               {"type": "bar", "name": "ranks", "orientation": "h", "x": [1.5, 2.5], "y": ["A", "B"]},
               {"type": "candlestick", "name": "^GSPC", "x": ["2026-12-05"], "open": [1.0], "high": [2.0], "low": [0.5], "close": [1.5]}],
      "layout": {}, "sources": []}
rows = M.figure_rows(xy)
check(rows == [{"x": 30, "IV": 0.21}, {"x": 7, "IV": 0.18, "IV (2)": 0.2}, {"x": "A", "ranks": 1.5}, {"x": "B", "ranks": 2.5},
               {"x": "2026-12-05", "^GSPC open": 1.0, "^GSPC high": 2.0, "^GSPC low": 0.5, "^GSPC close": 1.5}],
      f"xy/bar(h)/candlestick figure pivoted on x, duplicate names suffixed ({rows})")
dated = M.figure_rows({"data": [{"name": "a", "x": ["2026-02-01", "2026-01-01"], "y": [2, 1]}]})
check([r["x"] for r in dated] == ["2026-02-01", "2026-01-01"], "date-keyed figure rows newest first")
check(M.compact_payload("x", {"results": [], "data": [{"x": [1], "y": [2]}], "layout": {}, "sources": []})["results"] == [],
      "a real (empty) table is never replaced by figure rows")
check(M.tidy_number(7235.2900390625) == 7235.29 and M.tidy_number(0.022320000000000003) == 0.02232
      and M.tidy_number(5.132859116054889) == 5.1328591 and M.tidy_number(195878000000.0) == 195878000000.0
      and M.tidy_number(1234567890.1234) == 1234567890.1234 and M.tidy_number(0.000123456789) == 0.00012345679
      and M.tidy_number(-3.875) == -3.875 and M.tidy_number(True) is True, "tidy_number: float noise only")
cp = M.compact_payload("x", {"results": [{"y": 5.132859116054889}], "sources": [], "last": 0.1 + 0.2})
check(cp["results"][0]["y"] == 5.1328591 and cp["last"] == 0.3, "compact_payload tidies rows and top-level numbers")
cv = {v["view"]: v for v in M.catalog()}
check(any(p["name"] == "range" for p in cv["correlation"]["params"]), "card strip parameters (correlation range) listed by list_views")
fin = {"results": [{"period_ending": "2024-06-30", "depreciation_expense": 15.2e9, "amortization_expense": 4.8e9,
                    "depreciation_and_amortization": 20.0e9, "net_cash_from_operating_activities": 118548000000.0}], "sources": []}
out, _ = M.financials_post(fin, "cash")
check(out["results"][0]["da"] == 20.0e9 and M.DA_NOTE in out["notes"] and "notes" not in fin, "D&A from note components: noted")
out, _ = M.financials_post({"results": [{"depreciation_and_amortization": 22.287e9, "depreciation_expense": 15.2e9,
                                         "amortization_expense": 4.8e9}], "sources": []}, "cash")
check(M.DA_NOTE not in (out.get("notes") or []), "a reported combined D&A line: no note")
out, _ = M.financials_post(fin, "cash", fields=["operating_cash_flow"])
check(M.DA_NOTE not in (out.get("notes") or []), "D&A not in the asked fields: no note")
out, _ = M.financials_post({"results": [{"depreciation_and_amortization": 0.0, "depreciation_expense": 0.0,
                                         "amortization_expense": 0.0}], "sources": []}, "cash")
check(M.DA_NOTE not in (out.get("notes") or []), "zero D&A rows: no note")
check(M.figure_rows({"data": [{"type": "candlestick", "x": [None, "2026-12-05"], "open": [1, 2], "high": [2, 3], "low": [0.5, 1],
                               "close": [1.5, 2.5]}]}) == [{"x": "2026-12-05", "series open": 2, "series high": 3,
                                                            "series low": 1, "series close": 2.5}],
      "candlestick point without an x skipped, not a crash")
res, nw = call("market_news", {})
check(not res["isError"] and all("author" not in r and "body" not in r for r in nw["results"]) and nw["results"][0]["url"]
      and nw["results"][0]["source"] == "Fed" and nw["nulls_omitted"] is True, "news compact: author/body dropped, url + source kept")
res, nw = call("market_news", {"query": "OIL", "feeds": "all", "hours": 48, "limit": 5})
check(not res["isError"] and [r["title"] for r in nw["results"]] == ["Oil jumps on supply cut"] and seen["news"]["feeds"] == "all"
      and seen["news"]["hours"] == "48" and seen["news"]["limit"] == "100" and "query" not in seen["news"]
      and any("Filtered" in n and "1 of 2" in n for n in nw["notes"]), "news query: post-filtered, case-insensitive, noted; feeds/hours passed")
res, bad = call("market_news", {"feeds": "banks"})
check(res["isError"], "news feeds outside the enum refused")
res, bad = call("market_news", {"hours": 400})
check(res["isError"], "news hours over 336 refused")

# ---- company_financials: canonical keys across SEC and Yahoo rows, raw view untouched
res, fs = call("company_financials", {"symbol": "SECX"})
r0 = fs["results"][0]
check(not res["isError"] and seen["financials"]["limit"] == "5", f"default limit 5 in MCP mode ({seen['financials']})")
check(r0["revenue"] == 391035.0 and r0["operating_income"] == 123216.0 and r0["diluted_eps"] == 6.08
      and r0["total_revenue"] == 391035.0 and r0["total_operating_income"] == 123216.0, "SEC row: canonical keys added, raw kept")
res, fy = call("company_financials", {"symbol": "YFX.DE", "statement": "income", "limit": 3})
y0 = fy["results"][0]
check(y0["revenue"] == 100000.0 and y0["operating_income"] == 25000.0 and y0["diluted_eps"] == 3.5
      and y0["diluted_earnings_per_share"] == 3.5 and "net_income" not in y0 and fy["nulls_omitted"] is True
      and seen["financials"]["limit"] == "3", "Yahoo row: same canonical keys, a missing number never made up")
check("revenue" not in FIN_SEC[0] and "diluted_eps" not in FIN_YF[0] and "revenue" not in FIN_YF[0], "fixture rows never mutated")
raw = M.query("financials", {"symbol": "SECX"}, port=port)
check("revenue" not in raw["results"][0] and "operating_income" not in raw["results"][0], "/x/financials answers the raw rows")
res, fw_ = call("company_financials", {"symbol": "WIDE"})
w0 = fw_["results"][0]
check(set(w0) == {"period_ending", "fiscal_period", "revenue", "operating_income", "net_interest_income"}
      and w0["revenue"] == 391035.0 and {"line_3", "total_revenue", "total_operating_income"} <= set(fw_["available_fields"])
      and "revenue" not in fw_["available_fields"] and any("available_fields" in n for n in fw_["notes"]),
      f"wide row projected to metadata + canonical + key lines ({sorted(w0)})")
res, fw2 = call("company_financials", {"symbol": "WIDE", "compact": False})
check(len(fw2["results"][0]) == 22 + 2 and "available_fields" not in fw2, "compact=False keeps every line item")
res, ff = call("company_financials", {"symbol": "WIDE", "fields": "revenue, line_3,nope"})
check(set(ff["results"][0]) == {"period_ending", "fiscal_period", "revenue", "line_3"} and any("nope" in n for n in ff["notes"]),
      "fields: metadata + asked fields, a missing one named")
res, ff = call("company_financials", {"symbol": "SECX", "fields": ["revenue", "diluted_eps"]})
check(set(ff["results"][0]) == {"period_ending", "fiscal_year", "fiscal_period", "source_provider", "revenue", "diluted_eps"}, "fields as a list")
res, bad = call("company_financials", {"symbol": "SECX", "fields": "a b"})
check(res["isError"] and "field" in bad["error"]["message"], "bad field name refused")
res, bad = call("company_financials", {"symbol": "SECX", "fields": [f"f{i}" for i in range(31)]})
check(res["isError"], "more than 30 fields refused")
small = [{"period": "FY2024", "revenue": 1.0}]
out, av = M.financials_post({"results": small, "sources": []}, "income")
check(out["results"] == small and out["results"][0] is not small[0] and av == [], "simple rows (<= 15 numbers) verbatim, as copies")
bal = dict({f"line_{i}": float(i) for i in range(20)}, period_ending="2025-09-27", total_equity=None, total_common_equity=62e9)
check(M.canonical_row(bal, "balance")["total_equity"] == 62e9 and bal["total_equity"] is None,
      "a null canonical key is filled from its alias (input row untouched)")
check(M.canonical_row({"total_equity": 70e9, "total_common_equity": 62e9}, "balance")["total_equity"] == 70e9,
      "a reported canonical value is never overwritten by an alias")
out, av = M.financials_post({"results": [bal], "sources": []}, "balance")
check(out["results"][0]["total_equity"] == 62e9 and "line_3" not in out["results"][0] and "total_common_equity" in av,
      "compact balance rows keep total_equity from total_common_equity when the raw key is null")

# ---- views through the real server
res, snap = call("company_snapshot", {"symbol": "MSFT"})
check(not res["isError"] and snap["view"] == "snapshot" and "MSFT" in snap["content"], "company_snapshot")
check(snap["as_of"] == "2026-11-27" and snap["currency"] == "USD" and snap["sources"][0]["name"] == "Yahoo Finance", "audited fields kept")
check(snap.get("delayed") and snap["status"] == "ok", "delayed and status kept")
check(seen["snapshot"]["symbol"] == "MSFT", "symbol passed")

res, cons = call("company_consensus", {"symbol": "SAP.DE", "source": "nasdaq"})
check(not res["isError"] and seen["consensus"] == {"symbol": "SAP.DE", "source": "nasdaq"}, f"consensus passes source ({seen['consensus']})")
check(cons["total_rows"] == 5 and cons["truncated"] is False and cons["convention"].startswith("per share"), "consensus table and convention")
res, bad = call("company_consensus", {"symbol": "AAPL", "source": "elsewhere"})
check(res["isError"] and "source" in bad["error"]["message"], "consensus source outside the list refused")
res, bad = call("company_snapshot", {})
check(res["isError"] and "symbol" in bad["error"]["message"], "missing required argument refused")
res, bad = call("company_snapshot", {"symbol": "AAPL", "bogus": 1})
check(res["isError"] and "bogus" in bad["error"]["message"], "unknown argument refused")

res, val = call("company_valuation", {"symbol": "AAPL", "metric": "ev_ebitda", "years": 10})
check(not res["isError"] and seen["valuation_bands"]["measure"] == "ev_ebitda" and seen["valuation_bands"]["years"] == "10", "metric -> measure, years")
summ = val["chart_summary"]
check(summ["title"] == "AAPL P/E bands" and summ["traces"][0]["points"] == 500, "chart summarised with point count")
check(summ["traces"][0]["first"] == ["2025-01-01", 20.0] and summ["traces"][0]["last"][0] == "2025-18-24", "first and last points")
check("figure" not in val and "data" not in val and val["results_from"] == "figure" and val["total_rows"] == 500
      and len(val["results"]) == 100 and val["truncated"] is True, "no raw figure without include_figure; its points as 100 rows")
check(val["symbol"] == "AAPL", "small scalar extras kept")
res, valf = call("company_valuation", {"symbol": "AAPL", "include_figure": True})
check(len(valf["figure"]["data"][0]["y"]) == 500 and valf["figure"]["layout"]["title"]["text"] == "AAPL P/E bands", "full figure on request")

res, q = call("query_view", {"view": "policy_path_table", "params": {"currency": "EUR"}, "limit": 2})
check(not res["isError"] and len(q["results"]) == 2 and q["total_rows"] == 6 and q["truncated"] is True, "query_view limit truncates")
check(q["notes"] == ["Implied from overnight index swaps."] and q["sources"][0]["detail"] == "EUR", "notes and params passed")
res, pp = call("policy_path", {"currency": "GBP"})
check(not res["isError"] and pp["total_rows"] == 6 and pp["sources"][0]["detail"] == "GBP", "policy_path")

# ---- security: a view name is checked before any request
calls = []


class _NoOpen:
    def open(self, *a, **k):
        calls.append(a)
        raise AssertionError("must not be called")


real_opener, M._OPENER = M._OPENER, _NoOpen()
try:
    for bad_view in ("../api/state", "snapshot?x=1", "snapshot#x", "Snapshot", "", "a/b", "snapshot\n"):
        res, err = call("query_view", {"view": bad_view})
        check(res["isError"] and err["error"]["kind"] == "input", f"view {bad_view!r} refused")
    try:
        M.query("../api/state", port=port)
        check(False, "query refuses a path")
    except ValueError:
        check(True, "query raises ValueError for a path")
    for bad_param in ("a&b", "symbol\n"):
        res, err = call("query_view", {"view": "snapshot", "params": {bad_param: "1"}})
        check(res["isError"], f"parameter name {bad_param!r} refused")
finally:
    M._OPENER = real_opener
check(not calls, "no request sent for a refused view")

# ---- optional None limits never crash tools/call
res, qn = call("query_view", {"view": "snapshot", "limit": None})
check(not res["isError"] and qn["view"] == "snapshot", "query_view with limit=None uses default")
res, mn = call("market_news", {"limit": None})
check(not res["isError"] and mn["view"] == "news", "market_news with limit=None uses default")

# ---- errors: redacted, typed
res, err = call("query_view", {"view": "style_box"})
text = res["content"][0]["text"]
check(res["isError"] and "SECRETSECRET123" not in text and err["error"]["kind"] == "upstream" and err["error"]["status"] == 502, "server error redacted")
qe = M.error_from_body(502, json.dumps({"error": {"kind": "upstream", "message": "bad apikey=SECRETSECRET123 here"},
                                          "sources": SRC}).encode())
check(isinstance(qe, M.QueryError) and "SECRETSECRET123" not in str(qe) and qe.kind == "upstream" and qe.sources == SRC, "client redacts too")
qe_q = M.error_from_body(502, json.dumps({"detail": "err", "sources": [{"name": "S", "detail": 'apikey=abc"def', "url": ""}]}).encode())
check(isinstance(qe_q, M.QueryError) and "abc" not in qe_q.sources[0]["detail"] and "REDACTED" in qe_q.sources[0]["detail"], "redact_obj handles quotes in sources")
check(M.error_from_body(500, b"<html>oops</html>").kind == "internal", "non-JSON error body")

s = socket.socket()
s.bind(("127.0.0.1", 0))
closed = s.getsockname()[1]
s.close()
res, err = call("company_snapshot", {"symbol": "AAPL"}, p=closed)
check(res["isError"] and "Start.cmd" in err["error"]["message"] and str(closed) in err["error"]["message"], "not running: actionable message")

# ---- helpers
check(M.default_ui_port() > 0, "default port")
os.environ["TERMINAL_UI_PORT"] = "7123"
check(M.default_ui_port() == 7123, "TERMINAL_UI_PORT honoured")
del os.environ["TERMINAL_UI_PORT"]
try:
    M.format_csv({"content": "x"})
    check(False, "csv of a text view refused")
except ValueError:
    check(True, "csv of a text view raises ValueError")
txt = M.format_text("valuation_bands", fake_bands())
check("P/E" in txt and "500 points" in txt and "As of: 2025-12-28" in txt, "text summary of a chart")
c = M.compact_payload("x", {"results": list(range(900)), "sources": []}, limit=10_000)
check(len(c["results"]) == 500 and c["truncated"], "limit clamped to 500")

# ---- the read-only tools answered in this process
res, cv = call("calc", {"expression": "cagr(100, 146.41, 4)"})
check(not res["isError"] and cv["result"] == 0.1 and cv["exact"], "calc")
res, cv = call("calc", {"expression": "__import__('os')"})
check(res["isError"] and cv["error"]["kind"] == "input", "calc refuses code")
res, fw = call("find_widgets", {"query": "policy path"})
check(not res["isError"] and 0 < len(fw["results"]) <= 12 and all(w["widgetId"] and w["backend"] for w in fw["results"]), "find_widgets")
res, bad = call("calc", {"expression": "1" * 1001})
check(res["isError"] and "too long" in bad["error"]["message"], "per-argument maxLength")
res, bad = call("sec_8k", {"symbol": "AAPL", "limit": 99})
check(res["isError"] and "from 1 to 10" in bad["error"]["message"], "integer bounds checked")
check(rpc("tools/call", {"name": "workspace_set_brief", "arguments": {"markdown": "x"}})["error"]["code"] == -32602,
      "workspace tools do not exist without a turn token")

# ---- CLI
env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
env.pop("LT_TURN_TOKEN", None)
LAUNCHER = str(ROOT / "scripts" / "launcher.py")


def cli(*args):
    p = subprocess.run([sys.executable, LAUNCHER, "query", *args, "--ui-port", str(port)], capture_output=True, env=env, timeout=120)
    return p.returncode, p.stdout.decode("utf-8"), p.stderr.decode("utf-8")


code, out, err = cli("--list")
check(code == 0 and "snapshot" in out and "bond_lookup" in out and len(out.splitlines()) >= 45, f"query --list ({code}, {err[-200:]})")
code, out, err = cli("snapshot", "symbol=AAPL", "--json")
j = json.loads(out)
check(code == 0 and j["view"] == "snapshot" and j["as_of"] == "2026-11-27" and j["sources"], "query --json")
code, out, err = cli("policy_path_table", "currency=USD", "--csv")
rows = list(csv.DictReader(io.StringIO(out, newline="")))
check(code == 0 and len(rows) == 6 and rows[0]["meeting"] == "2027-01-15" and rows[0]["note"] == 'a, "quoted" cell', f"query --csv parses ({out[:120]!r})")
check(not out.startswith("#"), "no comment lines in the CSV")
code, out, err = cli("snapshot", "symbol=AAPL", "--text")
check(code == 0 and "Sources:" in out and "As of:" in out and "AAPL" in out, "query --text footer")
code, out, err = cli("snapshot", "symbolAAPL")
check(code == 2 and "key=value" in err, "malformed parameter exits 2")
code, out, err = cli("snapshot", "symbol=AAPL", "--csv")
check(code == 1 and "table" in err and not out, "csv of a text view exits 1")
code, out, err = cli("boom_view")
check(code == 1 and "SECRETSECRET123" not in err and err.strip(), "CLI error redacted on stderr")
code, out, err = cli("../api/state")
check(code == 1 and not out, "CLI refuses a path as view")

# ---- MCP over stdio, end to end: stdout carries only JSON-RPC lines
feed = "\n".join(json.dumps(m) for m in (
    {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05", "capabilities": {}}},
    {"jsonrpc": "2.0", "method": "notifications/initialized"},
    {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
    {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "company_snapshot", "arguments": {"symbol": "AAPL"}}})) + "\n"
for argv in ([LAUNCHER, "mcp", "--ui-port", str(port)], [str(ROOT / "terminal" / "mcp_server.py"), "--ui-port", str(port)]):
    p = subprocess.run([sys.executable, *argv], input=feed.encode("utf-8"), capture_output=True, env=env, timeout=120)
    got = [json.loads(x) for x in p.stdout.decode("utf-8").splitlines()]
    check(p.returncode == 0 and [g["id"] for g in got] == [1, 2, 3], f"{argv[0].rsplit(chr(92), 1)[-1]} mcp over stdio ({p.stderr[-300:]!r})")
    check(len(got[1]["result"]["tools"]) == 19 and not got[2]["result"]["isError"], "tools listed and called over stdio")

# ---- MCP config example
cfg = json.loads((ROOT / "config" / "mcp.example.json").read_text(encoding="utf-8"))
check(list(cfg["mcpServers"]) == ["libre-terminal"], "the example connects this terminal's own server and no other: the raw one can write files")
lt = cfg["mcpServers"]["libre-terminal"]
check(lt["type"] == "stdio" and any("mcp_server.py" in a for a in lt["args"]), "libre-terminal entry runs terminal/mcp_server.py")
check(lt["command"].endswith("/.venv-v5/Scripts/python.exe") and "macOS and Linux" in cfg["_comment"] and ".venv-v5/bin/python" in cfg["_comment"]
      and "full path of this folder" in cfg["_comment"], "and the example says what to put there on each system")

httpd.shutdown()
done("test_mcp_cli")
