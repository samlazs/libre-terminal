"""Card definitions of the Congress and Federal Spending dashboards (xwidgets.py adds them to the terminal's own widgets)."""

from __future__ import annotations

from composite.gov import calendar as cal, congress as bills, spending as money, votes


def click(param, field):
    """A cell that sets `param` (a picker at the top, or the cards of the tab) to the row's `field`."""
    return {"renderFn": "cellOnClick", "renderFnParams": {"actionType": "groupBy", "groupBy": {"paramName": param, "valueField": field}}}


def opts(d):
    return [{"label": v, "value": k} for k, v in d.items()]


def strip(*names):
    return [{"param": n, "kind": "param"} for n in names]


def words(param, label, tip):
    return {"param": param, "kind": "text", "label": label, "tip": tip}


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
                 _col("stage", "Status", "text", "In plain words, from the last action. 'Other step' means no rule covers the wording: read the last action."),
                 _col("title", "Title", "text", "Click: open this bill.", **BILL),
                 _col("action_date", "Last action", "dateString"), _col("action", "Official Action", "text"),
                 _col("found_in", "Found in", "text", "Searching: whether the words are in the title or in the printed text."), hidden("bill_id", "Bill ID")]
    vote_cols = [_col("date", "Date", "dateString", pinned="left"), _col("vote", "Vote", "text", "Click: see how each member voted.", **VOTE), _col("bill", "Bill", "text", "Click: open this bill.", **BILL),
                 _col("about", "About", "text"), _col("result", "Result", "text", "As the chamber announced it."), _col("yeas", "Yeas", formatterFn="int", unit="count"),
                 _col("nays", "Nays", formatterFn="int", unit="count"), _col("question", "Question", "text", "What was voted on: the bill itself, or a motion about it."),
                 _col("chamber", "Chamber", "text", hide=True), hidden("bill_id", "Bill ID"), hidden("vote_id", "Vote ID")]
    return [
        _w("x_congress_bills", "Congressional Bills", "Bills of the sitting Congress that took a step beyond being introduced, newest first. Type a topic (stablecoin, farm, tariff) or a "
           "number (H.R. 1) to search the whole Congress. A click opens the bill. Bills are read from GovInfo's status files, which follow the chambers by about a day. No key needed.",
           "table", "/x/congress_bills",
           [_p("q", "Topic or number", "", "Words of the title or text, or a number such as H.R. 1. Blank: what moved lately."),
            _p("days", "Moved in", "7", "Without a topic: bills with a step in the last days.", options=opts(bills.DAY_OPTIONS)),
            _p("kind", "Show", "law", "Resolutions of one chamber, which cannot become law, are left out unless picked.", options=opts(bills.KINDS))],
           sub, ["GovInfo"], w=24, h=20, refetch=1800000, strip=[words("q", "Topic or bill number, then Enter", "Words of the title or text (stablecoin, farm), or a number (H.R. 1). Empty: what moved lately."), *strip("days", "kind")], cols=bill_cols),
        _w("x_congress_bill", "Bill Summary", "One bill on one page: where it stands and what has to happen next, the steps it has taken, who is behind it and what it does.",
           "markdown", "/x/congress_bill", [bill_param], sub, ["GovInfo"], w=20, h=24, refetch=1800000),
        _w("x_congress_bill_actions", "Bill Actions", "Every recorded step of the bill, newest first, in plain and in official words. A click on a vote shows how each member voted.",
           "table", "/x/congress_bill_actions", [bill_param], sub, ["GovInfo"], w=24, h=16, refetch=1800000,
           cols=[_col("date", "Date", "dateString", pinned="left"), _col("step", "Step", "text", "In plain words."), _col("vote", "Vote", "text", "Click: see how each member voted.", **VOTE),
                 _col("action", "Official Action", "text"), _col("chamber", "Chamber", "text", hide=True), hidden("vote_id", "Vote ID")]),
        _w("x_congress_bill_people", "Sponsors & Cosponsors", "The sponsor, then the cosponsors in the order they signed. A click opens the member.",
           "table", "/x/congress_bill_people", [bill_param], sub, ["GovInfo"], w=16, h=16, refetch=3600000,
           cols=[_col("name", "Name", "text", "Click: open this member.", pinned="left", **MEMBER), _col("role", "Role", "text"), _col("party", "Party", "text"), _col("state", "State", "text"),
                 _col("district", "District", formatterFn="int", unit="count", hide=True), _col("since", "Since", "dateString"), hidden("bioguide_id", "Member ID")]),
        _w("x_congress_bill_committees", "Committee Referrals", "Each committee the bill was sent to and what that committee did. A click opens the committee.",
           "table", "/x/congress_bill_committees", [bill_param], sub, ["GovInfo"], w=14, h=12, refetch=3600000,
           cols=[_col("committee_name", "Committee", "text", "Click: open this committee.", pinned="left", **COMMITTEE), _col("did", "Action", "text"), _col("date", "Last", "dateString"),
                 hidden("committee", "Committee ID")]),
        _w("x_congress_bill_votes", "Bill Roll-Call Votes", "Roll calls on the bill, its amendments and the motions about it. A click shows how each member voted. Many bills pass without a roll call.",
           "table", "/x/congress_bill_votes", [bill_param], sub, ["Voteview", "GovInfo"], w=16, h=16, refetch=3600000,
           cols=[dict(c, headerTooltip="What was voted on: the bill, an amendment or a motion. For a vote Voteview has not copied yet, the step as the bill's own file words it.") if c["field"] == "about" else c
                 for c in vote_cols if c["field"] not in ("bill", "bill_id")]),
        _w("x_congress_bill_texts", "Published Texts", "Each text of the bill the Government Publishing Office printed, newest first.",
           "table", "/x/congress_bill_texts", [bill_param], sub, ["GovInfo"], w=12, h=12, refetch=3600000,
           cols=[_col("what", "Text", "text", pinned="left"), _col("date", "Date", "dateString"), pdf, _col("version", "Official name", "text", hide=True)]),
        _w("x_congress_laws", "Enacted Laws", "Every bill that became law in the sitting Congress, newest first, by the bill's own name. A click on the law opens its text, a click on the bill opens the bill.",
           "table", "/x/congress_laws", [], sub, ["GovInfo"], w=16, h=18, refetch=3600000,
           cols=[_col("date", "Became law", "dateString", pinned="left"), _col("title", "Title", "text", "Click: open the bill it was.", **BILL), _col("law", "Law", "text", "Click: read the law.", **click("law_id", "law_id")),
                 _col("bill", "Bill", "text", "Click: open the bill it was.", **BILL), _col("pdf", "Open", "text", "The printed law (PDF).", linkLabel="PDF"), hidden("law_id", "Law ID"), hidden("bill_id", "Bill ID")]),
        _w("x_congress_votes", "Recent votes", "Roll calls of both chambers, newest first. A click on the vote shows how each member voted, a click on the bill opens it.",
           "table", "/x/congress_votes",
           [_p("days", "Window", "14", "Votes of the last days.", options=opts(votes.DAY_OPTIONS)), _p("chamber", "Chamber", "all", "One chamber or both.", options=opts(votes.CHAMBER_OPTIONS))],
           sub, ["Voteview"], w=24, h=18, refetch=1800000, strip=strip("days", "chamber"), cols=vote_cols),
        _w("x_congress_vote", "Vote Summary", "One roll call: what it was about, the result and the count by party.", "markdown", "/x/congress_vote", [vote_param], sub, ["Voteview"], w=18, h=14,
           refetch=3600000),
        _w("x_congress_vote_members", "Member Roll Call", "Each member's vote. Those who voted against the majority of their party come first. A click opens the member.",
           "table", "/x/congress_vote_members", [vote_param, _p("show", "Show", "all", "Everyone, or only those who broke with their party.",
                                                                options=opts({"all": "Everyone", "against": "Against their party"}))],
           sub, ["Voteview"], w=18, h=24, refetch=3600000, strip=strip("show"),
           cols=[_col("name", "Name", "text", "Click: open this member.", pinned="left", **MEMBER), _col("party", "Party", "text"), _col("state", "State", "text"), _col("position", "Vote", "text"),
                 _col("against_party", "Against own party", "text", "Yes when most of the member's party voted the other way."), hidden("bioguide_id", "Member ID")]),
        _w("x_congress_member_committees", "Committee Assignments", "Committees and subcommittees the member sits on. A click opens the committee.",
           "table", "/x/congress_member_committees", [member_param], sub, ["unitedstates/congress-legislators"], w=20, h=18, refetch=21600000,
           cols=[_col("committee_name", "Committee", "text", "Click: open this committee.", pinned="left", **COMMITTEE), _col("subcommittee", "Subcommittee", "text"), _col("role", "Role", "text"),
                 hidden("committee", "Committee ID")]),
        _w("x_congress_committee_members", "Committee Roster", "Who sits on the committee, chair and ranking member first. A click opens the member.",
           "table", "/x/congress_committee_members", [committee_param], sub, ["unitedstates/congress-legislators"], w=16, h=18, refetch=21600000,
           cols=[_col("name", "Name", "text", "Click: open this member.", pinned="left", **MEMBER), _col("role", "Role", "text", "The ranking member leads the minority."), _col("party", "Party", "text"),
                 _col("state", "State", "text"), hidden("bioguide_id", "Member ID")]),
        _w("x_congress_committee_papers", "Committee Bills, Reports & Hearings", "What the committee works on: bills sent to it, its reports, printed hearings, newest first. A click on a bill opens it.",
           "table", "/x/congress_committee_papers", [committee_param], sub, ["GovInfo"], w=24, h=18, refetch=3600000,
           cols=[_col("date", "Date", "dateString", pinned="left"), _col("type", "Type", "text"), _col("paper", "Number", "text", "Click on a bill: open it.", **BILL), _col("title", "Title", "text"), pdf,
                 hidden("bill_id", "Bill ID")]),
        _w("x_congress_schedule", "Congressional Schedule", "The next sitting of each chamber, bills the House may vote on this week, and committee meetings, soonest first; times are Washington time. Bills the House has "
           "already acted on this week are left out. For one committee, also its meetings of the last week.",
           "table", "/x/congress_schedule", [_p("kind", "Show", "all", "Everything, the floor only, or committees only.", options=opts(cal.KINDS)), committee_param],
           sub, ["U.S. House", "Congressional Record"], w=16, h=20, refetch=1800000, strip=strip("kind"),
           cols=[_col("when", "When", "text", "Washington time."), _col("bill", "Bill", "text", "Click: open this bill.", **BILL), _col("title", "Item", "text"), _col("chamber", "Chamber", "text"),
                 _col("committee_name", "Committee", "text", "Click: open this committee.", **COMMITTEE), _col("place", "Location / Status", "text"),
                 _col("url", "Open", "text", "The bill's text, the meeting's page or the Record.", linkLabel="Open"), _col("what", "Kind", "text", hide=True), hidden("date", "Date"), hidden("time", "Time"),
                 hidden("bill_id", "Bill ID"), hidden("committee", "Committee ID")]),
    ]


AGENCY, INDUSTRY, RECIPIENT, AWARD = click("agency", "agency"), click("industry", "industry"), click("recipient_id", "recipient_id"), click("award_id", "award_id")
TICKER = click("__open", "ticker")                       # a ticker opens the Company dashboard


def spending(_w, _p, _col):
    sub, usa, both = "Government", ["USAspending"], ["USAspending", "SEC EDGAR"]
    agency_param = _p("agency", "Agency", "", "Picked at the top or by a click on an agency. Blank: all agencies.", show=False)
    industry_param = _p("industry", "Industry", "", "Picked at the top or by a click on an industry. Blank: all industries.", show=False)
    recipient_param = _p("recipient_id", "Recipient", "", "Picked at the top or by a click on a name.", show=False)
    award_param = _p("award_id", "Award", "", "Picked at the top or by a click on an award.", show=False)
    year_param = _p("year", "Year", "latest", "A federal fiscal year runs from October to September and is named after its end.", options=opts(money.year_choices()))
    kind_param = _p("kind", "Kind", "contracts", "Contracts buy goods and services. Grants pay states, universities and others.", options=opts(money.KIND_OPTIONS))
    hidden = lambda f, n: _col(f, n, "text", hide=True)  # noqa: E731
    usd = lambda f, n, tip, **kw: _col(f, n, tip=tip, unit="USD", prefix="$", **kw)  # noqa: E731
    pct = dict(formatterFn="normalizedPercent")
    who = _col("recipient", "Recipient", "text", "Click: open this recipient.", pinned="left", **RECIPIENT)
    ticker = _col("ticker", "Listed company", "text", "The listed company that owns the recipient, only when that is certain. Click: open it in the Company dashboard. Point at a blank to read why.",
                  tipField="match", **TICKER)
    how = _col("match", "Match Basis", "text", money.L.RULE, hide=True)
    year_cols = [usd("amount", "Obligated", "Money committed in the fiscal year picked."), usd("previous", "Year before", "Obligated in the same months a year earlier. Blank: not among the largest then."),
                 _col("change", "YoY change", tip="Percentage change in obligations versus the same fiscal period a year earlier (blank when not in the prior-year top list).", signed=True, **pct)]
    share = _col("share", "Share", tip="Of everything obligated under the same filters.", **pct)
    award_cols = [_col("award", "Award", "text", "Click: open this award.", **AWARD), hidden("award_id", "Award ID"), hidden("recipient_id", "Recipient ID")]
    return [
        _w("x_spending_new", "Recent Federal Contracts & Grants", "The largest contracts signed in the last days, with the listed company behind each when that is certain. Show: also money added to contracts already running, "
           "and new grants. Click the amount's row by its award, its recipient or its agency. The Defense Department publishes about 90 days late.",
           "table", "/x/spending_new",
           [_p("kind", "Show", "new", "New contracts, money added to running contracts, or new grants.", options=opts(money.NEW_KINDS)),
            _p("days", "Window", "30", "Signed in the last days. 120 days reaches the Defense Department's contracts.", options=opts(money.DAY_OPTIONS)), agency_param, industry_param],
           sub, both, w=26, h=24, refetch=3600000, strip=strip("kind", "days"),
           cols=[who, usd("obligated", "Obligated", "Money committed so far."), usd("added", "Added", "Money committed by this change."), ticker,
                 _col("about", "Description", "text", "In the agency's words. Click: open this award.", **AWARD), _col("agency", "Agency", "text", "Click: only this agency.", **AGENCY),
                 _col("date", "Signed", "dateString"), usd("ceiling", "Ceiling", "What the contract could reach if every option is used. Not money committed."),
                 _col("industry_name", "Industry", "text", "Click: only this industry.", **INDUSTRY), _col("office", "Office", "text", hide=True), *award_cols, hidden("industry", "Industry code"), how]),
        _w("x_spending_listed", "Top Listed Contractors", "The listed companies among the largest contract recipients: each company is the sum of its units on that list. "
           "Shown only when the match is certain; the last column says how it was made.",
           "table", "/x/spending_listed", [year_param, agency_param, industry_param], sub, both, w=14, h=24, refetch=3600000, strip=strip("year"),
           cols=[_col("ticker", "Ticker", "text", "Click: open it in the Company dashboard.", pinned="left", **TICKER), _col("company", "Company", "text", "Click: open its largest unit.", **RECIPIENT),
                 *year_cols, _col("units", "Units", formatterFn="int", unit="count", tip="How many of its units are among the largest recipients."), _col("match", "Match Basis", "text", money.L.RULE), hidden("recipient_id", "Recipient ID")]),
        _w("x_spending_agencies", "Spending by Agency", "What each agency committed in the fiscal year, beside the year before. A click shows only that agency in the other cards.",
           "table", "/x/spending_by", [_p("by", "By", "agency", show=False), year_param, kind_param, industry_param], sub, usa, w=20, h=20, refetch=3600000, strip=strip("year", "kind"),
           cols=[_col("agency_name", "Agency", "text", "Click: only this agency.", pinned="left", **AGENCY), *year_cols, share, hidden("agency", "Agency")]),
        _w("x_spending_industries", "Spending by Industry", "What contracts of the fiscal year were for, by industry (NAICS), beside the year before. A click shows only that industry in the other cards.",
           "table", "/x/spending_by", [_p("by", "By", "industry", show=False), year_param, agency_param], sub, usa, w=20, h=20, refetch=3600000, strip=strip("year"),
           cols=[_col("industry_name", "Industry", "text", "Click: only this industry.", pinned="left", **INDUSTRY), *year_cols, share, _col("industry", "NAICS code", "text", hide=True)]),
        _w("x_spending_recipients", "Top Recipients & Search", "The largest recipients of the fiscal year. Type a name to find any recipient of a federal contract or grant.",
           "table", "/x/spending_recipients",
           [_p("q", "Name", "", "A word of the recipient's name. Blank: the largest."), year_param, kind_param, agency_param, industry_param], sub, both, w=24, h=22, refetch=3600000,
           strip=[words("q", "Name of a recipient, then Enter", "A word of the name finds any recipient of a contract or grant. Empty: the largest."), *strip("year", "kind")],
           cols=[who, _col("unit", "Unit", "text", "Signing unit location and UEI when a company appears more than once under the same name.", showIfAny=True),
                 *year_cols, ticker, share, usd("recent", "Last 12 months", "Obligated in the last 12 months."), _col("level", "Covers", "text", "One unit that signs contracts, or an owner with the units whose records name it."),
                 _col("uei", "UEI", "text", "SAM.gov Unique Entity Identifier for this signing unit.", hide=True), hidden("recipient_id", "Recipient ID"), how]),
        _w("x_spending_recipient", "Recipient Profile", "One recipient: what was committed to it, by which agencies and for what.", "markdown", "/x/spending_recipient", [recipient_param], sub, usa, w=14, h=24,
           refetch=3600000),
        _w("x_spending_recipient_company", "Listed Parent Company", "The company with a ticker that owns this recipient, only when that is certain, and how it was matched.",
           "table", "/x/spending_recipient_company", [recipient_param], sub, both, w=26, h=6, refetch=3600000,
           cols=[_col("ticker", "Ticker", "text", "Click: open it in the Company dashboard.", pinned="left", **TICKER), _col("company", "Company", "text", "Click: open it in the Company dashboard.", **TICKER),
                 _col("parent", "Reported Parent", "text", "Click: open the owner.", **RECIPIENT), _col("match", "Match Basis", "text", money.L.RULE),
                 hidden("recipient_id", "Recipient ID")]),
        _w("x_spending_recipient_history", "Annual Obligations History", "What was obligated to the recipient in each fiscal year since 2012.", "chart", "/x/spending_recipient_history", [recipient_param],
           sub, usa, w=26, h=18, refetch=3600000),
        _w("x_spending_recipient_awards", "Recipient Awards", "The recipient's largest contracts or grants with a change in the last fiscal year or since. A click opens the award.",
           "table", "/x/spending_recipient_awards", [recipient_param, kind_param], sub, usa, w=24, h=24, refetch=3600000, strip=strip("kind"),
           cols=[_col("about", "Description", "text", "In the agency's words. Click: open this award.", pinned="left", **AWARD), usd("obligated", "Obligated", "Money committed over the award's whole life."),
                 usd("paid", "Outlays", "Paid out, only as far as agencies reported it (since 2020, most later): not the whole life of an older award. Blank: nothing reported."), _col("agency", "Agency", "text"), _col("start", "Start", "dateString"), _col("end", "End", "dateString"),
                 _col("changed", "Last modified", "dateString", "Date of the most recent contract or grant modification recorded by USAspending."), _col("recipient", "Unit", "text", "Click: open this unit.", **RECIPIENT), _col("office", "Office", "text", hide=True), *award_cols]),
        _w("x_spending_award", "Award Summary", "One award: what it is for, what is committed, paid and possible, and how it was given.", "markdown", "/x/spending_award", [award_param], sub, usa, w=16, h=24,
           refetch=3600000),
        _w("x_spending_award_actions", "Award Modifications", "Each change, newest first, and what it added to or took from the money committed.",
           "table", "/x/spending_award_actions", [award_param], sub, usa, w=40, h=16, refetch=3600000,
           cols=[_col("date", "Date", "dateString", pinned="left"), usd("added", "Added", "Money committed by this change; negative when it was taken back.", renderFn="greenRed"),
                 _col("change", "Action type", "text", "Modification action type recorded by the awarding agency (e.g. First signed, Funding only action, Exercise an option)."),
                 _col("about", "Description", "text"), _col("number", "Number", "text", hide=True)]),
    ]


def cards(_w, _p, _col):
    return congress(_w, _p, _col) + spending(_w, _p, _col)
