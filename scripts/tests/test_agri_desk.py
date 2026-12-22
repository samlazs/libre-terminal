"""Offline checks of the crop balances (USDA PSD) and the FAO Food Price Index: what counts as use, the world without China, months
and years apart, the files' layout, faults and wiring. Every expected figure is worked out by hand."""

import io
import zipfile
from unittest.mock import patch

from _common import check, check_as_of, done, make_tmp_dir
from _fixtures import fault, no_retry_delays, serve

import composite as c
import xwidgets
from composite.core import contract as K
from composite.macro import agri_desk as a
from dashboards import layouts

HEAD = "Commodity_Code,Commodity_Description,Country_Code,Country_Name,Market_Year,Calendar_Year,Month,Attribute_ID,Attribute_Description,Unit_ID,Unit_Description,Value"
CORN, UNIT = "0440000", "(1000 MT)"
# thousand tonnes: production, consumption, exports, ending stocks. Kenya imports 210,000 of the 220,000 exported and stands for every country without a line of its own
NEW = {"United States": (400000, 300000, 100000, 40000), "Brazil": (140000, 90000, 60000, 15000), "Argentina": (50000, 15000, 35000, 5000), "Ukraine": (30000, 6000, 24000, 3000),
       "China": (300000, 320000, 0, 160000), "Kenya": (80000, 169000, 1000, 7000)}
STOCKS = {2021: 20000, 2022: 24000, 2023: 28000, 2024: 32000, 2025: 36000}        # the U.S. before: 5, 6, 7, 8, 9 percent of 400,000


def lines(years=None, code=CORN, unit=UNIT, month="12", countries=None):
    out = []
    for year in years or [*STOCKS, 2026]:
        for country, figures in (countries or NEW).items():
            if country == "United States" and year in STOCKS:
                figures = (*figures[:3], STOCKS[year])
            for what, v in zip(("Production", "Domestic Consumption", "Exports", "Ending Stocks", "Imports", "Yield"), (*figures, 210000 if country == "Kenya" else 0, 9.9)):
                u = "(MT/HA)" if what == "Yield" else unit
                out.append(f'{code},Corn,XX,{country},{year},{"2026" if year > 2024 else year + 1},{month if year > 2024 else "05"},1,{what},1,{u},{v}')
    return out


def zipped(rows, head=HEAD):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("psd_grains_pulses.csv", "\r\n".join([head, *rows]))
    return buf.getvalue()


def ask(view, params=None, psd=None, fao=None, file="psd_grains_pulses"):
    c.reset_runtime_caches()
    c.reset_outbound()
    routes = {rf"/psdonline/downloads/{file}_csv\.zip$": psd, r"food_price_indices_data\.csv": fao}
    with patch.object(c, "CACHE_DIR", make_tmp_dir()), serve({k: v for k, v in routes.items() if v is not None}), no_retry_delays():
        return c.dispatch(view, params or {})


def refuses(kind, words, *args, **kw):
    try:
        ask(*args, **kw)
    except c.CompositeError as e:
        check(e.kind == kind and words in str(e), f"{words}: {e.kind} {e}")
        return
    check(False, f"must be refused: {words}")


# ---- the balance. World: stocks 230,000 on a consumption of 900,000 + (220,000 exported - 210,000 imported) = 910,000, as USDA publishes it. Without China: 70,000 on 590,000
other = lines(code="0410000", years=[2027])                       # another crop of the same file, a year ahead
body = zipped(lines() + other)
out = ask("crop_balances", {"crop": "corn"}, psd=body)
rows = {r["region"]: r for r in out["results"]}
check(list(rows) == ["World", "World without China", "United States", "Brazil", "Argentina", "Ukraine", "China"], "the world, without China, the exporters, China")
check(rows["World"] == {"region": "World", "marketing_year": "2026/27", "production": 1000.0, "consumption": 910.0, "exports": 220.0, "stocks": 230.0, "stocks_to_use": 25.3,
                        "last_year": 24.8, "chg": 0.4, "avg_5y": 24.0, "vs_avg": 1.3, "stocks_share": 100.0},
      f"230/910 = 25.3%, 226/910 before, 218/910 on average; differences of the unrounded ratios ({rows['World']})")
check([rows["World without China"][k] for k in ("production", "consumption", "stocks", "stocks_to_use", "stocks_share")] == [700.0, 590.0, 70.0, 11.9, 30.4], "70/590, not 70/810 with exports")
us = rows["United States"]
check([us[k] for k in ("stocks_to_use", "last_year", "chg", "avg_5y", "vs_avg", "stocks_share")] == [10.0, 9.0, 1.0, 7.0, 3.0, 17.4], "a country's exports are use: 40 / (300 + 100)")
check(rows["Brazil"]["stocks_to_use"] == 10.0 and rows["Argentina"]["stocks_to_use"] == 10.0 and rows["China"]["stocks_to_use"] == 50.0, "15/150, 5/50, 160/320")
check(set(rows["World"]) - {"region", "marketing_year"} == set(K.COLUMNS["crop_balances"]), "every number column is declared")
check("2026/27 is USDA's projection and 2025/26" in out["notes"][0] and "December 2026" in out["notes"][0], "projection and report month said")
check_as_of("crop_balances", out, "2026-12", "December report")
out = ask("crop_balances", {"crop": "corn"}, psd=zipped(lines(month="09")))
check_as_of("crop_balances", out, "2026-09", "September report")
out = ask("crop_balances", {"crop": "corn"}, psd=zipped(lines(years=[2023, 2024, 2025, 2026])))
us = {r["region"]: r for r in out["results"]}["United States"]
check(us["last_year"] == 9.0 and us["avg_5y"] is None and us["vs_avg"] is None, "three years are not an average of five")

# ---- through the years
out = ask("crop_stocks_use", {"crop": "corn", "range": "10Y"}, psd=body)
check([r["marketing_year"] for r in out["results"]] == ["2026/27", "2025/26", "2024/25", "2023/24", "2022/23", "2021/22"] and [r["us"] for r in out["results"]] == [10, 9, 8, 7, 6, 5]
      and out["results"][0]["ex_china"] == 11.9, "newest first")
check([len(ask("crop_stocks_use", {"crop": "corn", "range": r}, psd=zipped(lines(years=range(2005, 2027))))["results"]) for r in ("10Y", "20Y", "MAX")] == [10, 20, 22], "ten years are ten rows")
check([t["name"].split("  ")[0] for t in out["data"]] == list(rows) and out["data"][-1]["visible"] == "legendonly" and out["data"][2]["y"][-1] == 10.0, "China is in the legend only")
check_as_of("crop_stocks_use", out, "2026-12", "December report")
check_as_of("crop_stocks_use", ask("crop_stocks_use", {"crop": "corn"}, psd=zipped(lines(month="09"))), "2026-09", "September report")
late = [x for x in lines() if not (",Ukraine,2022," in x and "Exports" in x)]
out = ask("crop_stocks_use", {"crop": "corn", "range": "MAX"}, psd=zipped(late))
check([r["ukraine"] for r in out["results"]] == [10.0, 10.0, 10.0, 10.0, None, 10.0] and out["data"][5]["connectgaps"] is False, "a year without a figure is a gap")
one, corn = dict.fromkeys(a.FIGURES, 1.0), a.CROPS["corn"]
check(a.region({"2026": {"China": one}}, "2026", "World without China", corn) is None and a.region({"2026": {"World": one}}, "2026", "World without China", corn) is None
      and a.ratio({"2026": {"World": dict(one, consumption=0.0)}}, "2026", "World", corn) is None, "no world or no China, no difference; no use, no ratio")

# ---- soybeans: the plain sum, no world before Brazil and Argentina are in the file, zero stocks are not an estimate
SOY = {"United States": (120000, 70000, 50000, 6000), "Brazil": (180000, 60000, 100000, 32000), "Argentina": (50000, 45000, 5000, 20000), "Paraguay": (10000, 4000, 6000, 1000),
       "China": (20000, 120000, 0, 0), "Kenya": (1000, 101000, 1000, 1000)}
early = {k: v for k, v in SOY.items() if k not in ("Brazil", "Argentina")}
soy = zipped(lines([1976], "2222000", countries=early) + lines([1977], "2222000", countries=SOY) + lines([2026], "2222000", countries=dict(SOY, China=(20000, 120000, 0, 40000))) + lines([2027], "0813100"))
out = ask("crop_stocks_use", {"crop": "soybeans", "range": "MAX"}, psd=soy, file="psd_oilseeds")
got = {r["marketing_year"]: r for r in out["results"]}
check(got["2026/27"] == {"marketing_year": "2026/27", "world": 25.0, "ex_china": 21.4, "us": 5.0, "brazil": 20.0, "argentina": 40.0, "paraguay": 10.0, "china": 33.3},
      f"100/400 without the trade gap, 60/280 without China ({got['2026/27']})")
check((got["1977/78"]["world"], got["1977/78"]["ex_china"], got["1977/78"]["china"]) == (15.0, 21.4, None) and got["1976/77"]["world"] is None and got["1976/77"]["ex_china"] is None
      and got["1976/77"]["us"] == 5.0, "1976/77 is not the world, and China's zero is a blank")
check(any("October to September" in n for n in out["notes"]) and any("1977/78" in n and "1996/97" in n for n in out["notes"]), "the adjusted years and the blanks are said")
check_as_of("crop_stocks_use", out, "2026-12", "soybeans")
WHEAT = {"United States": (0, 30000, 20000, 20000), "Argentina": (0, 7000, 13000, 2000), "European Union": (0, 110000, 40000, 15000), "Russia": (0, 40000, 40000, 20000),
         "Ukraine": (0, 10000, 10000, 5000), "Canada": (0, 10000, 30000, 6000), "Australia": (0, 10000, 30000, 8000), "China": (0, 150000, 0, 120000), "Kenya": (0, 1000, 27000, 1000)}
out = ask("crop_balances", {"crop": "wheat"}, psd=zipped(lines([2026], "0410000", countries=WHEAT) + lines([2027])))
check([(r["region"], r["stocks_to_use"]) for r in out["results"]] == [("World", 53.5), ("World without China", 35.3), ("United States", 40.0), ("Argentina", 10.0), ("European Union", 10.0),
      ("Russia", 25.0), ("Ukraine", 25.0), ("Canada", 15.0), ("Australia", 20.0), ("China", 80.0)], f"197 / (368 + 210 - 210), 77/218 without China ({[r['stocks_to_use'] for r in out['results']]})")
check(any("United Kingdom" in n for n in out["notes"]) and any("exports minus world imports" in n for n in out["notes"]), "the EU's break and the world total are said")

refuses("input", "corn, soybeans or wheat", "crop_balances", {"crop": "rice"})
refuses("input", "range", "crop_stocks_use", {"crop": "corn", "range": "2W"})
for what, bad in (("another unit", zipped(lines(unit="(1000 60 KG BAGS)"))), ("no such crop", zipped(other)), ("another layout", zipped(lines(), HEAD.replace("Market_Year", "Year"))),
                  ("not a zip", b"<html>"), ("a damaged zip", body[:60] + bytes(200) + body[260:]), ("a main exporter gone", zipped([x for x in lines() if ",Brazil,2026," not in x])),
                  ("world without a column", zipped([x for x in lines() if "Ending Stocks" not in x]))):
    refuses("upstream", "usual form", "crop_balances", {"crop": "corn"}, psd=bad)

# ---- FAO: 14 months, all food from 100 to 126 by 2; oils blank in one month; July 2026 missing from the file
FAO = "\ufeffFAO Food Price Index,,,,,,\r\n2014-2016=100,,,,,,\r\nDate,Food Price Index,Meat,Dairy,Cereals,Oils,Sugar\r\n,,,,,,\r\n"
months = ["2025-10", "2025-11", "2025-12"] + [f"2026-{m:02d}" for m in range(1, 12)]
sheet = {m: [100 + 2 * i, 10, 20, 30, 40, 50] for i, m in enumerate(months)}
sheet["2026-03"][4] = ""
text = FAO + "".join(f"{m},{','.join(map(str, v))}\r\n" for m, v in sheet.items() if m != "2026-07") + ",,,,,,\r\n"
out = ask("food_price_index", {"range": "MAX"}, fao=text.encode())
top, table = out["results"][0], {r["month"]: r for r in out["results"]}
check(top == {"month": "2026-11", "food": 126.0, "cereals": 30.0, "oils": 40.0, "meat": 10.0, "dairy": 20.0, "sugar": 50.0, "food_mom": 1.6, "food_yoy": 23.5}, f"126/124 and 126/102, columns by name ({top})")
check(len(table) == 14 and table["2026-07"]["food"] is None and table["2026-08"]["food_mom"] is None and table["2026-03"]["oils"] is None and table["2026-08"]["food_yoy"] is None,
      "a missing month is a gap, never a change over two months")
check("highest on record" in out["layout"]["annotations"][0]["text"] and set(top) == set(K.COLUMNS["food_price_index"]), "at its peak, columns declared")
check_as_of("food_price_index", out, "2026-11-30", "November 2026")
sheet["2026-05"][0] = 252
early = FAO + "".join(f"{m},{','.join(map(str, v))}\r\n" for m, v in sheet.items() if m != "2026-11")
out = ask("food_price_index", {"view": "yoy", "range": "MAX"}, fao=early.encode())
check(out["data"][0]["y"][-1] == 24.0 and out["data"][0]["y"][0] is None and "\u221250.8% from its peak (252.0, May 2026)" in out["layout"]["annotations"][0]["text"], "124/100 over the year; 124/252 from the peak")
check_as_of("food_price_index", out, "2026-10-31", "October 2026")
refuses("input", "level or yoy", "food_price_index", {"view": "real"})
for what, bad in (("another base", text.replace("2014-2016", "2002-2004")), ("a column gone", text.replace("Sugar", "Sweets")), ("a page", "<html></html>"), ("no months", FAO)):
    refuses("upstream", "usual form", "food_price_index", fao=bad.encode())
c.reset_runtime_caches()
for view in ("crop_balances", "crop_stocks_use", "food_price_index"):
    with patch.object(c, "CACHE_DIR", make_tmp_dir()), fault("http5xx"), no_retry_delays():
        try:
            c.dispatch(view, {})
            check(False, view + " must fail with its source down")
        except c.CompositeError as e:
            check(e.kind != "input", f"{view}: the source is down, said as such ({e.kind})")

# ---- wiring
w = xwidgets.widgets()
fields = {x["field"] for x in w["x_crop_balances"]["data"]["table"]["columnsDefs"]}
check(fields == set(rows["World"]), "every column of the table is shown")
check(set(K.COLUMNS["crop_stocks_use"]) == {"marketing_year", *a.KEYS.values()}, "every region is declared")
tab = next(t for d in layouts.DASHBOARDS for t in d["tabs"] if t["name"] == "Supply & Demand" and any("psd_data" in str(x) for x in t["auto"]))
check([x["ep"] for x in tab["auto"][-3:]] == ["x:crop_stocks_use", "x:crop_balances", "x:food_price_index"] and tab["auto"][0] == "commodity/psd_data", "appended after the cards already on the tab")
done("test_agri_desk")
