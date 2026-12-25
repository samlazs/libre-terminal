"""/x/earnings_transcript: one earnings call, one row per paragraph spoken, from Yahoo Finance (the newest call of any listing, with
roles and times, and the ones saved here) or the DefeatBeta archive (U.S. tickers since 2005, speakers only). transcript_sources.py
reads both; source=yahoo or archive switches the other one off.

A turn's words are in the column `speech`, never `text`: the AI tools cut a column of that name (ai/tools.py _PROSE_FIELDS)."""

from __future__ import annotations

import datetime as dt
import json
import re
import unicodedata
import urllib.parse

import composite as C

from . import transcript_sources as S

SPEECH_MAX = 1000                   # characters of one row; a longer paragraph goes on in the next
NEAR_DAYS = 3                       # a report date and the date of its call
LIST_MAX = 3800                     # JSON characters of each list of calls: mcp_server copies a field of up to 4,000
SOURCES = {"auto": "Yahoo Finance or the DefeatBeta archive", "yahoo": "Yahoo Finance", "archive": "the DefeatBeta archive"}
SOURCE_OPTIONS = [{"label": "Yahoo Finance + DefeatBeta archive", "value": "auto"}, {"label": "Yahoo Finance only (newest call)", "value": "yahoo"},
                  {"label": "DefeatBeta archive only (U.S. tickers)", "value": "archive"}]
PREPARED, QA, PEOPLE = "Prepared remarks", "Q&A", "Participants"
_PEOPLE = re.compile(r"(?i)^(?:company )?(?:executives|analysts|representatives|participants)$")


# ---------------------------------------------------------------- a call as rows
_ASK = r"(?:questions?|Q\s?&\s?A|Q and A|question[- ]and[- ]answer)\b"
_OPENS = re.compile(rf"(?i)\bfirst question\b|\bnow (?:be )?(?:begin|start|open|take|move|go|turn|proceed|conduct|happy|ready)\w*\b[^.?!]{{0,90}}\b{_ASK}"
                    rf"|\b(?:ready|happy) to\b[^.?!]{{0,40}}\b{_ASK}|\bopen\w*\b[^.?!]{{0,40}}\b(?:to|for)\b[^.?!]{{0,20}}\b{_ASK}"
                    rf"|\b(?:begin|start)\w*\b[^.?!]{{0,40}}\b{_ASK}|\blet'?s (?:go|move|turn)\b[^.?!]{{0,60}}\b{_ASK}")
_LATER = re.compile(r"(?i)\b(?:after|before|following|followed by|later|then|once|when|will be|there'll)\b")
_AT_ONCE = re.compile(r"(?i)\bfirst question\b|\bnow\b")
_ANALYST = re.compile(r"(?i)^(?!.*(?:investor relations|\bIR\b)).*analyst")        # not the company's own
_SENTENCE = re.compile(r"(?<=[.?!])\s+")
_ANSWERS = re.compile(r"^([QA])\s*[-\u2013\u2014\ufffd]\s*(?=\S)")          # "Q - Name", "A - Name" of the older transcripts


def _qa_start(parts):
    """Index of the first part of the questions, or None: neither source marks them. Where somebody opens the floor, or the first
    words of an analyst when that comes earlier (Yahoo names roles)."""
    marked = next((i for i, p in enumerate(parts) if p.get("mark") == "Q"), None)
    if marked is not None:
        return marked
    analyst = next((i for i, p in enumerate(parts) if i and _ANALYST.search(str(p.get("role") or ""))), None)
    opened, done, whole = [], len(parts[0]["said"]) if parts else 0, sum(len(p["said"]) for p in parts)
    for i, p in enumerate(parts[1:], 1):                                    # the first words announce questions for later
        said = next((s for s in _SENTENCE.split(p["said"]) if _OPENS.search(s) and not _LATER.search(s)), None)
        if said:
            opened.append((done / whole, bool(_AT_ONCE.search(said)), i if re.search(r"(?i)\bfirst question\b", said) else i + 1))
        done += len(p["said"])
    if len(opened) > 1 and opened[0][0] < 0.05 and not opened[0][1] and opened[1][0] < 0.75:
        opened.pop(0)                                                       # "we'll open the call to Q&A" in the opening words is the plan of the call
    found = min((i for i in (analyst, opened[0][2] if opened else None) if i is not None), default=None)
    return found if found and found < len(parts) else None


def _pieces(text):
    """Text cut into pieces of at most SPEECH_MAX characters, at the end of a sentence where there is one."""
    out = [""]
    for s in _SENTENCE.split(text):
        while len(s) > SPEECH_MAX:
            cut = s.rfind(" ", 1, SPEECH_MAX + 1)
            cut = cut if cut > 0 else SPEECH_MAX
            out += [s[:cut]] if out[-1] else []
            out[-1] = out[-1] or s[:cut]
            out.append("")
            s = s[cut:].lstrip()
        if out[-1] and len(out[-1]) + 1 + len(s) > SPEECH_MAX:
            out.append("")
        out[-1] = f"{out[-1]} {s}".strip()
    return [p for p in out if p]


def _clock(seconds):
    s = int(seconds)
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}"


def _from_yahoo(parts):
    return [{"speaker": who or None, "role": role or None, "company": firm or None, "at": _clock(at) if at is not None else None, "said": " ".join(said.split())}
            for who, role, firm, at, said in parts if said.strip()]


def _from_archive(turns):
    """Speaker and words only. The file lost some quotes and dashes of older calls: an apostrophe inside a word and a dash between two
    words or two numbers are put back."""
    out = []
    for who, said in turns:
        people = bool(_PEOPLE.match(who))
        said = re.sub(r"(?<=\w)\ufffd(?=\w)", "\u2019", re.sub(r"(?<= )\ufffd(?= )|(?<=\d)\ufffd(?=\d)", "\u2013", said))
        said = re.sub(r"\s{2,}", "; ", said) if people else " ".join(said.split())
        mark = _ANSWERS.match(who)
        out.append({"speaker": (who[mark.end():] if mark else who) or None, "said": said, "mark": "people" if people else mark.group(1) if mark else None})
    return out


def _table(parts):
    """The rows of the answer. `turn` counts changes of speaker; a speaker the source does not name is a turn of its own each time."""
    qa = _qa_start(parts)
    rows, turn, before = [], 0, None
    for i, p in enumerate(parts):
        if p["speaker"] is None or p["speaker"] != before:
            turn += 1
        before = p["speaker"]
        section = PEOPLE if p.get("mark") == "people" else None if qa is None else QA if i >= qa else PREPARED
        for n, piece in enumerate(_pieces(p["said"])):
            row = {"turn": turn, "section": section, "speaker": p["speaker"]}
            if "at" in p:                                  # Yahoo only: these columns do not exist on an archive row
                row.update(role=p["role"], company=p["company"], at=p["at"] if n == 0 else None)
            rows.append({**row, "speech": piece})
    return rows, qa is not None


# ---------------------------------------------------------------- the calls of a company, and the one asked for
def _key(c):
    return f"{c['label']} {c['date']}" + (f" {c['kind']}" if c["kind"] else "")


def _title(c):
    return f"{c['label'][4:]} FY{c['label'][:4]}" + (f" ({c['kind']})" if c["kind"] else "")


def _apart(a, b):
    return abs((dt.date.fromisoformat(a) - dt.date.fromisoformat(b)).days)


def _merge(listed, saved, archive):
    """One entry per call, newest first: Yahoo's list, the calls saved here, the archive's joined on the transcript's own number, then
    on a date at most NEAR_DAYS away (fiscal labels differ between the two). `archive` names the day it is filed under, `unsure` says
    that nothing tells which of several calls the archive has. Yahoo gives a transcript it corrects a new, higher number and the
    archive keeps the old one, so a call has all the numbers it was ever seen under, and one with a lower number is another call."""
    calls = [dict(c, **{k: (saved.get(c["event"]) or {}).get(k) for k in ("parts", "saved")}) for c in listed]
    calls += [dict(r) for e, r in saved.items() if e not in {c["event"] for c in listed}]
    ids = [{i for i in (c.get("id"), *(saved.get(c["event"]) or {}).get("ids", ())) if i} for c in calls]
    rest = []
    for a in archive:
        n = next((n for n, c in enumerate(calls) if a["id"] in ids[n] and not c.get("archive")), None)
        if n is None:
            rest.append(dict(a))
        else:
            calls[n]["archive"] = a["date"]
    for a in rest:
        # the main call before a nearer day: the archive has Micron's main call of 2022-06-29 under the 30th, the day of the Post Call
        free = [(bool(a["id"] and ids[n] and min(ids[n]) < a["id"]), bool(c["kind"]), _apart(c["date"], a["date"]), n)
                for n, c in enumerate(calls[:len(ids)]) if not c.get("archive") and _apart(c["date"], a["date"]) <= NEAR_DAYS]
        if free:
            best = min(free)
            texts = sum(not b.get("used") and _apart(b["date"], a["date"]) <= NEAR_DAYS for b in rest)
            calls[best[-1]].update(archive=a["date"], unsure=sum(f[0] == best[0] for f in free) > texts)
        else:
            calls.append({**a, "kind": "", "archive": a["date"]})
        a["used"] = True
    return sorted(calls, key=lambda c: (c["date"], c.get("at") or 0), reverse=True)


def _readable(c):
    return bool(c.get("parts") or c.get("archive"))


def _choose(calls, asked):
    """The call for a report date (at most NEAR_DAYS away), a quarter (2026Q4, Q4 FY2026) or an entry of the lists; the newest when
    nothing is asked, the report before the newest for 'previous'. Of several calls of one report: one that can be read, then the
    main one. None when there is no such call."""
    asked = " ".join(str(asked or "").split())
    if asked.lower() == "previous":
        return _before(calls, _choose(calls, ""))
    exact = next((c for c in calls if _key(c).lower() == asked.lower()), None)
    if exact:
        return exact
    day = re.search(r"\b\d{4}-\d{2}-\d{2}\b", asked)
    label = re.search(r"(?i)\b(?:FY\s*)?(\d{4})\s*-?\s*([QH]\d)\b", asked) or re.search(r"(?i)\b([QH]\d)\s*-?\s*(?:FY\s*)?(\d{4})\b", asked)
    if asked and not label and not (day and C._iso_date(day.group())):
        raise C.CompositeError("Choose a report by its date (2026-10-30) or its fiscal quarter (2026Q4), or 'previous'.", kind="input")
    if day and C._iso_date(day.group()):
        found = [c for c in calls if _apart(c["date"], day.group()) <= NEAR_DAYS]
    elif label:
        found = [c for c in calls if c["label"] == "".join(sorted(label.groups(), key=len, reverse=True)).upper()]
    else:
        found = [c for c in calls if _apart(c["date"], calls[0]["date"]) <= NEAR_DAYS]
        if not any(map(_readable, found)):                # the newest call has no text yet: the newest that has
            found = [c for c in calls if _readable(c)][:1] or found
    near = day.group() if day else calls[0]["date"]
    return min(found, key=lambda c: (not _readable(c), bool(c["kind"]), _apart(c["date"], near)), default=None)


def _before(calls, call):
    """The call of the report before this one, readable or not."""
    older = [c for c in calls if c["date"] < call["date"] and _apart(c["date"], call["date"]) > NEAR_DAYS]
    return _choose(older, older[0]["date"]) if older else None


def _keys(calls):
    """Entries of a list of calls, the oldest left out when they would not fit LIST_MAX."""
    keys = [_key(c) for c in calls]
    while len(json.dumps(keys)) > LIST_MAX:
        keys.pop()
    return keys


def _source(kind, sym, url=""):
    if kind == "archive":
        return C.src("DefeatBeta", "earnings call transcripts of U.S. tickers since 2005, on Hugging Face, licence ODC-By 1.0", S.PAGE)
    return C.src("Yahoo Finance", "earnings call transcript (Quartr), the newest call of each company", url or f"{C.YAHOO_URL}quote/{urllib.parse.quote(sym)}/earnings-calls/")


def static_sources(_name, params=None):
    use = str((params or {}).get("source") or "auto").lower()
    sym = (C._syms((params or {}).get("symbol"), 1) or ["AAPL"])[0]
    return [_source(k, sym) for k in ("yahoo", "archive") if use in (k, "auto")]


def _listen(sym):
    """Pages outside the terminal to hear or read the call."""
    out = [{"name": "Yahoo Finance", "url": f"{C.YAHOO_URL}quote/{urllib.parse.quote(sym)}/earnings-calls/"}]
    if not C.non_us_listing(sym):
        out.append({"name": "MarketBeat", "url": f"https://www.marketbeat.com/stocks/NYSE/{urllib.parse.quote(sym)}/earnings/"})
    return out


def _gather(sym, use):
    """(calls, name of the company, first failure) from the sources asked, both at once."""
    failed = []

    def attempt(what, fn, *a):
        try:
            return S.sure(fn, *a)
        except C.CompositeError as e:
            failed.append(e)
            C.partial_from(e, what)
            return []
    with C.cf.ThreadPoolExecutor(max_workers=2) as pool:
        y = pool.submit(attempt, "Yahoo Finance's list of calls", S.yahoo_calls, sym) if use != "archive" else None
        a = pool.submit(attempt, "the DefeatBeta archive", S.archive_calls, sym) if use != "yahoo" and not C.non_us_listing(sym) else None
        listed, archive = y.result() if y else [], a.result() if a else []
    saved = S.saved(sym) if use != "archive" else {}
    if listed:
        for c in [c for c in listed if _apart(c["date"], listed[0]["date"]) <= 1][:2]:      # some companies hold two calls on the day
            if (saved.get(c["event"]) or {}).get("updated", -1) < c["updated"] and (rec := attempt("Yahoo Finance's newest transcript", S.yahoo_text, sym, c)):
                saved[c["event"]] = rec
    return _merge(listed, saved, archive), listed[0]["name"] if listed else "", failed[0] if failed else None


_LEGAL = set("the inc incorporated corp corporation company companies co joint stock group holding holdings limited ltd plc sa nv ag se and of".split())


def _plain(text):
    """Lower case without accents, apostrophes and other marks, to look for a name: McDonald's is written three ways."""
    return re.sub(r"[^a-z0-9 ]", "", unicodedata.normalize("NFKD", text).lower())


# ---------------------------------------------------------------- the view
def earnings_transcript(symbol="AAPL", report=None, source="auto", **_):
    """One earnings call, paragraph by paragraph, with the calls that can and cannot be read here."""
    sym = re.sub(r"^([A-Z]{1,5})\.([A-C])$", r"\1-\2", (C._syms(symbol, 1) or ["AAPL"])[0])       # BF.B: both sources write BF-B
    use = str(source or "auto").strip().lower()
    if use not in SOURCES:
        raise C.CompositeError(f"Choose a source: {', '.join(SOURCES)}.", kind="input")
    calls, name, failed = _gather(sym, use)
    if not calls:
        if failed:
            raise failed
        raise C.CompositeError(f"No earnings call transcript for {sym} from {SOURCES[use]}. Some companies hold no earnings call; for a listing outside the "
                               "U.S. only Yahoo Finance is asked.", kind="not_covered")
    notes, rows, turns = [], [], []
    for _ in range(4):                                    # the archive has rows of one word: then the next call that fits
        call = _choose(calls, report)
        archived = bool(call and not call.get("parts") and call.get("archive"))
        turns = S.sure(S.archive_text, sym, call["archive"]) if archived else []
        if not archived or S.long_enough(turns):
            break
        call["archive"], call["unsure"], turns = None, False, []
    title = _title(call) if call else ""
    if turns or (call and call.get("parts")):
        rows, split = _table(_from_archive(turns) if archived else _from_yahoo(call["parts"]))
        if archived:
            words = [w for w in map(_plain, re.split(r"[\s.-]+", name)) if w and w not in _LEGAL]
            words = [w for w in words if len(w) > 2] or words
            heard = _plain(" ".join(w for pair in turns for w in pair))
            if words and not any(w in heard for w in words[:2] + words[-1:]):
                notes.append(f"{name} is not named anywhere in this transcript: it may be an earlier name of the company, or a call of another company filed under {sym}.")
            opening = " ".join(said for _, said in turns[:3])
            if not call["kind"] and (kind := re.search(r"(?i)\bpost[- ]earnings\b[^.]{0,20}\bcall\b|\bpress conference\b", opening)):
                title += " (press conference)" if "press" in kind.group().lower() else " (post-earnings call)"
            if call.get("unsure"):
                notes.append("The company held more than one call on this report, and the archive does not say which one this is: the opening words tell.")
            notes.append("DefeatBeta names the speakers but not their roles, and gives no times. Its transcripts can hold mistakes.")
        elif call.get("saved") and call is not calls[0]:
            notes.append(f"Saved on this computer on {call['saved']}, when it was the company's newest call.")
        if split:
            notes.append("Where the questions start is worked out here from the words that open them; the source does not mark it.")
        same_day = [c for c in calls if c is not call and c.get("event") and not _readable(c) and _apart(c["date"], call["date"]) <= 1]
        if same_day:
            notes.insert(0, f"Yahoo Finance lists another call of {same_day[0]['date']}, {_title(same_day[0])}" + (": its text could not be read now." if failed else ", and gives its text to subscribers only."))
        if not report and _apart(call["date"], calls[0]["date"]) > NEAR_DAYS:
            notes.insert(0, f"The newest call, {_title(calls[0])} on {calls[0]['date']}, " + ("could not be read now: a source did not answer." if failed else "has no text yet."))
        before = _before(calls, call)               # first: a digest for an AI model keeps the notes, not the lists
        notes.insert(0, f"{title} call of {call['date']}." + (f" The report before it: {_key(before)}" + ("." if _readable(before) else ", whose text could not be read now." if failed else ", whose text is not available.") if before else ""))
    elif failed and (call is None or not call.get("archive")):
        raise failed                                       # the source that would have it did not answer: not a gap
    else:
        what = f"the {title} call of {call['date']}" if call else f"a call matching \u201c{str(report)[:40]}\u201d"
        why = "Yahoo Finance gives the text of the newest call only" + (", and the archive has U.S. tickers only: a company with a U.S. listing (as SAP for SAP.DE) has its earlier calls "
                                                                        "under that ticker." if C.non_us_listing(sym) else ", and the archive does not have this one.")
        other = next((c for c in calls if call and c is not call and c.get("unsure") and not c.get("parts") and _apart(c["date"], call["date"]) <= NEAR_DAYS), None)
        if other:
            why = f"The archive has the text of one call on this report and does not say which: it is listed as {_title(other)}, {other['date']}."
        notes.append(f"No text of {what} for {sym}. " + (why if call else "Choose one of the calls listed."))
    out = {"results": rows, "symbol": sym, "company": name, "quarters": _keys([c for c in calls if _readable(c)]), "quarters_missing": _keys([c for c in calls if not _readable(c)]),
           "listen": _listen(sym), "notes": notes, "sources": [_source("archive" if archived else "yahoo", sym, (call or {}).get("url") or "")] if rows else static_sources(None, {"symbol": sym, "source": use})}
    if call:
        out["call"] = {"key": _key(call), "title": title, "date": call["date"], "from": "archive" if archived and rows else "yahoo" if rows else None}
    return {**out, "as_of": call["date"]} if rows else {**out, "as_of_na": "No transcript of this call is available."}
