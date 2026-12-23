"""Card definitions of the Congress and Federal Spending dashboards (xwidgets.py adds them to the terminal's own widgets)."""

from __future__ import annotations

from composite.gov import calendar as cal, congress as bills, votes


def click(param, field):
    """A cell that sets `param` (a picker at the top, or the cards of the tab) to the row's `field`."""
    return {"renderFn": "cellOnClick", "renderFnParams": {"actionType": "groupBy", "groupBy": {"paramName": param, "valueField": field}}}


def opts(d):
    return [{"label": v, "value": k} for k, v in d.items()]


def strip(*names):
    return [{"param": n, "kind": "param"} for n in names]


BILL, MEMBER, COMMITTEE, VOTE = click("bill_id", "bill_id"), click("bioguide_id", "bioguide_id"), click("committee", "committee"), click("vote_id", "vote_id")


def congress(_w, _p, _col):
    sub = "Government"
    bill_param = _p("bill_id", "Bill", "", "A bill number, such as H.R. 1 or S. 5. Blank: the bill that moved last.")
    vote_param = _p("vote_id", "Vote", "", "Picked at the top or by a click in a list of votes. Blank: the newest.", show=False)
    committee_param = _p("committee", "Committee", "", "Picked at the top or by a click on a committee.", show=False)
    member_param = _p("bioguide_id", "Member", "", "Picked at the top or by a click on a name.", show=False)
    hidden = lambda f, n: _col(f, n, "text", hide=True)  # noqa: E731
    pdf = _col("url", "Open", "text", "The printed document (PDF).", linkLabel="PDF")
    bill_cols = [_col("bill", "Bill", "text", "Click: open this bill.", pinned="left", **BILL),
                 _col("stage", "Where it stands", "text", "In plain words, from the last action. 'Other step' means no rule covers the wording: read the last action."),
                 _col("title", "Title", "text", "Click: open this bill.", **BILL),
                 _col("action_date", "Last action", "dateString"), _col("action", "In the official words", "text"),
                 _col("found_in", "Found in", "text", "Searching: whether the words are in the title or in the printed text."), hidden("bill_id", "Bill ID")]
    vote_cols = [_col("date", "Date", "dateString", pinned="left"), _col("vote", "Vote", "text", "Click: see how each member voted.", **VOTE), _col("bill", "Bill", "text", "Click: open this bill.", **BILL),
                 _col("about", "About", "text"), _col("result", "Result", "text", "As the chamber announced it."), _col("yeas", "Yeas", formatterFn="int", unit="count"),
                 _col("nays", "Nays", formatterFn="int", unit="count"), _col("question", "Question", "text", "What was voted on: the bill itself, or a motion about it."),
                 _col("chamber", "Chamber", "text", hide=True), hidden("bill_id", "Bill ID"), hidden("vote_id", "Vote ID")]
    return [
        _w("x_congress_bills", "Bills: what moved, or find one", "Bills of the sitting Congress that took a step beyond being introduced, newest first. Type a topic (stablecoin, farm, tariff) or a "
           "number (H.R. 1) to search the whole Congress. A click opens the bill. Bills are read from GovInfo's status files, which follow the chambers by about a day. No key needed.",
           "table", "/x/congress_bills",
           [_p("q", "Topic or number", "", "Words of the title or text, or a number such as H.R. 1. Blank: what moved lately."),
            _p("days", "Moved in", "7", "Without a topic: bills with a step in the last days.", options=opts(bills.DAY_OPTIONS)),
            _p("kind", "Show", "law", "Resolutions of one chamber, which cannot become law, are left out unless picked.", options=opts(bills.KINDS))],
           sub, ["GovInfo"], w=24, h=20, refetch=1800000, strip=strip("q", "days", "kind"), cols=bill_cols),
        _w("x_congress_bill", "The bill", "One bill on one page: where it stands and what has to happen next, the steps it has taken, who is behind it and what it does.",
           "markdown", "/x/congress_bill", [bill_param], sub, ["GovInfo"], w=20, h=24, refetch=1800000),
        _w("x_congress_bill_actions", "What happened to it", "Every recorded step of the bill, newest first, in plain and in official words. A click on a vote shows how each member voted.",
           "table", "/x/congress_bill_actions", [bill_param], sub, ["GovInfo"], w=24, h=16, refetch=1800000,
           cols=[_col("date", "Date", "dateString", pinned="left"), _col("step", "Step", "text", "In plain words."), _col("vote", "Vote", "text", "Click: see how each member voted.", **VOTE),
                 _col("action", "In the official words", "text"), _col("chamber", "Chamber", "text", hide=True), hidden("vote_id", "Vote ID")]),
        _w("x_congress_bill_people", "Who is behind it", "The sponsor, then the cosponsors in the order they signed. A click opens the member.",
           "table", "/x/congress_bill_people", [bill_param], sub, ["GovInfo"], w=16, h=16, refetch=3600000,
           cols=[_col("name", "Name", "text", "Click: open this member.", pinned="left", **MEMBER), _col("role", "Role", "text"), _col("party", "Party", "text"), _col("state", "State", "text"),
                 _col("district", "District", formatterFn="int", unit="count", hide=True), _col("since", "Since", "dateString"), hidden("bioguide_id", "Member ID")]),
        _w("x_congress_bill_committees", "Committees it went to", "Each committee the bill was sent to and what that committee did. A click opens the committee.",
           "table", "/x/congress_bill_committees", [bill_param], sub, ["GovInfo"], w=14, h=12, refetch=3600000,
           cols=[_col("committee_name", "Committee", "text", "Click: open this committee.", pinned="left", **COMMITTEE), _col("did", "What it did", "text"), _col("date", "Last", "dateString"),
                 hidden("committee", "Committee ID")]),
        _w("x_congress_bill_votes", "Votes on it", "Roll calls on the bill, its amendments and the motions about it. A click shows how each member voted. Many bills pass without a roll call.",
           "table", "/x/congress_bill_votes", [bill_param], sub, ["Voteview", "GovInfo"], w=16, h=16, refetch=3600000,
           cols=[c for c in vote_cols if c["field"] not in ("bill", "bill_id", "about")]),
        _w("x_congress_bill_texts", "Its printed versions", "Each text of the bill the Government Publishing Office printed, newest first.",
           "table", "/x/congress_bill_texts", [bill_param], sub, ["GovInfo"], w=12, h=12, refetch=3600000,
           cols=[_col("what", "Text", "text", pinned="left"), _col("date", "Date", "dateString"), pdf, _col("version", "Official name", "text", hide=True)]),
        _w("x_congress_laws", "Laws of this Congress", "Every bill that became law in the sitting Congress, newest first, by the bill's own name. A click on the law opens its text, a click on the bill opens the bill.",
           "table", "/x/congress_laws", [], sub, ["GovInfo"], w=16, h=18, refetch=3600000,
           cols=[_col("date", "Became law", "dateString", pinned="left"), _col("title", "Title", "text", "Click: open the bill it was.", **BILL), _col("law", "Law", "text", "Click: read the law.", **click("law_id", "law_id")),
                 _col("bill", "Bill", "text", "Click: open the bill it was.", **BILL), _col("pdf", "Open", "text", "The printed law (PDF).", linkLabel="PDF"), hidden("law_id", "Law ID"), hidden("bill_id", "Bill ID")]),
        _w("x_congress_votes", "Recent votes", "Roll calls of both chambers, newest first. A click on the vote shows how each member voted, a click on the bill opens it.",
           "table", "/x/congress_votes",
           [_p("days", "Window", "14", "Votes of the last days.", options=opts(votes.DAY_OPTIONS)), _p("chamber", "Chamber", "all", "One chamber or both.", options=opts(votes.CHAMBER_OPTIONS))],
           sub, ["Voteview"], w=24, h=18, refetch=1800000, strip=strip("days", "chamber"), cols=vote_cols),
        _w("x_congress_vote", "The vote", "One roll call: what it was about, the result and the count by party.", "markdown", "/x/congress_vote", [vote_param], sub, ["Voteview"], w=18, h=14,
           refetch=3600000),
        _w("x_congress_vote_members", "Who voted how", "Each member's vote. Those who voted against the majority of their party come first. A click opens the member.",
           "table", "/x/congress_vote_members", [vote_param, _p("show", "Show", "all", "Everyone, or only those who broke with their party.",
                                                                options=opts({"all": "Everyone", "against": "Against their party"}))],
           sub, ["Voteview"], w=18, h=24, refetch=3600000, strip=strip("show"),
           cols=[_col("name", "Name", "text", "Click: open this member.", pinned="left", **MEMBER), _col("party", "Party", "text"), _col("state", "State", "text"), _col("position", "Vote", "text"),
                 _col("against_party", "Against own party", "text", "Yes when most of the member's party voted the other way."), hidden("bioguide_id", "Member ID")]),
        _w("x_congress_member_committees", "The member's committees", "Committees and subcommittees the member sits on. A click opens the committee.",
           "table", "/x/congress_member_committees", [member_param], sub, ["unitedstates/congress-legislators"], w=20, h=18, refetch=21600000,
           cols=[_col("committee_name", "Committee", "text", "Click: open this committee.", pinned="left", **COMMITTEE), _col("subcommittee", "Subcommittee", "text"), _col("role", "Role", "text"),
                 hidden("committee", "Committee ID")]),
        _w("x_congress_committee_members", "The committee's members", "Who sits on the committee, chair and ranking member first. A click opens the member.",
           "table", "/x/congress_committee_members", [committee_param], sub, ["unitedstates/congress-legislators"], w=16, h=18, refetch=21600000,
           cols=[_col("name", "Name", "text", "Click: open this member.", pinned="left", **MEMBER), _col("role", "Role", "text", "The ranking member leads the minority."), _col("party", "Party", "text"),
                 _col("state", "State", "text"), hidden("bioguide_id", "Member ID")]),
        _w("x_congress_committee_papers", "The committee's bills, reports and hearings", "What the committee works on: bills sent to it, its reports, printed hearings, newest first. A click on a bill opens it.",
           "table", "/x/congress_committee_papers", [committee_param], sub, ["GovInfo"], w=24, h=18, refetch=3600000,
           cols=[_col("date", "Date", "dateString", pinned="left"), _col("type", "Type", "text"), _col("paper", "Number", "text", "Click on a bill: open it.", **BILL), _col("title", "Title", "text"), pdf,
                 hidden("bill_id", "Bill ID")]),
        _w("x_congress_schedule", "What is next", "The next sitting of each chamber, bills the House may vote on this week, and committee meetings, soonest first; times are Washington time. Bills the House has "
           "already acted on this week are left out. For one committee, also its meetings of the last week.",
           "table", "/x/congress_schedule", [_p("kind", "Show", "all", "Everything, the floor only, or committees only.", options=opts(cal.KINDS)), committee_param],
           sub, ["U.S. House", "Congressional Record"], w=16, h=20, refetch=1800000, strip=strip("kind"),
           cols=[_col("when", "When", "text", "Washington time."), _col("bill", "Bill", "text", "Click: open this bill.", **BILL), _col("title", "What", "text"), _col("chamber", "Chamber", "text"),
                 _col("committee_name", "Committee", "text", "Click: open this committee.", **COMMITTEE), _col("place", "Room, or where the bill stands", "text"),
                 _col("url", "Open", "text", "The bill's text, the meeting's page or the Record.", linkLabel="Open"), _col("what", "Kind", "text", hide=True), hidden("date", "Date"), hidden("time", "Time"),
                 hidden("bill_id", "Bill ID"), hidden("committee", "Committee ID")]),
    ]


def cards(_w, _p, _col):
    return congress(_w, _p, _col)
