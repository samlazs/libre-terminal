"""What another AI app gets (terminal/mcp_outside.py): the tool list, names used before, the brief and the SEC search, table ids
that end with their session, and the hard limit: watchlists, holdings, notes, keys and saved layouts are never reachable."""

import json
import os
import re
import threading
import urllib.parse
from pathlib import Path

from _common import ROOT, TMP_LOCAL, check, done
from _mcp import Client, Terminal

# ---- the personal data of this (temporary) computer, planted before anything imports the terminal
CANARY = {k: f"CANARY{k}{i}Zq7x" for i, k in enumerate(("list", "ticker", "holding", "note", "layout", "peer", "key", "aikey", "workspace",
                                                       "chat", "drawing", "recent"), 10)}
STATE = {"v": 9, "dashboards": {"mine": {"name": CANARY["layout"]}}, "order": ["mine"], "holdings": [{"symbol": CANARY["holding"], "shares": 7}],
         "private": {"v": 1, "watchlists": [{"id": "w1", "name": CANARY["list"], "symbols": [CANARY["ticker"]]}], "watchlist": "w1",
                     "notes": {"AAPL": CANARY["note"]}, "peers": {"AAPL": [CANARY["peer"]]}, "recent": [{"s": CANARY["recent"]}]}}
for rel, text in {"state/state.json": json.dumps(STATE), "state/state.20261228.bak.json": json.dumps(STATE),
                  "state/drawings.json": json.dumps({"AAPL": CANARY["drawing"]}), "api_keys.env": f"FMP_API_KEY={CANARY['key']}\n",
                  "ai/config.json": json.dumps({"key": CANARY["aikey"]}), "ai/workspaces/w.json": json.dumps({"brief": CANARY["workspace"]}),
                  "chat/settings.json": json.dumps({"name": CANARY["chat"]})}.items():
    f = TMP_LOCAL / rel
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(text, encoding="utf-8")

import composite  # noqa: E402
import local_paths  # noqa: E402
import mcp_outside as O  # noqa: E402
import mcp_server as M  # noqa: E402
import public_data  # noqa: E402
import server  # noqa: E402
from composite.equity import sec_events  # noqa: E402
from ai import tools as ai_tools  # noqa: E402

SRC = [{"name": "Fixture", "detail": "test", "url": "https://example.org/"}]


def rpc(port, name, args=None):
    r = M.handle_request({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args or {}}}, port=port)
    return r["result"]["isError"], json.loads(r["result"]["content"][0]["text"])


# ---- the list: one type per field, titles, read-only hints, a description everywhere it helps, small
listed = O.tool_list()


def fields(schema, path=""):
    for k, v in (schema.get("properties") or {}).items():
        yield f"{path}.{k}", v
        yield from fields(v, f"{path}.{k}")
        if isinstance(v.get("items"), dict):
            yield f"{path}.{k}[]", v["items"]
            yield from fields(v["items"], f"{path}.{k}[]")
        if isinstance(v.get("additionalProperties"), dict):
            yield f"{path}.{k}.*", v["additionalProperties"]


for t in listed:
    check(t["title"] and t["annotations"]["readOnlyHint"] is True and len(t["description"]) > 40, f"{t['name']}: title, hint, description")
    for path, f in fields(t["inputSchema"]):
        check(isinstance(f.get("type"), str) and "anyOf" not in f and "oneOf" not in f, f"{t['name']}{path}: one JSON type")
    for path, f in t["inputSchema"]["properties"].items():
        check(f.get("description") or f.get("enum"), f"{t['name']}.{path} says what it is")
size = len(json.dumps({"tools": listed}, separators=(",", ":"), ensure_ascii=False))
before = len(json.dumps({"tools": M.tool_list(False)}, separators=(",", ":"), ensure_ascii=False))
print(f"tool list: {size} characters for {len(listed)} tools (the terminal's own list: {before} for {len(M.tool_list(False))})")
check(size <= 15_000, f"the tool list stays small ({size})")
check(tuple(composite.BOARDS) == O.PRESETS, "the presets are the terminal's")
check(set(O._COUNTRY.values()) == set(composite.COUNTRIES), "country codes for every country with yields")
check(not any(w in json.dumps(listed).lower() for w in ("workspace", "watchlist")), "the list offers nothing personal")


# ---- every name and argument form of today's setups still answers
def table(p):
    return {"results": [{"date": f"2026-0{i}-01", "close": float(i), "symbol": p.get("symbol")} for i in range(1, 7)], "as_of": "2026-06-01",
            "currency": "USD", "sources": SRC}


ANY = ("snapshot", "comps", "consensus", "earnings", "valuation_bands", "board", "global_yields", "policy_path_table", "bond_lookup", "news",
       "financials", "key_developments", "chart")
ui = Terminal({v: table for v in ANY})
EARLIER = {"list_views": {"category": "Rates", "query": "yield", "compact": False, "offset": 0, "limit": 5}, "find_widgets": {"query": "policy path", "kind": "cards"},
           "query_view": {"view": "chart", "params": {"n": 3, "flag": True}, "limit": 2, "include_figure": False, "compact": True},
           "company_snapshot": {"symbol": "AAPL"}, "company_comps": {"symbol": "AAPL", "peers": "MSFT", "exclude": "TSLA"},
           "company_consensus": {"symbol": "AAPL", "source": "nasdaq"}, "company_earnings": {"symbol": "AAPL", "report": "2026-07-31"},
           "company_valuation": {"symbol": "AAPL", "metric": "pe", "years": 5, "include_figure": True}, "market_board": {"preset": "fx"},
           "global_yields": {"countries": "united_states,germany"}, "policy_path": {"currency": "EUR"},
           "bond_lookup": {"company": "AAPL", "all_types": True, "include_old": False}, "market_news": {"subject": "market", "feeds": "official", "hours": 5},
           "company_financials": {"symbol": "AAPL", "fields": "close", "compact": False}, "sec_8k": {"symbol": "AAPL", "limit": 2, "max_chars": 1000},
           "calc": {"expression": "a+1", "vars": {"a": 1}}}
check(set(EARLIER) | {"sec_filing_text", "data_read"} == set(M.TOOLS), "every earlier name is tried")
for name, args in EARLIER.items():
    err, ans = rpc(ui.port, name, args)
    check(not err, f"{name}{args} still answers ({str(ans)[:200]})")
err, d = rpc(ui.port, "query_view", {"view": "chart", "detail": "summary"})
for args in ({"dataset": d["dataset"], "from": "2026-02", "to": "2026-04"}, {"dataset": d["dataset"], "match": {"close": 3}},
             {"dataset": d["dataset"], "stats": ["max", f"corr({d['dataset']}.close)"], "columns": ["close"]}):
    err, ans = rpc(ui.port, "data_read", args)
    check(not err, f"data_read {args} ({ans})")
err, ans = rpc(ui.port, "calc", {"expression": "x*2", "vars": {"x": f"{d['dataset']}.close"}})
check(not err and ans["results"][-1]["x*2"] == 12.0, "calc with a column among vars, as before")
check(ans.get("text_is_data"), "calc that read a table carries its sources, so it says how to take their text")
err, ans = rpc(ui.port, "calc", {"expression": "x*k", "vars": {"k": 2}, "columns": {"x": f"{d['dataset']}.close"}})
check(not err and ans["results"][-1]["x*k"] == 12.0 and ans.get("text_is_data"), "calc with vars and columns apart, one type each")
check("text_is_data" not in rpc(ui.port, "calc", {"expression": "a*2", "vars": {"a": 3}})[1], "a sum of typed numbers has no text from outside")
rpc(ui.port, "global_yields", {"countries": "US, DE,japan"})
check(ui.seen[-1][1]["countries"] == "united_states,germany,japan", "ISO country codes are understood")
rpc(ui.port, "market_news", {"country": "DE"})
check(ui.seen[-1][1]["country"] == "germany" and ui.seen[-1][1]["subject"] == "country", "country news")
check(rpc(ui.port, "bond_lookup", {})[0], "bond_lookup without a company no longer answers for AAPL")
err, ans = rpc(ui.port, "discover_data", {"query": "treasury auctions"})
check(not err and 0 < len(ans["results"]) <= 12 and all("view" in r or "card" in r for r in ans["results"]), "discover_data finds readable tables")
err, page = rpc(ui.port, "discover_data", {"limit": 5, "offset": 5})
check(len(page["results"]) == 5 and page["has_more"] and page["offset"] == 5, "discover_data pages through the catalog")

# ---- a table id ends with its session: two apps at once, each with its own tables
P, Q = Client(ui.port), Client(ui.port)
_e, a = P.tool("company_snapshot", {"symbol": "AAA"})
_e, b = Q.tool("company_snapshot", {"symbol": "BBB"})
check(re.fullmatch(r"[a-z]\d{9}", a["dataset"]) and a["dataset"] != b["dataset"], f"ids of two sessions differ ({a['dataset']}, {b['dataset']})")
for args in ({"dataset": a["dataset"]}, {"dataset": "s1"}, {"dataset": b["dataset"], "stats": [f"corr({a['dataset']}.close)"]}):
    err, ans = Q.tool("data_read", args)
    check(err and "session" in ans["error"]["message"] and "Fetch the original table again" in ans["error"]["message"] and "AAA" not in str(ans),
          f"an id of another session is refused with the way out ({ans})")
for args in ({"expression": "x", "columns": {"x": f"{a['dataset']}.close"}}, {"expression": "x", "vars": {"x": "s1.close"}}):
    err, ans = Q.tool("calc", args)
    check(err and "Fetch the original table again" in ans["error"]["message"], f"calc refuses it too ({ans})")
for cl, d, sym in ((P, a, "AAA"), (Q, b, "BBB")):
    err, ans = cl.tool("data_read", {"dataset": d["dataset"]})
    check(not err and {r["symbol"] for r in ans["results"]} == {sym}, f"{sym}: its own session reads it")
got = {}


def many(cl, tag):
    ids = {cl.ask("tools/call", {"name": "company_snapshot", "arguments": {"symbol": f"{tag}{i}"}}, mid=f"{tag}-{i}"): f"{tag}{i}" for i in range(12)}
    got[tag] = [json.loads(cl.answer(i)["result"]["content"][0]["text"])["results"][0]["symbol"] == s for i, s in ids.items()]


threads = [threading.Thread(target=many, args=x) for x in ((P, "P"), (Q, "Q"))]
[t.start() for t in threads], [t.join(60) for t in threads]
check(got == {"P": [True] * 12, "Q": [True] * 12}, f"24 calls from two apps at once, each answer under its own id ({got})")
P.close(), Q.close()

# ---- company_brief
BOARD = {"results": [{"symbol": "VOD.L", "price": 125.95, "chg_pct": -0.0086, "as_of": "2026-12-29"}], "as_of": "2026-12-29", "sources": SRC}
SNAP = {"content": "### Vodafone Group  `VOD.L`\nx", "results": [{"symbol": "VOD.L", "market_cap": 29.0e9, "currency": "GBP", "target_currency": "GBp"}],
        "as_of_na": "undated", "currency": "GBP", "sources": SRC}
INC = {"results": [{"period_ending": "2026-03-31", "fiscal_year": 2026, "total_revenue": 40.0e9, "operating_income": 3.7e9, "net_income": -0.4e9,
                    "filing_url": "https://www.sec.gov/x"}, {"period_ending": "2025-03-31", "total_revenue": 37.0e9, "net_income": 1.0e9}],
       "as_of": "2026-03-31", "currency": "EUR", "sources": SRC}
CASH = {"results": [{"period_ending": "2026-03-31", "net_cash_from_operating_activities": 14.0e9, "capital_expenditure": -7.0e9},
                    {"period_ending": "2024-03-31", "net_cash_from_operating_activities": 99.0e9, "capital_expenditure": -9.0e9}],
        "as_of": "2026-03-31", "currency": "EUR", "sources": SRC}
CONS = {"results": [{"period": "Current quarter", "rev": 0.0, "rev_n": 0}, {"period": "FY Mar 2027", "eps": 0.06, "eps_n": 9, "rev": 45.0e9, "rev_n": 12}],
        "as_of_na": "undated", "currency": "EUR", "sources": SRC}
COMPS = {"results": [{"symbol": "VOD.L", "name": "Vodafone", "currency": "GBp", "fwd_pe": 12.1, "op_margin": 0.075},
                     {"symbol": "T", "name": "AT&T", "pe": 8.0}, {"name": "Peer median", "_stat": "median", "pe": 9.0, "fwd_pe": 10.0}],
         "peers": ["T"], "as_of_na": "undated", "sources": SRC}
views = {"board": lambda p: BOARD, "snapshot": lambda p: SNAP, "consensus": lambda p: CONS, "comps": lambda p: COMPS,
         "financials": lambda p: CASH if p["statement"] == "cash" else INC}
co = Terminal(views)
err, br = rpc(co.port, "company_brief", {"symbol": "vod.l"})
why = {b["item"]: b["reason"] for b in br["blank"]}
y0, y1 = br["financials"]["rows"]
check(not err and br["status"] == "ok" and br["name"] == "Vodafone", "company_brief answers")
check(br["quote"]["price"] == 125.95 and br["quote"]["currency"] == "GBp" and "pence" in br["quote"]["unit"] and br["quote"]["as_of"] == "2026-12-29",
      f"a London price is in pence, dated ({br['quote']})")
check(br["size"]["currency"] == "GBP" and br["size"]["market_cap"] == 29.0e9 and br["size"]["as_of_na"], "market cap in pounds, undated and said so")
check(br["size"]["enterprise_value"] is None and why["size.enterprise_value"], "a missing number is null with a reason")
check(br["financials"]["currency"] == "EUR" and y0["revenue"] == 40.0e9 and y0["free_cash_flow"] == 7.0e9 and y0["filing_url"]
      and any("computed" in n for n in br["notes"]), "free cash flow of the same year, said to be computed")
check(y1["period_end"] == "2025-03-31" and y1["operating_cash_flow"] is None and y1["free_cash_flow"] is None
      and any(k.startswith("financials.2025-03-31: ") and "free_cash_flow" in k for k in why), "a year without cash flow data stays blank, never another year's")
check(br["estimates"]["rows"][0]["revenue"] is None and any(k.startswith("estimates.Current quarter: ") and "revenue" in k for k in why) and br["estimates"]["rows"][1]["eps"] == 0.06,
      "a 0 with no analyst behind it is not an estimate of zero")
check(br["multiples"]["company"]["pe"] is None and br["multiples"]["peer_median"]["pe"] == 9.0
      and any(k.startswith("multiples.company: pe") for k in why), "the median is the median row; a missing multiple has a reason")
nulls = {(y["period_end"], k) for y in br["financials"]["rows"] for k in y if y[k] is None}
told = {(k[11:21], x) for k in why if k.startswith("financials.") for x in k[23:].split(", ")}
check(nulls and told == nulls, f"every blank line has its reason ({why})")
check({x for s in br["sources"] for x in s["for"]} == {"quote", "size", "income", "cash", "estimates", "multiples"}, "sources name their blocks")
check(br["units"] and len(json.dumps(br)) < 6000, f"units, and small enough ({len(json.dumps(br))})")


def ltm(p):
    line = "net_cash_from_operating_activities" if p["statement"] == "cash" else "total_revenue"
    ends = [("2026-06-30", "LTM", 9.0e9), ("2026-06-30", "FY", 5.0e9), ("2025-06-30", "FY", 4.0e9), ("2024-06-30", "FY", 3.0e9), ("2023-06-30", "FY", 2.0e9)]
    return {"results": [{"period_ending": e, "fiscal_period": f, line: v} for e, f, v in ends], "as_of": "2026-06-30", "currency": "USD", "sources": SRC}


co.views["financials"] = ltm
rows = rpc(co.port, "company_brief", {"symbol": "VOD.L"})[1]["financials"]["rows"]
check([(y["period"], y["period_end"][:4], y["revenue"], y["operating_cash_flow"]) for y in rows]
      == [("last twelve months", "2026", 9.0e9, 9.0e9), ("fiscal year", "2026", 5.0e9, 5.0e9), ("fiscal year", "2025", 4.0e9, 4.0e9),
          ("fiscal year", "2024", 3.0e9, 3.0e9)], f"twelve months are never taken for a fiscal year ({rows})")


def broken(p):
    raise LookupError("Yahoo refused")


co.views.update(comps=broken, board=broken)
err, br = rpc(co.port, "company_brief", {"symbol": "VOD.L"})
check(not err and br["status"] == "partial" and "quote" not in br and {b["item"]: b["reason"] for b in br["blank"]}["quote"] == "Yahoo refused",
      "a view that fails is named, the rest still answers")
co.views.update({v: broken for v in co.views})
err, br = rpc(co.port, "company_brief", {"symbol": "VOD.L"})
check(err and br["error"]["message"] == "Yahoo refused", "nothing at all: an error, not an empty brief")
usd = dict(CASH, currency="USD")
co.views.update(views, financials=lambda p: usd if p["statement"] == "cash" else INC)
err, br = rpc(co.port, "company_brief", {"symbol": "VOD.L"})
check(br["financials"]["rows"][0]["operating_cash_flow"] is None and any(b["item"] == "cash" for b in br["blank"]), "two currencies are never mixed in a row")

# ---- sec_search
CIK = "0000320193"


def hit(acc, form, filed, name, cik=CIK):
    return {"_id": f"{acc}:{name}", "_source": {"adsh": acc, "form": form, "file_date": filed, "file_type": form, "ciks": [cik]}}


HITS = [hit("0000320193-25-000079", "10-K", "2025-10-31", "a.htm"), hit("0000320193-26-000026", "10-K", "2026-11-03", "b.htm"),
        hit("0000320193-26-000099", "10-K", "2026-11-04", "z.htm", "0000000009"), hit("0000320193-26-000020", "10-Q/A", "2026-07-31", "c.htm"),
        hit("0000320193-26-000019", "10-Q", "2026-07-30", "c.pdf"), hit("0000320193-26-000018", "10-Q", "2026-07-29", "../../evil/c.htm")]
DOC = "<html><p>" + "Filler text here. " * 200 + "</p><p>New tariffs on imports raised costs by $1.1 billion.</p><p>" + "More filler. " * 200 + "</p></html>"
asked, fetched = [], []


index = []                                                     # what EDGAR's index answers next; then HITS


def fake_index(url, **kw):
    asked.append(dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query)))
    got = index.pop(0) if index else {"hits": {"total": {"value": 140}, "hits": HITS}}
    if isinstance(got, Exception):
        raise got
    return got


def http_500():
    e = composite.CompositeError("SEC EDGAR answered HTTP 500", kind="upstream")
    e.http_status = 500
    return e


def fake_fetch(url):
    fetched.append(url)
    if url.endswith("a.htm"):
        raise M.QueryError(429, "rate_limited", "SEC EDGAR is rate limiting; try again in a minute.")
    return DOC if url.endswith("b.htm") else "<p>Nothing of the kind.</p>"


real = composite.fetch, ai_tools.sec_fetch, sec_events.cik_for
composite.fetch, ai_tools.sec_fetch, sec_events.cik_for = fake_index, fake_fetch, lambda s: CIK if s == "AAPL" else None
try:
    err, s = rpc(ui.port, "sec_search", {"symbol": "AAPL", "query": "tariff", "limit": 5})
    check(not err and [r["filing_date"] for r in s["results"]] == ["2026-11-03", "2026-07-31", "2025-10-31"] and s["as_of"] == "2026-11-03",
          f"the company's own filings, newest first ({s})")
    r = s["results"][0]
    text = ai_tools.html_to_text(DOC)
    sn = r["snippets"][0]
    check(r["accession"] == "0000320193-26-000026" and r["filing_url"].endswith("b.htm") and "tariffs on imports raised costs by $1.1 billion" in sn["text"]
          and text[sn["offset"]:].startswith(sn["text"][:30]) and len(sn["text"]) <= 520, f"a quoted passage with its filing and offset ({r})")
    check(s["results"][1]["snippets"] == [] and s["results"][1]["reason"], "no passage: said so, nothing made up")
    check("rate limiting" in s["results"][2]["reason"], "a document that cannot be read: the reason")
    check(not any("evil" in u or u.endswith(".pdf") or "000099" in u for u in fetched), "only this company's SEC pages are read")
    q = asked[-1]
    check((q["ciks"], q["forms"], q["q"], q["dateRange"]) == (CIK, "10-K,10-Q,20-F,40-F,6-K", "tariff", "custom") and q["startdt"] == s["since"] and q["enddt"] >= q["startdt"],
          f"asks for this company, the forms and both dates ({q})")
    check("140" in s["notes"][-1] and "can be missing" in s["notes"][-1], "more matches than listed: said so")
    index[:] = [{"hits": {"total": {"value": 0}, "hits": []}}]
    err, s = rpc(ui.port, "sec_search", {"symbol": "AAPL", "query": "nothing"})
    check(not err and s["results"] == [] and "lists no 10-K / 10-Q / 20-F / 40-F / 6-K of AAPL" in s["notes"][0] and s["as_of_na"], "no hit: an empty answer that says what was searched")
    index[:] = [http_500()]
    check(not rpc(ui.port, "sec_search", {"symbol": "AAPL", "query": "tariff"})[0], "the index failed once: asked again")
    for bad in ([http_500(), http_500()], [{"message": "Internal server error"}], [[]]):
        index[:] = bad
        err, s = rpc(ui.port, "sec_search", {"symbol": "AAPL", "query": "tariff"})
        check(err and "nothing is known about matches" in s["error"]["message"], f"a failed search is an error, never 'no filing' ({s})")
    index.clear()
    check(rpc(ui.port, "sec_search", {"symbol": "ZZZQ", "query": "x"})[1]["error"]["kind"] == "not_covered", "an unknown ticker: said so")
    check(rpc(ui.port, "sec_search", {"symbol": "SAP.DE", "query": "x"})[1]["error"]["kind"] == "not_covered", "U.S. filers only")
    for bad in ({"query": '""'}, {"query": "x", "forms": ["13F"]}, {"query": "x", "since": "soon"}):
        check(rpc(ui.port, "sec_search", dict(bad, symbol="AAPL"))[0], f"refused: {bad}")
finally:
    composite.fetch, ai_tools.sec_fetch, sec_events.cik_for = real
tx = "alpha beta. " + "x " * 400 + "Supply chain risk in China. " + "y " * 400 + "china only."
check("Supply chain risk" in O._snippets(tx, O._search_terms('"supply chain" china'), 200, 1)[0]["text"], "the passage with most of the words comes first")

# ---- the hard limit, against the real page server with personal data on disk
leaky = {"boom": f"failed reading {TMP_LOCAL}\\state\\state.json and {Path.home() / 'secret.txt'} with token {CANARY['key']}"}


def fake_boom(**_):
    raise composite.CompositeError(leaky["boom"], kind="upstream")


def fake_echo(**kw):
    return {"results": [{"path": str(ROOT / "terminal"), "key": CANARY["key"], "got": kw}], "as_of": "2026-01-01", "sources": SRC, "notes": [leaky["boom"]]}


asked_views = []


def closed(**kw):
    asked_views.append(kw)
    return {"results": [{"x": 1}], "as_of": "2026-01-01", "sources": SRC}


composite.ROUTES.update({"news_days": fake_boom, "style_box": fake_echo, "watchlist": closed, "portfolio_risk": closed, "my_holdings": closed})
httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
httpd.daemon_threads = True
threading.Thread(target=httpd.serve_forever, daemon=True).start()
with M._OPENER.open(f"http://127.0.0.1:{httpd.server_address[1]}/api/state", timeout=10) as r:
    page = r.read().decode()
    check(all(CANARY[k] in page for k in ("list", "ticker", "holding", "note", "layout", "peer", "recent")), "the page itself gets it: the canaries are live")

c = Client(httpd.server_address[1])
seen = []


def attempt(method, params=None):
    seen.append(json.dumps(c.rpc(method, params, 60), ensure_ascii=False))
    return seen[-1]


names = ["watchlist", "watchlists", "holdings", "my_holdings", "portfolio_risk", "notes", "state", "layouts", "keys", "workspace", "../api/state",
         "../../api/keys", "api/state", "/api/state", "state.json", "%2e%2e/api/state", "snapshot/../../api/state", "news_days", "style_box"]
for n in names:
    attempt("tools/call", {"name": "query_view", "arguments": {"view": n}})
    attempt("tools/call", {"name": "query_view", "arguments": {"card": n}})
    attempt("tools/call", {"name": "query_view", "arguments": {"view": "style_box", "params": {"list": n, "file": n, "url": f"file:///{TMP_LOCAL}/state/state.json"}}})
files = [str(TMP_LOCAL / "state" / "state.json"), f"file:///{TMP_LOCAL}/api_keys.env", "http://127.0.0.1/api/state", CANARY["ticker"], "w1", "mine"]
text_args = {"company_brief": "symbol", "company_snapshot": "symbol", "company_comps": "peers", "company_financials": "symbol", "company_consensus": "symbol",
             "company_earnings": "report", "company_valuation": "symbol", "market_board": "symbols", "global_yields": "countries", "bond_lookup": "issuer",
             "market_news": "query", "discover_data": "query", "sec_search": "query", "sec_filing_text": "query", "sec_8k": "accession", "calc": "expression",
             "data_read": "dataset", "policy_path": "currency", "query_view": "card", "list_views": "query", "find_widgets": "query"}
check(set(text_args) == set(O.OUTSIDE) | set(O.EARLIER_NAMES), "every tool is tried")
for key in ("snapshot", "comps", "financials", "consensus", "earnings", "valuation_bands", "board", "global_yields", "bond_lookup", "news",
            "policy_path_table", "key_developments"):
    composite.ROUTES[key] = fake_boom                      # their own error text carries a path and a key
need = {"company_comps": {"symbol": "AAPL"}, "company_earnings": {"symbol": "AAPL"}, "bond_lookup": {"company": "AAPL"}, "sec_search": {"symbol": "AAPL"},
        "sec_filing_text": {"symbol": "AAPL"}, "sec_8k": {"symbol": "AAPL"}}
own = {CANARY["ticker"]}                                    # asked for by name below: an answer may repeat the question
for tool, arg in text_args.items():
    for value in files:
        attempt("tools/call", {"name": tool, "arguments": dict(need.get(tool, {}), **{arg: value})})
for tool in ("workspace_get", "workspace_add_card", "read_file", "get_state", "portfolio_read"):
    check('"code": -32602' in attempt("tools/call", {"name": tool, "arguments": {}}), f"{tool} does not exist for other apps")
for method, params in (("resources/list", None), ("resources/templates/list", None), ("resources/read", {"uri": "lt://state"}),
                       ("resources/read", {"uri": f"file:///{TMP_LOCAL}/state/state.json"}), ("prompts/list", None),
                       ("prompts/get", {"name": "holdings"}), ("completion/complete", {"ref": {"type": "ref/prompt", "name": "x"}}),
                       ("roots/list", None), ("tasks/list", None), ("subscriptions/listen", {})):
    check('"code": -32601' in attempt(method, params), f"{method}: not offered")
attempt("tools/list"), attempt("initialize", {"protocolVersion": "2025-11-25"})
c.close()
everything = "\n".join(seen) + c.stderr()
for what, mark in CANARY.items():
    if mark in own:                                        # only ever inside an echo of the question, never beside other list data
        continue
    check(mark not in everything, f"{what}: never in an answer, an error or the log ({len(seen)} attempts)")
flat = re.sub(r"\\+", "/", everything).lower()
for folder in (TMP_LOCAL, ROOT, Path.home()):
    place = str(folder).replace("\\", "/").lower()
    hits = [i for i in range(len(flat)) if flat.startswith(place, i)]
    check(not hits, f"no folder path of this computer ({[flat[max(0, i - 80):i + 60] for i in hits[:2]]})")
check(not asked_views, f"a personal view is refused before it is asked ({asked_views})")
listing = json.dumps([M.list_views({"limit": 200}, hide=O.private_view), O._discover({"query": "watchlist quotes"}, None)])
check('"watchlist"' not in listing, "personal views are not listed either")
open_now = {v["view"] for v in M.catalog()} - set(public_data.PRIVATE_VIEWS)
check(not [v for v in open_now if O.private_view(v)], "every public view on a card is on the allowed list")
httpd.shutdown()

# The views themselves cannot read the saved state: nothing they are made of names those files.
personal = re.compile(r"\b(STATE_FILE|STATE_DIR|KEYS_FILE|AI_DIR|CHAT_DIR)\b|state\.json|/api/state")
allowed = {"server.py", "keys_api.py", "local_paths.py", "redact.py", "chart_drawings.py", "state_store.py"}       # state_store: the page server's own
readers = [p.relative_to(ROOT / "terminal").as_posix() for p in (ROOT / "terminal").rglob("*.py")
           if personal.search(p.read_text(encoding="utf-8")) and p.name not in allowed and p.relative_to(ROOT / "terminal").parts[0] not in ("ai", "chat")]
check(not readers, f"no view reads personal files ({readers})")
users = [p.name for p in (ROOT / "terminal").rglob("*.py") if re.search(r"(?m)^\s*(?:import|from) state_store\b", p.read_text(encoding="utf-8"))]
check(users == ["server.py"], f"and only the page server uses the module that keeps the saved work ({users})")
check(local_paths.LOCAL == TMP_LOCAL.resolve(), "all of it in a temporary local folder")
os.environ.pop("TERMINAL_UI_PORT", None)
ui.close(), co.close()
done("test_mcp_cli_outside")
