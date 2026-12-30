"""Write terminal/static/symbols.tsv, the list the search box looks companies up in without the network.

Run by hand before a release:  python scripts/build_symbols.py [--sec company_tickers.json]

Two inputs: the SEC's list of listed companies (public data; its order roughly follows company size and is kept as the
rank), and scripts/data/symbols_extra.txt, the hand-kept funds, indices, currencies, futures, coins, listings outside
the U.S. and everyday names. One line per symbol, largest first: symbol, name, CIK (base 36), kind, other names.
Nothing is written when more than 5% of the lines would go, a line is malformed, or a symbol the checks rely on is missing.
"""

from __future__ import annotations

import argparse
import gzip
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "terminal"))

EXTRA = ROOT / "scripts" / "data" / "symbols_extra.txt"
OUT = ROOT / "terminal" / "static" / "symbols.tsv"
KINDS = "qemixfc"
MAX_BYTES, MAX_GZIP = 340_000, 155_000
MUST = ("V MA C T F BA GE DE MU SO MO HD GM PG KO ON IT CAT COP COST DIS LOW ALL NET NOW WELL FAST KEYS GOLD CORN CASH BRK-A BRK-B BF-B GOOG GOOGL NVDA AAPL "
        "JPM RY.TO SAP.DE VOLV-B.ST 7203.T RELIANCE.NS PETR4.SA PBR BBCA.JK SHEL.L ASML 005930.KS QQQ BND TLT ^GSPC CL=F GC=F EURUSD=X BTC-USD").split()


# Commodity, currency and crypto pools the SEC lists among companies: they open on the ETF page, not on Company
TRADED_FUND = re.compile(r"\bET[FN]\b|\biShares\b|\bProShares\b|\bSPDR\b|^VS Trust$|^Teucrium|Commodity (Index Funds )?Trust$|^United States .*(Oil|Gas|Gasoline) Fund, LP$|^Sprott Physical "
                         r"|\b(Gold|Silver|Metals|Bitcoin|Ethereum|Solana|XRP|Litecoin) (Trust|Fund)\b")


def b36(n: int) -> str:
    out = ""
    while n:
        n, r = divmod(n, 36)
        out = "0123456789abcdefghijklmnopqrstuvwxyz"[r] + out
    return out


def read_extra(text: str) -> list[tuple[str, str, str, str]]:
    rows, seen = [], set()
    for n, line in enumerate(text.splitlines(), 1):
        if not line.strip() or line.startswith("#"):
            continue
        parts = [p.strip() for p in line.split("|")]
        if len(parts) != 4 or parts[1] not in KINDS or len(parts[1]) != 1 or parts[0] in seen or "\t" in line:
            raise ValueError(f"symbols_extra.txt line {n}: {line}")
        seen.add(parts[0])
        rows.append(tuple(parts))
    return rows


def second_line(sym: str) -> bool:
    """A further security of a company already listed that people look up: a share class, not a preferred, note, warrant, unit or foreign OTC line."""
    return bool(re.fullmatch(r"[A-Z]{1,4}|[A-Z]{1,4}-[A-C]|[A-Z]{4}[ABKY]", sym))


def merge(sec: list[dict], extra: list[tuple[str, str, str, str]], firm) -> list[tuple[str, str, str, str, str]]:
    more = {r[0]: r for r in extra}
    out, seen, companies = [], set(), set()
    for v in sec:
        sym, cik = str(v.get("ticker") or "").upper().strip(), int(v.get("cik_str") or 0)
        if not re.fullmatch(r"[A-Z0-9][A-Z0-9.-]{0,11}", sym) or not cik or sym in seen:
            continue
        if cik in companies and sym not in more and not second_line(sym):
            continue
        name = re.sub(r"\s+", " ", re.sub(r"\s*[/\\][A-Z]*\s*$", "", firm(str(v.get("title") or "")))).strip()
        kind, own, aka = more[sym][1:] if sym in more else ("e" if TRADED_FUND.search(name) else "q", "", "")
        if not (own or name):
            continue
        seen.add(sym)
        companies.add(cik)
        out.append((sym, own or name, b36(cik), kind, aka))
    for sym, kind, name, aka in extra:
        if sym not in seen:
            if not name:
                raise ValueError(f"{sym}: not in the SEC list any more and has no name of its own")
            out.append((sym, name, "", kind, aka))
    return out


def render(rows) -> str:
    return "".join("\t".join(r).rstrip("\t") + "\n" for r in rows)


def problems(text: str, before: str = "") -> list[str]:
    rows = [ln.split("\t") for ln in text.splitlines()]
    syms = {r[0] for r in rows}
    bad = [f"malformed line: {r}" for r in rows if not 4 <= len(r) <= 5 or not r[0] or not r[1] or r[3] not in KINDS][:5]
    bad += [f"missing {s}" for s in MUST if s not in syms]
    if len(syms) != len(rows):
        bad.append("a symbol is listed twice")
    old = len(before.splitlines())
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
    a = ap.parse_args(argv)
    from composite.core import names
    from composite.equity import sec_events
    got = json.loads(Path(a.sec).read_text(encoding="utf-8")) if a.sec else sec_events._get(sec_events.TICKERS_URL, parse="json")
    text = render(merge(list(got.values()), read_extra(EXTRA.read_text(encoding="utf-8")), names.firm))
    bad = problems(text, OUT.read_text(encoding="utf-8") if OUT.exists() else "")
    if bad:
        print("Not written:\n  " + "\n  ".join(bad))
        return 1
    OUT.write_text(text, encoding="utf-8", newline="\n")
    raw = text.encode("utf-8")
    print(f"{OUT.relative_to(ROOT).as_posix()}: {len(text.splitlines()):,} symbols, {len(raw):,} bytes, {len(gzip.compress(raw, mtime=0)):,} compressed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
