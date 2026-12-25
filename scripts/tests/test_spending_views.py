"""The Federal Spending cards (composite/gov/spending.py, listed.py), offline. Worked by hand, today being Wednesday 2026-12-23:

Fiscal year 2026 ran from 2025-10-01 to 2026-09-30; its last day is 84 days ago, inside the Defense Department's 90. Fiscal 2027 so far is
2026-10-01 to 2026-12-23, beside 2025-10-01 to 2025-12-23.

Recipients of fiscal 2026 (and 2025):   A yard 60 (40), owner ACME CORP      B tools 30 (not on the old list: 10 asked for alone), owner ACME CORP
                                        C bakery 10 (20), owner BAKERS LLC   'MULTIPLE RECIPIENTS' 5, no id         all contracts: 120
ACME CORP is one company at the SEC (ACME, Troy MI), and USAspending has the owner in Troy MI: matched. So ACME = 60 + 30 = 90, a year earlier 40 + 10 = 50, +80%.
SPACE CO has its name at the SEC in Starbase TX and at USAspending in Hawthorne CA: no match. TWIN INC is the name of two companies: no match.
The recipient's profile page names a former owner (OLD OWNER): never used.
"""

import datetime as dt

from _common import check, check_as_of, done, refused

import composite as C
from _fixtures import no_retry_delays, serve
from composite.gov import listed as L, spending as S

S._today = lambda: dt.date(2026, 12, 23)

# ---------------------------------------------------------------- names, places, years, words
for text, want in (("THE BOEING COMPANY", "BOEING"), ("BOEING CO", "BOEING"), ("CACI INTERNATIONAL INC /DE/", "CACI INTERNATIONAL"), ("WHITING-TURNER CONTRACTING COMPANY, THE", "WHITING TURNER CONTRACTING"),
                   ("W S DARLEY & CO", "W S DARLEY"), ("Fluor Corp.", "FLUOR"), ("FLUOR MARINE PROPULSION, LLC", "FLUOR MARINE PROPULSION"), ("Inc", "INC"), ("", "")):
    check(L.legal_name(text) == want, f"'{text}' is '{want}' ({L.legal_name(text)})")
usa = lambda city, state, z="", land="UNITED STATES": {"city_name": city, "state_code": state, "zip5": z, "country_name": land}  # noqa: E731
sec = lambda city, state, z="", land=None: {"city": city, "stateOrCountry": state, "zipCode": z, "stateOrCountryDescription": land}  # noqa: E731
check(L.same_place(usa("TROY", "MI"), sec("Troy", "MI")) == "Troy, MI" and L.same_place(usa("MCLEAN", "VA"), sec("MC LEAN", "VA")), "the same city, however it is written")
check(L.same_place(usa("BETHESDA", "MD", "20817"), sec("N. BETHESDA", "MD", "20817-1803")), "the same ZIP code")
check(not L.same_place(usa("TROY", "MI"), sec("TROY", "NY")) and not L.same_place(usa("HAWTHORNE", "CA", "90250"), sec("STARBASE", "TX", "78521")) and not L.same_place(usa("", "MI"), sec("", "MI")),
      "another state, another city or no city is no match")
check(L.same_place(usa("DUBLIN", None, "", "IRELAND"), sec("DUBLIN", "L2", "", "Ireland")) == "Dublin, Ireland", "abroad: the country and the city")

check(S.latest_year(dt.date(2026, 9, 30)) == 2025 and S.latest_year(dt.date(2026, 10, 1)) == 2026, "the fiscal year ends in September")
check(S.span("latest")[:2] == (dt.date(2025, 10, 1), dt.date(2026, 9, 30)) and S.span("now")[:2] == (dt.date(2026, 10, 1), dt.date(2026, 12, 23)) and "so far" in S.span("now")[2], "the last full year, and this one so far")
check(S.before(dt.date(2026, 10, 1), dt.date(2026, 12, 23)) == (dt.date(2025, 10, 1), dt.date(2025, 12, 23)) and S.before(dt.date(2024, 2, 29), dt.date(2024, 2, 29))[1] == dt.date(2023, 2, 28), "the same months a year earlier")
check(S.defense_note(dt.date(2026, 9, 30)) and not S.defense_note(dt.date(2026, 9, 20)) and not S.defense_note(dt.date(2026, 12, 23), "Department of Energy"), "the 90 days are said only where they matter")
check([S.money(v) for v in (1200153022, 999_600_000, 247075, -5e6, None)] == ["$1.20 billion", "$1.00 billion", "$247,075", "-$5.00 million", "not given"], "amounts in words")
check(S.words("IGF::OT::IGF BUILD THE YARD. THEN PAINT IT.") == "Build the yard. Then paint it." and S.words("IGF::OT::IGF") is None and S.words("200204!008532!1700!AF600") is None and S.words("Mixed Case") == "Mixed Case",
      "an agency's words without form codes and shouting")

# ---------------------------------------------------------------- canned sources
uid = lambda n, level="C": f"{n:08d}-0000-0000-0000-000000000000-{level}"  # noqa: E731
A, B, BAKERY, SPACE, TWIN, OWNER, NEWUNIT = uid(1), uid(2), uid(3), uid(4), uid(5), uid(6, "P"), uid(7)
OWNERS = {A: ("ACME CORP", OWNER), B: ("ACME CORP", OWNER), BAKERY: ("BAKERS LLC", uid(8, "P")), SPACE: ("SPACE CO", uid(9, "P")), TWIN: ("TWIN INC", uid(10, "P")), NEWUNIT: ("ACME CORP", OWNER)}
AWARD = {rid: f"CONT_AWD_X{i}_9700" for i, rid in enumerate(OWNERS)}
PLACES = {OWNER: ("TROY", "MI"), uid(9, "P"): ("HAWTHORNE", "CA")}
NAMES = {A: "ACME YARD", B: "ACME TOOLS", BAKERY: "BAKERY", SPACE: "SPACE CO", OWNER: "ACME CORP"}
asked = []
CONTRACTS = {}                                       # recipient: the ids of its contracts, newest first; "<owner's recipient>@n" is one naming that owner


def award_page(url):
    aid = url.rstrip("/").rsplit("/", 1)[1]
    rid = next((r for r, a in AWARD.items() if a == aid), None) or next((r for r in OWNERS if aid.startswith("CONT_AWD_" + r[:8])), None)
    if rid is None:
        return "http404"
    name, owner = OWNERS[rid]
    return {"recipient": {"recipient_name": NAMES.get(rid, "UNIT"), "recipient_hash": rid, "parent_recipient_name": name, "parent_recipient_hash": owner}, "piid": "X", "description": "BUILD A YARD",
            "total_obligation": 50e6, "total_account_outlay": 0, "base_exercised_options": 50e6, "base_and_all_options": 80e6 if rid == A else 20e6, "date_signed": "2026-12-15",
            "period_of_performance": {"start_date": "2026-12-15", "end_date": "2027-12-14", "potential_end_date": "2030-12-14", "last_modified_date": "2026-12-16"},
            "awarding_agency": {"toptier_agency": {"name": "Department of Defense"}, "subtier_agency": {"name": "Department of the Navy"}},
            "latest_transaction_contract_data": {"extent_competed_description": "FULL AND OPEN COMPETITION", "number_of_offers_received": "2", "type_of_contract_pricing_description": "FIRM FIXED PRICE", "naics_description": "SHIP BUILDING"}}


def profile_page(url):
    rid = url.split("/recipient/")[1].split("/")[0]
    city, state = PLACES.get(rid, ("NOWHERE", "KS"))
    return {"name": NAMES.get(rid, "UNIT"), "uei": "UEI" + rid[:8], "parent_name": "OLD OWNER", "location": {"city_name": city, "state_code": state, "country_name": "UNITED STATES"}}


ROUTES = {
    r"usaspending\.gov/api/v2/awards/last_updated": {"last_updated": "12/22/2026"}, r"usaspending\.gov/api/v2/awards/": award_page, r"usaspending\.gov/api/v2/recipient/": profile_page,
    r"toptier_agencies": {"results": [{"agency_name": "Department of Defense", "abbreviation": "DOD"}]},
    r"company_tickers\.json": {"0": {"cik_str": 11, "ticker": "ACME", "title": "ACME CORP /MI/"}, "1": {"cik_str": 11, "ticker": "ACME-B", "title": "ACME CORP /MI/"}, "2": {"cik_str": 12, "ticker": "SPCO", "title": "Space Co"},
                               "3": {"cik_str": 13, "ticker": "TWA", "title": "Twin Inc."}, "4": {"cik_str": 14, "ticker": "TWB", "title": "TWIN CORP"}},
    r"CIK0*11\.json": {"name": "ACME", "addresses": {"business": {"city": "TROY", "stateOrCountry": "MI", "zipCode": "48084"}}},
    r"CIK0*12\.json": {"name": "SPACE", "addresses": {"business": {"city": "STARBASE", "stateOrCountry": "TX", "zipCode": "78521"}}},
}
new = lambda rid, amount, **kw: {"generated_internal_id": AWARD.get(rid), "Award ID": "X", "Recipient Name": NAMES.get(rid, "UNIT"), "recipient_id": rid, "Award Amount": amount, "Description": "BUILD A YARD",  # noqa: E731
                                 "Awarding Agency": "Department of Defense", "Awarding Sub Agency": "Navy", "Base Obligation Date": "2026-12-15", "NAICS": {"code": "336611", "description": "SHIP BUILDING"}, **kw}
NEW = [new(A, 50e6), new(BAKERY, 30e6), new(SPACE, 20e6), new(TWIN, 10e6), new(NEWUNIT, 5e6, generated_internal_id="CONT_AWD_NOPAGE_9700")]
CATEGORY = {2026: [(A, "ACME YARD", 60.0), (B, "ACME TOOLS", 30.0), (BAKERY, "BAKERY", 10.0), (None, "MULTIPLE RECIPIENTS", 5.0)], 2025: [(A, "ACME YARD", 40.0), (BAKERY, "BAKERY", 20.0), (None, "MULTIPLE RECIPIENTS", 9.0)]}


def fake_post(path, body):
    asked.append((path, body))
    f = body.get("filters") or {}
    end = (f.get("time_period") or [{}])[0].get("end_date", "")
    year = 2026 if end >= "2026" else 2025
    if path == "search/spending_by_award/":
        return {"results": NEW}
    if path == "search/spending_by_transaction/":
        if "recipient_id" in f:                      # the newest contracts of one unit: the first has no page yet
            rid = f["recipient_id"]
            if rid in CONTRACTS:
                return {"results": [{"generated_internal_id": a} for a in CONTRACTS[rid]]}
            return {"results": [{"generated_internal_id": "CONT_AWD_NOPAGE_9700"}, {"generated_internal_id": AWARD[rid]}] if rid in AWARD else []}
        row = {"Award ID": "X", "Recipient Name": "ACME YARD", "Action Date": "2026-12-10", "Transaction Amount": 9e6, "naics_code": "336611", "naics_description": "SHIP BUILDING", "recipient_id": A, "generated_internal_id": AWARD[A]}
        return {"results": [dict(row, Mod="0", **{"Transaction Amount": 50e6}), dict(row, Mod="P00001")]}
    if path == "search/spending_by_category/recipient/":
        if f.get("recipient_id") == OWNER:
            return {"results": [{"recipient_id": A, "name": "ACME YARD", "amount": 60.0}, {"recipient_id": B, "name": "ACME TOOLS", "amount": 30.0}]}
        return {"results": [{"recipient_id": r, "name": n, "amount": a, "uei": "U"} for r, n, a in CATEGORY[year]]}
    if path.startswith("search/spending_by_category/"):
        return {"results": [{"name": "Department of Defense", "code": "336611", "amount": 90.0 if year == 2026 else 60.0}, {"name": "Department of Energy", "code": "541330", "amount": 30.0}][:2 if year == 2026 else 1]}
    if path == "search/spending_over_time/":
        if "02" in f["award_type_codes"]:
            return {"results": [{"time_period": {"fiscal_year": "2026"}, "aggregated_amount": 7.0}] if f.get("recipient_id") == B else []}
        one = {B: {"2025": 10.0, "2026": 30.0}, A: {"2025": 40.0, "2026": 60.0}, None: {"2026" if year == 2026 else "2025": 120.0}}[f.get("recipient_id")]
        return {"results": [{"time_period": {"fiscal_year": y}, "aggregated_amount": v} for y, v in one.items() if f["time_period"][0]["start_date"] == "2011-10-01" or int(y) == year]}
    if path == "transactions/":
        return {"results": [{"action_date": "2026-12-20", "action_type_description": None, "federal_action_obligation": -1e6, "description": "TAKE BACK", "modification_number": "P1"},
                            {"action_date": "2026-12-15", "action_type_description": None, "federal_action_obligation": 51e6, "description": "START", "modification_number": "0"}], "page_metadata": {"hasNext": False}}
    if path == "recipient/":
        return {"results": [{"id": OWNER, "name": "ACME CORP", "recipient_level": "P", "amount": 90.0}, {"id": A, "name": "ACME YARD", "recipient_level": "C", "amount": 60.0}] if "ACME" in body["keyword"].upper() else []}
    raise AssertionError(path)


S.post = fake_post


def run(view, routes=None, **params):
    C._cache.clear()
    C._backoff.clear()
    C._neg.clear()
    for f in C.CACHE_DIR.glob("gov_*.json"):
        f.unlink()
    asked.clear()
    with no_retry_delays(), serve(routes or ROUTES):
        return C.dispatch(view, params)


# ---------------------------------------------------------------- what is new
out = run("spending_new")
rows = out["results"]
check([(r["ticker"], r["ceiling"]) for r in rows] == [("ACME", 80e6), (None, None), (None, 20e6), (None, 20e6), ("ACME", None)],
      f"tickers only where certain; a ceiling under the money committed stays blank ({[(r['ticker'], r['ceiling']) for r in rows]})")
check("same head office, Troy, MI" in rows[0]["match"] and "legal name of its owner, BAKERS LLC." in rows[1]["match"] and "different head offices" in rows[2]["match"] and "2 listed companies" in rows[3]["match"], "each blank and each match says why")
check("same head office" in rows[4]["match"], "an award without a page yet: the owner comes from the unit's next newest contract")
check(rows[0]["industry"] == "336611" and rows[0]["industry_name"] == "Ship building" and rows[0]["about"] == "Build a yard", "an industry in words, its code for the click")
check(any("90 days late" in n for n in out["notes"]) and any("SEC" in n for n in out["notes"]) and "Nov 23, 2026 to Dec 23, 2026" in out["convention"], "the period, the late Defense records and the rule of the match are said")
check_as_of("spending_new", out, "2026-12-22")
check(asked[0][1]["filters"]["time_period"] == [{"start_date": "2026-11-23", "end_date": "2026-12-23", "date_type": "new_awards_only"}], "only awards first signed in the period are asked for")
added = run("spending_new", kind="added")["results"]
check([(r["added"], r["ticker"]) for r in added] == [(9e6, "ACME")] and "obligated" not in added[0], "money added: the first signature of a contract is not a change")
grants = run("spending_new", kind="grants", industry="336611")
check("ticker" not in grants["results"][0] and "naics_codes" not in asked[0][1]["filters"] and any("no industry" in n for n in grants["notes"]), "grants have no industry and no listed company")
filtered = run("spending_new", agency="Department of Energy", industry="336611")
check(asked[0][1]["filters"]["agencies"][0]["name"] == "Department of Energy" and asked[0][1]["filters"]["naics_codes"] == {"require": ["336611"]} and "Only Department of Energy" in filtered["convention"], "the pickers narrow the question, and the card says so")
down = run("spending_new", routes={**ROUTES, r"company_tickers\.json": "http503"})
check(down["status"] == "partial" and len(down["results"]) == 5 and all(r["ticker"] is None for r in down["results"]) and "Not looked up yet" in down["results"][0]["match"], "the SEC away: the awards stay, marked partial, no ticker is guessed")
refused("spending_new", {"days": "5"}, "input")

# ---------------------------------------------------------------- by agency and industry
out = run("spending_by", by="agency")
check([(r["agency"], r["amount"], r["previous"], r["change"], r["share"]) for r in out["results"]] == [("Department of Defense", 90.0, 60.0, 0.5, 0.75), ("Department of Energy", 30.0, None, None, 0.25)],
      f"beside the year before; blank when it was not on that list ({out['results']})")
check("fiscal year 2026 (October 2025 to September 2026): $120 in all" in out["convention"], "the period and the total are said")
check([r["industry"] for r in run("spending_by", by="industry", agency="Department of Energy")["results"]] == ["336611", "541330"], "industries carry their code")
refused("spending_by", {"by": "industry", "kind": "grants"}, "input")
refused("spending_by", {"year": "1999"}, "input")

# ---------------------------------------------------------------- recipients, listed companies
out = run("spending_recipients")
check([(r["recipient"], r["amount"], r["previous"], r.get("ticker")) for r in out["results"]] == [("ACME YARD", 60.0, 40.0, "ACME"), ("ACME TOOLS", 30.0, None, "ACME"), ("BAKERY", 10.0, 20.0, None), ("MULTIPLE RECIPIENTS", 5.0, None, None)],
      "the largest, each with the listed company behind it; a row for many recipients is compared with nothing")
found = run("spending_recipients", q="acme")
check([(r["recipient"], r["level"], r["recent"]) for r in found["results"]] == [("ACME CORP", "Owner, with units", 90.0), ("ACME YARD", "One unit", 60.0)], "a name finds owners and units")
check("zebra" in run("spending_recipients", q="zebra")["empty"], "a name nobody has says so")
out = run("spending_listed")
check([(r["ticker"], r["units"], r["amount"], r["previous"], round(r["change"], 6), r["recipient_id"]) for r in out["results"]] == [("ACME", 2, 90.0, 50.0, 0.8, A)], f"a listed company is the sum of its units, a year earlier the same units ({out['results']})")
check("At least" in out["convention"], "smaller units are not counted, and the card says so")
check(any("BAKERY ($10)" in n and "not tied" in n for n in out["notes"]), f"the largest units left out are named ({out['notes']})")
searched = run("spending_recipients", q="acme", agency="Department of Energy")
check("The agency and industry picked are not used" in searched["convention"] and "are not used" not in found["convention"], "a search by name says it looks past the pickers")
keep_wait = L.behind_many
L.behind_many = lambda ids, seconds=20: {}
slow = run("spending_listed")
L.behind_many = keep_wait
check(slow["results"] == [] and "still being looked up" in slow["empty"] and "could be tied" not in slow["empty"], f"nothing found yet is not 'nothing there' ({slow['empty']})")

# the owner is the one the newest contracts agree on: one record can name a former or a foreign one
of = lambda rid, n: f"CONT_AWD_{rid[:8]}_{n}"  # noqa: E731
for contracts, want, why in (
        ([of(BAKERY, 0), of(A, 1), of(A, 2), of(A, 3), of(A, 4)], "ACME CORP", "one odd record among the newest does not decide"),
        ([of(A, 1), of(A, 2), of(A, 3), of(BAKERY, 4), of(BAKERY, 5), of(BAKERY, 6), of(BAKERY, 7)], "ACME CORP", "three newest that agree decide: a former owner stands on the older ones"),
        ([of(BAKERY, 1), of(A, 2), of(BAKERY, 3), of(A, 4)], None, "two against two is no owner"),
        ([of(A, 1)], "ACME CORP", "a unit with one contract has that one's owner"),
        (["CONT_AWD_NOPAGE_1", "CONT_AWD_NOPAGE_2"], None, "no readable contract, no owner")):
    CONTRACTS[A] = contracts
    got = run("spending_recipient_company", recipient_id=A)
    check((got["results"][0]["parent"] if got["results"] else None) == want, f"{why} ({got['results'] or got['empty']})")
    if len(contracts) == 4:
        check("name different owners: BAKERS LLC, ACME CORP" in got["empty"], f"and the card names them ({got['empty']})")
CONTRACTS.clear()
CONTRACTS[A] = [of(A, 1), of(A, 2), of(A, 3)]
AWARD[A], keep = of(BAKERY, 9), AWARD[A]             # money added to an old contract, from the time of another owner
check([r["ticker"] for r in run("spending_new", kind="added")["results"]] == ["ACME"], "the contract in the row does not decide who owns the unit today")
AWARD[A] = keep
CONTRACTS.clear()
import threading, time  # noqa: E401, E402
gate, S.LOOKUP_S, real_total = threading.Event(), 1, S._total
S._total = lambda *a, **k: gate.wait(20) and 0
late = run("spending_listed")
S._total, S.LOOKUP_S = real_total, 8
gate.set()
check([(r["ticker"], r["amount"], r["previous"], r["change"]) for r in late["results"]] == [("ACME", 90.0, None, None)] and late["status"] == "partial" and any("the year before of 1 compan" in n for n in late["notes"]),
      f"a slow year before leaves its column blank and says so, the card does not wait for it ({late['results']})")
gate, keep_owner = threading.Event(), S.owner
run("spending_recipient_company", recipient_id=A)    # A's owner is on disk now
C._cache.clear()
S.owner = lambda rid: gate.wait(20) and {}
with serve(ROUTES):
    began = time.monotonic()
    got = L.behind_many([uid(n) for n in range(40, 52)] + [A], seconds=2)
    gate.set()
check(list(got) == [A] and got[A]["ticker"] == "ACME", f"an owner already on disk does not wait behind slow lookups ({list(got)}, {time.monotonic() - began:.1f}s)")
for job in list(L._running.values()):
    job.exception(timeout=10)
S.owner = keep_owner
check(S.words("::C100663 - BUILDING 10") == "C100663 - building 10", "leftover colons of a form code go")
check(L.owner_ttl({"name": "X"}) > 20 * 86400 and L.owner_ttl({}) <= 86400, "an owner is kept for weeks, 'none found' is asked again the same day")

# ---------------------------------------------------------------- one recipient, one award
out = run("spending_recipient", recipient_id=A)
check("| Contracts, fiscal 2026 | $60 |" in out["content"] and "| Contracts, fiscal 2025 | $40 |" in out["content"] and "Department of Defense: $90" in out["content"], "a unit: this year, the year before, its agencies")
hist = run("spending_recipient_history", recipient_id=OWNER)
check([t["name"] for t in hist["data"]] == ["Contracts", "Grants"] and [v * 1e9 for v in hist["data"][0]["y"]] == [50.0, 90.0] and "units it owns now, at most the 10 largest" in hist["convention"], "an owner's years are those of its units of today")
check([(x, round(v * 1e9, 6)) for x, v in zip(hist["data"][1]["x"], hist["data"][1]["y"])] == [("2026", 7.0)], "its grants too: a state lives on them")
one = run("spending_recipient_company", recipient_id=A)["results"]
check([(r["ticker"], r["parent"], r["recipient_id"]) for r in one] == [("ACME", "ACME CORP", OWNER)], "the listed company behind a unit, and its owner")
none = run("spending_recipient_company", recipient_id=SPACE)
check(none["results"] == [] and "different head offices" in none["empty"], "a company that is not certain is not shown, with the reason")
run("spending_recipient_awards", recipient_id=A)
check(asked[0][1]["filters"]["recipient_search_text"] == ["UEI00000001"] and "recipient_id" not in asked[0][1]["filters"], "awards are asked for by the entity id: that search ignores a recipient id")
out = run("spending_award", award_id=AWARD[A])
check("| Obligated so far | $50.00 million |" in out["content"] and "| Ceiling, if every option is used | $80.00 million |" in out["content"] and "not reported" in out["content"]
      and "Full and open competition, 2 offers, firm fixed price." in out["content"] and "could run to Dec 14, 2030" in out["content"], "one award: obligated, paid and ceiling apart")
check("Ceiling" not in run("spending_award", award_id=AWARD[BAKERY])["content"], "a ceiling under the money committed is left out")
rows = run("spending_award_actions", award_id=AWARD[A])["results"]
check([(r["added"], r["change"]) for r in rows] == [(-1e6, None), (51e6, "First signed")], "each change, also money taken back")
try:
    run("spending_award", award_id="CONT_AWD_NOPAGE_9700")
    check(False, "an award without a page is refused")
except C.CompositeError as e:
    check("some days before its page exists" in str(e), "an award without a page yet says so")
for view, params in (("spending_award", {}), ("spending_recipient", {}), ("spending_recipient", {"recipient_id": "x"}), ("spending_award", {"award_id": "../x"})):
    refused(view, params, "input")

# ---------------------------------------------------------------- the pickers
start = run("spending_start")
check((start["recipient_id"], start["award_id"]) == (A, AWARD[A]), "the pickers open on the largest new contract")
check([r["value"] for r in run("spending_agency_choices")["results"]] == ["", "Department of Defense"], "all agencies first")
labels = {r["value"]: r["label"] for r in run("spending_award_choices", recipient_id=A, award_id="CONT_AWD_X2_9700")["results"]}
check(labels[AWARD[A]] == "$50.00 million · Build a yard · X", f"an award is named by its amount and purpose ({labels[AWARD[A]]})")

# Duplicate recipient names keep UEI and show unit location + UEI; recipients without UEI do not break award choices
_dup_cat = {2026: [(A, "ACME YARD", 60.0), (B, "ACME YARD", 30.0)], 2025: [(A, "ACME YARD", 40.0)]}
_old_cat = dict(CATEGORY)
CATEGORY.clear()
CATEGORY.update(_dup_cat)
PLACES[A], PLACES[B] = ("FORT WORTH", "TX"), ("GRAND PRAIRIE", "TX")
try:
    _dup_out = run("spending_recipients")["results"]
    check(all(r.get("uei") == "U" for r in _dup_out), "spending_recipients preserves uei")
    check([r.get("unit") for r in _dup_out] == ["Fort Worth, TX · U", "Grand Prairie, TX · U"], f"duplicate names carry unit location + UEI ({[r.get('unit') for r in _dup_out]})")
    _dup_choices = run("spending_recipient_choices")["results"]
    check(all("(U)" in r["label"] for r in _dup_choices), f"duplicate choices disambiguated by UEI ({_dup_choices})")
finally:
    CATEGORY.clear()
    CATEGORY.update(_old_cat)
    PLACES.pop(A, None)
    PLACES.pop(B, None)

_no_uei_routes = {**ROUTES, r"usaspending\.gov/api/v2/recipient/": lambda u: {"name": "NO UEI UNIT", "uei": None, "location": {}}}
_aw_no_uei = run("spending_award_choices", routes=_no_uei_routes, recipient_id=A, award_id=AWARD[A])["results"]
check([r["value"] for r in _aw_no_uei] == [AWARD[A]], f"spending_award_choices survives missing UEI and keeps open award ({_aw_no_uei})")
check(S._ceilings_pool is not S._listed_pool, "ceilings and listed lookups use separate pools")
# _disambiguate_units returns promptly when a slow _unit_place exceeds budget (does not block on shutdown(wait=True))
import threading as _th, time as _tm  # noqa: E401, E402
_slow_ev = _th.Event()
_orig_up = S._unit_place
S._unit_place = lambda rid: (_slow_ev.wait(3.0), None)[1]
try:
    _t0 = _tm.monotonic()
    _slow_rows = [{"recipient": "ACME YARD", "recipient_id": A, "uei": "U1"}, {"recipient": "ACME YARD", "recipient_id": B, "uei": "U2"}]
    S._disambiguate_units(_slow_rows, budget=0.15)
    _dt = _tm.monotonic() - _t0
    check(_dt < 0.8 and [r["unit"] for r in _slow_rows] == ["U1", "U2"], f"_disambiguate_units returns promptly on timeout ({_dt:.2f}s, {_slow_rows})")
finally:
    _slow_ev.set()
    S._unit_place = _orig_up

# ---------------------------------------------------------------- the date of each answer: the day USAspending last took in records; an award's own last change
STALE = {r"usaspending\.gov/api/v2/awards/last_updated": {"last_updated": "12/19/2026"}, **{k: v for k, v in ROUTES.items() if "last_updated" not in k}}
check_as_of("spending_new", run("spending_new", routes=STALE), "2026-12-19")
check_as_of("spending_by", run("spending_by", by="agency"), "2026-12-22")
check_as_of("spending_by", run("spending_by", by="agency", routes=STALE), "2026-12-19")
check_as_of("spending_recipients", run("spending_recipients"), "2026-12-22")
check_as_of("spending_recipients", run("spending_recipients", routes=STALE), "2026-12-19")
check_as_of("spending_listed", run("spending_listed"), "2026-12-22")
check_as_of("spending_listed", run("spending_listed", routes=STALE), "2026-12-19")
check_as_of("spending_recipient", run("spending_recipient", recipient_id=A), "2026-12-22")
check_as_of("spending_recipient", run("spending_recipient", recipient_id=A, routes=STALE), "2026-12-19")
check_as_of("spending_recipient_history", run("spending_recipient_history", recipient_id=OWNER), "2026-12-22")
check_as_of("spending_recipient_history", run("spending_recipient_history", recipient_id=OWNER, routes=STALE), "2026-12-19")
check_as_of("spending_recipient_awards", run("spending_recipient_awards", recipient_id=A), "2026-12-22")
check_as_of("spending_recipient_awards", run("spending_recipient_awards", recipient_id=A, routes=STALE), "2026-12-19")
check_as_of("spending_industry_choices", run("spending_industry_choices"), "2026-12-22")
check_as_of("spending_industry_choices", run("spending_industry_choices", routes=STALE), "2026-12-19")
check_as_of("spending_recipient_choices", run("spending_recipient_choices"), "2026-12-22")
check_as_of("spending_recipient_choices", run("spending_recipient_choices", routes=STALE), "2026-12-19")
check_as_of("spending_award_choices", run("spending_award_choices"), "2026-12-22")
check_as_of("spending_award_choices", run("spending_award_choices", routes=STALE), "2026-12-19")
check_as_of("spending_award", run("spending_award", award_id=AWARD[A]), "2026-12-16")
unchanged = {**award_page("/" + AWARD[A]), "period_of_performance": {"start_date": "2026-12-15"}}
check_as_of("spending_award", run("spending_award", award_id=AWARD[A], routes={r"usaspending\.gov/api/v2/awards/CONT_AWD_X0": unchanged, **ROUTES}), "2026-12-15", "never changed: the day it was signed")
check_as_of("spending_award_actions", run("spending_award_actions", award_id=AWARD[A]), "2026-12-20")
S.post = lambda path, body: {**fake_post(path, body), "results": fake_post(path, body)["results"][1:]} if path == "transactions/" else fake_post(path, body)
check_as_of("spending_award_actions", run("spending_award_actions", award_id=AWARD[A]), "2026-12-15", "only the first signature")
S.post = fake_post

done("test_spending_views")
