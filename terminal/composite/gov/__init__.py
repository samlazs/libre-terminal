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
    **{v: ("composite.gov.spending", v) for v in ("spending_new", "spending_by", "spending_recipients", "spending_listed", "spending_recipient", "spending_recipient_company",
                                                  "spending_recipient_history", "spending_recipient_awards", "spending_award", "spending_award_actions", "spending_agency_choices",
                                                  "spending_industry_choices", "spending_recipient_choices", "spending_award_choices", "spending_start")},
}

# units of the number columns (core/contract.py COLUMNS)
_VOTES = {"yeas": ("count", "members voting yea"), "nays": ("count", "members voting nay")}
_YEAR = {"amount": ("usd", "obligated in the fiscal year picked"), "previous": ("usd", "obligated in the same months a year earlier"), "change": ("fraction", "against a year earlier"),
         "share": ("fraction", "of everything obligated under the same filters")}
COLUMNS = {
    "spending_new": {"obligated": ("usd", "committed so far"), "added": ("usd", "committed by this change"), "ceiling": ("usd", "what the contract reaches if every option is used")},
    "spending_by": _YEAR,
    "spending_recipients": {**_YEAR, "recent": ("usd", "obligated in the last 12 months")},
    "spending_listed": {**{k: v for k, v in _YEAR.items() if k != "share"}, "units": ("count", "units among the largest recipients")},
    "spending_recipient_awards": {"obligated": ("usd", "committed over the award's life"), "paid": ("usd", "paid out, as agencies reported since 2020")},
    "spending_award_actions": {"added": ("usd", "committed, or taken back when negative")},
    "congress_votes": _VOTES,
    "congress_bill_votes": _VOTES,
    "congress_bill_people": {"district": ("count", "number of the House district; blank for senators and at-large seats")},
}
