"""Write terminal/static/symbols.tsv, the list the search box looks companies up in without the network.

Run by hand before a release:  python scripts/build_symbols.py [--sec company_tickers.json] [--listed nasdaqlisted.txt otherlisted.txt]

Three inputs:
- the SEC's list of listed companies (public data). Its order follows company size and is kept as the rank, except for its
  last part, which is unsorted (a very large company can stand there): those take the place symbols_extra.txt gives them.
- the exchanges' own symbol directory (nasdaqtrader.com), read only to tell a share from a note, a preferred, a unit or a
  fund. No text of it is copied into the list.
- scripts/data/symbols_extra.txt, the hand-kept funds, notes, indices, currencies, futures, coins, listings outside the
  U.S. and everyday names.
One line per company or fund a person would look up: a note, a baby bond or a preferred carries its issuer's name in the
SEC list, so it is left out unless symbols_extra.txt gives it its own name. The first line is the day the list was made;
then one line per symbol, largest first: symbol, name, CIK (base 36), kind, other names.
Nothing is written when more than 5% of the lines would go, a line is malformed, or a symbol the checks rely on is missing.
"""

from __future__ import annotations

import argparse
import datetime as dt
import gzip
import json
import re
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "terminal"))

EXTRA = ROOT / "scripts" / "data" / "symbols_extra.txt"
OUT = ROOT / "terminal" / "static" / "symbols.tsv"
KINDS = "qemixfc"
MAX_BYTES, MAX_GZIP = 340_000, 155_000
LISTED = ["https://www.nasdaqtrader.com/dynamic/SymDir/nasdaqlisted.txt", "https://www.nasdaqtrader.com/dynamic/SymDir/otherlisted.txt"]
MUST = ("V MA C T F BA GE DE MU SO MO HD GM PG KO ON IT CAT COP COST DIS LOW ALL NET NOW WELL FAST KEYS GOLD CORN CASH BRK-A BRK-B BF-B GOOG GOOGL NVDA AAPL "
        "JPM RY.TO SAP.DE VOLV-B.ST 7203.T RELIANCE.NS PETR4.SA PBR BBCA.JK SHEL.L ASML 005930.KS QQQ BND TLT ^GSPC CL=F GC=F EURUSD=X BTC-USD TSM VXX").split()

# Commodity, currency and crypto pools the SEC lists among companies: they open on the ETF page, not on Company
TRADED_FUND = re.compile(r"\bET[FN]\b|\biShares\b|\bProShares\b|\bSPDR\b|^VS Trust$|^Teucrium|Commodity (Index Funds )?Trust$|^United States .*(Oil|Gas|Gasoline) Fund, LP$|^Sprott Physical "
                         r"|\b(Gold|Silver|Metals|Bitcoin|Ethereum|Solana|XRP|Litecoin) (Trust|Fund)\b")
# What the exchanges' directory calls a security that is not a share: "4.375% Junior Subordinated Debentures due 2080", "Units, each consisting of ..."
NOT_SHARE = re.compile(r"%|\bdue\b.*\b20\d\d\b|\bETNs?\b|\bPreferred (Stock|Shares?|Securities|Units|Series|Class)\b|\b(Notes|Debentures|Bonds)\b|\b(Warrants?|Rights?|Subunits?|Corporate Units|Certificates?)\b"
                       r"|- Units?\.?$|\bEquity Units?\b|\bUnits?, each|\bTennessee Valley Authority\b|\bDepositary Shares?\b|\bCapital Trust\b|\bCorTS\b|\bSTRATS\b|\bPPLUS\b", re.I)
DEPOSITARY = re.compile(r"^(?!.*\bWarrants?\b).*\bAmerican Deposit[ao]ry\b|\bAD[SR]s?\b(?!.*\b(?:Warrants?|Rights?)\b)|\bFund\b(?!.*\d%)", re.I)     # an ADR may stand for preferred shares, a fund may hold them
PREFERRED = re.compile(r"-P[A-Z]?$|-(WS|WT|UN|U|R|RI)[A-Z]?$")           # by the shape of the symbol, for what the directory does not have


def b36(n: int) -> str:
    out = ""
    while n:
        n, r = divmod(n, 36)
        out = "0123456789abcdefghijklmnopqrstuvwxyz"[r] + out
    return out


def read_extra(text: str) -> list[tuple[str, str, str, str, str]]:
    """symbol, kind, name, other names, and the symbol it ranks after (for a size the SEC list does not tell)."""
    rows, seen = [], set()
    for n, line in enumerate(text.splitlines(), 1):
        if not line.strip() or line.startswith("#"):
            continue
        parts = [p.strip() for p in line.split("|")]
        if len(parts) not in (4, 5) or parts[1] not in KINDS or len(parts[1]) != 1 or parts[0] in seen or "\t" in line:
            raise ValueError(f"symbols_extra.txt line {n}: {line}")
        seen.add(parts[0])
        rows.append((*parts, "")[:5])
    return rows


def read_listed(texts: list[str]) -> dict[str, tuple[str, str]]:
    """The exchanges' directory: symbol as the SEC writes it -> (what it is: share, fund or other; its share class, if it has one)."""
    out = {}
    for text in texts:
        lines = [ln.split("|") for ln in text.splitlines()]
        at = {h: i for i, h in enumerate(lines[0])}
        sym, name, fund = at.get("Symbol", at.get("ACT Symbol")), at["Security Name"], at["ETF"]
        for p in lines[1:]:
            if len(p) != len(lines[0]) or p[0].startswith("File Creation"):
                continue
            what = p[name]
            kind = "other" if NOT_SHARE.search(what) and not DEPOSITARY.search(what) else "fund" if p[fund] == "Y" else "share"
            cls = re.search(r"\b(?:Class|Series) ([A-C])\b", what)
            out[p[sym].replace("$", "-P").replace(".", "-")] = (kind, cls[1] if cls else "")
    return out


def merge(sec: list[dict], extra: list[tuple[str, str, str, str, str]], listed: dict[str, tuple[str, str]], firm) -> tuple[list[tuple[str, str, str, str, str]], list[str]]:
    """The lines of the list, and the companies on an exchange whose size nothing tells (they rank as small)."""
    more, seen, companies = {r[0]: r for r in extra}, set(), {}
    for v in sec:
        sym, cik = str(v.get("ticker") or "").upper().strip(), int(v.get("cik_str") or 0)
        if not re.fullmatch(r"[A-Z0-9][A-Z0-9.-]{0,11}", sym) or not cik or sym in seen:
            continue
        seen.add(sym)
        companies.setdefault(cik, []).append((sym, re.sub(r"\s+", " ", re.sub(r"\s*[/\\][A-Z]*\s*$", "", firm(str(v.get("title") or "")))).strip()))
    unsorted, unsized, groups, apart = False, [], [], []
    for cik, lines in companies.items():
        unsorted = unsorted or lines[0][0] == "SPY"                         # the first line of the SEC's unsorted part, by its size
        own_line = {x[0] for x in lines}
        shares = [x for x in lines if x[0] in more or (listed.get(x[0], ("", ""))[0] == "share" and not PREFERRED.search(x[0])
                                                       and not (len(x[0]) == 5 and x[0][:4] in own_line and (x[0][4] in "UWR" or (x[0][4] in "PONML" and not listed[x[0]][1]))))]
        funds = [x for x in lines if listed.get(x[0], ("", ""))[0] == "fund"]
        if not shares and len(funds) == 1:                                  # several funds under one trust's name: only those named by hand
            shares = funds
        if not shares:                                                      # over the counter: the company's own line, not its preferred
            shares = [x for x in lines if x[0] not in listed and not PREFERRED.search(x[0])][:1]
            shares += [(x[0], x[1] if x[1].endswith("ADR)") else x[1] + " (ADR)") for x in lines if shares and x not in shares and re.fullmatch(r"[A-Z]{4}Y", x[0])]
        shares += [x for x in lines if x[0] not in {y[0] for y in shares} and x[0] not in listed and re.fullmatch(r"[A-Z]{1,5}-[A-C]", x[0])]
        shares.sort(key=lambda x: [y[0] for y in lines].index(x[0]))
        rows = []
        for sym, name in shares:
            kind, own, aka = more[sym][1:4] if sym in more else ("e" if listed.get(sym, ("", ""))[0] == "fund" or TRADED_FUND.search(name) else "q", "", "")
            if not (own or name):
                continue
            cls = listed.get(sym, ("", ""))[1] or (sym[-1] if re.search(r"-[A-C]$", sym) else "")
            same = [x for x in shares if x[1] == name and not (x[0] in more and more[x[0]][2])]
            rows.append((sym, own or (f"{name} Class {cls}" if cls and len(same) > 1 else name), b36(cik), kind, aka))
        own = [r for r in rows if r[3] == rows[0][3]]                        # a bank's notes do not take the bank's rank
        apart.extend([r] for r in rows if r not in own)
        if rows:
            groups.append(own)
            if unsorted and rows[0][3] == "q" and listed.get(rows[0][0], ("", ""))[0] == "share" and not any(more.get(r[0], ("",) * 5)[4] for r in rows):
                unsized.append(rows[0][0])
    groups += apart
    place = {r[0]: g for g, rows in enumerate(groups) for r in rows}
    order = {}
    for n, r in enumerate(extra):
        if r[4] and r[0] in place:
            if r[4] not in place:
                raise ValueError(f"{r[0]}: ranks after {r[4]}, which is not in the SEC list")
            order[place[r[0]]] = (place[r[4]], 1 + n)
    out = [r for g in sorted(range(len(groups)), key=lambda g: order.get(g, (g, 0))) for r in groups[g]]
    have = {r[0] for r in out}
    for sym, kind, name, aka, _ in extra:
        if sym not in have:
            if not name:
                raise ValueError(f"{sym}: not in the SEC list any more and has no name of its own")
            out.append((sym, name, "", kind, aka))
    return out, unsized


def render(rows, day: str) -> str:
    return f"#\t{day}\n" + "".join("\t".join(r).rstrip("\t") + "\n" for r in rows)


def problems(text: str, before: str = "") -> list[str]:
    head, *lines = text.splitlines() or [""]
    rows = [ln.split("\t") for ln in lines]
    syms = {r[0] for r in rows}
    bad = [f"malformed line: {r}" for r in rows if not 4 <= len(r) <= 5 or not r[0] or not r[1] or r[3] not in KINDS][:5]
    if not re.fullmatch(r"#\t20\d\d-\d\d-\d\d", head):
        bad.append(f"the first line is not the day the list was made: {head[:40]}")
    bad += [f"missing {s}" for s in MUST if s not in syms]
    if len(syms) != len(rows):
        bad.append("a symbol is listed twice")
    old = len([ln for ln in before.splitlines() if not ln.startswith("#")])
    if len(rows) < old * 0.95:
        bad.append(f"{old} symbols before, {len(rows)} now")
    raw = text.encode("utf-8")
    size, packed = len(raw), len(gzip.compress(raw, mtime=0))
    if size > MAX_BYTES or packed > MAX_GZIP:
        bad.append(f"{size:,} bytes ({packed:,} compressed) is over the limit of {MAX_BYTES:,} ({MAX_GZIP:,})")
    return bad


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--sec", help="a saved copy of https://www.sec.gov/files/company_tickers.json (default: download it)")
    ap.add_argument("--listed", nargs="*", help="saved copies of nasdaqlisted.txt and otherlisted.txt from nasdaqtrader.com (default: download them)")
    ap.add_argument("--day", help="the day the inputs were saved, YYYY-MM-DD (default: today)")
    ap.add_argument("--fewer", action="store_true", help="write the list although more than 5%% of it goes")
    a = ap.parse_args(argv)
    from composite.core import names
    from composite.equity import sec_events
    got = json.loads(Path(a.sec).read_text(encoding="utf-8")) if a.sec else sec_events._get(sec_events.TICKERS_URL, parse="json")
    if a.listed:
        listed = [Path(p).read_text(encoding="utf-8") for p in a.listed]
    else:
        listed = []
        for url in LISTED:
            with urllib.request.urlopen(url, timeout=60) as r:  # noqa: S310  a fixed https address
                listed.append(r.read().decode("utf-8"))
    rows, unsized = merge(list(got.values()), read_extra(EXTRA.read_text(encoding="utf-8")), read_listed(listed), names.firm)
    text = render(rows, a.day or dt.date.today().isoformat())
    bad = problems(text, OUT.read_text(encoding="utf-8") if OUT.exists() and not a.fewer else "")
    if bad:
        print("Not written:\n  " + "\n  ".join(bad))
        return 1
    OUT.write_text(text, encoding="utf-8", newline="\n")
    raw = text.encode("utf-8")
    print(f"{OUT.relative_to(ROOT).as_posix()}: {len(rows):,} symbols, {len(raw):,} bytes, {len(gzip.compress(raw, mtime=0)):,} compressed")
    print("Size not told by the SEC list, ranked as small (give a large one a place in symbols_extra.txt): " + " ".join(unsized))
    return 0


if __name__ == "__main__":
    sys.exit(main())
