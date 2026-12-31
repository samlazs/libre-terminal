"""Agent datasets (terminal/ai/datasets.py): whole tables kept server-side, a digest or a page for the model, data_read,
figures verified only against what was shown, the context meter, the tool-definition budget, a stable cached prefix and
the bridge digest. Offline: the views are hand-built fixtures behind mcp_server.query (no server, no network)."""

import datetime as dt
import json
import math
import re
import threading

from _common import check, done

import httpx  # noqa: E402
import mcp_server as M  # noqa: E402
from ai import datasets, http_client, service, tools, verify, workspaces  # noqa: E402

SRC = [{"name": "Yahoo Finance", "detail": "test fixture", "url": "https://finance.yahoo.com/"},
       {"name": "FRED", "detail": "DGS10", "url": "https://fred.stlouisfed.org/series/DGS10"}]

# ---- fixtures: 5Y daily ^GSPC OHLC (1,260 business days to 2026-12-08) + FRED:DGS10 compare, as a chart-only view
N = 1260
days, d = [], dt.date(2026, 12, 8)
while len(days) < N:
    if d.weekday() < 5:
        days.append(d.isoformat())
    d -= dt.timedelta(days=1)
days.reverse()                                       # oldest first
close = [3000.0 + i for i in range(N)]               # min 3000 at the oldest day, max 4259 at the newest
dgs = [round(4.0 - abs(i - 600) * 0.004, 3) for i in range(N)]     # max 4.0 at day 600, min 1.364 at the newest


def chart_view(params):
    candle = {"type": "candlestick", "name": "^GSPC", "x": days, "open": [c - 1 for c in close],
              "high": [c + 5 for c in close], "low": [c - 5 for c in close], "close": close}
    line = {"type": "scatter", "name": "DGS10", "x": days, "y": dgs}
    return {"data": [candle, line], "layout": {"title": {"text": "^GSPC vs DGS10"}}, "as_of": days[-1], "currency": "USD",
            "sources": SRC}


COMPS = [{"ticker": t, "name": f"{t} Inc.", "market_cap": 1.0e11 * (i + 1), "ev_ebitda": 10.5 + i, "pe": 20.25 + i,
          "note": None if i % 3 else ""} for i, t in enumerate(["AAPL", "MSFT", "GOOGL", "AMZN", "META", "NVDA", "ORCL",
                                                                "IBM", "CRM", "ADBE", "INTC", "Peer median"])]


def comps_view(params):
    return {"results": [dict(r) for r in COMPS], "as_of": "2026-12-07", "currency": "USD", "sources": SRC[:1],
            "notes": ["Multiples in USD, LTM."]}


PRICES = [{"date": "2026-02-03", "close": 99.0, "vol": 30.0}, {"date": "2026-01-30", "close": 110.0, "vol": 20.0},
          {"date": "2026-01-02", "close": 100.0, "vol": 10.0}]


def prices_view(params):
    return {"results": [dict(r) for r in PRICES], "as_of": "2026-02-03", "currency": "USD", "sources": SRC[:1]}


VIEWS = {"chart": chart_view, "comps": comps_view, "prices": prices_view}
calls = []


def fake_query(view, params=None, *, port=None, timeout=None):
    calls.append(view)
    return VIEWS[view](params or {})


M.query = fake_query


def body_of(fenced: str) -> str:
    return fenced.split("\n", 1)[1].rsplit("\n<<<END_UNTRUSTED_DATA", 1)[0]


def run(ctx, name, **args):
    tid, ans, err = tools.execute(name, args, ctx)
    return tid, ans, err, body_of(tools.fence(name, tid, ans))


GSPC = {"view": "chart", "params": {"symbol": "^GSPC", "compare": "FRED:DGS10", "range": "5Y"}}
ctx = tools.TurnContext("turn-ds", "ws-none")

# ---- 1. a 1,260-row series answer comes back as a summary digest; the rows stay in the store
tid, ans, err, body = run(ctx, "query_view", **GSPC)
dg = json.loads(body)
check(not err and tid == "t1" and dg["detail"] == "summary" and dg["dataset"] == "t1", f"large answer -> summary ({body[:200]})")
check(len(body) <= datasets.SUMMARY_MAX <= 3_500, f"digest within {datasets.SUMMARY_MAX} characters ({len(body)})")
check("^GSPC" in dg["label"] and "DGS10" in dg["label"] and f"{days[0]}..{days[-1]}" in dg["label"] and "USD" in dg["label"],
      f"semantic label ({dg['label']})")
check([c["name"] for c in dg["columns"]] == ["x", "^GSPC open", "^GSPC high", "^GSPC low", "^GSPC close", "DGS10"]
      and [c["type"] for c in dg["columns"]] == ["date"] + ["num"] * 5 and all(c["unit"] is None for c in dg["columns"]),
      f"columns with units (undeclared: null) ({dg['columns']})")
check(datasets._UNITS_NOTE in dg["notes"], "undeclared units named in a note, never inferred")
check(dg["row_count"] == N and dg["key"] == "x" and dg["range"] == [days[0], days[-1]] and dg["order"] == "desc",
      "row_count, key range, order")
check([r["x"] for r in dg["rows"]] == [days[-1], days[-2], days[-3], days[0]], "newest 3 rows + oldest 1")
check(dg["rows"][0] == {"x": days[-1], "^GSPC open": 4258.0, "^GSPC high": 4264.0, "^GSPC low": 4254.0, "^GSPC close": 4259.0,
                        "DGS10": 1.364}, f"newest row verbatim ({dg['rows'][0]})")
check(dg["stats"]["^GSPC close"] == {"last": 4259.0, "min": [3000.0, days[0]], "max": [4259.0, days[-1]], "n": N},
      f"close stats ({dg['stats']['^GSPC close']})")
check(dg["stats"]["DGS10"] == {"last": 1.364, "min": [1.364, days[-1]], "max": [4.0, days[600]], "n": N},
      f"DGS10 stats ({dg['stats']['DGS10']})")
check(dg["more"] == "data_read t1 (rows | resample | stats)" and list(dg)[-2:] == ["more", "tool_call_id"], "steering line last")
check(dg["sources"] == SRC and dg["as_of"] == days[-1] and dg["currency"] == "USD", "meta kept")
check(len(ctx.store.get("t1").rows) == N and len(ctx.cache["t1"]["payload"]["results"]) == N,
      "full rows stay in the store and the turn record (charts bind them)")
_, page, err, pbody = run(ctx, "data_read", dataset="t1", limit=200)
check(not err and page["total_rows"] == N and page["has_more"] and page["next_offset"] == len(page["results"]) > 50
      and page["results"][0]["x"] == days[-1] and len(pbody) <= tools.FENCE_MAX, f"rows readable by data_read ({len(page['results'])})")
_, last, err, _ = run(ctx, "data_read", dataset="t1", offset=N - 1)
check(not err and [r["x"] for r in last["results"]] == [days[0]] and last["has_more"] is False and "next_offset" not in last,
      "the oldest row read by offset")

# ---- 2. a 12-row comps answer is inline and byte-identical to the answer before datasets
ctx2 = tools.TurnContext("turn-ds2", "ws-none")
before = dict(M.compact_payload("comps", comps_view({}), limit=40, compact=True), tool_call_id="t1")
tid2, ans2, err, _ = run(ctx2, "company_comps", symbol="AAPL")
check(not err and tools.fence("company_comps", tid2, ans2) == tools.fence("company_comps", "t1", before),
      "small answer inline, byte-identical (detail=auto)")
check(ctx2.store.get("t1") is not None and len(ctx2.store.get("t1").rows) == 12, "and still stored as a dataset")

# ---- 3. data_read on a hand-checked fixture: closes 100, 110, 99
ctx3 = tools.TurnContext("turn-ds3", "ws-none")
tp, _, _, _ = run(ctx3, "query_view", view="prices")
_, a, err, _ = run(ctx3, "data_read", dataset=tp, stats=["last", "chg", "pct_chg", "min", "max", "max_dd", "mean", "median", "std",
                                                         "pctile(50)", "zscore"])
c = a["results"][0]
check(not err and c["column"] == "close" and c["last"] == 99.0 and c["chg"] == -1.0 and c["pct_chg"] == -1.0 and c["min"] == 99.0
      and c["max"] == 110.0 and c["max_dd"] == -10.0 and c["mean"] == 103.0 and c["median"] == 100.0 and c["pctile_50"] == 100.0
      and abs(c["std"] - math.sqrt(37)) < 1e-6 and abs(c["zscore"] + 4 / math.sqrt(37)) < 1e-6 and c["n"] == 3,
      f"close stats hand-checked ({c})")
v = a["results"][1]
check(v["column"] == "vol" and v["chg"] == 20.0 and v["pct_chg"] == 200.0 and v["max_dd"] == 0.0, f"vol stats ({v})")
tst = a["dataset"]
check(ctx3.store.get(tst) is not None and ctx3.store.get(tst).rows == a["results"] and ctx3.cache[tst]["payload"]["results"] == a["results"]
      and a["sources"] == SRC[:1], "stats registered as a small dataset under the call's id, sources kept")
_, a, err, _ = run(ctx3, "data_read", dataset=tp, **{"from": "2026-01-15"})
check(not err and [r["close"] for r in a["results"]] == [99.0, 110.0] and a["total_rows"] == 2, "from (date)")
_, a, err, _ = run(ctx3, "data_read", dataset=tp, to="2026-01")
check(not err and [r["close"] for r in a["results"]] == [110.0, 100.0], "to (a month prefix)")
_, a, err, _ = run(ctx3, "data_read", dataset=tp, columns=["close"], order="asc")
check(not err and a["results"] == [{"date": "2026-01-02", "close": 100.0}, {"date": "2026-01-30", "close": 110.0},
                                   {"date": "2026-02-03", "close": 99.0}], f"columns (key kept) and order ({a['results']})")
_, a, err, _ = run(ctx3, "data_read", dataset=tp, order="asc", offset=1, limit=1)
check(not err and a["results"] == [{"date": "2026-01-30", "close": 110.0, "vol": 20.0}] and a["has_more"] and a["next_offset"] == 2,
      "offset and limit page")
_, a, err, _ = run(ctx3, "data_read", dataset=tp, resample="M")
check(not err and a["results"] == [{"date": "2026-02-03", "close": 99.0, "vol": 30.0}, {"date": "2026-01-30", "close": 110.0, "vol": 20.0}]
      and a["resample"] == "M:last", f"monthly resample, last ({a['results']})")
_, a, err, _ = run(ctx3, "data_read", dataset=tp, resample="M:sum", columns=["vol"])
check(not err and a["results"] == [{"date": "2026-02-03", "vol": 30.0}, {"date": "2026-01-30", "vol": 30.0}], "monthly sum")
_, a, err, _ = run(ctx3, "data_read", dataset=tp, resample="M:mean", columns=["close"], order="asc")
check(not err and a["results"] == [{"date": "2026-01-30", "close": 105.0}, {"date": "2026-02-03", "close": 99.0}], "monthly mean")
_, a, err, _ = run(ctx3, "data_read", dataset=tp, stats=["chg"], **{"from": "2026-01-30"})
check(not err and a["results"][0]["chg"] == -11.0 and a["range"] == ["2026-01-30", "2026-02-03"], "stats of a key range")
_, a, err, _ = run(ctx3, "data_read", dataset=tp, columns=["foo"])
check(err and "columns: date, close, vol" in a["error"]["message"], f"unknown column named with the valid ones ({a})")
_, a, err, _ = run(ctx3, "data_read", dataset=tp, **{"from": "2030-01-01"})
check(err and "2026-01-02..2026-02-03" in a["error"]["message"], f"empty range names the dataset's range ({a})")
_, a, err, _ = run(ctx3, "data_read", dataset="t99")
check(err and "datasets: " in a["error"]["message"] and tp in a["error"]["message"], f"unknown dataset lists the valid ones ({a})")
_, a, err, _ = run(ctx3, "data_read", dataset=tp, stats=["foo"])
check(err and "pct_chg" in a["error"]["message"], "unknown stat lists the valid ones")
_, a, err, _ = run(ctx3, "data_read", dataset=tp, resample="H")
check(err and "W, M, Q or Y" in a["error"]["message"], "bad resample teaches the format")

# ---- 4. a figure only in hidden rows is unverified; once shown, verified
text = "The ^GSPC close was 3,700.0 that day."
check(any(r.get("^GSPC close") == 3700.0 for r in ctx.cache["t1"]["payload"]["results"]), "3,700 is in the stored rows")
check([u["raw"] for u in verify.verify_numbers(text, ctx.payloads())["unverified"]] == ["3,700.0"], "hidden row figure unverified")
_, a, err, _ = run(ctx, "data_read", dataset="t1", **{"from": days[700], "to": days[700]})
check(not err and a["results"][0]["^GSPC close"] == 3700.0, "the row read by its date")
hit = verify.verify_numbers(text, ctx.payloads())["figures"][0]
check(hit["raw"] == "3,700.0" and hit["state"] == "Unclear" and hit["candidates"][0]["value"] == 3700.0
      and hit["candidates"][0]["dataset"] == "t1", "shown figure traced to its original row, date not named in claim")

# ---- 5. context meter: above the soft cap auto is a summary only and pages hold at most 50 rows
ctx5 = tools.TurnContext("turn-ds5", "ws-none")
_, a, err, _ = run(ctx5, "query_view", detail="rows", limit=200, **GSPC)
check(not err and len(a["results"]) > datasets.SOFT_ROWS and a["dataset"] == "t1", f"below the cap a page holds more ({len(a['results'])})")
check(ctx5.context_chars > 10_000, f"fenced characters counted ({ctx5.context_chars})")
ctx5.context_chars = datasets.CONTEXT_SOFT + 1
_, a, err, _ = run(ctx5, "company_comps", symbol="AAPL")
check(not err and a.get("detail") == "summary" and a["row_count"] == 12, "auto -> summary above the soft cap")
_, a, err, _ = run(ctx5, "query_view", detail="rows", limit=200, **GSPC)
check(not err and len(a["results"]) == datasets.SOFT_ROWS == 50 and a["has_more"], "detail=rows <= 50 above the soft cap")
_, a, err, _ = run(ctx5, "data_read", dataset="t1", limit=200)
check(not err and len(a["results"]) == 50, "data_read <= 50 rows above the soft cap")

# ---- 6. tool definitions within budget; tools and static system byte-identical across two turns
specs = tools.tool_specs(True)
chars = len(json.dumps(specs, separators=(",", ":")))
check(len(specs) == 26 and "data_read" in [t["name"] for t in specs] and "data_read" in [t["name"] for t in tools.tool_specs(False)],
      "26 tools, data_read in both lists")
check(chars <= 21_500, f"tool definitions <= 21,500 characters ({chars})")
for t in specs:
    if t["name"] in M.TOOLS and (M.TOOLS[t["name"]][0] is not None or t["name"] == "query_view"):
        check(t["parameters"]["properties"]["detail"]["enum"] == ["auto", "summary", "rows"], f"{t['name']} takes detail")
reqs = []


def anthropic(request):
    body = json.loads(request.content)
    reqs.append(body)
    if not any(isinstance(m.get("content"), list) and any(b.get("type") == "tool_result" for b in m["content"])
               for m in body["messages"] if isinstance(m, dict)):
        evs = [("message_start", {"type": "message_start", "message": {"id": "m"}}),
               ("content_block_start", {"type": "content_block_start", "index": 0, "content_block":
                                        {"type": "tool_use", "id": "toolu_1", "name": "query_view", "input": {}}}),
               ("content_block_delta", {"type": "content_block_delta", "index": 0, "delta": {"type": "input_json_delta",
                                        "partial_json": json.dumps(GSPC)}}),
               ("message_delta", {"type": "message_delta", "delta": {"stop_reason": "tool_use"}}), ("message_stop", {"type": "message_stop"})]
    else:
        evs = [("content_block_delta", {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "Done."}}),
               ("message_stop", {"type": "message_stop"})]
    raw = "".join(f"event: {e}\ndata: {json.dumps(x)}\n\n" for e, x in evs).encode()
    return httpx.Response(200, headers={"Content-Type": "text/event-stream"}, content=raw)


atarget = {"api": "anthropic", "base_url": "https://api.anthropic.com/v1", "model": "m", "key": "sk-ant-TESTKEY-0123456789",
           "provider": "anthropic", "cloud": True}
for n in range(2):
    tctx = tools.TurnContext(f"turn-cache-{n}", "ws-none")

    def execute(name, args, tctx=tctx):
        tid_, ans_, err_ = tools.execute(name, args, tctx)
        return tid_, tools.fence(name, tid_, ans_), err_
    http_client.run_chat(atarget, service.SYSTEM, [{"role": "user", "content": f"turn {n}"}], tools.tool_specs(True), execute,
                         lambda e, x: None, threading.Event(), transport=httpx.MockTransport(anthropic),
                         dynamic_system=f"Workspace {n}")
check(len(reqs) == 4 and json.dumps(reqs[0]["tools"]) == json.dumps(reqs[2]["tools"]) == json.dumps(reqs[3]["tools"])
      and reqs[0]["system"][0] == reqs[2]["system"][0] and reqs[0]["system"][0]["text"] == service.SYSTEM
      and reqs[0]["system"][1] != reqs[2]["system"][1], "tool list and static system byte-identical across two turns")
check("data_read" in service.SYSTEM and not re.search(r"\d{4}-\d{2}-\d{2}|turn-|\bt\d+\b", service.SYSTEM),
      "the system prompt names data_read (static text: no dates or run ids)")

# ---- 7. the bridge hands the CLI the digest; handle reads have their own cap, outside the data budget
ws = workspaces.create("Datasets")
turn = service.new_turn(ws["id"], None)
try:
    turn.ctx.max_data = 1
    res = service.tool_call(turn.token, "query_view", GSPC)
    tidb = res["tool_call_id"]
    check(res["result"]["detail"] == "summary" and len(json.dumps(res["result"], separators=(",", ":"))) <= datasets.SUMMARY_MAX
          and len(turn.ctx.cache[tidb]["payload"]["results"]) == N, "bridge returns the digest, not the stored payload")
    reads = [service.tool_call(turn.token, "data_read", {"dataset": tidb, "offset": i, "limit": 1})
             for i in range(datasets.HANDLE_CAP)]
    check(not any(r["is_error"] for r in reads), "60 handle reads answered")
    check(turn.ctx.data_calls == 1 and turn.ctx.handle_calls == datasets.HANDLE_CAP == 60, "handle reads not counted as data calls")
    try:
        service.tool_call(turn.token, "data_read", {"dataset": tidb})
        check(False, "61st handle read refused")
    except service.TurnError as e:
        check(e.code == 429 and "data_read" in str(e), "61st handle read refused (429)")
    try:
        service.tool_call(turn.token, "query_view", {"view": "prices"})
        check(False, "data budget still enforced")
    except service.TurnError as e:
        check(e.code == 429, "data budget still enforced")
    turn.ctx.max_handle = None
    r = service.tool_call(turn.token, "data_read", {"dataset": tidb, "stats": ["pct_chg"], "columns": ["^GSPC close"]})
    k = service.tool_call(turn.token, "workspace_add_kpi_strip", {"tiles": [
        {"label": "5Y", "tool_call_id": r["tool_call_id"], "field": "pct_chg", "match": {"column": "column", "equals": "^GSPC close"},
         "format": "percent"}]})
    tile = next(i for i in workspaces.get(ws["id"])["items"] if i["kind"] == "kpi")["tiles"][0]
    check(not k["is_error"] and tile["value"] == r["result"]["results"][0]["pct_chg"] == 41.966667,
          f"a KPI tile binds a stats result ({tile.get('value')})")
finally:
    service.end_turn(turn)

# ---- standalone MCP: today's answer by default; an explicit detail stores the table in the process store
plain = M.run_tool_local("query_view", {"view": "prices"}, ai_mode=False)
check("dataset" not in plain and plain["total_rows"] == 3, "standalone default unchanged")
sm = M.run_tool_local("query_view", dict(GSPC, detail="summary"), ai_mode=False)
check(sm["detail"] == "summary" and sm["dataset"].startswith("s"), "standalone summary with a process handle")
rd = M.run_tool_local("data_read", {"dataset": sm["dataset"], "stats": ["max"], "columns": ["DGS10"]}, ai_mode=False)
check(rd["results"] == [{"column": "DGS10", "max": 4.0, "n": N}], f"standalone data_read ({rd['results']})")

# ---- stats edge cases (review): unsorted dates, short ISO keys, zeros in corr/beta, calendar-daily, non-positive levels
st = datasets.DatasetStore()


def put(did, rows):
    st.put(datasets.build(did, rows, {"sources": SRC}, {"tool": "test", "args": {}}))


def stat(did, stats, cols):
    ans, _, _ = datasets.read(st, {"dataset": did, "stats": stats, "columns": cols}, "d9")
    return {r["column"]: r for r in ans["results"]}


put("u1", [{"date": "2024-01-02", "a": 100.0}, {"date": "2024-01-31", "a": 110.0}, {"date": "2024-01-15", "a": 105.0}])
check(stat("u1", ["chg", "last"], ["a"])["a"] == {"column": "a", "chg": 10.0, "last": 110.0, "n": 3}, "unsorted dates: sorted at ingest, chg +10")
put("u2", [{"period": "2020-01", "v": 100.0}, {"period": "2021-01", "v": 110.0}, {"period": "2022-01", "v": 121.0}])
cg = stat("u2", ["cagr"], ["v"])["v"]["cagr"]
# 731 days / 365.25 = 2.0014 years; 1.21 ** (1 / 2.0014) - 1 = 9.99%
check(cg is not None and abs(cg - 9.99) < 0.01, f"YYYY-MM keys: cagr 9.99% ({cg})")
put("u3", [{"date": "2024-01-0%d" % (i + 1), "a": a, "b": b} for i, (a, b) in enumerate([(10.0, 100.0), (0.0, 110.0), (20.0, 55.0), (30.0, 110.0)])])
cb = stat("u3", ["corr(b)", "beta(b)", "ann_vol", "max_dd"], ["a"])["a"]
# same-period returns only: (-1.0, +0.1) and (+0.5, +1.0) -> corr +1; beta = 0.675 / 0.405 = 1.6667; a touches 0 -> no vol/drawdown
check(abs(cb["corr_b"] - 1.0) < 1e-9 and abs(cb["beta_b"] - 1.6667) < 1e-4 and cb["ann_vol"] is None and cb["max_dd"] is None,
      f"corr/beta pair returns of the same dates ({cb})")
cal = [(dt.date(2026, 1, 1) + dt.timedelta(days=i)).isoformat() for i in range(30)]
bus = [d for d in cal if dt.date.fromisoformat(d).weekday() < 5]
check(datasets._periods_per_year(cal) == 365 and datasets._periods_per_year(bus) == 252, "calendar-daily 365, trading-daily 252")
put("u5", [{"date": "2024-01-0%d" % (i + 1), "A Close": a, "FRED:X close": b} for i, (a, b) in enumerate([(10.0, 1.0), (11.0, 1.1), (13.2, 1.32)])])
uc = stat("u5", ["CORR(FRED:X close)"], ["A Close"])["A Close"]
check(abs(uc["corr_FRED_X_close"] - 1.0) < 1e-9 if "corr_FRED_X_close" in uc else False, f"a mixed-case column inside corr() keeps its case ({uc})")
put("u4", [{"date": "2024-01-01", "y": -10.0}, {"date": "2024-01-02", "y": -5.0}])
ng = stat("u4", ["pct_chg", "max_dd", "chg"], ["y"])["y"]
check(ng["pct_chg"] is None and ng["max_dd"] is None and ng["chg"] == 5.0, f"negative levels: no % change or drawdown, chg +5 ({ng})")

# ---- cross-turn handles: ids unique within a workspace conversation, the last 3 turns readable, older ones restorable
wsx = workspaces.create("Cross-turn")
seen_ids, first_tid = [], None
for n in range(5):
    tn = service.new_turn(wsx["id"], None)
    try:
        if n == 0:
            r0 = service.tool_call(tn.token, "query_view", {"view": "prices"})
            first_tid = r0["tool_call_id"]
            seen_ids.append(first_tid)
        else:
            r1 = service.tool_call(tn.token, "calc", {"expression": "1 + 1"})
            seen_ids.append(r1["tool_call_id"])
        if n in (1, 2):
            rd = service.tool_call(tn.token, "data_read", {"dataset": first_tid, "stats": ["last"], "columns": ["close"]})
            check(not rd["is_error"] and rd["result"]["results"][0]["last"] == 99.0,
                  f"turn {n + 1} reads {first_tid} of turn 1 ({rd['result']})")
            seen_ids.append(rd["tool_call_id"])
        if n == 3:
            rd = service.tool_call(tn.token, "data_read", {"dataset": first_tid})
            msg = rd["result"]["error"]["message"]
            check(rd["is_error"] and msg.startswith("expired: re-run query_view(") and '"view":"prices"' in msg,
                  f"turn 4: {first_tid} expired, the call is restorable ({msg})")
            seen_ids.append(rd["tool_call_id"])
    finally:
        service.end_turn(tn)
check(len(seen_ids) == len(set(seen_ids)) and first_tid == "t1" and seen_ids[1] == "t2",
      f"tool_call ids never repeat across turns of one workspace ({seen_ids})")
service.end_turn(tn)                                     # idempotent: the conversation does not advance twice
tn = service.new_turn(wsx["id"], None)
try:
    r2 = service.tool_call(tn.token, "calc", {"expression": "2"})
    check(int(r2["tool_call_id"][1:]) == int(seen_ids[-1][1:]) + 1, f"next turn continues the sequence ({r2['tool_call_id']})")
finally:
    service.end_turn(tn)
other = workspaces.create("Other")
tn = service.new_turn(other["id"], None)
try:
    r3 = service.tool_call(tn.token, "data_read", {"dataset": first_tid})
    check(r3["tool_call_id"] == "t1" and r3["is_error"] and "not a dataset here" in r3["result"]["error"]["message"],
          "another workspace neither sees nor shares the handles")
finally:
    service.end_turn(tn)
lru = datasets.DatasetStore(max_bytes=1)
lru.put(datasets.build("t1", PRICES, {"view": "prices"}, {"tool": "query_view", "args": {"view": "prices"}}))
lru.put(datasets.build("t2", PRICES, {"view": "prices"}, {"tool": "query_view", "args": {"view": "comps"}}))
check(lru.get("t1") is None and lru.missing("t1") == 'expired: re-run query_view({"view":"prices"}).',
      f"an LRU-dropped handle names its call ({lru.missing('t1')})")

# ---- a row longer than a page: given alone with its long value cut and named, and paging moves on
LONG = 20_000
turns = [{"turn": i, "speaker": f"S{i}", "speech": "short " + str(i)} for i in range(6)]
turns[2]["speech"] = "\"q\"\n" * (LONG // 4)            # quotes and line breaks: twice as long once serialized
turns[5]["speech"] = "z" * LONG


def fit(rows, offset=0, limit=200, base=None):
    page = datasets._fit_rows(base or {"dataset": "t1"}, rows, offset, limit, len(rows))
    check(len(datasets._dumps(page)) <= datasets.ROWS_FENCE, f"page at {offset} fits the fence")
    return page


p = fit([{"speech": "x" * LONG}])
check(p["returned"] == len(p["results"]) == 1 and p["truncated"] is True and p["has_more"] is False and "next_offset" not in p
      and p["trimmed"] == ["speech"], "a single 20,000-character row: one row, truncated, its cut column named, no next page")
check(len(p["results"][0]["speech"]) > 15_000 and p["results"][0]["speech"].endswith("x..."), "the text fills the page and ends in ...")
p = fit([{"speech": "x" * LONG}, {"speech": "tail"}])
check(p["returned"] == 1 and p["truncated"] and p["has_more"] and p["next_offset"] == 1 and p["range"] == [0, 1], "a long first row advances next_offset")
seen, off, hops = [], 0, 0
while off is not None and hops < 20:
    p = fit(turns, off)
    seen += [r["turn"] for r in p["results"]]
    off, hops = p.get("next_offset"), hops + 1
check(seen == [0, 1, 2, 3, 4, 5] and hops == 4, f"every row once, in order, through two long rows ({seen}, {hops} pages)")
check(turns[5]["speech"] == "z" * LONG, "the stored row keeps its whole text")
p = fit([{"id": 7, "a": "x" * LONG, "b": "y" * 12_000, "n": 1.5}, {}])
check(list(p["results"][0]) == ["id", "a", "b", "n"] and p["results"][0]["n"] == 1.5 and "columns_omitted" not in p
      and p["trimmed"] == ["a", "b"], "several long columns are cut, none dropped, numbers untouched")
p = fit([{"id": 7, "items": [{"k": "v" * 50}] * 400}, {}])
check(p["returned"] == 1 and p["next_offset"] == 1 and p["trimmed"] == ["items"] and isinstance(p["results"][0]["items"], str),
      "a long nested value is cut as text")
p = fit([{f"c{i}": 1.25 for i in range(3000)}, {}])
check(p["returned"] == 1 and p["next_offset"] == 1 and p["columns_omitted"] == 3000 - len(p["results"][0]) > 0, "too many columns: the first ones, the rest counted")
wide = dict({f"c{i}": "t" * 70 for i in range(300)}, date="2026-11-30")
p = fit([wide, {}], base={"dataset": "t1", "key": "date"})
check(p["results"][0]["date"] == "2026-11-30" and p["columns_omitted"] > 0, "the key column is kept when columns are left out")
for text in ("revenue was $987,654,321.55 and ", "sales rose 1.25 million units, "):
    body = text * 800
    for pad in range(len(text)):
        cell = datasets._cut("x" * pad + " " + body, 15_000)
        nums = set(verify.data_numbers([{"t": cell}]))
        check(nums <= {987654321.55, 1.25, 1250000.0}, f"a cut never leaves part of a number behind ({sorted(nums)[:4]})")
check(set(verify.data_numbers([{"t": datasets._cut("[" + "12345678.5," * 3000, 15_000)}])) <= {12345678.5}, "nor in a list without spaces")
_, paged, err, body = run(fit_ctx := tools.TurnContext("t-long", None, None), "calc", expression="1")
fit_ctx.store.put(datasets.build("t99", turns, {"view": "v"}, {"tool": "query_view", "args": {}}))
got, off = [], 0
while off is not None and len(got) < 20:
    _, paged, err, body = run(fit_ctx, "data_read", dataset="t99", offset=off, order="asc")
    check(not err and len(body) <= tools.FENCE_MAX and paged["results"] and "shown_rows" not in paged, f"the fenced page at {off} keeps its rows")
    got += [r["turn"] for r in paged["results"]]
    off = paged.get("next_offset")
check(got == [0, 1, 2, 3, 4, 5], f"through the tool: every row once ({got})")
plain = [{"x": i, "t": "w" * 100} for i in range(300)]
p = fit(plain)
check(p["returned"] > 50 and p["results"] == plain[:p["returned"]] and p["next_offset"] == p["returned"] and "trimmed" not in p, "normal pages are unchanged")
check(datasets._fit_rows({"note": "n" * LONG}, [], 0, 40, 0)["returned"] == 0, "no rows: an empty page")
one = datasets.build("t1", [{"speech": "x" * LONG}], {"view": "v"}, {"tool": "query_view", "args": {}})
ans = datasets.answer(one, {"view": "v", "results": one.rows, "total_rows": 1}, one.rows, {"detail": "rows"})
check(ans["returned"] == ans["total"] == 1 and ans["truncated"] is True, "detail=rows marks a cut single row truncated")
store = datasets.DatasetStore()
store.put(datasets.build("t1", turns, {"view": "v"}, {"tool": "query_view", "args": {}}))
ans, _, kept = datasets.read(store, {"dataset": "t1", "offset": 2, "order": "asc"}, "t2")
check(ans["results"][0]["turn"] == 2 and ans["next_offset"] == 3 and ans["trimmed"] == ["speech"] and len(kept.rows[2]["speech"]) == LONG,
      f"data_read moves past a long row and the dataset keeps its text ({ans.get('trimmed')})")
done("test_ai_datasets")
