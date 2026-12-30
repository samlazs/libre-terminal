"""The one outbound client (composite/core/http.py fetch + PROVIDERS): policies per provider, 429 cooldowns that send
nothing, Retry-After cap, per-provider concurrency, Google News pacing, no-retry providers, outage gate."""

import contextlib
import threading
import time
import types

from _common import ROOT, check, done
from _fixtures import FakeResponse, fault, no_retry_delays, serve

import composite as C
from composite.core import contract as K
from composite.core import http as H

CLOCK = [1000.0]        # the fake clock fake_clock() gives http.py (and the view deadline in contract.py)


@contextlib.contextmanager
def fake_clock(start: float = 1000.0):
    """http.py and contract.py read CLOCK instead of the real monotonic clock (a sleep advances it), so cooldown,
    outage and deadline values are exact and never depend on how loaded the machine is."""
    CLOCK[0] = start
    fake = types.SimpleNamespace(monotonic=lambda: CLOCK[0], sleep=lambda s: CLOCK.__setitem__(0, CLOCK[0] + max(0.0, s)),
                                 time=time.time)
    saved_h, saved_k = H.time, K.time
    H.time = K.time = fake
    try:
        yield CLOCK
    finally:
        H.time, K.time = saved_h, saved_k

# ---- provider of a URL
for url, want in ((C.V5 + "/equity/price/quote?symbol=AAPL&provider=yfinance", "backend"),
                  (C.V5 + "/economy/gdp/real?provider=oecd&country=japan", "oecd"),
                  (C.V5 + "/oecd/nominal", "oecd"), ("https://sdmx.oecd.org/public/rest/data/x", "oecd"),
                  ("https://api.nasdaq.com/api/calendar/earnings", "nasdaq"), (C.V5 + "/equity/calendar/earnings?provider=nasdaq", "nasdaq"),
                  ("https://fred.stlouisfed.org/graph/fredgraph.csv?id=DGS10", "fred"), ("https://www.multpl.com/s-p-500-pe-ratio/table/by-month", "multpl"),
                  ("https://quote.cnbc.com/quote-html-webservice/restQuote/symbolType/symbol?symbols=US10Y", "cnbc"),
                  ("https://ts-api.cnbc.com/harmony/app/charts/1Y.json?symbol=US10Y", "cnbc"),
                  ("https://search.cnbc.com/rs/search/combinedcms/view.xml?id=1", "default"),
                  ("https://quote.cnbc.com/news", "default"), ("https://ts-api.cnbc.com/other", "default"),
                  ("https://quote.cnbc.com.evil.example/quote-html-webservice/x", "default"),
                  ("https://news.google.com/rss/search?q=x", "google_news"), ("https://www.eia.gov/dnav/pet/hist_xls/WCESTUS1w.xls", "eia"), ("https://api.eia.gov/v2/seriesid/PET.WCESTUS1.W?api_key=x", "eia"),
                  ("https://api.eia.gov.evil.example/v2/", "default"), ("https://www.ecb.europa.eu/rss/press.html", "default"),
                  ("https://apps.fas.usda.gov/psdonline/downloads/psd_grains_pulses_csv.zip", "usda_fas")):
    check(H.provider_of(url) == want, f"provider_of {url[:60]} -> {want}")
FIELDS = {"timeout", "attempts", "retry_on", "max_concurrency", "min_interval", "cooldown_on_429", "down_for", "ua"}
check(all(set(p) - {"backend_gate", "connect"} == FIELDS for p in H.PROVIDERS.values()), "every policy states every field")
check({k: p["connect"] for k, p in H.PROVIDERS.items() if "connect" in p} == {"multpl": 3, "usda_fas": 5},
      "only multpl.com and apps.fas.usda.gov set a short connect timeout")
import news  # noqa: E402
check(H.PROVIDERS["eia"]["ua"].startswith("Python-urllib/") and "LibreTerminal/" in H.PROVIDERS["eia"]["ua"] and news.HOST_UA["www.eia.gov"] == H.PROVIDERS["eia"]["ua"],
      "www.eia.gov is asked under the name it lets in, by cards and news alike")
check(H.PROVIDERS["usda_fas"] == dict(timeout=35, connect=5, attempts=1, retry_on=(), max_concurrency=2, min_interval=0.0,
                                      cooldown_on_429=300, down_for=120, ua=H.DEFAULT_UA),
      "usda_fas policy: bounded single try with 5s connect timeout and 2 min outage gate")
check(K.budget_for("crop_stocks_use") == K.SLOW_BUDGET_S and K.budget_for("crop_balances") == K.SLOW_BUDGET_S,
      "crop_stocks_use and crop_balances get the slow-view budget")
check([k for k, p in H.PROVIDERS.items() if "backend_gate" in p] == ["nasdaq"], "only Nasdaq declares the data service's own gate")
check(H.PROVIDERS["oecd"]["attempts"] == 1 and H.PROVIDERS["nasdaq"]["attempts"] == 1, "OECD and Nasdaq are never retried")
check(429 not in H.PROVIDERS["fred"]["retry_on"] and not any(429 in p["retry_on"] for p in H.PROVIDERS.values()), "no provider retries a 429")
check(H.PROVIDERS["multpl"]["attempts"] == 1 and H.PROVIDERS["multpl"]["down_for"] == 120,
      "multpl: one try, and an unreachable site is skipped for 2 min (a view asks for several series)")
check(H.PROVIDERS["shiller"] == dict(timeout=20, attempts=1, retry_on=(), max_concurrency=1, min_interval=0.0,
                                     cooldown_on_429=300, down_for=120, ua=H.BROWSER_UA),
      f"shiller (multpl.com fallback): one try, one at a time, skipped 2 min when unreachable ({H.PROVIDERS['shiller']})")
check(H.provider_of("https://shillerdata.com/") == "shiller" and H.provider_of("https://www.shillerdata.com/x") == "shiller",
      "provider_of shillerdata.com -> shiller")
check(H.provider_of("https://img1.wsimg.com/blobby/go/x/downloads/ie_data.xls") == "default",
      "the ie_data.xls host itself is generic (multpl.py names provider='shiller' explicitly)")
check(H.provider_of("https://notshillerdata.com.evil.example/") == "default", "only hosts ending in shillerdata.com are shiller")
check(H.provider_of("https://www.multpl.com/x") == "multpl", "multpl.com still maps to multpl")
check(H.PROVIDERS["google_news"]["min_interval"] >= 2.5 and H.PROVIDERS["google_news"]["max_concurrency"] == 1, "Google News: one at a time, 2.5 s apart")
import fred_public as fp  # noqa: E402
check(H.PROVIDERS["fred"]["timeout"] == fp.TIMEOUTS and H.PROVIDERS["fred"]["ua"] == fp.UA and H.PROVIDERS["fred"]["down_for"] == fp.DOWN_FOR,
      "fred policy matches fred_public's documented timeouts, UA and outage window")

# ---- the only socket-opening call in terminal/ is in core/http.py
hits = [f"{p.relative_to(ROOT)}:{n}" for p in (ROOT / "terminal").rglob("*.py") for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1)
        if "urlopen(" in line]
check(hits and all(h.replace("\\", "/").startswith("terminal/composite/core/http.py:") for h in hits), f"urlopen( only in core/http.py ({hits})")

with no_retry_delays(), fake_clock():
    # ---- 429: cooldown honours Retry-After, sends nothing while it lasts, is scoped to the upstream provider
    yf = C.V5 + "/equity/price/quote?symbol=AAPL&provider=yfinance"
    with fault("http429", retry_after=30) as rec:
        for _ in range(3):
            try:
                C.http_json(yf, timeout=5)
            except C.CompositeError as e:
                last = e
        check(rec.calls == 1, f"one 429, then nothing sent during the cooldown ({rec.calls} requests)")
        check(last.kind == "rate_limited" and last.retry_after == 30 and "~" in str(last), f"cooldown answer: rate_limited, 30 s left ({last.retry_after})")
        try:
            C.http_json(C.V5 + "/equity/price/quote?symbol=AAPL&provider=fmp", timeout=5)
        except C.CompositeError:
            pass
        check(rec.calls == 2, "another upstream provider behind the backend is still asked")
    # ---- the data service puts a source's "too many requests" into a 500: held back like the refusal itself, and remembered (cached)
    limited = C.V5 + "/equity/price/historical?symbol=AAPL&provider=tiingo"
    with fault("http5xx", code=500, body={"detail": "Too Many Requests. Rate limited. Try after a while."}) as rec:
        kinds = []
        for i in range(3):
            try:
                C.cached(("wrapped", 1), 60, lambda: C.http_json(limited, timeout=5))
            except C.CompositeError as e:
                kinds.append(e.kind)
        try:
            C.http_json(limited + "&start_date=2026-01-01", timeout=5)
        except C.CompositeError as e:
            kinds.append((e.kind, e.retry_after))
    check(kinds == ["rate_limited"] * 3 + [("rate_limited", 30)] and rec.calls == 1, f"a wrapped 429: asked once, then remembered for every card of that source ({kinds}, {rec.calls} requests)")
    with fault("http5xx", code=500, body={"detail": "Unexpected error at 0x429 while parsing"}) as rec:
        try:
            C.http_json(C.V5 + "/equity/price/historical?symbol=AAPL&provider=intrinio", timeout=5)
        except C.CompositeError as e:
            kinds = [e.kind]
        check(kinds == ["upstream"] and not H._cool.get("backend:intrinio"), f"any other 500 is a fault of the source ({kinds})")
    with fault("http429", retry_after=5000):
        try:
            C.fetch("https://api.nasdaq.com/api/x", parse="json")
        except C.CompositeError:
            pass
        left = H._cool["nasdaq"] - CLOCK[0]
    check(left == 600, f"Retry-After 5000 s is capped at 600 s ({left})")
    with fault("http429"):
        try:
            C.fetch("https://api.nasdaq.com/api/x", parse="json")
        except C.CompositeError:
            pass
        left = H._cool["nasdaq"] - CLOCK[0]
    check(left == 120, f"no Retry-After: the policy's 120 s ({left})")
    with fault("http429", retry_after=30) as rec:
        for u in ("https://a.example.org/x", "https://a.example.org/y", "https://b.example.org/x"):
            try:
                C._download(u, timeout=5)
            except C.CompositeError:
                pass
    check(rec.calls == 2, "unknown hosts cool down one host at a time")

    # ---- no retry for OECD / Nasdaq, direct or through the backend
    for u in (C.V5 + "/economy/gdp/real?provider=oecd", "https://sdmx.oecd.org/public/rest/data/x", C.V5 + "/equity/calendar/earnings?provider=nasdaq",
              "https://api.nasdaq.com/api/x"):
        with fault("http5xx") as rec:
            try:
                C.fetch(u, parse="json")
            except C.CompositeError:
                pass
        check(rec.calls == 1, f"never retried: {u[:50]}")

    # ---- outage gate (fred): after every attempt failed, nothing is sent for down_for seconds
    with fault("timeout") as rec:
        for sid in ("DGS10", "DGS2"):
            try:
                fp.observations(sid)
            except fp.FredPublicError as e:
                err = e
    check(rec.calls == 2 and "did not answer" in str(err) and not err.missing, f"fred: two attempts, then the outage gate ({rec.calls})")
    with fault("http404") as rec:
        try:
            fp.observations("NOSUCH")
        except fp.FredPublicError as e:
            err = e
    check(rec.calls == 1 and err.missing, "fred 404: no such series, one request, no outage gate")

# ---- a timeout cut short by a view's own deadline is not an outage (gatekeeper P1-a). Hand-computed: set_deadline(2.5)
# leaves time_left = 2.5 - DEADLINE_RESERVE_S (1.0) = 1.5 s, so FRED's first attempt gets ~1.49 s instead of its own 15 s;
# that timeout says nothing about FRED, so the next view (FRED healthy) must be answered, not refused for 120 s.
import http.client  # noqa: E402

FRED_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv?id=DGS10"
seen = []


def times_out(req, timeout, context=None):
    seen.append(timeout)
    raise TimeoutError("timed out")


def healthy(req, timeout, context=None):
    seen.append(timeout)
    return FakeResponse(b"DATE,DGS10\n2026-11-24,4.1\n")


def in_view(seconds, fn):
    tok = K.set_deadline(seconds)
    try:
        return fn()
    finally:
        K._DEADLINE.reset(tok)


def outcome(fn):
    try:
        return fn()
    except C.CompositeError as e:
        return e


saved = C._transport
try:
    with no_retry_delays(), fake_clock():
        for pname, url in (("fred", FRED_URL), ("multpl", "https://www.multpl.com/s-p-500-pe-ratio/table/by-month")):
            C.reset_outbound()
            seen.clear()
            C._transport = times_out
            err = outcome(lambda: in_view(2.5, lambda: C.fetch(url, provider=pname, parse="text")))
            check(isinstance(err, C.CompositeError) and err.kind == "timeout" and "time budget" in str(err),
                  f"{pname}: a view-deadline timeout is a timeout naming the budget ({err})")
            check(len(seen) == H.PROVIDERS[pname]["attempts"] and all(t == 1.5 for t in seen),
                  f"{pname}: each attempt got the view's ~1.5 s, not the policy's own timeout ({seen})")
            check(pname not in H._down, f"{pname}: not marked down by a timeout the view cut short")
            seen.clear()
            C._transport = healthy
            got = outcome(lambda: C.fetch(url, provider=pname, parse="text"))
            check(got == "DATE,DGS10\n2026-11-24,4.1\n" and len(seen) == 1, f"{pname}: the next view reaches the source at once ({got!r}, {seen})")
        # the same timeout with the provider's full per-attempt timeouts (15 s, then 25 s) is an outage: 2 attempts, then 120 s down
        C.reset_outbound()
        seen.clear()
        C._transport = times_out
        err = outcome(lambda: C.fetch(FRED_URL, provider="fred", parse="text"))
        check(seen == [15, 25] and err.kind == "timeout" and "time budget" not in str(err), f"fred, no view deadline: 15 s then 25 s ({seen})")
        left = H._down["fred"][0] - CLOCK[0] if "fred" in H._down else 0
        check(left == 120, f"fred: full timeouts mark it down for down_for = 120 s ({left})")
        seen.clear()
        C._transport = healthy
        err = outcome(lambda: C.fetch(FRED_URL, provider="fred", parse="text"))
        check(isinstance(err, C.CompositeError) and err.kind == "upstream" and seen == [], "fred down: refused without a request")

        # ---- a body the source cut off (IncompleteRead) is a network failure under the retry policy, never 'internal' (P2)
        def cut_then_ok(req, timeout, context=None):
            seen.append(timeout)
            if len(seen) == 1:
                raise http.client.IncompleteRead(b"DATE,DG", 40)
            return FakeResponse(b"DATE,DGS10\n2026-11-24,4.1\n")
        C.reset_outbound()
        seen.clear()
        C._transport = cut_then_ok
        got = outcome(lambda: C.fetch(FRED_URL, provider="fred", parse="text"))
        check(got == "DATE,DGS10\n2026-11-24,4.1\n" and seen == [15, 25], f"fred: a cut-off body is retried like a network error ({seen})")
        C.reset_outbound()

        def cut(req, timeout, context=None):
            raise http.client.IncompleteRead(b"<tab", 900)
        C._transport = cut
        err = outcome(lambda: C.fetch("https://www.multpl.com/x", provider="multpl", parse="text"))
        check(isinstance(err, C.CompositeError) and err.kind == "upstream" and err.transient and "cut its answer short" in str(err),
              f"multpl (no retry): a cut-off body is upstream and transient, not internal ({getattr(err, 'kind', err)})")

        # ---- review R5: a URL the client refuses to send (InvalidURL, an HTTPException) is our own error: internal, one
        # call, and FRED is not marked down for other views
        def bad_url(req, timeout, context=None):
            seen.append(timeout)
            raise http.client.InvalidURL("URL can't contain control characters")
        C.reset_outbound()
        seen.clear()
        C._transport = bad_url
        err = outcome(lambda: C.fetch(FRED_URL, provider="fred", parse="text"))
        check(isinstance(err, C.CompositeError) and err.kind == "internal" and len(seen) == 1 and "fred" not in H._down,
              f"fred: InvalidURL is internal, not retried, not an outage ({getattr(err, 'kind', err)}, {seen}, {list(H._down)})")
    # ---- review R3: with the real retry delay (0.4 s) FRED's own budget is 15 + 0.4 + 25 = 40.4 s, so attempt 2 still gets
    # its full 25 s: a real outage is never called "this request's time budget ran out", and _down keeps the outage's text
    # A fake clock for http.py only: each attempt uses up its whole timeout and the pause really passes (15 + 0.4 s), as
    # a real outage does; the old budget (15 + 25 = 40 s) then left attempt 2 only 24.6 s and called it "time budget"
    clock = [1000.0]

    def times_out_slowly(req, timeout, context=None):
        seen.append(round(timeout, 3))
        clock[0] += timeout
        raise TimeoutError("timed out")
    saved_delays, saved_time = H._RETRY_DELAYS, H.time
    try:
        H._RETRY_DELAYS = (0.4,)
        H.time = types.SimpleNamespace(monotonic=lambda: clock[0], sleep=lambda s: clock.__setitem__(0, clock[0] + s))
        C.reset_outbound()
        seen.clear()
        C._transport = times_out_slowly
        err = outcome(lambda: C.fetch(FRED_URL, provider="fred", parse="text"))
        H.time = saved_time
        down_txt = (H._down.get("fred") or (0, ""))[1]
        check(seen == [15, 25] and "time budget" not in str(err) and down_txt == "fred.stlouisfed.org did not answer in time.",
              f"fred, real delays, no view deadline: 15 s then 25 s, an outage said as such ({seen}, {err}, {down_txt!r})")
        # a 503 (outage), then attempt 2 cut by the view's deadline (2.5 - 1.0 reserve = 1.5 s; 0.4 s delay -> ~1.1 s):
        # the view gets the budget message, but FRED is marked down with the 503 that showed the outage
        import urllib.error  # noqa: E402

        def s503_then_slow(req, timeout, context=None):
            seen.append(timeout)
            if len(seen) == 1:
                raise urllib.error.HTTPError(FRED_URL, 503, "Service Unavailable", {}, None)
            raise TimeoutError("timed out")
        C.reset_outbound()
        seen.clear()
        C._transport = s503_then_slow
        err = outcome(lambda: in_view(2.5, lambda: C.fetch(FRED_URL, provider="fred", parse="text")))
        down_txt = (H._down.get("fred") or (0, ""))[1]
        check(len(seen) == 2 and "time budget" in str(err) and down_txt == "fred.stlouisfed.org is not reachable (HTTP Error 503: Service Unavailable).",
              f"fred 503 then a view-cut timeout: _down holds the 503, not the budget text ({seen}, {down_txt!r})")
    finally:
        H._RETRY_DELAYS, H.time = saved_delays, saved_time
finally:
    C._transport = saved
    C.reset_outbound()

# ---- concurrency: 20 fetches to a provider capped at 4 -> at most 4 in flight
state = {"now": 0, "peak": 0}
lock = threading.Lock()
four_in = threading.Event()         # set once 4 are in flight together: the first 4 hold their slot until then, so the
                                    # peak reaches 4 however the threads are scheduled (and a 5th in flight still shows)


def slow(req, timeout, context=None):
    with lock:
        state["now"] += 1
        state["peak"] = max(state["peak"], state["now"])
        if state["now"] >= 4:
            four_in.set()
    four_in.wait(10)
    time.sleep(0.005)
    with lock:
        state["now"] -= 1
    return FakeResponse(b"DATE,DGS10\n2026-01-02,4.18\n")


saved = C._transport
C._transport = slow
C.reset_outbound()
try:
    ts = [threading.Thread(target=lambda: C.fetch("https://fred.stlouisfed.org/graph/fredgraph.csv?id=X", provider="fred", parse="text")) for _ in range(20)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
finally:
    C._transport = saved
check(four_in.is_set() and state["peak"] == 4, f"peak in flight for max_concurrency 4 is 4 ({state['peak']})")

# ---- pacing: one Google News query at a time, min_interval between one's end and the next one's start
spans = []


def timed(req, timeout, context=None):
    t0 = time.monotonic()
    time.sleep(0.02)
    spans.append((t0, time.monotonic()))
    return FakeResponse(b"<rss/>")


saved_gap = H.PROVIDERS["google_news"]["min_interval"]
H.PROVIDERS["google_news"]["min_interval"] = 0.25           # same rule, shorter gap to keep the test quick
C._transport = timed
C.reset_outbound()
try:
    ts = [threading.Thread(target=lambda: C.fetch("https://news.google.com/rss/search?q=x", parse="bytes")) for _ in range(3)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
finally:
    C._transport = saved
    H.PROVIDERS["google_news"]["min_interval"] = saved_gap
    C.reset_outbound()
spans.sort()
gaps = [b[0] - a[1] for a, b in zip(spans, spans[1:])]
check(len(spans) == 3 and all(g >= 0.24 for g in gaps), f"Google News requests spaced by min_interval ({[round(g, 3) for g in gaps]})")

# ---- pacing survives a sleep that wakes early (Windows): the wait is re-checked until min_interval has really passed.
# Fake clock: each sleep of s > 0.01 s advances it by only s / 2; a single sleep would start the next query 1.25 s early
starts, naps = [], []


def stamp(req, timeout, context=None):
    starts.append(CLOCK[0])
    return FakeResponse(b"<rss/>")


C._transport = stamp
C.reset_outbound()
try:
    with fake_clock():
        H.time.sleep = lambda s: (naps.append(s), CLOCK.__setitem__(0, CLOCK[0] + (s / 2 if s > 0.01 else s)))
        for _ in range(2):
            C.fetch("https://news.google.com/rss/search?q=x", parse="bytes")
finally:
    C._transport = saved
    C.reset_outbound()
gap = H.PROVIDERS["google_news"]["min_interval"]
check(len(starts) == 2 and starts[1] - starts[0] >= gap and len(naps) > 1 and naps[0] == gap,
      f"pacing waits the full {gap} s despite early wakeups ({starts}, {len(naps)} sleeps)")

# ---- the modules that used to open their own connections go through fetch (UA and parse mode from the policy)
with serve({r"fred\.stlouisfed\.org": "DATE,DGS10\n2026-01-02,4.18\n2026-01-05,.\n", r"multpl\.com": "<table></table>",
            r"banks\.data\.fdic\.gov": {"data": [{"data": {"NAME": "X"}}]}, r"news\.google\.com": "<rss/>"}) as rec:
    rows = fp.observations("DGS10")
    import banks  # noqa: E402
    import multpl  # noqa: E402
    import news  # noqa: E402
    out = banks._fdic("/failures", limit=1)
    try:
        multpl.fetch_series("pe_month")
    except C.CompositeError as e:
        merr = e
    news._get("https://news.google.com/rss/search?q=x", gnews=True)
check(rows == [("2026-01-02", 4.18), ("2026-01-05", None)], "fred_public through fetch parses the CSV")
check(out == [{"NAME": "X"}], "banks through fetch(parse='json')")
check("no table rows" in str(merr) and merr.kind == "upstream", "multpl through fetch: an empty table is an upstream error")
check(sum("fred" in u for u in rec.urls) == 1 and sum("multpl" in u for u in rec.urls) == 1 and sum("news.google" in u for u in rec.urls) == 1,
      "each module made exactly one request through the seam")

# ---- direct api.nasdaq.com calls carry Accept-Language (Akamai tarpits urllib requests without it); local V5 calls do not
seen_hdrs = []
saved_t = C._transport


def cap_hdrs(req, timeout, context=None):
    seen_hdrs.append((req.full_url, dict(req.header_items())))
    return FakeResponse(b'{"data": {}}')


C._transport = cap_hdrs
C.reset_outbound()
try:
    C.fetch("https://api.nasdaq.com/api/analyst/AAPL/earnings-forecast", provider="nasdaq", parse="json")
    C.fetch("https://api.nasdaq.com/api/analyst/AAPL/earnings-forecast", provider="nasdaq", parse="json",
            headers={"Accept-Language": "en-CA"})
    C.fetch(C.V5 + "/equity/calendar/earnings?provider=nasdaq", parse="json")
finally:
    C._transport = saved_t
    C.reset_outbound()
check(seen_hdrs[0][1].get("Accept-language") == "en-US,en;q=0.9" and seen_hdrs[0][1].get("User-agent") == "openbb-terminal-ui",
      f"direct Nasdaq fetch sends Accept-Language + stable UA ({seen_hdrs[0][1]})")
check(seen_hdrs[1][1].get("Accept-language") == "en-CA", f"caller Accept-Language overrides default ({seen_hdrs[1][1]})")
check("Accept-language" not in seen_hdrs[2][1], f"local backend Nasdaq call omits Accept-Language ({seen_hdrs[2][1]})")

done("test_http")
