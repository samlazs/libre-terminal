"""Where the words of an earnings call come from, without a key (the view: transcripts.py):

  Yahoo Finance (Quartr)   the newest call of a company, any listing, with each speaker's role and company and the time in the
                           call. Yahoo gives earlier calls to its subscribers only: what it sends of them (one paragraph,
                           isLatest false) is refused here. A call given in full is saved in local/cache/ycall_*.json, without its
                           word timings (1 MB down to 60 KB), and is still there when the next call has replaced it.
  DefeatBeta (Hugging Face, ODC-By 1.0)
                           U.S. tickers since 2005, one 2.3 GB Parquet file rewritten every day. Only byte ranges are read (the
                           footer, then one row group of up to 4 MB), all from the same commit. Speakers as the file names them:
                           no role, no time, and none is made up. Some calls are missing, a few are filed under the wrong company.

Both answer an empty list for a company they do not have; a page that is gone is a failure of the source."""

from __future__ import annotations

import datetime as dt
import io
import json
import re
import threading
import time
import urllib.error
import urllib.parse

import composite as C
import local_paths


# ---------------------------------------------------------------- Yahoo Finance
YAHOO = "yahoo_transcript"          # http.PROVIDERS
QUERY = "https://query1.finance.yahoo.com/"
XHR = "https://finance.yahoo.com/xhr/transcript"
YAHOO_MAX = 8 * 1024 * 1024
VERSION = 1
MIN_CHARS = 500                     # less than this is no transcript (the archive has rows of one word)
_renewing = threading.Lock()        # one renewal of the crumb at a time, held through its requests
_opening = threading.Lock()         # for a moment only: whoever takes it already has one of the two places fetch gives Yahoo
_yahoo: dict = {}                   # the session and its crumb: this module's own, never the one yfinance shares


class _Answer(io.BytesIO):
    """What http.fetch reads: status, headers, read()."""

    def __init__(self, body, status):
        super().__init__(body)
        self.status, self.headers = status, None


def _yahoo_open(req, timeout, _context=None):
    """The one place Yahoo is asked, as http.fetch's opener: curl_cffi, because Yahoo gives a crumb to browsers only. It does not
    go through composite._transport, so a test replaces this function."""
    try:
        from curl_cffi import requests as curl
    except ImportError:
        raise C.CompositeError("Yahoo Finance's transcripts need curl_cffi, which is not installed here.", kind="unavailable") from None
    with _opening:
        session = _yahoo.get("session")
        if session is None:
            session = _yahoo["session"] = curl.Session(impersonate="chrome")
    body, until, r = b"", time.monotonic() + timeout, None
    try:
        r = session.get(req.full_url, timeout=timeout, stream=True)
        if r.status_code >= 400:
            raise urllib.error.HTTPError(req.full_url, r.status_code, "", r.headers, io.BytesIO())
        for chunk in r.iter_content():
            body += chunk
            if len(body) > YAHOO_MAX:                    # fetch refuses it; the rest is not downloaded
                break
            if time.monotonic() > until:
                raise TimeoutError("timed out")
        return _Answer(body, r.status_code)
    except curl.exceptions.Timeout:
        raise TimeoutError("timed out") from None
    except curl.exceptions.RequestException as e:
        raise urllib.error.URLError(type(e).__name__) from None
    finally:
        if r is not None:
            r.close()


def _yahoo_fetch(url, parse="json"):
    out = C.fetch(url, provider=YAHOO, parse=parse, opener=_yahoo_open, max_bytes=YAHOO_MAX)
    if parse == "json" and not isinstance(out, dict):
        raise C.CompositeError("Yahoo Finance answered in another form than usual.", kind="upstream")
    return out


def _crumb(refused=None):
    """The crumb every request carries; a new session when Yahoo refused the one given."""
    with C.outside_lane(YAHOO), _renewing:                # its turn first: another AI app never holds the lock while it waits for one
        if refused is not None and _yahoo.get("crumb") == refused:
            _yahoo.clear()
        if not _yahoo.get("crumb"):
            for page in ("https://fc.yahoo.com/", "https://www.yahoo.com/"):    # either sets the cookie; the first answers 404
                try:
                    _yahoo_fetch(page, "bytes")
                    break
                except C.CompositeError as e:
                    if getattr(e, "http_status", None) == 404:
                        break
                    if page.startswith("https://www.") or C.kind_of(e) != "upstream":      # a second wait would take the card's time
                        raise
            text = sure(_yahoo_fetch, QUERY + "v1/test/getcrumb", "text").strip()
            if not re.fullmatch(r"[^\s<>{}]{5,40}", text):
                raise C.CompositeError("Yahoo Finance did not open a session.", kind="upstream")
            _yahoo["crumb"] = text
        return _yahoo["crumb"]


def _ask(url, **params):
    crumb = _crumb()
    for last in (False, True):
        try:
            return _yahoo_fetch(f"{url}?{urllib.parse.urlencode({**params, 'crumb': crumb})}")
        except C.CompositeError as e:
            if last or getattr(e, "http_status", None) not in (401, 403):
                raise
            crumb = _crumb(refused=crumb)


def _answer(j, key):
    """The list under one of Yahoo's envelopes. An envelope without one is a failure, never "no such company"."""
    found = (j.get(key) or {}).get("result")
    if not isinstance(found, list):
        raise C.CompositeError("Yahoo Finance answered in another form than usual.", kind="upstream")
    return found


def company(sym):
    """{name, quartr (Quartr's company id), tz} of a Yahoo symbol; {} when Yahoo does not know it."""
    found = _answer(_ask(QUERY + "v7/finance/quote", symbols=sym, fields="quartrId,longName,shortName"), "quoteResponse")
    q = next((r for r in found if str(r.get("symbol") or sym).upper() == sym), None)
    return {"name": " ".join(str(q.get("longName") or q.get("shortName") or "").split()), "quartr": q.get("quartrId"), "tz": q.get("exchangeTimezoneName")} if q else {}


def _day(epoch, tz):
    """The day of the call on its exchange: a U.S. call at 17:00 in California is the next day in UTC."""
    when = dt.datetime.fromtimestamp(float(epoch), dt.timezone.utc)
    try:
        from zoneinfo import ZoneInfo
        when = when.astimezone(ZoneInfo(tz))
    except Exception:  # noqa: BLE001 - no zone named, or no tz database: the UTC day
        pass
    return when.date().isoformat()


def yahoo_calls(sym):
    """The earnings calls Yahoo lists for a company, newest first; only the newest can be read. Half an hour."""
    def run():
        who = company(sym)
        if not who.get("quartr"):
            return []
        try:
            j = _ask(f"{QUERY}v10/finance/quoteSummary/{urllib.parse.quote(sym)}", modules="earningsCallTranscripts")
        except C.CompositeError as e:
            if getattr(e, "http_status", None) != 404:
                raise
            return []                                   # BRK-B: a company without earnings calls
        given = [t for r in _answer(j, "quoteSummary")[:1] for t in (r.get("earningsCallTranscripts") or {}).get("transcripts") or []]
        out, known = [], 0
        for t in given:
            fy, fp, at = t.get("fiscalYear"), str(t.get("fiscalPeriod") or "").upper(), C.num(t.get("date"))
            if not (isinstance(fy, int) and fp and at and isinstance(t.get("eventId"), int)):
                continue
            known += 1
            if str(t.get("eventType") or "").lower() != "earnings call" or at > time.time():
                continue
            kind = re.search(rf"FY{fy}\s+(.*?)\s*earnings call transcript", str(t.get("title") or ""))
            url = str(t.get("url") or "")
            out.append({"label": f"{fy}{fp}", "date": _day(at, who.get("tz")), "at": at, "name": who["name"], "quartr": who["quartr"], "kind": kind.group(1).strip("() ") if kind else "", "event": t["eventId"],
                        "id": t["transcriptId"] if isinstance(t.get("transcriptId"), int) else None, "updated": C.num(t.get("updated")) or 0, "url": url if url.startswith("https://finance.yahoo.com/") else ""})
        if given and not known:
            raise C.CompositeError("Yahoo Finance lists its calls in another form than usual.", kind="upstream")
        return sorted(out, key=lambda c: -c["at"])
    return C.cached(("transcript calls", sym), 1800, run)


def yahoo_text(sym, call):
    """One call as Yahoo gives it now, in the form it is saved in; None when Yahoo keeps the text to its subscribers."""
    def run():
        try:
            j = _ask(XHR, eventType="earnings_call", quartrId=call["quartr"], eventId=call["event"], lang="en-US", region="US")
        except C.CompositeError as e:
            if getattr(e, "http_status", None) != 404:
                raise
            return None
        meta, body = j.get("transcriptMetadata") or {}, j.get("transcriptContent") or {}
        people = {p.get("speaker"): p.get("speaker_data") or {} for p in body.get("speaker_mapping") or [] if isinstance(p, dict)}
        parts = []
        for p in (body.get("transcript") or {}).get("paragraphs") or []:
            who = people.get(p.get("speaker")) or {}
            parts.append([who.get("name") or "", who.get("role"), who.get("company"), C.num(p.get("start")), str(p.get("text") or "")])
        if meta.get("isLatest") is not True or meta.get("eventId") != call["event"] or len(parts) < 2 or not long_enough(parts):
            return None
        rec = {"version": VERSION, "symbol": sym, "saved": C._today().isoformat(), "parts": parts,
               **{k: call[k] for k in ("label", "date", "kind", "event", "id", "url")}, "updated": max(C.num(meta.get("updated")) or 0, call["updated"])}
        before = (saved(sym).get(call["event"]) or {}).get("ids", [])
        rec["ids"] = [i for i in dict.fromkeys([*before, call["id"]]) if i]          # the archive keeps the first one
        C._write_json(C.CACHE_DIR / (C.disk_name(local_paths.CALLS_CACHE, sym, str(call["event"])) + ".json"), rec)
        local_paths.prune_calls()
        return rec
    return C.cached(("transcript text", sym, call["event"], call["updated"]), 1800, run)


def saved(sym):
    """{event: call} of the calls of this company saved here."""
    out = {}
    for path in C.CACHE_DIR.glob(C.disk_name(local_paths.CALLS_CACHE, sym) + "_*.json"):
        try:
            rec = json.loads(path.read_text(encoding="utf-8"))
            if rec["version"] == VERSION and rec["symbol"] == sym and C._iso_date(rec["date"]) and all(len(p) == 5 and isinstance(p[-1], str) for p in rec["parts"]):
                out[rec["event"]] = {k: rec[k] for k in ("label", "date", "kind", "event", "id", "url", "updated", "saved", "parts")}
                out[rec["event"]]["ids"] = [i for i in rec.get("ids") or [rec["id"]] if isinstance(i, int)]
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return out


# ---------------------------------------------------------------- DefeatBeta: byte ranges of one Parquet file
REPO = "defeatbeta/yahoo-finance-data"
FILE = "data/US/stock_earning_call_transcripts.parquet"
PAGE = f"https://huggingface.co/datasets/{REPO}"
TAIL = 2 * 1024 * 1024              # the footer was 1.5 MB on 2026-12-22
RANGE_MAX = 12 * 1024 * 1024        # the largest row group was 3.8 MB
INDEX_COLUMNS = ("symbol", "fiscal_year", "fiscal_quarter", "report_date", "transcripts_id")
_AD = re.compile(r"(?i)^(?:transcript sponsor|ai insights|related|what if there was\b.*)$|\bsponsors?\b.*\btranscripts?\b")


def _unreadable(why):
    return C.CompositeError(f"The DefeatBeta transcript archive could not be read ({why}).", kind="upstream")


def _range(sha, asked, size=None):
    """(bytes, first byte, size of the file) for one Range of the file as it was at commit `sha`: '-2097152' (the end) or 'a-b'.
    Only the part asked for is taken: HTTP 206, a Content-Range that says so, and no more bytes than that."""
    a, b = asked.split("-")
    want = int(b) if not a else int(b) - int(a) + 1
    if not 0 < want <= RANGE_MAX:
        raise _unreadable(f"a part of {want:,} bytes")
    got: dict = {}
    body = C.fetch(f"{PAGE}/resolve/{sha}/{FILE}", headers={"Range": f"bytes={asked}"}, headers_out=got, status=206, max_bytes=want)
    m = re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)", str(got.get("content-range") or "").strip())
    first, last, total = map(int, m.groups()) if m else (0, 0, 0)
    ok = m and last - first + 1 == len(body) == min(want, total) and (last == total - 1 if not a else first == int(a)) and size in (None, total)
    if not ok:
        raise _unreadable("another part than the one asked for")
    return body, first, total


class _Part(io.RawIOBase):
    """The file with only some of its bytes here, for pyarrow. Asking for others is an error, never a download."""

    def __init__(self, size, first, body):
        super().__init__()
        self.size, self.first, self.body, self.pos = size, first, body, 0

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, offset, whence=io.SEEK_SET):
        self.pos = max(0, offset + (0 if whence == io.SEEK_SET else self.pos if whence == io.SEEK_CUR else self.size))
        return self.pos

    def readinto(self, buf):
        n = max(0, min(len(buf), self.size - self.pos))
        i = self.pos - self.first
        if n and not 0 <= i <= len(self.body) - n:
            raise OSError("bytes that were not downloaded")
        buf[:n] = self.body[i:i + n]
        self.pos += n
        return n


def _commit():
    """The commit the file is read at: the day's rewrite must not land between two ranges."""
    def run():
        sha = C.fetch(f"https://huggingface.co/api/datasets/{REPO}/revision/main", parse="json", max_bytes=2 * 1024 * 1024).get("sha")
        if not re.fullmatch(r"[0-9a-f]{40}", str(sha)):
            raise _unreadable("no commit named")
        return sha
    return C.cached(("transcript archive", "commit"), 3600, run)


def _footer(sha):
    """(Parquet metadata, size of the file), in memory a day."""
    def run():
        import pyarrow.parquet as pq
        tail, first, size = _range(sha, f"-{TAIL}")
        need = int.from_bytes(tail[-8:-4], "little") + 8
        if tail[-4:] != b"PAR1" or need > size:
            raise _unreadable("not a Parquet file")
        if need > len(tail):
            tail, first, _ = _range(sha, f"{size - need}-{size - 1}", size)
        try:
            meta = pq.read_metadata(_Part(size, first, tail))
            names = [meta.schema.column(i).path.split(".")[0] for i in range(meta.num_columns)]
        except (OSError, ValueError, NotImplementedError) as e:       # what pyarrow raises
            raise _unreadable(type(e).__name__) from None
        if not {*INDEX_COLUMNS, "transcripts"} <= set(names):
            raise _unreadable("its columns changed")
        return meta, size
    return C.cached(("transcript archive", "footer", sha), 86400, run)


def _rows(sha, group, columns):
    """Rows of one row group with these columns, from one Range."""
    import pyarrow.parquet as pq
    meta, size = _footer(sha)
    g = meta.row_group(group)
    chunks = [c for c in map(g.column, range(g.num_columns)) if c.path_in_schema.split(".")[0] in columns]
    starts = [min(o for o in (c.dictionary_page_offset, c.data_page_offset) if o) for c in chunks]
    first, end = min(starts), max(s + c.total_compressed_size for s, c in zip(starts, chunks))
    body, _, _ = _range(sha, f"{first}-{end - 1}", size)
    try:
        return pq.ParquetFile(_Part(size, first, body), metadata=meta).read_row_group(group, columns=list(columns), use_threads=False).to_pylist()
    except (OSError, ValueError, NotImplementedError) as e:
        raise _unreadable(type(e).__name__) from None


def _groups(sha, sym):
    """The row groups that can hold a symbol: the file is sorted by it."""
    meta, _ = _footer(sha)
    out, at = [], meta.schema.names.index("symbol")
    for i in range(meta.num_row_groups):
        st = meta.row_group(i).column(at).statistics
        if st is None or not st.has_min_max or st.min <= sym <= st.max:
            out.append(i)
    if len(out) > 6:                                      # AAPL spans 2: more means the file is no longer sorted
        raise _unreadable("its order changed")
    return out


def archive_calls(sym):
    """[{label, date, id}] of the calls the archive has for a U.S. ticker, oldest first; asked again after six hours."""
    def run():
        sha, out = _commit(), {}
        for g in _groups(sha, sym):
            for r in _rows(sha, g, INDEX_COLUMNS):
                if r["symbol"] == sym and C._iso_date(r["report_date"]) and r["fiscal_year"] and r["fiscal_quarter"]:
                    out.setdefault(r["report_date"], {"label": f"{r['fiscal_year']}Q{r['fiscal_quarter']}", "date": r["report_date"], "id": r["transcripts_id"] if isinstance(r["transcripts_id"], int) else None})
        return [out[d] for d in sorted(out)]
    return C.cache(("transcript archive", sym), 6 * 3600, run, disk=C.disk_name("dbcall_", sym, "index"))


def archive_text(sym, day):
    """[[speaker, words], ...] of one call in the archive as the file has them, without empty turns and advertising; kept 30 days,
    a row with next to nothing in it six hours (the file is rewritten every day)."""
    def run():
        sha = _commit()
        for g in _groups(sha, sym):
            if any(r["symbol"] == sym and r["report_date"] == day for r in _rows(sha, g, INDEX_COLUMNS)):
                r = next(r for r in _rows(sha, g, ("symbol", "report_date", "transcripts")) if r["symbol"] == sym and r["report_date"] == day)
                turns = [(" ".join(str(t.get("speaker") or "").split()), str(t.get("content") or "").strip()) for t in r["transcripts"] or [] if t]
                return [[who, said] for who, said in turns if re.search(r"\w", said) and not _AD.search(who)]
        return []
    return C.cache(("transcript archive", sym, day), lambda turns: (30 * 86400 if long_enough(turns) else 6 * 3600), run, disk=C.disk_name("dbcall_", sym, day))


def long_enough(turns):
    return sum(len(t[-1]) for t in turns) >= MIN_CHARS


def sure(fn, *a):
    """fn(*a), where a page that is gone (HTTP 404) or an answer of another shape is a failure of the source: both sources answer an
    empty list for a company they do not have."""
    try:
        return fn(*a)
    except C.CompositeError as e:
        if C.kind_of(e) != "not_covered":
            raise
        raise C.CompositeError(str(e), kind="upstream") from None
    except (TypeError, AttributeError, LookupError, ValueError) as e:
        raise C.CompositeError(f"A source of transcripts changed its form ({type(e).__name__}).", kind="upstream") from None
