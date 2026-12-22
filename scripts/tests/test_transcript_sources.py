"""Where earnings call transcripts come from (terminal/composite/equity/transcript_sources.py), offline: Yahoo's session, the calls saved
here and their limit, and byte ranges of the archive's Parquet file."""

import json
import os
import re
import sys
import threading
import time
import types
import urllib.error
from pathlib import Path
from unittest.mock import patch

from _common import check, done, make_tmp_dir
from _fixtures import FakeResponse, _http_error
from _transcripts import FILE, GOOD, LISTS, LONG, NEWEST, SHA, call, fresh, hugging, offline, parquet, ranges, state, ts

import composite as C
import local_paths
from composite.core import contract as K, http as H
from composite.equity import transcript_sources as S


def fails(kind, what, fn, *a, word=""):
    try:
        fn(*a)
    except C.CompositeError as e:
        check(K.kind_of(e) == kind and word in str(e), f"{what}: {kind} ({K.kind_of(e)}: {e})")
        return
    check(False, f"{what}: answered instead of {kind}")


tmp = make_tmp_dir()
with offline(tmp):
    # ============================================================ Yahoo: the list, the newest call, what is kept of it
    listed = S.yahoo_calls("AAPL")
    check([(c["label"], c["date"], c["kind"]) for c in listed] == [("2026Q4", "2026-11-02", ""), ("2026Q3", "2026-07-30", ""), ("2026Q2", "2026-04-30", "")] and
          [c["kind"] for c in S.yahoo_calls("MU")][:2] == ["Post Call", ""], "newest first, with the words that tell two calls of a day apart")
    rec = S.yahoo_text("AAPL", listed[0])
    check(rec["parts"][1] == ["Ada Chief", "CEO", "Testco", 61.5, LONG] and rec["parts"][0][:3] == ["Olga Operator", None, None] and len(rec["parts"]) == 5, "speaker, role, company, second, words")
    check(S.yahoo_text("AAPL", listed[1]) is None, "one paragraph of an older call (isLatest false) is no transcript")
    files = list(tmp.glob("*"))
    check([f.name.startswith("ycall_AAPL_") and f.name.endswith("_702.json") for f in files] == [True], f"one flat file, none for the older call ({files})")
    kept = files[0].read_text(encoding="utf-8")
    check("confidence" not in kept and "words" not in kept and len(kept) < 5000 and LONG in kept, "the words, not their timings")
    check(S.saved("AAPL")[702]["parts"] == rec["parts"] and S.saved("AAP") == {} and S.saved("SAP.DE") == {}, "found again under its own symbol only")
    S.yahoo_text("AAPL", {**listed[0], "id": 9999, "updated": listed[0]["updated"] + 1})
    check(S.saved("AAPL")[702]["ids"] == [7020, 9999] and S.saved("AAPL")[702]["id"] == 9999, "a call given again under a new number keeps the first, the one the archive has")
    files[0].write_text(kept.replace('"version": 1', '"version": 2'), encoding="utf-8")
    check(S.saved("AAPL") == {}, "another version is not read")
    LISTS["AAPL"].insert(0, call(990, "2027Q1", "2027-01-28"))
    C._cache.clear()
    check(S.yahoo_calls("AAPL")[0]["event"] == 702, "a call still to come is left out")
    del LISTS["AAPL"][0]
    NEWEST["AAPL"] = 658
    fresh()
    check(S.yahoo_text("AAPL", listed[0]) is None, "Yahoo's own word on which call is given in full, not its place in the list")
    NEWEST["AAPL"] = 702
    check(S.yahoo_calls("BRK-B") == [] and S.yahoo_calls("NOPE") == [] and S.company("BRK-B")["name"] == "The Testco Company", "no calls listed is an answer, not a failure")
    check(S._day(ts("2026-11-03", 1), "America/New_York") == "2026-11-02" and S._day(ts("2026-11-04", 23), "Asia/Tokyo") == "2026-11-05" and S._day(ts("2026-11-04", 23), "Nowhere") == "2026-11-04", "the day at the exchange")

    # ============================================================ Yahoo's session
    fresh()
    state["crumb"] = "firstCRUMB"
    S.yahoo_calls("AAPL")
    state["crumb"] = "otherCRUMB"
    C._cache.clear()
    state["asked"].clear()
    check(len(S.yahoo_calls("AAPL")) == 3 and state["asked"].count("/v1/test/getcrumb") == 1, "a refused crumb is renewed once")
    fresh()
    state["fail"] = lambda url: _http_error(url, 429, "", {"Retry-After": "120"})
    fails("rate_limited", "429", S.yahoo_calls, "SAP.DE")
    check(len(state["asked"]) == 1, "no second page after a 429")
    fails("rate_limited", "429 again", S.yahoo_calls, "AAPL")
    check(len(state["asked"]) == 1, "after a 429 no company asks Yahoo again")
    fresh()
    state["fail"] = lambda url: TimeoutError("timed out")
    with patch.object(H, "_RETRY_DELAYS", (0,)):
        fails("timeout", "a silent Yahoo", S.yahoo_calls, "AAPL")
    check(state["asked"] == ["/", "/"], "one page, tried twice: the card's time is for the archive")

    # answers of another shape are failures, never "this company has no calls"
    calls_page, quote = "/v10/finance/quoteSummary/AAPL", {"symbol": "AAPL", "longName": "Testco", "quartrId": "q-AAPL"}
    for path, answer in (("/v7/finance/quote", {}), ("/v7/finance/quote", {"quoteResponse": {"result": None, "error": "busy"}}), ("/v7/finance/quote", {"quoteResponse": {"result": ["x"]}}),
                         (calls_page, {"quoteSummary": {"result": None}}), (calls_page, {"quoteSummary": {"result": [{"earningsCallTranscripts": {"transcripts": ["x"]}}]}}),
                         (calls_page, {"quoteSummary": {"result": [{"earningsCallTranscripts": {"transcripts": [{**LISTS["AAPL"][0], "date": {"raw": 1}}]}}]}}),
                         ("/xhr/transcript", {"transcriptMetadata": ["x"]})):
        fresh()
        state["answers"][path] = answer
        fails("upstream", f"{path} {str(answer)[:60]}", S.sure, lambda: S.yahoo_text("AAPL", S.yahoo_calls("AAPL")[0]))
    fresh()
    state["answers"][calls_page] = {"quoteSummary": {"result": [{"earningsCallTranscripts": {"transcripts": [{**LISTS["AAPL"][0], "eventType": "Conference"}]}}]}}
    check(S.yahoo_calls("AAPL") == [], "a company with other events only")

    # ============================================================ the archive: the part of the file asked for and no more
    fresh()
    calls = S.archive_calls("AAPL")
    check([c["date"] for c in calls] == ["2006-01-18", "2006-04-19", "2006-07-19", "2026-04-28", "2026-07-30", "2026-11-02"] and calls[-1] == {"label": "2026Q4", "date": "2026-11-02", "id": 6}, "a ticker's calls from every row group that holds it")
    check(S.archive_calls("A") == [{"label": "2026Q1", "date": "2026-02-01", "id": 1}] and S.archive_calls("AAP") == [] and S.archive_calls("ZZZ") == [], "its own, never a neighbour's")
    n = len(ranges)
    turns = S.archive_text("AAPL", "2026-07-30")
    check([w for w, _ in turns] == ["Operator", "Ada Chief", "Ada Chief", "Ann Question"], "empty turns, AI Insights and advertising left out")
    S.archive_text("AAPL", "2026-07-30")
    check(n < len(ranges) <= n + 5 and all(b - a < len(FILE) for a, b in ranges), f"by ranges, kept on disk ({len(ranges) - n} ranges)")
    check(S.archive_text("AAPL", "2026-07-29") == [], "no call on that day")
    check(not any(local_paths._is_protected_cache(f) for f in tmp.glob("dbcall_*")) and list(tmp.glob("dbcall_*")), "the archive's files can go")
    for what, answer in (("a server that ignores Range", lambda raw, a, b: FakeResponse(raw, 200)),
                         ("another part", lambda raw, a, b: FakeResponse(raw[a:b + 1], 206, {"Content-Range": f"bytes {a + 1}-{b + 1}/{len(raw)}"})),
                         ("no Content-Range", lambda raw, a, b: FakeResponse(raw[a:b + 1], 206)),
                         ("more than asked", lambda raw, a, b: FakeResponse(raw + raw, 206, {"Content-Range": f"bytes {a}-{b}/{len(raw)}"})),
                         ("cut short", lambda raw, a, b: FakeResponse(raw[a:b], 206, {"Content-Range": f"bytes {a}-{b}/{len(raw)}", "Content-Length": b - a + 1})),
                         ("not Parquet", lambda raw, a, b: FakeResponse(b"\0" * (b - a + 1), 206, {"Content-Range": f"bytes {a}-{b}/{len(raw)}"})),
                         ("gone", lambda raw, a, b: (_ for _ in ()).throw(_http_error("https://huggingface.co/x", 404, "")))):
        fresh()
        with hugging(answer=answer), patch.object(H, "_RETRY_DELAYS", (0,)):
            fails("upstream", what, S.sure, S.archive_calls, "ZZ")
        check(not list(tmp.glob("dbcall_*")), f"{what}: nothing saved")
    fresh()
    many = parquet([(f"S{i:04}", 2026, 1, "2026-02-01", i, GOOD[:1]) for i in range(400)])
    with patch.object(S, "TAIL", 1000), hugging(raw=many):
        check(len(S.archive_calls("S0399")) == 1 and ranges[0][1] - ranges[0][0] == 999 and ranges[1][1] == len(many) - 1 and ranges[1][1] - ranges[1][0] > 65536, "a footer longer than the end first read is asked for whole")
    fresh()
    with patch.object(S, "RANGE_MAX", 100):
        fails("upstream", "a part over the limit", S.archive_calls, "ZZ")
    check(ranges == [], "is never asked for")
    fresh()
    with hugging(raw=parquet([("ZZ", 2026, 4, "2026-12-20", 4, GOOD)], ["report_date", "fiscal_year", "fiscal_quarter", "transcripts_id", "transcripts", "symbol"])):
        check(len(S.archive_calls("ZZ")) == 1 and len(S.archive_text("ZZ", "2026-12-20")) == 4, "columns in another order")
    # a row still to be filled is asked for again
    fresh()
    with hugging(raw=parquet([("ZZ", 2026, 4, "2026-12-20", 4, [("Unknown", "Executives")])])):
        check(S.archive_text("ZZ", "2026-12-20") == [["Unknown", "Executives"]], "a row of one word")
    stub = next(tmp.glob("dbcall_ZZ_*_2026-12-20.json"))
    kept = json.loads(stub.read_text(encoding="utf-8"))
    stub.write_text(json.dumps({**kept, "t": kept["t"] - 7 * 3600}), encoding="utf-8")
    C.reset_runtime_caches()
    with hugging(sha="c" * 40, raw=parquet([("ZZ", 2026, 4, "2026-12-20", 4, GOOD)])):
        check(len(S.archive_text("ZZ", "2026-12-20")) == 4, "read again after six hours")
    # a new commit: the new file's own footer, never the old one's
    fresh()
    S.archive_calls("ZZ")
    fresh()
    with hugging(sha="b" * 40, raw=parquet([("ZZ", 2026, 4, "2026-12-20", 4, GOOD)])):
        check(S.archive_calls("ZZ")[-1]["date"] == "2026-12-20", "the day's rewrite")

# ================================================================ http.fetch: a limit on the size, one status only
whole = FakeResponse(b"y" * 1000, 200)
whole.read = lambda *a: check(False, "a byte of it was read")
with patch.object(C, "_transport", lambda *a: whole):
    fails("upstream", "HTTP 200 for a range", lambda: H.fetch("https://example.org/x", status=206, max_bytes=10), word="206")
for body, head in ((b"z" * 11, {}), (b"", {"Content-Length": 11})):
    with patch.object(C, "_transport", lambda *a, body=body, head=head: FakeResponse(body, 200, head)):
        fails("upstream", "a body over the limit", lambda: H.fetch("https://example.org/x", max_bytes=10), word="more than the 10 bytes")
with patch.object(C, "_transport", lambda *a: FakeResponse(b"z" * 10, 200, {"Content-Length": 10})):
    check(H.fetch("https://example.org/x", max_bytes=10) == b"z" * 10 and H.fetch("https://example.org/x") == b"z" * 10, "a body at the limit")

# ================================================================ curl_cffi, and only here
curl = types.SimpleNamespace(exceptions=types.SimpleNamespace(Timeout=type("Timeout", (OSError,), {}), RequestException=type("RequestException", (OSError,), {})))
given, made, closed, read = [], [], [], []


class Session:
    def __init__(self, impersonate):
        made.append(impersonate)

    def get(self, url, timeout, stream):
        check(stream is True, "read as it comes")
        answer = given[0](url) if callable(given[0]) else given[0]
        if isinstance(answer, Exception):
            raise answer
        status, chunks = answer if isinstance(answer, tuple) else (answer, [b"{", b"}"])
        return types.SimpleNamespace(status_code=status, iter_content=lambda: map(taken, chunks), headers={"Retry-After": "7"}, close=lambda: closed.append(1))


def taken(chunk):
    read.append(len(chunk))
    return chunk


curl.Session = Session
req = types.SimpleNamespace(full_url="https://finance.yahoo.com/xhr/transcript?crumb=x")
S._yahoo.clear()
with patch.dict(sys.modules, {"curl_cffi": types.SimpleNamespace(requests=curl)}):
    for answer, want in ((200, None), (429, urllib.error.HTTPError), (curl.exceptions.Timeout("slow"), TimeoutError), (curl.exceptions.RequestException("no"), urllib.error.URLError)):
        given[:] = [answer]
        try:
            check(S._yahoo_open(req, 5).read() == b"{}" and want is None, "a body")
        except (TimeoutError, urllib.error.URLError) as e:
            check(type(e) is want and (answer != 429 or e.headers.get("Retry-After") == "7"), f"{answer!r} as {want}")
check(made == ["chrome"] and len(closed) == 2, f"one session, every answer closed ({made}, {len(closed)})")
# no more than the limit is read
read.clear()
given[:] = [(200, [b"x" * 1024 * 1024] * 50)]
with patch.dict(sys.modules, {"curl_cffi": types.SimpleNamespace(requests=curl)}):
    fails("upstream", "a page of 50 MB", S._yahoo_fetch, S.XHR, word="more than the")
check(sum(read) <= S.YAHOO_MAX + 1024 * 1024, f"stopped at the limit ({sum(read):,})")


# many cards when the crumb is refused and the first cookie page is down: renewing it must not wait for places held by those who wait for it
def site(url):
    time.sleep(0.02)
    if "fc.yahoo.com" in url:
        return curl.exceptions.RequestException("refused")
    if "getcrumb" in url:
        return 200, [f"crumb{len(made)}".encode()]
    return (200, [b'{"ok": 1}']) if "www.yahoo.com" in url or f"crumb=crumb{want}" in url else 401


C.reset_runtime_caches()
S._yahoo.clear()
S._yahoo.update(crumb="old", session=Session("chrome"))
want, given[:], got = len(made) + 1, [site], []
with patch.dict(sys.modules, {"curl_cffi": types.SimpleNamespace(requests=curl)}), patch.object(H, "_RETRY_DELAYS", (0.05,)):
    cards = [threading.Thread(target=lambda: got.append(S._ask(S.XHR)), daemon=True) for _ in range(6)]
    start = time.monotonic()
    for t in cards:
        t.start()
    for t in cards:
        t.join(max(0.0, start + 8 - time.monotonic()))
check(got == [{"ok": 1}] * 6 and time.monotonic() - start < 5, f"six requests, one renewal ({len(got)} answered in {time.monotonic() - start:.1f} s)")
S._yahoo.clear()
with patch.dict(sys.modules, {"curl_cffi": None}):
    fails("unavailable", "curl_cffi not installed", S._yahoo_open, req, 5)
check(not re.search(r"import yfinance|yf\.|_transport\(", Path(S.__file__).read_text(encoding="utf-8")), "never through yfinance's own session")

# ================================================================ the saved calls have a limit of their own
root = make_tmp_dir()
for name, age in (("ycall_A_1.json", 90), ("ycall_B_2.json", 60), ("ycall_C_3.json", 1), ("dbcall_A.json", 2)):
    (root / name).write_bytes(b"x" * 400)
    os.utime(root / name, (time.time() - age * 86400,) * 2)
with patch.multiple(local_paths, CACHE_DIR=root, LOGS_DIR=root / "l", STATE_DIR=root / "s", RUN_DIR=root / "r", LOCAL=root):
    check(local_paths.prune_local(max_cache_mb=1300 / 1024 / 1024) == 1 and sorted(p.name for p in root.iterdir()) == ["ycall_A_1.json", "ycall_B_2.json", "ycall_C_3.json"], "neither the 30 days nor the size of the cache removes a saved call")
    check(local_paths.prune_calls(900 / 1024 / 1024) == 1 and not (root / "ycall_A_1.json").exists(), "their own limit removes the oldest")
    with patch.object(local_paths, "prune_calls", lambda: 5):
        check(local_paths.prune_local() == 5, "on every cleaning")
check(local_paths.MAX_CALLS_MB == 25.0 and local_paths.CALLS_CACHE in local_paths.PROTECTED_CACHE and local_paths.prune_local.__defaults__[-1] == 250.0, "25 MB of 250")

check(H.provider_of(S.XHR + "?eventId=1") == S.YAHOO and H.provider_of("https://finance.yahoo.com/quote/AAPL") == "default" and
      H.provider_of(f"{S.PAGE}/resolve/{SHA}/{S.FILE}") == "hf_defeatbeta" and H.provider_of("https://huggingface.co/datasets/other/x/resolve/main/y") == "default", "policies for these paths only")
check(H.PROVIDERS[S.YAHOO]["max_concurrency"] == 2 and H.PROVIDERS[S.YAHOO]["cooldown_on_429"] == 300 and H.PROVIDERS["hf_defeatbeta"]["max_concurrency"] == 2, "two at a time, a pause after a 429")
check(json.dumps(LISTS).count("Earnings call") == 8, "the fixtures were put back")
done("test_transcript_sources")
