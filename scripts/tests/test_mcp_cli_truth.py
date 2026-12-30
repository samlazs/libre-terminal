"""What another AI app is told is true (terminal/mcp_outside.py, mcp_server.py): every blank with the view's own reason, no guessed
currency, foreign filers found, one bad document costs one document, units as the answers have them, and the protocol of 2026-07-28."""

import http.server
import json
import os
import threading
import urllib.parse

from _common import TMP_LOCAL, check, done
from _mcp import HELLO, META, Client, Terminal, modern

import columns
import composite
import local_paths
import mcp_outside as O
import mcp_server as M
from ai import tools as ai_tools
from composite.core import contract
from composite.equity import sec_events

SRC = [{"name": "Fixture", "detail": "test", "url": "https://example.org/"}]


def rpc(port, name, args=None):
    r = M.handle_request({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args or {}}}, port=port)
    return r["result"]["isError"], json.loads(r["result"]["content"][0]["text"])


# ---- the brief says what its views say, and never the opposite
def brief(sym="TSM", **change):
    base = {"board": {"results": [{"symbol": sym, "price": 100.0, "chg_pct": 0.01, "as_of": "2026-12-29"}], "as_of": "2026-12-29"},
            "snapshot": {"content": f"### Name  `{sym}`\n\n| Price & valuation | |\n|---|---:|\n| Last | 100.00 USD (+1.0%) |", "currency": "USD",
                         "results": [{"symbol": sym, "market_cap": 9e11, "enterprise_value": 8e11, "currency": "USD", "target_currency": "USD"}], "as_of_na": "undated"},
            "income": {"results": [{"period_ending": "2025-12-31", "fiscal_year": 2025, "total_revenue": 3.8e12, "gross_profit": 2e12, "operating_income": 1e12,
                                    "net_income": 1e12, "diluted_eps": 40.0}], "as_of": "2025-12-31", "currency": "TWD"},
            "cash": {"results": [{"period_ending": "2025-12-31", "net_cash_from_operating_activities": 2e12, "capital_expenditure": -1e12}], "as_of": "2025-12-31",
                     "currency": "TWD"},
            "consensus": {"results": [{"period": "FY Dec 2027 (+1y)", "eps": 12.0, "eps_n": 30, "rev": 1.6e11, "rev_n": 40}], "as_of_na": "undated", "currency": "USD"},
            "comps": {"results": [{"symbol": sym, "name": "Name", "currency": "USD", **dict.fromkeys(O._MULTIPLES, 1.0)}, {"symbol": "PEER", **dict.fromkeys(O._MULTIPLES, 1.0)},
                                  {"_stat": "median", **dict.fromkeys(O._MULTIPLES, 1.0)}], "peers": ["PEER"], "as_of_na": "undated"}}
    for k, v in change.items():
        base[k] = v if v is None or callable(v) else dict(base[k], **v)

    def broken(p):
        raise LookupError("Yahoo refused")
    ui = Terminal({v: broken if base[v] is None else (lambda p, v=v: dict({"sources": SRC}, **base[v])) for v in ("board", "snapshot", "consensus", "comps")})
    ui.views["financials"] = lambda p: dict({"sources": SRC}, **base["cash" if p["statement"] == "cash" else "income"])
    try:
        err, ans = rpc(ui.port, "company_brief", {"symbol": sym})
    finally:
        ui.close()
    return err, ans, {b["item"]: b["reason"] for b in ans.get("blank") or []}


err, br, why = brief()
check(not err and br["status"] == "ok" and not why, f"nothing blank: no reasons ({why})")

TWD = "Revenue left blank: Yahoo names it in TWD, not USD."
XBRL = "Yahoo Finance statements used instead: SEC EDGAR's XBRL income statement for TSM stops at 2024-12-31"
err, br, why = brief(consensus={"results": [{"period": "FY Dec 2027 (+1y)", "eps": 12.0, "eps_n": 30, "rev": None, "rev_n": 40, "note": "Thin (2 analysts)"},
                                            {"period": "FY Dec 2028", "eps": None, "eps_n": 0, "rev": None, "rev_n": 7}], "notes": [TWD]},
                     income={"status": "fallback", "notes": [XBRL]}, cash={"status": "fallback", "notes": [XBRL]})
check(why["estimates.FY Dec 2027 (+1y): revenue"] == TWD and why["estimates.FY Dec 2028: revenue"] == TWD
      and why["estimates.FY Dec 2028: eps"] == "No analyst estimate for this period.", f"revenue of 40 analysts is blank for its currency, not for want of analysts ({why})")
check(any(TWD in n and "estimates" in n for n in br["notes"]) and any(n == f"income, cash: {XBRL}" for n in br["notes"]) and br["estimates"]["rows"][0]["note"] == "Thin (2 analysts)",
      f"every block's own notes are carried, named ({br['notes']})")
err, br, why = brief(consensus={"results": [{"period": "Q", "eps": 1.0, "eps_n": 3, "rev": None, "rev_n": 40}]})
check("40 analysts" in why["estimates.Q: revenue"], "without a note the count is not contradicted either")

BANK_EV = "Enterprise value left blank: it carries no meaning for a bank."
NOT_FOR = "bank: EV, EBITDA and gross margin carry no meaning for a bank"
PART = "Partial answer: no data from Yahoo Finance prices for BAC just now (asked again within a minute)"
blank = {"ev_ebitda": None, "ev_sales": None}
full = dict.fromkeys(O._MULTIPLES, 1.0)
err, br, why = brief("JPM", snapshot={"results": [{"symbol": "JPM", "market_cap": 9e11, "enterprise_value": None, "currency": "USD"}], "notes": [BANK_EV]},
                     comps={"status": "partial", "results": [dict(full, symbol="JPM", currency="USD", note=NOT_FOR, **blank), dict(full, symbol="BAC", note=NOT_FOR + "; same industry", **blank),
                                                             dict(full, symbol="C", note=NOT_FOR, **blank), dict(full, _stat="median", **blank)],
                            "peers": ["BAC", "C"], "notes": [PART]})
check(why["size.enterprise_value"] == BANK_EV and why["multiples.company: ev_ebitda, ev_sales"] == NOT_FOR, f"a bank's own blanks: the view's reason ({why})")
peer = why["multiples.peer_median: ev_ebitda, ev_sales"]
check("BAC, C" in peer and "bank" in peer and "loss" not in json.dumps(br["blank"]) and "same industry" not in peer, f"peer banks are not called loss-makers ({peer})")
check(any(PART in n for n in br["notes"]) and br["status"] == "partial", "what the peer table lacks is said")
err, br, why = brief("RIVN", comps={"results": [dict(full, symbol="RIVN", currency="USD", pe=None, rev_growth=None, note="EV and P/B left out: reported in X, no exchange rate", **blank),
                                                dict(full, symbol="LCID", pe=None), dict(full, _stat="median", pe=None)], "peers": ["LCID"],
                                    "notes": ["P/E for RIVN left blank: earnings zero or negative (-3.1x)", "P/E for LCID left blank: earnings zero or negative (-2x)"]})
check(why["multiples.company: pe"].startswith("P/E for RIVN left blank: earnings") and why["multiples.company: rev_growth"] == "The source gives no value."
      and why["multiples.company: ev_ebitda, ev_sales"].startswith("EV and P/B left out") and "P/E for LCID" in why["multiples.peer_median: pe"],
      f"a loss, a missing figure and a missing exchange rate keep their own reasons ({why})")
NO_RATE = "EV and P/B left out: reported in TWD, no exchange rate"
err, br, why = brief("TSM", snapshot={"results": [{"symbol": "TSM", "market_cap": 9e11, "enterprise_value": None, "currency": "USD"}]},
                     comps={"results": [dict(full, symbol="TSM", currency="USD", note=NO_RATE + "; same industry", **blank), dict(full, symbol="P"), dict(full, _stat="median")]})
check(why["size.enterprise_value"] == NO_RATE, f"a blank enterprise value: the reason of the peer table when the size block has none ({why})")
err, br, why = brief("ANY", comps={"results": [dict(full, symbol="ANY", currency="USD", pe=None, note="same industry"), dict(full, symbol="P"), dict(full, _stat="median")]})
check(why["multiples.company: pe"] == "The source gives no value.", "a note about something else is no reason")

# ---- the currency of a price is one a view named for it
TARGET = {"results": [{"symbol": "SAP.DE", "market_cap": 1e10, "enterprise_value": 1e10, "currency": "EUR", "target_currency": "USD"}], "currency": "EUR"}
err, br, why = brief("SAP.DE", snapshot=dict(TARGET, content="### SAP  `SAP.DE`\n\n| Last | 1,100.00 EUR (+1.0%) |"), comps=None)
check(br["quote"]["currency"] == "EUR" and br["quote"]["unit"] == "EUR per share", f"never the currency of the price target ({br['quote']})")
err, br, why = brief("SAP.DE", snapshot=dict(TARGET, content="### SAP  `SAP.DE`"), comps=None)
check(br["quote"]["currency"] is None and br["quote"]["unit"] is None and "do not assume" in why["quote.currency"], f"not named: blank with the reason ({br['quote']})")
err, br, why = brief(income={"currency": None}, cash={"currency": None}, consensus={"currency": None},
                     snapshot={"results": [{"symbol": "TSM", "market_cap": None, "enterprise_value": None}], "currency": None,
                               "notes": ["Market cap and enterprise value left blank: Yahoo did not name the trading currency."]})
check(all("did not name the currency" in why[f"{b}.currency"] for b in ("size", "financials", "estimates"))
      and all(why[f"size.{k}"].startswith("Market cap and") for k in ("market_cap", "enterprise_value")), f"a block without a currency says so ({why})")

# ---- no figure at all is no brief
empty = dict(snapshot={"results": [{"symbol": "SIVB"}], "currency": None}, board={"results": [{"symbol": "SIVB", "price": None}]}, consensus={"results": []},
             income={"results": []}, cash={"results": []}, comps={"results": []})
err, ans, _w = brief("SIVB", **empty)
check(err and ans["error"]["kind"] == "not_covered" and "delisted" in ans["error"]["message"], f"a delisted company: an error, not an empty brief ({ans})")
err, ans, _w = brief("SIVB", **dict(empty, board=None))
check(err and ans["error"]["kind"] == "not_covered" and "Yahoo refused" not in ans["error"]["message"], f"no price for a company its source answers for with nothing: not a passing trouble ({ans})")
err, ans, _w = brief("SIVB", **dict(empty, board=None, snapshot=dict(empty["snapshot"], status="partial", notes=["Partial answer: no data from Yahoo Finance profile"])))
check(err and ans["error"]["kind"] == "upstream", f"half an answer says nothing about the company ({ans})")
err, ans, _w = brief("SIVB", **dict(empty, board=None, snapshot=None))
check(err and ans["error"]["kind"] == "upstream" and "Yahoo refused" in ans["error"]["message"], f"a source that refused is not taken for one without data ({ans})")

# ---- SEC search: foreign companies, and one document that fails
CIK, asked = "0001046179", []


def hit(n, form):
    acc = f"0001046179-26-00000{n}"
    return {"_id": f"{acc}:d{n}.htm", "_source": {"adsh": acc, "form": form, "file_date": f"2026-0{n}-01", "ciks": [CIK]}}


def index(url, **kw):
    q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
    asked.append(q)
    hits = [h for h in (hit(1, "20-F"), hit(2, "6-K"), hit(3, "40-F"), hit(4, "10-K"), hit(5, "10-K")) if h["_source"]["form"] in q["forms"].split(",")]
    return {"hits": {"total": {"value": len(hits)}, "hits": hits}}


def document(url):
    if url.endswith(("d2.htm", "d4.htm")):
        raise failure[0]
    return "<p>New tariffs on chips.</p>"


def ends(call, name, args):
    """The call that is cancelled while it runs is dropped where it stands, and the client hears nothing."""
    token = M._CALL.set(call)
    try:
        got = M.handle_request({"jsonrpc": "2.0", "id": call.id, "method": "tools/call", "params": {"name": name, "arguments": args}}, port=ui.port)
    except M.Cancelled:
        got = "dropped"
    finally:
        M._CALL.reset(token)
    check(got == "dropped", f"{name}: cancelled, no answer and no internal error ({got})")


failure = [TimeoutError("timed out")]
ui = Terminal({v: (lambda p: {"results": [{"symbol": "X", "a": 1}], "as_of": "2026-01-01", "sources": SRC}) for v in ("board", "key_developments")})
real = composite.fetch, ai_tools.sec_fetch, sec_events.cik_for
composite.fetch, ai_tools.sec_fetch, sec_events.cik_for = index, document, lambda s: CIK
try:
    for failure[0] in (TimeoutError("timed out"), OSError("socket shutdown"), RuntimeError("odd page"), M.QueryError(502, "upstream", "SEC EDGAR answered HTTP 500.")):
        err, s = rpc(ui.port, "sec_search", {"symbol": "TSM", "query": "tariff", "limit": 5})
        got = {r["form"]: r for r in s.get("results") or []}
        check(not err and set(got) == {"20-F", "6-K", "40-F", "10-K"} and got["20-F"]["snippets"] and got["40-F"]["snippets"], f"a foreign company's reports are found ({s})")
        check(got["6-K"]["snippets"] == [] and "could not be read" in got["6-K"]["reason"], f"{type(failure[0]).__name__}: costs that document only ({got['6-K']})")
        err, s = rpc(ui.port, "sec_search", {"symbol": "TSM", "query": "tariff", "forms": ["10-K"]})
        check(not err and [bool(r["snippets"]) for r in s["results"]] == [True, False], f"{type(failure[0]).__name__}: the other annual report is still quoted ({s})")
    err, s = rpc(ui.port, "sec_search", {"symbol": "TSM", "query": "tariff", "forms": ["6-K"]})
    check(not err and asked[-1]["forms"] == "6-K", "a foreign form can be named")
    err, s = rpc(ui.port, "sec_search", {"symbol": "SAP.DE", "query": "tariff"})
    check(err and "trades in the U.S." in s["error"]["message"], f"a listing elsewhere: how to ask instead ({s})")
    ui.views["key_developments"] = lambda p: {"results": [], "as_of_na": "none", "sources": SRC}
    check(any("sec_search" in n and "6-K" in n for n in rpc(ui.port, "sec_8k", {"symbol": "TSM"})[1]["notes"]), "no 8-K: a foreign company files something else")

    # a cancel in the middle of a document sends nothing at all, whatever the cut connection raises
    for exc in (OSError("cut"), RuntimeError("cut")):
        call = M.Call(7)

        def cut(url, call=call, exc=exc):
            call.cancel()
            raise exc
        ai_tools.sec_fetch = cut
        ends(call, "sec_search", {"symbol": "TSM", "query": "tariff", "forms": ["10-K"]})
    call = M.Call(8)
    real_call, O.call = O.call, lambda *a, **k: (call.cancel(), 1 / 0)
    try:
        ends(call, "calc", {})
    finally:
        O.call = real_call
finally:
    composite.fetch, ai_tools.sec_fetch, sec_events.cik_for = real

# ---- the descriptions say the units that the answers have
text = {name: spec[1] for name, spec in O.OUTSIDE.items()}
COL = contract.COLUMNS
check(rpc(ui.port, "calc", {"expression": "pct_change(100, 110)"})[1]["result"] == 0.1 and "pct_change(100, 110) = 0.1" in text["calc"], "calc: a change of two numbers is a fraction")
ui.views["board"] = lambda p: {"results": [{"date": f"2026-0{i}-01", "close": 100 * 1.1 ** i} for i in range(1, 5)], "as_of": "2026-04-01", "sources": SRC}
d = rpc(ui.port, "market_board", {})[1]["dataset"]
last = rpc(ui.port, "calc", {"expression": "pct_change(x)", "columns": {"x": f"{d}.close"}})[1]["results"][-1]
check(any(abs(v - 10) < 1e-6 for v in last.values() if isinstance(v, float)) and "pct_change(x) is in percent (10)" in text["calc"], f"calc: along a column it is in percent ({last})")
last = rpc(ui.port, "calc", {"expression": "cumret(pct_change(x))", "columns": {"x": f"{d}.close"}})[1]["results"][-1]
check(any(abs(v - 33.1) < 1e-6 for v in last.values() if isinstance(v, float)) and "cumret(pct_change(x))" in text["calc"], f"calc: cumret takes returns ({last})")
st = rpc(ui.port, "data_read", {"dataset": d, "stats": ["pct_chg"], "columns": ["close"]})[1]
check("33.1" in json.dumps(st) and "pct_chg, cagr, ann_vol and max_dd are in percent" in text["data_read"], f"data_read: statistics in percent ({str(st)[:300]})")
check("basis points" in text["market_board"] and "range52: 0 (low) to 100 (high)" in text["market_board"] and COL["board"]["range52"][0] == "pct", "market_board: yields and range52")
check(not any(w in text["company_valuation"] for w in ("mean", "deviation")) and all(w in text["company_valuation"] for w in ("median", "p10", "p90", "0 to 100")), "company_valuation: median and percentiles")
pp = COL["policy_path_table"]
check(pp["rate"][0] == "pct" and all(pp[k][0] == "bp" for k in ("step", "cum_bp", "chg_1w", "vs_policy")) and "rate in percent, step, cum_bp, chg_* and vs_policy in basis points" in text["policy_path"]
      and "priced in percent of a 25 bp move" in text["policy_path"], "policy_path: percent, basis points, share of a move")
check(all(COL["global_yields"][k][0] == "bp" for k in ("slope_2s10s", "y10_chg_1m", "y10_chg_1y", "market10_chg")) and "slope_2s10s and the changes (*_chg*) in basis points" in text["global_yields"], "global_yields")
check(COL["consensus"]["eps_chg_7d"][0] == "fraction" and "eps_chg_* as fractions" in text["company_consensus"] and "whole currency units" in text["company_consensus"], "company_consensus")
check(all(COL["comps"][k][0] == "fraction" for k in ("ret_1y", "div_yield", "op_margin", "rev_growth")) and COL["comps"]["mcap_usd"][0] == "usd_bn" and "ret_1y and div_yield as fractions" in text["company_comps"], "company_comps")
check("formatted text" in text["company_earnings"], "company_earnings is text, not a table")
ui.views["board"] = lambda p: {"results": [{"symbol": "SPY", "price": 600.0, "ytd": 0.1, "range52": 81.7}, {"symbol": "^TNX", "price": 4.3, "ytd": 90.1}], "as_of": "2026-01-01", "sources": SRC}
u = rpc(ui.port, "market_board", {"symbols": "SPY,^TNX"})[1]["units"]
check(u[columns.X_UNIT_KINDS["fraction"]] == "ytd" and "range52" in u[columns.X_UNIT_KINDS["score"]] and "basis points" in u["for the yields (^TNX)"], f"and every table names the units of its columns ({u})")

# ---- set-ups of 1.9: a bond by its issuer alone
ui.views["bond_lookup"] = lambda p: {"results": [{"issuer": p["issuer"]}], "as_of": "2026-01-01", "sources": SRC}
err, ans = rpc(ui.port, "bond_lookup", {"issuer": "APPLE INC"})
check(not err and ans["results"][0]["issuer"] == "APPLE INC" and rpc(ui.port, "bond_lookup", {"all_types": True})[0], f"bond_lookup takes a company or an issuer ({ans})")

# ---- the self-test and the link claim only what they saw
real_check, M._own_server_check = M._own_server_check, lambda port: {"ok": True, "tools": 19, "seconds": 0.1, "message": ""}
try:
    r = M.self_test(ui.port)
    check(r["ok"] and r["terminal"]["this_folder"] is True and ", this folder)" in M.self_test_text(r), "this folder, when the terminal said so")
    old = Terminal(version="1.9.0")
    del old.config["folder"]
    r = M.self_test(old.port)
    check("this folder" not in M.self_test_text(r) and "does not say from which folder" in M.self_test_text(r) and "1.9.0" in M.self_test_text(r), f"an older terminal names none ({M.self_test_text(r)})")
    old.close()
    M._own_server_check = lambda port: {"ok": False, "tools": 0, "seconds": 0.1, "message": "it answered, but not as expected"}
    r = M.self_test(ui.port)
    check(not r["ok"] and "[FAIL] MCP server" in M.self_test_text(r), "a server that does not answer right fails the self-test, however well the terminal does")
finally:
    M._own_server_check = real_check
check(M._own_server_check(ui.port)["ok"], "the check itself: a real server is started and asked")


class Busy(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass  # lt-allow: a quiet test server

    def do_GET(self):
        self.send_response(503)
        self.send_header("Content-Length", "0")
        self.end_headers()


busy = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Busy)
threading.Thread(target=busy.serve_forever, daemon=True).start()
ln = O.link(busy.server_address[1])
check(ln["state"] == "slow" and "busy" in ln["message"], f"a terminal that is too busy is not another program ({ln})")
busy.shutdown()
busy.server_close()
gone = Terminal()
gone.close()
local_paths.RUN_DIR.mkdir(parents=True, exist_ok=True)
(TMP_LOCAL / "run" / "ports.json").write_text(json.dumps({"ui": gone.port}), encoding="utf-8")
for name, pid, state in (("v5", 0, "not_running"), ("v5", os.getpid(), "starting"), ("ui", os.getpid(), "not_running")):
    (local_paths.RUN_DIR / f"{name}.json").write_text(json.dumps({"supervisor": pid}), encoding="utf-8")
    ln = O.link(gone.port)
    check(ln["state"] == state and ("is starting" in ln["message"]) is (state == "starting"), f"{name} {pid}: {state} ({ln})")

# ---- 2026-07-28: no batches, and only that version in _meta
two = [{"jsonrpc": "2.0", "id": 1, "method": "ping"}, {"jsonrpc": "2.0", "id": 2, "method": "ping"}]
c = Client(ui.port)
c.rpc("server/discover", modern())
c.send(two)
r = c.wait(lambda m: True, 10)
check(isinstance(r, dict) and r["id"] is None and r["error"]["code"] == -32600 and "2026-07-28" in r["error"]["message"], f"no batch after a request of that version ({r})")
r = c.rpc("initialize", dict(HELLO, protocolVersion="2024-11-05"))
c.send(two)
check(isinstance(c.wait(lambda m: True, 10), list), "a client that then shakes hands the old way has them again")
c.close()
c = Client(ui.port)
c.send([dict(two[0], method="tools/list", params=modern()), two[1]])
r = c.wait(lambda m: True, 10)
check(isinstance(r, dict) and r["error"]["code"] == -32600, f"nor a batch that names the version itself ({r})")
for method in ("server/discover", "tools/list", "tools/call"):
    for v in M.HANDSHAKE_PROTOCOLS:
        e = c.rpc(method, {"_meta": dict(META, **{M.META_VERSION: v}), "name": "calc", "arguments": {"expression": "1"}}).get("error") or {}
        check(e.get("code") == -32022 and e["data"] == {"supported": ["2026-07-28"], "requested": v}, f"{method} naming {v} in _meta is refused ({e})")
check(c.rpc("server/discover", modern())["result"]["supportedVersions"] == ["2026-07-28"], "discover lists the versions a request can name")
c.close(), ui.close()
done("test_mcp_cli_truth")
