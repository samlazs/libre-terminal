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
with patch.object(cards, "read", return_value={"results": [{"series_id": "DGS10", "title": "10Y", "observation_end": "2026-01-02"}]}):
    item = M.call_tool("find_widgets", {"kind": "series", "query": "Treasury"})["results"][0]
    check(item["id"] == "DGS10" and item["last_date"] == "2026-01-02", "FRED IDs and dates")
done("test_ai_cards")
