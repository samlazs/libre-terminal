"""Offline checks of the three repaired USDA ERS readers: files renamed inside their archives, units beside vegetable
figures, livestock prices by market, preliminary and forecast years, the survey's own year. Files are laid out as published."""

import asyncio
import io
import json
import zipfile
from unittest.mock import patch

from _common import ROOT, check, done, make_tmp_dir

import columns
import run_backend as rb
import usda_ers as u
from openbb_core.app.model.abstract.error import OpenBBError
from openbb_government_us.usda.models import farm_household_income_and_characteristics as fm
from openbb_government_us.usda.models import livestock_and_meat_domestic_data as lm
from openbb_government_us.usda.models import vegetables_and_pulses as vm
from openbb_government_us.usda.utils import ers_client
from openbb_government_us.usda.utils import ers_farm_household_income_and_characteristics as fr

for _ in range(2):                               # a second pass must not wrap or relabel twice
    rb.install_usda_vegetables([])
    rb.install_usda_livestock([])
    rb.install_usda_farm_households([])


def zipped(files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, text in files.items():
            z.writestr(name, "\ufeff" + text)
    return buf.getvalue()


def ask(fetcher, params, body, sync=False):
    """The rows a request gets, through the function the backend calls (extract_data is a copy made when the class was defined)."""
    async def file(path, product=None, ttl=None):
        return body
    query = fetcher.transform_query(params)
    with patch.object(ers_client, "afetch_ers_file", file):
        data = asyncio.run((fetcher.extract_data if sync else fetcher.aextract_data)(query, None))
    return [{k: v for k, v in r.model_dump().items() if v is not None} for r in fetcher.transform_data(query, data)]


# ---- vegetables and pulses
VEG = """Table,Decade,Year,Item,Commodity,EndUse,PublishValue,Unit,Category,GeographicalLevel,Location
Table33_Potatoes,2020s,2025,Production,Potatoes,Fresh,9755.8,Million pounds,Supply,Country,United States
Table33_Potatoes,2020s,2025,Per capita availability,Potatoes,Fresh,27.67,Pounds,Availability,Country,United States
Table33_Potatoes,2020s,2025,Current dollars,Potatoes,Fresh,11.74,U.S. dollars per hundredweight,Season average price,Country,United States
Table33_Potatoes,2020s,2024,Production,Potatoes,Fresh,9000,Million pounds,Supply,Country,United States
Table34_Pumpkins,2020s,2025,Production,Pumpkins,All uses,1,Million pounds,Supply,Country,United States
"""
F = vm.VegetablesAndPulsesFetcher
for name in ("vegetables-pulses-data.csv", "Vegetables_Pulses.csv", "data/Vegetables-Pulses-Data.csv"):
    rows = ask(F, {"table": "Table33_Potatoes"}, zipped({"vegetables-pulses-data-readme.txt": "notes", name: VEG}), sync=True)
    check([r["year"] for r in rows] == [2025, 2024] and rows[0]["Production (Million pounds)"] == 9755.8, f"read as {name}")
check(rows[0]["Per capita availability (Pounds)"] == 27.67 and rows[0]["Season average price, current dollars (U.S. dollars per hundredweight)"] == 11.74
      and not {"Production", "Current dollars"} & set(rows[0]), "every figure under its unit, a price said to be one")
check(len(ask(F, {"table": "Table33_Potatoes", "start_year": 2025}, zipped({"vegetables-pulses-data.csv": VEG}))) == 1, "years still filter")
try:
    ask(F, {}, zipped({"something-else.csv": VEG}))
    check(False, "an unknown name must fail")
except OpenBBError as e:
    check("renamed" in str(e) and "vegetables-pulses-data.csv" in str(e), "renamed again: said, never a blank card")

# ---- a file that cannot be read is dropped from the backend's cache, where it would stay until USDA's next update
def outage(fetcher, params, bad, good):
    """(message of the first answer, rows of the second): ERS sends `bad` once, then `good`; its product page has a far next update."""
    sent, folder = [], str(make_tmp_dir())

    async def download(url):
        if "/media/" not in url:
            return b""
        sent.append(url)
        return bad if len(sent) == 1 else good
    query = fetcher.transform_query(params)
    with patch.object(ers_client, "cache_directory", lambda: folder), patch.object(ers_client, "_download", download):
        try:
            asyncio.run(fetcher.aextract_data(query, None))
            check(False, "a damaged file must fail")
        except OpenBBError as e:
            said = str(e)
        rows = fetcher.transform_data(query, asyncio.run(fetcher.aextract_data(query, None)))
        asyncio.run(fetcher.aextract_data(query, None))
    check(len(sent) == 2, "asked again after the bad file, then kept")
    return said, rows


good = zipped({"vegetables-pulses-data.csv": VEG * 50})
for what, bad, words in (("a page", b"<html>maintenance</html>", "damaged"), ("a cut archive", good[:len(good) // 2], "damaged"),
                         ("an archive without its beginning", good[40:], "damaged"),
                         ("another name", zipped({"other.csv": VEG}), "renamed")):
    said, rows = outage(F, {"table": "Table34_Pumpkins"}, bad, good)
    check(words in said and "Zip" not in said and rows, f"{what}: {said}")
try:
    ask(F, {"table": "Table10_CashReceipts"}, good)
    check(False, "a table gone from the file must fail")
except OpenBBError as e:
    check("no figures" in str(e), "said, not an empty card")

# ---- livestock and meat
FOLDER = "livestock-data-machine-readable-files/"
STATS = '''"commodity_desc","attribute_desc","table_name","unit_desc","year_id","timeperiod_id","timeperiod_desc","amount"
"Beef","Commercial production","Red meat and poultry production","million pounds",2026,"101","Jan-Oct- 2026","20,632.1"
"Beef","Commercial production","Red meat and poultry production","million pounds",2026,"10","Oct-2026",2225.4
"Beef","Commercial production","Red meat and poultry production","million pounds",2025,"10","Oct-2025",NA
"Cattle","Commercial slaughter","Livestock and poultry slaughter","thousand head",2026,"10","Oct-2026",2400
'''
SUPPLY = '''"commodity_desc","attribute_desc","unit_desc","year_id","timeperiod_id","timeperiod_desc","amount"
"Beef","Commercial Production","Million pounds",2025,13,"Q1 Jan-Mar",6500
"Beef","Commercial Production","Million pounds",2025,17,"Yr Jan-Dec",26002.6
'''
PRICES = '''"commodity_desc","geography_desc","attribute_desc","unit_desc","year_id","month_id","month_desc","amount"
"Cattle","Texas/Oklahoma","Slaughter steers, Total all grades","Dollars per hundredweight",2026,10,"October",224.5
"Cattle","Nebraska","Slaughter steers, Total all grades","Dollars per hundredweight",2026,10,"October",223.6
'''
new = zipped({FOLDER + "Meat-Statistics.csv": STATS, FOLDER + "Meat-Supply-Disappearance.csv": SUPPLY, FOLDER + "LivestockPrices.csv": PRICES})
old = zipped({FOLDER + "MeatStats.csv": STATS, FOLDER + "MeatSD.csv": SUPPLY})
F = lm.LivestockAndMeatDomesticDataFetcher
made = "Commercial production (million pounds)"
for body in (new, old):
    check(ask(F, {"table": "production"}, body, sync=True) == [{"period": "2026 Jan-Oct", made: 20632.1}, {"period": "2026 Oct", made: 2225.4}],
          "ten months to date and October apart, slaughter left out, a blank month not a zero")
    check([(r["period"], r["Commercial Production (Million pounds)"]) for r in ask(F, {"table": "supply_and_disappearance"}, body)] == [("2025", 26002.6), ("2025 Q1 Jan-Mar", 6500.0)], "year and quarter")
rows = ask(F, {"table": "livestock_prices"}, new)
check(rows == [{"period": "2026 October", "Texas/Oklahoma Slaughter steers, Total all grades (Dollars per hundredweight)": 224.5,
                "Nebraska Slaughter steers, Total all grades (Dollars per hundredweight)": 223.6}], f"two markets, two prices ({rows})")

# ---- farm households
check([u.parse_year(c) for c in ("2024", "2025P", "2026F")] == [2024, 2025, 2026] and sorted(["2026F", "2025P", "2024", "2025"], key=u.year_sort_key) == ["2024", "2025", "2025P", "2026F"],
      "preliminary and forecast years, in order")
for bad in ("", "Total", "20256", "2025-26"):
    try:
        u.parse_year(bad)
        check(False, f"{bad!r} is not a year")
    except ValueError:
        check(True, "refused")
SOURCE = '"Source: USDA, Economic Research Service, %s."'
ARMS = SOURCE % "2025 Agricultural Resource Management Survey"
series = "Item,Year,Value,Source,Date\n" + "".join(f"Farm income (median dollars per household),{y},{v},{SOURCE % 'Agricultural Resource Management Surveys, 2021 to 2025'},2-Dec-26\n"
                                                   for y, v in (("2026F", -900), ("2025P", -1000), ("2024", 300)))
F = fm.FarmHouseholdIncomeAndCharacteristicsFetcher
rows = ask(F, {"table": "finances_2021_26f"}, series.encode(), sync=True)
check(len(rows) == 1 and list(rows[0].items()) == [("item", "Farm income (median dollars per household)"), ("2024", 300), ("2025P", -1000), ("2026F", -900)], f"2025P is read and stays marked ({rows})")
check(list(ask(F, {"table": "finances_2021_26f", "start_year": 2025}, series.encode())[0]) == ["item", "2025P", "2026F"], "and is filtered as 2025")
cross = f"Item,FarmType,Value,Source,Date\nNumber of family farms,Residence_Farms,933090,{ARMS},2-Dec-26\nNumber of family farms,Commercial_Farms,204910,{ARMS},2-Dec-26\n"
rows = ask(F, {"table": "by_farm_type_2024"}, cross.encode())
check(list(rows[0])[:2] == ["item", "Survey year"] and rows[0]["Survey year"] == "2025" and sorted(v for v in rows[0].values() if isinstance(v, int)) == [204910, 933090],
      f"the survey is 2025 whatever the table's key says ({rows})")
rows = ask(F, {"table": "by_farm_type_2024"}, cross.replace(ARMS, SOURCE % "Census of Agriculture").encode())
check("Survey year" not in rows[0], "no year in the file, none claimed")
labels = {o["value"]: o["label"] for o in fm.FarmHouseholdIncomeAndCharacteristicsQueryParams.__json_schema_extra__["table"]["x-widget_config"]["options"]}
check(labels == fr.TABLE_LABELS and not any("2024" in v or "26F" in v for v in labels.values()), f"no table named after a year it has passed ({labels})")
check(labels["finances_2021_26f"].endswith("finances, since 2021") and labels["by_farm_type_2024"].endswith("by farm type, latest survey")
      and labels["mean_median_income"].endswith("household income, since 1960"), "names")

spec = columns.spec({"widgetId": "usda_farm_household_income_and_characteristics_usda_obb"})
check(spec == {"mixed": True}, "farm counts, dollars and percent share columns: no scale per column")

said, rows = outage(F, {"table": "by_farm_type_2024"}, b"<html>maintenance</html>", cross.encode())
check("usual form" in said and len(rows) == 1, f"a page instead of the sheet: {said}")

# ---- answers saved before the repair are not served, and the cards are back
check([x._terminal_cache_rev for x in (vm.VegetablesAndPulsesFetcher, lm.LivestockAndMeatDomesticDataFetcher, F)] == ["ers_files2", "ers_files", "ers_years"], "older saved answers are left behind")
parked = json.loads((ROOT / "terminal" / "health.json").read_text(encoding="utf-8"))
check({k for k in parked if k.startswith("usda/")} == {"usda/livestock_and_meat_international_trade_data", "usda/publication_documents"}, "only the two readers whose source is empty stay parked")
done("test_usda_ers")
