"""Bounded peer discovery and ranking. All evidence is supplied by the caller."""

import datetime as dt
import math
import re
from collections import Counter
from itertools import zip_longest
from urllib.parse import urlsplit

from ..core.num import num

WEIGHTS = dict(business=35, affinity=20, classification=15, residual=15, size=10, filing=5)
STOP = set("""
    a an the of for in at to on and or by as its it is was are with through from also other including
    that which these this their into such well among various formerly known under operates engaged engages
    company companies corporation corp inc limited ltd plc group holdings subsidiaries incorporated founded
    established based headquartered located united states worldwide internationally global markets countries
    provides provide providing offers offer offering products services solutions customers clients business
    businesses segments primarily together develops sells designs delivers across
""".split())
NON_OPERATING = re.compile(
    r"\b(?:business development compan(?:y|ies)|bdcs?|closed[- ]end(?:ed)? (?:management )?(?:investment )?(?:fund|company)|"
    r"exchange[- ]traded fund|etfs?|spacs?|special purpose acquisition compan(?:y|ies)|blank[- ]check compan(?:y|ies)|"
    r"shell companies|mutual fund)\b", re.I)
# A product list or a past SPAC merger says nothing about the issuer's own mandate.
MANDATE = re.compile(
    r"^\s*(?:(?:\S+\s+){1,12}(?:is|operates as|has elected to be regulated as)\s+)?an?\s+"
    r"(?:(?:externally|internally)\s+managed\s+)?(?:business development company|bdc|"
    r"closed[- ]end(?:ed)? (?:management )?(?:investment )?(?:fund|company)|registered investment company|"
    r"exchange[- ]traded fund|etf|mutual fund|spac|special purpose acquisition company|blank[- ]check company)\b"
    r"(?! (?:manager|provider|sponsor|advis[eo]r|platform|operator)\b)", re.I)
LEGAL_SUFFIX = re.compile(
    r"\b(?:incorporated|inc|corp(?:oration)?|co|company|plc|ag|se|sa|nv|n v|ltd|limited|class [a-z]|ord|"
    r"adr|ads|sponsored|american depositary (?:shares?|receipts?))$")


def is_bank(industry):
    """Yahoo deposit-taking banks, excluding credit services, exchanges and insurers."""
    return bool(re.match(r"\s*banks?\b", str(industry or ""), re.I))


def normalized_name(name):
    name = " ".join(re.findall(r"[^\W_]+", (name or "").casefold()))
    while LEGAL_SUFFIX.search(name):
        name = LEGAL_SUFFIX.sub("", name).strip()
    return name.removeprefix("the ")


GENERIC_NAMES = STOP | set("""
    capital financial trust technology technologies international bank asset management energy resources
    investments investment partners first national american common general industries development systems
    united universal health digital enterprise enterprises network networks power acquisition new york
    apple amazon target visa meta block shell discovery alphabet ford oracle paramount broad
""".split())


def search_name(name):
    """Require at least one distinctive word. A ticker alone is a poor full-text query."""
    phrase = normalized_name(name)
    words = [w for w in phrase.split() if w not in GENERIC_NAMES and w.isalpha()]
    if any(len(w) >= 5 for w in words) or sum(map(len, words)) >= 7:
        return phrase
    return None


def _returns(rows, weekly):
    # Use exactly matching start/end sessions across all three series. A missing
    # session must not pair a two-day stock return with a one-day market move.
    prices = {}
    for day, raw in rows:
        close = num(raw)
        if close is None or close <= 0:
            continue
        try:
            day = dt.date.fromisoformat(day)
        except (TypeError, ValueError):
            continue
        key = day + dt.timedelta(days=(4 - day.weekday()) % 7) if weekly else day
        if key not in prices or day > prices[key][0]:
            prices[key] = day, close
    dates = sorted(prices)
    return {(a, b): prices[b][1] / prices[a][1] - 1 for a, b in zip(dates, dates[1:])
            if not weekly or (b - a).days == 7}


def residual_signal(subject, peer, spy, *, weekly=False):
    """Positive correlation after removing each stock's fitted SPY exposure on the same sample."""
    series = [_returns(rows, weekly) for rows in (subject, peer, spy)]
    periods = sorted(series[0].keys() & series[1].keys() & series[2].keys())[-(52 if weekly else 252):]
    n = len(periods)
    if n < (26 if weekly else 60):
        return None

    def centered(returns):
        mean = sum(returns[p] for p in periods) / n
        return [returns[p] - mean for p in periods]

    def dot(x, y):
        return sum(a * b for a, b in zip(x, y))

    market = centered(series[2])
    variance = dot(market, market)
    if variance < 1e-20:
        return None

    def residuals(returns):
        values = centered(returns)
        beta = dot(values, market) / variance
        return [r - beta * m for r, m in zip(values, market)]

    x, y = map(residuals, series[:2])
    xx, yy = dot(x, x), dot(y, y)
    if min(xx, yy) < 1e-20:
        return None
    rho = dot(x, y) / math.sqrt(xx * yy)
    reliability = min(1, n / (36 if weekly else 180))
    return max(0, min(rho, 1)) * reliability


def issuer_keys(profile):
    cik = str(profile.get("cik") or "").strip().lstrip("0")
    url = (profile.get("company_url") or "").strip()
    try:
        host = (urlsplit(url if "://" in url else "//" + url).hostname or "").removeprefix("www.").rstrip(".")
    except ValueError:
        host = ""
    keys = {"name": normalized_name(profile.get("name")), "host": host, "cik": cik if cik.isdigit() else ""}
    return {(k, v) for k, v in keys.items() if v}


def operating(profile):
    if (profile.get("type") or profile.get("issue_type") or "").upper() not in ("", "EQUITY", "STOCK", "ADR"):
        return False
    name = profile.get("name") or ""
    if re.search(r"\b(?:warrants?|fund|acquisition corp(?:oration)?)\b", name, re.I):
        return False
    return not (NON_OPERATING.search(name) or NON_OPERATING.search(profile.get("industry") or "")
                or MANDATE.match(profile.get("long_description") or ""))


def candidate_pool(sym, direct, second, lists, filings=None):
    """Keep raw edge scores, including return edges. Filing candidates displace list names first."""
    pool = {}

    def add(s):
        if s and s != sym and (s in pool or len(pool) < 48):
            return pool.setdefault(s, {})
        return None

    for rank, row in enumerate(direct[:8], 1):
        if (edge := add(row["symbol"])) is not None:
            edge.update(rank=rank, raw_score=num(row.get("score")))
    for row in direct[:4]:
        via = row["symbol"]
        if via not in pool:
            continue
        for link in second.get(via, [])[:5]:
            s, score = link["symbol"], num(link.get("score"))
            if s == sym:
                pool[via]["reverse_score"] = score
            elif (edge := add(s)) is not None:
                edge.setdefault("via", {})[via] = score
    for s, strength in list((filings or {}).items())[:12]:
        if (edge := add(s)) is not None:
            edge["filing"] = num(strength)
    # Interleave industry and sector lists so a single long response cannot consume all slots.
    listed = set()
    for batch in zip_longest(*lists):
        for s in batch:
            if (edge := add(s)) is not None:
                edge["listed"] = True
                listed.add(s)
                if len(listed) == 20:
                    return pool
    return pool


def _terms(text):
    text = re.sub(r"\bartificial intelligence\b", "ai", text.casefold())
    text = re.sub(r"\bhpc\b", "high performance computing", text)
    text = re.sub(r"\bdata[- ]?cent(?:er|re)s?\b", "datacenter", text)
    words = [w for w in re.findall(r"[^\W\d_]{2,}", text) if w not in STOP]
    counts = Counter(words)
    counts.update(a + " " + b for a, b in zip(words, words[1:]))
    return counts


def _vectors(profiles):
    """Sublinear term frequencies, smoothed inverse document frequencies, extra weight for phrases."""
    docs = {s: _terms(p.get("long_description") or "") for s, p in profiles.items()}
    df = Counter(t for doc in docs.values() for t in doc)
    n = sum(bool(doc) for doc in docs.values())
    vectors = {}
    for s, doc in docs.items():
        weights = {t: (1 + math.log(count)) * (1 + math.log((1 + n) / (1 + df[t]))) * (1.4 if " " in t else 1)
                   for t, count in doc.items()}
        norm = math.sqrt(sum(w * w for w in weights.values()))
        vectors[s] = {t: w / norm for t, w in weights.items()}
    return vectors


def _classification(a, b):
    x, y = (re.sub(r"\W+", " ", (p.get("industry") or "").casefold()).strip() for p in (a, b))
    if x and y:
        if x == y or (is_bank(x) and is_bank(y)):
            return 1.0
        if x.split()[0] == y.split()[0] == "software":
            return .8
        return .2 if a.get("sector") and a["sector"] == b.get("sector") else 0.0
    return None


def _affinity(edge):
    # A direct edge around 0.25 is strong. A two-hop path is weaker even with several intermediaries.
    if edge.get("rank"):
        raw = edge.get("raw_score")
        strength = max(0, raw) / .30 if raw is not None else .5 / math.sqrt(edge["rank"])
        return min(1, strength + (.2 if "reverse_score" in edge else 0))
    if paths := edge.get("via"):
        best = max((v or 0) for v in paths.values())
        return min(.5, .1 * len(paths) + max(0, best))
    return None


def select(sym, profiles, pool, caps=None, residuals=None, *, limit=10):
    """Rank eligible issuers. Caps use one currency. Optional filing and residual evidence is on [0, 1]."""
    base = profiles[sym]
    caps = caps or {}
    bank = is_bank(base.get("industry"))
    eligible = {s: profiles[s] for s in pool if profiles.get(s) and operating(profiles[s])
                and is_bank(profiles[s].get("industry")) == bank}
    vectors = _vectors({sym: base, **eligible})
    subject = vectors[sym]
    ranked = {}
    for s, p in eligible.items():
        edge, vector = pool[s], vectors[s]
        similarity = None
        if subject and vector:
            shared = [t for t in subject if t in vector]
            similarity = sum(subject[t] * vector[t] for t in shared)
            if sum(" " not in t for t in shared) < 2:
                similarity = 0.0
        business = (similarity or 0) >= .10
        classification = _classification(base, p)
        residual = num((residuals or {}).get(s))
        filing = edge.get("filing")
        # A single indirect co-watch path is too weak to corroborate an industry label.
        watched = "rank" in edge or len(edge.get("via", {})) >= 2
        corroborated = watched or (residual or 0) >= .4 or (filing or 0) > 0
        if not business and not ((classification or 0) >= .8 and corroborated):
            continue

        affinity = _affinity(edge)
        size = None
        if (caps.get(sym) or 0) > 0 and (caps.get(s) or 0) > 0:
            size = 1 / (1 + abs(math.log(caps[s]) - math.log(caps[sym])))
        signals = dict(business=similarity / .35 if similarity is not None else None, affinity=affinity,
                       classification=classification, residual=residual, size=size, filing=filing)
        signals = {k: min(1, max(0, v)) for k, v in signals.items() if v is not None}
        mass = sum(WEIGHTS[k] for k in signals)
        # Missing signals leave the weighted mean. Discount thin coverage up to the 80-point Yahoo baseline.
        mean = sum(WEIGHTS[k] * v for k, v in signals.items()) / mass
        score = mean * min(1.0, math.sqrt(mass / 80))
        if score < .25:
            continue
        reason = "Similar business" if business else "Related industry"
        if affinity:
            reason += " + " + ("mutual watch" if "reverse_score" in edge else "Yahoo watch")
        elif residual:
            reason += " + returns"
        elif filing:
            reason += " + filings"
        ranked[s] = dict(edge, reason=reason, score=round(score, 5), signals=signals)

    seen = issuer_keys(base)
    result = {}
    for s in sorted(ranked, key=lambda s: (-ranked[s]["score"], s)):
        keys = issuer_keys(eligible[s])
        if not seen.intersection(keys):
            result[s] = ranked[s]
            if len(result) == limit:
                break
        seen.update(keys)
    return result
