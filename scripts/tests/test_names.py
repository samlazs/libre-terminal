"""The readable form of filed names (composite/core/names.py): capitals become words, acronyms stay, and a person's given name comes first only where that is clear."""

from _common import check, done

from composite.core import names as N

FIRMS = {"VANGUARD CAPITAL MANAGEMENT LLC": "Vanguard Capital Management LLC", "STATE STREET CORP": "State Street Corp", "BlackRock, Inc.": "BlackRock, Inc.", "FMR LLC": "FMR LLC",
         "UBS AM, a distinct business unit of UBS ASSET MANAGEMENT AMERICAS LLC": "UBS AM, a distinct business unit of UBS Asset Management Americas LLC", "BNP PARIBAS FINANCIAL MARKETS": "BNP Paribas Financial Markets",
         "D. E. Shaw & Co., Inc.": "D. E. Shaw & Co., Inc.", "D. E. SHAW & CO, L.P.": "D. E. Shaw & Co, L.P.", "PRICE T ROWE ASSOCIATES INC /MD/": "T. Rowe Price Associates Inc", "JPMORGAN CHASE & CO": "JPMorgan Chase & Co",
         "BANK OF AMERICA CORP /DE/": "Bank of America Corp", "WELLS FARGO & COMPANY/MN": "Wells Fargo & Company", "DANSKE BANK A/S": "Danske Bank A/S", "HSBC HOLDINGS PLC": "HSBC Holdings PLC", "DEUTSCHE BANK AG": "Deutsche Bank AG",
         "HARRIS ASSOCIATES L P": "Harris Associates LP", "BIGGER CAPITAL FUND L P (+2 joint filers)": "Bigger Capital Fund LP (+2 joint filers)", "MCKINLEY CAPITAL MANAGEMENT LLC": "McKinley Capital Management LLC",
         "ICONIQ Capital, LLC": "ICONIQ Capital, LLC", "ARK Investment Management LLC": "ARK Investment Management LLC", "AQR CAPITAL MANAGEMENT LLC": "AQR Capital Management LLC", "LBP AM SA": "LBP AM SA", "NATIXIS": "Natixis",
         "MANUFACTURERS LIFE INSURANCE COMPANY, THE": "Manufacturers Life Insurance Company, The", "TUDOR INVESTMENT CORP ET AL": "Tudor Investment Corp et al", "LOS ANGELES CAPITAL MANAGEMENT LLC": "Los Angeles Capital Management LLC", "": ""}
for filed, read in FIRMS.items():
    check(N.firm(filed) == read and N.person(filed, True) == read, f"{filed!r}: {N.firm(filed)!r} / {N.person(filed, True)!r}")

# Forms 3, 4 and 5 put the surname first
FORM4 = {"Su Lisa T": "Lisa T. Su", "GRASBY PAUL DARREN": "Paul Darren Grasby", "Parekh Kevan": "Kevan Parekh", "O'BRIEN DEIRDRE": "Deirdre O'Brien", "McVeety Kristen J": "Kristen J. McVeety", "MCCLURE KATHLEEN R": "Kathleen R. McClure",
         "MACDONALD BRIAN P": "Brian P. MacDonald", "ROGERS JOHN W JR": "John W. Rogers Jr.", "Ehrsam Frederick Ernest III": "Frederick Ernest Ehrsam III", "CHAVEZ R. MARTIN": "R. Martin Chavez", "DOERR L JOHN": "L. John Doerr",
         "La Lande Rashida": "Rashida La Lande", "de la Faverie Stephane": "Stephane de la Faverie", "TALWALKAR ABHIJIT Y": "Abhijit Y. Talwalkar", "Sergey Brin": "Sergey Brin", "BERKSHIRE HATHAWAY INC (+1)": "Berkshire Hathaway Inc (+1)",
         "Estate of Warren E. Buffett, Deceased, Personal Corepresentatives": "Estate of Warren E. Buffett, Deceased, Personal Corepresentatives", "GV 2017 GP, L.L.C.": "GV 2017 GP, L.L.C."}
for filed, read in FORM4.items():
    check(N.person(filed, True) == read, f"{filed!r}: {N.person(filed, True)!r}")
for filed in ("Hertzmark Hudis Jane", "Shriram Kavitark Ram"):
    check(N.person(filed, True) == filed, f"where the surname ends is not clear: as filed ({N.person(filed, True)})")

# Form 144 and Schedule 13D come in both orders
MIXED = {"LISA SU": "Lisa Su", "FORREST E NORROD": "Forrest E. Norrod", "COOK TIMOTHY D": "Timothy D. Cook", "Cohen Ryan (+1 joint filer)": "Ryan Cohen (+1 joint filer)", "Brannin McBee (+8 joint filers)": "Brannin McBee (+8 joint filers)",
         "D. VICTOR PERLROTH, M.D.": "D. Victor Perlroth, M.D.", "V. PREM WATSA": "V. Prem Watsa", "GILES, EDWARD M.": "Edward M. Giles", "Braeden Lichti": "Braeden Lichti", "John Brian": "John Brian", "PICHAI FAMILY FOUNDATION": "Pichai Family Foundation"}
for filed, read in MIXED.items():
    check(N.person(filed) == read, f"{filed!r}: {N.person(filed)!r}")

row = {"holder": "STATE STREET CORP", "x": 1}
check(N.shown(row, holder="State Street Corp") == {**row, "_text": {"holder": "State Street Corp"}} and row == {"holder": "STATE STREET CORP", "x": 1}, "the filed name stays in its field")
check("_text" not in N.shown({"holder": "Invesco Ltd."}, holder="Invesco Ltd."), "nothing to say when it reads the same")
done("test_names")
