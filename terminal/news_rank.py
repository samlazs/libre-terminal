"""Headline event and stage heuristics, identity suppression and bounded story clusters."""

import datetime as dt
import re
from dataclasses import dataclass, field
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import news_companies
import news_entities
import news_story

STAGE_WEIGHT = {"preview": 0.25, "commentary": 0.1, "reported": 1.0, "update": 1.0}
PREVIEW = re.compile(r"\b(previews?|what to expect|analysts? expect[s]?|ahead of|before .{0,30}earnings|expected to|set to|due to report|"
                     r"to (report|release|announce|post)|will (report|release|announce|post)|estimates? ahead|week ahead)\b", re.I)
COMMENT = re.compile(r"\b(opinion|commentary|analysis|explained|explainer|what .{0,30} means?|takeaways?|why|how to)\b", re.I)
UPDATE = re.compile(r"^\s*(?:UPDATE\s+\d+\b|CORRECTED\b|REFILE\b|RPT-)", re.I)
PREFIX = re.compile(r"^(?:(?:update[d]?|corrected|correction|breaking|exclusive|refile|repeat|rpt)\b\s*\d*\s*[-–—:|]*\s*)+", re.I)
BANKS = {"federal reserve": "fed", "european central bank": "ecb", "bank of england": "boe",
         "bank of japan": "boj", "bank of canada": "boc"}
BANK_NAME = re.compile(r"\b(?:" + "|".join(BANKS) + r")\b")
TRACKING = {"fbclid", "gclid", "ref", "oc", "guccounter", "cmpid", "mod", "sref"}
FILING = re.compile(r"\b(?:fil(?:es?|ed|ing) (?:with )?(?:the )?SEC|SEC filings?|(?:form )?(?:8-K|6-K|10-[KQ]|13[DFG]))\b", re.I)
GUIDANCE = re.compile(r"\b(guidance|outlook|forecast[s]?|profit warning|prognose|gewinnwarnung)\b", re.I)
EVENTS = (("legal", "Legal"), ("deal", "M&A"), ("rating", "Rating"), ("policy", "Policy"), ("policy-trade", "Policy"),
          ("data", "Macro"), ("supply", "Supply"), ("disruption", "Supply"), ("results", "Earnings"))
# The badge on the card says less than the clustering uses: a word such as "forecast", "sales" or "settle" is not yet an event.
EARNINGS = re.compile(r"\b(results|earnings|EPS|profits?|revenues?|Quartal(?:szahlen|sergebnis\w*|sgewinn\w*|sbericht\w*|sumsatz\w*)|Gewinn\w*|Umsatz\w*|Ergebnis\w*)\b", re.I)
NON_EARNINGS_RESULTS = re.compile(
    r"\b(?:poll|election|vote|voting|referendum|survey|census|auction|tender|stress[- ]?test|trial|study|research|statistical|statistics|"
    r"investment|revised|preliminary|provisional)\b.{0,45}\bresults?\b"
    r"|\bresults? of (?:the )?(?:BIS|ECB|Fed|BoJ|BoE|IMF|OECD|SNB|ONS|Destatis|survey|poll|election|auction|tender|stress[- ]?test|census|"
    r"banking|international|monthly|quarterly|annual)\b",
    re.I,
)
CREDIT_RATING = re.compile(r"\b(downgrad\w+|credit rating|Moody's|Fitch|S&P Global Ratings|outlook to (?:negative|positive))\b", re.I)
SUPPLY = re.compile(r"\b(OPEC\+?|suppl(?:y|ies)|output|production|inventor(?:y|ies)|stockpiles?|crude|blockade)\b", re.I)
DISRUPTION = re.compile(r"\b(outages?|strikes?|explosion|fire at|attack(?:s|ed)?|disruptions?|recalls?|hack(?:ed)?|breach(?:es)?|default(?:s|ed)?|bankruptcy|insolvency|"
                        r"leaks?|spills?|Insolvenz|Streik)\b|\b(?:halt|shut)(?:s|ed)?\b.{0,40}\b(plants?|mines?|refinery|factory|factories|pipelines?|trading|operations|"
                        r"shipments|sales|services?|flights|ports?)\b", re.I)
# "settles" is a price only when the level or the direction follows it (settles 2% lower, settles sharply higher, settles near $70)
SETTLE = re.compile(r"\bsettles?d?\b(?! (?:at|above|below|near|around)\b)(?!(?: [^ ]+){0,2} (?:[\d.,]+ ?(?:%|percent\b)|(?:lower|higher|down|mixed|flat|changed|unchanged)\b|"
                    r"up\b(?! to\b)))|\bsettlement\b|"
                    r"\b(lawsuits?|sues?|sued|probe|investigation|charge[sd]|fine[sd]?|antitrust|Klage|Ermittlung)\b", re.I)
RATED_BUY = re.compile(r"\b(upgrad\w+|downgrad\w+|initiat\w+|reiterat\w+|rating|rated)\b.{0,50}\bto (?:strong )?buy(?:$| from\b| at\b| on\b|[,;:.])|"
                       r"\brais(?:es|ed)\b(?! (?:funds|money|cash|capital|[$€£\d])).{0,50}\bto (?:strong )?buy(?:$| from\b| at\b)", re.I)
SHOPPING = re.compile(r"\b(reasons?|stocks?|shares|ETFs?|time|names)(?: (?!offer|bid|deal|swap|plan)\w+)? to buy\b|\bto buy\b.{0,30}\b(now|today|dip)\b", re.I)


def _is_official_feed(feed):
    return bool(feed) and feed not in ("sec_8k", "tmx") and news_story.kind_of({"feed": feed}) == "official"


def shown_event(event, title, company, official=False):
    """The event as printed: only when the headline says so. company: the story was matched to a company."""
    if official and event in ("Earnings", "Guidance"):
        return ""
    if event == "M&A" and RATED_BUY.search(title):
        return "Rating"
    if (event == "Guidance" and not company
            or event == "Earnings" and (not EARNINGS.search(title) or NON_EARNINGS_RESULTS.search(title))
            or event == "Rating" and not company and not CREDIT_RATING.search(title)
            or event == "Legal" and not SETTLE.search(title) or event == "M&A" and SHOPPING.search(title)):
        return ""
    if event == "Supply" and not SUPPLY.search(title):
        return "Disruption" if DISRUPTION.search(title) else ""
    return event


def classify(title, kinds, feed, opinion):
    """Classify independently of subject relevance and the card's source/driver label."""
    official = _is_official_feed(feed)
    if feed == "sec_8k" or FILING.search(title):
        event = "Filing"
    elif not official and GUIDANCE.search(title) and not {"rating", "policy", "data"}.intersection(kinds):
        event = "Guidance"
    else:
        event = next((name for kind, name in EVENTS if kind in kinds and not (official and name == "Earnings")), "")
        if event == "Earnings" and NON_EARNINGS_RESULTS.search(title):
            event = "Macro" if "data" in kinds else ""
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
STOP = set("a an the of to in on for and or at by with from as is are was be it its this that after over amid into new says say said vs "
           "will ll he she his her they their now how more most report reports reported reportedly source sources corp inc corporation co ltd plc".split())
STEMS = {
    "chips": "chip", "controls": "control", "exports": "export", "rates": "rate", "hikes": "hike", "talks": "talk",
    "shares": "share", "stocks": "stock", "charges": "charge", "orders": "order", "deals": "deal", "returns": "return",
    "surges": "surge", "surged": "surge", "jumps": "jump", "jumped": "jump", "raises": "raise", "raised": "raise",
    "rises": "rise", "rose": "rise", "falls": "fall", "fell": "fall", "drops": "drop", "dropped": "drop",
    "gains": "gain", "gained": "gain", "slides": "slide", "slid": "slide", "cuts": "cut", "plans": "plan",
    "planned": "plan", "faces": "face", "faced": "face", "backs": "back", "backed": "back", "nears": "near",
    "neared": "near", "beats": "beat", "misses": "miss", "eyes": "eye", "sees": "see", "weighs": "weigh",
    "weighed": "weigh", "detracts": "detract", "detracted": "detract", "billion": "bn", "million": "mn",
}
_SCALE_NUM = re.compile(r"\b(\d+(?:\.\d+)?)\s*(?:b|bn|billion)\b")
_SCALE_MN = re.compile(r"\b(\d+(?:\.\d+)?)\s*(?:m|mn|million)\b")
PERIOD = re.compile(r"\b(q[1-4]|[1-4]q|(?:first|second|third|fourth)[ -]quarter|fy\s*\d{2,4}|20\d\d|"
                    r"jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|"
                    r"sep(?:tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\b")


def canonical_url(item):
    raw = (item.get("url") or "").strip()
    try:
        parts = urlsplit(raw)
    except ValueError:
        return raw
    query = sorted((k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
                   if k.lower() not in TRACKING and not k.lower().startswith(("utm_", "guce_referrer")))
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path.rstrip("/"), urlencode(query), ""))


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
    about: frozenset = frozenset()       # a private list's companies in the story: one link never joins two companies' stories
    companies: frozenset = frozenset()   # companies named in a broad headline: disjoint issuers never cluster

    @property
    def tier(self):
        return self.item.get("tier", 3)

    @property
    def date(self):
        return self.item["date"]

    @property
    def quality(self):
        return -self.hit, self.tier

    @property
    def priority(self):
        return self.quality, self.date, self.item["publisher"], self.item["title"], self.item.get("url") or "", self.item.get("feed") or ""


def _norm_words(title):
    s = news_entities.fold(PREFIX.sub("", title)).casefold()
    s = re.sub(r"\bu\.s\.a?\b", "us", s)
    s = re.sub(r"\ba\.i\.\b", "ai", s)
    s = re.sub(r"['’]s\b", "", s)
    s = BANK_NAME.sub(lambda m: BANKS[m.group()], s)
    s = _SCALE_NUM.sub(r"\1bn", s)
    s = _SCALE_MN.sub(r"\1mn", s)
    return s, [STEMS.get(w, w) for w in re.findall(r"\w+", s) if w not in STOP]


def candidate(item, hit, label, opinion, mat, kinds, equity):
    title = item["title"]
    event, stage = classify(title, kinds, item.get("feed"), opinion)
    normalized, words = _norm_words(title)
    # A company card already verifies the issuer. Broad cards need a matching headline subject.
    subject = "" if equity else next(iter(words), "")
    companies = frozenset() if equity else frozenset(news_companies.named(title))
    weight = (mat + item.get("boost", 0)) * STAGE_WEIGHT[stage]
    return Candidate(item, hit, label, opinion, event, stage, weight, frozenset(words), subject,
                     frozenset(PERIOD.findall(normalized)), accession(item), companies=companies)


def _title_overlap(a, b):
    if a.tokens == b.tokens:
        return 1.0
    common = len(a.tokens & b.tokens)
    if common < 3:
        return 0.0
    ratio = common / min(len(a.tokens), len(b.tokens))
    # Four or more shared normalized content words in the same window reliably mark near-identical wire pickups.
    return max(ratio, 0.6) if common >= 4 and ratio >= 0.55 else ratio


def _other_company(a, b):
    # The same companies exactly: a story about both of two must not join each one's own on a live blog's link.
    return a.about != b.about


def _same_link_story(a, b, *, title_only=False):
    if _other_company(a, b):
        return False
    # A release index can serve similar headlines for different quarters.
    if not title_only and abs(a.date - b.date) <= SPAN:
        return True
    return not (a.periods and b.periods and a.periods != b.periods) and _title_overlap(a, b) >= 0.6


def _link_matches(story, entries, anchor):
    # Prefer a late copy of an older headline over a recent, unrelated use of this URL.
    recent = []
    for entry in reversed(entries):
        other = anchor(entry)
        if _same_link_story(other, story, title_only=True):
            yield entry
        elif abs(other.date - story.date) <= SPAN and not _other_company(other, story):
            recent.append(entry)
    yield from recent


@dataclass
class Cluster:
    anchor: Candidate
    lead: Candidate = field(init=False)
    updated_at: dt.datetime = field(init=False)
    periods: frozenset = field(default_factory=frozenset)
    accession: str = ""
    representatives: dict = field(default_factory=dict)
    versions: set = field(default_factory=set)

    def __post_init__(self):
        self.lead = self.anchor
        self.versions.add(self.anchor.tokens)
        self.updated_at = self.anchor.date

    @property
    def publishers(self):
        return {s.item["publisher"].casefold(): s.item["publisher"] for s in self.representatives.values()}

    def similarity(self, story):
        a = self.anchor
        if story.date - a.date > SPAN:
            return 0
        if story.event and a.event and story.event != a.event:
            return 0
        if a.companies and story.companies and not (a.companies & story.companies):
            return 0
        if a.subject and story.subject and a.subject != story.subject and a.subject not in story.tokens and story.subject not in a.tokens:
            return 0
        if story.accession and self.accession and story.accession != self.accession:
            return 0
        if story.label and a.label and story.label != a.label:
            return 0
        if story.periods and self.periods and story.periods != self.periods:
            return 0
        if STAGE_WEIGHT[story.stage] != STAGE_WEIGHT[a.stage]:
            return 0
        return _title_overlap(a, story)

    def add(self, story, identity):
        self.periods = self.periods or story.periods
        self.accession = self.accession or story.accession
        previous = self.representatives.get(identity)
        # A new headline on the same link can turn a preview into a result.
        transition = previous is not None and previous.stage == "preview" and story.stage == "reported"
        changed = transition or (story.stage == "update" and story.tokens not in self.versions)
        if previous is None or story.priority < previous.priority or (changed and story.quality == previous.quality):
            self.representatives[identity] = story
        # A syndicated copy of an older version must not displace an update.
        stale = (self.updated_at > self.anchor.date and story.tokens != self.lead.tokens
                 and previous is not self.lead and story.hit <= self.lead.hit and not changed)
        if not stale and (story.quality < self.lead.quality or (changed and story.quality == self.lead.quality)):
            self.lead = story
            if changed:
                self.updated_at = story.date
            self.versions.add(story.tokens)


def clusters(candidates):
    """Chronological anchors keep the six-hour bound independent of arrival order and lead changes."""
    groups = []
    index = {}
    filing_groups = {}
    url_groups = {}
    ordered = [(s, canonical_url(s.item)) for s in sorted(candidates, key=lambda s: (s.date, s.priority))]
    # A feed may supply the accession only on a later copy of an existing link.
    filings = {}
    for s, url in ordered:
        if url and s.accession:
            filings.setdefault(url, []).append(s)
    for n, (story, url) in enumerate(ordered):
        filing = story.accession
        if not filing and url in filings:
            for linked in _link_matches(story, filings[url], lambda s: s):
                existing = filing_groups.get(linked.accession)
                if existing is None or _same_link_story(existing.anchor, story):
                    filing = linked.accession
                    break
        identity = ("filing", filing) if filing else ("url", url) if url else ("item", n)
        if filing:
            group = filing_groups.get(filing)
        else:
            group = next(_link_matches(story, url_groups.get(url, ()), lambda g: g.anchor), None)
        if group is None:
            matches = {i for token in story.tokens for i in index.get(token, ())}
            similarity, idx = max(((groups[i].similarity(story), i) for i in matches), default=(0, -1))
            if similarity >= 0.6:
                group = groups[idx]
            else:
                for token in story.tokens:
                    index.setdefault(token, []).append(len(groups))
                group = Cluster(story)
                groups.append(group)
            if filing:
                filing_groups[filing] = group
            elif url:
                url_groups.setdefault(url, []).append(group)
        group.add(story, identity)
    return groups
