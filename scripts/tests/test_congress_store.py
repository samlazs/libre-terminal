"""The congressional records of the data service stay current (terminal/congress_store.py over openbb-government-us).

Found 2026-12-23: the Bills card's newest bill was of 12 November, because the package refreshes its database from a
start-up task that openbb-core drops. Runs on the installed package with a temporary database and a stand-in GovInfo."""

import asyncio
import tempfile
import zipfile

from _common import check, done

import congress_store as CS
from openbb_government_us.congress.utils import bulk, store
from openbb_government_us.congress.utils.constants import BillTypes
from openbb_government_us.congress.utils.helpers import BillsState

tmp = tempfile.mkdtemp(prefix="lt-congress-")
bulk._cache_dir = lambda: tmp


def bill(n, day, text, bt="hr", sponsor="A000055"):
    return (f"<billStatus><bill><number>{n}</number><type>{bt.upper()}</type><congress>119</congress><originChamber>House</originChamber>"
            f"<title>Bill {n}</title><introducedDate>2026-11-01</introducedDate><updateDate>{day}T08:00:00Z</updateDate>"
            f"<updateDateIncludingText>{day}T08:00:00Z</updateDateIncludingText><latestAction><actionDate>{day}</actionDate><text>{text}</text></latestAction>"
            f"<sponsors><item><bioguideId>{sponsor}</bioguideId><fullName>Rep. Aderholt, Robert B. [R-AL-4]</fullName></item></sponsors></bill></billStatus>")


class GovInfo:
    """What GovInfo would serve: archives by type with the time each was rebuilt, and one file per bill."""

    def __init__(self):
        self.archives = {bt: [] for bt in BillTypes}
        self.listing = {bt: "13-Nov-2026 05:00" for bt in BillTypes}
        self.downloads, self.files, self.down = [], {}, False

    async def zip(self, collection, congress, bt):
        self.downloads.append(f"{collection}-{bt}")
        if self.down:
            raise bulk.OpenBBError("Failed to download data")
        path = tempfile.mktemp(suffix=".zip", dir=tmp)
        with zipfile.ZipFile(path, "w") as z:
            for i, x in enumerate(self.archives[bt]):
                z.writestr(f"BILLSTATUS-119{bt}{i}.xml", x)
        return path

    async def folder(self, congress):
        return {} if self.down else dict(self.listing)

    async def get(self, url):
        self.downloads.append(url.rsplit("/", 1)[-1])
        if self.down:
            raise bulk.OpenBBError("Failed to download data: timed out")
        name = url.rsplit("/", 1)[-1]
        if name not in self.files:
            raise bulk.OpenBBError(f"Failed to download data from {url} -> 404, message='Not Found'")
        return self.files[name].encode()


gov, now = GovInfo(), [1_000_000.0]
bulk._download_zip, bulk._billstatus_listing, bulk._download = gov.zip, gov.folder, gov.get
gov.archives["hr"] = [bill(1, "2026-11-12", "Referred to committee.")]
newest = lambda: asyncio.run(bulk.list_bills(119, list(BillTypes)))[0]  # noqa: E731


def restart():
    """The data service starts again: its memory is empty, its database stays."""
    BillsState().bulk.clear()
    bulk._LOAD_LOCKS.clear()
    bulk._WRITE_LOCKS.clear()


check(newest()["latestAction"]["actionDate"] == "2026-11-12", "first load: the archive's own newest action")
gov.archives["hr"] = [bill(1, "2026-12-21", "Became Public Law No: 119-160."), bill(2, "2026-12-18", "Referred to committee.")]
gov.listing["hr"] = "23-Dec-2026 05:44"
restart()
check(newest()["latestAction"]["actionDate"] == "2026-11-12", "the package alone keeps the first load for ever (the fault this module removes)")

keeper = CS.Keeper(bulk, store, clock=lambda: now[0], congress=lambda: 119).install()
restart()
got = newest()
check(got["latestAction"] == {"actionDate": "2026-12-21", "text": "Became Public Law No: 119-160."}, "a copy never checked is brought up to date before the card answers")
restart()
gov.downloads.clear()
newest()
check(gov.downloads == [], "nothing is loaded again within half an hour")

# half an hour later only the archive that changed is loaded
gov.archives["s"] = [bill(9, "2026-12-22", "Passed Senate.", "s")]
gov.listing["s"] = "23-Dec-2026 06:06"
now[0] += CS.CHECK_EVERY + 1


async def later():
    first = await bulk.list_bills(119, list(BillTypes))
    await asyncio.wait({keeper.task}, timeout=5)
    return first, await bulk.list_bills(119, list(BillTypes))

restart()
first, second = asyncio.run(later())
check(gov.downloads == ["BILLSTATUS-s"], f"only the Senate archive is loaded again ({gov.downloads})")
check(second[0]["bill_id"] == "119-s-9", "and its new bill leads the list")

# GovInfo down: the copy answers, and the check is tried again at the next call
gov.down = True
now[0] += CS.DAY + 5
restart()
check(newest()["bill_id"] == "119-s-9", "GovInfo down: the saved copy still answers")
gov.down = False

# one bill: its own file, so a bill newer than the copy opens (119-s-5972 failed on 2026-12-23)
gov.files["BILLSTATUS-119s5972.xml"] = bill(5972, "2026-12-15", "Read twice and referred to the Committee on Finance.", "s")
gov.downloads.clear()
rec = asyncio.run(bulk.load_bill_record("119-s-5972"))
check(rec["title"] == "Bill 5972" and rec["latestAction"]["actionDate"] == "2026-12-15" and gov.downloads == ["BILLSTATUS-119s5972.xml"], "a new bill opens from its own file")
try:
    asyncio.run(bulk.load_bill_record("119-hr-99999"))
    check(False, "an unknown bill is refused")
except bulk.BillNotFound as e:
    check("no record of bill 119-hr-99999" in str(e), "an unknown bill is refused in plain words")
gov.down = True
now[0] += CS.ONE_BILL_TTL + 1
check(asyncio.run(bulk.load_bill_record("119-hr-1"))["title"] == "Bill 1", "GovInfo down: one bill from the saved copy")
gov.down = False

# a member's bills load the Congress first (the package read an empty table on a new computer) and stay with the newest Congress
restart()
rows = asyncio.run(bulk.member_legislation("A000055", [118, 119]))
check({r["bill_id"] for r in rows} >= {"119-hr-1", "119-hr-2"} and all(r["bill_id"].startswith("119-") for r in rows), "a member's bills: the sitting Congress")

# laws and roll calls: loaded again once old, the old copy kept when the source is down, never an empty one
laws = {"v": [{"law_number": 138}]}


async def plaw(congress, lt):
    if store.get_parsed(f"plaw-{congress}-{lt}") is not None:
        return store.get_parsed(f"plaw-{congress}-{lt}")
    if laws["v"] is None:
        raise bulk.OpenBBError("down")
    store.put_parsed(f"plaw-{congress}-{lt}", laws["v"])
    return laws["v"]

keeper.orig["load_plaw"] = plaw
law = lambda: asyncio.run(bulk.load_plaw(119, "public"))  # noqa: E731
check(law() == [{"law_number": 138}], "laws: first load")
laws["v"] = [{"law_number": 163}]
restart()
check(law() == [{"law_number": 138}], "laws: the copy answers for six hours")
now[0] += CS.KEEP["plaw"] + 1
restart()
check(law() == [{"law_number": 163}], "laws: then they are loaded again")
now[0] += CS.KEEP["plaw"] + 1
laws["v"] = None
restart()
check(law() == [{"law_number": 163}], "laws: source down, the old copy stays")


async def votes(kind, congress, chamber, parser):
    store.put_parsed(f"vv-{kind}-{chamber}{congress}", {})
    return {}

keeper.orig["_load_voteview"] = votes
restart()
asyncio.run(bulk._load_voteview("members", 119, "S", None))
check(store.get_parsed("vv-members-S119") is None, "an empty Voteview answer is never kept")

import datetime as dt  # noqa: E402
senator = {"terms": [{"type": "rep", "start": "2015-01-06", "end": "2017-01-03"}, {"type": "sen", "start": "2017-01-03", "end": "2023-01-03"},
                     {"type": "sen", "start": "2023-01-03", "end": "2029-01-03"}]}
check(bulk.member_service(senator) == [(119, "S"), (118, "S"), (117, "S"), (116, "S"), (115, "S"), (114, "H")],
      "a six-year Senate term covers three Congresses, up to the one sitting (the package counted the first only)")
check(bulk.member_served_congresses(senator)[:2] == [119, 118], "and the bills are those of the Congress now sitting")
appointed = {"terms": [{"type": "rep", "start": "2023-01-03", "end": "2025-01-20"}, {"type": "sen", "start": "2025-01-21", "end": "2027-01-03"}]}
check(bulk.member_service(appointed) == [(119, "S"), (118, "H")], "a House member who moved to the Senate counts by the later term")
check([CS.sitting(dt.date(*d)) for d in ((2026, 12, 23), (2027, 1, 2), (2027, 1, 3), (2025, 1, 3))] == [119, 119, 120, 119], "a Congress starts on January 3")
done("congress store")
