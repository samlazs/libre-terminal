"""Keeps the data service's congressional records current (scripts/run_backend.py installs this over openbb-government-us).

The package keeps bills, laws, calendars and roll calls in one local database and refreshes it from a startup task. The
data service never runs that task (openbb-core drops the start-up handlers of included routers), so on a computer that
had loaded a Congress once, every card kept showing the day of that first load: six weeks old when this was found.

Here the check happens when a card asks, for the Congress now sitting and, in its first months, the one before (earlier ones are final):
  - bills: GovInfo's folder listing says when each archive was last rebuilt; the archives that changed are loaded again.
    At most one check every CHECK_EVERY seconds. A copy checked within a day answers at once while the check runs;
    an older one makes the card wait up to WAIT seconds first.
  - the terminal's own list (a whole Congress at once, WHOLE) also brings the votes, vetoes and signature of each bill: its last
    action alone is often a formality, and cannot say that a bill is law.
  - one bill: its own file at GovInfo, so a bill introduced yesterday opens and no archive has to be loaded for it.
  - a member's votes and bills: every Congress of a term is read, not only the one in which it began.
  - laws, calendars and Voteview roll calls: loaded again once their copy is KEEP seconds old; the old copy stays when
    the source does not answer. An empty answer is never kept.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import re
import sys
import time

CHECK_EVERY = 1800
WAIT = 35.0
DAY = 86400
KEEP = {"plaw": 6 * 3600, "ccal": 6 * 3600, "vv": 6 * 3600}
ONE_BILL_TTL = 600
ONE_BILL_TIMEOUT = 12.0
FIRST_BULK_CONGRESS = 108
WHOLE = 100_000                                     # the `limit` terminal/composite/gov/congress.py asks with
MOVE_CODES = {"8000", "17000", "28000", "31000", "36000", "41000"}         # passed, sent to the President, vetoed, law
MOVE = re.compile(r"passed|passage|agree|failed|rejected|not invoked|veto|presented to president|became (?:public|private) law", re.I)
STEP = re.compile(r"reported|calendar|discharge|hearings held|mark-?up", re.I)


def moves(actions):
    """[[date, code, text]] of a bill's votes, vetoes and signature, with everything of its newest day; [] for one that only waits."""
    rows = [(a.get("actionDate") or "", a.get("actionCode") or "", a.get("text") or "") for a in actions or ()]
    if not any(c in MOVE_CODES or MOVE.search(t) or STEP.search(t) for _d, c, t in rows):
        return []
    last = max(d for d, _c, _t in rows)
    return [[d, c, t] for d, c, t in rows if d == last or c in MOVE_CODES or MOVE.search(t)]


def sitting(today: dt.date | None = None) -> int:
    """The Congress in office: a new one starts on January 3 of each odd year."""
    d = today or dt.datetime.now(dt.timezone.utc).date()
    year = d.year - (1 if d.year % 2 and (d.month, d.day) < (1, 3) else 0)
    return (year - 1789) // 2 + 1


def began(congress: int) -> dt.date:
    """The day a Congress starts."""
    return dt.date(1787 + 2 * congress, 1, 3)


def young(today: dt.date | None = None) -> bool:
    """True in the first 120 days of a Congress: the President still signs bills of the one before, and the sources have little of the new one."""
    d = today or dt.datetime.now(dt.timezone.utc).date()
    return (d - began(sitting(d))).days < 120


def shown(today: dt.date | None = None) -> int:
    """The Congress of a card that names none: in its first month a new Congress has next to no papers, so the one that just ended."""
    d = today or dt.datetime.now(dt.timezone.utc).date()
    n = sitting(d)
    return n - 1 if (d - began(n)).days < 30 else n


class Keeper:
    """The checks, over the package's own `bulk` and `store` modules (tests pass stand-ins)."""

    def __init__(self, bulk, store, clock=time.time, congress=None, young=young):
        self.bulk, self.store, self.clock = bulk, store, clock
        self.congress = congress or sitting
        self.young = young
        self.tasks: dict = {}
        self.reload_locks: dict = {}
        self.one: dict = {}
        self.orig = {n: getattr(bulk, n) for n in ("ensure_billstatus", "list_bills", "load_bill_record", "member_legislation", "load_plaw", "load_calendars", "_load_voteview")}

    def live(self, congress):
        """True for a Congress whose records still change."""
        return congress == self.congress() or congress == self.congress() - 1 and self.young()

    # ------------------------------------------------------------ bills
    def _age(self, name):
        at = self.store.get_parsed("checked:" + name)
        return self.clock() - at if isinstance(at, (int, float)) else None

    def _stamp(self, name):
        self.store.put_parsed("checked:" + name, self.clock())

    async def check_bills(self, congress):
        """Load again every archive GovInfo rebuilt since our copy."""
        listing = await self.bulk._billstatus_listing(congress)
        if not listing:
            return
        failed = False
        for key in sorted(self.store.loaded_keys("bills")):
            c, _, bt = key.partition("-")
            mark = f"lm:BILLSTATUS_{congress}_{bt}"
            if c != str(congress) or not listing.get(bt) or listing[bt] == self.store.get_parsed(mark):
                continue
            try:
                await self.bulk._ingest_billstatus(congress, bt)
                await self.bulk._db_write(self.store.put_parsed, mark, listing[bt])
            except Exception as e:  # noqa: BLE001  (the other archives still load; this one is tried at the next check)
                failed = True
                self.bulk.logger.warning("congress_gov: reload of BILLSTATUS %s-%s failed: %s", congress, bt, e)
        if not failed:
            await self.bulk._db_write(self._stamp, f"BILLSTATUS_{congress}")

    async def keep_bills(self, congress):
        if not self.live(congress):
            return
        age = self._age(f"BILLSTATUS_{congress}")
        if age is not None and 0 <= age < CHECK_EVERY:
            return
        task, started = self.tasks.get(congress, (None, 0.0))
        if task is None or task.done():
            if task is not None and self.clock() - started < 60:          # a check that just failed is not repeated at once
                return
            task = asyncio.get_running_loop().create_task(self._quiet_check(congress))
            self.tasks[congress] = (task, self.clock())
        if age is None or age > DAY:
            await asyncio.wait({task}, timeout=WAIT)

    async def _quiet_check(self, congress):
        try:
            await self.check_bills(congress)
        except Exception as e:  # noqa: BLE001
            self.bulk.logger.warning("congress_gov: the check for newer bills failed: %s", e)

    async def ensure_billstatus(self, congress, bill_type):
        bt = bill_type.lower()
        if self.live(congress) and not self.store.bills_loaded(congress, bt):
            listing = await self.bulk._billstatus_listing(congress)          # read before the load: a rebuild in between is loaded next time
            await self.orig["ensure_billstatus"](congress, bt)
            if listing.get(bt):
                await self.bulk._db_write(self.store.put_parsed, f"lm:BILLSTATUS_{congress}_{bt}", listing[bt])
            return
        await self.orig["ensure_billstatus"](congress, bt)
        await self.keep_bills(congress)

    def _moves_of(self, congress):
        conn = self.store._connect()
        if conn is None:
            return {}
        try:
            rows = conn.execute("SELECT bill_id, record FROM bills WHERE congress = ?", (congress,))
            return {i: got for i, blob in rows if (got := moves(self.store._unpack(blob).get("actions")))}
        finally:
            conn.close()

    async def list_bills(self, congress, bill_types, **kw):
        rows = await self.orig["list_bills"](congress, bill_types, **kw)
        if kw.get("limit") != WHOLE:
            return rows
        found = await asyncio.to_thread(self._moves_of, congress)          # about a second for a whole Congress
        return [dict(r, moves=found[r["bill_id"]]) if r["bill_id"] in found else r for r in rows]

    async def one_bill(self, congress, bill_type, number):
        """One bill from its own GovInfo file; None when GovInfo does not answer, BillNotFound when it has no such bill."""
        url = f"{self.bulk.BULKDATA_BASE}/BILLSTATUS/{congress}/{bill_type}/BILLSTATUS-{congress}{bill_type}{number}.xml"
        try:
            body = await asyncio.wait_for(self.bulk._download(url), ONE_BILL_TIMEOUT)
        except Exception as e:  # noqa: BLE001
            if "404" in str(e):
                raise self.bulk.BillNotFound(f"GovInfo has no record of bill {congress}-{bill_type}-{number}. Check the Congress, type and number, "
                                             "for example 119-hr-1.") from e
            return None
        from defusedxml.ElementTree import fromstring
        bill = fromstring(body).find("bill")
        return self.bulk._billstatus_record(bill) if bill is not None else None

    async def load_bill_record(self, bill_id, credentials=None):
        congress, bill_type, number = self.bulk.parse_bill_ref(bill_id)
        if congress < FIRST_BULK_CONGRESS:
            return await self.orig["load_bill_record"](bill_id, credentials)
        key = f"{congress}-{bill_type}-{number}"
        hit = self.one.get(key)
        if hit and self.clock() - hit[0] < ONE_BILL_TTL:
            return hit[1]
        record = await self.one_bill(congress, bill_type, number)
        if record is None:
            return await self.orig["load_bill_record"](bill_id, credentials)
        if len(self.one) > 200:
            self.one.clear()
        self.one[key] = (self.clock(), record)
        return record

    async def member_legislation(self, bioguide, congresses):
        """The newest Congress asked for, loaded first: the package read only what an earlier card had happened to load. In its first
        months a Congress without files, or without a bill of this member, gives way to the one before."""
        from openbb_government_us.congress.utils.constants import BillTypes
        rows = []
        for c in sorted(set(congresses), reverse=True)[:2 if self.young() else 1]:
            if c >= FIRST_BULK_CONGRESS:
                got = await asyncio.gather(*[self.bulk.ensure_billstatus(c, bt) for bt in BillTypes], return_exceptions=True)
                bad = [e for e in got if isinstance(e, BaseException)]
                if len(bad) == len(got):
                    if self.young() and all("404" in str(e) for e in bad):
                        continue
                    raise bad[0]
            rows = await self.orig["member_legislation"](bioguide, [c])
            if rows:
                break
        return rows

    def service(self, record):
        """[(Congress, "H" or "S")] served, newest first, up to the one sitting. The package counted the Congress in which a term
        began only, so a senator's votes stopped two years into a six-year term."""
        seen = {}
        for term in sorted(record.get("terms") or [], key=lambda t: t.get("start") or ""):
            try:
                first, last = dt.date.fromisoformat(term["start"]), dt.date.fromisoformat(term["end"])
            except (KeyError, TypeError, ValueError):
                continue
            for c in range(max(sitting(first), 74), min(sitting(last - dt.timedelta(days=1)), self.congress()) + 1):
                seen[c] = "H" if term.get("type") == "rep" else "S"
        return sorted(seen.items(), reverse=True)

    # ------------------------------------------------------------ laws, calendars, roll calls
    async def reload_when_old(self, kind, name, memo, congress, load):
        """`load()` answers from the stored copy `name`; once that copy is old, drop it, load again, and put it back on failure."""
        lock = self.reload_locks.setdefault(name, asyncio.Lock())
        async with lock:
            age = self._age(name)
            old = None
            if self.live(congress) and (age is None or not 0 <= age < KEEP[kind]):
                old = self.store.get_parsed(name)
                self.bulk.BillsState().bulk.pop(memo, None)
                if old is not None:
                    await self.bulk._db_write(self.store.delete_parsed, name)
            try:
                got = await load()
            except Exception:
                if not old:
                    raise
                got = None
            if got:
                if self.live(congress) and (age is None or not 0 <= age < KEEP[kind]):
                    await self.bulk._db_write(self._stamp, name)
                return got
            self.bulk.BillsState().bulk.pop(memo, None)                      # nothing came: keep the old copy, never the empty one
            if old:
                await self.bulk._db_write(self.store.put_parsed, name, old)
                self.bulk.BillsState().bulk[memo] = old
                await self.bulk._db_write(self.store.put_parsed, "checked:" + name, self.clock() - KEEP[kind] + 600)      # asked again in ten minutes
                return old
            await self.bulk._db_write(self.store.delete_parsed, name)
            return got

    async def load_plaw(self, congress, law_type):
        lt = law_type.lower()
        return await self.reload_when_old("plaw", f"plaw-{congress}-{lt}", f"PLAW_{congress}_{lt}", congress, lambda: self.orig["load_plaw"](congress, lt))

    async def load_calendars(self, congress, chamber):
        ch = chamber.lower()
        return await self.reload_when_old("ccal", f"ccal-{congress}-{ch}", f"CCAL_{congress}_{ch}", congress, lambda: self.orig["load_calendars"](congress, ch))

    async def load_voteview(self, kind, congress, chamber, parser):
        return await self.reload_when_old("vv", f"vv-{kind}-{chamber}{congress}", f"VV_{kind.upper()}_{chamber}{congress}", congress,
                                          lambda: self.orig["_load_voteview"](kind, congress, chamber, parser))

    def install(self):
        b = self.bulk
        b.ensure_billstatus, b.load_bill_record, b.member_legislation = self.ensure_billstatus, self.load_bill_record, self.member_legislation
        b.list_bills = self.list_bills
        b.member_service = self.service
        b.member_served_congresses = lambda record: [c for c, _ in self.service(record) if c >= FIRST_BULK_CONGRESS]
        b.load_plaw, b.load_calendars, b._load_voteview = self.load_plaw, self.load_calendars, self.load_voteview
        return self


def show_settled(helpers, today=None):
    """The package's cards ask for the Congress of this year when none is picked: until February that is the one just ended (`shown`)."""
    plain = helpers.year_to_congress

    def year_to_congress(year):
        d = today() if today else dt.datetime.now(dt.timezone.utc).date()
        return shown(d) if year == d.year else plain(year)
    package = [m for name, m in list(sys.modules.items()) if name.startswith("openbb_government_us.")]
    for module in [helpers, *package]:               # some modules hold their own reference
        if getattr(module, "year_to_congress", None) is plain:
            module.year_to_congress = year_to_congress


def install(applied: list):
    from openbb_government_us.congress.utils import bulk, helpers, store
    Keeper(bulk, store).install()
    show_settled(helpers)
    applied.append("Congress: bills, laws, calendars and votes are checked for newer data when a card asks (their start-up refresh never runs)")
