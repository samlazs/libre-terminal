"""Offline customs duties checks (Monthly Treasury Statement, table 4): figures typed from the statements of 2024 to 2026, fiscal
years, refunds above receipts, faults and wiring. Expected numbers are worked out by hand."""

from unittest.mock import patch

from _common import check, check_as_of, done, make_tmp_dir, refused
from _fixtures import fault, no_retry_delays, serve

import composite as c
import xwidgets
from composite.core import contract as K
from composite.macro import customs
from dashboards import layouts

ROUTE = r"^https://api\.fiscaldata\.treasury\.gov/services/api/fiscal_service/v1/accounting/mts/mts_table_4\?filter=classification_desc%3Aeq%3ACustoms\+Duties&sort=record_date&page%5Bsize%5D=1000$"
# month end -> month, fiscal year to date and the year before, each (gross, refunds, net) in dollars as published
DATA = {
    "2025-10-31": (("33090387637.97", "1736886556.86", "31353501081.11"), ("33090387637.97", "1736886556.86", "31353501081.11"), ("7948035493.24", "650778516.99", "7297256976.25")),
    "2025-11-30": (("31733113017.38", "977160996.97", "30755952020.41"), ("64823500655.35", "2714047553.83", "62109453101.52"), ("15321668913.37", "1312542899.16", "14009126014.21")),
    "2026-05-31": (("21929881344.27", "21972185910.50", "-42304566.23"), ("220693499443.17", "32118703992.17", "188574795451.00"), ("86137784187.90", "4751658650.03", "81386125537.87")),
    "2026-06-30": (("23627651033.05", "49183319473.88", "-25555668440.83"), ("244321150476.22", "81302023466.05", "163019127010.17"), ("113292360775.08", "5274571005.44", "108017789769.64")),
    "2026-07-31": (("24834855900.89", "33381297807.86", "-8546441906.97"), ("269156006377.11", "114683321273.91", "154472685103.20"), ("141732686796.90", "6044842995.86", "135687843801.04")),
    "2026-08-31": (("23376796898.15", "10541269607.73", "12835527290.42"), ("292532803275.26", "125224590881.64", "167308212393.62"), ("171864661266.18", "6673874715.60", "165190786550.58")),
    "2026-09-30": (("25271564478.23", "19361162228.45", "5910402249.78"), ("317804367753.49", "144585753110.09", "173218614643.40"), ("202357474701.61", "7491734828.79", "194865739872.82")),
    "2026-10-31": (("25951273084.45", "6734044624.27", "19217228460.18"), ("25951273084.45", "6734044624.27", "19217228460.18"), ("33090387637.97", "1736886556.86", "31353501081.11")),
    "2026-11-30": (("25574858737.12", "5671634464.78", "19903224272.34"), ("51526131821.57", "12405679089.05", "39120452732.52"), ("64823500656.00", "2714047553.83", "62109453102.17")),
}
PARTS = ("gross_rcpt", "refund", "net_rcpt")


def statement(data=DATA, count=None, **over):
    """The API's answer: every amount as text, a missing one as the word null."""
    rows = [{"record_date": day, "classification_desc": "Customs Duties", "data_type_cd": "D",
             **{f"{span}_{part}_amt": v for span, vals in zip(("current_month", "current_fytd", "prior_fytd"), amounts) for part, v in zip(PARTS, vals)}, **over}
            for day, amounts in data.items()]
    return {"data": rows, "meta": {"count": len(rows), "total-count": len(rows) if count is None else count}}


def ask(params=None, body=None):
    """The answer on an empty cache: (answer, requests, files kept on disk)."""
    c.reset_runtime_caches()
    c.reset_outbound()
    with patch.object(c, "CACHE_DIR", make_tmp_dir()), serve({ROUTE: statement() if body is None else body}) as rec, no_retry_delays():
        return c.dispatch("customs_duties", params or {}), rec.calls, len(list(c.CACHE_DIR.glob("*.json")))


def fails(body, what):
    try:
        ask(body=body)
    except c.CompositeError as e:
        check(e.kind == "upstream", f"{what}: upstream (got {e.kind}: {e})")
        return str(e)
    check(False, what + ": must fail")


# ---- by month
out, calls, kept = ask()
check_as_of("customs_duties", out, "2026-11-30", "the latest statement's month end")
check(out["status"] == "ok" and calls == 1 and kept == 1, f"one request, kept on disk ({out['status']} {calls} {kept})")
gross, refunds, net = out["data"]
check(gross["x"] == ["2025-10-01", "2025-11-01", "2025-12-01", "2026-01-01", "2026-02-01", "2026-03-01", "2026-04-01", "2026-05-01", "2026-06-01", "2026-07-01", "2026-08-01",
                     "2026-09-01", "2026-10-01", "2026-11-01"], "every month of the period, those without a row too")
check(net["y"] == [31.354, 30.756, None, None, None, None, None, -0.042, -25.556, -8.546, 12.836, 5.91, 19.217, 19.903] and not net["connectgaps"], f"net receipts, USD bn; a missing month is a gap ({net['y']})")
check(gross["y"][-1] == 25.575 and refunds["y"][-1] == -5.672 and gross["type"] == refunds["type"] == "bar" and out["layout"]["barmode"] == "relative", "refunds are drawn below zero")
check([t["name"] for t in out["data"]] == ["Gross receipts  $25.6 bn", "Refunds  $5.7 bn", "Net receipts  $19.9 bn"], f"{[t['name'] for t in out['data']]}")
# 39.120452732 / 62.109453102 - 1 = -37.01%; 51.526131822 / 64.823500656 - 1 = -20.51%
check(out["layout"]["annotations"][0]["text"] == "Nov 2026: net $19.9 bn = gross $25.6 bn − refunds $5.7 bn<br>FY2027 to date (2 months): net $39.1 bn, a year earlier $62.1 bn (−37.0%)",
      out["layout"]["annotations"][0]["text"])
check(out["summary"] == {"month": "2026-11", "gross_bn": 25.575, "refunds_bn": 5.672, "net_bn": 19.903, "fytd_gross_bn": 51.526, "fytd_refunds_bn": 12.406, "fytd_net_bn": 39.12,
                         "prior_fytd_net_bn": 62.109, "fytd_net_yoy": -37.0, "fytd_gross_yoy": -20.5}, f"{out['summary']}")
check(out["results"][0] == out["summary"] and [r["month"] for r in out["results"]][:3] == ["2026-11", "2026-10", "2026-09"] and len(out["results"]) == 9, "the rows, newest first")
check(out["notes"] == ["Blank in whole or in part, missing or not adding up in the statement: 2025-12, 2026-01, 2026-02, 2026-03, 2026-04.",
                       "Refunds exceeded gross receipts in 2026-05, 2026-06, 2026-07: net receipts below zero."], f"{out['notes']}")
check("Neither the tariff rate in law nor the effective rate" in out["convention"] and "cash" in out["convention"], "receipts are told apart from tariff rates")
low, high = out["layout"]["yaxis"]["range"]
check(low < -49.183 and high > 33.09 + 0.25 * (33.09 + 49.183) and out["layout"]["yaxis"]["ticksuffix"] == " bn", f"the axis holds every bar ({low}, {high})")
short, _, _ = ask({"range": "1Y"})
check_as_of("customs_duties", short, "2026-11-30", "one year")
check((short["data"][2]["x"][0], len(short["data"][2]["x"]), short["results"][-1]["month"]) == ("2025-12-01", 12, "2026-05"), "one year is the last twelve months")

# ---- fiscal years
out, _, _ = ask({"view": "fytd"})
check_as_of("customs_duties", out, "2026-11-30", "fiscal years")
now, before = out["data"]
check((now["name"], before["name"]) == ("FY2027  $39.1 bn (to Nov)", "FY2026  $173.2 bn"), f"{now['name']} {before['name']}")
check(now["x"][:2] == ["Oct", "Nov"] and now["y"] == [19.217, 39.12] + [None] * 10, f"October starts the fiscal year ({now['y']})")
check(before["y"] == [31.354, 62.109, None, None, None, None, None, 188.575, 163.019, 154.473, 167.308, 173.219], f"the statement's own running total ({before['y']})")
check(out["controls"]["ranges"] == [] and out["layout"]["annotations"][0]["text"].endswith("(−37.0%)"), "no range to choose, the same headline")

# an older statement: October alone, a year earlier from the same row
early = {k: v for k, v in DATA.items() if k <= "2026-10-31"}
out, _, _ = ask({"view": "fytd"}, statement(early))
check_as_of("customs_duties", out, "2026-10-31", "the statement a month earlier")
check(out["layout"]["annotations"][0]["text"].endswith("FY2027 to date (1 month): net $19.2 bn, a year earlier $31.4 bn (−38.7%)"), out["layout"]["annotations"][0]["text"])      # 19.217 / 31.354 - 1

# ---- arithmetic
check([customs._fiscal(d) for d in ("2026-09-30", "2026-10-31", "2026-12-31", "2027-01-31")] == [(2026, 12), (2027, 1), (2027, 3), (2027, 4)], "the fiscal year turns on 1 October")
check([customs._yoy(*p) for p in ((110, 100), (-5, 100), (5, -100), (5, 0), (None, 5), (5, None))] == [10.0, None, None, None, None, None], "no percentage across zero")
check([customs._usd(v) for v in (None, -8546441906.97, 0)] == ["n/a", "−$8.5 bn", "$0.0 bn"], "amounts in words")

# ---- a month that is missing or does not add up is blank, the last one is asked again
wrong = {**DATA, "2026-08-31": (("23376796898.15", "10541269607.73", "12835527299.42"), *DATA["2026-08-31"][1:])}          # nine dollars off
out, _, kept = ask({"range": "1Y"}, statement(wrong))
check(out["data"][2]["y"][8] is None and "2026-08" in out["notes"][0] and out["status"] == "ok" and kept == 1, "net that is not gross minus refunds is left blank")
late = {**DATA, "2026-11-30": (("25574858737.12", "null", "19903224272.34"), *DATA["2026-11-30"][1:])}
out, _, kept = ask(body=statement(late))
check(out["as_of"] == "2026-10-31" and out["status"] == "partial" and "customs duties for 2026-11" in str(out["notes"]) and kept == 0, f"an unfinished last month is dropped, said and not kept ({out['notes']})")
prior = {**DATA, "2026-11-30": (*DATA["2026-11-30"][:2], ("64823500656.00", "2714047553.83", "null"))}
out, _, kept = ask(body=statement(prior))
check(out["as_of"] == "2026-11-30" and out["summary"]["net_bn"] == 19.903 and out["summary"]["fytd_net_yoy"] is None and out["status"] == "partial" and kept == 0
      and "customs duties a year before 2026-11" in str(out["notes"]), f"the month stands without its comparison, said and not kept ({out['notes']})")
for view, amounts in (("monthly", (DATA["2026-06-30"][0], ("244321150476.22", "null", "163019127010.17"), DATA["2026-06-30"][2])),
                      ("fytd", (("23627651033.05", "null", "-25555668440.83"), *DATA["2026-06-30"][1:]))):
    out, _, _ = ask({"view": view}, statement({**DATA, "2026-06-30": amounts}))
    check("2026-06" in out["notes"][0], f"{view}: a blank only the table shows is named too ({out['notes']})")
many = {f"{y}-10-31": tuple((str(y), "0", str(y)) for _ in range(3)) for y in range(2018, 2027)}
out, _, _ = ask({"view": "fytd"}, statement(many))
check([t["name"].split()[0] for t in out["data"]] == ["FY2027", "FY2026", "FY2025", "FY2024", "FY2023"], "the five latest fiscal years, newest first")
check(out["units"]["fytd_net_yoy"] == out["units"]["fytd_gross_yoy"] == "pct" and {v for k, v in out["units"].items() if not k.endswith("_yoy")} == {"usd_bn"}, f"{out['units']}")
for body, what in ((statement(count=141), "a page of the file"), (statement({}), "no rows"), ({"data": [{}], "meta": {"total-count": 1}}, "rows without a date"), ({"error": "x"}, "another answer"),
                   (statement(classification_desc="Excise Taxes"), "another tax"), (statement(data_type_cd="T"), "a total line"),
                   (statement({"2026-11-15": DATA["2026-11-30"]}), "a day inside the month"),
                   ({**statement(), "data": statement()["data"][:8] + statement()["data"][7:8]}, "the same month twice")):
    fails(body, what)
check("8 of 141" in fails(statement({k: v for k, v in DATA.items() if k != "2025-10-31"}, count=141), "short"), "a short page says how short")
for kind, want in (("http5xx", "upstream"), ("http404", "upstream"), ("timeout", "timeout"), ("html_body", "upstream")):
    c.reset_runtime_caches(); c.reset_outbound()
    with patch.object(c, "CACHE_DIR", make_tmp_dir()), fault(kind), no_retry_delays():
        try:
            c.dispatch("customs_duties", {})
            check(False, kind)
        except c.CompositeError as e:
            check(e.kind == want, f"{kind}: {want} (got {e.kind})")
refused("customs_duties", {"view": "yearly"}, "input")
refused("customs_duties", {"range": "2W"}, "input")

# ---- wiring
card = xwidgets.widgets()["x_customs_duties"]
check(card["endpoint"] == "/x/customs_duties" and card["params"][0]["value"] == "monthly" and c.static_sources("customs_duties") == [customs.SOURCE], "card, default view and source")
check(all(K.column_unit("customs_duties", f) for f in customs._table_row({"date": "2026-11-30", "month": [1, 1, 0], "fytd": [1, 1, 0], "prior": [1, 1, 0]})), "every column is declared")
tab = next(t for d in layouts.DASHBOARDS if d["id"] == "trade" for t in d["tabs"] if t["name"] == "Trade Flows & Tariffs")
check(tab["auto"][-1]["ep"] == "x:customs_duties", "last on its tab: no card before it changes place")
c.reset_runtime_caches()

done("test_customs")
