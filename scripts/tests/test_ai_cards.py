"""Only catalog data cards may be queried, with bounded, attributed results."""
import json
from unittest.mock import patch

from _common import check, done

import mcp_server as M
from ai import cards, datasets, http_api, service, workspaces

ep = "/api/v1/derivatives/options/chains"
wid = "derivatives_options_chains_cboe_obb"
widgets = {wid: {"type": "table", "endpoint": ep, "params": [
    {"paramName": "provider", "value": "cboe"}, {"paramName": "symbol"}, {"paramName": "side"}]}}
spec = {ep: {"get": {"parameters": [{"name": "side", "in": "query", "schema": {"enum": ["call", "put"]}}]}}}
catalog = cards.schemas(widgets, spec)
check(not cards.schemas(widgets, {ep: {"post": {}}}), "POST is not an available read")
check(catalog[wid]["params"]["side"]["options"] == ["call", "put"], "OpenAPI enums")
entry = {("v5", wid): {"read": catalog[wid]}}
rows = [{"strike": i, "mark": 3.5, "volume": i * 2} for i in range(2000)]
with patch.object(workspaces, "widget_catalog", return_value=entry), patch.object(cards, "_get", return_value={"results": rows}) as get:
    for args in ({}, {"card": "../bad"}, {"card": wid, "view": "chart"}, {"card": wid, "params": {"token": "private"}},
                 {"card": wid, "params": {"provider": "other"}}, {"card": wid, "params": {"side": "wrong"}}):
        try:
            M.call_tool("query_view", args)
        except ValueError:
            continue
        raise AssertionError(args)
    check(not get.called, "invalid card and parameter requests never issue HTTP")
    args = {"card": wid, "params": {"symbol": "SPY"}, "detail": "summary"}
    sink = []
    result = M.run_tool_local("query_view", args, rows_out=sink)
    check(len(sink) == 2000 and result["truncated"] and result["total"] == 2000, "full dataset behind bounded answer")
    ds = datasets.build("d1", sink, result, {"tool": "query_view", "args": args})
    summary = datasets.answer(ds, result, sink, args)
    check(len(json.dumps(summary)) <= 3000 and summary["truncated"] and summary["returned"] < 2000, "bounded chain summary")
    check(get.call_args.args[0] == ep, "endpoint comes from the catalog")
    store = datasets.DatasetStore()
    store.put(ds)
    atm, _, _ = datasets.read(store, {"dataset": "d1", "match": {"strike": 500}}, "d2")
    check(len(json.dumps(atm)) <= 3000 and atm["results"][0]["strike"] == 500, "ATM slice")
    item = {"kind": "chart", "binding": {"tool": "query_view", "params": args, "x": "strike", "y": ["mark"]}}
    fresh = workspaces.refresh_item(item, None)
    check(fresh["refetched"] and fresh["points"] == 2000 and len(fresh["rows"]) <= 1500, "live chart uses capped rows")
    item.update(kind="table", recipe={"data_read": {}})
    try:
        workspaces.refresh_item(item, None)
        raise AssertionError("derived recipes must not refetch their raw parent")
    except workspaces.WorkspaceError:
        pass
    item.pop("recipe")
    check(workspaces.refresh_item(item, None)["rows"][0] == {"mark": 3.5}, "table projects the bound fields")


def post(route, **body):
    return http_api.handle("POST", "/api/ai/" + route, "", json.dumps(body).encode(), {"Content-Type": "application/json"})


with patch.object(http_api.providers, "is_allowed", return_value=False):
    for n in (8001, service.MAX_MESSAGE):
        check(post("chat", message="x" * n)[0] == 403, "valid long question reaches connection gate")
    check(post("chat", message="x" * (service.MAX_MESSAGE + 1))[0] == 400, "oversize question refused")
ctx = {"mode": "cards", "cards": [{"widgetId": wid, "params": {"symbol": "SPY", "reviewed_symbols": "CANARY"}}]}
evidence = post("context-preview", context=ctx)[1]["evidence"]
check(evidence == service.context_block(service.normalize_context(ctx)) and "CANARY" not in evidence and
      "SPY" in evidence, "preview is exactly the privacy-filtered evidence")
with patch.object(cards, "read", return_value={"results": [{"series_id": "DGS10", "title": "10Y", "observation_end": "2026-01-02"}]}) as mocked_read:
    item = M.call_tool("find_widgets", {"kind": "series", "query": "canada productivity"})["results"][0]
    check(item["id"] == "DGS10" and item["last_date"] == "2026-01-02", "FRED IDs and dates")
    check(mocked_read.call_args.args[1]["query"] == "canada;productivity"
          and mocked_read.call_args.args[1]["order_by"] == "search_rank",
          "series search normalizes multi-word queries to ';' terms and search_rank")
check(cards._search_terms("GDP (real growth)") == "GDP;real;growth"
      and cards._search_terms('"labor productivity" canada') == "labor productivity;canada",
      "search terms strip regex metacharacters and keep quoted phrases clean")

# ---- Fixed provider is locked in schemas() and hidden from model-facing param_specs
mp_spec = {ep: {"get": {"parameters": [
    {"name": "provider", "in": "query", "required": True, "schema": {"enum": ["cboe", "yfinance", "deribit"]}},
    {"name": "symbol", "in": "query", "schema": {"type": "string"}},
]}}}
mp_cat = cards.schemas(widgets, mp_spec)
check(mp_cat[wid]["params"]["provider"] == {"default": "cboe", "options": ["cboe"], "required": False},
      "fixed provider is never advertised as a multi-provider required choice")

# ---- Unmocked loopback HTTP tests: HTTP 204 empty body, redacted HTTP 400 detail, _v5_fetch 204, and data-budget refund
import http.server  # noqa: E402
import threading  # noqa: E402
from ai import tools as ai_tools  # noqa: E402


class _StubV5(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if "empty=1" in self.path:
            self.send_response(204)
            self.end_headers()
            return
        if "bad=1" in self.path:
            raw = json.dumps({"detail": "Invalid country 'XX' at https://secret.example?api_key=SECRET123"}).encode()
            self.send_response(400)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return
        if "section=" in self.path:                     # a section is one string: what was hidden in it is counted in a header
            raw = json.dumps("Risks <i hidden>HID</i>rose.").encode()
            self.send_response(200)
            self.send_header("X-Terminal-Hidden-Parts", json.dumps({"hidden_parts": 3}))
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return
        raw = json.dumps({"results": [{"series_id": "RTFPNACAA632NRUG", "title": "TFP Canada", "observation_end": "2019-01-01"}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _StubV5)
srv.daemon_threads = True
v5_port = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()
try:
    check(cards._get("/api/v1/economy/fred_search", {"empty": 1}, v5_port=v5_port) == {"results": []},
          "cards._get treats HTTP 204 as empty results instead of crashing JSON decode")
    try:
        cards._get("/api/v1/economy/fred_search", {"bad": 1}, v5_port=v5_port)
        check(False, "HTTP 400 should raise QueryError")
    except M.QueryError as exc:
        check(exc.status == 400 and exc.kind == "input" and "Invalid country 'XX'" in exc.message
              and "SECRET123" not in exc.message and "https://" not in exc.message,
              f"HTTP 400 surfaces redacted detail ({exc.message})")
    with patch.object(ai_tools, "v5_base", return_value=f"http://127.0.0.1:{v5_port}"):
        check(ai_tools._v5_fetch("/api/v1/economy/fred_search", {"empty": 1}) == {"results": []},
              "tools._v5_fetch treats HTTP 204 as empty results")
        said = ai_tools.sec_filing_text("AAPL", "risk_factors")
        check(said["document"]["text"].split() == ["Risks", "rose."] and any(n.startswith("4 hidden parts left out") for n in said["notes"]),
              f"a section of a filing: hidden parts left out here and in the data service are said ({said['notes']})")
    # Local validation errors refund the 40-call data budget while still counting in total calls
    ctx_turn = ai_tools.TurnContext("turn1", "ws1")
    ctx_turn.max_data, ctx_turn.max_all = 40, 120
    with patch.object(workspaces, "widget_catalog", return_value=entry):
        _, err_ans, is_err = ai_tools.execute("query_view", {"card": wid, "params": {"provider": "other"}}, ctx_turn)
    check(is_err and "provider is fixed" in err_ans["error"]["message"].lower()
          and ctx_turn.calls == 1 and ctx_turn.data_calls == 0,
          f"local validation rejection refunds data_calls ({ctx_turn.calls=}, {ctx_turn.data_calls=})")
    with patch.object(workspaces, "widget_catalog", return_value=entry), patch.object(cards, "_get", return_value={"results": "not-a-list"}):
        _, nt_ans, nt_err = ai_tools.execute("query_view", {"card": wid, "params": {"symbol": "SPY"}}, ctx_turn)
    check(nt_err and nt_ans["error"]["kind"] == "upstream" and ctx_turn.data_calls == 1,
          f"post-fetch non-tabular answer does not refund data_calls ({ctx_turn.data_calls=})")
finally:
    srv.shutdown()

done("test_ai_cards")
