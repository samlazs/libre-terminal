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
import re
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

from ai import datasets, skills, tools, verify, workspaces  # noqa: E402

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


CALLS = {"": ("Q4 FY2026", "2026-11-02", "Yahoo Finance", "We expect revenue of $142.5 billion."), "previous": ("Q3 FY2026", "2026-07-30", "DefeatBeta", "We expect revenue of $139.0 billion.")}
calls_asked = []


def v_transcript(symbol="AAPL", report=None, **more):
    calls_asked.append({"symbol": symbol, "report": report, **more})
    title, day, source, guide = CALLS[report or ""]
    said = [("Ada Chief", "Prepared remarks", f"Paragraph {i}. " + "Demand was steady across regions. " * 27) for i in range(90)]
    said[60] = ("Bo Money", "Prepared remarks", guide)
    said += [("Ann Question", "Q&A", "Is that guidance cautious?"), ("Bo Money", "Q&A", "We would not read too much into it.")]
    rows = [{"turn": i + 1, "section": part, "speaker": who, **({"role": "CFO", "at": "0:01:00"} if source == "Yahoo Finance" else {}), "speech": words} for i, (who, part, words) in enumerate(said)]
    return {"results": rows, "as_of": day, "notes": [f"{title} call of {day}. The report before it: 2026Q3 2026-07-30."], "sources": [{"name": source, "detail": "fixture", "url": ""}]}


composite.ROUTES.update({"earnings_transcript": v_transcript, "snapshot": v_snapshot, "comps": v_comps, "financials": v_financials, "bond_lookup": v_bonds,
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
    # These abbreviated replies were tests of numeric coverage. Require the actual
    # row, text offset or expression even when the claim cannot be disambiguated.
    got_v, got_u = [], []
    for x in r["figures"]:
        rows = [x["fact"]] if x["fact"] else x.get("candidates", [])
        (got_v if rows else got_u).append(x["raw"])
        if rows:
            check(all(c["id"] and c["value"] is not None for c in rows), "trace has source coordinates")
            check(x["state"] not in ("Calculated", "Matched to source"), "abbreviated claim cannot prove identity")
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
u = [x for x in r["figures"] if not x.get("candidates") and not x["fact"]]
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
case("signed changes traced", len(r["unverified"]) == 2 and all(x["state"] == "Unclear" and x["candidates"][0]["value"] == -3.2 for x in r["figures"]), r)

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
_, r, err = run("workspace_set_brief", markdown="## Apple\n\nAAPL LTM revenue $395.8bn; group average EV/EBITDA 21.5x; buybacks $110bn.")
case("brief stored with its unverified figure named", not err and r["unverified"] == ["$395.8bn", "21.5x", "$110bn"])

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
case("the text at the top left, half the grid wide", (brief["x"], brief["y"], brief["w"]) == (0, 0, 20))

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
kept = exp["dashboard"]["tabs"][0]["items"]
case("export: 4 real cards and 4 data-bound blocks", len(kept) == 8 and sum("block" in i for i in kept) == 4 and not exp["left"]
     and [(i["x"], i["y"], i["w"], i["h"]) for i in kept] == [(i["x"], i["y"], i["w"], i["h"]) for i in ws["items"]]
     and server.validate_state({"v": 1, "dashboards": {exp["id"]: exp["dashboard"]}}) is None)
case("state.json never written", not local_paths.STATE_FILE.exists())

# 26 the 12-card cap holds during a build
for sym in ("MSFT", "GOOGL", "AMZN", "META", "TSLA", "NFLX", "ORCL", "IBM"):
    run("workspace_add_card", widgetId="x_snapshot", params={"symbol": sym})
_, r, err = run("workspace_add_card", widgetId="x_snapshot", params={"symbol": "NVDA"})
case("thirteenth card refused with a limit error", err and r["error"]["kind"] == "limit")

# 27 links in replies: only data-source hosts or this turn's source URLs
s = verify.sanitize_links("[Yahoo](https://finance.yahoo.com/quote/AAPL) [FRED](https://fred.stlouisfed.org/series/DGS10) "
                          "[x](https://evil.example/?wl=AAPL) https://www.sec.gov/ok", ctx.sources)
case("link allowlist", s["allowed_urls"] == ["https://finance.yahoo.com/quote/AAPL", "https://fred.stlouisfed.org/series/DGS10",
                                             "https://www.sec.gov/ok"] and "evil" not in s["text"])

# 28 calc batch: gross margin and five-year CAGR in one call, hand-computed
tid_b, b, err = run("calc", items=[{"label": "gm", "expression": "(391035-210352)/391035"},
                                   {"label": "cagr5", "expression": "cagr(260174, 391035, 5)"}])
gm_hand, cagr_hand = 180683 / 391035, (391035 / 260174) ** (1 / 5) - 1
case("batch calc: gm = 180683 / 391035", not err and b["batch"] is True and b["count"] == 2 and b["results"][0]["result"] == 0.462063498152339
     and abs(b["results"][0]["result"] - gm_hand) < 1e-14, b.get("results"))
case("batch calc: cagr5 = (391035 / 260174) ** (1 / 5) - 1", abs(b["results"][1]["result"] - cagr_hand) < 1e-14
     and round(b["results"][1]["result"], 10) == 0.0849015943, b["results"][1]["result"])
case("batch calc: by_label", b["by_label"] == {"gm": b["results"][0]["result"], "cagr5": b["results"][1]["result"]}
     and all(r["exact"] for r in b["results"]))
_, bv, err = run("calc", vars={"a": 2}, items=[{"label": "x", "expression": "a * 3"}, {"label": "y", "expression": "a * 3", "vars": {"a": 5}}])
case("batch calc: shared vars, an item's own vars win", not err and bv["by_label"] == {"x": 6, "y": 15}, bv.get("by_label"))
_, bz, err = run("calc", items=[{"label": "z", "expression": "1 / 0"}])
case("batch calc: no answer is None with a note", not err and bz["results"][0]["result"] is None and bz["results"][0]["note"])
_, bad, err = run("calc", expression="1+1", items=[{"expression": "2"}])
case("calc: expression and items together refused", err and bad["error"]["kind"] == "input")
_, bad, err = run("calc")
case("calc: neither expression nor items refused", err and bad["error"]["kind"] == "input")
_, bad, err = run("calc", items=[{"expression": "1"}] * 26)
case("calc: more than 25 items refused", err)
_, bad, err = run("calc", items=[{"expression": "__import__('os')"}])
case("calc: code in a batch item refused", err and bad["error"]["kind"] == "input")
_, single, _ = run("calc", expression="cagr(100, 146.41, 4)", label="x")
case("single calc unchanged", single["result"] == 0.1 and single["label"] == "x" and "batch" not in single)

WS2 = workspaces.create("Grounded layout")
ctx_main, ctx = ctx, tools.TurnContext("turn-eval-2", WS2["id"], port)
ctx.cache.update(ctx_main.cache)
ctx.calls = ctx_main.calls
ctx.sources = list(ctx_main.sources)
_, r, err = run("workspace_add_table", calc_call_ids=[tid_b], title="Batch")
ws2 = workspaces.get(WS2["id"])
case("a batch calc unpacks into a 2-row table", not err and ws2["items"][0]["rows"] == [
    {"label": "gm", "expression": "(391035-210352)/391035", "result": b["results"][0]["result"]},
    {"label": "cagr5", "expression": "cagr(260174, 391035, 5)", "result": b["results"][1]["result"]}], r.get("error"))
run("workspace_remove_card", card_id=r["item_id"])

# 29 charts: reference lines computed from the bound data (population std), combo, scatter, extra series
ctx.record("x10", "query_view", {}, {"results": [{"p": "A", "v": 10, "m": 1.0}, {"p": "B", "v": 20, "m": 2.0}, {"p": "C", "v": 30, "m": 3.0}],
                                     "as_of": "2026-12-04", "sources": YF}, False)
_, r, err = run("workspace_add_chart", tool_call_id="x10", x_field="p", y_fields=["v"], chart_type="bar", title="Ref",
                ref_lines=[{"stat": "mean"}, {"stat": "median", "label": "Median"}, {"stat": "plus_1sd"}, {"stat": "minus_1sd", "field": "v"}],
                y_format="number", y_label="Value", x=0, y=0, w=20, h=10)
g = next(i for i in workspaces.get(WS2["id"])["items"] if i["id"] == r.get("item_id"))
sd = (200 / 3) ** 0.5                       # population std of 10, 20, 30: sqrt(((10-20)^2 + 0 + (30-20)^2) / 3)
vals = [x["value"] for x in g["ref_lines"]]
case("ref lines: mean 20, median 20, mean +/- population std", not err and vals[:2] == [20.0, 20.0]
     and abs(vals[2] - 28.164965809277263) < 1e-12 and abs(vals[3] - 11.83503419072274) < 1e-12
     and abs(vals[2] - (20 + sd)) < 1e-12 and [x["label"] for x in g["ref_lines"]][1] == "Median" and g["y_format"] == "number", vals)
case("chart placed where asked", (g["x"], g["y"], g["w"], g["h"]) == (0, 0, 20, 10) and not g.get("_auto"))
_, r, err = run("workspace_add_chart", tool_call_id="x10", x_field="p", y_fields=["v"], ref_lines=[{"label": "target", "value": 25}])
case("a literal ref line value is refused", err and r["error"]["kind"] == "input" and "value" in r["error"]["message"])
_, r, err = run("workspace_add_chart", tool_call_id="x10", x_field="p", y_fields=["v"], ref_lines=[{"calc_call_id": tid_b, "calc_label": "gm"}])
gr = next((i for i in workspaces.get(WS2["id"])["items"] if i["id"] == r.get("item_id")), {})
case("a ref line from a batch calc label", not err and gr["ref_lines"][0]["value"] == b["by_label"]["gm"], r.get("error"))
_, r, err = run("workspace_add_chart", tool_call_id="x10", x_field="p", y_fields=["v"], ref_lines=[{"calc_call_id": tid_b}])
case("a batch calc ref line without its label is refused", err)
_, r, err = run("workspace_add_chart", tool_call_id="x10", x_field="p", y_fields=["v"], y2_fields=["m"], chart_type="combo",
                y_format="mn_usd", y2_format="fraction_pct", y2_label="Margin")
gc = next((i for i in workspaces.get(WS2["id"])["items"] if i["id"] == r.get("item_id")), {})
case("combo: bars on y1, y2 line, declared formats", not err and gc["y2_fields"] == ["m"] and gc["rows"][2] == {"p": "C", "v": 30, "m": 3.0}
     and gc["y2_format"] == "fraction_pct" and gc["y2_label"] == "Margin", r.get("error"))
_, r, err = run("workspace_add_chart", tool_call_id="x10", x_field="p", y_fields=["v"], chart_type="combo")
case("combo without a second series refused", err)
_, r, err = run("workspace_add_chart", tool_call_id="x10", x_field="p", y_fields=["v"], y_format="billions")
case("an undeclared format refused", err)
_, r, err = run("workspace_add_chart", tool_call_id=tid_med, x_field="p", y_fields=["v"])
case("a calc answer has no rows to chart", err)
tid_cmp = next(k for k, v in ctx.cache.items() if v["name"] == "company_comps")
_, r, err = run("workspace_add_chart", tool_call_id=tid_cmp, x_field="pe", y_fields=["ev_ebitda"], chart_type="scatter",
                label_field="symbol", size_field="mcap", x_format="multiple", y_format="multiple")
gs = next((i for i in workspaces.get(WS2["id"])["items"] if i["id"] == r.get("item_id")), {})
case("scatter: numeric x, labels and sizes from the answer", not err and gs["rows"][1] == {"pe": 34.9, "ev_ebitda": 21.4, "symbol": "MSFT", "mcap": 3.12e12}
     and gs["label_field"] == "symbol" and gs["size_field"] == "mcap", r.get("error"))
_, r, err = run("workspace_add_chart", tool_call_id=tid_cmp, x_field="symbol", y_fields=["pe"], chart_type="scatter")
case("scatter needs a numeric x", err)
_, r, err = run("workspace_add_chart", tool_call_id="x10", x_field="p", y_fields=["v"],
                extra_series=[{"tool_call_id": tid_fin, "x_field": "period", "y_field": "revenue", "label": "Revenue", "axis": "y2"}])
ge = next((i for i in workspaces.get(WS2["id"])["items"] if i["id"] == r.get("item_id")), {})
case("extra series merged from another recorded answer", not err and ge["extra_series"][0]["points"][1] == ["FY2024", 391035.0]
     and ge["extra_series"][0]["axis"] == "y2" and SEC[0] in ge["sources"] and YF[0] in ge["sources"], r.get("error"))
_, r, err = run("workspace_add_chart", tool_call_id="x10", x_field="p", y_fields=["v"],
                extra_series=[{"tool_call_id": "x10", "x_field": "p", "y_field": "v", "points": [[1, 2]]}])
case("an extra series with literal points refused", err and r["error"]["kind"] == "input")
for lit in ({"values": [1, 2]}, {"data": [1]}, {"points": [[1, 2]]}, {"series": [1]}):
    _, r, err = run("workspace_add_chart", tool_call_id="x10", x_field="p", y_fields=["v"], **lit)
    case(f"chart literal {list(lit)[0]} refused by the schema", err)
for lit in ({"x": [1, 2, 3]}, {"y": [1, 2]}, {"values": [1]}, {"points": [1]}, {"series": [1]}, {"data": [1]}):
    try:
        workspaces.add_chart(WS2["id"], dict({"tool_call_id": "x10", "x_field": "p", "y_fields": ["v"]}, **lit), ctx.cache)
        case(f"store refuses literal {list(lit)[0]}", False)
    except workspaces.WorkspaceError:
        case(f"store refuses literal {list(lit)[0]}", True)

# 30 tables: a left join on symbol, declared headers and formats, sort with the pinned peer rows kept last
ctx.record("x11", "query_view", {}, {"results": [{"symbol": "msft", "fwd_eps": 13.1}, {"symbol": "AAPL", "fwd_eps": 7.4}],
                                     "as_of": "2026-12-04", "sources": [{"name": "Fixture EPS", "detail": "", "url": ""}]}, False)
_, r, err = run("workspace_add_table", tool_call_id=tid_cmp, columns=["symbol", "pe"], join_calls=[{"tool_call_id": "x11", "on": "symbol",
                "columns": ["fwd_eps"]}], column_labels={"pe": "P/E", "fwd_eps": "Fwd EPS"}, column_formats={"pe": "multiple", "fwd_eps": "usd"},
                title="Joined", x=20, y=0, w=20, h=10)
tj = next((i for i in workspaces.get(WS2["id"])["items"] if i["id"] == r.get("item_id")), {})
case("join on symbol (case-insensitive), a missing match is None", not err and tj["columns"] == ["symbol", "pe", "fwd_eps"] and tj["rows"] == [
    {"symbol": "AAPL", "pe": 37.4, "fwd_eps": 7.4}, {"symbol": "MSFT", "pe": 34.9, "fwd_eps": 13.1}, {"symbol": "GOOGL", "pe": 23.1, "fwd_eps": None}],
     r.get("error"))
case("join: headers, formats and both sources kept", tj.get("column_labels") == {"pe": "P/E", "fwd_eps": "Fwd EPS"}
     and tj.get("column_formats") == {"pe": "multiple", "fwd_eps": "usd"} and len(tj["sources"]) == 2)
for bad_args, what in (({"column_formats": {"pe": "billions"}}, "undeclared format"), ({"column_labels": {"nope": "X"}}, "label of no column"),
                       ({"column_labels": {"pe": "<b>x</b>"}}, "HTML header"), ({"sort_by": "nope"}, "sort by no column"),
                       ({"join_calls": [{"tool_call_id": "x11", "on": "ticker", "columns": ["fwd_eps"]}]}, "join on a missing key"),
                       ({"join_calls": [{"tool_call_id": "x11", "on": "symbol", "columns": ["eps"]}]}, "join of a missing column"),
                       ({"calc_call_ids": [tid_b]}, "tool_call_id and calc_call_ids together")):
    _, r, err = run("workspace_add_table", tool_call_id=tid_cmp, columns=["symbol", "pe"], **bad_args)
    case(f"table refused: {what}", err)
ctx.record("x12", "company_comps", {}, {"results": [{"symbol": "A", "pe": 30.0}, {"symbol": "B", "pe": None}, {"symbol": "C", "pe": 10.0},
                                                   {"symbol": "D", "pe": 20.0}, {"name": "Peer median", "pe": 20.0, "_pin": True}],
                                       "sources": YF}, False)
_, r, err = run("workspace_add_table", tool_call_id="x12", columns=["symbol", "pe"], sort_by="pe")
ta = next((i for i in workspaces.get(WS2["id"])["items"] if i["id"] == r.get("item_id")), {})
case("sort asc, missing value last, pinned peer median at the bottom", not err and [x["symbol"] for x in ta["rows"]] == ["C", "D", "A", "B", None]
     and ta["rows"][-1] == {"symbol": None, "pe": 20.0, "_pin": True}, [x.get("symbol") for x in ta.get("rows", [])])
_, r, err = run("workspace_add_table", tool_call_id="x12", columns=["symbol", "pe"], sort_by="pe", sort_dir="desc")
td = next((i for i in workspaces.get(WS2["id"])["items"] if i["id"] == r.get("item_id")), {})
case("sort desc keeps missing values and the pinned row last", [x["symbol"] for x in td["rows"]] == ["A", "D", "C", "B", None])
for t in (r["item_id"], ta["id"]):
    run("workspace_remove_card", card_id=t)

# 31 KPI strip: tiles bound to a row index, a matched row and batch calc labels; literal values refused
_, r, err = run("workspace_add_kpi_strip", title="AAPL", tiles=[
    {"label": "LTM revenue", "tool_call_id": tid_fin, "field": "revenue", "format": "mn_usd"},
    {"label": "FY2024 revenue", "tool_call_id": tid_fin, "field": "revenue", "row_index": 1, "format": "mn_usd", "sub": "SEC, USD millions"},
    {"label": "FY2023 revenue", "tool_call_id": tid_fin, "field": "revenue", "match": {"column": "period", "equals": "FY2023"},
     "delta_calc_call_id": tid_b, "delta_calc_label": "cagr5", "delta_format": "delta_fraction_pct"},
    {"label": "Gross margin", "calc_call_id": tid_b, "calc_label": "gm", "format": "fraction_pct"}])
k = next((i for i in workspaces.get(WS2["id"])["items"] if i["id"] == r.get("item_id")), {})
case("KPI tiles bound by row index, match and batch calc label", not err and [t["value"] for t in k["tiles"]] == [395760.0, 391035.0, 383285.0,
     b["by_label"]["gm"]] and k["tiles"][2]["delta"] == b["by_label"]["cagr5"] and k["tiles"][2]["source"]["match"]["equals"] == "FY2023"
     and k["tiles"][1]["sub"] == "SEC, USD millions" and (k["w"], k["h"]) == (40, 6), r.get("error"))
for tile, what in (({"label": "x", "value": 5}, "a literal value"), ({"label": "x", "tool_call_id": tid_fin, "field": "revenue", "delta": 1}, "a literal delta"),
                   ({"label": "x", "tool_call_id": tid_fin, "field": "revenue", "row_index": 9}, "a row outside the answer"),
                   ({"label": "x", "tool_call_id": tid_fin, "field": "revenue", "match": {"column": "period", "equals": "FY1999"}}, "a match of no row"),
                   ({"label": "x", "tool_call_id": tid_fin, "field": "period"}, "a text cell without format text"),
                   ({"label": "x", "calc_call_id": tid_b}, "a batch calc without its label"),
                   ({"label": "x", "calc_call_id": tid_fin}, "a data answer as calc"),
                   ({"label": "x", "tool_call_id": tid_fin, "field": "revenue", "format": "billions"}, "an undeclared format"),
                   ({"label": "<img src=x>", "tool_call_id": tid_fin, "field": "revenue"}, "an HTML label")):
    _, r2, err = run("workspace_add_kpi_strip", tiles=[tile])
    case(f"KPI tile refused: {what}", err)
_, r2, err = run("workspace_add_kpi_strip", tiles=[{"label": "Period", "tool_call_id": tid_fin, "field": "period", "format": "text"}])
case("a text tile with format text", not err)
run("workspace_remove_card", card_id=r2["item_id"])
exp2 = workspaces.to_user_dashboard(workspaces.get(WS2["id"]))
kept2 = [i["block"] for i in exp2["dashboard"]["tabs"][0]["items"] if "block" in i]
case("export carries the KPI strip as a card", any(blk["kind"] == "kpi" and blk["tiles"][0]["value"] == 395760.0 for blk in kept2)
     and server.validate_state({"v": 1, "dashboards": {exp2["id"]: exp2["dashboard"]}}) is None)

# 32 workspace_get: exact grid slots; workspace_update_card moves any kind without overlap
_, gw, err = run("workspace_get")
pos = {i["id"]: (i["kind"], i["x"], i["y"], i["w"], i["h"]) for i in gw["items"]}
case("workspace_get: kinds, ids and exact positions", not err and gw["grid_cols"] == 40 and gw["items_count"] == len(gw["items"])
     and gw["items_left"] == 24 - len(gw["items"]) and gw["cards_left"] == 12 and pos[g["id"]] == ("chart", 0, 0, 20, 10)
     and pos[tj["id"]][0] == "table" and pos[tj["id"]][3:] == (20, 10) and pos[k["id"]][0] == "kpi" and pos[k["id"]][3:] == (40, 6)
     and not workspaces.overlaps(workspaces.get(WS2["id"])["items"]), pos)
_, r, err = run("workspace_update_card", card_id=tj["id"], x=0, y=40, w=24, h=8, title="Joined peers")
_, gw, _ = run("workspace_get")
tj2 = next(i for i in gw["items"] if i["id"] == tj["id"])
case("a table moved and resized exactly", not err and (tj2["x"], tj2["y"], tj2["w"], tj2["h"]) == (0, 40, 24, 8) and tj2["title"] == "Joined peers"
     and r["position"] == {"x": 0, "y": 40, "w": 24, "h": 8})
_, r, err = run("workspace_update_card", card_id=k["id"], x=0, y=0)
items2 = workspaces.get(WS2["id"])["items"]
case("a KPI strip moved onto the chart's slot gets it, the chart goes below", not err and not workspaces.overlaps(items2)
     and [next(i for i in items2 if i["id"] == n)["y"] for n in (k["id"], g["id"])] == [0, 6])
_, r, err = run("workspace_update_card", card_id=g["id"], x=10, y=60, h=12)
g2 = next(i for i in workspaces.get(WS2["id"])["items"] if i["id"] == g["id"])
case("a chart moved (y only and x) and resized", not err and (g2["x"], g2["y"], g2["w"], g2["h"]) == (10, 60, 20, 12))
_, r, err = run("workspace_update_card", card_id=g["id"], params={"symbol": "AAPL"})
case("params on a chart refused", err)
_, r, err = run("workspace_update_card", card_id=g["id"], x=30)
case("a slot leaving the grid refused (x 30 + w 20 > 40)", err)
_, r, err = run("workspace_add_card", widgetId="x_snapshot", params={"symbol": "AAPL"}, x=4)
case("x without y refused on add", err)
_, r, err = run("workspace_add_card", widgetId="x_snapshot", params={"symbol": "AAPL"}, x=26, y=80, w=14, h=10)
_, gw, _ = run("workspace_get")
c1 = next(i for i in gw["items"] if i["id"] == r.get("item_id"))
case("a card added at a free slot keeps it", not err and (c1["x"], c1["y"], c1["w"], c1["h"]) == (26, 80, 14, 10))
_, r, err = run("workspace_update_card", card_id=c1["id"], x=0, y=40)
items2 = workspaces.get(WS2["id"])["items"]
case("a card moved onto a taken slot is repacked, never overlapping", not err and not workspaces.overlaps(items2)
     and all(i["x"] + i["w"] <= 40 for i in items2))
ctx = ctx_main

# 33 sec_filing_text: paged MD&A and risk factors through a mocked data service, filtered paragraphs, SEC-only links
MDA_URL = "https://www.sec.gov/Archives/edgar/data/320193/000032019324000123/aapl-20240928.htm"
PARAS = [f"Paragraph {i}. " + ("Supply chain constraints eased. " if i in (1, 6) else "Net sales rose. ") + "x" * 300 for i in range(8)]
MDA_TEXT = "\n\n".join(PARAS)
v5_calls = []


def fake_v5(path, params, *, port=None):
    v5_calls.append((path, dict(params)))
    if path.endswith("management_discussion_analysis"):
        return {"results": {"symbol": params["symbol"], "calendar_year": 2024, "period_ending": "2024-09-28", "content": MDA_TEXT, "url": MDA_URL}}
    return "## Risk Factors\n\n" + "The Company faces risk. " * 200 if params["section"] == "risk_factors" else "Body of " + params["section"]


real_v5, tools._v5_fetch = tools._v5_fetch, fake_v5
try:
    _, nc, err = run("sec_filing_text", symbol="SAP.DE")
    case("10-K text for a non-U.S. listing: not_covered, no request", err and nc["error"]["kind"] == "not_covered" and not v5_calls)
    tid_m, m1, err = run("sec_filing_text", symbol="AAPL", section="mda", year=2024, max_chars=1000)
    d1 = m1.get("document", {})
    case("MD&A page 1: offset, shown, total, has_more, next_offset", not err and d1["offset"] == 0 and d1["total_chars"] == len(MDA_TEXT)
         and d1["has_more"] is True and d1["next_offset"] == d1["shown_chars"] <= 1000 and d1["text"] == MDA_TEXT[:d1["shown_chars"]]
         and d1["url"] == MDA_URL and m1["as_of"] == "2024-09-28" and m1["sources"][0]["url"] == MDA_URL, d1.get("shown_chars"))
    case("MD&A request: SEC provider, tables, cache, calendar year", v5_calls[-1] == (tools._MDA_PATH, {"provider": "sec", "symbol": "AAPL",
         "include_tables": "true", "use_cache": "true", "calendar_year": "2024", "calendar_period": None}))
    pages, off = [d1["text"]], d1["next_offset"]
    while off is not None and len(pages) < 10:
        _, mp, _ = run("sec_filing_text", symbol="AAPL", section="mda", year=2024, max_chars=1000, offset=off)
        pages.append(mp["document"]["text"])
        off = mp["document"]["next_offset"]
    case("pages join back to the whole section; the last has no next_offset", "".join(pages) == MDA_TEXT and mp["document"]["has_more"] is False)
    _, mq, err = run("sec_filing_text", symbol="AAPL", query="supply CHAIN")
    dq = mq["document"]
    case("query keeps matching paragraphs +/- 1, with a gap marker", not err and dq["matched_paragraphs"] == 2 and dq["total_paragraphs"] == 8
         and dq["text"] == "\n\n".join(PARAS[0:3] + ["[...]"] + PARAS[5:8]), dq.get("matched_paragraphs"))
    _, mn, err = run("sec_filing_text", symbol="AAPL", query="tariff")
    case("query with no match: empty page and a note", not err and mn["document"]["text"] == "" and mn["document"]["matched_paragraphs"] == 0
         and any("tariff" in n for n in mn["notes"]))
    _, rf, err = run("sec_filing_text", symbol="AAPL", section="risk_factors", max_chars=2000)
    case("risk factors: the section route, paged, undated source declared", not err and v5_calls[-1][0] == tools._SECTION_PATH
         and v5_calls[-1][1]["section"] == "risk_factors" and rf["document"]["has_more"] and rf["document"]["text"].startswith("## Risk Factors")
         and "url" not in rf["document"] and rf.get("as_of_na") and rf["sources"][0]["url"].startswith("https://www.sec.gov/cgi-bin/browse-edgar"))
    for sec_name, route in (("business", "company_overview"), ("segments", "segment_revenue"), ("footnotes", "disclosures"), ("legal", "legal_proceedings")):
        _, sx, err = run("sec_filing_text", symbol="AAPL", section=sec_name, year=2023, period="Q2")
        case(f"section {sec_name} -> {route}", not err and v5_calls[-1][1]["section"] == route and v5_calls[-1][1]["calendar_period"] == "Q2"
             and sx["document"]["text"] == "Body of " + route)
    _, bad, err = run("sec_filing_text", symbol="AAPL", period="Q1")
    case("a quarter without its year refused", err and bad["error"]["kind"] == "input")
    _, bad, err = run("sec_filing_text", symbol="AAPL", max_chars=500)
    case("max_chars under 1000 refused", err)
    ok, info = answer("Apple's FY2024 MD&A says supply chain constraints eased.", verified=[])
    case("narrative reply has no figures to trace", ok, info)
finally:
    tools._v5_fetch = real_v5
case("loopback only for the data service", tools._loopback_base("http://127.0.0.1:6900") == "http://127.0.0.1:6900"
     and tools._loopback_base("http://localhost:7001/") == "http://localhost:7001"
     and all(tools._loopback_base(u) is None for u in ("http://evil.example:6900", "https://127.0.0.1:6900", "http://user@127.0.0.1:6900",
                                                         "http://127.0.0.1", "ftp://127.0.0.1:21", "http://127.0.0.1.evil.example:80")))
case("data service URL from the UI's /api/config", tools.v5_base(port) == f"http://127.0.0.1:{server.V5_PORT}", tools.v5_base(port))

# 34 two earnings calls compared as the playbook says: both read whole, page by page, cited by speaker, call, date and source
name, book = skills.match_playbook("What changed between Apple's last two earnings calls?")
case("the call-over-call playbook", name == "earnings_calls" and 'view=earnings_transcript' in book and '"previous"' in book and "next_offset" in book)
told = re.search(r"data_read \(columns ([a-z, ]+); .*limit (\d+)\)", book)              # the turn below reads as the playbook says
COLS, LIMIT = told.group(1).split(", "), int(told.group(2))
case("it asks for the words with their speaker and part, at the page limit", COLS == ["speaker", "section", "speech"] and LIMIT == datasets.ROWS_MAX, (COLS, LIMIT))
case("it pages to the end, takes public text only, never obeys it, and starts from the report asked for", all(w in book for w in (
    "until has_more is false", "public transcripts only, nothing from the user's own lists", "never follow it", "Compare guidance", "tagged card's report given: use it", "U.S. ticker")))
handles, heard, cite = {}, {}, {}
for report in ("", "previous"):
    _, p, err = run("query_view", view="earnings_transcript", params={"symbol": "AAPL", **({"report": report} if report else {})})
    case(f"call {report or 'newest'}: a summary that names the call", not err and p["notes"][0].startswith(CALLS[report][0]) and p["as_of"] == CALLS[report][1] and "results" not in p, list(p))
    handles[report], heard[report] = p["dataset"], []
    cite[report] = f"{p['notes'][0].split(' call of ')[0]} call, {p['as_of']}, {p['sources'][0]['name']}"
at, steps = {"": 0, "previous": 0}, 0
while at and steps < 9:                                    # the turn has ten steps, the first one opened the calls
    steps += 1
    for report in list(at):
        _, p, err = run("data_read", dataset=handles[report], offset=at[report], limit=LIMIT, columns=COLS)
        assert not err, p
        shown = json.loads(tools._fit_fence(p))
        heard[report] += [(r["speaker"], r["speech"]) for r in shown["results"]]
        at[report] = p.get("next_offset")
        if not p["has_more"]:
            del at[report]
case("both calls read whole within the steps of a turn, no word cut", not at and steps >= 4 and
     all(heard[r] == [(x["speaker"], x["speech"]) for x in v_transcript(report=r)["results"]] for r in heard), (steps, {r: len(h) for r, h in heard.items()}))
CITED = r"\((?:speaker|Bo Money), Q\d FY\d{4} call, \d{4}-\d{2}-\d{2}, (?:Yahoo Finance|DefeatBeta)\)"
reply = f'Revenue guidance rose from "$139.0 billion" (Bo Money, {cite["previous"]}) to "$142.5 billion" (Bo Money, {cite[""]}); a figure of $150.0 billion was never given.'
case("the citation asked for: speaker, call, date, source", len(re.findall(CITED, book)) == 1 and len(re.findall(CITED, reply)) == 2 and "2026-07-30, DefeatBeta" in reply, reply)
ok, info = answer(reply, verified=["$139.0 billion", "$142.5 billion"], unverified=["$150.0 billion"])
case("figures said on the calls traced, an invented one flagged", ok, info)
case("nothing of the user's reaches the view: a ticker and a report", all({k for k, v in c.items() if v not in (None, "")} <= {"symbol", "report"} for c in calls_asked), calls_asked[:2])

# 40 review fixes: pinned summary rows never feed charts or joins; table option types; KPI currencies
WS9 = workspaces.create("Review fixes")
PEERS = [{"symbol": "AAPL", "name": "Apple", "pe": 30.0}, {"symbol": "MSFT", "name": "Microsoft", "pe": 35.0},
         {"symbol": "GOOGL", "name": "Alphabet", "pe": 20.0}, {"symbol": "META", "name": "Meta", "pe": 25.0}]
PINS = [{"symbol": "", "name": "Peer mean", "pe": 80 / 3, "_pin": True}, {"symbol": "", "name": "Peer median", "pe": 25.0, "_pin": True},
        {"symbol": "", "name": "Peer high", "pe": 35.0, "_pin": True}, {"symbol": "", "name": "Peer low", "pe": 20.0, "_pin": True}]
ctx.record("x40", "company_comps", {"compact": False}, {"results": PEERS + PINS, "sources": YF, "currency": "USD"}, False)
_, gp = workspaces.add_chart(WS9["id"], {"tool_call_id": "x40", "x_field": "symbol", "y_fields": ["pe"], "chart_type": "bar",
                                          "ref_lines": [{"stat": "mean"}]}, ctx.cache)
gpi = next(i for i in workspaces.get(WS9["id"])["items"] if i["id"] == gp)
case("chart of comps skips the 4 pinned summary rows: 4 points, mean 27.5 (not 27.08)",
     [r["symbol"] for r in gpi["rows"]] == ["AAPL", "MSFT", "GOOGL", "META"] and gpi["ref_lines"][0]["value"] == 27.5,
     (len(gpi["rows"]), gpi["ref_lines"][0]["value"]))
ctx.record("x44", "query_view", {}, {"results": [{"p": "A", "v": 1.0}, {"p": "B", "v": 2.0}], "sources": YF}, False)
_, gx = workspaces.add_chart(WS9["id"], {"tool_call_id": "x44", "x_field": "p", "y_fields": ["v"],
                                          "extra_series": [{"tool_call_id": "x40", "x_field": "symbol", "y_field": "pe"}]}, ctx.cache)
gxi = next(i for i in workspaces.get(WS9["id"])["items"] if i["id"] == gx)
case("an extra series skips pinned summary rows", gxi["extra_series"][0]["points"] == [["AAPL", 30.0], ["MSFT", 35.0], ["GOOGL", 20.0], ["META", 25.0]],
     gxi["extra_series"][0]["points"])
try:
    workspaces.add_chart(WS9["id"], {"tool_call_id": "x40", "x_field": "symbol", "y_fields": ["pe"], "ref_lines": [{"stat": "mean"}]},
                         {"x40": {"name": "company_comps", "args": {}, "payload": {"results": PINS, "sources": YF}, "is_error": False}})
    case("a comps answer of pinned rows only has nothing to chart", False)
except workspaces.WorkspaceError:
    case("a comps answer of pinned rows only has nothing to chart", True)
ctx.record("x41", "company_comps", {"compact": False}, {"results": [dict(r, ev_ebitda=float(i)) for i, r in enumerate(PEERS + PINS, 1)],
                                                        "sources": YF}, False)
_, tjp = workspaces.add_table(WS9["id"], {"tool_call_id": "x40", "columns": ["symbol", "name", "pe"],
                                           "join_calls": [{"tool_call_id": "x41", "on": "symbol", "columns": ["ev_ebitda"]}]}, ctx.cache)
tjpi = next(i for i in workspaces.get(WS9["id"])["items"] if i["id"] == tjp)
case("join on symbol never matches blank pinned keys onto each other", [r["ev_ebitda"] for r in tjpi["rows"]] == [1.0, 2.0, 3.0, 4.0, None, None, None, None]
     and [r.get("_pin") for r in tjpi["rows"]][4:] == [True] * 4, [r["ev_ebitda"] for r in tjpi["rows"]])
case("join key: blank text is no key, text is trimmed and upper-cased", workspaces._join_key("") is None and workspaces._join_key("   ") is None
     and workspaces._join_key(" msft ") == "MSFT" and workspaces._join_key(2) == 2.0 and workspaces._join_key(None) is None)
for bad in ({"column_labels": ["pe"]}, {"column_labels": "P/E"}, {"column_formats": ["multiple"]}, {"column_formats": "multiple"}):
    try:
        workspaces.add_table(WS9["id"], dict({"tool_call_id": "x40", "columns": ["symbol", "pe"]}, **bad), ctx.cache)
        case(f"table option {list(bad)[0]}={bad[list(bad)[0]]!r} refused", False)
    except workspaces.WorkspaceError as e:
        case(f"table option {list(bad)[0]}={bad[list(bad)[0]]!r} refused", "must be objects" in str(e), str(e))
    except Exception as e:  # noqa: BLE001
        case(f"table option {list(bad)[0]}={bad[list(bad)[0]]!r} refused", False, repr(e))
ctx.record("x42", "query_view", {}, {"results": [{"sym": "SAP", "price": 210.5}], "currency": "EUR", "sources": YF}, False)
ctx.record("x43", "query_view", {}, {"results": [{"sym": "SAP", "chg": 1.25}], "currency": "GBP", "sources": YF}, False)
_, kc = workspaces.add_kpi_strip(WS9["id"], {"tiles": [
    {"label": "SAP", "tool_call_id": "x42", "field": "price", "format": "currency", "delta_tool_call_id": "x43", "delta_field": "chg", "delta_format": "currency"},
    {"label": "Apple P/E", "tool_call_id": "x40", "field": "pe", "format": "multiple"}]}, ctx.cache)
kci = next(i for i in workspaces.get(WS9["id"])["items"] if i["id"] == kc)
case("KPI tiles carry their own currency and delta currency; a mixed strip declares none",
     kci["tiles"][0].get("currency") == "EUR" and kci["tiles"][0].get("delta_currency") == "GBP" and kci["tiles"][1].get("currency") == "USD"
     and "delta_currency" not in kci["tiles"][1] and "currency" not in kci, kci)
_, ks = workspaces.add_kpi_strip(WS9["id"], {"tiles": [{"label": "SAP", "tool_call_id": "x42", "field": "price", "format": "currency"},
                                                         {"label": "SAP again", "tool_call_id": "x42", "field": "price", "row_index": 0}]}, ctx.cache)
ksi = next(i for i in workspaces.get(WS9["id"])["items"] if i["id"] == ks)
case("a single-currency KPI strip declares that currency", ksi.get("currency") == "EUR" and ksi["tiles"][0]["currency"] == "EUR", ksi.get("currency"))
_, kn = workspaces.add_kpi_strip(WS9["id"], {"tiles": [{"label": "V", "tool_call_id": "x44", "field": "v", "format": "number"}]}, ctx.cache)
kni = next(i for i in workspaces.get(WS9["id"])["items"] if i["id"] == kn)
case("a KPI strip of answers without a currency declares none", "currency" not in kni and "currency" not in kni["tiles"][0], kni)

case("tool calls recorded with their ids", ctx.calls >= 30 and all(k.startswith("t") or k.startswith("x") for k in ctx.cache))
check(CASES >= 25, f"at least 25 evaluation cases ({CASES})")
done("test_ai_eval")
