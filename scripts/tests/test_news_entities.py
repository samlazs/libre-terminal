"""Offline equity identity checks, including ambiguous words and foreign listings."""

from unittest.mock import patch

from _common import check, done

import composite
import news


def equity(symbol, name, sector=""):
    with patch.object(composite, "_profiles", return_value={symbol: {"name": name, "sector": sector}}):
        return news.equity_subject(symbol)


corz = equity("CORZ", "Core Scientific, Inc.")
check(news.aliases_from_name("Core Scientific, Inc.") == ["Core Scientific"], "no generic first-word alias")
check(all(corz.match(t)[0] == 0 for t in ("Core CPI surprises investors", "Core PCE results", "Core inflation forecast")),
      "macro data is unrelated to CORZ")
check(all(corz.match(t)[0] == 2 for t in ("Core Scientific opens new site", "CORZ reports earnings")), "CORZ name and symbol")
check(not equity("XYZ", "Northern Data AG").match("Northern rail strike")[0], "arbitrary name prefixes are unsafe")

for sym, name in (("APP", "AppLovin"), ("NOW", "ServiceNow"), ("NET", "Cloudflare"), ("KEY", "KeyCorp"),
                  ("ARM", "Arm Holdings"), ("LOW", "Lowe's"), ("IT", "Gartner"), ("ON", "ON Semiconductor"), ("AI", "C3.ai")):
    subject = equity(sym, name)
    check(not subject.match(f"{sym} is trending")[0] and not subject.match(f"Investors discuss {sym} trends")[0],
          f"{sym} is not a standalone ticker, even with financial vocabulary")
    check(all(subject.match(t)[0] == 2 for t in (f"${sym}", f"({sym})", f"NASDAQ:{sym}", f"NYSE:{sym}", f"TSX:{sym}")),
          f"explicit {sym} ticker syntax")
    check(subject.match(name + " reports earnings")[0] >= 2, f"{sym} full name retained")

ry = equity("RY.TO", "Royal Bank of Canada")
check(not any(ry.match(t)[0] for t in ("Rayonier announces dividend", "Rayonier (RYN) shares jump", "Rayonier upgraded by RBC", "Royal Caribbean results")),
      "foreign ticker feed membership and partial names cannot establish company identity")
check(all(ry.match(t)[0] == 2 for t in ("Royal Bank of Canada raises dividend", "TSX:RY gains", "RY.TO climbs")), "Canadian issuer")
for sym, ticker in (("BRK-B", "BRK.B"), ("BRK.B", "BRK-B"), ("BBD-B.TO", "TSX:BBD.B")):
    share = equity(sym, "")
    check(share.match(ticker)[0] == 2 and not share.match(ticker[:-1] + "A")[0], f"{sym} class punctuation")
check(equity("7203.T", "Toyota Motor Corporation").match("Toyota Motor raises guidance")[0] == 2, "international name")

for sym, name, expected in (("ARM", "Arm Holdings plc", "Arm Holdings"), ("BOX", "Box, Inc.", "Box, Inc."),
                            ("V", "Visa Inc.", "Visa Inc"), ("LOW", "Lowe's Companies, Inc.", "Lowe's")):
    subject = equity(sym, name)
    check(subject.queries[0][0].startswith(f'"{expected}"') and subject.match(expected + " reports results")[0] == 2,
          f"{sym} distinctive query and shortened legal name")
check(not equity("ARM", "Arm Holdings plc").match("Arm strength exercises")[0], "no bare Arm")
check(equity("7203.T", "Toyota Motor Corporation").match("Toyota raises guidance")[0] == 2, "distinctive first word")
for first in "Core First United National American General Royal Global Capital Standard Digital Northern".split():
    check(not equity("EXM", first + " Industries").match(first + " shares rise")[0], f"no generic {first} alias")
sap = equity("SAP.DE", "SAP SE")
check(not sap.match("Higher rates sap investor confidence")[0] and sap.match("SAP reports results")[0] == 2,
      "short ticker alias requires capitals")

apple = equity("AAPL", "Apple Inc.")
oil = equity("XOM", "Exxon Mobil", "Energy")
check(apple.confidence("$AAPL")[0] > apple.confidence("Apple Inc")[0] > apple.confidence("Apple iPhone")[0]
      > oil.confidence("Brent surges")[0] > apple.confidence("Apple pie")[0], "verified > strong > contextual > driver > reject")
done("test_news_entities")
