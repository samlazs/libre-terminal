"""Pages of filings fetched once and ahead of need (terminal/composite/equity/filing_pages.py, filed_lines.Filed.begin, ratios._early): the reader gets the same
statements in the same order, no page is asked for twice, a source that fails or goes silent costs one wait and never blanks another. Offline, synthetic filings."""

import contextvars
import threading
import time
from unittest.mock import patch

from _common import check, done, make_tmp_dir

import composite as C
from composite.core import contract
from composite.core.cache import REFRESH_SINCE
from composite.equity import filed_lines as L
from composite.equity import filing_pages as P
from composite.equity import ratios as R

C.CACHE_DIR = make_tmp_dir("pages-")


def err(text, kind, **kw):
    return C.CompositeError(text, kind=kind, **kw)


def raises(fn):
    try:
        return fn(), None
    except C.CompositeError as e:
        return None, e


def side_by_side(*fns):
    out = [None] * len(fns)

    def run(i, fn):
        out[i] = raises(fn)
    ts = [threading.Thread(target=run, args=(i, fn)) for i, fn in enumerate(fns)]
    [t.start() for t in ts]
    [t.join(10) for t in ts]
    return out


# ---------------------------------------------------------------- one fetch for all who ask
asked = []


def page(value, wait=0.1, fail=None):
    def fetch():
        asked.append(value)
        time.sleep(wait)
        if fail:
            raise fail
        return value
    return fetch


got = side_by_side(*[lambda: P.once("a", page("A"))] * 5)
check(got == [("A", None)] * 5 and asked == ["A"], f"five who ask at once share one fetch ({asked})")
check(P.once("a", page("again")) == "A" and len(asked) == 1, "and it is kept for the next")
check(P.once("none", page(None, 0)) is None and P.once("none", page("x", 0)) is None, "no such page is an answer, and kept")
with patch.object(P, "KEEP_S", -1.0):
    check(P.once("a", page("later", 0)) == "later", "not for ever")

asked.clear()
got = side_by_side(*[lambda: P.once("b", page("B", fail=err("HTTP 503", "upstream")))] * 3)
check([str(e) for _, e in got] == ["HTTP 503"] * 3 and len(asked) == 1, "a failure is told to all who waited for it")
check(P.once("b", page("B", 0)) == "B", "and not kept: the next one asks again")

token = contract._DEADLINE.set(time.monotonic() + contract.DEADLINE_RESERVE_S + 0.3)
ctx = contextvars.copy_context()
late = threading.Thread(target=ctx.run, args=(raises, lambda: P.once("c", page("C", 0.3, err("out of time", "timeout")))))
contract._DEADLINE.reset(token)
late.start()
time.sleep(0.1)
check(P.once("c", page("C2", 0)) == "C2", "a view whose own time ran out does not fail another that waited for the same page")
late.join(5)

# ---------------------------------------------------------------- a source that goes silent
P.clear()
asked.clear()
with patch.object(P, "WAITED_S", 0.02):
    for i in range(2):
        raises(lambda i=i: P.once(f"s{i}", page("x", 0.03, err("no answer", "timeout"))))
    P.once("fine", page("fine", 0))
    for i in range(2, 4):
        raises(lambda i=i: P.once(f"s{i}", page("x", 0.03, err("no answer", "timeout"))))
    check(P.once("fine2", page("fine2", 0)) == "fine2", "a page that did not answer now and then stops nothing")
    for i in range(4, 7):
        raises(lambda i=i: P.once(f"s{i}", page("x", 0.03, err("no answer", "timeout"))))
    n = len(asked)
    began = time.monotonic()
    _, e = raises(lambda: P.once("s9", page("x", 5)))
    check(e is not None and C.kind_of(e) == "timeout" and len(asked) == n and time.monotonic() - began < 2, "three in a row did not: the next is refused at once, not waited for")
    check(P.once("fine", page("y", 0)) == "fine", "a page already here still serves")
    P._silent[0] = time.monotonic() - 1
    check(P.once("s9", page("back", 0)) == "back", "asked again after the pause")

# a person who presses refresh is always answered by the SEC itself, and a reset ends the pause
P.clear()
asked.clear()


def pressed(fn):
    """fn() of someone who presses refresh now."""
    time.sleep(0.03)                                # past the last tick of the clock
    token = REFRESH_SINCE.set(time.monotonic_ns())
    time.sleep(0.03)
    try:
        return fn()
    finally:
        REFRESH_SINCE.reset(token)


def silent(n):
    for i in range(3):
        raises(lambda i=i: P.once(f"{n}{i}", page("x", 0.08, err("no answer", "timeout"))))


with patch.object(P, "WAITED_S", 0.02):
    silent("t")
    check(raises(lambda: P.once("auto", page("x", 0)))[1] is not None, "a page that loads by itself waits out the pause")
    check(pressed(lambda: raises(lambda: P.once("other", page("really asked", 0))))[0] == "really asked", "a refresh asks the SEC although it was silent a moment ago")
    n = len(asked)

    def stalled():
        silent("u")
        return len(asked), raises(lambda: P.once("u9", page("x", 0)))[1]
    P.clear()
    silent("t")
    n, e = pressed(stalled)
    check(e is not None and len(asked) == n, "silent again after the click: that click does not wait fifty times")
    held = threading.Event()

    def slow_fail():
        held.set()
        time.sleep(0.2)
        raise err("no answer", "timeout")
    P.clear()
    t = threading.Thread(target=raises, args=(lambda: P.once("shared", slow_fail),))
    t.start()
    held.wait(5)
    check(pressed(lambda: raises(lambda: P.once("shared", page("asked", 0))))[0] == "asked", "nor is it answered by a failure asked for before it")
    t.join(5)
    silent("v")
    C.reset_runtime_caches()
    check(raises(lambda: P.once("after", page("back", 0)))[0] == "back", "a reset of the caches ends the pause")
P.clear()
for i in range(6):
    raises(lambda i=i: P.once(f"q{i}", page("x", 0, err("HTTP 503", "upstream"))))
check(P.once("q9", page("ok", 0)) == "ok", "quick failures do not stop the others")

# ---------------------------------------------------------------- the statements of a company: 6 yearly and 18 quarterly filings, of which the latest 10 and the last before each fiscal year end are read
P.clear()
filings, rows = {}, {"Assets": []}
for y in range(2020, 2026):
    filings[f"0000000001-{y}-10"] = [f"{y + 1}-02-20", "10-K"]
    rows["Assets"].append(["", f"{y}-12-31", 5e9, f"0000000001-{y}-10"])
    for q, (end, filed) in enumerate((("03-31", "05-01"), ("06-30", "08-01"), ("09-30", "11-01"))):
        filings[f"0000000001-{y}-2{q}"] = [f"{y}-{filed}", "10-Q"]
        rows["Assets"].append(["", f"{y}-{end}", 5e9, f"0000000001-{y}-2{q}"])
GOT = {"filings": filings, "rows": rows, "stock": False, "cik": "0000000001", "of": {}}
TITLES = {2: "Consolidated Statements of Income", 3: "Consolidated Statements of Comprehensive Income", 4: "Consolidated Balance Sheets", 5: "Consolidated Balance Sheets (Parenthetical)", 6: "Consolidated Statements of Cash Flows"}
served, busy, most = [], [0], [0]
lock = threading.Lock()


def sec(url):
    with lock:
        served.append(url)
        busy[0] += 1
        most[0] = max(most[0], busy[0])
    time.sleep(0.05)
    with lock:
        busy[0] -= 1
    return url


def sheet(url):
    n = int(url.rsplit("/R", 1)[1][:-4])
    if n not in TITLES:
        raise err("HTTP 404", "not_covered", http_status=404) if n < 9 else err("HTTP 404", "not_covered")
    return {"title": TITLES[n], "columns": [["", "2025-12-31"]], "rows": [[url.split("/")[-2], "", [n]]]}


def read(filed):
    """What a grid asks for, one after the other."""
    out = {}
    for yearly in (True, False):
        for r in filed._latest(yearly):
            for kind in ("income", "balance", "cash"):
                if kind != "cash" or r.yearly:
                    out[(r.accn, kind)] = filed.page(r, kind)
    return out


def reading(with_ahead):
    P.clear()
    C.reset_runtime_caches()
    served.clear()
    most[0] = 0
    C.CACHE_DIR = make_tmp_dir("pages-")
    filed, ahead = L.Filed(GOT), P.Ahead()
    token = P.AHEAD.set(ahead if with_ahead else None)
    began = time.monotonic()
    try:
        if with_ahead:
            filed.begin(ahead, True)
        return read(filed), time.monotonic() - began, list(served), most[0]
    finally:
        P.AHEAD.reset(token)
        ahead.close()


with patch.object(L, "_paced", sec), patch.object(L, "sheet", sheet):
    plain, slow, once_plain, _ = reading(False)
    ahead, fast, once_ahead, together = reading(True)
    check(len(plain) == 6 * 3 + 11 * 2 and all(plain.values()) and ahead == plain, "the same statements, page for page")
    check(len(once_plain) == len(set(once_plain)) and len(once_ahead) == len(set(once_ahead)), f"no page is asked for twice ({len(once_plain)}, {len(once_ahead)})")
    check(together >= 3 and fast < slow * 0.8, f"pages overlap: {fast:.2f} s for {slow:.2f} s one after the other")
    check(set(once_ahead) - set(once_plain) <= {u for u in once_ahead if int(u.rsplit('/R', 1)[1][:-4]) <= 6}, "and only statements of the periods shown are fetched ahead")
    n = len(served)
    again = L.Filed(GOT)
    later = P.Ahead()
    again.begin(later, True)
    time.sleep(0.2)
    later.close()
    check(len(served) == n, "what is on disk is not fetched again")

# the SEC answers no page: what is missing is said once by the reader, and what is fetched ahead says nothing
def broken(url):
    served.append(url)
    raise err("HTTP 503", "upstream")


P.clear()
C.reset_runtime_caches()
C.CACHE_DIR = make_tmp_dir("pages-")
with patch.object(L, "_paced", broken):
    notes, filed, help_ = [], L.Filed(GOT), P.Ahead()
    token = C._PARTIAL_NOTES.set(notes)
    filed.begin(help_, True)
    time.sleep(0.3)
    check(notes == [], "a page fetched ahead that fails is no missing part yet")
    check(filed.page(filed.own["2025-12-31"], "balance") == {} and notes == ["a statement of a filing as filed (SEC EDGAR)"], f"the reader says it ({notes})")
    help_.close()
    C._PARTIAL_NOTES.reset(token)

# ---------------------------------------------------------------- a page that comes with 200 but without its end
WHOLE = """<html><body><table class="report"><tr><th class="tl" colspan="1" rowspan="2"><strong>Consolidated Balance Sheets - USD ($)<br> $ in Millions</strong></th><th class="th">Dec. 31, 2025</th></tr>
<tr class="re"><td class="pl"><a onclick="Show.showAR( this, 'defref_us-gaap_Assets', window );">Total assets</a></td><td class="nump">$ 1,000</td></tr>
<tr class="re"><td class="pl"><a onclick="Show.showAR( this, 'defref_us-gaap_LongTermDebt', window );">Long-term debt</a></td><td class="nump">$ 400</td></tr>
</table></body>
</html>
</TEXT>
</DOCUMENT>
"""
sent = [WHOLE[:WHOLE.index("Long-term debt") - 80]]
P.clear()
C.reset_runtime_caches()
C.CACHE_DIR = make_tmp_dir("pages-")
old = L.Filed(GOT)
latest = old.own["2025-12-31"]
C._write_json(C.CACHE_DIR / f"{C.disk_name('sec_sheet7_', latest.accn + '_balance')}.json", {"t": time.time(), "v": dict(L.sheet(sent[0]), n=2)})      # what release 1.9 made of the same cut
for name, text in (("half a page", sent[0]), ("nothing at all", ""), ("only the last tag is missing", WHOLE[:WHOLE.index("</html>")])):
    sent[0] = text
    P.clear()
    C.reset_runtime_caches()
    with patch.object(L.sec_events, "_get", lambda *_a, **_k: sent[0]):
        notes = []
        token = C._PARTIAL_NOTES.set(notes)
        got = L.Filed(GOT).page(latest, "balance")
        C._PARTIAL_NOTES.reset(token)
        check(got == {} and notes == ["a statement of a filing as filed (SEC EDGAR sent only part of it)"], f"{name}: a failure with its reason ({got}, {notes})")
        check(not P._kept and not list(C.CACHE_DIR.glob("sec_sheet8_*")), f"{name}: kept neither in memory nor on disk")
        sent[0] = WHOLE
        C._backoff.clear()
        got = L.Filed(GOT).page(latest, "balance")
        check([r[1] for r in got.get("rows", ())] == ["us-gaap_Assets", "us-gaap_LongTermDebt"], f"{name}: asked again, the whole page is read, and an older copy without its end is not ({got})")
    [f.unlink() for f in C.CACHE_DIR.glob("sec_sheet8_*")]

# ---------------------------------------------------------------- close(): what has not begun is dropped, no thread stays
base = threading.active_count()
helper, ran = P.Ahead(), []
for i in range(60):
    helper.page(lambda i=i: (time.sleep(0.05), ran.append(i)))
time.sleep(0.08)
helper.close()
helper.page(ran.append, "late")
end = time.monotonic() + 5
while threading.active_count() > base and time.monotonic() < end:
    time.sleep(0.02)
check(len(ran) < 30 and "late" not in ran and threading.active_count() <= base, f"closed: {len(ran)} of 60 ran, no thread is left")

# the company facts, up to 8 MB, are asked for once in a view and not kept after it
helper, asked_facts = P.Ahead(), []


def facts(fail=None):
    asked_facts.append(1)
    time.sleep(0.05)
    if fail:
        raise fail
    return {"facts": 1}


got = side_by_side(*[lambda: helper.once("facts", facts)] * 3)
check(got == [({"facts": 1}, None)] * 3 and len(asked_facts) == 1, "two readers of the company facts, one request")
_, e = raises(lambda: helper.once("other", lambda: facts(err("HTTP 503", "upstream"))))
check(str(e) == "HTTP 503" and helper.once("other", facts) == {"facts": 1}, "a failure is told and asked again")
helper.close()
check(helper.shared == {}, "nothing of it stays after the view")

# ---------------------------------------------------------------- ratios: the sources are asked together, and each fails for itself
import valuation  # noqa: E402

began_, held = {}, threading.Event()


def source(name, fail=None, hold=False, value=None):
    def run(*a, **k):
        began_[name] = a
        if hold:
            held.wait(5)
        if fail:
            raise fail
        return value
    return run


class Filer:
    """What load() gives; begun: with what begin() was called."""

    def __init__(self, files_quarters):
        self.quarters, self.begun = files_quarters, []

    def domestic(self):
        return self.quarters

    def begin(self, _ahead, borrows=None):
        self.begun.append(borrows)


def early(filer, src="auto", sym="ABC"):
    began_.clear()
    held.clear()
    seen = {}

    def grid(sym, period, source_, ask):
        end = time.monotonic() + 1.0
        while time.monotonic() < end and len(began_) < 6:
            time.sleep(0.01)
        seen.update(began_)
        held.set()
        return {"notes": [], "rows": []}
    notes = []
    token = C._PARTIAL_NOTES.set(notes)
    with patch.object(R, "_grid", grid), patch.object(R.F, "statement_set", source("statements", hold=True)), patch.object(R.filed_lines, "load", source("filings", value=filer)), \
            patch.object(valuation, "_profile", source("profile", value={"industry": "Software"})), patch.object(R, "_splits", source("splits", err("down", "upstream"))), \
            patch.object(valuation, "sec_figures", source("figures", err("down", "upstream"))), patch.object(R, "_cross_debt", source("cross", hold=True)), \
            patch.object(R.earnings, "estimates_raw", source("estimates")):
        R.ratios(sym, "annual", src)
    C._PARTIAL_NOTES.reset(token)
    began_.pop("estimates", None)
    seen.pop("estimates", None)
    return set(seen), notes


us, abroad = Filer(True), Filer(False)
got, notes = early(us)
check(us.begun == [None, True], "the pages every grid reads begin before the profile says whether debt counts")
check(got == {"statements", "splits", "profile", "filings", "figures", "cross"}, f"a U.S. company: all of them while the statements are still on their way ({got})")
check(notes == [], "a source that fails before the grid asks for it is not reported by the one that fetched ahead")
check(early(abroad)[0] == {"statements", "splits", "filings"} and abroad.begun == [], "a foreign company, whose statements come from Yahoo Finance: no pages of filings")
check(early(us, "yfinance")[0] == early(us, sym="SAP.DE")[0] == {"statements", "splits"}, "Yahoo Finance chosen, or a listing abroad: nothing is asked at the SEC")

done("test_filing_pages")
