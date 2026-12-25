"""Bills of the U.S. Congress in plain words (no key).

/x/congress_bills            what moved in the last days, or the bills about a topic or with a number
/x/congress_bill             one bill: where it stands, the steps it has taken, what it does, who is behind it
/x/congress_bill_actions     everything that happened to it, newest first
/x/congress_bill_people      its sponsor and cosponsors
/x/congress_bill_committees  the committees it went to
/x/congress_bill_texts       its printed versions
/x/congress_bill_choices     choices of the Bill picker at the top of the dashboard
/x/congress_start            what the pickers open on when nothing was chosen

The list of bills comes from the data service, which keeps GovInfo's bill status files (terminal/congress_store.py). One bill is
read from its own GovInfo file. Where a bill stands is worked out from the text of its actions; the official wording is always
beside it, and an action no rule knows is called "Other step", never guessed.
"""

from __future__ import annotations

import datetime as dt
import html
import re
import time
import xml.etree.ElementTree as ET

import composite as C
from congress_store import FIRST_BULK_CONGRESS, began, sitting, young

GOV = "https://www.govinfo.gov"
TYPES = {"hr": "H.R.", "s": "S.", "hjres": "H.J.Res.", "sjres": "S.J.Res.", "hconres": "H.Con.Res.", "sconres": "S.Con.Res.", "hres": "H.Res.", "sres": "S.Res."}
PAGES = {"hr": "house-bill", "s": "senate-bill", "hjres": "house-joint-resolution", "sjres": "senate-joint-resolution", "hconres": "house-concurrent-resolution",
         "sconres": "senate-concurrent-resolution", "hres": "house-resolution", "sres": "senate-resolution"}
LAWMAKING = ("hr", "s", "hjres", "sjres")           # the others cannot become law
KINDS = {"law": "Bills that can become law", "all": "Bills and resolutions"}
DAY_OPTIONS = {"7": "7 days", "14": "14 days", "30": "30 days", "90": "90 days"}
LIST_TTL, BILL_TTL = 600, 600
MAX_ROWS = 400
WHOLE = 100_000                                     # a whole Congress: the data service then adds each bill's votes (congress_store.WHOLE)
PARTIES = {"R": "Republican", "D": "Democrat", "I": "Independent"}
_BILL = re.compile(r"^(?:(\d{2,3})(?:th|st|nd|rd)?(?:congress)?-?)?(hjres|sjres|hconres|sconres|hres|sres|hr|s)-?([1-9]\d{0,5})$")


def _bad(msg):
    return C.CompositeError(msg, kind="input", status=400)


def _today():
    """The date in Washington."""
    try:
        from zoneinfo import ZoneInfo
        return dt.datetime.now(ZoneInfo("America/New_York")).date()
    except Exception:  # noqa: BLE001  no time zone data on this machine: standard time
        return (dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=5)).date()


def now_congress():
    return sitting(_today())


def fresh():
    """True in the first months of a Congress: what the one before it did last is still news, and the sources have little of the new one."""
    return young(_today())


def nth(n):
    return f"{n}{'th' if n % 100 in (11, 12, 13) else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


# ---------------------------------------------------------------- bill numbers
def parse_bill(text):
    """'H.R. 1', 'hr1', 'S.J.Res. 4', '118-hr-2' -> (congress, type, number); None when it is not a bill number."""
    m = _BILL.match(re.sub(r"[\s.,]+", "", str(text or "").lower()))
    return (int(m[1]) if m[1] else now_congress(), m[2], int(m[3])) if m else None


def bill_id(key):
    return f"{key[0]}-{key[1]}-{key[2]}"


def number(key):
    """The number as people write it; an earlier Congress is named."""
    return f"{TYPES[key[1]]} {key[2]}" + ("" if key[0] == now_congress() else f" ({key[0]}th)")


def asked_bill(value):
    """The bill a card was asked for; without one, the bill that moved last (what the picker opens on)."""
    if str(value or "").strip():
        key = parse_bill(value)
        if not key:
            raise _bad(f"'{str(value)[:30]}' is not a bill number. Write it like H.R. 1, S. 5 or 118-hr-2; to look for a topic, use Find a bill.")
        return key
    first = _moved(30, "law")
    if not first:
        raise C.CompositeError("Choose a bill: click one in any list, or pick it at the top.", kind="input", status=400)
    return parse_bill(first[0]["bill_id"])


def page_url(key):
    return f"https://www.congress.gov/bill/{nth(key[0])}-congress/{PAGES[key[1]]}/{key[2]}"


# ---------------------------------------------------------------- where a bill stands, from the wording of an action
# (key, plain words by the chamber the bill began in: House bill, Senate bill), first match wins
_RULES = (
    ("law", r"became (?:public|private) law", "Became law"),
    ("veto", r"vetoed|pocket veto", "Vetoed"),
    ("signed", r"signed by president", "Signed by the President"),
    ("president", r"presented to president", "At the White House"),
    ("rule_failed", r"^rule h\.? ?res\.? ?\d+ failed", "House debate rule failed"),
    ("calendar", r"^rule h\.? ?res\.? ?\d+ passed|^rules committee resolution", "Waiting for a House vote"),       # the terms of its debate, not the bill
    ("discharge", r"^on motion to (?:re)?commit\b", "A vote to send it back to committee"),
    ("calendar", r"motion to proceed.*(?<!not )agreed to in senate", "Taken up by the Senate"),
    ("discharge", r"motion to discharge.*(?:rejected|not agreed|failed)", "A vote to take it out of committee failed"),
    ("blocked", r"motion to proceed.*(?:rejected|not agreed)|cloture.*not invoked|failed.*cloture", "Blocked in the Senate"),
    ("failed", r"failed of passage|\bfailed (?:by|passage)|\bfailed\b.*(?:yeas and nays|voice vote|recorded vote)|resolution (?:failed|not agreed)", "Voted down"),
    ("back", r"message on senate action sent to the house", ("Passed by both chambers", "Passed by the Senate")),
    ("back", r"^(?:senate|house) agreed to (?:the )?(?:house|senate) amendments?\b", "Passed by both chambers"),
    ("back", r"message on house action received in senate", ("Passed by the House", "Passed by both chambers")),
    ("returned", r"^veto message", "Vetoed, sent back to Congress"),
    ("other_chamber", r"received in the senate.*(?:calendar)", "Passed by the House, on the Senate calendar"),
    ("other_chamber", r"received in the senate.*referred", "Passed by the House, in a Senate committee"),
    ("other_chamber", r"received in the senate", "Passed by the House, waiting in the Senate"),
    ("other_chamber", r"held at the desk", ("Waiting at the House desk", "Passed by the Senate, waiting in the House")),
    ("passed", r"passed senate|passed/agreed to in senate|introduced in the senate.*\bpassed\b", "Passed by the Senate"),
    ("passed", r"passed house|passed/agreed to in house|suspend the rules and (?:pass|agree).*agreed to|on passage.*passed|^two-thirds of the members present having voted in the affirmative", "Passed by the House"),
    ("agreed", r"motion to table(?: the measure)? agreed to", "Set aside by the House"),
    ("agreed", r"(?:considered,? and|resolution(?:, as amended,?)?) agreed to|agreed to in (?:the )?(?:senate|house)", ("Agreed to by the House", "Agreed to by the Senate")),
    ("voted", r"motion to reconsider laid on the table", "Voted on in the House"),       # follows a vote that carried and one that failed
    ("calendar", r"placed on (?:the )?senate legislative calendar", "Waiting for a Senate vote"),
    ("calendar", r"placed on the (?:union|house|private|discharge) calendar", "Waiting for a House vote"),
    ("reported", r"(?:reported|to be reported) (?:adversely|unfavorably)", "Sent on by a committee, against its advice"),
    ("reported", r"ordered to be reported|\breported (?:\(amended\) )?by|^by senator .* from .*committee|reported to (?:house|senate)", "Approved by a committee"),
    ("reported", r"committee .*discharged|discharged by", "Taken out of committee"),
    ("subcommittee", r"forwarded by subcommittee", "Approved by a subcommittee"),
    ("hearing", r"hearings held|mark-?up session held|committee consideration", "Heard in committee"),
    ("discharge", r"motion to discharge", "Motion to take it out of committee"),
    ("committee", r"referred to|introduced in", "In committee"),
)
_RULES = tuple((k, re.compile(rx, re.I | re.S), w) for k, rx, w in _RULES)
STILL = ("committee", "other")                       # not a move: introduced and referred, or a formality
WEIGHT = {k: i for i, k in enumerate(("law", "veto", "signed", "president", "back", "passed", "other_chamber", "failed", "agreed", "voted", "returned", "blocked", "rule_failed", "calendar", "reported",
                                      "discharge", "subcommittee", "hearing", "committee", "other"))}


def standing(kind, action, step=False):
    """(key, plain words) of a bill whose last action reads so; with `step`, of that action alone (what one chamber did, not where the bill is)."""
    text = re.sub(r"\s+", " ", str(action or ""))
    for key, rx, words in _RULES:
        if rx.search(text):
            if step and key == "voted":
                return key, "Vote made final (reconsideration tabled)"
            words = words if isinstance(words, str) else words[0 if kind.startswith("h") else 1]
            words = words if step else _with_before(kind, key, words, text)
            return key, words if kind in LAWMAKING else words.replace("Passed by", "Agreed to by")
    return "other", "Other step"


def _with_before(kind, key, words, text):
    """The words of a vote with what must have come before it: the second chamber only votes on what the first has passed."""
    own, other = ("House", "Senate") if kind.startswith("h") else ("Senate", "House")
    named = re.search(r"\bin (?:the )?(house|senate)\b", text, re.I)
    vetoed = re.search(r"objections of the president|over (?:the )?(?:president's )?veto", text, re.I)
    if key in ("passed", "agreed"):
        where = named[1].title() if named else words.rsplit(" ", 1)[1]
        if vetoed:
            return f"Vetoed; the {where} voted to override it"
        return "Passed by both chambers" if where == other else words
    if key not in ("failed", "blocked"):
        return words
    where = "Senate" if key == "blocked" or re.search(r"yea-nay", text, re.I) else named[1].title() if named else "House"
    if vetoed:
        return f"Vetoed, and the {where} did not override it"
    theirs = re.search(r"agree to the (house|senate) amendment", text, re.I)
    if key == "failed" and theirs:
        return f"The {where} voted down the {theirs[1].title()}'s changes"
    did = "blocked" if key == "blocked" else "voted down"
    return f"Passed by the {own}, {did} in the {where}" if where == other else f"{did.capitalize()} in the {where}"


_MADE = re.compile(r"became (public|private) law no: (\d+-\d+)", re.I)


def placed(key, rec, sure=True):
    """The part of a list's row that says where a bill stands: as its page does (`stands`), in the closer words of the last action where the two agree.
    `sure` is False when only the last action is known."""
    last = last_action(rec) or {"text": "", "date": rec["introduced"]}
    k, words = stage(key, last["text"])
    where = stands(rec, key)[0]
    if where == "Law":
        k, words = "law", "Became law"
    elif where == "House debate rule failed":
        k, words = "rule_failed", where
    elif where in ("Out of committee", "Waiting for a House vote") and k in ("calendar", "reported") or ", now in the " in where and k == "other_chamber" or where == "In committee" and (k != "other" or not sure):
        pass
    else:
        k, words = ("committee" if where == "In committee" else "other_chamber" if ", now in the " in where else "back" if "both chambers" in where else k), where
    law = next((a for a in rec["actions"] if _MADE.search(a["text"])), None)
    return {"key": k, "stage": words, "action_date": last["date"], "action": last["text"], "law": law and {"date": law["date"], "text": law["text"]}}


def stage(key, action):
    """(key, plain words) by the last action alone; a bill of a Congress that has ended is expired, as its own page says."""
    k, words = standing(key[1], action)
    over = began(key[0] + 1)
    late = dt.timedelta(days=21) if k in ("president", "signed") else dt.timedelta(0)       # it can be signed after the Congress ends
    kept = k == "law" or key[1] in ("hres", "sres") and k in ("agreed", "passed", "voted") or key[1] in ("hconres", "sconres") and "both" in words
    return k, words if kept or _today() < over + late else "Expired"


# ---------------------------------------------------------------- the list of bills
def _bills_of(n):
    """Every bill and resolution of one Congress with its last action, newest action first."""
    def load():
        none = C.CompositeError(f"GovInfo has no bills of the {nth(n)} Congress yet.", kind="not_covered")
        try:
            got = C.api(C.V5, "uscongress/bills", _timeout=60, provider="congress_gov", congress=n, limit=WHOLE)
        except C.CompositeError as e:
            if e.kind == "not_covered" or re.search(r"\b404\b", str(e)):          # the files of a new Congress appear some days after it begins
                raise none from e
            raise
        out, rows = [], got if isinstance(got, list) else []
        sure = any(r.get("moves") for r in rows)              # the data service added each bill's votes (congress_store.py)
        for r in rows:
            key = parse_bill(r.get("bill_id"))
            if key:
                acts = _once([{"date": d, "code": c, "text": plain(t)} for d, c, t in r.get("moves") or [(r.get("latest_action_date"), "", r.get("latest_action"))]])
                out.append({"bill_id": bill_id(key), "bill": number(key), "title": clean_title(r.get("title")), "kind": key[1], "number": key[2],
                            **placed(key, {"actions": acts, "laws": [], "texts": [], "introduced": r.get("latest_action_date")}, sure)})
        if not out:
            raise none
        return _newest_first(out)
    return C.cache(("congress_bills", n, _today() >= began(n + 1)), LIST_TTL, load)


def _newest_first(rows):
    return sorted(rows, key=lambda r: (r["action_date"] or "", -WEIGHT[r["key"]], -r["number"]), reverse=True)


def listed():
    """The Congress the lists show: the sitting one, or the one before it while GovInfo has no bill of a new Congress."""
    n = now_congress()
    try:
        _bills_of(n)
    except C.CompositeError as e:
        if e.kind != "not_covered" or not fresh():
            raise
        return n - 1
    return n


def _all_bills():
    return _bills_of(listed())


def recent_bills():
    """The bills a list of the last days is made from: in the first months of a Congress also those of the one before."""
    rows, n = _all_bills(), now_congress()
    if fresh() and listed() == n:
        try:
            rows = _newest_first(rows + _bills_of(n - 1))
        except C.CompositeError as e:
            C.partial_from(e, f"bills of the {nth(n - 1)} Congress")
    return rows


def _changeover():
    """Said while one Congress follows another."""
    if not fresh():
        return []
    n = now_congress()
    said = f"The {nth(n)} Congress began on {fmt_day(began(n).isoformat())}"
    return [f"{said}; GovInfo has no bills of it yet. These are of the {nth(n - 1)}: what had not reached the President has expired."] if listed() != n else \
        [f"{said}. What had not reached the President before that day has expired and would have to start again."]


def clean_title(text):
    return re.sub(r"\s+", " ", html.unescape(str(text or ""))).strip()


def plain(text):
    """HTML (an action's links, a summary) as plain text."""
    s = re.sub(r"<li>\s*(?:<p>)?", "\n- ", str(text or ""), flags=re.I)
    s = re.sub(r"<(?:/p|/li|br\s*/?|/ul|/div)>", "\n", s, flags=re.I)
    s = html.unescape(re.sub(r"<[^>]+>", "", s)).replace("\xa0", " ")
    return re.sub(r" ?\n\s*", "\n", re.sub(r"[ \t]+", " ", s)).strip()


def _moved(days, kind):
    since = (_today() - dt.timedelta(days=days)).isoformat()
    return [r for r in recent_bills() if (r["action_date"] or "") >= since and r["key"] not in STILL and (kind == "all" or r["kind"] in LAWMAKING)]


def _found(query):
    """(rows, notes) for a bill number or words: titles that hold every word first, then GovInfo's search in the printed texts."""
    key = parse_bill(query)
    if key and key[0] != now_congress():
        return [dict(_row_of(record(key), key), found_in="Number")], []
    rows = _all_bills()
    if key or re.fullmatch(r"\d{1,5}", query):                   # a bare number: that number in every series
        want = int(query) if not key else key[2]
        hits = [dict(r, found_in="Number") for r in rows if r["number"] == want and (not key or r["kind"] == key[1])]
        if hits or not key:
            return sorted(hits, key=lambda r: list(TYPES).index(r["kind"])), []
        return [dict(_row_of(record(key), key), found_in="Number")], []          # newer than the list
    words = [w for w in re.findall(r"[\w'’-]+", query.lower()) if w not in ("the", "of", "and", "a", "an", "for", "to", "in", "on", "bill", "act")] or [query.lower()]
    hits = [dict(r, found_in="Title") for r in rows if all(w in r["title"].lower() for w in words)]
    seen, notes = {r["bill_id"] for r in hits}, []
    try:
        texts = C.cache(("congress_text_search", listed(), " ".join(words)), LIST_TTL, lambda: C.api(
            C.V5, "uscongress/search", _timeout=20, provider="congress_gov", query=" ".join(words), collection="BILLS", congress=listed(), limit=100))
        by_id = {r["bill_id"]: r for r in rows}
        for t in texts if isinstance(texts, list) else ():
            r = by_id.get(str(t.get("bill_id") or "").lower())
            if r and r["bill_id"] not in seen:
                seen.add(r["bill_id"])
                hits.append(dict(r, found_in="Text"))
    except C.CompositeError as e:
        C.partial_from(e, "GovInfo's search in the text of bills")
    return hits, notes


def _row_of(rec, key):
    return {"bill_id": bill_id(key), "bill": number(key), "title": rec["title"], **placed(key, rec)}


_settle = C.cf.ThreadPoolExecutor(max_workers=6, thread_name_prefix="congress-stage")
SETTLE_S = 6


def settled(rows):
    """The rows, with a bill just voted on or about to leave Congress read from its own file, which GovInfo rewrites hours before the archive the list is made of.
    One not read in time keeps the words of the list."""
    def one(r):
        key = parse_bill(r["bill_id"])

        def load():
            return placed(key, record(key))
        return C.cache(("congress_settled", r["bill_id"], r["action_date"], r["action"], r["stage"] == "Expired"), 6 * 3600, load)
    jobs = {r["bill_id"]: _settle.submit(one, r) for r in rows if r["key"] in ("voted", "back") or r["stage"].endswith("both chambers")}
    end, out = time.monotonic() + SETTLE_S, []
    for r in rows:
        try:
            out.append({**r, **jobs[r["bill_id"]].result(timeout=max(0.0, end - time.monotonic()))} if r["bill_id"] in jobs else r)
        except (C.cf.TimeoutError, C.CompositeError):
            out.append(r)
    return out


SRC_LIST = C.src("GovInfo", "bill status files of the Congress now sitting, checked every half hour", f"{GOV}/bulkdata/BILLSTATUS")


def congress_bills(q="", days="7", kind="law", **_):
    """Bills that moved beyond introduction in the last days, or the bills found for a topic or a number."""
    if kind not in KINDS:
        raise _bad(f"Choose a kind: {', '.join(KINDS)}.")
    if str(days) not in DAY_OPTIONS:
        raise _bad(f"Choose days: {', '.join(DAY_OPTIONS)}.")
    query = re.sub(r"\s+", " ", str(q or "")).strip()[:80]
    named = parse_bill(query) if query else None
    n = listed()
    if query:
        rows, notes = _found(query)
        if kind == "law" and not parse_bill(query):
            rows = [r for r in rows if r.get("kind") in LAWMAKING] or rows
        what = f"The bill numbered {number(named)}." if named else f"Bills of the {nth(n)} Congress for '{query}': title matches first, then bills whose text holds the words (GovInfo's search, up to 100 texts)."
        none = f"No bill of the {nth(n)} Congress found for '{query}'. Try fewer words, or a number such as H.R. 1."
    else:
        rows, notes = _moved(int(days), kind), []
        what = (f"Bills with a step beyond introduction in the last {days} days, newest first."
                + (f" {sum(1 for r in _all_bills() if r['key'] == 'committee'):,} others still wait in the committee they were first sent to." if n == now_congress() else ""))
        none = f"No bill moved beyond introduction in the last {days} days."
    notes = notes + _changeover()
    if len(rows) > MAX_ROWS:
        notes = notes + [f"The first {MAX_ROWS} of {len(rows):,} are shown."]
    shown = [{k: r.get(k) for k in ("bill", "title", "stage", "action_date", "action", "found_in", "bill_id")} for r in settled(rows[:MAX_ROWS])]
    if not query:
        shown.sort(key=lambda r: r["action_date"] or "", reverse=True)       # a bill's own file can carry a newer date than the list
        for r in shown:
            r.pop("found_in")
    out = {"results": shown, "sources": [SRC_LIST], "convention": what, "notes": notes, "empty": none}
    return dict(out, as_of=C.newest_date([r["action_date"] for r in shown])) if shown else dict(out, as_of_na=none)


def congress_laws(**_):
    """The laws of the sitting Congress, or of the one before until it has made one, newest first, under the name of the bill each one was."""
    rows, notes, printed, n = [], [], {}, now_congress()
    if fresh() and (listed() != n or not any(r["law"] for r in _bills_of(n))):
        notes.append(f"The {nth(n)} Congress, sitting since {fmt_day(began(n).isoformat())}, has made no law yet.")
        n -= 1
    try:
        got = C.api(C.V5, "uscongress/laws", _timeout=30, provider="congress_gov", congress=n, law_type="public", limit=1000)
        printed = {str(r.get("law_id")): r for r in got if isinstance(r, dict)} if isinstance(got, list) else {}
    except C.CompositeError as e:
        C.partial_from(e, "the printed text of the laws")
    for r in _bills_of(n):
        if r["law"]:
            m = _MADE.search(r["law"]["text"])
            text = printed.pop(m[2], None) if m[1].lower() == "public" else None
            rows.append({"date": r["law"]["date"], "law": f"{m[1].title()} Law {m[2]}", "title": r["title"], "bill": r["bill"], "pdf": text and text.get("pdf"), "law_id": text and m[2], "bill_id": r["bill_id"]})
    for number_, r in printed.items():                   # printed, but no bill in the list says so
        rows.append({"date": r.get("enacted_date"), "law": f"Public Law {number_}", "title": clean_title(r.get("title")), "bill": None, "pdf": r.get("pdf"), "law_id": number_, "bill_id": None})
    rows.sort(key=lambda r: (r["date"] or "", [int(x) for x in re.findall(r"\d+", r["law"])]), reverse=True)
    waiting = sum(1 for r in rows if not r["law_id"] and r["law"].startswith("Public"))
    if waiting:
        notes.append(f"{waiting} of them {'is' if waiting == 1 else 'are'} not printed yet: the bill's own text is on the Legislation tab.")
    out = {"results": rows, "sources": [SRC_LIST], "convention": f"{len(rows)} laws of the {nth(n)} Congress. The date is the day it became law.", "notes": notes,
           "empty": "No bill has become law in this Congress yet."}
    return dict(out, as_of=C.newest_date([r["date"] for r in rows])) if rows else dict(out, as_of_na=out["empty"])


# ---------------------------------------------------------------- one bill, from its own file
def _txt(el, path):
    x = el.find(path) if el is not None else None
    return (x.text or "").strip() if x is not None and x.text else ""


def xml_root(body, what):
    """The root of an XML document from a government site; a document type (entities) is refused."""
    raw = body if isinstance(body, bytes) else str(body).encode("utf-8")
    if b"<!DOCTYPE" in raw[:2000].upper() or b"<!ENTITY" in raw.upper():
        raise C.CompositeError(f"{what} is not in the expected form.", kind="upstream")
    try:
        return ET.fromstring(raw)
    except ET.ParseError:
        raise C.CompositeError(f"{what} could not be read.", kind="upstream") from None


def file_url(key):
    return f"{GOV}/bulkdata/BILLSTATUS/{key[0]}/{key[1]}/BILLSTATUS-{key[0]}{key[1]}{key[2]}.xml"


_LIBRARY = re.compile(r"^(?:Passed (?:Senate|House): |Passed (?:Senate|House) over veto:? (?=[A-Z])|Passed/agreed to in (?:Senate|House): |Failed of passage(?:/not agreed to)? in (?:Senate|House)(?: over veto)?:? "
                      r"|Resolving differences -- (?:Senate|House) actions: )")


def _once(actions):
    """The actions, each said once: the Library of Congress repeats a chamber's own line; its copy carries the code, so it stays, marked, for the steps."""
    out, seen = [], set()
    for a in actions:
        tag = (a["date"], _LIBRARY.sub("", a["text"]))
        if a["text"] and tag not in seen:
            seen.add(tag)
            out.append(a)
        elif a["code"]:
            out.append(dict(a, repeat=True))
    return out


def parse_record(body):
    """A GovInfo bill status file as plain data, actions newest first."""
    bill = xml_root(body, "GovInfo's file of this bill").find("bill")
    if bill is None:
        raise C.CompositeError("GovInfo's file of this bill holds no bill.", kind="upstream")
    actions = []
    for it in bill.findall("actions/item"):
        votes = [{"chamber": _txt(v, "chamber"), "session": _txt(v, "sessionNumber"), "roll": _txt(v, "rollNumber"), "url": _txt(v, "url")} for v in it.findall("recordedVotes/recordedVote")]
        actions.append({"date": _txt(it, "actionDate") or None, "time": _txt(it, "actionTime"), "text": plain(_txt(it, "text")), "type": _txt(it, "type"), "code": _txt(it, "actionCode"),
             "by": _txt(it, "sourceSystem/name"), "votes": votes})
    actions = _once(actions)
    person = lambda it, role: {"bioguide_id": _txt(it, "bioguideId") or None, "name": clean_title(f"{_txt(it, 'firstName')} {_txt(it, 'lastName')}").title() if _txt(it, "lastName").isupper()  # noqa: E731
                               else clean_title(f"{_txt(it, 'firstName')} {_txt(it, 'lastName')}") or _txt(it, "fullName"),
                               "party": PARTIES.get(_txt(it, "party"), _txt(it, "party") or None), "state": _txt(it, "state") or None, "district": _txt(it, "district") or None,
                               "role": role, "since": _txt(it, "sponsorshipDate") or None, "left": _txt(it, "sponsorshipWithdrawnDate") or None}
    committees = [{"committee": _txt(it, "name"), "code": _txt(it, "systemCode"), "chamber": _txt(it, "chamber"),
                   "activities": [(_txt(x, "name"), _txt(x, "date")[:10]) for x in it.findall("activities/item")]} for it in bill.findall("committees/item")]
    summaries = sorted(({"stage": _txt(s, "actionDesc"), "date": _txt(s, "actionDate"), "text": plain(_txt(s, "text") or _txt(s, "cdata/text"))}
                        for s in bill.findall("summaries/summary") + bill.findall("summaries/item")), key=lambda s: s["date"])
    return {
        "title": clean_title(_txt(bill, "title")), "introduced": _txt(bill, "introducedDate") or None, "updated": _txt(bill, "updateDate")[:10] or None, "actions": actions,
        "sponsors": [person(i, "Sponsor") for i in bill.findall("sponsors/item")], "cosponsors": [person(i, "Cosponsor") for i in bill.findall("cosponsors/item")],
        "committees": committees, "summary": summaries[-1] if summaries else None, "area": _txt(bill, "policyArea/name"),
        "laws": [f"{_txt(i, 'type')} {_txt(i, 'number')}" for i in bill.findall("laws/item")],
        "related": [{"congress": _txt(i, "congress"), "type": _txt(i, "type").lower(), "number": _txt(i, "number"), "title": clean_title(_txt(i, "title")),
                     "why": _txt(i, "relationshipDetails/item/type")} for i in bill.findall("relatedBills/item")],
        "costs": [{"title": clean_title(_txt(i, "title")), "date": _txt(i, "pubDate")[:10], "url": _txt(i, "url")} for i in bill.findall("cboCostEstimates/item")],
        "texts": [{"version": _txt(i, "type"), "date": _txt(i, "date")[:10] or None, "url": next((u.text for u in i.iter("url") if u.text), None)} for i in bill.findall("textVersions/item")],
    }


def record(key):
    """The bill's own file at GovInfo."""
    if key[0] < FIRST_BULK_CONGRESS:
        raise _bad(f"GovInfo's bill files start with the {FIRST_BULK_CONGRESS}th Congress (2003). For {number(key)}, open {page_url(key)}")

    def load():
        try:
            body = C.fetch(file_url(key), provider="govinfo", parse="bytes", max_bytes=30_000_000)
        except C.CompositeError as e:
            if getattr(e, "http_status", None) == 404:
                raise _bad(f"There is no {number(key)} in the {nth(key[0])} Congress. Check the type and the number.") from e
            raise
        return parse_record(body)
    return C.cache(("congress_bill", *key), BILL_TTL, load)


# the steps to a law, by the Library of Congress action code, else by wording; dates are the first of each
_STEPS = (("house", "Passed by the House", ("8000",), r"^passed/agreed to in house|^passed house|^on passage passed|^on motion to suspend the rules and pass.*agreed to"),
          ("senate", "Passed by the Senate", ("17000",), r"^passed/agreed to in senate|^passed senate"),
          ("president", "Sent to the President", ("28000",), r"^presented to president"),
          ("veto", "Vetoed", ("31000",), r"^vetoed by president"),
          ("law", "Became law", ("36000", "41000"), r"^became (?:public|private) law"))


def steps(rec):
    out = {}
    for key, _words, codes, rx in _STEPS:
        days = [a["date"] for a in rec["actions"] if a["date"] and (a["code"] in codes or re.search(rx, a["text"], re.I))]
        if days:
            out[key] = min(days)
    return out


def last_action(rec):
    """The newest action that says where the bill stands: a formality of the same day (a motion to reconsider, a message) does not hide a vote."""
    real = [a for a in rec["actions"] if not a.get("repeat")]
    newest = real[0]["date"] if real else None
    return min((a for a in real if a["date"] == newest), key=lambda a: WEIGHT[standing("hr", a["text"])[0]], default=None)


_TOOK = re.compile(r"^(?:senate|house) agreed\b.{0,120}?\bto the (?:house|senate) amendments?\b(?!.*\bwith an? amendment)|\bagree to the (?:house|senate) amendments? agreed to\b", re.I | re.S)


def _same_words(rec, second):
    """True when both chambers agreed on one text: it is printed as enrolled, the second chamber passed it without amendment, or one took the other's changes."""
    return any(_TOOK.search(a["text"]) for a in rec["actions"]) or any("enrolled" in t["version"].lower() for t in rec["texts"]) or any(
        re.match(rf"passed(?:/agreed to in)? {second}\b", a["text"], re.I) and re.search(r"without amendment|pass the bill agreed to", a["text"], re.I) for a in rec["actions"])


_RULE_ACTION = re.compile(r"^(?:rule h\.? ?res\.? ?\d+|rules committee resolution)", re.I)
_OUT_OF_COMM = re.compile(r"placed on (?:the )?(?:senate legislative|union|house|private|discharge) calendar|ordered to be reported|\breported (?:\(amended\) )?by|^by senator .* from .*committee|committee .*discharged|discharged by", re.I)


def stands(rec, key):
    """(plain words, what happens next) from every step the bill has taken."""
    done, last = steps(rec), last_action(rec)
    word_key, words = standing(key[1], last["text"] if last else "")
    end = began(key[0] + 1)
    end_day = fmt_day(end.isoformat())
    first, other = ("House", "Senate") if key[1].startswith("h") else ("Senate", "House")
    if "law" in done:
        return "Law", f"It is {rec['laws'][0]}." if rec["laws"] else "It is law."
    if key[1] in ("hres", "sres") and word_key in ("agreed", "passed", "voted"):
        return words, "A resolution of one chamber needs no other vote and does not become law."
    if key[1] in ("hconres", "sconres") and "house" in done and "senate" in done:
        return "Agreed to by both chambers", "A concurrent resolution does not go to the President and does not become law."
    if "veto" in done and _today() < end:
        return words if words.startswith("Vetoed") else "Vetoed", "It becomes law only if two thirds of each chamber vote for it again."
    if "president" in done and "veto" not in done and _today() < end + dt.timedelta(days=21):       # it can be signed after the Congress ends
        return "At the White House", "The President has ten days, Sundays not counted, to sign or veto it."
    if _today() >= end:
        return "Expired", f"The {nth(key[0])} Congress ended on {end_day} before it became law; it would have to start again."
    limit = f"If it is not law by {end_day}, when this Congress ends, it has to start again."
    if key[1] in ("hres", "sres"):
        return words, "It concerns one chamber only and does not become law."
    if word_key in ("failed", "blocked"):            # the newest vote, whatever the bill had passed before
        return words, ("Both chambers have passed it, but not the same text. " if "house" in done and "senate" in done else "") + f"It can be brought up again. {limit}"
    if word_key == "rule_failed":
        return "House debate rule failed", f"The House rejected the rule for debating it; it needs a new rule or a suspension vote. {limit}"
    if "house" in done and "senate" in done:
        if _same_words(rec, other):
            return "Passed by both chambers", f"Both agreed on the same text; it goes to the President next. {limit}"
        return "Passed by both chambers", f"Both must agree on the same text; then it goes to the President. {limit}"
    if first.lower() in done:
        return f"Passed by the {first}, now in the {other}", f"The {other} has to pass the same text. {limit}"
    if word_key in ("calendar", "reported"):
        if word_key == "calendar" and last and _RULE_ACTION.search(last["text"]) and not any(_OUT_OF_COMM.search(a["text"]) for a in rec["actions"]):
            return "Waiting for a House vote", f"The House Rules Committee set terms for floor debate. {limit}"
        return "Out of committee", f"The {first} can now take it up. {limit}"
    if word_key in ("committee", "other"):
        return "In committee", f"The committee has to act before the {first} votes. {limit}"
    return words, limit


def fmt_day(iso):
    try:
        d = dt.date.fromisoformat(str(iso)[:10])
    except ValueError:
        return str(iso or "")
    return f"{d:%b} {d.day}, {d.year}"


def _esc(text):
    """Text from a file inside our markdown: no markup of its own."""
    return re.sub(r"([\\`*_\[\]|#<>])", lambda m: {"|": "/", "<": "‹", ">": "›"}.get(m[1], ""), str(text or "")).strip()


def src_bill(key):
    return C.src("GovInfo", f"bill status file of {number(key)}", file_url(key))


def _dated(rec, extra=()):
    d = C.newest_date([a["date"] for a in rec["actions"]] + [rec["introduced"], *extra])
    return {"as_of": d} if d else {"as_of_na": "The bill's file has no dated action."}


def congress_bill(bill_id="", **_):
    """One bill on one page."""
    key = asked_bill(bill_id)
    rec = record(key)
    where, then = stands(rec, key)
    done, last = steps(rec), last_action(rec)
    md = [f"## {number(key)} · {_esc(rec['title'])}", f"**{where}.** {then}"]
    if last:
        md.append(f"Last action, {fmt_day(last['date'])}: {_esc(last['text'])}")
    path = [("Introduced", rec["introduced"])] + [(w, done.get(k)) for k, w, *_r in _STEPS if k != "veto" or "veto" in done]
    if key[1].startswith("s"):
        path[1], path[2] = path[2], path[1]
    if key[1] in ("hres", "sres"):
        path = path[:2]
    elif key[1] in ("hconres", "sconres"):
        path = path[:3]
    md += ["| Step | Date |\n|---|---|\n" + "\n".join(f"| {w} | {fmt_day(d) if d else 'not yet' if where != 'Expired' else 'no'} |" for w, d in path)]
    if rec["sponsors"]:
        s = rec["sponsors"][0]
        backers = [p for p in rec["cosponsors"] if not p["left"]]
        by = {}
        for p in backers:
            by[p["party"]] = by.get(p["party"], 0) + 1
        split = ", ".join(f"{n} {k}{'s' if n > 1 else ''}" for k, n in sorted(by.items(), key=lambda kv: -kv[1]) if k)
        md.append(f"**Sponsor:** {_esc(s['name'])} ({s['party']}, {s['state']})" + (f", with {len(backers)} cosponsor{'s' if len(backers) > 1 else ''}: {split}." if backers else ", no cosponsors."))
    if rec["area"]:
        md.append(f"**Subject:** {_esc(rec['area'])}")
    if rec["summary"] and rec["summary"]["text"]:
        text = re.sub(r"\n(?!- )|(?<!\n)\n(?=- )", "\n\n", _esc(rec["summary"]["text"]))
        text = re.sub(r"(?m)^(- [^\n]*)\n\n(?=- )", r"\1\n", text)
        head = _esc(rec["title"])
        text = re.sub(r"^ of \d{4}(?=\s)", "", text[len(head):]).strip() if text.lower().startswith(head.lower()) else text       # the summary's title may carry the year
        md.append(f"### What it does\n\n{text[:2500].rsplit(' ', 1)[0] + ' …' if len(text) > 2500 else text}\n\nSummary by the Congressional Research Service ({_esc(rec['summary']['stage'])}, {fmt_day(rec['summary']['date'])}).")
    else:
        md.append("### What it does\n\nThe Congressional Research Service has not written its summary yet. Open the text below.")
    rel = [r for r in rec["related"] if r["type"] in TYPES and str(r["number"]).isdigit() and str(r["congress"]).isdigit()][:8]
    if rel:
        md.append("### Related bills\n\n" + "\n".join(f"- {number((int(r['congress']), r['type'], int(r['number'])))}: {_esc(r['title'])} ({_esc(r['why']).lower() or 'related'})" for r in rel))
    if rec["costs"]:
        c = rec["costs"][-1]
        if C_URL.match(c["url"]):
            md.append(f"**Cost:** [Congressional Budget Office estimate of {fmt_day(c['date'])}]({c['url']})")
    md.append(f"[{number(key)} on Congress.gov]({page_url(key)})")
    return {"content": "\n\n".join(md), "bill_id": f"{key[0]}-{key[1]}-{key[2]}", "sources": [src_bill(key)], **_dated(rec)}


C_URL = re.compile(r"^https://(?:www\.)?(?:cbo\.gov|congress\.gov|govinfo\.gov)/[^\s()]+$")


OTHER_STEPS = {"Committee": "In committee", "Discharge": "Taken out of committee", "Calendars": "On a calendar", "IntroReferral": "Introduced or referred", "President": "At the White House",
               "ResolvingDifferences": "Settling differences between the chambers", "BecameLaw": "Became law", "Veto": "Vetoed"}


def congress_bill_actions(bill_id="", **_):
    """What happened to the bill, newest first, each action once."""
    key = asked_bill(bill_id)
    rec = record(key)
    from composite.gov import votes as V          # votes.py imports this module
    rows = []
    for a in rec["actions"]:
        if a.get("repeat"):
            continue
        k, words = standing(key[1], a["text"], step=True)
        v = a["votes"][0] if a["votes"] else None
        where = "Senate" if re.search(r"\bsenate\b", a["by"], re.I) else "House" if re.search(r"\bhouse\b", a["by"], re.I) else None
        rows.append({"date": a["date"], "step": words if k != "other" else OTHER_STEPS.get(a["type"], "On the floor"), "action": a["text"], "chamber": where,
                     "vote": V.vote_label(v["chamber"], v["roll"]) if v else None, "vote_id": V.vote_id(key[0], v["chamber"], v["session"], v["roll"]) if v else None})
    return {"results": rows, "sources": [src_bill(key)], "convention": f"{number(key)}: {rec['title']}", "empty": "No action is recorded yet.", **_dated(rec)}


def congress_bill_people(bill_id="", **_):
    key = asked_bill(bill_id)
    rec = record(key)
    rows = [{"name": p["name"], "role": p["role"] if not p["left"] else f"Withdrew {fmt_day(p['left'])}", "party": p["party"], "state": p["state"], "district": C.num(p["district"]),
             "since": p["since"] or rec["introduced"], "bioguide_id": p["bioguide_id"]} for p in rec["sponsors"] + rec["cosponsors"]]
    return {"results": rows, "sources": [src_bill(key)], "convention": f"{number(key)}: {rec['title']}", "empty": "No sponsor is recorded yet.", **_dated(rec)}


def congress_bill_committees(bill_id="", **_):
    key = asked_bill(bill_id)
    rec = record(key)
    rows = []
    for c in rec["committees"]:
        acts = sorted((a for a in c["activities"] if a[1]), key=lambda a: a[1], reverse=True)
        rows.append({"committee_name": full_committee(c["committee"], c["chamber"]), "did": ", ".join(dict.fromkeys(DID.get(a[0].lower(), a[0].lower()) for a in reversed(acts))).capitalize() or None,
                     "date": acts[0][1] if acts else None, "committee": c["code"] or None})
    return {"results": rows, "sources": [src_bill(key)], "convention": f"{number(key)}: {rec['title']}",
            "empty": "No committee is recorded: it went straight to the floor, or its file is not complete yet.", **_dated(rec)}


DID = {"referred to": "sent here", "markup by": "marked up", "reported by": "sent on to the floor", "discharged from": "taken out of the committee", "hearings by": "hearing held",
       "reported original measure": "wrote the bill"}
VERSIONS = {"introduced in": "As introduced", "reported in": "As a committee sent it on", "engrossed in house": "As passed by the House", "engrossed in senate": "As passed by the Senate",
            "engrossed amendment": "Changes made by the other chamber", "received in": "As the other chamber received it", "referred in": "As sent to the other chamber's committee",
            "placed on calendar": "As it waits for a vote", "enrolled": "Final text, as sent to the President", "public law": "The law"}


def full_committee(name, chamber):
    """'Agriculture Committee', 'House' -> 'House Agriculture Committee'."""
    name = clean_title(name)
    return name if not chamber or name.lower().startswith((chamber.lower(), "joint")) else f"{chamber} {name}"


def congress_bill_texts(bill_id="", **_):
    key = asked_bill(bill_id)
    rec = record(key)
    rows = []
    for t in rec["texts"]:
        m = re.search(r"/(BILLS-\d+[a-z]+\d+[a-z]+\d*)\.xml$", t["url"] or "")
        rows.append({"what": next((w for k, w in VERSIONS.items() if t["version"].lower().startswith(k)), t["version"]), "version": t["version"], "date": t["date"], "url": f"{GOV}/content/pkg/{m[1]}/pdf/{m[1]}.pdf" if m else t["url"]})
    return {"results": rows, "sources": [src_bill(key)], "convention": f"{number(key)}: {rec['title']}", "empty": "The text is not printed yet; it follows some days after the bill is introduced.", **_dated(rec)}


# ---------------------------------------------------------------- the pickers at the top
def short(text, n=70):
    return text if len(text) <= n else text[:n].rsplit(" ", 1)[0] + "…"


def congress_bill_choices(bill_id="", **_):
    """The bill picked, then the bills that moved in the last 30 days."""
    rows = _moved(30, "all")[:MAX_ROWS]
    opts = [{"label": f"{r['bill']} · {short(r['title'])}", "value": r["bill_id"], "extra": f"{r['title']} ({r['stage']})"} for r in rows]
    key = parse_bill(bill_id)
    if key and all(o["value"] != f"{key[0]}-{key[1]}-{key[2]}" for o in opts):
        row = next((r for r in recent_bills() if r["bill_id"] == f"{key[0]}-{key[1]}-{key[2]}"), None)
        title = row["title"] if row else ""
        if not row:
            try:
                title = record(key)["title"]
            except C.CompositeError as e:
                C.partial_from(e, "the title of the bill picked")
        opts.insert(0, {"label": number(key) + (f" · {short(title)}" if title else ""), "value": f"{key[0]}-{key[1]}-{key[2]}"})
    return {"results": opts, "sources": [SRC_LIST], **({"as_of": rows[0]["action_date"]} if rows else {"as_of_na": "No bill moved in the last 30 days."})}


def congress_start(**_):
    """What the pickers open on: the bill that moved last, its sponsor, its first committee, the newest roll call."""
    out = {"results": []}
    key = asked_bill("")
    out["bill_id"] = f"{key[0]}-{key[1]}-{key[2]}"
    try:
        rec = record(key)
        out["bioguide_id"] = next((p["bioguide_id"] for p in rec["sponsors"] if p["bioguide_id"]), None)
        out["committee"] = next((c["code"] for c in rec["committees"] if c["code"].endswith("00")), None)
    except C.CompositeError as e:
        C.partial_from(e, "the sponsor of the bill that moved last")
    from composite.gov import votes as V
    try:
        out["vote_id"] = V.newest_vote()
    except C.CompositeError as e:
        C.partial_from(e, "the newest roll call")
    try:
        out["law_id"] = next((r["law_id"] for r in congress_laws()["results"] if r["law_id"]), None)
    except C.CompositeError as e:
        C.partial_from(e, "the newest law")
    try:
        got = C.api(C.V5, "uscongress/amendments", _timeout=30, provider="congress_gov", limit=1)
        out["amendment_id"] = str(got[0].get("amendment_id") or "").lower() or None if isinstance(got, list) and got else None
    except C.CompositeError as e:
        C.partial_from(e, "the newest amendment")
    return dict(out, sources=[SRC_LIST, V.SRC_VOTEVIEW], as_of_na="The choices the pickers open on, not dated data.")


def static_sources(name=None, params=None):
    return [SRC_LIST]
