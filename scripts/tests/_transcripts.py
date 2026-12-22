"""Fakes for the earnings call tests, no network: Yahoo Finance's answers behind transcript_sources._yahoo_open, and the archive as a
small Parquet file served by byte ranges at composite._transport. Every word of the calls is made up."""

import contextlib
import datetime as dt
import io
import json
import re
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import pyarrow as pa
import pyarrow.parquet as pq

from _common import check
from _fixtures import FakeResponse, _http_error

import composite as C
import local_paths
from composite.equity import transcript_sources as S


def ts(day, hour=21):
    return int(dt.datetime.fromisoformat(f"{day}T{hour:02d}:00:00+00:00").timestamp())


# ---------------------------------------------------------------- Yahoo, by hand
LONG = " ".join(f"Sentence {i} says that widgets sold well in region {i}." for i in range(60))          # 3,000 characters
PEOPLE = {0: ("Olga Operator", None, None), 1: ("Ada Chief", "CEO", "Testco"), 2: ("Ann Question", "Analyst", "Bank One")}


def spoken(*parts):
    return [{"text": text, "speaker": who, "start": at, "end": at + 9, "sentences": [{"text": text, "words": [{"word": w, "start": at, "confidence": 1} for w in text.split()]}]}
            for who, at, text in parts]


FULL = spoken((0, 0.02, "Welcome to the call. After the remarks we will open the call for questions."), (1, 61.5, LONG), (1, 200, "We now open the call for questions."),
              (2, 3725.9, "Thank you. How are widgets doing?"), (1, 3731, "They are doing fine."))


def call(event, label, day, title="", updated=0):
    fy, fp = label[:4], label[4:]
    return {"title": f"X {fp} FY{fy}{title} earnings call transcript", "fiscalYear": int(fy), "fiscalPeriod": fp, "date": ts(day), "updated": updated or ts(day) + 9000, "transcriptId": event * 10,
            "eventId": event, "eventType": "Earnings call", "url": f"https://finance.yahoo.com/quote/X/earnings/{event}.html"}


LISTS = {"AAPL": [call(702, "2026Q4", "2026-11-02"), call(658, "2026Q3", "2026-07-30"), call(548, "2026Q2", "2026-04-30")],
         "SAP.DE": [call(655, "2026Q3", "2026-10-21"), call(546, "2026Q2", "2026-07-23")],
         "MU": [call(761, "2027Q1", "2026-12-17", " Post Call"), call(760, "2027Q1", "2026-12-17"), call(700, "2026Q4", "2026-09-30")]}
NEWEST = {"AAPL": 702, "SAP.DE": 655, "MU": 761}
TZ = {"SAP.DE": "Europe/Berlin", "7203.T": "Asia/Tokyo"}
NAMES = {}
state = {"crumb": "goodCRUMB", "asked": [], "fail": None, "answers": {}}       # answers: path -> JSON sent instead


def yahoo(req, timeout, _ctx=None):
    u = urlsplit(req.full_url)
    q = {k: v[0] for k, v in parse_qs(u.query).items()}
    state["asked"].append(u.path)
    if state["fail"] and (e := state["fail"](req.full_url)):
        raise e
    if u.hostname == "fc.yahoo.com":
        raise _http_error(req.full_url, 404, "")
    if u.path.endswith("getcrumb"):
        return FakeResponse(state["crumb"].encode())
    if q.get("crumb") != state["crumb"]:
        raise _http_error(req.full_url, 401, "")
    if u.path in state["answers"]:
        return FakeResponse(json.dumps(state["answers"][u.path]).encode())
    if u.path == "/v7/finance/quote":
        sym = q["symbols"]
        known = sym in LISTS or sym in ("BRK-B", "OLD")
        out = {"quoteResponse": {"result": [{"symbol": sym, "longName": NAMES.get(sym, "The Testco Company"), "quartrId": f"q-{sym}", "exchangeTimezoneName": TZ.get(sym, "America/New_York")}] if known else []}}
    elif "/quoteSummary/" in u.path:
        sym = u.path.rsplit("/", 1)[1]
        if sym not in LISTS:
            raise _http_error(req.full_url, 404, "", body=b'{"quoteSummary": {"result": null}}')
        out = {"quoteSummary": {"result": [{"earningsCallTranscripts": {"transcripts": LISTS[sym]}}]}}
    else:
        sym, event = q["quartrId"][2:], int(q["eventId"])
        full = NEWEST[sym] == event
        c = next(c for c in LISTS[sym] if c["eventId"] == event)
        out = {"transcriptContent": {"speaker_mapping": [{"speaker": k, "speaker_data": {"name": n, "role": r, "company": f}} for k, (n, r, f) in PEOPLE.items()],
                                     "transcript": {"text": "", "paragraphs": FULL if full else FULL[:1]}},
               "transcriptMetadata": {**{k: c[k] for k in ("eventId", "updated", "title")}, "isLatest": full}}
    return FakeResponse(json.dumps(out).encode())


# ---------------------------------------------------------------- the archive: a Parquet file sorted by symbol, two rows a group
SHA = "a" * 40
GOOD = [("Operator", "Welcome to the Testco call."), ("Ada Chief", LONG), ("AI Insights", "A machine wrote this."), ("Nobody", ""), ("Nobody", ":"), ("TRANSCRIPT SPONSOR", "Buy this."),
        ("Ada Chief", "We will now take your questions."), ("Ann Question", "How are widgets?")]
OLDER = [("Executives", "Ada Chief - CEO   Bo Money - CFO"), ("Q - Ann Question", "It\ufffds good \ufffd is it?"), ("A \ufffd Ada Chief", "Testco thinks so. " * 40)]
STRANGER = [("Operator", "Welcome to the call of Otherco. " * 30), ("", "First words."), ("", "Second words.")]
ROWS = [("A", 2026, 1, "2026-02-01", 1, GOOD), ("AAPL", 2006, 1, "2006-01-18", 7, OLDER), ("AAPL", 2006, 2, "2006-04-19", 8, [("Unknown", "Executives")]), ("AAPL", 2006, 3, "2006-07-19", 9, STRANGER),
        ("AAPL", 2026, 2, "2026-04-28", None, GOOD), ("AAPL", 2026, 3, "2026-07-30", 5, GOOD), ("AAPL", 2026, 4, "2026-11-02", 6, GOOD),
        ("MU", 2026, 4, "2026-09-30", 7000, [("Operator", "Welcome to Micron's post-earnings analyst call. " * 20)] + GOOD), ("OLD", 2026, 3, "2026-11-05", 3, GOOD), ("ZZ", 2026, 3, "2026-11-05", 4, GOOD)]


def parquet(rows, order=None):
    kind = pa.list_(pa.struct([("paragraph_number", pa.int32()), ("speaker", pa.string()), ("content", pa.string())]))
    table = pa.table({"symbol": [r[0] for r in rows], "fiscal_year": [r[1] for r in rows], "fiscal_quarter": [r[2] for r in rows], "report_date": [r[3] for r in rows],
                      "transcripts_id": pa.array([r[4] for r in rows], pa.int32()),
                      "transcripts": pa.array([[{"paragraph_number": i + 1, "speaker": s, "content": c} for i, (s, c) in enumerate(r[5])] for r in rows], kind)})
    out = io.BytesIO()
    pq.write_table(table.select(order) if order else table, out, row_group_size=2, compression="zstd")
    return out.getvalue()


FILE = parquet(ROWS)
ranges = []


def hugging(sha=SHA, raw=FILE, answer=None):
    def go(req, timeout, _ctx=None):
        url = req.full_url
        if url == f"https://huggingface.co/api/datasets/{S.REPO}/revision/main":
            return FakeResponse(json.dumps({"sha": sha}).encode())
        check(url == f"https://huggingface.co/datasets/{S.REPO}/resolve/{sha}/{S.FILE}", f"every range is read at the commit ({url})")
        asked = re.fullmatch(r"bytes=(\d*)-(\d+)", req.get_header("Range")).groups()
        a, b = (int(asked[0]), int(asked[1])) if asked[0] else (max(0, len(raw) - int(asked[1])), len(raw) - 1)
        ranges.append((a, b))
        if answer:
            return answer(raw, a, b)
        return FakeResponse(raw[a:b + 1], 206, {"Content-Range": f"bytes {a}-{b}/{len(raw)}", "Content-Length": b - a + 1})
    return patch.object(C, "_transport", side_effect=go)


def fresh(files=True):
    C.reset_runtime_caches()
    S._yahoo.clear()
    state.update(asked=[], fail=None, answers={})
    ranges.clear()
    if files:
        for f in C.CACHE_DIR.glob("*call_*"):
            f.unlink()


@contextlib.contextmanager
def offline(tmp):
    """Both sources faked, the files in `tmp`, on 22 December 2026."""
    with patch.object(C, "CACHE_DIR", tmp), patch.object(local_paths, "CACHE_DIR", tmp), patch.object(S, "_yahoo_open", yahoo), hugging(), \
            patch.object(C, "_today", lambda: dt.date(2026, 12, 22)), patch.object(S.time, "time", lambda: ts("2026-12-22")):
        fresh()
        yield
