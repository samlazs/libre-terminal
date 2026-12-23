"""What the U.S. Congress has scheduled next (no key).

/x/congress_schedule  the next sitting of each chamber, bills on the House floor this week, committee meetings of both chambers

  docs.house.gov/billsthisweek    the Majority Leader's list of bills the House may take up in the week (404 until a week is published)
  docs.house.gov/Committee        meetings of House committees by day, with title, time and room
  Congressional Record            its Daily Digest names the next sitting of each chamber and the next day's Senate and joint meetings
senate.gov, which has the Senate's own hearing list, refuses automated readers: Senate meetings are known one sitting day ahead."""

from __future__ import annotations

import datetime as dt
import html
import re

import composite as C
from composite.gov import congress as B, votes as V

HOUSE = "https://docs.house.gov"
KINDS = {"all": "Everything", "floor": "Sittings and House floor", "committee": "Committee meetings"}
AHEAD = 12                                           # days of House committee meetings read
SRC_FLOOR = C.src("U.S. House", "bills this week", f"{HOUSE}/floor/")
SRC_MEETINGS = C.src("U.S. House", "committee calendar", f"{HOUSE}/Committee/Calendar/ByWeek.aspx")
SRC_DIGEST = C.src("Congressional Record", "Daily Digest", "https://www.govinfo.gov/app/collection/crec")
MONTHS = {m: i for i, m in enumerate(("january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"), 1)}


def _date_after(day, words):
    """The first date after `day` written like 'December 24' (the Digest leaves the year out)."""
    m = re.search(r"([A-Za-z]+) (\d{1,2})(?:, (\d{4}))?", words)
    if not m or m[1].lower() not in MONTHS:
        return None
    try:
        d = dt.date(int(m[3] or day.year), MONTHS[m[1].lower()], int(m[2]))
    except ValueError:
        return None
    return d if m[3] or d >= day else d.replace(year=d.year + 1)


def clock(text):
    """'2:30 p.m.', '10:00 AM', '12 noon' -> '14:30', '10:00', '12:00'; None when it is no time."""
    t = str(text or "").lower().replace(".", "").strip()
    if t in ("12 noon", "noon"):
        return "12:00"
    m = re.fullmatch(r"(\d{1,2})(?::(\d\d))? ?(am|pm)", t)
    if not m or not 1 <= int(m[1]) <= 12:
        return None
    return f"{int(m[1]) % 12 + (12 if m[3] == 'pm' else 0):02d}:{m[2] or '00'}"


def when(row, today):
    """'This week', 'Wed Dec 23, 10:00 am': the day and Washington time as people say them."""
    d = dt.date.fromisoformat(row["date"])
    if row["what"] == "On the floor this week":
        return "This week" if d <= today else f"Week of {d:%b} {d.day}"
    if not row["time"]:
        return f"{d:%a %b} {d.day}"
    h, m = int(row["time"][:2]), row["time"][3:]
    return f"{d:%a %b} {d.day}, {h % 12 or 12}:{m} {'am' if h < 12 else 'pm'}"


def flat(text):
    return re.sub(r"\s+", " ", str(text or "")).strip()


# ---------------------------------------------------------------- bills on the House floor this week
def parse_floor(body):
    root = B.xml_root(body, "The House's list of bills this week")
    week, rows = root.get("week-date"), []
    for cat in root.iter("category"):
        for it in cat.iter("floor-item"):
            if it.get("remove-date"):
                continue
            label = flat(B._txt(it, "legis-num"))
            m = re.search(r"\b((?:H|S)\.? ?(?:J\.? ?|Con\.? ?)?(?:R(?:es)?\.?)? ?\d+)\s*$", label, re.I)
            key = B.parse_bill(m[1]) if m else None
            url = next((f.get("doc-url") for f in it.iter("file") if str(f.get("doc-type")).upper() == "PDF"), None)
            rows.append({"date": week, "time": None, "chamber": "House", "what": "On the floor this week", "title": html.unescape(flat(B._txt(it, "floor-text"))) or None,
                         "bill": label or None, "bill_id": B.bill_id(key) if key else None, "committee_name": None, "committee": None, "place": flat(cat.get("type")) or None, "url": url})
    return rows


def floor(day):
    """The week's list; [] before it is published."""
    monday = day - dt.timedelta(days=day.weekday())
    stamp = f"{monday:%Y%m%d}"

    def load():
        try:
            return parse_floor(C.fetch(f"{HOUSE}/billsthisweek/{stamp}/{stamp}.xml", provider="house_docs", parse="bytes", max_bytes=20_000_000))
        except C.CompositeError as e:
            if getattr(e, "http_status", None) == 404:
                return []
            raise
    return C.cache(("house_floor", stamp), 1800, load)


# ---------------------------------------------------------------- House committee meetings, a page a day
_MEETING = re.compile(r'<a href="ByEvent\.aspx\?EventID=(\d+)"[^>]*?>\s*(.*?)</a>\s*<br />\s*<span class="text-tiny"[^>]*>(.*?)</span>\s*</td>\s*<td>(.*?)</td>\s*<td>(.*?)</td>', re.S)


def parse_day(page, day):
    if "Committee" not in page:
        raise C.CompositeError("The House committee calendar is not in the expected form.", kind="upstream")
    text = lambda s: flat(html.unescape(re.sub(r"<[^>]+>", " ", s)))  # noqa: E731
    page = re.sub(r'(<a href="ByEvent\.aspx\?EventID=\d+")\s+title=".*?">', r"\1>", page, flags=re.S)       # the title attribute holds unescaped quotes
    rows = []
    for event, title, who, at, room in _MEETING.findall(page):
        rows.append({"date": day.isoformat(), "time": clock(text(at)), "chamber": "House", "what": "Committee meeting", "title": text(title).strip('"') or None, "bill": None, "bill_id": None,
                     "committee_name": text(who), "committee": None, "place": text(room) or None, "url": f"{HOUSE}/Committee/Calendar/ByEvent.aspx?EventID={event}"})
    return rows


def house_day(day):
    return C.cache(("house_meetings", day.isoformat()), 1800, lambda: parse_day(
        C.fetch(f"{HOUSE}/Committee/Calendar/ByDay.aspx?DayID={day:%m%d%Y}", provider="house_docs", parse="text", max_bytes=3_000_000), day))


# ---------------------------------------------------------------- the Daily Digest of the Congressional Record
def digest_text(page):
    """The printed text of a granule, without its heading lines."""
    s = html.unescape(re.sub(r"<[^>]+>", "", page)).replace("\x00", "").replace("\r", "")
    return re.sub(r"\[\[Page [^\]]*\]\]", "", s)


def next_sittings(text, issued):
    """The 'Next Meeting of the SENATE / HOUSE' box."""
    rows = []
    for name, chamber in (("SENATE", "Senate"), ("HOUSE OF REPRESENTATIVES", "House")):
        m = re.search(rf"Next Meeting of the {name}\s*\n\s*(.+?), \w+, ([A-Z][a-z]+ \d{{1,2}})\s*\n(.*?)(?=Next Meeting of the|\n_{{5,}}|\n\s*Extensions of Remarks|\Z)", text, re.S)
        day = _date_after(issued, m[2]) if m else None
        if not day:
            continue
        plan = re.search(r"Program for [^:]+:\s*(.+)", m[3], re.S)
        rows.append({"date": day.isoformat(), "time": clock(m[1]), "chamber": chamber, "what": "Next sitting", "title": flat(plan[1]) if plan else None, "bill": None, "bill_id": None,
                     "committee_name": None, "committee": None, "place": f"{chamber} Chamber", "url": None})
    return rows


def next_meetings(text, issued):
    """Senate and joint committee meetings of the next day ('COMMITTEE MEETINGS FOR ...'); the House has its own calendar."""
    m = re.search(r"COMMITTEE MEETINGS FOR\s+\w+,\s+([A-Z]+ \d{1,2}, \d{4})", text)
    day = _date_after(issued, m[1]) if m else None
    if not day:
        return []
    rows, body = [], text[m.end():]
    parts = re.split(r"^ {12,}(Senate|House|Joint Meetings?)\s*$", body, flags=re.M)
    for where, block in zip(parts[1::2], parts[2::2]):
        if where == "House":
            continue
        name = None
        for para in re.split(r"\n(?=  \S)", "\n" + block.strip("\n")):
            p = flat(para)
            head = re.match(r"((?:Select |Special |Joint |Permanent )?(?:Committee|Commission)\b[^:]*|Joint Economic Committee): (.+)", p)
            if head:
                name, p = head[1], head[2]
            elif not name or not re.match(r"Subcommittee|Full Committee|Committee|business meeting|to ", p):
                continue
            at = re.search(r"^(.*), (\d{1,2}(?::\d\d)? [ap]\.m\.|12 noon), (.+?)\.?$", p)
            rows.append({"date": day.isoformat(), "time": clock(at[2]) if at else None, "chamber": "Senate" if where == "Senate" else "Joint", "what": "Committee meeting",
                         "title": (at[1] if at else p)[:1].upper() + (at[1] if at else p)[1:], "bill": None, "bill_id": None, "committee_name": name, "committee": None,
                         "place": at[3] if at else None, "url": None})
    return rows


def issue(day):
    """{sittings, meetings} from the Record printed on `day`; None when none was. A printed issue never changes: kept on disk."""
    pkg = f"CREC-{day.isoformat()}"

    def load():
        try:
            mods = C.fetch(f"{B.GOV}/metadata/pkg/{pkg}/mods.xml", provider="govinfo", parse="text", max_bytes=40_000_000)
        except C.CompositeError as e:
            if getattr(e, "http_status", None) == 404:
                return {"none": True}
            raise
        grans, out = {}, {"sittings": [], "meetings": []}
        for m in re.finditer(r'ID="id-(CREC-[\d-]+-pt\d+-PgD[\d-]+)".*?<title>([^<]*)</title>', mods, re.S):
            grans[m[1]] = m[2]
        if not grans:                                        # a day without an issue answers with GovInfo's error page
            return {"none": True}
        for gid, title in grans.items():                     # the next sittings stand on the Digest's last page, whatever its title
            if gid != list(grans)[-1] and "COMMITTEE MEETINGS FOR" not in title:
                continue
            url = f"{B.GOV}/content/pkg/{pkg}/html/{gid}.htm"
            text = digest_text(C.fetch(url, provider="govinfo", parse="text", max_bytes=5_000_000))
            for r in next_sittings(text, day):
                out["sittings"].append(dict(r, url=url))
            for r in next_meetings(text, day):
                out["meetings"].append(dict(r, url=url))
        return out
    young = (B._today() - day).days <= 3             # the Record of the last days may still be on its way
    got = C.cache(("crec", day.isoformat()), lambda v: 1800 if v.get("none") and young else 30 * 86400, load, disk=f"crec_{day:%Y%m%d}")
    return None if got.get("none") else got


def digests(today, back):
    """The issues printed in the last `back` days, newest first. A day that fails is told, the others stand."""
    days = [today - dt.timedelta(days=i) for i in range(back)]
    out, failed = [], None
    with C.cf.ThreadPoolExecutor(max_workers=4) as ex:
        jobs = [(d, ex.submit(issue, d)) for d in days]
    for d, job in jobs:
        try:
            got = job.result()
            if got:
                out.append((d, got))
        except C.CompositeError as e:
            failed = failed or e
    if failed and not out:
        raise failed
    if failed:
        C.partial_from(failed, "part of the Congressional Record")
    return out


# ---------------------------------------------------------------- the card
def congress_schedule(kind="all", committee="", **_):
    """Next sittings, House floor bills of the week and committee meetings, soonest first; with a committee, its meetings of the last week too."""
    if kind not in KINDS:
        raise C.CompositeError(f"Choose what to show: {', '.join(KINDS)}.", kind="input", status=400)
    who = V.asked_committee(committee) if str(committee or "").strip() else None
    today = B._today()
    rows, sources, notes, read = [], [], [], 0

    def part(fn, what, source):
        nonlocal read
        try:
            got = fn()
            read += 1
            if source not in sources:
                sources.append(source)
            return got
        except C.CompositeError as e:
            C.partial_from(e, what)
            return []
    issues = part(lambda: digests(today, 8), "the Congressional Record", SRC_DIGEST) if not who or who["chamber"] != "house" else []
    if kind != "committee" and not who:
        for _d, got in issues[:1]:
            rows += [r for r in got["sittings"] if r["date"] >= today.isoformat()]
        stage = {}
        listed = part(lambda: floor(today), "the bills on the House floor", SRC_FLOOR)
        following = part(lambda: floor(today + dt.timedelta(days=7)), "next week's House floor", SRC_FLOOR)
        if listed or following:
            try:
                stage = {r["bill_id"]: r for r in B.recent_bills()}
            except C.CompositeError as e:
                C.partial_from(e, "where the floor bills stand")
        gone = 0
        for r in listed + following:
            b = stage.get(r["bill_id"])
            if b and (b["action_date"] or "") >= r["date"] and b["key"] not in B.STILL:         # taken up since the week began
                gone += 1
                continue
            rows.append(dict(r, place=f"Now: {b['stage'][:1].lower() + b['stage'][1:]}" if b and b["key"] != "other" else r["place"]))
        notes.append(f"{gone} of the {len(listed)} bills the House listed for this week have been acted on and are left out." if gone else
                     "None of the bills the House listed for this week has been acted on yet." if listed else "The House has not published a list of bills for this week.")
    if kind != "floor":
        since = today - dt.timedelta(days=7 if who else 0)
        for _d, got in issues:
            rows += [r for r in got["meetings"] if r["date"] >= since.isoformat()]
        if not who or who["chamber"] == "house":
            days = [since + dt.timedelta(days=i) for i in range((today - since).days + AHEAD)]
            days = [d for d in days if d.weekday() < 5]

            def house():
                with C.cf.ThreadPoolExecutor(max_workers=4) as ex:
                    return [r for got in ex.map(house_day, days) for r in got]
            rows += part(house, "House committee meetings", SRC_MEETINGS)
    if not read:
        raise C.CompositeError("Neither the House calendar nor the Congressional Record answered just now.", kind="upstream")
    names = {}
    for r in rows:
        if r["committee_name"]:
            k = (r["committee_name"], r["chamber"])
            if k not in names:
                try:
                    names[k] = V.committee_code(k[0], k[1])
                except C.CompositeError:
                    names[k] = None
    rows = [dict(r, committee=names.get((r["committee_name"], r["chamber"])) if r["committee_name"] else None) for r in rows]
    if who:
        rows = [r for r in rows if r["committee"] == who["value"]]
    seen, out = set(), []
    for r in sorted(rows, key=lambda r: (max(r["date"], today.isoformat()) if r["bill"] else r["date"], {"Next sitting": 0, "Committee meeting": 1}.get(r["what"], 2), r["time"] or "99")):
        tag = (r["date"], r["time"], r["what"], r["title"], r["bill"])
        if tag not in seen:
            seen.add(tag)
            out.append(r)
    if who:
        out.reverse()
    out = [{"when": when(r, today), **r} for r in out]
    none = f"No meeting of the {who['label']} in the last week or the days ahead." if who else "Nothing is scheduled in the sources read."
    notes.append("Times are Washington time. Senate committee meetings are known one sitting day ahead; the Senate's own list does not admit automated readers.")
    return {"results": out, "sources": sources, "notes": notes, "empty": none, "as_of": today.isoformat() if SRC_MEETINGS in sources or SRC_FLOOR in sources else issues[0][0].isoformat() if issues else today.isoformat()}


def static_sources(name=None, params=None):
    return [SRC_FLOOR, SRC_MEETINGS, SRC_DIGEST]
