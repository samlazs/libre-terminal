"""Which listed company stands behind a federal award recipient, only when it can be shown.

A match needs all three, else the ticker stays blank and the card says what was missing:
1. the owner: the ultimate parent its newest contract records agree on (spending.owner). The recipient's profile page keeps former owners
   (it gives Sikorsky, sold to Lockheed Martin in 2015, to RTX), so it is not used for this.
2. the name: that parent's legal name equals the name of exactly one company in the SEC's ticker list. Only the way a name is written may
   differ: capitals, punctuation, "The", and the legal form at its end (Inc, Corp, Co, ...). A shorter, longer or similar name is no match.
3. the place: USAspending's address of that parent and the company's business address at the SEC are in the same city or ZIP code.
Nothing here is a list made by hand.
"""

from __future__ import annotations

import re
import threading
import time

import composite as C

FORMS = {"INC", "INCORPORATED", "CORP", "CORPORATION", "CO", "COMPANY", "LTD", "LIMITED", "LLC", "LP", "LLP", "PLC", "NV", "SA", "AG", "SE"}
LATER = "Not looked up yet: asked again within a minute."
KEEP = 30 * 86400                                    # owners and head offices change rarely
SRC_SEC = C.src("SEC EDGAR", "names, tickers and business addresses of listed companies", "https://www.sec.gov/files/company_tickers.json")
RULE = ("Listed company: the owner the recipient's newest contracts agree on, shown only when its legal name is that of one company in the SEC's ticker list and both give "
        "the same head-office city or ZIP code.")


def legal_name(text):
    """'THE BOEING COMPANY', 'BOEING CO' -> 'BOEING'; 'CACI INTERNATIONAL INC /DE/' -> 'CACI INTERNATIONAL'."""
    s = re.sub(r"\s/[A-Z]{2,3}/?\s*$", "", str(text or "").upper()).replace("&", " AND ")
    words = re.sub(r"[^A-Z0-9]+", " ", re.sub(r"[.'’]", "", s)).split()
    if words and words[-1] == "THE":                 # 'WHITING-TURNER CONTRACTING COMPANY, THE'
        words.pop()
    while len(words) > 1 and words[-1] in FORMS:
        words.pop()
    if words and words[-1] == "AND":                 # '... & CO'
        words.pop()
    if len(words) > 1 and words[0] == "THE":
        words.pop(0)
    return " ".join(words)


def registrants():
    """{legal name: {CIK: [first ticker, title]}} from the SEC's own list (its main share class comes first)."""
    def load():
        from composite.equity.sec_events import TICKERS_URL, _get
        got = _get(TICKERS_URL, parse="json")
        out = {}
        for v in got.values() if isinstance(got, dict) else []:
            name = legal_name(v.get("title"))
            if name and v.get("ticker"):
                out.setdefault(name, {}).setdefault(str(v["cik_str"]), [str(v["ticker"]).upper(), v["title"]])
        if not out:
            raise C.CompositeError("The SEC's list of listed companies is not available just now.", kind="upstream")
        return out
    return C.cached_disk("gov_sec_names", 86400, load)


def _city(text):
    s = re.sub(r"[^A-Z]+", " ", str(text or "").upper()).strip()
    return re.sub(r"^(ST|SAINT) ", "SAINT ", re.sub(r"^MC ", "MC", s))


def same_place(usa, sec):
    """'MCLEAN VA' when the two addresses share a state and a city or ZIP code (abroad: a country and a city), else None."""
    state, country = str(usa.get("state_code") or "").upper(), str(usa.get("country_name") or "").upper()
    city, there = _city(usa.get("city_name")), _city(sec.get("city"))
    if state and state == str(sec.get("stateOrCountry") or "").upper():
        zips = [str(x or "")[:5] for x in (usa.get("zip") or usa.get("zip5"), sec.get("zipCode"))]
        if (city and city == there) or (len(zips[0]) == 5 and zips[0] == zips[1]):
            return f"{str(sec.get('city') or '').strip().title()}, {state}"
    elif country and country not in ("UNITED STATES", "USA") and country == str(sec.get("stateOrCountryDescription") or "").upper() and city and city == there:
        return f"{str(sec.get('city')).strip().title()}, {country.title()}"
    return None


def _stop(name):
    return str(name).rstrip(".") + "."


def head_office(cik):
    def load():
        from composite.equity.sec_events import SUBMISSIONS, _get
        j = _get(SUBMISSIONS.format(cik=str(cik).zfill(10)), parse="json") or {}
        return {"name": j.get("name"), "address": (j.get("addresses") or {}).get("business") or {}}
    return C.cached_disk(f"gov_sec_office_{cik}", KEEP, load)


def _addresses(parent_id, name):
    """USAspending's addresses of the parent: its own record, then other owner records under the very same legal name."""
    from composite.gov import spending as S
    own = S.profile(parent_id).get("location") or {} if parent_id else {}
    if own.get("city_name"):
        yield own
    got = S.post("recipient/", {"keyword": name, "award_type": "contracts", "sort": "amount", "order": "desc", "limit": 20, "page": 1})
    for r in [r for r in got.get("results") or [] if r.get("recipient_level") == "P" and r.get("id") != parent_id and legal_name(r.get("name")) == legal_name(name)][:3]:
        loc = S.profile(r["id"]).get("location") or {}
        if loc.get("city_name"):
            yield loc


def match(parent_name, parent_id=None):
    """{ticker, company, why}: `ticker` is None when the match cannot be shown, and `why` says what was missing."""
    key = legal_name(parent_name)
    found = registrants().get(key) or {} if key else {}
    if not found:
        return {"ticker": None, "company": None, "why": f"No company in the SEC's ticker list has the legal name of its owner, {_stop(parent_name)}"}
    if len(found) > 1:
        return {"ticker": None, "company": None, "why": f"{len(found)} listed companies have the legal name of its owner, {parent_name}: not told apart."}
    (cik, (ticker, title)), = found.items()

    def load():
        sec = head_office(cik)
        seen = False
        for loc in _addresses(parent_id, parent_name):
            seen = True
            place = same_place(loc, sec["address"])
            if place:
                return {"ticker": ticker, "company": title, "why": f"Its newest contracts name {parent_name} as owner: the legal name of {title} at the SEC, with the same head office, {place}."}
        return {"ticker": None, "company": None, "why": f"Its owner, {parent_name}, has the legal name of {title} ({ticker}), but " + (
            "USAspending and the SEC give different head offices: not shown as a match." if seen else "USAspending gives no address to confirm it: not shown as a match.")}
    return C.cached_disk(f"gov_match_{cik}_{re.sub(r'[^0-9a-zA-Z-]', '', str(parent_id or 'x'))[:40]}", lambda v: KEEP if v.get("ticker") else 3 * 86400, load)


# ---------------------------------------------------------------- many recipients at once
_pool = C.SharedPool(max_workers=4, thread_name_prefix="gov-listed")
_quick = C.SharedPool(max_workers=4, thread_name_prefix="gov-listed-known")       # owners already on disk never queue behind a slow source
_running: dict = {}
_lock = threading.Lock()


def owner_ttl(who):
    """An owner changes rarely; that none was found can be a record not finished yet."""
    return KEEP if who.get("name") else 6 * 3600


def _owner_file(recipient_id):
    return f"gov_parent_{re.sub(r'[^0-9a-zA-Z-]', '', str(recipient_id))[:40]}"


def behind(recipient_id):
    """The match of one recipient; {ticker, company, why, parent, parent_id}."""
    from composite.gov import spending as S
    who = C.cached_disk(_owner_file(recipient_id), owner_ttl, lambda: S.owner(recipient_id))
    if not who.get("name"):
        why = f"Its newest contracts name different owners: {', '.join(who['names'][:4])}." if who.get("names") else "None of its newest contracts names its owner."
        return {"ticker": None, "company": None, "why": why, "parent": None, "parent_id": None}
    return {**match(who["name"], who["id"]), "parent": who["name"], "parent_id": who["id"]}


def behind_many(ids, seconds=20):
    """{recipient id: match}. What is not known after `seconds` goes on in the background: the
    answer says how many are still being looked up, and the next one has them."""
    jobs = {}
    with _lock:
        for rid in dict.fromkeys(ids):
            if rid:
                job = _running.get(C.lane(rid))
                if job is None or job.done():
                    job = _running[C.lane(rid)] = (_quick if (C.CACHE_DIR / f"{_owner_file(rid)}.json").exists() else _pool).submit(behind, rid)
                jobs[rid] = job
        for rid in [r for r, j in _running.items() if j.done() and j not in jobs.values()]:
            _running.pop(rid)
    end, out, late, failed = time.monotonic() + seconds, {}, 0, 0
    for rid, job in jobs.items():
        try:
            out[rid] = job.result(timeout=max(0.0, end - time.monotonic()))
        except C.cf.TimeoutError:
            late += 1
        except C.CompositeError:
            failed += 1
    if late:
        C.note_partial([f"the listed company behind {late} recipient{'s' if late > 1 else ''}, still being looked up"])
    elif failed:
        C.note_partial([f"the listed company behind {failed} recipient{'s' if failed > 1 else ''}"])
    return out
