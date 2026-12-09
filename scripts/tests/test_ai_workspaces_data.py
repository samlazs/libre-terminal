"""Series calc and store-bound workspace items (terminal/ai/datasets.py calc_vector, terminal/ai/workspaces.py): two daily
yield datasets -> an aligned spread in bp -> a chart bound by dataset id, all within a small context; long charts bind
every point and persist a downsampled snapshot; the HTTP loop clears old fences above the hard cap. Offline: the views
are hand-built fixtures behind mcp_server.query (no server, no network).

Hand-computed values:
  BTP yield on business day i = 4.00 + 0.001 i, Bund = 2.50 + 0.0005 i (both in percent), 756 business days to 2026-12-08;
  Bund has 4 extra older days, BTP misses 2 Bund days -> 754 common days; spread (BTP - Bund) * 100 in bp:
  150 + 0.05 i bp on BTP day i (newest i = 755: 187.75 bp).
"""

import datetime as dt
import json

from _common import check, done

import mcp_server as M  # noqa: E402
from ai import datasets, service, tools, workspaces  # noqa: E402
from composite.core import contract  # noqa: E402

SRC = [{"name": "MTS", "detail": "test fixture"}, {"name": "Bundesbank", "detail": "test fixture"}]


def bdays(n, end=dt.date(2026, 12, 8)):
    out, d = [], end
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d -= dt.timedelta(days=1)
    return out[::-1]


BTP_DAYS = bdays(756)
BUND_DAYS = bdays(760)
MISSING = {BUND_DAYS[100], BUND_DAYS[300]}                 # Bund days BTP did not print
BTP_DAYS_HELD = [d for d in BTP_DAYS if d not in MISSING]
BTP = [{"date": d, "yield": round(4.0 + 0.001 * BTP_DAYS.index(d), 6)} for d in BTP_DAYS_HELD]
BUND = [{"date": d, "yield": round(2.5 + 0.0005 * (i - 4), 6)} for i, d in enumerate(BUND_DAYS)]
contract.COLUMNS["fixture_btp"] = {"date": ("date", None), "yield": ("pct", "annual yield, percent")}
contract.COLUMNS["fixture_bund"] = {"date": ("date", None), "yield": ("pct", "annual yield, percent")}
N_LONG = 1260
LONG_DAYS = bdays(N_LONG)
VIEWS = {
    "fixture_btp": lambda p: {"results": [dict(r) for r in BTP][::-1], "as_of": BTP_DAYS[-1], "sources": SRC[:1]},
    "fixture_bund": lambda p: {"results": [dict(r) for r in BUND][::-1], "as_of": BUND_DAYS[-1], "sources": SRC[1:]},
    "fixture_long": lambda p: {"results": [{"date": d, "close": 3000.0 + i} for i, d in enumerate(LONG_DAYS)],
                               "as_of": LONG_DAYS[-1], "currency": "USD", "sources": SRC[:1]},
}


def fake_query(view, params=None, *, port=None, timeout=None):
    return VIEWS[view](params or {})


M.query = fake_query


def fenced(name, args, ctx):
    tid, ans, err = tools.execute(name, args, ctx)
    return tid, ans, err, tools.fence(name, tid, ans)


# ---- the BTP-Bund case: 2 summaries + 1 calc summary (+ 1 chart call in the workspace part)
ws = workspaces.create("BTP-Bund")
ctx = tools.TurnContext("turn-btp", ws["id"])
t1, a1, e1, f1 = fenced("query_view", {"view": "fixture_btp"}, ctx)
t2, a2, e2, f2 = fenced("query_view", {"view": "fixture_bund"}, ctx)
check(not e1 and not e2 and a1["detail"] == a2["detail"] == "summary" and a1["row_count"] == 754 and a2["row_count"] == 760,
      "two daily yield datasets answered as summaries")
calc_args = {"expression": "(a - b) * 100", "label": "BTP-Bund bp", "vars": {"a": f"{t1}.yield", "b": f"{t2}.yield"},
             "align": "inner"}
t3, a3, e3, f3 = fenced("calc", calc_args, ctx)
check(not e3 and a3.get("detail") == "summary" and a3["dataset"] == "d1" and a3["row_count"] == 754,
      f"a series calc answers a derived dataset digest ({str(a3)[:300]})")
spread = {r["date"]: r["BTP-Bund bp"] for r in ctx.store.get("d1").rows}
newest, oldest = BTP_DAYS[-1], BTP_DAYS[0]
check(spread[newest] == 187.75 and spread[oldest] == 150.0 and len(spread) == 754 and not (MISSING & set(spread)),
      f"aligned inner: 754 common days, newest 187.75 bp, oldest 150 bp ({spread[newest]}, {spread[oldest]})")
col = next(c for c in a3["columns"] if c["name"] == "BTP-Bund bp")
check(col["unit"] == "bp", f"(pct - pct) * 100 is declared bp ({col})")
check(a3["stats"]["BTP-Bund bp"]["last"] == 187.75 and a3["stats"]["BTP-Bund bp"]["min"][0] == 150.0,
      "the digest states last and min of the spread")
rec = ctx.cache[t3]["payload"]
check(rec["dataset"] == "d1" and len(rec["results"]) == 754, "the calc call records every derived row under its tool_call_id")
recipe = ctx.store.get("d1").origin["recipe"]
check(recipe["align"] == "inner" and recipe["inputs"]["a"]["view"] == "fixture_btp" and recipe["inputs"]["b"]["column"] == "yield"
      and recipe["items"] == [{"label": "BTP-Bund bp", "expression": "(a - b) * 100"}], f"the recipe names its inputs ({recipe})")
t4, a4, e4, f4 = fenced("workspace_add_chart", {"tool_call_id": "d1", "x_field": "date", "y_fields": ["BTP-Bund bp"],
                                                 "y_format": "bp", "title": "BTP-Bund 10Y spread"}, ctx)
chart = next(i for i in workspaces.get(ws["id"])["items"] if i["id"] == a4.get("item_id"))
btp_bund_chars = len(f1) + len(f2) + len(f3) + len(f4)
check(not e4 and chart["points"] == 754 and len(chart["rows"]) == 754 and "downsampled" not in chart
      and chart["rows"][-1] == {"date": newest, "BTP-Bund bp": 187.75}, f"the chart binds all 754 aligned points ({a4})")
check(chart["dataset"] == "d1" and chart["recipe"]["inputs"]["a"]["view"] == "fixture_btp" and chart["recipe"]["x"] == "date"
      and chart["recipe"]["y"] == ["BTP-Bund bp"] and chart["snapshot_as_of"] == BTP_DAYS[-1] and "binding" not in chart,
      "a derived dataset persists as its recipe plus a snapshot with its as_of")
check(btp_bund_chars < 12_000, f"BTP-Bund: 2 summaries + 1 calc + 1 chart call = {btp_bund_chars} fenced chars (< 12,000)")
print(f"  measured: BTP-Bund case {btp_bund_chars} fenced chars ({len(f1)} + {len(f2)} + {len(f3)} + {len(f4)})")

# ---- alignment variants, resample, units, errors
_, af, ef, _ = fenced("calc", dict(calc_args, align="ffill", label="ffill"), ctx)
check(not ef and af["row_count"] == 760, f"ffill: the union of days ({af.get('row_count')})")
ff = {r["date"]: r["ffill"] for r in ctx.store.get(af["dataset"]).rows}
check(ff[BUND_DAYS[0]] is None and round(ff[BUND_DAYS[100]], 6) == round((4.0 + 0.001 * 95 - (2.5 + 0.0005 * 96)) * 100, 6),
      "ffill carries the last BTP print over its missing day")
_, aa, ea, _ = fenced("calc", dict(calc_args, align="asof", label="asof"), ctx)
check(not ea and aa["row_count"] == 754, "asof: the first series' days")
_, am, em, _ = fenced("calc", dict(calc_args, resample="M:last", label="monthly"), ctx)
mrows = ctx.store.get(am["dataset"]).rows
check(not em and mrows[-1]["date"] == newest and mrows[-1]["monthly"] == 187.75 and len(mrows) in (36, 37),
      f"resample M:last keeps the month's last aligned day ({len(mrows)} months)")
_, ab, eb, _ = fenced("calc", {"items": [{"label": "chg", "expression": "pct_change(a)"}, {"label": "ratio", "expression": "a / b"},
                                         {"label": "z", "expression": "zscore(a, 20)"}, {"label": "lg", "expression": "log(a)"},
                                         {"label": "ma", "expression": "rolling(a, mean, 5)"}],
                               "vars": {"a": f"{t1}.yield", "b": f"{t2}.yield"}}, ctx)
units = {c["name"]: c["unit"] for c in ctx.store.get(ab["dataset"]).columns}
check(not eb and units == {"date": "date", "chg": "pct", "ratio": "ratio", "z": "ratio", "lg": None, "ma": "pct"},
      f"units declared when computable, else null ({units})")
check(any("lg: unit null" in n for n in ctx.store.get(ab["dataset"]).meta["notes"]), "a null unit carries a note")
_, ae, ee, _ = fenced("calc", {"expression": "a * 2", "vars": {"a": f"{t1}.nope"}}, ctx)
check(ee and "numeric columns of" in ae["error"]["message"] and "yield" in ae["error"]["message"], "an unknown column names the valid ones")
_, ae, ee, _ = fenced("calc", {"expression": "a + 1", "vars": {"a": "t99.close"}}, ctx)
check(ee and "not a dataset here" in ae["error"]["message"], "an unknown dataset is a teaching error")
_, ae, ee, _ = fenced("calc", {"expression": "cagr(a, 2, 3)", "vars": {"a": f"{t1}.yield"}}, ctx)
check(ee and "not a series" in ae["error"]["message"], "a scalar function refuses a series")
_, sc, es, _ = fenced("calc", {"expression": "bond_price(0.06, 0.05, 2)"}, ctx)
check(not es and round(sc["result"], 3) == 101.881, "scalar calc unchanged")
_, gk, eg, _ = fenced("calc", {"expression": "bs_greeks(100, 100, 1, 0.05, 0.2)"}, ctx)
check(not eg and round(gk["result"]["delta"], 4) == 0.6368 and "vega per vol point" in gk["note"], "bs_greeks answers named values")
small = datasets.calc_vector(ctx.store, {"expression": "a * 1", "vars": {"a": "d1.BTP-Bund bp"}}, "d99")[0]
check("results" not in small and small["detail"] == "summary", "a long derived dataset is a summary")
sctx = tools.TurnContext("turn-small", "ws-none")
VIEWS["fixture_small"] = lambda p: {"results": [{"date": d, "yield": 1.0 + i} for i, d in enumerate(BTP_DAYS[:5])],
                                    "as_of": BTP_DAYS[4], "sources": SRC[:1]}
contract.COLUMNS["fixture_small"] = {"yield": ("pct", None)}
ts, _, _, _ = fenced("query_view", {"view": "fixture_small"}, sctx)
_, inl, ei, _ = fenced("calc", {"expression": "diff(a) * 100", "label": "chg bp", "vars": {"a": f"{ts}.yield"}}, sctx)
check(not ei and [r["chg bp"] for r in inl["results"]] == [None, 100.0, 100.0, 100.0, 100.0] and inl["columns"][1]["unit"] == "bp",
      f"a short derived dataset is inline ({inl.get('results')})")
check(ts in [d for d in sctx.store.ids()] and datasets.has_refs({"items": [{"expression": "a", "vars": {"a": "t1.x"}}]}),
      "item-level column vars make a series calc")
sa = M.run_tool_local("query_view", {"view": "fixture_small", "detail": "summary"}, ai_mode=False)
st = M.run_tool_local("calc", {"expression": "a * 100", "label": "bp", "vars": {"a": f"{sa['dataset']}.yield"}}, ai_mode=False)
check(st["dataset"].startswith("s") and [r["bp"] for r in st["results"]] == [100.0, 200.0, 300.0, 400.0, 500.0],
      "standalone MCP: a series calc on the process store")

# ---- store-bound items: every point bound, raw views as live bindings, downsampled snapshots, 2 MB per workspace
tl, al, el_, _ = fenced("query_view", {"view": "fixture_long", "detail": "summary"}, ctx)
_, ag, eg, _ = fenced("workspace_add_chart", {"tool_call_id": tl, "x_field": "date", "y_fields": ["close"]}, ctx)
gl = next(i for i in workspaces.get(ws["id"])["items"] if i["id"] == ag.get("item_id"))
check(not eg and gl["points"] == N_LONG and len(gl["rows"]) == N_LONG and "downsampled" not in gl
      and gl["binding"] == {"view": "fixture_long", "tool": "query_view", "params": {"view": "fixture_long"}, "x": "date",
                            "y": ["close"]}, f"a 1,260-row chart binds 1,260 points and a live binding ({str(ag)[:200]})")
HUGE = [{"date": f"{2000 + i // 365:04d}-{1 + i % 365 // 31 % 12:02d}-{1 + i % 28:02d}", "v": float(i % 50)} for i in range(4000)]
HUGE[2000]["v"] = 999.0
VIEWS["fixture_huge"] = lambda p: {"results": [{"i": i, "v": r["v"]} for i, r in enumerate(HUGE)], "as_of": "2026-12-08",
                                   "sources": SRC[:1]}
th, _, _, _ = fenced("query_view", {"view": "fixture_huge"}, ctx)
_, ah, eh, _ = fenced("workspace_add_chart", {"tool_call_id": th, "x_field": "i", "y_fields": ["v"]}, ctx)
gh = next(i for i in workspaces.get(ws["id"])["items"] if i["id"] == ah.get("item_id"))
vals = [r["v"] for r in gh["rows"]]
check(not eh and gh["points"] == 4000 and len(gh["rows"]) <= workspaces.MAX_SNAPSHOT_POINTS == 1500 and gh["downsampled"]
      and gh["rows"][0]["i"] == 0 and gh["rows"][-1]["i"] == 3999 and 999.0 in vals,
      f"4,000 points bound, the persisted snapshot LTTB-downsampled to {len(gh['rows'])} keeping ends and the spike")
check(workspaces.lttb([1.0, 5.0, 1.0, 1.0, 1.0, 1.0, -4.0, 1.0], 4) == [0, 1, 6, 7], "LTTB keeps the extremes of each bucket")
_, ak, ek, _ = fenced("workspace_add_kpi_strip", {"tiles": [
    {"label": "Spread", "tool_call_id": "d1", "field": "BTP-Bund bp", "row_index": -1, "format": "bp"}]}, ctx)
kp = next(i for i in workspaces.get(ws["id"])["items"] if i["id"] == ak.get("item_id"))
check(not ek and kp["tiles"][0]["value"] == 187.75, f"a KPI tile binds a derived dataset cell ({ak})")
_, at, et, _ = fenced("workspace_add_table", {"tool_call_id": "d1", "columns": ["date", "BTP-Bund bp"]}, ctx)
tb = next(i for i in workspaces.get(ws["id"])["items"] if i["id"] == at.get("item_id"))
check(not et and len(tb["rows"]) == workspaces.MAX_TABLE_ROWS and tb["rows_total"] == 754 and tb["dataset"] == "d1",
      "a table binds a derived dataset (first 200 rows shown, 754 bound)")
_, ax, ex, _ = fenced("workspace_add_chart", {"tool_call_id": t1, "x_field": "date", "y_fields": ["yield"], "extra_series": [
    {"tool_call_id": th, "x_field": "i", "y_field": "v"}]}, ctx)
gx = next(i for i in workspaces.get(ws["id"])["items"] if i["id"] == ax.get("item_id"))
check(not ex and gx["points"] == 754 and gx["extra_series"][0]["points_total"] == 4000
      and len(gx["extra_series"][0]["points"]) <= 1500 and gx["extra_series"][0]["binding"]["view"] == "fixture_huge",
      "an extra series binds every stored point (snapshot downsampled)")
old_cap = workspaces.MAX_SNAPSHOT_BYTES
try:
    workspaces.MAX_SNAPSHOT_BYTES = workspaces._snapshot_bytes(workspaces.get(ws["id"])) + 20_000
    _, ac, ec, _ = fenced("workspace_add_chart", {"tool_call_id": th, "x_field": "i", "y_fields": ["v"]}, ctx)
    gc = next(i for i in workspaces.get(ws["id"])["items"] if i["id"] == ac.get("item_id"))
    check(not ec and gc["downsampled"] and len(json.dumps(gc["rows"], separators=(",", ":"))) <= 20_000 and gc["points"] == 4000,
          f"the workspace snapshot cap halves a new snapshot until it fits ({len(gc.get('rows') or [])} rows)")
    workspaces.MAX_SNAPSHOT_BYTES = workspaces._snapshot_bytes(workspaces.get(ws["id"])) + 20_000
    _, ascat, escat, _ = fenced("workspace_add_chart", {"tool_call_id": th, "x_field": "i", "y_fields": ["v"], "chart_type": "scatter"}, ctx)
    gscat = next(i for i in workspaces.get(ws["id"])["items"] if i["id"] == ascat.get("item_id"))
    check(not escat and gscat["downsampled"] and gscat["points"] == 4000 and len(gscat["rows"]) < workspaces.MAX_SNAPSHOT_POINTS
          and len(json.dumps(gscat["rows"], separators=(",", ":"))) <= 20_000,
          f"scatter chart also shrinks under MAX_SNAPSHOT_BYTES ({len(gscat.get('rows') or [])} rows)")
    workspaces.MAX_SNAPSHOT_BYTES = workspaces._snapshot_bytes(workspaces.get(ws["id"])) + 100
    _, ac2, ec2, _ = fenced("workspace_add_chart", {"tool_call_id": th, "x_field": "i", "y_fields": ["v"]}, ctx)
    check(ec2 and ac2["error"]["kind"] == "limit" and "MB of chart snapshots" in ac2["error"]["message"], "a full workspace refuses")
finally:
    workspaces.MAX_SNAPSHOT_BYTES = old_cap
_, bad, eb2, _ = fenced("workspace_add_table", {"calc_call_ids": [t3]}, ctx)
check(eb2 and "series calc" in bad["error"]["message"], "a series calc is bound by tool_call_id, not as calc_call_ids")
_, gk2, _, _ = fenced("calc", {"expression": "bs_greeks(100, 100, 1, 0.05, 0.2)", "label": "atm"}, ctx)
_, ak2, ek2, _ = fenced("workspace_add_kpi_strip", {"tiles": [{"label": "Delta", "calc_call_id": gk2["tool_call_id"],
                                                               "calc_label": "atm.delta"}]}, ctx)
check(not ek2, f"a KPI tile binds one of bs_greeks' named results ({ak2})")

# ---- a chart in a later turn binds an earlier turn's dataset by id
wsy = workspaces.create("Two turns")
ta = service.new_turn(wsy["id"], None)
try:
    first = service.tool_call(ta.token, "query_view", {"view": "fixture_long"})["tool_call_id"]
finally:
    service.end_turn(ta)
tb2 = service.new_turn(wsy["id"], None)
try:
    rc = service.tool_call(tb2.token, "workspace_add_chart", {"tool_call_id": first, "x_field": "date", "y_fields": ["close"]})
    g2 = next(i for i in workspaces.get(wsy["id"])["items"] if i["kind"] == "chart")
    check(not rc["is_error"] and g2["points"] == N_LONG and g2["tool_call_id"] == first, "a chart binds a dataset of the previous turn")
finally:
    service.end_turn(tb2)

# ---- a cleared fence is a restorable stub: its dataset still reads from the turn's store
from ai import http_client  # noqa: E402

stub = json.loads(http_client._clear_fenced(f1).split("\n", 1)[1].rsplit("\n<<<END_UNTRUSTED_DATA", 1)[0])
check(stub == {"dataset": t1, "label": a1["label"], "cleared": True, "more": f"data_read {t1}"}, f"stub of a summary ({stub})")
_, rd, erd, _ = fenced("data_read", {"dataset": stub["dataset"], "stats": ["last"], "columns": ["yield"]}, ctx)
check(not erd and rd["results"][0]["last"] == 4.755, f"the stub's dataset still reads ({rd.get('results')})")
check(http_client._clear_fenced(http_client._clear_fenced(f1)) == http_client._clear_fenced(f1), "clearing is idempotent")

# ---- definitions: the three workspace binding tools within 5,000 characters, all tools within the 21,500 budget
specs = {t["name"]: t for t in tools.tool_specs(True)}
ws_defs = sum(len(json.dumps(specs[n], separators=(",", ":")))
              for n in ("workspace_add_chart", "workspace_add_table", "workspace_add_kpi_strip"))
all_defs = len(json.dumps(list(specs.values()), separators=(",", ":")))
check(ws_defs <= 5_000 and all_defs <= 21_500, f"workspace definitions <= 5,000 ({ws_defs}), all <= 21,500 ({all_defs})")
print(f"  measured: workspace defs {ws_defs}, all defs {all_defs}")

# ffill / asof never fill past a series' own last date (review)
_st = datasets.DatasetStore()
_st.put(datasets.build("a1", [{"date": "2024-01-01", "v": 10.0}, {"date": "2024-01-02", "v": 20.0}, {"date": "2024-01-05", "v": 50.0}],
                       {"sources": []}, {"tool": "t", "args": {}}))
_st.put(datasets.build("b1", [{"date": "2024-01-01", "v": 1.0}, {"date": "2024-01-02", "v": 2.0}, {"date": "2024-01-03", "v": 3.0}],
                       {"sources": []}, {"tool": "t", "args": {}}))
_k, _keys, _cols, _ = datasets._aligned(_st, {"a": ("a1", "v"), "b": ("b1", "v")}, "ffill")
check(_keys == ["2024-01-01", "2024-01-02", "2024-01-03", "2024-01-05"] and _cols["a"] == [10.0, 20.0, 20.0, 50.0]
      and _cols["b"] == [1.0, 2.0, 3.0, None], f"ffill stops at b's last date 01-03 ({_cols})")
_k, _keys, _cols, _ = datasets._aligned(_st, {"a": ("a1", "v"), "b": ("b1", "v")}, "asof")
check(_cols["b"] == [1.0, 2.0, None], f"asof: b at 01-05 is past its end -> None ({_cols})")

done("test_ai_workspaces_data")
