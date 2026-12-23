"""U.S. Congress and federal spending views. Official sources, no key; standard library only.

congress.py   bills in plain words: what moved, one bill (status, steps, actions, sponsors, committees, votes, texts)
votes.py      roll calls of both chambers and who voted how; a member's committees; a committee's members and papers
calendar.py   what is scheduled next: sittings, bills on the House floor, committee meetings
spending.py   federal awards: what is new, by agency and industry, recipients and the listed companies behind them
listed.py     the certain match of an award recipient to a company with a ticker
"""

VIEWS = {
    **{v: ("composite.gov.congress", v) for v in ("congress_bills", "congress_bill", "congress_bill_actions", "congress_bill_people", "congress_bill_committees",
                                                  "congress_bill_texts", "congress_bill_choices", "congress_start", "congress_laws")},
    **{v: ("composite.gov.votes", v) for v in ("congress_votes", "congress_vote", "congress_vote_members", "congress_bill_votes", "congress_vote_choices",
                                               "congress_member_committees", "congress_member_choices", "congress_committee_members", "congress_committee_papers",
                                               "congress_committee_choices")},
    "congress_schedule": ("composite.gov.calendar", "congress_schedule"),
}

# units of the number columns (core/contract.py COLUMNS)
_VOTES = {"yeas": ("count", "members voting yea"), "nays": ("count", "members voting nay")}
COLUMNS = {
    "congress_votes": _VOTES,
    "congress_bill_votes": _VOTES,
    "congress_bill_people": {"district": ("count", "number of the House district; blank for senators and at-large seats")},
}
