"""AI workspace evaluation, offline and deterministic: hand-computed questions over fixture views (equities, comps, LTM
financials, TRACE bonds, the OIS policy path, 8-K events), honesty on partial / stale / not_covered answers, calc
precision, the numeric verifier (scaled figures traced, invented ones flagged unverified), find_widgets choosing real
cards, data-bound charts and tables (raw literal arrays refused) and collision-free packing on the 40-column grid.

Each case runs the tools the way a turn does (tools.execute with a turn context, through the real UI server) and
checks the reply a grounded model would write against verify.verify_numbers.
"""

import json
import os
import random
import sys
import threading

from _common import check, done, make_tmp_dir

SCRATCH_HOME = make_tmp_dir("home-")
os.environ["USERPROFILE"] = str(SCRATCH_HOME)
os.environ["HOME"] = str(SCRATCH_HOME)
os.environ.pop("LT_TURN_TOKEN", None)

import composite  # noqa: E402
import local_paths  # noqa: E402
import server  # noqa: E402

check("ai" not in sys.modules, "terminal/ai not loaded by the server import")

from ai import tools, verify, workspaces  # noqa: E402

YF = [{"name": "Yahoo Finance", "detail": "fixture", "url": "https://finance.yahoo.com/quote/AAPL"}]
SEC = [{"name": "SEC", "detail": "EDGAR XBRL", "url": "https://www.sec.gov/edgar/search/"}]
INDEX = "https://www.sec.gov/Archives/edgar/data/320193/000032019324000123/0000320193-24-000123-index.htm"


def v_snapshot(symbol="AAPL", **_):
    return {"content": f"## {symbol}\n\nLast price $227.52, market cap $3.44T, P/E 37.4x, dividend yield 0.44%.",
            "as_of": "2026-12-04", "currency": "USD", "sources": YF}


def v_comps(symbol="AAPL", peers=None, **_):
    rows = [{"symbol": "AAPL", "name": "Apple", "mcap": 3.44e12, "ev_ebitda": 25.0, "pe": 37.4},
            {"symbol": "MSFT", "name": "Microsoft", "mcap": 3.12e12, "ev_ebitda": 21.4, "pe": 34.9},
            {"symbol": "GOOGL", "name": "Alphabet", "mcap": 2.10e12, "ev_ebitda": 18.2, "pe": 23.1}]
    return {"results": rows, "as_of": "2026-12-04", "currency": "USD", "sources": YF}


def v_financials(symbol="AAPL", statement="income", period="annual", **_):
    if symbol == "TINY":
        return {"results": [{"period": "FY2024", "revenue": 12.5}], "as_of": "2024-12-31", "status": "partial",
                "notes": ["Only the latest year is reported by the source."], "currency": "USD", "sources": SEC}
    rows = [{"period": "LTM", "date": "2024-12-28", "revenue": 395760.0, "net_income": 96150.0},
            {"period": "FY2024", "date": "2024-09-28", "revenue": 391035.0, "net_income": 93736.0},
            {"period": "FY2023", "date": "2023-09-30", "revenue": 383285.0, "net_income": 96995.0},
            {"period": "FY2019", "date": "2019-09-28", "revenue": 260174.0, "net_income": 55256.0}]
    return {"results": rows, "as_of": "2024-12-28", "currency": "USD", "convention": "USD millions", "sources": SEC}


def v_bonds(company="AAPL", **_):
    rows = [{"cusip": "037833DX5", "coupon": 4.65, "maturity": "2046-02-23", "price": 93.18, "ytm": 5.12, "amount_out": 4000000000},
            {"cusip": "037833EB2", "coupon": 2.65, "maturity": "2030-05-11", "price": 90.41, "ytm": 4.48, "amount_out": 3000000000}]
    return {"results": rows, "as_of": "2026-12-03", "currency": "USD", "convention": "TRACE last sale, yield to maturity",
            "sources": [{"name": "FINRA TRACE", "detail": "fixture", "url": "https://www.finra.org/finra-data"}]}


def v_policy(currency="USD", **_):
    rows = [{"meeting": "2027-01-28", "implied": 4.21, "change_bp": -12.0, "cumulative_bp": -12.0},
            {"meeting": "2027-03-18", "implied": 4.08, "change_bp": -13.0, "cumulative_bp": -25.0}]
    return {"results": rows, "as_of": "2026-12-04", "stale": "Swap quotes are from the previous close.",
            "sources": [{"name": "Fixture OIS", "detail": currency, "url": "https://www.federalreserve.gov/"}]}


def v_keydev(symbol="AAPL", **_):
    if "." in symbol:
        raise composite.CompositeError("SEC EDGAR 8-K key developments covers U.S. filers only.", kind="not_covered")
    rows = [{"filing_date": "2024-10-31", "event": "Earnings / Results", "severity": "Major", "items": "2.02, 9.01",
             "report_date": "2024-10-31", "form": "8-K", "description": "", "document_url": INDEX}]
    return {"results": rows, "as_of": "2024-10-31", "sources": SEC}


composite.ROUTES.update({"snapshot": v_snapshot, "comps": v_comps, "financials": v_financials, "bond_lookup": v_bonds,
                         "policy_path_table": v_policy, "key_developments": v_keydev})
PAGES = {INDEX: '<table><tr><td><a href="/Archives/edgar/data/320193/000032019324000123/a.htm">a</a></td><td>8-K</td></tr>'
                '<tr><td><a href="/Archives/edgar/data/320193/000032019324000123/ex991.htm">e</a></td><td>EX-99.1</td></tr></table>',
         "https://www.sec.gov/Archives/edgar/data/320193/000032019324000123/a.htm": "<p>Item 2.02 Results of Operations.</p>",
         "https://www.sec.gov/Archives/edgar/data/320193/000032019324000123/ex991.htm":
             "<p>Quarterly revenue of $94.9 billion, up 6 percent year over year; EPS $1.64.</p>"}
tools.sec_fetch = lambda url: PAGES[url]


class Srv(server.ThreadingHTTPServer):
    daemon_threads = True


httpd = Srv(("127.0.0.1", 0), server.Handler)
port = httpd.server_address[1]
threading.Thread(target=httpd.serve_forever, daemon=True).start()

WS = workspaces.create("Eval")
ctx = tools.TurnContext("turn-eval", WS["id"], port)


def run(name, **args):
    tid, payload, err = tools.execute(name, args, ctx)
    return tid, payload, err


def answer(text, *, verified=(), unverified=()):
    """A grounded reply: the listed figures trace to this turn's answers, the others are flagged."""
    r = verify.verify_numbers(text, ctx.payloads())
    got_v = [x["raw"] for x in r["verified"]]
    got_u = [x["raw"] for x in r["unverified"]]
    return got_v == list(verified) and got_u == list(unverified), (got_v, got_u)


CASES = 0


def case(name, cond, info=""):
    global CASES
    CASES += 1
    check(cond, f"case {CASES}: {name} {info}")


# 1 equities: snapshot quote, market cap in trillions, a multiple
_, snap, err = run("company_snapshot", symbol="AAPL")
ok, info = answer("AAPL last traded at $227.52 (market cap $3.44T, P/E 37.4x, yield 0.44%).",
                  verified=["$227.52", "$3.44T", "37.4x", "0.44%"])
case("equity snapshot figures traced to the card text", not err and ok, info)

# 2 comps: the group's average EV/EBITDA, computed by calc, never in the head
_, comps, _ = run("company_comps", symbol="AAPL")
tid_med, med, _ = run("calc", expression="avg([25.0, 21.4, 18.2])", label="Average EV/EBITDA")
case("comps average via calc", abs(med["result"] - 64.6 / 3) < 1e-12 and med["exact"], med.get("result"))
ok, info = answer("The group's average EV/EBITDA is 21.5x against Apple's 25.0x and Alphabet's 18.2x.",
                  verified=["21.5x", "25.0x", "18.2x"])
case("comps reply traced", ok, info)

# 3 comps: Apple's premium to Microsoft, in percent
_, prem, _ = run("calc", expression="(25.0 / 21.4 - 1) * 100")
case("premium to a peer", abs(prem["result"] - 16.822429906542) < 1e-9, prem["result"])
ok, info = answer("Apple trades at a 16.8% premium to Microsoft's 21.4x.", verified=["16.8%", "21.4x"])
case("premium reply traced to calc", ok, info)

# 4 LTM financials from the SEC answer, scaled from USD millions
tid_fin, fin, err = run("company_financials", symbol="AAPL", statement="income")
case("financials through the audited view", not err and fin["view"] == "financials" and fin["convention"] == "USD millions"
     and fin["sources"] == SEC and fin["total_rows"] == 4)
ok, info = answer("LTM revenue was $395.8bn and LTM net income $96.2 billion.", verified=["$395.8bn", "$96.2 billion"])
case("LTM figures traced across the millions-to-billions scale", ok, info)

# 5 growth: FY2024 over FY2023
_, g, _ = run("calc", expression="(391035 / 383285 - 1) * 100")
case("revenue growth by calc", abs(g["result"] - 2.02199407751934) < 1e-9, g["result"])
ok, info = answer("Revenue grew 2.02% in FY2024.", verified=["2.02%"])
case("growth reply traced", ok, info)

# 6 CAGR over five fiscal years
_, cg, _ = run("calc", expression="cagr(260174, 391035, 5)")
hand = (391035 / 260174) ** (1 / 5) - 1
case("five-year CAGR by calc", abs(cg["result"] - hand) < 1e-12 and round(cg["result"] * 100, 2) == 8.49, cg["result"])
ok, info = answer("Revenue compounded at 8.49% a year from FY2019 to FY2024.", verified=["8.49%"])
case("CAGR reply traced (8.49% vs the fraction 0.0849)", ok, info)

# 7 net margin with named variables
_, nm, _ = run("calc", expression="net_income / revenue", vars={"net_income": 93736, "revenue": 391035}, label="FY2024 net margin")
case("net margin with vars", abs(nm["result"] - 93736 / 391035) < 1e-15)
ok, info = answer("FY2024 net margin: 23.97%.", verified=["23.97%"])
case("margin reply traced", ok, info)

# 8 TRACE bonds: coupon, yield, price, size
_, bonds, _ = run("bond_lookup", company="AAPL")
ok, info = answer("The 4.65% notes due 2046 last traded at 93.18 for a 5.12% yield; $4bn outstanding.",
                  verified=["4.65%", "93.18", "5.12%", "$4bn"])
case("TRACE bond figures traced, maturity year ignored", ok and bonds["convention"].startswith("TRACE"), info)

# 9 the spread between two bonds' yields, in basis points
_, sp, _ = run("calc", expression="(5.12 - 4.48) * 100")
case("yield spread in bp by calc", abs(sp["result"] - 64.0) < 1e-9, sp["result"])
ok, info = answer("The 2046s yield 64 bp more than the 2030s.", verified=["64 bp"])
case("bp spread traced", ok, info)

# 10 OIS policy path: implied rate and cumulative cuts
tid_pol, pol, _ = run("policy_path", currency="USD")
ok, info = answer("Markets price 25 bps of cuts by the 2027-03-18 meeting, to an implied 4.08%.", verified=["25 bps", "4.08%"])
case("policy path figures traced, meeting date ignored", ok, info)

# 11 stale honesty: the answer says the quotes are stale
case("stale policy path carries its status and note", pol["status"] == "stale" and "previous close" in json.dumps(pol))

# 12 partial honesty
_, part, _ = run("company_financials", symbol="TINY")
case("partial answer keeps status partial and its note", part["status"] == "partial" and part["notes"])

# 13 not_covered honesty: a non-U.S. listing on a U.S.-only tool
_, nc, err = run("sec_8k", symbol="SAP.DE")
case("8-K for a non-U.S. listing: not_covered, no data", err and nc["error"]["kind"] == "not_covered" and "results" not in nc)

# 14 8-K event: items decoded, exhibit text read, figures traced
tid_8k, k8, err = run("sec_8k", symbol="AAPL")
case("8-K list and Exhibit 99.1 text", not err and k8["results"][0]["items"] == "2.02, 9.01"
     and k8["results"][0]["accession"] == "0000320193-24-000123" and "$94.9 billion" in k8["document"]["text"])
ok, info = answer("Apple's Item 2.02 8-K of 2024-10-31 (Exhibit 99.1) reported revenue of $94.9 billion and EPS of $1.64.",
                  verified=["$94.9 billion", "$1.64"])
case("8-K reply traced; item, exhibit and date ignored", ok, info)
case("8-K sources carry the EDGAR filing URL", any(s.get("url") == INDEX for s in k8["sources"]))

# 15 a hallucinated figure is flagged with its position
text = "Revenue was $391.0bn and services revenue was $71.3bn."
r = verify.verify_numbers(text, ctx.payloads())
u = r["unverified"]
case("invented figure flagged unverified", [x["raw"] for x in u] == ["$71.3bn"] and text[u[0]["start"]:u[0]["end"]].strip() == "$71.3bn")

# 16 an invented percentage and a wrong rounding are both flagged
ok, info = answer("Growth was 2.0% (not 2.9%), margin 24.0%, and 31.5% abroad.", verified=["2.0%", "24.0%"], unverified=["2.9%", "31.5%"])
case("tolerance follows the printed decimals and 0.5 %", ok, info)

# 17 dates, years, filings, list indices, small counts and tickers are not figures
r = verify.verify_numbers("1. In 2024 the 10-K and 8-K (Item 7, Exhibit 99.1) filed 2024-11-01 covered 3 segments of 7203.T and BRK.B.\n2. Q4 FY2025.",
                          ctx.payloads())
case("non-figures ignored", r["checked"] == 0, r)

# 18 negative and unsigned forms of the same change
ctx2 = tools.TurnContext("t-neg", WS["id"], port)
ctx2.record("x1", "query_view", {}, {"results": [{"chg_pct": -3.2}], "sources": []}, False)
r = verify.verify_numbers("The index fell 3.2% (-3.2% on the day).", ctx2.payloads())
case("signed changes traced", len(r["verified"]) == 2 and not r["unverified"], r)

# 19 calc precision and no-answer cases
case("calc removes float noise", tools.calc("0.1 + 0.2")["result"] == 0.3)
dz = tools.calc("revenue / shares", {"revenue": 10, "shares": 0})
case("division by zero: None with a note, never NaN", dz["result"] is None and not dz["exact"] and dz["note"])
try:
    tools.calc("__import__('os')")
    case("calc refuses code", False)
except Exception as e:  # noqa: BLE001
    case("calc refuses code", type(e).__name__ == "ExprError")
_, bad, err = run("calc", expression="2 +", vars=None)
case("a malformed expression is a typed input error", err and bad["error"]["kind"] == "input")
_, bad, err = run("calc", expression="a * 2", vars={"a": True})
case("a boolean variable is refused", err and bad["error"]["kind"] == "input")

# 20 find_widgets picks real cards, at most 12
_, fw, _ = run("find_widgets", query="yield curve")
ids = [w["widgetId"] for w in fw["results"]]
case("find_widgets: yield curve", ids[0] in ("x_yield_curves", "x_yield_curve_table") and len(ids) <= 12, ids[:4])
_, fw, _ = run("find_widgets", query="policy path")
case("find_widgets: policy path", {"x_policy_path", "x_policy_path_table"} <= {w["widgetId"] for w in fw["results"][:3]})
_, fw, _ = run("find_widgets", query="8-K key developments")
kd = next(w for w in fw["results"] if w["widgetId"] == "x_key_developments")
case("find_widgets: 8-K feed, coverage us_only, parameters listed", fw["results"][0]["widgetId"] == "x_key_developments"
     and kd["coverage"] == "us_only" and any(p["name"] == "symbol" for p in kd["params"]))
_, fw, _ = run("find_widgets", query="markets rates")
case("find_widgets caps a broad query at 12", len(fw["results"]) == 12 and fw["truncated"] and fw["total_rows"] > 12)
cat = workspaces.widget_catalog()
case("every find_widgets answer is a real card", all((w["backend"], w["widgetId"]) in cat for w in fw["results"]))
_, fw, _ = run("find_widgets", query="corporate bonds", category="credit")
case("category filter", fw["results"] and all("credit" in (w["category"] + w["dashboard"]).lower() for w in fw["results"]))

# 21 live workspace build: cards from find_widgets, a data-bound chart and table, a brief
for wid_, params in (("x_snapshot", {"symbol": "AAPL"}), ("x_financials", {"symbol": "AAPL", "period": "annual"}),
                     ("x_key_developments", {"symbol": "AAPL"}), ("x_policy_path_table", {"currency": "USD"})):
    _, r, err = run("workspace_add_card", widgetId=wid_, backend="x", params=params)
    case(f"add card {wid_}", not err and r["ok"], r.get("error"))
_, r, err = run("workspace_add_card", widgetId="x_key_developments", params={"symbol": "7203.T"})
case("a U.S.-only card for a Tokyo listing is refused", err and r["error"]["kind"] == "not_covered")
_, r, err = run("workspace_add_chart", tool_call_id=tid_fin, x_field="period", y_fields=["revenue", "net_income"], title="Revenue", chart_type="bar")
case("chart bound to the financials answer", not err and r["ok"])

# 22 raw literal arrays are refused, at the schema and in the store
_, r, err = run("workspace_add_chart", tool_call_id=tid_fin, x_field="period", y_fields=["revenue"], y=[1, 2, 3])
case("chart with a literal y array refused by the schema", err and "y" in r["error"]["message"])
try:
    workspaces.add_chart(WS["id"], {"tool_call_id": tid_fin, "x_field": "period", "y_fields": ["revenue"], "values": [1, 2]}, ctx.cache)
    case("chart with literal values refused by the store", False)
except workspaces.WorkspaceError:
    case("chart with literal values refused by the store", True)
_, r, err = run("workspace_add_chart", tool_call_id=tid_fin, x_field="period", y_fields=["date"])
case("a text column cannot be charted", err)
_, r, err = run("workspace_add_chart", tool_call_id=tid_med, x_field="x", y_fields=["result"])
case("a calc result has no rows to chart", err)
_, r, err = run("workspace_add_chart", tool_call_id="t999", x_field="period", y_fields=["revenue"])
case("an unknown tool_call_id cannot be charted", err and r["error"]["kind"] == "not_found")

# 23 tables from a recorded answer and from calc results
_, r, err = run("workspace_add_table", tool_call_id=tid_pol, columns=["meeting", "implied", "cumulative_bp"], title="OIS path")
case("table of selected columns", not err)
_, r, err = run("workspace_add_table", calc_call_ids=[tid_med], title="Derived")
case("table of calc results", not err)
_, r, err = run("workspace_add_table", calc_call_ids=[tid_fin])
case("a data answer is not a calc result", err)
_, r, err = run("workspace_add_table", tool_call_id=tid_pol, columns=["meeting", "invented_col"])
case("a column the answer does not have is refused", err)
_, r, err = run("workspace_set_brief", markdown="## Apple\n\nLTM revenue $395.8bn; group average EV/EBITDA 21.5x; buybacks $110bn.")
case("brief stored with its unverified figure named", not err and r["unverified"] == ["$110bn"])

ws = workspaces.get(WS["id"])
kinds = [i["kind"] for i in ws["items"]]
table = next(i for i in ws["items"] if i["kind"] == "table" and i["title"] == "OIS path")
derived = next(i for i in ws["items"] if i["kind"] == "table" and i["title"] == "Derived")
chart = next(i for i in ws["items"] if i["kind"] == "chart")
case("workspace holds brief, 4 cards, chart and 2 tables", kinds.count("card") == 4 and kinds[0] == "brief" and kinds.count("table") == 2)
case("table rows are the view's rows", table["rows"][1] == {"meeting": "2027-03-18", "implied": 4.08, "cumulative_bp": -25.0})
case("calc table row", derived["rows"] == [{"label": "Average EV/EBITDA", "expression": "avg([25.0, 21.4, 18.2])", "result": med["result"]}])
case("chart rows copied, not typed", [r["revenue"] for r in chart["rows"]] == [395760.0, 391035.0, 383285.0, 260174.0])
brief = ws["items"][0]
case("brief across the full width at the top", (brief["x"], brief["y"], brief["w"]) == (0, 0, 40))

# 24 collision-free packing of the built workspace and of random item sets
items = ws["items"]
case("built workspace: inside 40 columns, no overlap", all(i["x"] >= 0 and i["x"] + i["w"] <= 40 and i["y"] >= 0 for i in items)
     and not workspaces.overlaps(items))
rng = random.Random(20261206)
bad = 0
for _ in range(150):
    n = rng.randint(1, 16)
    its = [{"id": f"i{k}", "kind": rng.choice(workspaces.KINDS), "w": rng.randint(1, 50), "h": rng.randint(1, 70)} for k in range(n)]
    for it in its[: rng.randint(0, 3)]:
        it.update(placed=True, x=rng.randint(-2, 39), y=rng.randint(-2, 30))
    out = workspaces.pack_layout(its)
    if workspaces.overlaps(out) or any(i["x"] < 0 or i["x"] + i["w"] > 40 or i["y"] < 0 for i in out) or out != workspaces.pack_layout(its):
        bad += 1
case("150 random layouts: no overlap, in bounds, deterministic", bad == 0, bad)

# 25 the export keeps only real cards and data-bound blocks
exp = workspaces.to_user_dashboard(ws)
case("export: 4 real cards and 4 data-bound blocks", len(exp["dashboard"]["tabs"][0]["items"]) == 4 and len(exp["dashboard"]["aiBlocks"]) == 4
     and server.validate_state({"v": 1, "dashboards": {exp["id"]: exp["dashboard"]}}) is None)
case("state.json never written", not local_paths.STATE_FILE.exists())

# 26 the 8-card cap holds during a build
for sym in ("MSFT", "GOOGL", "AMZN", "META"):
    run("workspace_add_card", widgetId="x_snapshot", params={"symbol": sym})
_, r, err = run("workspace_add_card", widgetId="x_snapshot", params={"symbol": "NVDA"})
case("ninth card refused with a limit error", err and r["error"]["kind"] == "limit")

# 27 links in replies: only data-source hosts or this turn's source URLs
s = verify.sanitize_links("[Yahoo](https://finance.yahoo.com/quote/AAPL) [FRED](https://fred.stlouisfed.org/series/DGS10) "
                          "[x](https://evil.example/?wl=AAPL) https://www.sec.gov/ok", ctx.sources)
case("link allowlist", s["allowed_urls"] == ["https://finance.yahoo.com/quote/AAPL", "https://fred.stlouisfed.org/series/DGS10",
                                             "https://www.sec.gov/ok"] and "evil" not in s["text"])

case("tool calls recorded with their ids", ctx.calls >= 30 and all(k.startswith("t") for k in ctx.cache))
check(CASES >= 25, f"at least 25 evaluation cases ({CASES})")
done("test_ai_eval")
