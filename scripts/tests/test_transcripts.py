"""Earnings call transcripts (terminal/composite/equity/transcripts.py), offline: Yahoo answers written by hand behind the
module's own opener, the archive as a small Parquet file served by byte ranges. Every word of the calls is made up."""

import datetime as dt
import json
import urllib.error

from _common import check, check_as_of, covered, done, make_tmp_dir
from _fixtures import _http_error
from _transcripts import FILE, FULL, GOOD, LISTS, NAMES, NEWEST, LONG, call, fresh, hugging, offline, parquet, ranges, spoken, state

import composite as C
import local_paths
import mcp_server
import xwidgets
from ai import datasets, tools
from composite.core import contract as K
from composite.equity import transcripts as T


def view(**p):
    return C.dispatch("earnings_transcript", p)


def fails(kind, word="", **p):
    try:
        view(**p)
    except C.CompositeError as e:
        check(K.kind_of(e) == kind and word in str(e), f"{p}: {kind} ({K.kind_of(e)}: {e})")
        return
    check(False, f"{p}: answered instead of {kind}")


tmp = make_tmp_dir()
with offline(tmp):
    # ============================================================ Yahoo's newest call
    out = view(symbol="AAPL")
    check_as_of("earnings_transcript", out, "2026-11-02", "the newest call")
    covered("earnings_transcript", "us", out)
    rows = out["results"]
    check([r["turn"] for r in rows] == [1, 2, 2, 2, 2, 2, 3, 4], f"a turn is a change of speaker ({[r['turn'] for r in rows]})")
    check(all(len(r["speech"]) <= T.SPEECH_MAX and "text" not in r for r in rows) and " ".join(r["speech"] for r in rows) == " ".join(p["text"] for p in FULL),
          "every word, in pieces of at most 1,000 characters, in a column the AI tools do not cut")
    said = [r for r in rows if r["speaker"] == "Ada Chief" and r["section"] == T.PREPARED]
    check(all(r["speech"].endswith(".") for r in said) and [r["at"] for r in said][:2] == ["0:01:01", None] and said[0]["role"] == "CEO" and said[0]["company"] == "Testco", "cut at sentences; the time on the first piece")
    check([r["section"] for r in rows if r["at"] in ("0:00:00", "0:03:20", "1:02:05", "1:02:11")] == [T.PREPARED, T.PREPARED, T.QA, T.QA], "questions announced for later do not open them")
    check([s["name"] for s in out["sources"]] == ["Yahoo Finance"] and out["sources"][0]["url"].endswith("/702.html") and out["call"]["from"] == "yahoo", "credited to Yahoo alone")
    check(out["quarters"] == ["2026Q4 2026-11-02", "2026Q3 2026-07-30", "2026Q2 2026-04-30", "2006Q3 2006-07-19", "2006Q2 2006-04-19", "2006Q1 2006-01-18"] and out["quarters_missing"] == [],
          f"Yahoo's calls and the archive's joined within three days: 28 and 30 April are one ({out['quarters']})")
    check(out["status"] == "ok" and out["company"] == "The Testco Company", "whole")
    check(out["notes"][0] == "Q4 FY2026 call of 2026-11-02. The report before it: 2026Q3 2026-07-30.", f"which call, and the one before ({out['notes'][0]})")
    before = view(symbol="AAPL", report="previous")
    check(before["as_of"] == "2026-07-30" and before["notes"][0].endswith("The report before it: 2026Q2 2026-04-30.") and before["call"]["from"] == "archive", "the previous report")

    # saved without the word timings, in a protected file
    files = list(tmp.glob("ycall_*.json"))
    check([f.name.startswith("ycall_AAPL_") and f.name.endswith("_702.json") for f in files] == [True], f"one flat file ({files})")
    kept = files[0].read_text(encoding="utf-8")
    check("confidence" not in kept and "words" not in kept and len(kept) < 5000 and LONG in kept, "the words, not their timings")
    n = state["asked"].count("/xhr/transcript")
    fresh(files=False)
    again = view(symbol="AAPL")
    check(again["results"] == rows and "/xhr/transcript" not in state["asked"] and n == 1, "read once")
    LISTS["AAPL"][0]["updated"] += 60
    fresh(files=False)
    view(symbol="AAPL")
    check(state["asked"].count("/xhr/transcript") == 1, "asked again when Yahoo corrected it")

    # ============================================================ a listing outside the U.S., and what is kept when its next call is out
    out = view(symbol="SAP.DE")
    check_as_of("earnings_transcript", out, "2026-10-21", "SAP in Frankfurt")
    covered("earnings_transcript", "eur", out)
    check(out["quarters"] == ["2026Q3 2026-10-21"] and out["quarters_missing"] == ["2026Q2 2026-07-23"] and [x["name"] for x in out["listen"]] == ["Yahoo Finance"], "earlier calls are listed as missing")
    gap = view(symbol="SAP.DE", report="2026Q2")
    check(gap["results"] == [] and gap["as_of_na"] and gap == view(symbol="SAP.DE", report="previous") and "SAP for SAP.DE" in gap["notes"][0] and gap["call"]["from"] is None and K.violations(gap) == [], "a gap says why, with the list to choose from")
    LISTS["SAP.DE"].insert(0, call(780, "2026Q4", "2026-12-20"))
    NEWEST["SAP.DE"] = 780
    fresh(files=False)
    old = view(symbol="SAP.DE", report="2026-10-22")
    check(old["results"] == out["results"] and "Saved on this computer on 2026-12-22" in old["notes"][1] and old["as_of"] == "2026-10-21", "the call Yahoo no longer gives is still here")
    check(view(symbol="SAP.DE")["as_of"] == "2026-12-20" and len(list(tmp.glob("ycall_SAP_DE_*"))) == 2, "beside the new one, saved too")
    state["fail"] = lambda url: urllib.error.URLError("refused")
    fresh(files=False)
    state["fail"] = lambda url: urllib.error.URLError("refused")
    down = view(symbol="SAP.DE", report="2026Q3")
    check(down["results"] == out["results"] and down["status"] == "partial", "and when Yahoo is down")
    fails("upstream", symbol="7203.T")

    # ============================================================ two calls on one day
    fresh()
    out = view(symbol="MU")
    check(out["call"]["key"] == "2027Q1 2026-12-17 Post Call" and "Yahoo Finance lists another call of 2026-12-17, Q1 FY2027, and gives its text to subscribers only" in out["notes"][1], f"the call that can be read, the other said ({out['notes']})")
    check("2027Q1 2026-12-17" in out["quarters_missing"] and view(symbol="MU", report="2027Q1 2026-12-17")["results"] == [], "a stub of one paragraph is never shown")
    check(not list(tmp.glob("ycall_*_760.json")), "nor saved")
    old = view(symbol="MU", report="2026-09-30")
    check(old["call"]["title"] == "Q4 FY2026 (post-earnings call)" and old["call"]["from"] == "archive", "the archive's own words say which call it holds")

    # ============================================================ the archive
    fresh()
    out = view(symbol="AAPL", report="2026-07-31")
    check_as_of("earnings_transcript", out, "2026-07-30", "report the day after the call")
    rows = out["results"]
    check(list(rows[0]) == ["turn", "section", "speaker", "speech"] and [s["name"] for s in out["sources"]] == ["DefeatBeta"], "no role, company or time on an archive row, and only DefeatBeta credited")
    check({r["speaker"] for r in rows} == {"Operator", "Ada Chief", "Ann Question"}, "empty turns, AI Insights and advertising left out")
    check([r["section"] for r in rows][-2:] == [T.PREPARED, T.QA] and max(len(r["speech"]) for r in rows) <= 1000, "the questions start after the words that open them")
    check(len(ranges) and all(b - a < len(FILE) for a, b in ranges) and view(symbol="AAPL", report="Q3 FY2026")["results"] == rows, "read by ranges; the same call by its quarter")
    n = len(ranges)
    view(symbol="AAPL", report="2026-07-30")
    check(len(ranges) == n and list(tmp.glob("dbcall_AAPL_*_2026-07-30.json")), "kept on disk")
    check(not any(local_paths._is_protected_cache(f) for f in tmp.glob("dbcall_*")) and all(local_paths._is_protected_cache(f) for f in tmp.glob("ycall_*")), "the archive's files can go, Yahoo's calls cannot")
    old = view(symbol="AAPL", report="2006Q1")
    check([(r["section"], r["speaker"], r["speech"][:40]) for r in old["results"]][:2] == [(T.PEOPLE, "Executives", "Ada Chief - CEO; Bo Money - CFO"), (T.QA, "Ann Question", "It\u2019s good \u2013 is it?")] and
          old["results"][2]["speaker"] == "Ada Chief", f"an older transcript: who took part, Q and A marks, lost punctuation ({old['results'][:3]})")
    check("not named anywhere in this transcript" in view(symbol="AAPL", report="2006-07-19")["notes"][1], "another company's call filed under the ticker is said")
    check([r["turn"] for r in view(symbol="AAPL", report="2006-07-19")["results"]] == [1, 2, 3], "speakers without a name are never joined")
    empty = view(symbol="AAPL", report="2006Q2")
    check(empty["results"] == [] and "2006Q2 2006-04-19" in empty["quarters_missing"], "a row of one word is a gap")
    check(view(symbol="AAPL", report="2015-01-01")["results"] == [] and view(symbol="AAPL", report="2015-01-01").get("call") is None, "a day without a call")

    # ============================================================ sources one by one, nothing found, odd input
    check(view(symbol="AAPL", source="archive")["call"]["from"] == "archive" and view(symbol="AAPL", source="archive")["as_of"] == "2026-11-02", "the archive alone")
    fresh()
    view(symbol="AAPL", source="archive")
    check(state["asked"] == [], "Yahoo switched off is not asked")
    fresh()
    check(len(view(symbol="AAPL", source="yahoo")["quarters_missing"]) == 2 and ranges == [], "nor is the archive")
    fresh()
    fails("not_covered", "BRK-B", symbol="BRK-B")
    fails("not_covered", symbol="NOPE")
    fails("not_covered", symbol="SAP.DE", source="archive")
    fails("input", symbol="AAPL", report="soon")
    fails("input", symbol="AAPL", source="ftp")
    check([s["name"] for s in C.static_sources("earnings_transcript", {"symbol": "AAPL"})] == ["Yahoo Finance", "DefeatBeta"] and
          [s["name"] for s in C.static_sources("earnings_transcript", {"source": "archive"})] == ["DefeatBeta"], "sources before the answer")
    check(view(symbol="OLD")["as_of"] == "2026-11-05", "a company Yahoo lists no call for, in the archive")

    # ============================================================ gaps and failures, each said as what it is
    ada = [(w, s.replace("Testco", "McTest\u2019s")) for w, s in GOOD]
    rows = [("AAPL", 2026, 3, "2026-07-30", 5, ada), ("AAPL", 2026, 4, "2026-11-02", 6, [("Unknown", "Executives")]), ("BF-B", 2026, 2, "2026-12-03", 7, GOOD)]
    fresh()
    with hugging(raw=parquet(rows)):
        out = view(symbol="AAPL", source="archive")
        check(out["as_of"] == "2026-07-30" and "2026Q4 2026-11-02" in out["quarters_missing"] and "has no text yet" in out["notes"][1], "a newest row of one word gives way to the call before")
        check(view(symbol="AAPL", source="archive", report="2026Q4")["results"] == [], "unless that report is asked for")
        check(view(symbol="BF.B")["symbol"] == "BF-B" and view(symbol="bf.b")["results"], "a share class written with a dot")
        state["fail"] = lambda url: _http_error(url, 500, "") if "/xhr/" in url else None
        out = view(symbol="AAPL")
        check(out["status"] == "partial" and out["as_of"] == "2026-07-30" and "could not be read now" in out["notes"][1] and not any("no text yet" in n for n in out["notes"]), f"a failure is not a missing text ({out['notes']})")
        fresh()
        for NAMES["AAPL"], named in (("McTest's Corporation", True), ("M\u00e7Test\u2019s Inc.", True), ("Joint Stock Company McTest.kz", True), ("Otherco", False)):
            fresh()
            check(any("not named anywhere" in n for n in view(symbol="AAPL", report="2026Q3")["notes"]) is not named, f"{NAMES['AAPL']} in a text that says McTest\u2019s")
        # Multi-word foreign legal name whose common name is at the end (e.g. Petrobras) must not trigger a false warning.
        NAMES["AAPL"] = "Petr\u00f3leo Brasileiro S.A. - McTest"
        fresh()
        check(not any("not named anywhere" in n for n in view(symbol="AAPL", report="2026Q3")["notes"]),
              "trailing common name after foreign legal name matches transcript without false warning")
        del NAMES["AAPL"]

    # ============================================================ the AI tools read all of it
    fresh()
    LISTS["MANY"] = [call(5000 - i, f"{2026 - i // 4}Q{4 - i % 4}", (dt.date(2026, 11, 2) - dt.timedelta(days=91 * i)).isoformat(), " Post Call") for i in range(200)]
    NEWEST["MANY"] = 5000
    saved_full, FULL[:] = list(FULL), FULL + spoken(*((1 + i % 2, 4000 + i, LONG[:2400]) for i in range(40)))
    out = view(symbol="MANY")
    check(len(json.dumps(out["quarters_missing"])) < 4000 and out["quarters_missing"][0] == "2026Q3 2026-08-03 Post Call", "the lists fit what the tools copy")
    stored = []
    payload = mcp_server.compact_payload("earnings_transcript", out, limit=100, compact=True, rows_out=stored)
    check(payload["quarters"] == out["quarters"] and payload["quarters_missing"] == out["quarters_missing"] and payload["call"] == out["call"], "the lists of calls reach the model")
    store = datasets.DatasetStore(prefix="d")
    ds = datasets.build("t1", stored, payload, {"tool": "query_view", "args": {}})
    store.put(ds)
    heard, at, pages = [], 0, 0
    while True:
        ans, _, _ = datasets.read(store, {"dataset": "t1", "offset": at, "limit": 200, "columns": ["speaker", "speech"]}, f"r{pages}")
        shown = json.loads(tools._fit_fence(ans))
        check(len(shown["results"]) == ans["returned"] > 0 and "trimmed" not in shown, "a page moves on and is whole")
        heard += [r["speech"] for r in shown["results"]]
        pages += 1
        if not ans["has_more"]:
            break
        at = ans["next_offset"]
    check(heard == [r["speech"] for r in out["results"]] and pages > 3, f"every word in order over {pages} pages, none cut")
    FULL[:] = saved_full

# ================================================================ small parts
check(T._pieces("a" * 2500) == ["a" * 1000, "a" * 1000, "a" * 500] and T._pieces("One. " + "b" * 996 + ". Two.") == ["One.", "b" * 996 + ".", "Two."] and T._pieces("") == [], f"pieces ({[len(p) for p in T._pieces('One. ' + 'b' * 996 + '. Two.')]})")


def opens(*said, roles=()):
    return T._qa_start([{"said": s, "role": dict(enumerate(roles)).get(i)} for i, s in enumerate(said)])


for want, said in ((2, ("Hi.", "With that, let's open the call to questions.", "x", "y")), (1, ("Hi.", "Your first question comes from Ann.", "x")), (2, ("Hi.", "We are now happy to take your questions.", "x")),
                   (2, ("Hi.", "We'll now begin the question-and-answer session.", "x")), (None, ("After this we open the call for questions.", "x", "y")), (None, ("Hi.", "Before we start Q&A, some words.", "x")),
                   (None, ("Hi.", "We do not let it linger as an open question.", "x")), (None, ("Hi.", "We will now take questions.")), (None, ("Hi.",))):
    check(opens(*said) == want, f"the questions start at {want} ({opens(*said)}): {said}")
check(opens("Hi.", "The call will start with a presentation, followed by a Q&A session.", *["Results. " * 9] * 4, "We will now take questions.", "x") == 7, "a plan of the call is not its questions")
check(opens("Hi.", "I'll run you through the numbers. We'll open the call up to Q&A.", *["Results. " * 99] * 4, "We will now begin the Q&A session.", *["x " * 300] * 9) == 7, "nor when the opening words say it so")
check(opens("Hi.", "Let's open the call to questions.", *["Answers. " * 99] * 9, "We are happy to take more questions.", "x") == 2, "a call that is all questions")
check(opens("Hi.", "Words.", "Mine?", "First question.", roles=(None, "CEO", "Senior Analyst")) == 2, "an analyst who speaks earlier")

main, post = ({"label": "2027Q1", "date": "2026-12-17", "kind": kind, "event": n, "id": n * 10, "updated": 1} for kind, n in (("", 760), ("Post Call", 761)))
for listed, number, want in (([main, post], 7600, ""), ([main, post], 7610, "Post Call"), ([main, {**post, "id": 7990}], 7610, "Post Call"), ([{**main, "id": 7990}, post], 7600, ""),
                             ([main, post], None, ""), ([{**post, "id": 7990}], 7610, "Post Call"), ([{**main, "id": 7000}], 7600, ""), ([{**main, "id": 7980}, {**post, "id": 7990}], 7610, "")):
    got = T._merge(listed, {}, [{"label": "2027Q1", "date": "2026-12-17", "id": number}])
    check(len(got) == len(listed) and [c["kind"] for c in got if c.get("archive")] == [want], f"the archive's text goes to its own call of the day, also when Yahoo gave that a new id: {number} {got}")
    check([bool(c.get("unsure")) for c in got if c.get("archive")] == [len(listed) == 2 and (number is None or listed[0]["id"] in (7980, 7990))], f"and what the ids do not settle is known as such: {number} {got}")
got = T._merge([{**main, "id": 7980}, {**post, "id": 7990}], {761: {**post, "ids": [7610, 7990], "parts": [["Ada", None, None, 0, "x"]]}}, [{"label": "2027Q1", "date": "2026-12-17", "id": 7610}])
check([c["kind"] for c in got if c.get("archive")] == ["Post Call"] and len(got) == 2, "the id a call was saved under still names it")
got = T._merge([{**main, "id": 7980}, {**post, "id": 7990}], {760: {**main, "ids": [7600, 7980], "parts": [["Ada", None, None, 0, "x"]]}}, [{"label": "2027Q1", "date": "2026-12-17", "id": 7610}])
check([c["kind"] for c in got if c.get("archive")] == ["Post Call"], "and rules it out for the text of the other call")
early, late = {**main, "date": "2026-12-16"}, post                              # two calls of a report a day apart, as Novo Nordisk holds them
rows = [{"label": "2027Q1", "date": d, "id": n} for d, n in (("2026-12-16", 7600), ("2026-12-17", 7610))]
got = T._merge([], {761: {**late, "ids": [7610], "parts": [["Ada", None, None, 0, "x"]]}}, rows)
check([(c["date"], c["kind"], c["archive"]) for c in got] == [("2026-12-17", "Post Call", "2026-12-17"), ("2026-12-16", "", "2026-12-16")], f"a call that a later row names is not given to an earlier row {got}")
for number in (None, 7610):
    got = T._merge([{**early, "id": 7980}, {**late, "id": 7990}], {}, [{**rows[1], "id": number}])
    check([(c["kind"], c["unsure"]) for c in got if c.get("archive")] == [("", True)], f"the main call, filed a day late as Micron's of 2022-06-29 is, and said not to be certain {got}")
got = T._merge([{**early, "id": None}, {**late, "id": None}], {}, rows)
check([(c["date"], c["archive"], c["unsure"]) for c in got] == [("2026-12-17", "2026-12-17", False), ("2026-12-16", "2026-12-16", False)], f"a text for each call leaves no doubt {got}")

card = xwidgets.widgets()["x_earnings_transcript"]
check([o["value"] for o in card["sourceParam"]["options"]] == list(T.SOURCES) and card["endpoint"] == "/x/earnings_transcript", "each source can be switched off on the card")
check([c["field"] for c in card["data"]["table"]["columnsDefs"]] == ["turn", "section", "speaker", "role", "company", "at", "speech"], "the card's columns")
check(opens("Welcome.", "Words.", "We will now take questions.", "Mine?", roles=("Investor Relations Analyst", "CEO", None, "Analyst")) == 3 and
      opens("Hi.", "Welcome.", "Words.", "We will now take questions.", "Mine?", roles=(None, "Senior Analyst, Investor Relations", "CEO")) == 4, "the company's own analyst asks no question")
done("test_transcripts")
