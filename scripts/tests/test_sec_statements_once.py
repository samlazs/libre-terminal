"""The data service works the SEC statements of a company out once for the requests that share them (scripts/run_backend.py
install_sec_statements_once): one download, one computation per period, off the event loop; the same records as without the
patch; nobody else's when the first caller leaves; a failure is not kept. Synthetic company facts, no network."""

import asyncio
import importlib.util
import time

from _common import ROOT, check, done

spec = importlib.util.spec_from_file_location("run_backend_once", ROOT / "scripts" / "run_backend.py")
rb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rb)
try:
    from openbb_sec.utils import cache, company_facts as cf, helpers
except ImportError:
    print("test_sec_statements_once: openbb_sec not installed here, skipped")
    print("test_sec_statements_once: 0 checks passed")
    raise SystemExit(0) from None


def fact(tag, vals, instant=False):
    """One line of three 10-Ks and of the first three 10-Qs of each year."""
    rows = []
    for y, v in vals:
        for fp, end, begin, filed, part in (("Q1", "03-31", "01-01", f"{y}-05-01", .25), ("Q2", "06-30", "04-01", f"{y}-08-01", .25), ("Q3", "09-30", "07-01", f"{y}-11-01", .25),
                                            ("FY", "12-31", "01-01", f"{y + 1}-02-01", 1.0)):
            rows.append({"end": f"{y}-{end}", "val": v if instant else v * part, "accn": f"a{y}{fp}", "fy": y, "fp": fp, "form": "10-K" if fp == "FY" else "10-Q", "filed": filed,
                         **({} if instant else {"start": f"{y}-{begin}"})})
    return {tag: {"label": tag, "description": "", "units": {"USD": rows}}}


YEARS = [(2023, 10.0), (2024, 12.0), (2025, 15.0)]
FACTS = {"cik": 1, "entityName": "Test", "facts": {"us-gaap": {
    **fact("Revenues", YEARS), **fact("NetIncomeLoss", YEARS), **fact("NetCashProvidedByUsedInOperatingActivities", YEARS), **fact("Assets", YEARS, True)}}}
asked, worked, fail = [], [], [False]


async def request(url, **_kw):
    if store.get(url) is None:                    # as the provider's disk cache does: only an answer already there is not asked for
        asked.append(url)
        await asyncio.sleep(0.05)
        if fail[0]:
            raise RuntimeError("SEC request failed with HTTP 503")
        store[url] = FACTS
    return store[url]


async def cik_of(_symbol, use_cache=True):
    return "0000000001"


store: dict = {}
resolve = cf.resolve_company_facts


def slow(*a, **k):
    worked.append(k.get("period") or a[2])
    time.sleep(0.15)
    return resolve(*a, **k)


cache.cached_request, helpers.symbol_map, cf.resolve_company_facts = request, cik_of, slow
plain = {p: asyncio.run(cf.get_standardized_financials(symbol="TST", period=p)) for p in ("annual", "quarterly")}
check(plain["annual"].income_statement and plain["annual"].balance_sheet and plain["annual"].cash_flow, "the synthetic facts make all three statements")
asked.clear(), worked.clear(), store.clear()

applied: list = []
rb.install_sec_statements_once(applied)
rb.install_sec_statements_once(applied)
check(len(applied) == 1, "installed once")
get = lambda p="annual", **k: cf.get_standardized_financials(symbol="TST", period=p, **k)  # noqa: E731


async def six():
    ticks, stop = [], False

    async def tick():
        while not stop:
            ticks.append(time.monotonic())
            await asyncio.sleep(0.01)
    t = asyncio.ensure_future(tick())
    got = await asyncio.gather(*(get(p) for p in ("annual", "quarterly") * 3))
    stop = True
    await t
    again = await get()
    got[0].income_statement[0]["value"] = -1.0
    got[0].income_statement.clear()
    return got, again, await get(), max(b - a for a, b in zip(ticks, ticks[1:]))

got, again, third, gap = asyncio.run(six())
check(len(asked) == 1, f"six requests, one download ({len(asked)})")
check(sorted(worked) == ["annual", "quarterly"], f"each period worked out once ({worked})")
check(gap < 0.12, f"the event loop answers meanwhile (longest pause {gap * 1000:.0f} ms)")
for name in cf._STATEMENT_NAMES:
    check(getattr(got[2], name) == getattr(plain["annual"], name) == getattr(again, name) == getattr(third, name)
          and getattr(got[1], name) == getattr(plain["quarterly"], name), f"{name}: the same records as without the patch, and nobody else's to change")
check((again.currency, again.company_type, again.entity_name) == (plain["annual"].currency, plain["annual"].company_type, "Test"), "with the rest of the answer")

# ---- the first who asked goes away: the second still has the answer, from the same work
worked.clear()


async def leave():
    a, b = asyncio.ensure_future(get()), asyncio.ensure_future(get())
    await asyncio.sleep(0.02)
    a.cancel()
    return await b
check(asyncio.run(leave()).income_statement and worked == ["annual"], f"one computation for the one who stayed ({worked})")

# ---- the owner's Refresh and use_cache=False do not use a kept set
worked.clear()


async def forced():
    await get()
    token = rb.FORCE_REFRESH.set(True)
    try:
        await get()
    finally:
        rb.FORCE_REFRESH.reset(token)
    await get(use_cache=False)
asyncio.run(forced())
check(len(worked) == 3, f"Refresh and use_cache=False are worked out anew ({len(worked)})")

# ---- and whoever asks after a Refresh gets what it brought, not the set from before it
worked.clear()


async def after_refresh():
    old = await get()
    for url in store:
        store[url] = {**FACTS, "entityName": "Filed since"}
    token = rb.FORCE_REFRESH.set(True)
    try:
        new = await get()
    finally:
        rb.FORCE_REFRESH.reset(token)
    new.income_statement[0]["mark"] = "mine"
    again = await get()
    return old, again
old, again = asyncio.run(after_refresh())
check(len(worked) == 2 and "mark" not in again.income_statement[0], f"the refreshed set is kept, and each request has records of its own ({len(worked)})")
check((old.entity_name, again.entity_name) == ("Test", "Filed since"), f"the next request gets the refreshed set ({again.entity_name})")

# ---- a failure reaches everyone who asked and is not kept
store.clear(), worked.clear()


async def broken():
    fail[0] = True
    bad = await asyncio.gather(get(), get(), return_exceptions=True)
    fail[0] = False
    return bad, await get()
bad, good = asyncio.run(broken())
check(all(isinstance(e, RuntimeError) for e in bad) and good.income_statement, f"a failure is told to both and the next request asks again ({bad})")

# ---- another AI app has its own: the page never waits for a set such an app is still working on, and takes a finished one
store.clear(), worked.clear(), asked.clear()


async def with_others():
    def asks(pool):
        token = rb.CALLER_POOL.set(pool)
        task = asyncio.ensure_future(get())
        rb.CALLER_POOL.reset(token)
        return task
    theirs = asks("outside")
    await asyncio.sleep(0.02)
    page = await asks("x")
    first = len(asked)
    await theirs
    await asks("outside"), await asks("x")
    return page, first
page, first = asyncio.run(with_others())
check(page.income_statement and first == 2 and len(worked) == 2, f"asked for apart while under way, shared when done ({first}, {worked})")
done("test_sec_statements_once")
