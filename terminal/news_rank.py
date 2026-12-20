"""Headline event and stage heuristics, identity suppression and bounded story clusters."""

import datetime as dt
import re
from dataclasses import dataclass, field
from urllib.parse import urlsplit

STAGE_WEIGHT = {"preview": 0.25, "commentary": 0.1, "reported": 1.0, "update": 1.0}
PREVIEW = re.compile(r"\b(previews?|what to expect|analysts? expect[s]?|ahead of|before .{0,30}earnings|expected to|set to|due to report|"
                     r"to (report|release|announce|post)|will (report|release|announce|post)|estimates? ahead|week ahead)\b", re.I)
COMMENT = re.compile(r"\b(opinion|commentary|analysis|explained|explainer|what .{0,30} means?|takeaways?|why|how to)\b", re.I)
UPDATE = re.compile(r"\b(update(?:d|s)?\s*\d*|correction|corrected|revises?|revised|amends?|amended)\b", re.I)
PREFIX = re.compile(r"^(?:(?:update[d]?|corrected|correction|breaking|exclusive|refile|repeat)\s*\d*\s*[-–—:|]*\s*)+", re.I)
FILING = re.compile(r"\b(?:fil(?:es?|ed|ing) (?:with )?(?:the )?SEC|SEC filings?|(?:form )?(?:8-K|6-K|10-[KQ]|13[DFG]))\b", re.I)
GUIDANCE = re.compile(r"\b(guidance|outlook|forecast[s]?|profit warning|prognose|gewinnwarnung)\b", re.I)
EVENTS = (("legal", "Legal"), ("deal", "M&A"), ("rating", "Rating"), ("policy", "Policy"), ("policy-trade", "Policy"),
          ("data", "Macro"), ("supply", "Supply"), ("disruption", "Supply"), ("results", "Earnings"))


def classify(title, kinds, feed, opinion):
    """Classify independently of subject relevance and the card's source/driver label."""
    if feed == "sec_8k" or FILING.search(title):
        event = "Filing"
    elif GUIDANCE.search(title) and not {"rating", "policy", "data"}.intersection(kinds):
        event = "Guidance"
    else:
        event = next((name for kind, name in EVENTS if kind in kinds), "")
    if opinion or COMMENT.search(title):
        stage = "commentary"
    elif PREVIEW.search(title):
        stage = "preview"
    elif UPDATE.search(title):
        stage = "update"
    else:
        stage = "reported"
    return event, stage


SPAN = dt.timedelta(hours=6)
ACCESSION = re.compile(r"(?<!\d)(\d{10})-?(\d{2})-?(\d{6})(?!\d)")
STOP = set("a an the of to in on for and or at by with from as is are was be it its this that after over amid into new says say said vs".split())
PERIOD = re.compile(r"\b(q[1-4]|[1-4]q|(?:first|second|third|fourth)[ -]quarter|fy\s*\d{2,4}|20\d\d|"
                    r"jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|"
                    r"sep(?:tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\b")


def accession(item):
    for key in ("accession_number", "accession", "accession_id"):
        match = ACCESSION.fullmatch(str(item.get(key) or "").strip())
        if match:
            return "".join(match.groups())
    try:
        parsed = urlsplit(item.get("url") or "")
    except ValueError:
        return ""
    host = parsed.hostname or ""
    if host == "sec.gov" or host.endswith(".sec.gov") or item.get("feed") == "sec_8k":
        match = ACCESSION.search(parsed.path)
        if match:
            return "".join(match.groups())
    return ""


@dataclass
class Candidate:
    item: dict
    hit: int
    label: str
    opinion: bool
    event: str
    stage: str
    materiality: float
    tokens: frozenset
    subject: str
    periods: frozenset
    accession: str

    @property
    def tier(self):
        return self.item.get("tier", 3)

    @property
    def date(self):
        return self.item["date"]

    @property
    def priority(self):
        return -self.hit, self.tier, self.date, self.item["publisher"], self.item["title"], self.item.get("url") or "", self.item.get("feed") or ""


def candidate(item, hit, label, opinion, mat, kinds, equity):
    title = item["title"]
    event, stage = classify(title, kinds, item.get("feed"), opinion)
    normalized = PREFIX.sub("", title).casefold()
    words = [w for w in re.findall(r"\w+", normalized) if w not in STOP]
    # A company card already verifies the issuer. Broad cards need a matching headline subject.
    subject = "" if equity else next(iter(words), "")
    weight = (mat + item.get("boost", 0)) * STAGE_WEIGHT[stage]
    return Candidate(item, hit, label, opinion, event, stage, weight, frozenset(words), subject,
                     frozenset(PERIOD.findall(normalized)), accession(item))


@dataclass
class Cluster:
    anchor: Candidate
    lead: Candidate = field(init=False)
    updated_at: dt.datetime = field(init=False)
    periods: frozenset = field(default_factory=frozenset)
    accession: str = ""
    publishers: dict = field(default_factory=dict)
    versions: set = field(default_factory=set)

    def __post_init__(self):
        self.lead = self.anchor
        self.updated_at = self.anchor.date
        self.add(self.anchor)

    def similarity(self, story):
        a = self.anchor
        if story.date - a.date > SPAN or story.event != a.event or story.subject != a.subject:
            return 0
        if story.accession and self.accession and story.accession != self.accession:
            return 0
        if story.label and a.label and story.label != a.label:
            return 0
        if story.periods and self.periods and story.periods != self.periods:
            return 0
        if STAGE_WEIGHT[story.stage] != STAGE_WEIGHT[a.stage]:
            return 0
        if story.tokens == a.tokens:
            return 1
        common = len(story.tokens & a.tokens)
        return common / min(len(story.tokens), len(a.tokens)) if common >= 3 else 0

    def add(self, story):
        self.periods = self.periods or story.periods
        self.accession = self.accession or story.accession
        pub = story.item["publisher"]
        self.publishers.setdefault(pub.casefold(), pub)
        # Later publication alone is not evidence of a new development.
        if story.stage == "update" and story.tokens not in self.versions:
            self.updated_at = story.date
            if story.hit >= self.lead.hit:
                self.lead = story
        elif story.priority < self.lead.priority:
            if story.hit > self.lead.hit or self.updated_at == self.anchor.date or story.tokens == self.lead.tokens:
                self.lead = story
        self.versions.add(story.tokens)


def clusters(candidates):
    """Chronological anchors keep the six-hour bound independent of arrival order and lead changes."""
    groups = []
    index = {}
    urls, filings = set(), set()
    for story in sorted(candidates, key=lambda s: (s.date, s.priority)):
        url = (story.item.get("url") or "").strip()
        duplicate = (url and url in urls) or (story.accession and story.accession in filings)
        if url:
            urls.add(url)
        if story.accession:
            filings.add(story.accession)
        if duplicate:
            continue
        matches = {i for token in story.tokens for i in index.get(token, ())}
        similarity, idx = max(((groups[i].similarity(story), i) for i in matches), default=(0, -1))
        if similarity >= 0.6:
            groups[idx].add(story)
        else:
            for token in story.tokens:
                index.setdefault(token, []).append(len(groups))
            groups.append(Cluster(story))
    return groups
