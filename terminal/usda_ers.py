"""Repairs of three USDA ERS readers of the data backend (openbb_government_us 2.0), applied by scripts/run_backend.py.

ERS renames the files inside its archives and moves its surveys forward a year under the same address, while the readers
keep the names and years of the day they were written. Checked 2026-12-22 against the files themselves."""

import csv
import io
import re
import zipfile
import zlib

VEG_FILES = ("vegetables-pulses-data.csv", "Vegetables_Pulses.csv")          # today's name, then the reader's
MEAT_FILES = {"MeatSD.csv": "Meat-Supply-Disappearance.csv", "MeatStats.csv": "Meat-Statistics.csv"}


def read_member(content: bytes, names) -> str:
    """The text of the first of `names` found in an archive, whatever its folder and case."""
    from openbb_core.app.model.abstract.error import OpenBBError

    with zipfile.ZipFile(io.BytesIO(content)) as z:
        inside = {n.rsplit("/", 1)[-1].lower(): n for n in z.namelist()}
        for name in names:
            if name.lower() in inside:
                return z.read(inside[name.lower()]).decode("utf-8-sig", errors="replace")
    raise OpenBBError(f"USDA renamed the file inside its archive again: {names[0]} is not there.")


async def fetch_text(path: str, product: str, read) -> str:
    """read(bytes) of an ERS file. The backend keeps a file until USDA's next update, months away, before anyone opens it:
    one that cannot be read (a maintenance page, a cut download, another name inside) is dropped, so the next request asks again."""
    from openbb_core.app.model.abstract.error import OpenBBError
    from openbb_government_us.usda.utils import ers_client

    content = await ers_client.afetch_ers_file(path, product=product)
    try:
        return read(content)
    except (OpenBBError, zipfile.BadZipFile, zlib.error, csv.Error, ValueError, EOFError, OSError, RuntimeError) as e:
        with ers_client.get_cache() as cache:
            cache.delete(f"file:{path}")
        raise e if isinstance(e, OpenBBError) else OpenBBError("USDA's file arrived damaged. Try again in a few minutes.") from e


def some(rows: list, table: str) -> list:
    from openbb_core.app.model.abstract.error import OpenBBError

    if not rows:
        raise OpenBBError(f"USDA's file has no figures under the name of this table ({table}).")
    return rows


# ---------------------------------------------------------------- vegetables and pulses
def vegetable_item(record: dict) -> str:
    """'Production' -> 'Production (Million pounds)'; 'Current dollars' -> 'Season average price, current dollars (U.S. dollars per hundredweight)'."""
    name = record["item"]
    if name.lower().endswith("dollars") and record.get("category"):          # the item alone does not say what the dollars are
        name = f"{record['category']}, {name[0].lower()}{name[1:]}"
    return f"{name} ({record['unit']})" if record.get("unit") else name


def install_vegetables(applied: list):
    from openbb_government_us.usda.models import vegetables_and_pulses as model
    from openbb_government_us.usda.utils import ers_vegetables_and_pulses as reader

    async def afetch_table(table, **_):
        text = await fetch_text(reader.DATA_ZIP, reader.PRODUCT_PAGE, lambda b: read_member(b, VEG_FILES))
        return [dict(r, item=vegetable_item(r)) for r in some(reader.parse_rows(text, table), table)]

    fetcher = model.VegetablesAndPulsesFetcher
    original = getattr(fetcher.transform_data, "_original", fetcher.transform_data)

    def transform_data(query, data, **kwargs):   # the newest year first, as in the other ERS tables
        return sorted(original(query, data, **kwargs), key=lambda r: (r.commodity or "", r.location or "", r.end_use or "", -r.year))

    transform_data._original = original
    fetcher.transform_data = staticmethod(transform_data)
    reader.afetch_table = afetch_table           # looked up at each call, by aextract_data and its copy extract_data alike
    fetcher._terminal_cache_rev = "ers_files2"
    applied.append("USDA vegetables and pulses: the renamed file is read, and each column says its unit")


# ---------------------------------------------------------------- livestock and meat
def install_livestock(applied: list):
    from openbb_government_us.usda.models import livestock_and_meat_domestic_data as model
    from openbb_government_us.usda.utils import ers_livestock_and_meat_domestic_data as reader

    # Nebraska and the southern Plains publish the same grade: without the market one price took the other's place
    reader.LIVESTOCK_AND_MEAT_FILES["livestock_prices"]["col_dims"] = ("geography_desc", "attribute_desc")

    async def afetch_table(table, **_):
        member = reader.LIVESTOCK_AND_MEAT_FILES[table]["member"]
        text = await fetch_text(reader.ZIP_MEDIA, reader.PRODUCT_PAGE, lambda b: read_member(b, (MEAT_FILES.get(member, member), member)))
        rows = some(reader.parse_table(text, table), table)
        for r in rows:                           # year to date comes as 'Jan-Oct- 2026' beside the year itself
            m = re.fullmatch(rf"([A-Z][a-z]{{2}}-[A-Z][a-z]{{2}})-?\s*{r['year']}", r["period"] or "")
            if m:
                r["period"] = m[1]
        return rows

    reader.afetch_table = afetch_table
    model.LivestockAndMeatDomesticDataFetcher._terminal_cache_rev = "ers_files"
    applied.append("USDA livestock and meat: the renamed files are read, and prices of the same grade are told apart by market")


# ---------------------------------------------------------------- farm households
def parse_year(column: str) -> int:
    """'2024', the preliminary '2025P' or the forecast '2026F' -> the year."""
    m = re.fullmatch(r"(\d{4})\s*[A-Za-z]?", column.strip())
    if not m:
        raise ValueError(f"USDA labels a year in a way this table does not know: {column}")
    return int(m[1])


def year_sort_key(column: str) -> tuple:
    return parse_year(column), not column.strip().isdigit()


def read_sheet(content: bytes) -> str:
    from openbb_core.app.model.abstract.error import OpenBBError

    text = content.decode("utf-8-sig", errors="replace")
    if "Value" not in next(csv.reader(io.StringIO(text)), []):
        raise OpenBBError("USDA's file is not in its usual form. Try again in a few minutes.")
    return text


def survey_year(text: str) -> str | None:
    """The year of the survey behind a cross-tab, from the file's own source line."""
    for row in csv.DictReader(io.StringIO(text)):
        m = re.search(r"\b(20\d\d) Agricultural Resource Management Survey\b", row.get("Source") or "")
        if m:
            return m[1]
    return None


def undated(label: str) -> str:
    """A table's name without the last year it had when the reader was written: ERS adds years under the same address."""
    label = re.sub(r", 2024$", ", latest survey", label)
    return re.sub(r", (\d{4})-\d{2,4}F?$", r", since \1", label)


def install_farm_households(applied: list):
    from openbb_government_us.usda.models import farm_household_income_and_characteristics as model
    from openbb_government_us.usda.utils import ers_farm_household_income_and_characteristics as reader

    fetcher, row_model = model.FarmHouseholdIncomeAndCharacteristicsFetcher, model.FarmHouseholdIncomeAndCharacteristicsData
    for mod in (reader, model):                  # the model imported both functions by name
        mod.parse_year, mod.year_sort_key = parse_year, year_sort_key
    for key, config in reader.TABLE_CONFIG.items():
        config["label"] = reader.TABLE_LABELS[key] = undated(config["label"])
    for option in model.FarmHouseholdIncomeAndCharacteristicsQueryParams.__json_schema_extra__["table"]["x-widget_config"]["options"]:
        option["label"] = reader.TABLE_LABELS[option["value"]]

    async def afetch_table(table):
        config = reader.TABLE_CONFIG[table]
        text = await fetch_text(config["media_path"], reader.PRODUCT_PAGE, read_sheet)
        rows = reader.parse_table(text, table)
        if config["shape"] != "year":
            year = survey_year(text)
            rows = [dict(r, survey=year) for r in rows]
        return rows

    original = getattr(fetcher.transform_data, "_original", fetcher.transform_data)

    def transform_data(query, data, **kwargs):
        rows = original(query, data, **kwargs)
        if reader.TABLE_CONFIG[query.table]["shape"] == "year":
            return rows
        year = next((r["survey"] for r in data if r.get("survey")), None)
        out = []
        for row in rows:
            cells = row.model_dump()
            out.append(row_model.model_validate({"item": cells.pop("item"), "Survey year": year, **cells}))
        return out

    transform_data._original = original
    reader.afetch_table = afetch_table
    fetcher.transform_data = staticmethod(transform_data)
    fetcher._terminal_cache_rev = "ers_years"
    applied.append("USDA farm households: preliminary and forecast years (2025P, 2026F) are read, and each survey table says the year of its survey")
