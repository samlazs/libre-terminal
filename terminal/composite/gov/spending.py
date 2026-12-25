"""Federal awards in plain words, with the listed companies behind them (USAspending, no key).

/x/spending_new                what is new: the largest new contracts, money added to running contracts, new grants
/x/spending_by                 who spends, or on what: contracts or grants of a fiscal year by agency or by industry
/x/spending_recipients         who received the most in a fiscal year, or the recipients with a name
/x/spending_listed             the listed companies among the largest contract recipients, by the sum of their units
/x/spending_recipient          one recipient: what it received, from whom, for what
/x/spending_recipient_company  the listed company behind it, and how that is known
/x/spending_recipient_history  its contracts and grants by fiscal year (chart)
/x/spending_recipient_awards   its awards
/x/spending_award              one award: who, what for, what is obligated, paid and possible
/x/spending_award_actions      every change to it
/x/spending_*_choices          choices of the pickers at the top of the dashboard
/x/spending_start              what the pickers open on

Three amounts are never mixed. Obligated: what the government has committed so far. Paid (outlays): money that left the Treasury.
Ceiling: what the contract could reach if every option is used. A fiscal year runs from October to September and is named after its end.
The Defense Department's contracts are published about 90 days late (USAspending says so), which every list of recent awards repeats."""

from __future__ import annotations

import datetime as dt
import json
import re
import time
import urllib.parse

import composite as C
from composite.gov import listed as L
from composite.gov.congress import _esc, _today, clean_title, fmt_day, short

API = "https://api.usaspending.gov/api/v2/"
SITE = "https://www.usaspending.gov"
SRC = C.src("USAspending", "federal contracts and grants, U.S. Treasury", f"{SITE}/search")
KINDS = {"contracts": ("A", "B", "C", "D"), "grants": ("02", "03", "04", "05")}
NEW_KINDS = {"new": "New contracts", "added": "Money added to contracts", "grants": "New grants"}
KIND_OPTIONS = {"contracts": "Contracts", "grants": "Grants"}
DAY_OPTIONS = {"7": "7 days", "30": "30 days", "120": "120 days"}
BY = {"agency": "Agency", "industry": "Industry"}
ANSWER_TTL = 3 * 3600                                # the site is updated once a day
DEFENSE = "The Defense Department's contracts are published about 90 days late."
NEW_ROWS, TOP_ROWS, LISTED_UNITS = 40, 100, 60
LOOKUP_S = 8                                         # seconds a list waits for its listed companies and ceilings; the rest follows with the next answer
OWNER_UNITS = 10
OWNER_YEARS = "A record keeps the owner it named at the time. What a unit received under an earlier owner, or under another record of the same owner, is not counted here."
_ceilings_pool = C.cf.ThreadPoolExecutor(max_workers=4, thread_name_prefix="gov-ceilings")
_listed_pool = C.cf.ThreadPoolExecutor(max_workers=4, thread_name_prefix="gov-listed-prev")
_RECIPIENT = re.compile(r"^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}-[RCP]$")
_AWARD = re.compile(r"^(?:CONT|ASST)_[A-Z]+_[A-Za-z0-9 ._()/&+,:#-]{1,200}$")


def _bad(msg):
    return C.CompositeError(msg, kind="input", status=400)


# ---------------------------------------------------------------- the source
def post(path, body):
    """A question and its answer, kept on disk: the lists stand at once after a restart, and through a failure of the site with their age."""
    data = json.dumps(body, sort_keys=True).encode()
    return C.cache(("usaspending", path, data), ANSWER_TTL, lambda: _object(C.fetch(API + path, provider="usaspending", parse="json", data=data, headers={"Content-Type": "application/json"})), disk=True)


def get(path):
    return C.cache(("usaspending", path), ANSWER_TTL, lambda: _object(C.fetch(API + path, provider="usaspending", parse="json")))


def _object(j):
    if not isinstance(j, dict):
        raise C.CompositeError("USAspending answered in an unexpected form.", kind="upstream")
    return j


def updated():
    """The day USAspending last took in new records."""
    try:
        m, d, y = str(get("awards/last_updated/").get("last_updated")).split("/")
        return dt.date(int(y), int(m), int(d)).isoformat()
    except (C.CompositeError, ValueError):
        return _today().isoformat()


def filters(kind, start, end, agency="", industry="", new=False, **more):
    period = {"start_date": start.isoformat(), "end_date": end.isoformat()}
    if new:
        period["date_type"] = "new_awards_only"
    out = {"time_period": [period], "award_type_codes": list(KINDS[kind]), **more}
    if str(agency or "").strip():
        out["agencies"] = [{"type": "awarding", "tier": "toptier", "name": str(agency).strip()[:120]}]
    if str(industry or "").strip():
        if not re.fullmatch(r"\d{2,6}", str(industry).strip()):
            raise _bad("Choose an industry: click one in the list, or pick it at the top.")
        out["naics_codes"] = {"require": [str(industry).strip()]}
    return out


# ---------------------------------------------------------------- fiscal years
def latest_year(today=None):
    """The fiscal year that ended last."""
    d = today or _today()
    return d.year if d.month >= 10 else d.year - 1


def year_choices():
    n = latest_year()
    return {"latest": f"Fiscal {n}", "now": f"Fiscal {n + 1} to date", str(n - 1): f"Fiscal {n - 1}", str(n - 2): f"Fiscal {n - 2}"}


def span(year):
    """(start, end, words) of a choice of fiscal year."""
    n = latest_year()
    if year not in ("latest", "now") and not (re.fullmatch(r"20\d\d", str(year)) and 2009 <= int(year) <= n + 1):
        raise _bad("Choose one of the fiscal years listed.")
    y = n if year == "latest" else n + 1 if year == "now" else int(year)
    start, end = dt.date(y - 1, 10, 1), dt.date(y, 9, 30)
    if end > _today():
        end = _today()
        return start, end, f"fiscal year {y} so far ({fmt_day(start.isoformat())} to {fmt_day(end.isoformat())})"
    return start, end, f"fiscal year {y} (October {y - 1} to September {y})"


def before(start, end):
    """The same span a year earlier."""
    back = lambda d: dt.date(d.year - 1, d.month, 28 if (d.month, d.day) == (2, 29) else d.day)  # noqa: E731
    return back(start), back(end)


def defense_note(end, agency=""):
    """Said when the span reaches into the 90 days the Defense Department's records are held back."""
    return [DEFENSE + " This period is not complete for it yet."] if (_today() - end).days < 90 and str(agency or "") in ("", "Department of Defense") else []


# ---------------------------------------------------------------- one recipient, one award
def asked_recipient(value):
    v = str(value or "").strip()
    v = v[:-1].lower() + v[-1:].upper()
    if not v:
        raise _bad("Choose a recipient: click a name in any list, or pick one at the top.")
    if not _RECIPIENT.match(v):
        raise _bad("That is not a recipient of USAspending. Click a name in any list, or pick one at the top.")
    return v


def asked_award(value):
    v = str(value or "").strip()
    if not v:
        raise _bad("Choose an award: click one in any list.")
    if not _AWARD.match(v):
        raise _bad("That is not an award of USAspending. Click one in any list.")
    return v


def profile(recipient_id):
    rid = asked_recipient(recipient_id)
    return C.cached_disk(f"gov_profile_{rid}", ANSWER_TTL, lambda: _object(C.fetch(API + f"recipient/{rid}/?year=latest", provider="usaspending", parse="json")))


def award(award_id):
    path = f"awards/{urllib.parse.quote(asked_award(award_id), safe='')}/"

    def load():                                      # translated in here: the failure as it is remembered keeps its kind, not its status
        try:
            return _object(C.fetch(API + path, provider="usaspending", parse="json"))
        except C.CompositeError as e:
            if getattr(e, "http_status", None) == 404:
                raise C.CompositeError("USAspending has no page for this award. A new award can stand in its lists some days before its page exists.", kind="input", status=404) from e
            raise
    return C.cache(("usaspending", path), ANSWER_TTL, load)


OWNER_AGREE, OWNER_READ = 3, 7                       # so many newest contracts must name one owner; else more than half of so many


def owner(recipient_id):
    """{name, id} of the ultimate parent the recipient's newest contracts agree on; {names: [...]} when they do not, {} when none names one.
    One record is not enough: some keep a former owner, and one of Raytheon's named an Australian unit of the same group."""
    got = post("search/spending_by_transaction/", {
        "filters": filters("contracts", dt.date(2007, 10, 1), _today(), recipient_id=asked_recipient(recipient_id)), "fields": ["Award ID", "Action Date"],
        "sort": "Action Date", "order": "desc", "limit": 100, "page": 1})
    newest = [x for x in dict.fromkeys(r.get("generated_internal_id") for r in got.get("results") or []) if x]
    seen = []                                        # (legal name, name, id), newest contract first
    for aid in newest[:OWNER_READ + 5]:              # the search lists an award some days before its own page exists: passed over
        try:
            who = award(aid).get("recipient") or {}
        except C.CompositeError as e:
            if getattr(e, "kind", None) == "input":
                continue
            raise
        name = clean_title(who.get("parent_recipient_name"))
        if name:
            seen.append((L.legal_name(name), name, who.get("parent_recipient_hash")))
        if len(seen) >= OWNER_READ or len(seen) == OWNER_AGREE and len({s[0] for s in seen}) == 1:
            break
    if not seen:
        return {}
    names = [s[0] for s in seen]
    first = next((s for s in seen if names.count(s[0]) * 2 > len(names)), None)
    return {"name": first[1], "id": next((s[2] for s in seen if s[0] == first[0] and s[2]), None)} if first else {"names": list(dict.fromkeys(s[1] for s in seen))}


def tidy(name):
    return clean_title(name) or None


def words(text):
    """A description as the agency typed it, without its form codes ('IGF::OT::IGF') and shouting."""
    s = clean_title(re.sub(r"IGF::[A-Z,]+::IGF", " ", str(text or ""))).lstrip(": ")
    if not s or re.match(r"\d{6}!", s):              # old records hold a coded line instead of words
        return None
    return re.sub(r"(?<=[.!?] )[a-z]", lambda m: m[0].upper(), s[0] + s[1:].lower()) if s.isupper() else s


def money(v):
    """1200153022 -> '$1.20 billion'."""
    if v is None:
        return "not given"
    sign, a = "-" if v < 0 else "", abs(float(v))
    for size, unit in ((1e12, "trillion"), (1e9, "billion"), (1e6, "million")):
        if a >= size * 0.9995:
            return f"{sign}${a / size:,.2f} {unit}"
    return f"{sign}${a:,.0f}"


def _naics(r, key="NAICS"):
    v = r.get(key)
    return (str(v.get("description") or "").strip().capitalize() or None, str(v.get("code") or "") or None) if isinstance(v, dict) else (None, None)


def _where(agency, industry):
    bits = [str(agency)] if str(agency or "").strip() else []
    if str(industry or "").strip():
        bits.append(industry_name(industry))
    return (", " + ", ".join(bits)) if bits else ""


# ---------------------------------------------------------------- what is new
def spending_new(kind="new", days="30", agency="", industry="", **_):
    """The largest new awards, or the largest amounts added to running contracts, of the last days."""
    if kind not in NEW_KINDS or str(days) not in DAY_OPTIONS:
        raise _bad("Choose one of the kinds and periods listed.")
    end = _today()
    start = end - dt.timedelta(days=int(days))
    if kind == "added":
        got = post("search/spending_by_transaction/", {
            "filters": filters("contracts", start, end, agency, industry), "sort": "Transaction Amount", "order": "desc", "limit": NEW_ROWS * 2, "page": 1,
            "fields": ["Award ID", "Mod", "Recipient Name", "Action Date", "Transaction Amount", "Awarding Agency", "Awarding Sub Agency", "Transaction Description", "naics_code", "naics_description",
                       "recipient_id", "generated_internal_id"]})
        rows = [{"date": r.get("Action Date"), "recipient": tidy(r.get("Recipient Name")), "added": C.num(r.get("Transaction Amount")), "about": words(r.get("Transaction Description")),
                 "agency": r.get("Awarding Agency"), "office": r.get("Awarding Sub Agency"), "industry_name": str(r.get("naics_description") or "").capitalize() or None, "industry": r.get("naics_code"), "award": r.get("Award ID"),
                 "recipient_id": r.get("recipient_id"), "award_id": r.get("generated_internal_id")} for r in got.get("results") or []
                if str(r.get("Mod") or "0") not in ("0", "00", "000", "0000", "P00000")][:NEW_ROWS]
        said = f"The largest amounts obligated on contracts that were already running, {fmt_day(start.isoformat())} to {fmt_day(end.isoformat())}."
    else:
        which = "contracts" if kind == "new" else "grants"
        got = post("search/spending_by_award/", {
            "filters": filters(which, start, end, agency, industry if which == "contracts" else "", new=True), "sort": "Award Amount", "order": "desc", "limit": NEW_ROWS, "page": 1,
            "fields": ["Award ID", "Recipient Name", "recipient_id", "Award Amount", "Description", "Awarding Agency", "Awarding Sub Agency", "Base Obligation Date", "NAICS"]})
        rows = [{"date": r.get("Base Obligation Date"), "recipient": tidy(r.get("Recipient Name")), "obligated": C.num(r.get("Award Amount")), "about": words(r.get("Description")),
                 "agency": r.get("Awarding Agency"), "office": r.get("Awarding Sub Agency"), "industry_name": _naics(r)[0], "industry": _naics(r)[1], "award": r.get("Award ID"),
                 "recipient_id": r.get("recipient_id"), "award_id": r.get("generated_internal_id")} for r in got.get("results") or []]
        said = f"The largest {which} first signed {fmt_day(start.isoformat())} to {fmt_day(end.isoformat())}, by what is obligated so far."
    notes = [] if kind == "grants" else defense_note(end, agency)
    notes += ["The kind 'New grants' has no industry: that picker is not used here."] if kind == "grants" and industry else []
    if kind != "grants":
        fill = _ceilings(rows) if kind == "new" else None
        behind = L.behind_many([r["recipient_id"] for r in rows], seconds=LOOKUP_S)
        for r in rows:
            m = behind.get(r["recipient_id"]) or {}
            r["ticker"], r["match"] = m.get("ticker"), m.get("why") or L.LATER
        if fill:
            fill()
        notes.append(L.RULE)
    out = {"results": rows, "sources": [SRC] + ([L.SRC_SEC] if kind != "grants" else []), "currency": "USD", "convention": said + _said_filter(agency, industry if kind != "grants" else ""), "notes": notes,
           "empty": f"No {'new grant' if kind == 'grants' else 'contract action' if kind == 'added' else 'new contract'} is published for the last {days} days{_where(agency, industry if kind != 'grants' else '')}."
           + (" Agencies report grants weeks later: try 120 days." if kind == "grants" and days != "120" else " " + DEFENSE if agency == "Department of Defense" and days != "120" else "")}
    return dict(out, as_of=updated()) if rows else dict(out, as_of_na=out["empty"])


def _said_filter(agency, industry):
    w = _where(agency, industry)
    return f" Only{w[1:]}." if w else ""


def _ceilings(rows):
    """What each new contract could reach with every option, from its own record; () -> filled in, waiting a few seconds at most."""
    def one(r):
        try:
            return C.num(award(r["award_id"]).get("base_and_all_options"))
        except C.CompositeError as e:
            if getattr(e, "kind", None) == "input":                       # no page yet
                return None
            raise
    jobs, end = [(r, _ceilings_pool.submit(one, r)) for r in rows], time.monotonic() + min(LOOKUP_S, max(0.5, C.time_left(LOOKUP_S)))

    def fill():
        late = 0
        for r, job in jobs:
            rem = max(0.0, end - time.monotonic())
            try:
                top = job.result(timeout=rem)
            except (C.cf.TimeoutError, C.CompositeError):
                job.cancel()
                top, late = None, late + 1
            r["ceiling"] = top if top and top >= (r["obligated"] or 0) else None   # a ceiling below what is obligated is a record not kept up
        if late:
            C.note_partial([f"the ceiling of {late} contract{'s' if late > 1 else ''}"])
    return fill


# ---------------------------------------------------------------- by agency, by industry
def _category(name, body_filters, limit=TOP_ROWS):
    return post(f"search/spending_by_category/{name}/", {"filters": body_filters, "limit": limit, "page": 1}).get("results") or []


def _total(kind, start, end, agency="", industry="", **more):
    """What was obligated in all under these filters."""
    got = post("search/spending_over_time/", {"group": "fiscal_year", "filters": filters(kind, start, end, agency, industry, **more)})
    return sum(C.num(r.get("aggregated_amount")) or 0 for r in got.get("results") or [])


def _together(**jobs):
    """{name: answer} of several questions asked at once; the first error is raised."""
    with C.cf.ThreadPoolExecutor(max_workers=min(6, max(1, len(jobs)))) as ex:
        running = {k: ex.submit(fn) for k, fn in jobs.items()}
    return {k: j.result() for k, j in running.items()}


def _compare(rows, prior, key, total):
    """Rows with the year before beside them. A row not in the list of the year before stays blank: that list has the largest only."""
    old = {r.get(key): C.num(r.get("amount")) for r in prior}
    for r in rows:
        r["previous"] = old.get(r[key])
        r["change"] = r["amount"] / r["previous"] - 1 if r["previous"] and r["previous"] > 0 and r["amount"] is not None else None
        r["share"] = r["amount"] / total if total and r["amount"] is not None else None
    return rows


def spending_by(by="agency", year="latest", kind="contracts", agency="", industry="", **_):
    """Obligations of a fiscal year by awarding agency or by industry, beside the year before."""
    if by not in BY or kind not in KINDS:
        raise _bad("Choose agency or industry, contracts or grants.")
    if by == "industry" and kind == "grants":
        raise C.CompositeError("Grants have no industry in the federal records. Choose Contracts, or Agency.", kind="input", status=400)
    start, end, said = span(year)
    old = before(start, end)
    a, i = ("", industry if kind == "contracts" else "") if by == "agency" else (agency, "")
    name = "awarding_agency" if by == "agency" else "naics"
    got = _together(now=lambda: _category(name, filters(kind, start, end, a, i)), old=lambda: _category(name, filters(kind, *old, a, i)), total=lambda: _total(kind, start, end, a, i))
    key = "name" if by == "agency" else "code"
    rows = _compare([{"name": r.get("name"), "code": r.get("code"), "amount": C.num(r.get("amount"))} for r in got["now"]], got["old"], key, got["total"])
    rows = [{("agency_name" if by == "agency" else "industry_name"): r["name"], **({"industry": r["code"]} if by == "industry" else {}), **{k: r[k] for k in ("amount", "previous", "change", "share")}} for r in rows]
    if by == "agency":
        rows = [dict(r, agency=r["agency_name"]) for r in rows]
    out = {"results": rows, "sources": [SRC], "currency": "USD", "notes": defense_note(end, a) if kind == "contracts" else [],
           "convention": f"{KIND_OPTIONS[kind]} obligated in {said}: {money(got['total'])} in all. Before: the same months a year earlier.{_said_filter(a, i)}",
           "empty": f"No {kind} are recorded for {said}{_where(a, i)}."}
    return dict(out, as_of=updated()) if rows else dict(out, as_of_na=out["empty"])


def _unit_place(rid):
    loc = (profile(rid).get("location") or {})
    city = str(loc.get("city_name") or "").strip().title()
    state = str(loc.get("state_code") or "").strip().upper() or str(loc.get("country_name") or "").strip().title()
    return ", ".join(x for x in (city, state) if x) or None


def _disambiguate_units(rows, budget=3.0):
    """Add unit location + UEI when multiple contracting units share the same recipient name."""
    counts = {}
    for r in rows:
        key = str(r.get("recipient") or "").upper()
        if key:
            counts[key] = counts.get(key, 0) + 1
    dup_rids = [r["recipient_id"] for r in rows[:30] if r.get("recipient_id") and counts.get(str(r.get("recipient") or "").upper(), 0) > 1]
    places = {}
    if dup_rids and budget > 0:
        end = time.monotonic() + min(budget, max(0.5, C.time_left(budget + 1.0) - 1.0))
        ex = C.cf.ThreadPoolExecutor(max_workers=min(6, len(dup_rids)))
        try:
            jobs = {rid: ex.submit(_unit_place, rid) for rid in dict.fromkeys(dup_rids)}
            for rid, job in jobs.items():
                try:
                    places[rid] = job.result(timeout=max(0.0, end - time.monotonic()))
                except (C.cf.TimeoutError, C.CompositeError):
                    job.cancel()
        finally:
            ex.shutdown(wait=False, cancel_futures=True)
    for r in rows:
        is_dup = counts.get(str(r.get("recipient") or "").upper(), 0) > 1
        place = places.get(r.get("recipient_id")) if is_dup else None
        uei = r.get("uei") or None
        r["unit"] = " · ".join(x for x in (place, uei) if x) if is_dup else None


# ---------------------------------------------------------------- recipients
def spending_recipients(q="", year="latest", kind="contracts", agency="", industry="", **_):
    """The largest recipients of a fiscal year, or the recipients whose name holds the words asked for."""
    if kind not in KINDS:
        raise _bad("Choose contracts or grants.")
    query = re.sub(r"\s+", " ", str(q or "")).strip()[:80]
    if query:
        got = post("recipient/", {"keyword": query, "award_type": kind, "sort": "amount", "order": "desc", "limit": 50, "page": 1})
        rows = [{"recipient": tidy(r.get("name")), "level": "Owner, with units" if r.get("recipient_level") == "P" else "One unit", "recent": C.num(r.get("amount")), "recipient_id": r.get("id"), "uei": r.get("uei") or None}
                for r in got.get("results") or [] if r.get("name") and r.get("id")]
        _disambiguate_units(rows)
        out = {"results": rows, "sources": [SRC], "currency": "USD", "convention": f"Recipients named like '{query}', by {kind} obligated in the last 12 months. 'Owner, with units' adds up the records that name it as owner."
               + (" The agency and industry picked are not used in a search by name." if str(agency or "").strip() or str(industry or "").strip() else ""),
               "empty": f"No recipient is named like '{query}'. Try one word of the name."}
        return dict(out, as_of=updated()) if rows else dict(out, as_of_na=out["empty"])
    industry = industry if kind == "contracts" else ""
    start, end, said = span(year)
    old = before(start, end)
    got = _together(now=lambda: _category("recipient", filters(kind, start, end, agency, industry)), old=lambda: _category("recipient", filters(kind, *old, agency, industry)),
                    total=lambda: _total(kind, start, end, agency, industry))
    rows = [{"recipient": tidy(r.get("name")), "amount": C.num(r.get("amount")), "recipient_id": r.get("recipient_id"), "uei": r.get("uei") or None} for r in got["now"]]
    rows = _compare(rows, got["old"], "recipient_id", got["total"])
    for r in rows:
        if not r["recipient_id"]:                    # 'MULTIPLE RECIPIENTS', 'REDACTED DUE TO PII': no one to open, nothing to compare
            r["previous"] = r["change"] = None
    notes = defense_note(end, agency) if kind == "contracts" else []
    if kind == "contracts":
        got_meta = _together(
            behind=lambda: L.behind_many([r["recipient_id"] for r in rows[:LISTED_UNITS]], seconds=LOOKUP_S),
            units=lambda: _disambiguate_units(rows, budget=3.0),
        )
        behind = got_meta["behind"]
        for i, r in enumerate(rows):
            m = behind.get(r["recipient_id"]) or {}
            r["ticker"], r["match"] = m.get("ticker"), m.get("why") or (L.LATER if i < LISTED_UNITS and r["recipient_id"] else f"Looked up for the first {LISTED_UNITS} only: open the recipient.")
        notes.append(L.RULE)
    else:
        _disambiguate_units(rows, budget=3.0)
    out = {"results": rows, "sources": [SRC] + ([L.SRC_SEC] if kind == "contracts" else []), "currency": "USD", "notes": notes,
           "convention": f"The {len(rows)} largest recipients of {kind} in {said}, by what was obligated. A company can stand here several times, once for each unit that signs contracts."
                         f"{_said_filter(agency, industry)}",
           "empty": f"No {kind} are recorded for {said}{_where(agency, industry)}."}
    return dict(out, as_of=updated()) if rows else dict(out, as_of_na=out["empty"])


def spending_listed(year="latest", agency="", industry="", **_):
    """The listed companies among the largest contract recipients, each as the sum of its units on that list. The totals USAspending keeps by
    owner are not used: they follow whoever a record named as owner at the time, so a year can miss most of a company (RTX: $0.01 billion in fiscal 2025)."""
    start, end, said = span(year)
    old = before(start, end)
    got = _together(now=lambda: _category("recipient", filters("contracts", start, end, agency, industry)), old=lambda: _category("recipient", filters("contracts", *old, agency, industry)))
    units = [r for r in got["now"] if r.get("recipient_id")][:LISTED_UNITS]
    then = {r.get("recipient_id"): C.num(r.get("amount")) for r in got["old"]}
    behind = L.behind_many([r["recipient_id"] for r in units], seconds=15)
    groups = {}
    for r in units:                                  # largest first, so the first unit is the one a click opens
        m = behind.get(r["recipient_id"])
        if m and m["ticker"]:
            g = groups.setdefault(m["ticker"], {"ticker": m["ticker"], "company": m["company"], "amount": 0.0, "previous": 0.0, "units": 0, "match": m["why"], "recipient_id": r["recipient_id"], "_ids": []})
            g["units"] += 1
            g["amount"] += C.num(r.get("amount")) or 0
            g["_ids"].append(r["recipient_id"])

    def one(rid):
        return then[rid] if rid in then else _total("contracts", *old, agency, industry, recipient_id=rid)
    jobs = {rid: _listed_pool.submit(one, rid) for g in groups.values() for rid in g["_ids"]}
    by, missing = time.monotonic() + min(LOOKUP_S, max(0.5, C.time_left(LOOKUP_S))), 0
    for g in groups.values():
        ids = g.pop("_ids")
        try:
            g["previous"] = sum(jobs[rid].result(timeout=max(0.0, by - time.monotonic())) or 0 for rid in ids) or None
        except (C.cf.TimeoutError, C.CompositeError):             # a sum without one unit would look like growth: blank
            for rid in ids:
                jobs[rid].cancel()
            g["previous"], missing = None, missing + 1
        g["change"] = g["amount"] / g["previous"] - 1 if g["previous"] and g["previous"] > 0 else None
    if missing:
        C.note_partial([f"the year before of {missing} compan{'ies' if missing > 1 else 'y'}"])
    rows = sorted(groups.values(), key=lambda r: r["amount"], reverse=True)
    loose = [f"{tidy(r.get('name'))} ({money(C.num(r.get('amount')))})" for r in units if behind.get(r["recipient_id"]) and not behind[r["recipient_id"]]["ticker"]][:4]
    waiting = sum(r["recipient_id"] not in behind for r in units)
    notes = defense_note(end, agency) + ([f"The largest recipients not tied to a listed company, some of them owned by one: {', '.join(loose)}. Open one to read why."] if loose else []) + [L.RULE]
    out = {"results": rows, "sources": [SRC, L.SRC_SEC], "currency": "USD", "notes": notes,
           "convention": f"Contracts obligated in {said} to the units of each company that are among the {len(units)} largest recipients, and to the same units a year earlier. At least: smaller units, and units "
                         f"whose owner is not certain, are not counted.{_said_filter(agency, industry)}",
           "empty": f"The owners of {waiting} of the {len(units)} largest recipients are still being looked up; this card asks again within a minute." if waiting else
           f"None of the {len(units)} largest contract recipients of {said}{_where(agency, industry)} could be tied to a listed company with certainty."}
    return dict(out, as_of=updated()) if rows else dict(out, as_of_na=out["empty"])


def spending_recipient(recipient_id="", **_):
    """One recipient on one page."""
    rid = asked_recipient(recipient_id)
    start, end, said = span("latest")
    now_start, now_end, now_said = span("now")

    def soft(fn, what):
        try:
            return fn()
        except C.CompositeError as e:
            return e, what
    got = _together(
        who=lambda: soft(lambda: profile(rid), "its address"), year=lambda: soft(lambda: _total("contracts", start, end, recipient_id=rid), "its contracts of the year"),
        old=lambda: soft(lambda: _total("contracts", *before(start, end), recipient_id=rid), "its contracts of the year before"), now=lambda: soft(lambda: _total("contracts", now_start, now_end, recipient_id=rid), "its contracts since October"),
        grants=lambda: soft(lambda: _total("grants", start, end, recipient_id=rid), "its grants"), agencies=lambda: soft(lambda: _category("awarding_agency", filters("contracts", start, end, recipient_id=rid), 5), "its agencies"),
        work=lambda: soft(lambda: _category("naics", filters("contracts", start, end, recipient_id=rid), 5), "its industries"))
    if isinstance(got["who"], tuple):
        raise got["who"][0]
    for v in got.values():
        if isinstance(v, tuple):
            C.partial_from(*v)
    ok = {k: None if isinstance(v, tuple) else v for k, v in got.items()}
    who, loc = got["who"], got["who"].get("location") or {}
    name, is_owner = tidy(who.get("name")) or "Unnamed recipient", rid.endswith("P")
    place = ", ".join(str(x) for x in (str(loc.get("city_name") or "").title(), loc.get("state_code") or str(loc.get("country_name") or "").title()) if x)
    md = [f"## {_esc(name)}", ("An owner of units that sign contracts" if is_owner else "One unit that signs contracts") + (f", {_esc(place)}." if place else ".")]
    if is_owner:
        md.append(OWNER_YEARS)
    lines = [f"| Contracts, fiscal {end.year} | {money(ok['year'])} |", *([] if is_owner else [f"| Contracts, fiscal {end.year - 1} | {money(ok['old'])} |"]), f"| Contracts since {fmt_day(now_start.isoformat())} | {money(ok['now'])} |"]
    if ok["grants"]:
        lines.append(f"| Grants, fiscal {end.year} | {money(ok['grants'])} |")
    md.append("| Obligated | |\n|---|---|\n" + "\n".join(lines))
    for title, rows in ((f"Who it works for (contracts, fiscal {end.year})", ok["agencies"]), ("What it is paid for", ok["work"])):
        top = [r for r in rows or [] if (C.num(r.get("amount")) or 0) > 0]
        if top:
            md.append(f"### {title}\n\n" + "\n".join(f"- {_esc(r['name'])}: {money(C.num(r['amount']))}" for r in top))
    md.append(f"[{_esc(name)} on USAspending]({SITE}/recipient/{rid}/latest)")
    return {"content": "\n\n".join(md), "recipient_id": rid, "sources": [SRC], "as_of": updated(), "currency": "USD", "notes": defense_note(now_end)}


def spending_recipient_company(recipient_id="", **_):
    """The listed company behind a recipient, and how that is known."""
    rid = asked_recipient(recipient_id)
    m = L.behind(rid)
    if not m["ticker"]:
        return {"results": [], "sources": [SRC, L.SRC_SEC], "empty": m["why"], "as_of_na": m["why"]}
    return {"results": [{"ticker": m["ticker"], "company": m["company"], "parent": m["parent"], "match": m["why"], "recipient_id": m["parent_id"]}], "sources": [SRC, L.SRC_SEC],
            "convention": "Click the ticker: the company's own dashboard. Click the owner: its own page here.", "as_of_na": "The owner on its newest contracts, not dated data."}


def spending_recipient_history(recipient_id="", **_):
    """What a recipient was granted by fiscal year since 2012."""
    rid = asked_recipient(recipient_id)
    n = latest_year()
    start = dt.date(2011, 10, 1)

    def years(kind, who):
        got = post("search/spending_over_time/", {"group": "fiscal_year", "filters": filters(kind, start, _today(), recipient_id=who)})
        return {int(r["time_period"]["fiscal_year"]): C.num(r.get("aggregated_amount")) for r in got.get("results") or []}
    said = "Obligated in each fiscal year (October to September)."
    if rid.endswith("P"):
        # an owner's own yearly totals follow whoever each record named as owner (RTX: $0.01 billion in 2025), so its units of today are added up
        def units(kind):
            return [r["recipient_id"] for r in _category("recipient", filters(kind, *span("latest")[:2], recipient_id=rid), OWNER_UNITS) if r.get("recipient_id")]
        of = _together(contracts=lambda: units("contracts"), grants=lambda: units("grants"))
        tasks = [(kind, u) for kind in KINDS for u in of[kind]]
        each = {kind: [] for kind in KINDS}
        missed = 0
        if tasks:
            end = time.monotonic() + min(18.0, max(2.0, C.time_left(20.0) - 2.0))
            ex = C.cf.ThreadPoolExecutor(max_workers=min(6, len(tasks)))
            try:
                jobs = [(kind, ex.submit(years, kind, u)) for kind, u in tasks]
                for kind, job in jobs:
                    try:
                        each[kind].append(job.result(timeout=max(0.0, end - time.monotonic())))
                    except (C.cf.TimeoutError, C.CompositeError):
                        job.cancel()
                        missed += 1
            finally:
                ex.shutdown(wait=False, cancel_futures=True)
        if missed:
            C.note_partial([f"history of {missed} unit{'s' if missed > 1 else ''}"])
        got = {kind: {y: sum(e.get(y) or 0 for e in each[kind]) for y in {y for e in each[kind] for y in e}} for kind in KINDS}
        if max(len(v) for v in of.values()) > 1:
            said = f"Obligated in each fiscal year (October to September) to the units it owns now, at most the {OWNER_UNITS} largest, whoever owned them then: that can be more than the owner's own total beside it, which counts only records naming this owner."
    else:
        got = _together(contracts=lambda: years("contracts", rid), grants=lambda: years("grants", rid))
    traces = []
    for i, kind in enumerate(KINDS):
        pts = [(y, got[kind].get(y)) for y in range(2012, n + 2) if got[kind].get(y) is not None]
        if any(v for _y, v in pts):
            traces.append({"type": "bar", "name": KIND_OPTIONS[kind], "x": [str(y) if y <= n else f"{y} to date" for y, _v in pts], "y": [v / 1e9 for _y, v in pts], "marker": {"color": C.PALETTE[i]},
                           "hovertemplate": "$%{y:,.3f}bn<extra>" + KIND_OPTIONS[kind] + "</extra>"})
    if not traces:
        raise C.CompositeError("No contract or grant is recorded for this recipient since 2012.", kind="not_covered")
    lay = C._layout(len(traces) > 1, barmode="group")
    lay["xaxis"]["type"] = "category"
    lay["yaxis"].update(title={"text": "Obligated, $ billion"}, tickprefix="$", ticksuffix="bn")
    return {"data": traces, "layout": lay, "sources": [SRC], "currency": "USD", "as_of": updated(), "convention": said, "notes": defense_note(_today())}


def spending_recipient_awards(recipient_id="", kind="contracts", **_):
    """The recipient's largest awards that had a change in the last fiscal year or since."""
    if kind not in KINDS:
        raise _bad("Choose contracts or grants.")
    rid = asked_recipient(recipient_id)
    who = profile(rid)
    start, end = span("latest")[0], _today()
    uei = who.get("uei")
    if not uei:
        raise C.CompositeError("USAspending gives no identifier to list this recipient's awards.", kind="not_covered")
    # this search takes no recipient id (it answers for everybody): the unique entity id finds the unit, or an owner with its units
    got = post("search/spending_by_award/", {"filters": filters(kind, start, end, recipient_search_text=[uei]), "sort": "Award Amount", "order": "desc", "limit": 100, "page": 1,
                                             "fields": ["Award ID", "Recipient Name", "Award Amount", "Total Outlays", "Description", "Start Date", "End Date", "Awarding Agency", "Awarding Sub Agency", "Last Modified Date", "recipient_id", "NAICS"]})
    rows = [{"award": r.get("Award ID"), "about": words(r.get("Description")) or _naics(r)[0], "obligated": C.num(r.get("Award Amount")), "paid": C.num(r.get("Total Outlays")) or None, "start": r.get("Start Date"), "end": r.get("End Date"),
             "agency": r.get("Awarding Agency"), "office": r.get("Awarding Sub Agency"), "recipient": tidy(r.get("Recipient Name")), "changed": str(r.get("Last Modified Date") or "")[:10] or None,
             "award_id": r.get("generated_internal_id"), "recipient_id": r.get("recipient_id")} for r in got.get("results") or []]
    out = {"results": rows, "sources": [SRC], "currency": "USD", "convention": f"{tidy(who.get('name'))}: {kind} with a change since {fmt_day(start.isoformat())}, by what was obligated over their whole life. "
           "Paid: only what agencies reported since 2020; blank when nothing was reported.", "empty": f"{tidy(who.get('name'))} has no {kind} with a change since {fmt_day(start.isoformat())}.",
           "notes": defense_note(end) if kind == "contracts" else []}
    return dict(out, as_of=updated()) if rows else dict(out, as_of_na=out["empty"])


# ---------------------------------------------------------------- one award
def _people(n):
    return f"{n} offer{'s' if str(n) != '1' else ''}"


def spending_award(award_id="", **_):
    """One award on one page."""
    aid = asked_award(award_id)
    a = award(aid)
    data, when, who = a.get("latest_transaction_contract_data") or {}, a.get("period_of_performance") or {}, a.get("recipient") or {}
    office, contract = a.get("awarding_agency") or {}, str(aid).startswith("CONT")
    top, sub = (office.get("toptier_agency") or {}).get("name"), (office.get("subtier_agency") or {}).get("name")
    frame = aid.startswith("CONT_IDV")
    md = [f"## {_esc(tidy(who.get('recipient_name')) or 'Recipient not named')}", _esc(words(a.get("description")) or str(data.get("naics_description") or "").capitalize() or "The agency gave no description.")]
    lines = [f"| Obligated so far | {money(C.num(a.get('total_obligation')))} |"]
    paid = C.num(a.get("total_account_outlay"))
    lines.append(f"| Paid out, as reported since 2020 | {money(paid) if paid else 'not reported'} |")
    if contract:
        used, most = C.num(a.get("base_exercised_options")), C.num(a.get("base_and_all_options"))
        used, most = (v if v and v >= (C.num(a.get("total_obligation")) or 0) else None for v in (used, most))       # below what is obligated: a record not kept up
        if used:
            lines.append(f"| Value with the options taken up | {money(used)} |")
        if most:
            lines.append(f"| Ceiling, if every option is used | {money(most)} |")
    elif C.num(a.get("total_funding")):
        lines.append(f"| With the recipient's own share | {money(C.num(a.get('total_funding')))} |")
    md.append("| Amount | |\n|---|---|\n" + "\n".join(lines))
    if frame:
        md.append("This is a framework: orders are placed under it, and the money is obligated on the orders, not here.")
    md.append(f"**Agency:** {_esc(top)}" + (f", {_esc(sub)}" if sub and sub != top else ""))
    dates = [f"signed {fmt_day(a['date_signed'])}" if a.get("date_signed") else "", f"runs {fmt_day(when['start_date'])} to {fmt_day(when['end_date'])}" if when.get("start_date") and when.get("end_date") else "",
             f"could run to {fmt_day(str(when['potential_end_date'])[:10])}" if when.get("potential_end_date") and str(when["potential_end_date"])[:10] > str(when.get("end_date") or "") else ""]
    if any(dates):
        said = ", ".join(d for d in dates if d)
        md.append(f"**When:** {said[0].upper() + said[1:]}.")
    if contract:
        how = [str(data.get("extent_competed_description") or "").capitalize(), _people(data["number_of_offers_received"]) if data.get("number_of_offers_received") else "",
               str(data.get("type_of_contract_pricing_description") or "").lower()]
        if any(how):
            md.append("**How it was given:** " + ", ".join(_esc(h) for h in how if h) + ".")
        if data.get("naics_description"):
            md.append(f"**Industry:** {_esc(str(data['naics_description']).capitalize())}")
    owner_name = tidy(who.get("parent_recipient_name"))
    if owner_name and L.legal_name(owner_name) != L.legal_name(who.get("recipient_name")):
        md.append(f"**Owner named on the record:** {_esc(owner_name)}")
    md.append(f"[Award {_esc(a.get('piid') or a.get('fain') or a.get('uri') or '')} on USAspending]({SITE}/award/{urllib.parse.quote(aid, safe='')})")
    changed = str(when.get("last_modified_date") or a.get("date_signed") or "")[:10]
    return {"content": "\n\n".join(md), "award_id": aid, "sources": [SRC], "currency": "USD", "as_of": changed or updated()}


def spending_award_actions(award_id="", **_):
    """Every change to an award, newest first."""
    aid = asked_award(award_id)
    a = award(aid)
    got = post("transactions/", {"award_id": aid, "page": 1, "limit": 200, "sort": "action_date", "order": "desc"})
    rows = [{"date": r.get("action_date"), "change": str(r.get("action_type_description") or "").capitalize() or ("First signed" if str(r.get("modification_number")) == "0" else None),
             "added": C.num(r.get("federal_action_obligation")), "about": words(r.get("description")), "number": r.get("modification_number")} for r in got.get("results") or []]
    more = (got.get("page_metadata") or {}).get("hasNext")
    out = {"results": rows, "sources": [SRC], "currency": "USD", "convention": f"{tidy((a.get('recipient') or {}).get('recipient_name'))}, {a.get('piid') or a.get('fain') or ''}: what each change added to, or took from, the amount obligated.",
           "notes": ["The newest 200 changes are shown."] if more else [], "empty": "No change is recorded for this award."}
    return dict(out, as_of=C.newest_date([r["date"] for r in rows])) if rows else dict(out, as_of_na=out["empty"])


# ---------------------------------------------------------------- the pickers at the top
def spending_agency_choices(**_):
    got = get("references/toptier_agencies/?sort=obligated_amount&order=desc").get("results") or []
    return {"results": [{"label": "All agencies", "value": ""}] + [{"label": r["agency_name"], "value": r["agency_name"], "extra": r.get("abbreviation")} for r in got if r.get("agency_name")], "sources": [SRC], "as_of_na": "Agencies, not dated data."}


def _industries():
    start, end, _said = span("latest")
    return [{"label": f"{r['name']} ({r['code']})", "value": str(r["code"])} for r in _category("naics", filters("contracts", start, end)) if r.get("name") and r.get("code")]


def industry_name(code):
    try:
        return next((r["label"] for r in _industries() if r["value"] == str(code)), f"industry {code}")
    except C.CompositeError:
        return f"industry {code}"


def spending_industry_choices(industry="", **_):
    rows = _industries()
    if str(industry or "").strip() and all(r["value"] != str(industry) for r in rows):
        rows = [{"label": f"Industry {str(industry)[:6]}", "value": str(industry)[:6]}] + rows
    return {"results": [{"label": "All industries", "value": ""}] + rows, "sources": [SRC], "as_of": updated()}


def spending_recipient_choices(recipient_id="", **_):
    start, end, _said = span("latest")
    raw = [r for r in _category("recipient", filters("contracts", start, end)) if r.get("recipient_id") and r.get("name")]
    counts = {}
    for r in raw:
        nm = str(tidy(r["name"]) or "").upper()
        counts[nm] = counts.get(nm, 0) + 1
    rows = []
    for r in raw:
        nm = tidy(r["name"]) or ""
        uei = r.get("uei") or None
        lbl = f"{short(nm, 46)} ({uei})" if uei and counts.get(nm.upper(), 0) > 1 else short(nm, 60)
        rows.append({"label": lbl, "value": r["recipient_id"], "extra": uei})
    if str(recipient_id or "").strip() and all(r["value"] != recipient_id for r in rows):
        try:
            rows.insert(0, {"label": short(tidy(profile(recipient_id).get("name")) or "Unnamed recipient", 60), "value": recipient_id})
        except C.CompositeError as e:
            C.partial_from(e, "the name of the recipient picked")
    return {"results": rows, "sources": [SRC], "as_of": updated()}


def _newest():
    end = _today()
    return post("search/spending_by_award/", {
        "filters": filters("contracts", end - dt.timedelta(days=30), end, new=True), "sort": "Award Amount", "order": "desc", "limit": NEW_ROWS, "page": 1,
        "fields": ["Award ID", "Recipient Name", "recipient_id", "Award Amount", "Description", "Awarding Agency", "Awarding Sub Agency", "Base Obligation Date", "NAICS"]}).get("results") or []


def _award_label(number, amount, about):
    about = words(about)
    return " · ".join(x for x in (money(C.num(amount)), short(about, 44) if about else "", str(number or "")) if x)


def spending_award_choices(award_id="", recipient_id="", **_):
    """The awards of the recipient picked, else the newest large ones: the award picked is always among them."""
    if str(recipient_id or "").strip():
        def of_kind(kind):
            try:
                return spending_recipient_awards(recipient_id, kind)["results"]
            except C.CompositeError as e:
                if getattr(e, "kind", None) not in ("not_covered", "input"):
                    C.partial_from(e, f"{kind} of this recipient")
                return []
        by_kind = _together(**{kind: (lambda k=kind: of_kind(k)) for kind in KINDS})
        rows = [{"label": _award_label(r["award"], r["obligated"], r["about"]), "value": r["award_id"], "extra": r["about"]} for kind in KINDS for r in by_kind[kind]]
    else:
        rows = [{"label": _award_label(tidy(r.get("Recipient Name")), r.get("Award Amount"), r.get("Description")), "value": r["generated_internal_id"], "extra": words(r.get("Description"))} for r in _newest()]
    if str(award_id or "").strip() and all(r["value"] != award_id for r in rows):
        try:
            a = award(award_id)
            rows.insert(0, {"label": _award_label(a.get("piid") or a.get("fain") or a.get("uri"), a.get("total_obligation"), a.get("description")), "value": award_id})
        except C.CompositeError as e:
            C.partial_from(e, "the name of the award picked")
    return {"results": rows, "sources": [SRC], "as_of": updated()}


def spending_start(**_):
    """What the pickers open on: the largest new contract of the last 30 days and who received it."""
    def opens(r):
        try:
            return bool(r.get("recipient_id") and award(r["generated_internal_id"]))
        except C.CompositeError:
            return False
    first = next((r for r in _newest()[:8] if opens(r)), None) or {}
    named = {"recipient_id": short(tidy(first.get("Recipient Name")) or "", 60), "award_id": _award_label(first.get("Award ID"), first.get("Award Amount"), first.get("Description"))} if first else {}
    return {"results": [], "award_id": first.get("generated_internal_id"), "recipient_id": first.get("recipient_id"), "labels": named, "sources": [SRC], "as_of_na": "The choices the pickers open on, not dated data."}


def static_sources(name=None, params=None):
    return [SRC]
