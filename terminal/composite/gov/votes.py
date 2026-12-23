"""Roll calls, members and committees of the U.S. Congress (no key).

/x/congress_votes             recent roll calls of both chambers
/x/congress_vote              one roll call: the result and how each party voted
/x/congress_vote_members      how each member voted, and who voted against the majority of their party
/x/congress_bill_votes        the roll calls on one bill
/x/congress_member_committees a member's committees
/x/congress_committee_members a committee's members
/x/congress_committee_papers  what a committee works on: bills sent to it, reports, hearings
/x/congress_*_choices         choices of the pickers at the top of the dashboard

Roll calls come from Voteview (UCLA), which copies the chambers' own records within a day or two; senate.gov refuses automated
readers, so one source serves both chambers. Members and committees come from the data service (unitedstates/congress-legislators)."""

from __future__ import annotations

import csv
import io
import re

import composite as C
from composite.gov import congress as B

VOTEVIEW = "https://voteview.com"
SRC_VOTEVIEW = C.src("Voteview", "roll calls of the House and the Senate", f"{VOTEVIEW}/data")
SRC_PEOPLE = C.src("unitedstates/congress-legislators", "members and committees now in office", "https://github.com/unitedstates/congress-legislators")
ROLL_TTL, CAST_TTL, PEOPLE_TTL = 1800, 3600, 6 * 3600
CHAMBERS = {"H": "House", "S": "Senate"}
PARTY_CODES = {"100": "Democrat", "200": "Republican", "328": "Independent"}
DAY_OPTIONS = {"7": "7 days", "14": "14 days", "30": "30 days", "90": "90 days"}
CHAMBER_OPTIONS = {"all": "Both chambers", "H": "House", "S": "Senate"}
_VOTE = re.compile(r"^(\d{2,3})-([hs])-([12])-([1-9]\d{0,4})$", re.I)


def vote_label(chamber, roll):
    return f"{str(chamber).capitalize()} vote {roll}"


def vote_id(congress, chamber, session, roll):
    """'119-h-2-383': Congress, chamber, session (year) and the number the chamber gave it."""
    v = f"{congress}-{str(chamber)[:1].lower()}-{session}-{roll}"
    return v if _VOTE.match(v) else None


def _csv(kind, congress, chamber):
    try:
        text = C.fetch(f"{VOTEVIEW}/static/data/out/{kind}/{chamber}{congress}_{kind}.csv", provider="voteview", parse="text", max_bytes=60_000_000)
    except C.CompositeError as e:
        if getattr(e, "http_status", None) == 404:       # the files of a new Congress appear after its first votes
            raise C.CompositeError(f"Voteview has no {CHAMBERS[chamber]} roll calls of the {B.nth(congress)} Congress yet.", kind="not_covered") from e
        raise
    rows = csv.reader(io.StringIO(text))
    head = next(rows, None) or []
    if "rollnumber" not in head and "icpsr" not in head:
        raise C.CompositeError("Voteview returned an unreadable file.", kind="upstream")
    return head, rows


def rolls(congress, chamber):
    """The chamber's roll calls of one Congress, newest first."""
    def load():
        head, rows = _csv("rollcalls", congress, chamber)
        out = []
        for r in rows:
            x = dict(zip(head, r))
            key = B.parse_bill(f"{congress}-{x.get('bill_number', '')}")
            n = C.num(x.get("clerk_rollnumber"))
            if not n or not x.get("date"):
                continue
            out.append({"date": x["date"], "chamber": CHAMBERS[chamber], "vote": vote_label(CHAMBERS[chamber], int(n)), "vote_id": vote_id(congress, chamber, x.get("session"), int(n)),
                        "bill": B.number(key) if key else "Nomination" if str(x.get("bill_number")).startswith("PN") else x.get("bill_number") or None, "bill_id": B.bill_id(key) if key else None,
                        "about": B.clean_title(x.get("vote_desc") or x.get("dtl_desc")) or None, "question": B.clean_title(x.get("vote_question")) or None,
                        "result": B.clean_title(x.get("vote_result")) or None, "yeas": C.num(x.get("yea_count")), "nays": C.num(x.get("nay_count")),
                        "needed": x.get("majority_requirement") or None, "index": int(x["rollnumber"])})
        if not out:
            raise C.CompositeError(f"Voteview has no {CHAMBERS[chamber]} roll calls of the {B.nth(congress)} Congress yet.", kind="not_covered")
        return sorted(out, key=lambda r: r["index"], reverse=True)
    return C.cache(("vv_rolls", congress, chamber), ROLL_TTL, load)


def both(congress):
    """Roll calls of both chambers, newest first; a chamber that does not answer is named as missing."""
    out, errors = [], []
    with C.cf.ThreadPoolExecutor(max_workers=2) as ex:
        jobs = {ch: ex.submit(rolls, congress, ch) for ch in CHAMBERS}
    for ch, job in jobs.items():
        try:
            out += job.result()
        except C.CompositeError as e:
            errors.append(e)
            C.partial_from(e, f"{CHAMBERS[ch]} roll calls")
    if not out and errors:
        raise next((e for e in errors if e.kind != "not_covered"), errors[0])
    return sorted(out, key=lambda r: (r["date"], r["chamber"], r["index"]), reverse=True)


def recent_rolls(chamber="all"):
    """Roll calls newest first: of the sitting Congress, and in its first months also of the one before."""
    n, out, failed = B.now_congress(), [], None
    for c in (n, n - 1) if B.fresh() else (n,):
        try:
            out += both(c) if chamber == "all" else rolls(c, chamber)
        except C.CompositeError as e:
            C.partial_from(e, f"roll calls of the {B.nth(c)} Congress")
            failed = failed or e
    if not out:
        raise failed
    return out


def newest_vote():
    return recent_rolls()[0]["vote_id"]


def asked_vote(value):
    v = str(value or "").strip().lower() or newest_vote()
    m = _VOTE.match(v)
    if not m:
        raise C.CompositeError("Choose a vote: click one in Recent votes, or pick it at the top.", kind="input", status=400)
    n, ch = int(m[1]), m[2].upper()
    hit = next((r for r in rolls(n, ch) if r["vote_id"] == v), None)
    if not hit:
        raise C.CompositeError(f"Voteview has no {CHAMBERS[ch]} vote {m[4]} of that year yet; it copies the chambers' records within a day or two.", kind="input", status=404)
    return n, ch, hit


def _row(r):
    """A roll call as a row; a bill's full official title ("A bill to ...") gives way to its short one."""
    if r["bill_id"] and re.match(r"(?:a|an original) (?:bill|joint resolution|resolution) ", str(r["about"]), re.I):
        r = dict(r, about=_titles().get(r["bill_id"]) or r["about"])
    return {k: r[k] for k in ("date", "chamber", "vote", "bill", "about", "question", "result", "yeas", "nays", "bill_id", "vote_id")}


def _titles():
    try:
        return C.cache(("congress_titles", B.now_congress()), 600, lambda: {b["bill_id"]: b["title"] for b in B.recent_bills()})
    except C.CompositeError:
        return {}                                    # the long title stays


def congress_votes(days="14", chamber="all", **_):
    """Roll calls of the last days, newest first."""
    if str(days) not in DAY_OPTIONS or chamber not in CHAMBER_OPTIONS:
        raise C.CompositeError("Choose one of the days and chambers listed.", kind="input", status=400)
    got = recent_rolls(chamber)
    since = (B._today() - B.dt.timedelta(days=int(days))).isoformat()
    rows = [_row(r) for r in got if r["date"] >= since]
    out = {"results": rows, "sources": [SRC_VOTEVIEW], "convention": "Votes taken by roll call; most measures pass without one. Voteview copies the chambers' records within a day or two.",
           "empty": f"No roll call in the last {days} days. The newest is of {B.fmt_day(got[0]['date'])}."}
    return dict(out, as_of=rows[0]["date"]) if rows else dict(out, as_of_na=out["empty"])


# ---------------------------------------------------------------- one roll call
CAST = {**dict.fromkeys("123", "Yea"), **dict.fromkeys("456", "Nay"), **dict.fromkeys("78", "Present"), "9": "Not voting"}


def _people(congress, chamber):
    def load():
        head, rows = _csv("members", congress, chamber)
        out = {}
        for r in rows:
            x = dict(zip(head, r))
            if x.get("chamber") == "President" or not x.get("icpsr"):
                continue
            last, _, rest = (x.get("bioname") or "").partition(",")
            first = re.sub(r"\s*\(.*?\)|,.*$", "", rest).strip()
            out[x["icpsr"]] = {"name": f"{first} {_cased(last)}".strip(), "party": PARTY_CODES.get(x.get("party_code"), "Other"), "state": x.get("state_abbrev") or None,
                               "bioguide_id": x.get("bioguide_id") or None}
        return out
    return C.cache(("vv_people", congress, chamber), PEOPLE_TTL, load)


def _cased(last):
    """'McCONNELL' and 'CORTEZ MASTO' as names are written."""
    s = " ".join(p.capitalize() if p.isupper() else p for p in re.split(r"\s+", last.strip()))
    s = re.sub(r"\b(Mc|Mac)([A-Z]+)\b", lambda m: m[1] + m[2].capitalize(), s)
    return re.sub(r"(?<=[-'’])[a-z]", lambda m: m[0].upper(), s)


def _casts(congress, chamber):
    """{roll index: {icpsr: cast code}} as two flat strings per roll, for a file of up to 400,000 lines."""
    def load():
        head, rows = _csv("votes", congress, chamber)
        i, who, cast = head.index("rollnumber"), head.index("icpsr"), head.index("cast_code")
        out = {}
        for r in rows:
            if len(r) > cast:
                out.setdefault(int(r[i]), []).append(f"{r[who]}:{r[cast]}")
        return {k: " ".join(v) for k, v in out.items()}
    return C.cache(("vv_casts", congress, chamber), CAST_TTL, load)


def _positions(n, ch, hit):
    casts, people = _casts(n, ch).get(hit["index"]), _people(n, ch)
    if casts is None:
        raise C.CompositeError("Voteview does not list yet how each member voted on this one.", kind="input", status=404)
    names = member_names()
    out = []
    for pair in casts.split():
        icpsr, _, code = pair.partition(":")
        p, how = people.get(icpsr), CAST.get(code)
        if p and how:
            out.append({**p, "name": names.get(p["bioguide_id"]) or p["name"], "position": how})
    lead = {}
    for party in ("Democrat", "Republican"):
        yea, nay = (sum(p["party"] == party and p["position"] == w for p in out) for w in ("Yea", "Nay"))
        lead[party] = "Yea" if yea > nay else "Nay" if nay > yea else None
    for p in out:
        maj = lead.get(p["party"])
        p["against_party"] = "Yes" if maj and p["position"] in ("Yea", "Nay") and p["position"] != maj else None
    return out


def official_vote_url(n, ch, hit):
    m = _VOTE.match(hit["vote_id"])
    year = 1787 + 2 * n + int(m[3]) - 1
    return f"https://clerk.house.gov/Votes/{year}{m[4]}" if ch == "H" else \
        f"https://www.senate.gov/legislative/LIS/roll_call_votes/vote{n}{m[3]}/vote_{n}_{m[3]}_{int(m[4]):05d}.htm"


def congress_vote(vote_id="", **_):
    """One roll call: what it was about, the result, and the count by party."""
    n, ch, hit = asked_vote(vote_id)
    md = [f"## {hit['vote']}, {B.fmt_day(hit['date'])}", (f"**{B._esc(hit['bill'])}** · " if hit["bill"] else "") + B._esc(_row(hit)["about"] or "No description given.")]
    share = {"1/2": "more than half", "2/3": "two thirds", "3/5": "three fifths"}.get(hit["needed"])
    yeas, nays = hit["yeas"], hit["nays"]
    md.append(f"**{B._esc(hit['result'] or 'Result not given')}**" + (f", {yeas:.0f} to {nays:.0f}" if yeas is not None and nays is not None else "")
              + (f". Question: {B._esc(hit['question'])}" if hit["question"] else "") + (f" (needs {share})." if share else "."))
    said = str(hit["result"] or "")
    if ch == "S" and yeas is not None and yeas == nays and re.search(r"passed|agreed to|confirmed|invoked|sustained", said, re.I) and not re.search(r"\bnot\b", said, re.I):
        md.append("The senators were tied, so the Vice President's vote decided it.")
    try:
        votes = _positions(n, ch, hit)
        lines = []
        for party in ("Republican", "Democrat", "Independent", "Other"):
            of = [p["position"] for p in votes if p["party"] == party]
            if of:
                lines.append(f"| {party}s | {of.count('Yea')} | {of.count('Nay')} | {of.count('Present')} | {of.count('Not voting')} |")
        md.append("| Party | Yea | Nay | Present | Not voting |\n|---|---|---|---|---|\n" + "\n".join(lines))
        broke = sum(p["against_party"] == "Yes" for p in votes)
        md.append(f"{broke} member{'s' if broke != 1 else ''} voted against the majority of their party.")
    except C.CompositeError as e:
        C.partial_from(e, "the count by party")
    md.append(f"[Official record]({official_vote_url(n, ch, hit)})")
    return {"content": "\n\n".join(md), "vote_id": hit["vote_id"], "sources": [SRC_VOTEVIEW], "as_of": hit["date"]}


def congress_vote_members(vote_id="", show="all", **_):
    """How each member voted."""
    n, ch, hit = asked_vote(vote_id)
    rows = _positions(n, ch, hit)
    if show == "against":
        rows = [r for r in rows if r["against_party"]]
    elif show != "all":
        raise C.CompositeError("Show all members, or those who voted against their party.", kind="input", status=400)
    rows = sorted(rows, key=lambda r: (r["against_party"] is None, r["party"] or "", r["name"]))
    return {"results": [{k: r[k] for k in ("name", "party", "state", "position", "against_party", "bioguide_id")} for r in rows], "sources": [SRC_VOTEVIEW, SRC_PEOPLE], "as_of": hit["date"],
            "convention": f"{hit['vote']}, {B.fmt_day(hit['date'])}: {hit['bill'] + ', ' if hit['bill'] else ''}{hit['about'] or ''}", "empty": "Nobody voted against the majority of their party."}


def congress_bill_votes(bill_id="", **_):
    """Every roll call on the bill, with its counts."""
    key = B.asked_bill(bill_id)
    this = B.bill_id(key)
    try:
        listed = [r for r in both(key[0]) if r["bill_id"] == this]
    except C.CompositeError as e:                    # a new Congress without a roll call yet; the bill's own file still counts
        if e.kind != "not_covered":
            raise
        listed = []
    rows, have = [_row(r) for r in listed], {r["vote_id"] for r in listed}
    try:                                             # a vote Voteview has not copied yet is still in the bill's own file
        for a in B.record(key)["actions"]:
            for v in a["votes"]:
                vid = vote_id(key[0], v["chamber"], v["session"], v["roll"])
                if vid and vid not in have:
                    have.add(vid)
                    rows.append({"date": a["date"], "chamber": v["chamber"], "vote": vote_label(v["chamber"], v["roll"]), "bill": B.number(key), "about": a["text"], "question": None,
                                 "result": None, "yeas": None, "nays": None, "bill_id": this, "vote_id": vid})
    except C.CompositeError as e:
        C.partial_from(e, "votes named in the bill's own file")
    rows.sort(key=lambda r: r["date"] or "", reverse=True)
    out = {"results": [{k: v for k, v in r.items() if k not in ("bill", "bill_id")} for r in rows], "sources": [SRC_VOTEVIEW, B.src_bill(key)], "convention": f"{B.number(key)}: roll calls on the bill, its amendments and the motions about it.",
           "empty": f"No roll call on {B.number(key)}. Most bills are never voted on, or pass without a roll call."}
    return dict(out, as_of=rows[0]["date"]) if rows else dict(out, as_of_na=out["empty"])


def congress_vote_choices(vote_id="", **_):
    rows = recent_rolls()
    keep = rows[:200] + [r for r in rows[200:] if r["vote_id"] == str(vote_id or "").lower()]
    return {"results": [{"label": f"{r['vote']} · {B.fmt_day(r['date'])} · {B.short(r['bill'] or r['about'] or '', 50)}", "value": r["vote_id"], "extra": r["about"]} for r in keep], "sources": [SRC_VOTEVIEW], "as_of": rows[0]["date"]}


# ---------------------------------------------------------------- members and committees
def members():
    def load():
        got = C.api(C.V5, "uscongress/members", _timeout=30, provider="congress_gov")
        if not isinstance(got, list) or not got:
            raise C.CompositeError("The data service has no list of members just now.", kind="upstream")
        return got
    return C.cache(("congress_members",), PEOPLE_TTL, load)


def member_names():
    try:
        return {m["bioguide_id"]: m["name"] for m in members()}
    except C.CompositeError as e:
        C.partial_from(e, "members' full names")
        return {}


def seat(m):
    where = m.get("state") or ""
    if m.get("chamber") == "house" and m.get("district"):
        where += f"-{m['district']}"
    return f"{str(m.get('party') or '?')[:1]}-{where}"


def congress_member_choices(**_):
    rows = sorted(members(), key=lambda m: (str(m["name"]).split()[-1], m["name"]))
    return {"results": [{"label": f"{m['name']} ({seat(m)})", "value": m["bioguide_id"], "extra": f"{str(m.get('chamber')).capitalize()}, {m.get('party')}"} for m in rows],
            "sources": [SRC_PEOPLE], "as_of_na": "Members now in office, not dated data."}


def committees():
    """[{value: code, label, chamber}] of the full committees of both chambers and the joint ones."""
    def load():
        out = []
        for ch in ("house", "senate", "joint"):
            got = C.api(C.V5, "uscongress/committee_choices", _timeout=30, provider="congress_gov", chamber=ch)
            out += [{"label": r["label"], "value": r["value"], "chamber": ch} for r in got if isinstance(got, list) and r.get("value")]
        if not out:
            raise C.CompositeError("The data service has no list of committees just now.", kind="upstream")
        return out
    return C.cache(("congress_committees",), PEOPLE_TTL, load)


def congress_committee_choices(**_):
    return {"results": [{"label": c["label"], "value": c["value"]} for c in committees()], "sources": [SRC_PEOPLE], "as_of_na": "Committees of the sitting Congress, not dated data."}


def _words(name):
    s = re.sub(r"\b(united states|u\.?s\.?|house|senate|committee|select|permanent|special|joint|on|the|of|and|for|in)\b|[^a-z ]", " ", str(name).lower())
    return " ".join(s.split())


def committee_code(name, chamber=None):
    """The code of a committee printed as 'Committee on Rules'; a name cut short matches when only one committee starts so."""
    want = _words(name)
    pool = [(c["value"], _words(c["label"])) for c in committees() if not chamber or c["chamber"] == chamber.lower()]
    exact = [v for v, w in pool if w == want]
    if len(exact) == 1:
        return exact[0]
    near = [v for v, w in pool if len(want) > 25 and w.startswith(want)]
    return near[0] if len(near) == 1 else None


def asked_committee(value):
    code = str(value or "").strip().lower()
    if not code:
        raise C.CompositeError("Choose a committee: click one in any list, or pick it at the top.", kind="input", status=400)
    base = code[:4] + "00"
    hit = next((c for c in committees() if c["value"] == base), None)
    if not hit:
        raise C.CompositeError(f"'{code[:20]}' is not a committee of the sitting Congress.", kind="input", status=404)
    return hit


def congress_committee_members(committee="", **_):
    c = asked_committee(committee)
    got = C.cache(("congress_committee", c["value"]), PEOPLE_TTL, lambda: C.api(C.V5, "uscongress/committee_members_data", _timeout=30, chamber=c["chamber"], committee=c["value"]))
    order = {"chair": 0, "chairman": 0, "chairwoman": 0, "vice chair": 1, "ranking member": 1}
    rows = [{"name": m.get("name"), "role": m.get("title"), "party": m.get("party"), "state": m.get("state"), "bioguide_id": m.get("bioguide_id")}
            for m in (got.get("members") if isinstance(got, dict) else None) or []]
    rows.sort(key=lambda r: order.get(str(r["role"]).lower(), 5))
    count = {}
    for r in rows:
        count[r["party"]] = count.get(r["party"], 0) + 1
    split = ", ".join(f"{v} {k}{'s' if v > 1 else ''}" for k, v in sorted(count.items(), key=lambda kv: -kv[1]))
    return {"results": rows, "sources": [SRC_PEOPLE], "convention": f"{c['label']}: {split}.", "empty": f"No members are listed for {c['label']}.", "as_of_na": "Members now in office, not dated data."}


def congress_member_committees(bioguide_id="", **_):
    who = str(bioguide_id or "").strip().upper()
    if not re.fullmatch(r"[A-Z]\d{6}", who):
        raise C.CompositeError("Choose a member: click a name in any list, or pick one at the top.", kind="input", status=400)
    got = C.cache(("congress_member", who), PEOPLE_TTL, lambda: C.api(C.V5, "uscongress/member_info_data", _timeout=30, bioguide_id=who))
    codes = {c["label"]: c["value"] for c in committees()}
    rows = []
    for x in (got.get("committees") if isinstance(got, dict) else None) or []:
        parent, _, sub = str(x.get("committee")).partition(" — ")
        rows.append({"committee_name": parent, "subcommittee": sub or None, "role": x.get("title"), "committee": codes.get(parent)})
    name = got.get("name") if isinstance(got, dict) else None
    return {"results": rows, "sources": [SRC_PEOPLE], "convention": name or "", "empty": f"{name or 'This member'} sits on no committee.", "as_of_na": "Seats now held, not dated data."}


PAPERS = {"legislation": "Bill", "report": "Report", "meeting": "Hearing", "publication": "Print", "hearing": "Hearing"}


def congress_committee_papers(committee="", **_):
    """Bills sent to the committee, its reports, hearings and prints, newest first."""
    c = asked_committee(committee)
    got = C.cache(("congress_papers", c["value"]), 1800, lambda: C.api(C.V5, "uscongress/committee_documents", _timeout=45, provider="congress_gov", chamber=c["chamber"], committee=c["value"], limit=250))
    rows = []
    for d in got if isinstance(got, list) else ():
        m = re.match(r"BILLS-(\d{2,3})(hjres|sjres|hconres|sconres|hres|sres|hr|s)(\d+)", str(d.get("package_id") or ""))
        key = (int(m[1]), m[2], int(m[3])) if m else None
        rows.append({"date": d.get("date"), "type": PAPERS.get(d.get("doc_type"), str(d.get("doc_type") or "").capitalize() or None), "paper": B.number(key) if key else d.get("citation"),
                     "title": B.clean_title(d.get("title")), "bill_id": B.bill_id(key) if key else None, "url": d.get("doc_url")})
    rows.sort(key=lambda r: r["date"] or "", reverse=True)
    out = {"results": rows, "sources": [C.src("GovInfo", f"papers of the {c['label']}", "https://www.govinfo.gov/committee")], "convention": f"{c['label']}: bills sent to it, reports, hearings and prints of this Congress.",
           "empty": f"GovInfo lists no papers of the {c['label']} in this Congress yet."}
    return dict(out, as_of=C.newest_date([r["date"] for r in rows])) if rows else dict(out, as_of_na=out["empty"])


def static_sources(name=None, params=None):
    return [SRC_PEOPLE] if any(w in str(name) for w in ("member_c", "committee_c", "committee_m")) else [C.src("GovInfo", "papers of the committee", "https://www.govinfo.gov/committee")] if "papers" in str(name) else [SRC_VOTEVIEW]
