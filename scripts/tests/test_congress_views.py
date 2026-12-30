"""The Congress cards (composite/gov/congress.py, votes.py, calendar.py), offline. Worked by hand, today being Wednesday 2026-12-23:

Bills of the 119th Congress, by last action:
  H.R. 1   law, 2025-07-04         H.R. 9   'Message on Senate action sent to the House' -> both chambers passed it, 2026-12-21
  S. 5     same message: a Senate bill, so only 'Passed by the Senate', 2026-12-20
  S. 8     introduced and passed the same day, 2026-12-20       H.R. 20  referred to committee, 2026-12-22 -> has not moved
  H.Res. 7 agreed to, 2026-12-19: a resolution, left out unless asked for
Moved in 7 days (since 2026-12-16), bills only: H.R. 9, S. 5, S. 8.

House vote 12 on H.R. 9 (session 2): Republicans A yea, B yea, C nay; Democrats D nay, E not voting. C voted against the party; D is the whole of the
Democratic vote; E did not vote and is not counted. Yeas 2, nays 2.

Schedule: the House listed H.R. 9 (acted on Monday the 21st, left out) and H.R. 20 (still waiting, kept) for the week of 2026-12-21; the Record of
2026-12-21 names the next sittings, the Senate on Thursday the 24th at 7 a.m. and the House at 11 a.m.; one House meeting on the 23rd at 10:00.
"""

import datetime as dt

from _common import check, check_as_of, done, refused

import composite as C
import xwidgets
from _fixtures import no_retry_delays, serve
from composite.gov import calendar as K, congress as B, votes as V

B._today = lambda: dt.date(2026, 12, 23)

# ---------------------------------------------------------------- bill numbers and plain words
check(B.parse_bill("H.R. 1") == (119, "hr", 1) and B.parse_bill("hr1") == (119, "hr", 1) and B.parse_bill("S.J.Res. 4") == (119, "sjres", 4)
      and B.parse_bill("118-hr-2") == (118, "hr", 2) and B.parse_bill("farm") is None and B.parse_bill("H.R. 0") is None, "bill numbers as people write them")
check(B.number((119, "s", 5)) == "S. 5" and B.number((118, "hr", 2)) == "H.R. 2 (118th)", "an earlier Congress is named")
for kind, text, want in (
        ("hr", "Became Public Law No: 119-21.", "Became law"), ("hr", "Presented to President.", "At the White House"), ("s", "Vetoed by President.", "Vetoed"),
        ("hr", "Message on Senate action sent to the House.", "Passed by both chambers"), ("s", "Message on Senate action sent to the House.", "Passed by the Senate"),
        ("s", "Message on House action received in Senate and at desk: House amendment to Senate bill.", "Passed by both chambers"),
        ("hr", "Senate agreed to the House amendment to Senate amendment to H.R. 2317 by Unanimous Consent.", "Passed by both chambers"),
        ("s", "Introduced in the Senate, read twice, considered, read the third time, and passed without amendment by Unanimous Consent.", "Passed by the Senate"),
        ("s", "Introduced in Senate", "In committee"), ("hr", "Referred to the Subcommittee on Health.", "In committee"),
        ("hr", "Received in the Senate and Read twice and referred to the Committee on Finance.", "Passed by the House, in a Senate committee"),
        ("s", "Held at the desk.", "Passed by the Senate, waiting in the House"), ("s", "Motion to proceed to consideration of measure rejected in Senate by Yea-Nay Vote.", "Blocked in the Senate"),
        ("hr", "On motion to suspend the rules and pass the bill Failed by the Yeas and Nays: (2/3 required): 182 - 150", "Voted down in the House"),
        ("s", "On motion to suspend the rules and pass the bill Failed by the Yeas and Nays: (2/3 required): 159 - 173 (Roll no. 381).", "Passed by the Senate, voted down in the House"),
        ("hr", "On motion that the House suspend the rules and agree to the Senate amendments Failed by the Yeas and Nays: (2/3 required): 182 - 150 (Roll no. 383).", "The House voted down the Senate's changes"),
        ("hr", "On passage, the objections of the President to the contrary notwithstanding Failed by the Yeas and Nays: (2/3 required): 233 - 173", "Vetoed, and the House did not override it"),
        ("hr", "Passed House over veto: On passage, the objections of the President to the contrary notwithstanding Passed by the Yeas and Nays: (2/3 required): 415 - 5", "Vetoed; the House voted to override it"),
        ("s", "On motion to suspend the rules and pass the bill Agreed to by voice vote. (text: CR H8147)", "Passed by both chambers"), ("s", "Motion to reconsider laid on the table Agreed to without objection.", "Voted on in the House"),
        ("hr", "Passed Senate without amendment by Unanimous Consent.", "Passed by both chambers"), ("hres", "Motion to reconsider laid on the table Agreed to without objection.", "Voted on in the House"),
        ("sconres", "On motion to suspend the rules and agree to the resolution Agreed to by voice vote.", "Agreed to by both chambers"),
        ("hr", "Motion by Senator Thune to reconsider the vote by which cloture on the motion to proceed to the measure was not invoked entered in Senate.", "Passed by the House, blocked in the Senate"),
        ("hres", "On agreeing to the resolution Agreed to without objection.", "Agreed to by the House"), ("hr", "Sponsor introductory remarks on measure. (CR H6339)", "Other step"),
        ("sres", "Motion to discharge Senate Committee on Foreign Relations rejected by Yea-Nay Vote. 46 - 50. Record Vote Number: 302.", "A vote to take it out of committee failed"),
        ("hres", "On motion to commit with instructions Failed by the Yeas and Nays: 193 - 236 (Roll no. 5).", "A vote to send it back to committee"),
        ("hr", "Two-thirds of the Members present having voted in the affirmative the bill is passed, the objections of the President to the contrary notwithstanding. Passed by the Yeas and Nays: 415 - 5", "Vetoed; the House voted to override it"),
        ("hres", "On motion to suspend the rules and agree to the resolution, as amended Agreed to by voice vote.", "Agreed to by the House"), ("hres", "On agreeing to the resolution, as amended Agreed to by voice vote.", "Agreed to by the House"),
        ("s", "Motion to proceed to consideration of measure agreed to in Senate by Voice Vote.", "Taken up by the Senate"), ("hres", "On motion to table the measure Agreed to by the Yeas and Nays: 214 - 213 (Roll no. 276).", "Set aside by the House"),
        ("hr", "Rule H. Res. 954 passed House.", "Waiting for a House vote"),
        ("hr", "Rule H. Res. 1175 failed passage of House.", "House debate rule failed"),
        ("hr", "Rules Committee Resolution H. Res. 1700 Reported to House. Rule provides for consideration of H.R. 11245 with 1 hour of general debate. Motion to recommit allowed.", "Waiting for a House vote"),
        ("hr", "Veto message received in Senate. Ordered held at the desk.", "Vetoed, sent back to Congress")):
    check(B.standing(kind, text)[1] == want, f"{kind}: '{text[:60]}' is '{want}' ({B.standing(kind, text)[1]})")
check(B.standing("hr", "Motion to reconsider laid on the table Agreed to without objection.", step=True)[1] == "Vote made final (reconsideration tabled)", "motion to reconsider explained in plain English on bill actions")

# ---------------------------------------------------------------- canned sources
LIST = [("119-hr-1", "One Big Bill", "2025-07-04", "Became Public Law No: 119-21."), ("119-hr-9", "Farm Act", "2026-12-21", "Message on Senate action sent to the House."),
        ("119-s-5", "Rail Act", "2026-12-20", "Message on Senate action sent to the House."),
        ("119-s-8", "Glove Act", "2026-12-20", "Introduced in the Senate, read twice, considered, read the third time, and passed without amendment by Unanimous Consent."),
        ("119-hr-20", "Weather &amp; Farm Data Act", "2026-12-22", "Referred to the House Committee on Agriculture."),
        ("119-hres-7", "Honoring farmers", "2026-12-19", "Resolution agreed to in House without objection.")]
BILLS = {"results": [{"bill_id": i, "title": t, "latest_action_date": d, "latest_action": a} for i, t, d, a in LIST]}
LAWS = {"results": [{"law_id": "119-21", "enacted_date": "2025-07-04", "title": "An act to provide", "pdf": "https://www.govinfo.gov/a.pdf"},
                    {"law_id": "119-20", "enacted_date": "2025-06-30", "title": "An act to rename", "pdf": "https://www.govinfo.gov/b.pdf"}]}


def action(day, text, code="", kind="Floor", roll=None, by="House floor actions"):
    vote = f"<recordedVotes><recordedVote><rollNumber>{roll}</rollNumber><chamber>House</chamber><sessionNumber>2</sessionNumber><url>u</url></recordedVote></recordedVotes>" if roll else ""
    return f"<item><actionDate>{day}</actionDate><text>{text}</text><type>{kind}</type><actionCode>{code}</actionCode><sourceSystem><name>{by}</name></sourceSystem>{vote}</item>"


def bill_file(title, actions, extra="", sponsor="<item><bioguideId>A000001</bioguideId><firstName>ANN</firstName><lastName>ALDER</lastName><party>R</party><state>IA</state><district>2</district></item>"):
    return (f"<billStatus><bill><title>{title}</title><introducedDate>2026-01-05</introducedDate><updateDate>2026-12-22T01:00:00Z</updateDate><sponsors>{sponsor}</sponsors>"
            f"<actions>{''.join(actions)}</actions>{extra}</bill></billStatus>")


HR9 = bill_file("Farm Act", [
    action("2026-12-21", "Message on Senate action sent to the House."), action("2026-12-20", "Passed Senate with an amendment by Yea-Nay Vote. 60 - 30.", "17000", by="Senate"),
    action("2026-12-10", "On passage Passed by the Yeas and Nays: 2 - 2 (Roll no. 12).", "H37300", roll=12),
    action("2026-12-10", "Passed/agreed to in House: On passage Passed by the Yeas and Nays: 2 - 2 (Roll no. 12).", "8000", roll=12, by="Library of Congress"),
    action("2026-01-05", "Referred to the House Committee on Agriculture.", "H11100", "IntroReferral")],
    "<cosponsors><item><bioguideId>B000002</bioguideId><firstName>Bo</firstName><lastName>Birch</lastName><party>D</party><state>ME</state><sponsorshipDate>2026-02-01</sponsorshipDate></item></cosponsors>"
    "<committees><item><name>Agriculture Committee</name><chamber>House</chamber><systemCode>hsag00</systemCode><activities><item><name>Referred to</name><date>2026-01-05T15:00:00Z</date></item>"
    "<item><name>Reported by</name><date>2026-06-01T15:00:00Z</date></item></activities></item></committees>"
    "<textVersions><item><type>Engrossed in House</type><date>2026-12-10T05:00:00Z</date><formats><item><url>https://www.govinfo.gov/content/pkg/BILLS-119hr9eh/xml/BILLS-119hr9eh.xml</url></item></formats></item></textVersions>")
HR1 = bill_file("One Big Bill", [action("2025-07-04", "Became Public Law No: 119-21.", "36000", "BecameLaw"), action("2025-07-04", "Signed by President.", "36000", "President"),
                                 action("2025-07-03", "Presented to President.", "28000", "Floor"), action("2025-07-01", "Passed Senate with an amendment", "17000"), action("2025-05-22", "On passage Passed", "8000")],
                "<laws><item><type>Public Law</type><number>119-21</number></item></laws>")
HR7 = bill_file("Road Act", [action("2024-12-20", "Star Print ordered on report 118-7."), action("2024-12-01", "Became Public Law No: 118-7.", "36000")], "<laws><item><type>Public Law</type><number>118-7</number></item></laws>")
HR20 = bill_file("Weather &amp; Farm Data Act", [action("2026-12-22", "Referred to the House Committee on Agriculture.", "H11100", "IntroReferral")])
S5 = bill_file("Rail Act of 2026", [action("2026-12-21", "On motion to suspend the rules and pass the bill Failed by the Yeas and Nays: (2/3 required): 1 - 3 (Roll no. 13).", "H37300"),
                                    action("2026-12-21", "Failed of passage/not agreed to in House On motion to suspend the rules and pass the bill Failed by the Yeas and Nays: (2/3 required): 1 - 3 (Roll no. 13).", "9000", by="Library of Congress"),
                                    action("2026-12-10", "Passed Senate without amendment by Unanimous Consent.", "17000", by="Senate")],
               "<summaries><summary><actionDate>2026-12-10</actionDate><actionDesc>Passed Senate</actionDesc><text>Rail Act of 2026 This bill mends rails.</text></summary></summaries>").replace("<title>Rail Act of 2026<", "<title>Rail Act<")
RECONSIDER = "Motion to reconsider laid on the table Agreed to without objection."
RES8 = bill_file("Rules for debate", [action("2026-12-19", RECONSIDER), action("2026-12-19", "On agreeing to the resolution Failed by recorded vote: 212 - 216 (Roll no. 359).")])
HR40 = bill_file("Bridge Act", [action("2026-12-19", RECONSIDER), action("2026-12-19", "On motion that the House suspend the rules and agree to the Senate amendment Agreed to by voice vote."),
                                action("2026-12-18", "Passed Senate with an amendment by Voice Vote.", "17000"), action("2026-12-10", "Passed/agreed to in House", "8000")])
S6 = bill_file("Plain Act", [action("2026-12-21", RECONSIDER), action("2026-12-21", "On motion to suspend the rules and pass the bill Agreed to by voice vote."),
                              action("2026-12-21", "Passed House: On motion to suspend the rules and pass the bill Agreed to by voice vote.", "8000"), action("2026-12-15", "Passed Senate without amendment by Unanimous Consent.", "17000")])
HR185 = bill_file("Overridden Act", [action("2026-12-17", "Became Public Law No: 119-164.", "36000"), action("2026-12-17", "Passed Senate over veto by Yea-Nay Vote. 98 - 1."),
                                     action("2026-12-17", "Passed Senate over veto: Passed Senate over veto by Yea-Nay Vote. 98 - 1.", "34000")])
HR30 = bill_file("Same Text Act", [action("2026-12-18", "Passed Senate without amendment by Unanimous Consent.", "17000"), action("2026-12-10", "Passed/agreed to in House", "8000")])

ROLLS = ("congress,chamber,rollnumber,date,session,clerk_rollnumber,yea_count,nay_count,nominate_mid_1,bill_number,vote_result,vote_desc,vote_question,dtl_desc,majority_requirement\n"
         "119,House,400,2026-12-10,2,12,2,2,0,HR9,Passed,A bill to help farms,On Passage,,1/2\n119,House,399,2026-11-02,2,11,3,1,0,HR1,Passed,,On Motion,,1/2\n")
SENATE = ("congress,chamber,rollnumber,date,session,clerk_rollnumber,yea_count,nay_count,nominate_mid_1,bill_number,vote_result,vote_desc,vote_question,dtl_desc,majority_requirement\n"
          "119,Senate,700,2026-12-20,2,44,60,30,0,HR9,Bill Passed,Farm Act,On Passage of the Bill,,1/2\n119,Senate,698,2026-10-19,2,42,50,50,0,S5,Bill Passed,Rail Act,On Passage of the Bill,,1/2\n119,Senate,699,2026-12-19,2,43,51,40,0,PN12,Nomination Confirmed,A judge,On the Nomination,,1/2\n")
MEMBERS = ("congress,chamber,icpsr,state_abbrev,party_code,bioname,bioguide_id\n119,President,1,USA,200,\"P, P\",\n119,House,11,IA,200,\"ALDER, Ann\",A000001\n119,House,12,TX,200,\"McBAY, Bea\",M000012\n"
           "119,House,13,OH,200,\"CEDAR, Cal\",C000013\n119,House,14,ME,100,\"DATE, Dee\",D000014\n119,House,15,CA,100,\"ELM, Eve\",E000015\n")
VOTES = "congress,chamber,rollnumber,icpsr,cast_code,prob\n119,House,400,11,1,\n119,House,400,12,1,\n119,House,400,13,6,\n119,House,400,14,6,\n119,House,400,15,9,\n"
FLOOR = ('<floorschedule week-date="2026-12-21"><category type="Items under suspension"><floor-items><floor-item><legis-num>H.R. 9</legis-num><floor-text>Farm Act</floor-text></floor-item>'
         '<floor-item><legis-num>H.R. 20</legis-num><floor-text>Weather Act</floor-text><files><file doc-type="PDF" doc-url="https://docs.house.gov/x.pdf"/></files></floor-item></floor-items></category></floorschedule>')
DAY = '''<h1>Committee Calendar</h1><tr><td><a href="ByEvent.aspx?EventID=7" title="On "Weather" today">On &quot;Weather&quot; today</a><br />
 <span class="text-tiny" title="x">Committee on Agriculture</span></td><td>10:00 AM</td><td>1300 LHOB</td></tr>'''
MODS = '<mods><x ID="id-CREC-2026-12-21-pt1-PgD9"><title>Next Meeting</title></x></mods>'
DIGEST = """<pre>
                       Next Meeting of the SENATE
                       7 a.m., Thursday, December 24

                             Senate Chamber
Program for Thursday: Senate will meet in a pro forma session.
                Next Meeting of the HOUSE OF REPRESENTATIVES
                       11 a.m., Thursday, December 24

                             House Chamber
Program for Thursday: House will meet in Pro Forma session at 11 a.m.
_______________________________________________________________________
</pre>"""
ROUTES = {
    r"/uscongress/bills\?": BILLS, r"/uscongress/laws\?": LAWS, r"/uscongress/amendments\?": {"results": [{"amendment_id": "119-samdt-3"}]}, r"/uscongress/search\?": {"results": [{"bill_id": "119-s-5"}]},
    r"/uscongress/members\b": {"results": [{"bioguide_id": "C000013", "name": "Calvin Cedar", "party": "Republican", "state": "OH", "district": 4, "chamber": "house"}]},
    r"/uscongress/committee_choices\?.*chamber=house": [{"label": "House Committee on Agriculture", "value": "hsag00"}], r"/uscongress/committee_choices\?.*chamber=senate": [{"label": "Senate Committee on Finance", "value": "ssfi00"}],
    r"/uscongress/committee_choices\?.*chamber=joint": [],
    r"/uscongress/committee_members_data": {"members": [{"name": "Dee Date", "title": "Ranking Member", "party": "Democrat", "state": "ME", "bioguide_id": "D000014"}, {"name": "Bea McBay", "title": "Chairwoman", "party": "Republican", "state": "TX", "bioguide_id": "M000012"}]},
    r"/uscongress/member_info_data": {"name": "Ann Alder", "committees": [{"committee": "House Committee on Agriculture — Subcommittee on Farms", "title": "Member"}]},
    r"/uscongress/committee_documents": {"results": [{"date": "2026-12-01", "doc_type": "report", "citation": "H. Rept. 119-1", "title": "Report", "package_id": "CRPT-119hrpt1", "doc_url": "https://www.govinfo.gov/r.pdf"},
                                                     {"date": "2026-12-22", "doc_type": "legislation", "title": "Weather Act", "package_id": "BILLS-119hr20ih", "doc_url": "https://www.govinfo.gov/b.pdf"}]},
    r"BILLSTATUS-119hr9\.xml": HR9, r"BILLSTATUS-119hr1\.xml": HR1, r"BILLSTATUS-119hr20\.xml": HR20, r"BILLSTATUS-119hr30\.xml": HR30, r"BILLSTATUS-119s5\.xml": S5, r"BILLSTATUS-119hres8\.xml": RES8, r"BILLSTATUS-119hr40\.xml": HR40, r"BILLSTATUS-119s6\.xml": S6, r"BILLSTATUS-119hr185\.xml": HR185, r"BILLSTATUS-118hr7\.xml": HR7, r"H119_rollcalls": ROLLS, r"S119_rollcalls": SENATE,
    r"H119_members": MEMBERS, r"H119_votes": VOTES, r"billsthisweek/20261221/": FLOOR, r"ByDay\.aspx\?DayID=12232026": DAY, r"ByDay\.aspx": "<h1>Committee Calendar</h1>",
    r"CREC-2026-12-21/mods": MODS, r"CREC-2026-12-21/html": DIGEST,
}


def run(view, routes=None, **params):
    C._cache.clear()
    C._backoff.clear()
    C._neg.clear()
    for f in C.CACHE_DIR.glob("crec_*.json"):
        f.unlink()
    with no_retry_delays(), serve(routes or ROUTES):
        return C.dispatch(view, params)


# ---------------------------------------------------------------- bills
out = run("congress_bills")
check([(r["bill"], r["stage"]) for r in out["results"]] == [("H.R. 9", "Passed by both chambers"), ("S. 8", "Passed by the Senate"), ("S. 5", "Passed by the Senate, voted down in the House")]
      or {r["bill"] for r in out["results"]} == {"H.R. 9", "S. 8", "S. 5"} and out["results"][0]["bill"] == "H.R. 9", f"what moved in a week, without the referral and the resolution ({[r['bill'] for r in out['results']]})")
check_as_of("congress_bills", out, "2026-12-21")
check("1 others" in out["convention"] or "1 other" in out["convention"], "how many still wait in committee is said")
check({r["bill"] for r in run("congress_bills", kind="all")["results"]} == {"H.R. 9", "S. 8", "S. 5", "H.Res. 7"}, "resolutions when asked for")
# the same formality follows a vote that carried and one that failed: such a bill is read from its own file, as its page is
vague = {**ROUTES, r"/uscongress/bills\?": {"results": BILLS["results"] + [{"bill_id": i, "title": "T", "latest_action_date": "2026-12-19", "latest_action": RECONSIDER} for i in ("119-hres-8", "119-hr-40", "119-hr-41")]}}
vague = {r"/uscongress/bills\?": vague.pop(r"/uscongress/bills\?"), **vague}
said = {r["bill"]: r["stage"] for r in run("congress_bills", routes=vague, kind="all")["results"]}
check((said["H.Res. 8"], said["H.R. 40"], said["H.R. 41"]) == ("Voted down in the House", "Passed by both chambers", "Voted on in the House"), f"a vote's outcome is never guessed from what follows it ({said})")
check("Both agreed on the same text; it goes to the President next." in run("congress_bill", bill_id="hr40")["content"], "one chamber took the other's changes: the text is the same")
dates = [r["action_date"] for r in run("congress_bills", routes=vague, kind="all")["results"]]
check(dates == sorted(dates, reverse=True), f"newest first, also after a bill's own file moved its date ({dates})")
check("Both agreed on the same text; it goes to the President next." in run("congress_bill", bill_id="s6")["content"], "the House passed it as the Senate wrote it")
check(len(run("congress_bill_actions", bill_id="hr185")["results"]) == 2, "a vote over a veto stands there once")
committed = {r"BILLSTATUS-119hres5\.xml": bill_file("Rules of the House", [action("2025-01-03", "On agreeing to the resolution Agreed to by the Yeas and Nays: 215 - 209 (Roll no. 4)."),
    action("2025-01-03", "On motion to commit with instructions Failed by the Yeas and Nays: 209 - 216 (Roll no. 3).")]), **ROUTES}
check("**Agreed to by the House.**" in run("congress_bill", bill_id="119-hres-5", routes=committed)["content"], "a failed motion to send it back does not hide that the House agreed to it")
# the data service hands over every vote and veto of a bill, not only its last action, which is often a formality or an older committee's paper
STAR, HEARD = "Star Print ordered on report 119-147.", "Committee on the Judiciary. Hearings held."
MOVES = {"119-hr-2400": ("2026-12-09", STAR, [["2026-12-09", "", STAR], ["2026-12-02", "36000", "Became Public Law No: 119-20."], ["2026-12-02", "36000", "Signed by President."], ["2026-11-24", "28000", "Presented to President."]]),
         "119-hr-504": ("2026-12-18", "The Chair directed the Clerk to notify the Senate of the action of the House.", [["2026-12-18", "", "The Chair directed the Clerk to notify the Senate of the action of the House."],
                        ["2026-12-18", "", "On passage, the objections of the President to the contrary notwithstanding Failed by the Yeas and Nays: 236 - 188"], ["2026-12-10", "31000", "Vetoed by President."], ["2026-12-01", "28000", "Presented to President."]]),
         "119-hr-528": ("2026-12-17", HEARD, [["2026-12-17", "", HEARD], ["2026-06-01", "8000", "Passed/agreed to in House"]]),
         "119-hr-529": ("2026-12-17", HEARD, []), "119-hr-260": ("2026-12-17", "Placed on Senate Legislative Calendar under General Orders. Calendar No. 1.",
                        [["2026-12-17", "", "Placed on Senate Legislative Calendar under General Orders. Calendar No. 1."], ["2026-06-01", "8000", "Passed/agreed to in House"]]),
         "119-hr-261": ("2026-12-17", "Placed on the Union Calendar, Calendar No. 2.", [])}
whole = {r"/uscongress/bills\?": {"results": BILLS["results"] + [{"bill_id": i, "title": "T " + i, "latest_action_date": d, "latest_action": a, "moves": m} for i, (d, a, m) in MOVES.items()]},
         **{k: v for k, v in ROUTES.items() if "/bills" not in k}}
said = {r["bill_id"]: r["stage"] for r in run("congress_bills", routes=whole, kind="all", days="30")["results"]}
want = {"119-hr-2400": "Became law", "119-hr-504": "Vetoed, and the House did not override it", "119-hr-528": "Passed by the House, now in the Senate", "119-hr-529": "Heard in committee",
        "119-hr-260": "Passed by the House, now in the Senate", "119-hr-261": "Waiting for a House vote"}
check({k: said.get(k) for k in want} == want, f"a list says what the bill's page says, whatever came last ({ {k: said.get(k) for k in want} })")
law = next(r for r in run("congress_laws", routes=whole)["results"] if r["law"] == "Public Law 119-20")
check((law["bill_id"], law["date"], law["title"]) == ("119-hr-2400", "2026-12-02", "T 119-hr-2400"), f"a law leads to its bill, whatever came after it ({law})")
old = run("congress_bills", q="118-hr-7")["results"][0]
check(old["stage"] == "Became law", f"a law of an earlier Congress is a law in the list too ({old['stage']})")
check(said.get("119-s-5") == "Passed by the Senate, voted down in the House", "a bill's own file is newer than the list")
found = run("congress_bills", q="farm")["results"]
check([(r["bill"], r["found_in"]) for r in found if r["found_in"] == "Text"] == [("S. 5", "Text")] and {r["bill"] for r in found if r["found_in"] == "Title"} == {"H.R. 9", "H.R. 20"},
      f"a topic: titles first, then the printed text ({[(r['bill'], r['found_in']) for r in found]})")
check([r["bill"] for r in run("congress_bills", q="H.R. 1")["results"]] == ["H.R. 1"] and {r["bill"] for r in run("congress_bills", q="5")["results"]} == {"S. 5"}, "a number, with or without its series")
none = run("congress_bills", q="zebra", routes={**ROUTES, r"/uscongress/search\?": {"results": []}})
check(none["results"] == [] and "zebra" in none["empty"], "nothing found says so")
refused("congress_bills", {"days": "5"}, "input")

down = run("congress_bill", bill_id="S. 5")["content"]
check("**Passed by the Senate, voted down in the House.** It can be brought up again." in down, "a bill voted down says so in its headline, as the list does")
check("### CRS Summary\n\nThis bill mends rails." in down, "the summary starts after the bill's own title, its year included")
check(len(run("congress_bill_actions", bill_id="S. 5")["results"]) == 2, "a failed vote stands there once, not again in the Library's words")
bill = run("congress_bill", bill_id="H.R. 9")
check("**Passed by both chambers.** Both must agree on the same text" in bill["content"] and "| Passed by the House | Dec 10, 2026 |" in bill["content"] and "Ann Alder (Republican, IA), with 1 cosponsor: 1 Democrat" in bill["content"],
      "one bill: where it stands, its steps, its sponsor")
check("**Law.** It is Public Law 119-21." in run("congress_bill", bill_id="hr1")["content"], "a law says its number")
check("Both agreed on the same text; it goes to the President next." in run("congress_bill", bill_id="hr30")["content"], "the second chamber passed it unchanged: the President is next")
check("**In committee.** The committee has to act before the House votes. If it is not law by Jan 3, 2027" in run("congress_bill", bill_id="119-hr-20")["content"], "a new bill: what has to happen, and until when")
# H.R. 8035 regression: failed House debate rule (never reported by committee) is neither 'Out of committee' nor 'Waiting for a House vote'
hr8035 = {r"BILLSTATUS-119hr8035\.xml": bill_file("Border Bill", [
    action("2026-04-17", "Rule H. Res. 1175 failed passage of House."),
    action("2026-04-15", "Rules Committee Resolution H. Res. 1175 Reported to House."),
    action("2026-03-24", "Referred to the House Committee on the Judiciary.", "H11100", "IntroReferral")]),
    r"BILLSTATUS-119hr8036\.xml": bill_file("Direct Floor Bill", [
    action("2026-04-15", "Rules Committee Resolution H. Res. 1176 Reported to House."),
    action("2026-03-24", "Referred to the House Committee on the Judiciary.", "H11100", "IntroReferral")]), **ROUTES}
b8035 = run("congress_bill", bill_id="H.R. 8035", routes=hr8035)["content"]
check("**House debate rule failed.**" in b8035 and "Out of committee" not in b8035 and "Waiting for a House vote" not in b8035, f"H.R. 8035 failed debate rule ({b8035[:220]})")
b8036 = run("congress_bill", bill_id="H.R. 8036", routes=hr8035)["content"]
check("**Waiting for a House vote.**" in b8036 and "Out of committee" not in b8036, f"Rules Committee resolution without committee report is not 'Out of committee' ({b8036[:220]})")
recons = {r"BILLSTATUS-119hr99\.xml": bill_file("Finalized Bill", [
    action("2026-12-10", "Motion to reconsider laid on the table Agreed to without objection."),
    action("2026-12-10", "On passage Passed by the Yeas and Nays: 220 - 200 (Roll no. 12).", "H37300", roll=12)]), **ROUTES}
check(run("congress_bill_actions", bill_id="H.R. 99", routes=recons)["results"][0]["step"] == "Vote made final (reconsideration tabled)", "bill action timeline explains motion to reconsider")
check("H.R. 9 ·" in run("congress_bill")["content"], "without a pick: the bill that moved last")
for bad, words in (("farm", "not a bill number"), ("H.R. 99", "There is no H.R. 99"), ("100-hr-1", "start with the 108th")):
    try:
        run("congress_bill", bill_id=bad)
        check(False, f"{bad} is refused")
    except C.CompositeError as e:
        check(e.kind == "input" and words in str(e), f"'{bad}': {e}")
acts = run("congress_bill_actions", bill_id="H.R. 9")["results"]
check([a["step"] for a in acts] == ["Passed by both chambers", "Passed by the Senate", "Passed by the House", "In committee"] and acts[2]["vote"] == "House vote 12" and acts[2]["vote_id"] == "119-h-2-12",
      f"each step once, with its vote ({[a['step'] for a in acts]})")
check([(p["name"], p["role"], p["since"]) for p in run("congress_bill_people", bill_id="H.R. 9")["results"]] == [("Ann Alder", "Sponsor", "2026-01-05"), ("Bo Birch", "Cosponsor", "2026-02-01")], "sponsor, then cosponsors")
com = run("congress_bill_committees", bill_id="H.R. 9")["results"][0]
check(com["committee_name"] == "House Agriculture Committee" and com["did"] == "Sent here, sent on to the floor" and com["committee"] == "hsag00" and com["date"] == "2026-06-01", "committees and what they did")
text = run("congress_bill_texts", bill_id="H.R. 9")["results"][0]
check(text["what"] == "As passed by the House" and text["url"].endswith("/BILLS-119hr9eh/pdf/BILLS-119hr9eh.pdf"), "printed versions open as PDF")
laws = run("congress_laws")
check([(r["law"], r["title"], r["law_id"]) for r in laws["results"]] == [("Public Law 119-21", "One Big Bill", "119-21"), ("Public Law 119-20", "An act to rename", "119-20")], "laws under the bill's own name")
start = run("congress_start")
check((start["bill_id"], start["bioguide_id"], start["committee"], start["vote_id"], start["law_id"], start["amendment_id"]) == ("119-hr-9", "A000001", "hsag00", "119-s-2-44", "119-21", "119-samdt-3"), "what the pickers open on")
part = run("congress_start", routes={k: "http5xx" if "laws" in k else v for k, v in ROUTES.items()})
check(part["bill_id"] == "119-hr-9" and part.get("law_id") is None and part["status"] == "partial", "a source that is down leaves its picker empty, the others open")

# ---------------------------------------------------------------- votes
v = run("congress_votes")
check([(r["vote"], r["bill"], r["yeas"]) for r in v["results"]] == [("Senate vote 44", "H.R. 9", 60), ("Senate vote 43", "Nomination", 51), ("House vote 12", "H.R. 9", 2)] and v["results"][1]["bill_id"] is None,
      "votes of 14 days, newest first; a nomination has no bill to open")
check(v["results"][2]["about"] == "Farm Act", "a long official title gives way to the bill's short one")
check_as_of("congress_votes", v, "2026-12-20")
one = run("congress_vote", vote_id="119-h-2-12")["content"]
check("**Passed**, 2 to 2" in one and "| Republicans | 2 | 1 | 0 | 0 |" in one and "| Democrats | 0 | 1 | 0 | 1 |" in one and "1 member voted against the majority" in one and "clerk.house.gov/Votes/202612" in one, f"one vote by party ({one})")
who = run("congress_vote_members", vote_id="119-h-2-12")["results"]
check((who[0]["name"], who[0]["against_party"]) == ("Calvin Cedar", "Yes") and sum(r["against_party"] == "Yes" for r in who) == 1 and {r["name"] for r in who} == {"Calvin Cedar", "Ann Alder", "Bea McBay", "Dee Date", "Eve Elm"},
      f"who broke with their party comes first, names as written ({[r['name'] for r in who]})")
check(len(run("congress_vote_members", vote_id="119-h-2-12", show="against")["results"]) == 1, "only those against their party")
check("Vice President's vote decided it" in run("congress_vote", vote_id="119-s-2-42")["content"] and "Vice President" not in one, "a tied Senate vote that carried was decided by the Vice President; a tie in the House was not")
check([r["vote"] for r in run("congress_bill_votes", bill_id="H.R. 9")["results"]] == ["Senate vote 44", "House vote 12"], "votes on one bill")
# a vote that only the bill's own file has so far: no question, no result, so the words of the step are all there is
late = run("congress_bill_votes", bill_id="H.R. 97", routes={r"BILLSTATUS-119hr97\.xml": bill_file("To test", [action("2026-12-18", "On motion that the House agree to the Senate amendment Agreed to by the Yeas and Nays: 220 - 200 (Roll no. 77).", "H41610", roll=77)]), **ROUTES})["results"]
cols = {c["field"]: c for c in xwidgets.widgets()["x_congress_bill_votes"]["data"]["table"]["columnsDefs"]}
check(late[0]["vote"] == "House vote 77" and late[0]["question"] is None and late[0]["result"] is None and "agree to the Senate amendment" in late[0]["about"] and "about" in cols and not cols["about"].get("hide"),
      f"a roll call always says what was voted on ({late}, {cols.get('about')})")
check("No roll call on H.R. 20" in run("congress_bill_votes", bill_id="H.R. 20")["empty"], "a bill without a vote says so")
refused("congress_vote", {"vote_id": "12"}, "input")

# ---------------------------------------------------------------- members and committees
seat = run("congress_member_committees", bioguide_id="A000001")["results"][0]
check((seat["committee_name"], seat["subcommittee"], seat["committee"]) == ("House Committee on Agriculture", "Subcommittee on Farms", "hsag00"), "a member's seat leads to the committee")
seats = run("congress_committee_members", committee="hsag14")
check([r["role"] for r in seats["results"]] == ["Chairwoman", "Ranking Member"] and "House Committee on Agriculture: 1 " in seats["convention"], "a committee's members, the chair first; a subcommittee opens its committee")
papers = run("congress_committee_papers", committee="hsag00")["results"]
check([(p["type"], p["paper"], p["bill_id"]) for p in papers] == [("Bill", "H.R. 20", "119-hr-20"), ("Report", "H. Rept. 119-1", None)], "a committee's papers, newest first; a report opens no bill")
refused("congress_committee_members", {"committee": ""}, "input")
refused("congress_member_committees", {"bioguide_id": "Reed"}, "input")

# ---------------------------------------------------------------- what is next
s = run("congress_schedule")
rows = [(r["when"], r["chamber"], r["bill"], r["title"]) for r in s["results"]]
check(rows == [("Wed Dec 23, 10:00 am", "House", None, 'On "Weather" today'), ("This week", "House", "H.R. 20", "Weather Act"), ("Thu Dec 24, 7:00 am", "Senate", None, "Senate will meet in a pro forma session."),
               ("Thu Dec 24, 11:00 am", "House", None, "House will meet in Pro Forma session at 11 a.m.")], f"soonest first, without the bill already acted on ({rows})")
check(s["results"][0]["committee"] == "hsag00" and s["results"][1]["place"] == "Now: in committee" and any("1 of the 2 bills" in n for n in s["notes"]), "a meeting leads to its committee; a floor bill says where it stands")
check([r["title"] for r in run("congress_schedule", committee="hsag00")["results"]] == ['On "Weather" today'], "one committee's meetings")
quiet = run("congress_schedule", committee="ssfi00")
check(quiet["results"] == [] and "Senate Committee on Finance" in quiet["empty"], "a committee without meetings says so")
check(run("congress_schedule", routes={**ROUTES, r"billsthisweek": "http404"}, kind="floor")["results"][0]["what"] in ("Next sitting", "On the floor this week"), "an unpublished week leaves the sittings")
check(K.clock("2:30 p.m.") == "14:30" and K.clock("12 noon") == "12:00" and K.clock("12:15 a.m.") == "00:15" and K.clock("after votes") is None, "times")
check(K._date_after(dt.date(2026, 12, 30), "January 4") == dt.date(2027, 1, 4), "a January date in a December issue is of the next year")
down = {k: "timeout" for k in ROUTES}
try:
    run("congress_schedule", routes=down)
    check(False, "nothing answered")
except C.CompositeError as e:
    check(e.kind in ("upstream", "timeout"), f"nothing answered is an error, not an empty week ({e})")
check(V._cased("McCONNELL") == "McConnell" and V._cased("CORTEZ MASTO") == "Cortez Masto" and V._cased("O'ROURKE") == "O'Rourke", "names as written")

# ---------------------------------------------------------------- the date of each answer
# H.R. 9's newest action is of 2026-12-21; the file of H.R. 1 was introduced (2026-01-05) after its last action (2025-07-04), so that day is its newest
check_as_of("congress_bill", run("congress_bill", bill_id="H.R. 9"), "2026-12-21")
check_as_of("congress_bill", run("congress_bill", bill_id="hr1"), "2026-01-05")
check_as_of("congress_bill_actions", run("congress_bill_actions", bill_id="H.R. 9"), "2026-12-21")
check_as_of("congress_bill_actions", run("congress_bill_actions", bill_id="hr1"), "2026-01-05")
check_as_of("congress_bill_people", run("congress_bill_people", bill_id="H.R. 9"), "2026-12-21")
check_as_of("congress_bill_people", run("congress_bill_people", bill_id="hr1"), "2026-01-05")
check_as_of("congress_bill_committees", run("congress_bill_committees", bill_id="H.R. 9"), "2026-12-21")
check_as_of("congress_bill_committees", run("congress_bill_committees", bill_id="hr1"), "2026-01-05")
check_as_of("congress_bill_texts", run("congress_bill_texts", bill_id="H.R. 9"), "2026-12-21")
check_as_of("congress_bill_texts", run("congress_bill_texts", bill_id="hr1"), "2026-01-05")
check_as_of("congress_bill_votes", run("congress_bill_votes", bill_id="H.R. 9"), "2026-12-20")
check_as_of("congress_bill_votes", run("congress_bill_votes", bill_id="S. 5"), "2026-10-19")
check_as_of("congress_bills", run("congress_bills", q="118-hr-7"), "2024-12-20", "a law of an earlier Congress")
check_as_of("congress_bill_choices", run("congress_bill_choices"), "2026-12-21")
early = {"results": [r for r in BILLS["results"] if r["latest_action_date"] <= "2026-12-20"]}
check_as_of("congress_bill_choices", run("congress_bill_choices", routes={**ROUTES, r"/uscongress/bills\?": early}), "2026-12-20", "nothing after the 20th")
check_as_of("congress_laws", run("congress_laws"), "2025-07-04")
check_as_of("congress_laws", run("congress_laws", routes=whole), "2026-12-02", "a law the bills know before the list of laws does")
check_as_of("congress_committee_papers", run("congress_committee_papers", committee="hsag00"), "2026-12-22")
older = {"results": [{"date": "2026-12-01", "doc_type": "report", "citation": "H. Rept. 119-1", "title": "Report", "package_id": "CRPT-119hrpt1", "doc_url": "https://www.govinfo.gov/r.pdf"}]}
check_as_of("congress_committee_papers", run("congress_committee_papers", committee="hsag00", routes={**ROUTES, r"/uscongress/committee_documents": older}), "2026-12-01")
check_as_of("congress_schedule", run("congress_schedule"), "2026-12-23", "the House calendar as it stands today")
check_as_of("congress_schedule", run("congress_schedule", committee="ssfi00"), "2026-12-21", "the Senate's meetings: the newest Record")
check_as_of("congress_vote", run("congress_vote", vote_id="119-h-2-12"), "2026-12-10")
check_as_of("congress_vote", run("congress_vote", vote_id="119-s-2-42"), "2026-10-19")
check_as_of("congress_vote_members", run("congress_vote_members", vote_id="119-h-2-12"), "2026-12-10")
check_as_of("congress_vote_members", run("congress_vote_members", vote_id="119-h-2-11", routes={**ROUTES, r"H119_votes": VOTES.replace(",400,", ",399,")}), "2026-11-02")
check_as_of("congress_votes", run("congress_votes", routes={**ROUTES, r"S119_rollcalls": SENATE.replace("2026-12-20", "2026-12-18")}), "2026-12-19")
check_as_of("congress_vote_choices", run("congress_vote_choices"), "2026-12-20")
check_as_of("congress_vote_choices", run("congress_vote_choices", routes={**ROUTES, r"S119_rollcalls": SENATE.replace("2026-12-20", "2026-12-18")}), "2026-12-19")

# ---------------------------------------------------------------- one Congress follows another: Monday 2027-01-04, the 120th sits since Sunday
from composite.core import contract  # noqa: E402

B._today = lambda: dt.date(2027, 1, 4)
contract.latest_possible = lambda: "2027-01-05"
# GovInfo and Voteview have no file of the 120th yet (the data service passes GovInfo's 404 on in its own message)
JAN = {r"/uscongress/(?:bills|laws|search)\?.*congress=120": "http404", r"[HS]120_": "http404", **ROUTES}
out = run("congress_bills", routes=JAN, days="30")
check([(r["bill"], r["stage"]) for r in out["results"]] == [("H.R. 9 (119th)", "Expired"), ("S. 8 (119th)", "Expired"), ("S. 5 (119th)", "Expired")] or {r["stage"] for r in out["results"]} == {"Expired"},
      f"before the new Congress has files: the last one's bills, expired ({[(r['bill'], r['stage']) for r in out['results']]})")
check(any("120th Congress began on Jan 3, 2027; GovInfo has no bills of it yet" in n for n in out["notes"]) and out["status"] == "ok" and "still wait" not in out["convention"], f"and the card says so ({out['notes']})")
check("**Expired.** The 119th Congress ended on Jan 3, 2027" in run("congress_bill", routes=JAN)["content"], "the bill card opens on the last Congress's newest bill")
start = run("congress_start", routes=JAN)
check((start["bill_id"], start["vote_id"], start["law_id"]) == ("119-hr-9", "119-s-2-44", "119-21") and start["status"] == "ok", f"the pickers open ({start})")
check([r["vote"] for r in run("congress_votes", routes=JAN, days="30")["results"]] == ["Senate vote 44", "Senate vote 43", "House vote 12"], "December's votes stay among the recent ones")
check(len(run("congress_vote_choices", routes=JAN)["results"]) >= 4 and run("congress_bill_choices", routes=JAN)["results"][0]["label"].startswith("H.R. 9 (119th)"), "the pickers list the last Congress")
laws = run("congress_laws", routes=JAN)
check(laws["results"][0]["law"] == "Public Law 119-21" and "119th Congress" in laws["convention"] and any("has made no law yet" in n for n in laws["notes"]), "the laws are those of the last Congress until the new one makes one")
# the first bills of the 120th are there, its votes of one chamber too
FEB = {r"/uscongress/bills\?.*congress=120": {"results": [{"bill_id": "120-hr-1", "title": "First Act", "latest_action_date": "2027-01-04", "latest_action": "Placed on the Union Calendar, Calendar No. 1."}]},
       r"H120_rollcalls": ROLLS.split("\n")[0] + "\n120,House,1,2027-01-04,1,2,218,215,0,HR1,Passed,First Act,On Passage,,1/2\n", r"[HS]120_": "http404", **{k: v for k, v in JAN.items() if "120" not in k}}
out = run("congress_bills", routes=FEB, days="30")
check([r["bill"] for r in out["results"]][:2] == ["H.R. 1", "H.R. 9 (119th)"] and out["results"][0]["stage"] == "Waiting for a House vote", f"new bills lead, December's follow ({[r['bill'] for r in out['results']]})")
check([r["vote_id"] for r in run("congress_votes", routes=FEB, days="30")["results"]][:2] == ["120-h-1-2", "119-s-2-44"], "the same for votes")
check([r["bill"] for r in run("congress_bills", routes=FEB, q="farm")["results"]] == [] or all("119th" not in r["bill"] for r in run("congress_bills", routes=FEB, q="first")["results"]), "a search covers the sitting Congress")
check(run("congress_laws", routes=FEB)["results"][0]["law"] == "Public Law 119-21", "still the last Congress's laws")
try:
    run("congress_bills", routes={r"/uscongress/bills\?.*congress=120": "http5xx", **JAN})
    check(False, "a source that is down is not taken for a new Congress without bills")
except C.CompositeError as e:
    check(e.kind != "not_covered", f"a source that is down stays an error ({e})")
B._today = lambda: dt.date(2027, 6, 1)
try:
    run("congress_bills", routes=JAN)
    check(False, "in June a missing Congress is an error")
except C.CompositeError as e:
    check("120th Congress" in str(e), f"in June a Congress without files is said, not replaced ({e})")

done("test_congress_views")
