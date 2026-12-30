"""What the filings of a U.S. filer say themselves, for the lines the standard statements leave out or put together from parts (ratios.py).

The SEC's company facts hold every figure tagged in the 10-Ks and 10-Qs, each with the filing it stands in. The standard
statements take one tag a line and the latest figure of each: a debt tag dropped for a quarter, depreciation given in two lines
or a year stated again after a sale leaves a hole or a wrong sum there. Here a figure is read out of one filing at a time, so
that everything in it stands on the same footing.

  debt            borrowings of the balance sheet of that day, from the filing for the period that ends on it. Without leases
                  where the filing gives a figure without them, else with finance leases, which is said ("leases")
  depreciation    all depreciation and amortization of the cash flow statement: its total line, the largest one where there are two
                  (the other is a part of it), plus the amortization of intangibles where that is a line of its own
  EBIT            profit before tax + interest expense, for a company that states no operating income
  shares          common shares outstanding on the day; else issued less treasury shares; else the count on the filing's cover
  twelve months   fiscal year + year to date - the same of a year before, the last two from one filing; blank when that filing states the
                  year before again for a business that has gone, as the fiscal year still has it. Where it only splits a line anew, the
                  year before is taken as it was filed with that fiscal year

Every flow is checked against revenue: a figure is used only when the same filings give, for the same period, the revenue it is
set against."""

from __future__ import annotations

import datetime as dt
import html
import re
import threading
import time

import composite as C

from . import filing_pages, sec_events
from .segments import PREDECESSOR

FACTS = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"
TTL = 12 * 3600
YEARS_BACK = 13                         # the ten years of valuation bands, the fiscal year that the first twelve months start from, and the one before it
PAGE_WAIT, FACTS_WAIT = 10.0, 20.0      # seconds without a sign of life from the SEC: a page of a filing takes 0.4 s, the company facts are up to 8 MB
FORMS = ("10-K", "10-KT", "10-Q", "10-QT", "20-F", "40-F")
SAME = 0.01                             # two figures of one line in two filings that differ by less are one figure
SOLD = 0.005                            # net income of a business sold that is less of revenue than this is let pass
NEAR = 0.02                             # two debt lines closer than this are one amount

REVENUE = ("RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues", "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueNet", "RevenuesNetOfInterestExpense", "RegulatedAndUnregulatedOperatingRevenue",
           "RealEstateRevenueNet", "RevenueMineralSales")
UTILITY = "RegulatedAndUnregulatedOperatingRevenue"
DA_TOTAL = ("DepreciationDepletionAndAmortization", "DepreciationAndAmortization", "DepreciationAmortizationAndAccretionNet")
DA_REST = "OtherDepreciationAndAmortization"            # the whole line at some companies, what is left beside acquired intangibles at others
DEPRECIATION = ("Depreciation", "DepreciationNonproduction")
AMORTIZATION = ("AdjustmentForAmortization", "AmortizationOfIntangibleAssets")
DA_SOLD = ("DisposalGroupIncludingDiscontinuedOperationDepreciationAndAmortization", "DepreciationAndAmortizationDiscontinuedOperations")
CAPEX = ("PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets", "PaymentsToAcquirePropertyPlantAndEquipmentAndIntangibleAssets", "PaymentsToAcquireOtherPropertyPlantAndEquipment", "PaymentsToAcquireOtherProductiveAssets")
CAPEX_OTHER = "PaymentsForCapitalImprovements"          # all capital expenditure at a company like V.F.; at a landlord the works on its buildings beside the ones it buys
LAND = "RealEstateInvestmentPropertyNet"
OCF, OCF_KEPT, OCF_SOLD = "NetCashProvidedByUsedInOperatingActivities", "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations", "CashProvidedByUsedInOperatingActivitiesDiscontinuedOperations"
PRETAX = ("IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest", "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments")
PRETAX_PARTS = ("IncomeLossFromContinuingOperationsBeforeIncomeTaxesDomestic", "IncomeLossFromContinuingOperationsBeforeIncomeTaxesForeign")
INTEREST = ("InterestExpense", "InterestExpenseNonoperating", "InterestExpenseDebt", "InterestAndDebtExpense", "InterestExpenseOperating")
GAINS = "GainLossOnInvestments"
NET_INTEREST = "InterestIncomeExpenseNonoperatingNet"   # income is positive
COST = "CostOfGoodsAndServiceExcludingDepreciationDepletionAndAmortization"
AVERAGE = ("WeightedAverageNumberOfDilutedSharesOutstanding", "WeightedAverageNumberOfSharesOutstandingBasic", "WeightedAverageNumberOfShareOutstandingBasicAndDiluted")
EPS_KEPT = "IncomeLossFromContinuingOperationsPerDilutedShare"
SEARCH = "ExplorationExpense"            # of a producer of oil and gas
NI_SOLD = ("IncomeLossFromDiscontinuedOperationsNetOfTaxAttributableToReportingEntity", "IncomeLossFromDiscontinuedOperationsNetOfTax")
FLOWS = {*REVENUE, *DA_TOTAL, DA_REST, *DEPRECIATION, *AMORTIZATION, *DA_SOLD, *CAPEX, OCF, OCF_KEPT, OCF_SOLD, *PRETAX, *PRETAX_PARTS, *INTEREST, *NI_SOLD, "NetIncomeLoss", "ProfitLoss", "OperatingIncomeLoss",
         "NetIncomeLossAvailableToCommonStockholdersBasic", NET_INTEREST, GAINS, COST, CAPEX_OTHER, EPS_KEPT, SEARCH, *AVERAGE}

# the debt lines of a balance sheet. Each group: the first line a filing gives
DUE_LONG = ("LongTermDebtCurrent", "LongTermDebtAndCapitalLeaseObligationsCurrent", "NotesPayableCurrent", "SeniorNotesCurrent", "ConvertibleNotesPayableCurrent", "ConvertibleDebtCurrent", "SecuredDebtCurrent",
            "NotesAndLoansPayableCurrent", "LoansPayableCurrent", "OtherLongTermDebtCurrent", "UnsecuredDebtCurrent")
SHORT = ("ShortTermBorrowings", "CommercialPaper", "OtherShortTermBorrowings", "LinesOfCreditCurrent", "OtherLoansPayableCurrent", "ShortTermBankLoansAndNotesPayable", "ShortTermNonBankLoansAndNotesPayable",
         "TransfersAccountedForAsSecuredBorrowingsAssociatedLiabilitiesCarryingAmount")
LATER = ("LongTermDebtNoncurrent", "LongTermDebtAndCapitalLeaseObligations", "LongTermNotesAndLoans", "LongTermNotesPayable", "SeniorLongTermNotes", "ConvertibleLongTermNotesPayable", "ConvertibleDebtNoncurrent",
         "UnsecuredLongTermDebt", "SecuredLongTermDebt", "LongTermLoansPayable", "LongTermLineOfCredit", "OtherLongTermDebtNoncurrent")
LEASED = {"LongTermDebtAndCapitalLeaseObligations", "LongTermDebtAndCapitalLeaseObligationsCurrent", "LongTermDebtAndCapitalLeaseObligationsIncludingCurrentMaturities", "DebtAndCapitalLeaseObligations"}
TOTALS = ("DebtLongtermAndShorttermCombinedAmount", "DebtAndCapitalLeaseObligations", "LongTermDebtAndCapitalLeaseObligationsIncludingCurrentMaturities")
SHARES = ("CommonStockSharesOutstanding", "CommonStockSharesIssued", "TreasuryStockCommonShares", "TreasuryStockShares", "EntityCommonStockSharesOutstanding")
HELD = ("AssetsOfDisposalGroupIncludingDiscontinuedOperation", "AssetsOfDisposalGroupIncludingDiscontinuedOperationCurrent", "DisposalGroupIncludingDiscontinuedOperationAssetsCurrent")
CASH = ("CashAndCashEquivalentsAtCarryingValue", "Cash")
GOODS = ("InventoryNet", "InventoryNetOfAllowancesCustomerAdvancesAndProgressBillings", "InventoryFinishedGoodsNetOfReserves")
STOCKS = {*DUE_LONG, *SHORT, *LATER, *TOTALS, *SHARES, "LongTermDebt", "DebtCurrent", "NotesPayable", "SeniorNotes", "Assets", "Liabilities", "StockholdersEquity", "FinanceLeaseLiability", "FinanceLeaseLiabilityCurrent",
          "FinanceLeaseLiabilityNoncurrent", "CapitalLeaseObligations", "CapitalLeaseObligationsCurrent", "CapitalLeaseObligationsNoncurrent", *HELD, *CASH, *GOODS, LAND, "AssetsCurrent", "LiabilitiesCurrent", "SecuredDebt"}
OWED = {*DUE_LONG, *SHORT, *LATER, *TOTALS, "LongTermDebt", "DebtCurrent", "NotesPayable", "OtherNotesPayable", "SeniorNotes", "SecuredDebt", "UnsecuredDebt", "LineOfCredit",
        "LoansPayable", "OtherBorrowings", "ConvertibleDebt", "CollateralizedFinancings", "JuniorSubordinatedDebentureOwedToUnconsolidatedSubsidiaryTrust",
        "JuniorSubordinatedNotes", "SubordinatedDebt", "SubordinatedLongTermDebt", "SubordinatedShortTermDebt", "MediumTermNotes"}      # names of debt on a balance sheet, whatever its label
NON_DEBT_TAGS = {"OperatingLeaseLiability", "OperatingLeaseLiabilityCurrent", "OperatingLeaseLiabilityNoncurrent", "FinanceLeaseLiability", "FinanceLeaseLiabilityCurrent",
                 "FinanceLeaseLiabilityNoncurrent", "CapitalLeaseObligations", "CapitalLeaseObligationsCurrent", "CapitalLeaseObligationsNoncurrent", "BankOverdrafts",
                 "ServicingLiability", "AccountsPayableCurrent", "AccountsPayableCurrentAndNoncurrent", "AccruedLiabilitiesCurrent", "AccruedLiabilitiesCurrentAndNoncurrent",
                 "ContractWithCustomerLiability", "ContractWithCustomerLiabilityCurrent", "ContractWithCustomerLiabilityNoncurrent", "DeferredRevenueCurrent",
                 "DeferredRevenueNoncurrent", "InterestPayableCurrent", "InterestPayableCurrentAndNoncurrent", "DividendsPayableCurrent", "DividendsPayableCurrentAndNoncurrent",
                 "SecurityDepositLiability", "CustomerDepositsCurrent", "DerivativeLiabilities", "Deposits"}
DUPLICATE_ENTITY_AXES = ("dei_LegalEntityAxis", "srt_ConsolidatedEntitiesAxis", "us-gaap_ConsolidationItemsAxis")
INVENTORY = re.compile(r"^Inventor(y|ies)(Net|Gross|FinishedGoods\w*|RealEstate\w*|Noncurrent\w*|LIFO\w*|\w*Net\w*)?$")
COVER = 100                             # days after the period that the share count on the cover of its filing may be of


_pace, _last = threading.Lock(), [0.0]


CUT = "SEC EDGAR sent only part of a page."


def _paced(url):
    """One page of a filing; the SEC asks for fewer than ten requests a second. Each caller takes the next place in line, 0.13 s after the one before, and waits for it outside the
    lock: a sleep that lasts longer than asked, as on Windows, then delays one page and not all that follow."""
    with _pace:
        at = _last[0] = max(time.monotonic(), _last[0] + 0.13)
    while (wait := at - time.monotonic()) > 0:
        time.sleep(wait)
    page = sec_events._get(url, timeout=PAGE_WAIT)
    if not re.search(r"</html>\s*(?:</text>\s*</document>\s*)?$", page[-400:], re.I):       # answered with 200, but not to its end: the lines below the cut would be missing in silence
        raise C.CompositeError(CUT, kind="upstream")
    return page


def _d(s):
    return dt.date.fromisoformat(s)


def _gap(a, b):
    return (_d(a) - _d(b)).days


def add(a, b):
    return None if a is None or b is None else a + b


def same(a, b, tol=SAME):
    return a is not None and b is not None and abs(a - b) <= tol * max(abs(a), abs(b))


def trim(facts, since):
    """The lines used here out of the SEC's company facts: {"filings": {accession: [filed, form]}, "rows": {tag: [[start, end, value, accession]]}, "stock": does any
    filing since then name an inventory?}"""
    filings, rows, stock = {}, {}, False
    for tax in ("us-gaap", "dei"):
        for tag, line in ((facts.get("facts") or {}).get(tax) or {}).items():
            holds = bool(INVENTORY.match(tag))
            if not holds and tag not in FLOWS and tag not in STOCKS:
                continue
            for unit, got in (line.get("units") or {}).items():
                if unit not in ("USD", "shares") and (tag, unit) != (EPS_KEPT, "USD/shares"):
                    continue
                for r in got:
                    form = str(r.get("form") or "")
                    v = C.num(r.get("val"))
                    if v is None or str(r.get("end") or "") < since or form.split("/")[0] not in FORMS or not r.get("accn"):
                        continue
                    if holds:
                        stock = stock or v > 0
                        if tag not in STOCKS:
                            continue
                    filings[r["accn"]] = [str(r.get("filed") or ""), form]
                    rows.setdefault(tag, []).append([str(r.get("start") or ""), r["end"], v, r["accn"]])
    return {"filings": filings, "rows": rows, "stock": stock}


def _facts(cik):
    """The SEC's company facts of one registrant, asked for once in a view: load() and per_share_abroad() read different lines of them."""
    ahead, url = filing_pages.AHEAD.get(), FACTS.format(cik=cik)

    def fetch():
        return sec_events._get(url, parse="json", timeout=FACTS_WAIT)
    return ahead.once(url, fetch) if ahead else fetch()


def load(sym):
    """Filed of this company, or None when the SEC knows no such company. Raises when it did not answer."""
    cik = sec_events.cik_for(sym)
    if not cik:
        return None

    def run():
        since = f"{C._today().year - YEARS_BACK}-01-01"
        out = {"filings": {}, "rows": {}, "stock": False, "cik": cik, "of": {}}
        for c in (PREDECESSOR.get(cik), cik):
            if not c:
                continue
            try:
                part = trim(_facts(c) or {}, since)
            except C.CompositeError as e:
                if getattr(e, "http_status", None) == 404 or C.kind_of(e) == "not_covered":
                    continue
                raise
            out["filings"] |= part["filings"]
            if c != cik:
                out["of"] = dict.fromkeys(part["filings"], c)
            out["stock"] = out["stock"] or part["stock"]
            for tag, got in part["rows"].items():
                out["rows"].setdefault(tag, []).extend(got)
        return out
    got = C.cached_disk(C.disk_name("filedlines11_", sym), TTL, run)
    return Filed(got) if got.get("filings") else None


def per_share_abroad(sym, currency):
    """{(day a period ends, "annual" or "quarter"): (diluted EPS, average diluted shares, day filed)} of a filer of 20-Fs, 40-Fs and 6-Ks, in the currency of its statements: Yahoo Finance gives
    neither. Per ordinary share, as filed. {} for a company the SEC does not know."""
    cik = sec_events.cik_for(sym)
    if not cik:
        return {}

    def run():
        try:
            facts = (_facts(cik) or {}).get("facts") or {}
        except C.CompositeError as e:
            if getattr(e, "http_status", None) == 404 or C.kind_of(e) == "not_covered":
                return []
            raise
        got = {}
        for at, tags in (("eps", (("ifrs-full", "DilutedEarningsLossPerShare"), ("us-gaap", "EarningsPerShareDiluted"))), ("n", (("ifrs-full", "AdjustedWeightedAverageShares"), ("us-gaap", "WeightedAverageNumberOfDilutedSharesOutstanding")))):
            for tax, tag in tags:
                for r in sorted((((facts.get(tax) or {}).get(tag) or {}).get("units") or {}).get(f"{currency}/shares" if at == "eps" else "shares") or [], key=lambda r: str(r.get("filed") or "")):
                    v = C.num(r.get("val"))
                    days = _gap(r["end"], r["start"]) + 1 if r.get("start") and r.get("end") else 0
                    span = "annual" if 335 <= days <= 385 else "quarter" if 60 <= days <= 120 else None
                    if v is not None and span:
                        got.setdefault((r["end"], span), {})[at] = v
                        got[(r["end"], span)]["filed"] = str(r.get("filed") or "")
        return [[*k, v["eps"], v["n"], v["filed"]] for k, v in got.items() if "eps" in v and "n" in v]
    return {(end, span): (eps, n, filed) for end, span, eps, n, filed in C.cached_disk(C.disk_name(f"pershare1_{currency}_", sym), TTL, run)}


def older(sym, tags):
    """rows() of the company that filed before the present registrant (a new holding company), [] for any other."""
    if sec_events.cik_for(sym) not in PREDECESSOR:
        return []
    got = load(sym)
    return got.rows(tags) if got else []


def whole_counts(sym, rows):
    """valuation._sec_rows of a share count, with those filed in millions or thousands put in shares: some filers leave the scale out."""
    if not any(0 < r["value"] < 1e5 for r in rows):
        return rows
    got = load(sym)
    count = next((n for e in sorted(got.own, reverse=True) if (n := got.shares(e)[0])), None) if got else None
    scale = next((k for r in reversed(rows) if 0 < r["value"] < 1e5 for k in (1e3, 1e6) if count and 0.5 < r["value"] * k / count < 2), None)
    return [r | {"value": r["value"] * scale} if scale and 0 < r["value"] < 1e5 else r for r in rows]


class Report:
    """One filing: its balances {tag: {day: value}} and its flows {tag: {(start, end): value}}."""
    __slots__ = ("accn", "filed", "form", "end", "stocks", "flows", "_ends", "book")

    def __init__(self, accn, filed, form):
        self.accn, self.filed, self.form, self.end, self.stocks, self.flows, self._ends, self.book = accn, filed, form, "", {}, {}, None, None

    @property
    def yearly(self):
        return not self.form.startswith("10-Q")

    def stock(self, end, *tags):
        """The first of these balance lines the filing gives for the day."""
        return next((v for t in tags if (v := self.stocks.get(t, {}).get(end)) is not None), None)

    def flow(self, span, *tags):
        """The first of these flow lines the filing gives for exactly this span."""
        return next((v for t in tags if (v := self.flows.get(t, {}).get(span)) is not None), None)

    def spans(self, end):
        """The periods to `end` it gives a figure for, longest first."""
        if self._ends is None:
            self._ends = {}
            for s in sorted({s for of in self.flows.values() for s in of}):
                self._ends.setdefault(s[1], []).append(s)
        return self._ends.get(end, [])

    # ---- lines
    def revenues(self, span):
        """Every figure that may be the revenue of the period: companies tag parts of it with the same names."""
        return [v for t in REVENUE if (v := self.flows.get(t, {}).get(span)) is not None]

    def da(self, span, raw=False):
        """All depreciation and amortization of the period, or None where the filing gives only a part of it. raw: with that of a business sold."""
        out = self.book.worn(self).get(span) if self.book and self.book.paged(self) else self.da_tagged(span)
        sold = self.flow(span, *DA_SOLD)
        if not raw and self.mixed(span):            # depreciation of the business sold is in it too: only the filing's own line for that takes it out
            return out - sold if out is not None and sold and 0 < sold < out else None
        return out

    def da_tagged(self, span):
        """The same by the names of the lines alone, which do not say whether one stands in the cash flow statement or in a note."""
        total = max((v for t in DA_TOTAL if (v := self.flow(span, t)) is not None), default=None)
        dep, amort = self.flow(span, *DEPRECIATION), self.flow(span, *AMORTIZATION)
        rest = self.flow(span, DA_REST)
        whole = total if rest is None or (total or 0.0) >= rest else rest
        if whole is None:
            return self.book.worn(self).get(span) if self.book and None in (dep, amort) else add(dep, amort)        # one of the two alone: the statement itself says
        if amort and (whole < amort or (dep is not None and abs(whole - dep) < abs(whole - dep - amort) and same(whole, dep, 0.02)) or (whole == rest and dep is not None and whole < 0.98 * (dep + amort))):
            return whole + amort        # the line leaves the amortization of acquired intangibles to a line of its own
        return None if dep is not None and whole < 0.98 * dep else whole            # None: a part of the company

    def mixed(self, span):
        """Do the cash flows of the period hold a business that its revenue leaves out, and do not tell it apart?"""
        gone, revenue = self.flow(span, *NI_SOLD), self.revenues(span)
        return bool(gone and revenue) and abs(gone) > SOLD * abs(max(revenue)) and self.flow(span, OCF_KEPT) is None and self.flow(span, OCF_SOLD) is None

    def ebit(self, span):
        """Profit before tax + interest expense."""
        pretax = self.flow(span, *PRETAX)
        if pretax is None and None not in (parts := [self.flow(span, t) for t in PRETAX_PARTS]):
            pretax = sum(parts)
        cost = self.interest(span)
        return None if pretax is None or cost is None else pretax + cost

    def interest(self, span):
        """Interest expense, before interest earned."""
        tag, other, _net = self.book.interest_line() if self.book else (None, INTEREST, False)
        v = self.flow(span, tag) if tag else None
        v = self.flow(span, *other) if v is None else v
        if v is None and self.book and not self.flows.get(NET_INTEREST) and self.book.named("interest", self):
            v = self.book.earned(self).get("interest", {}).get(span)
        return None if v is None else abs(v)

    def ebit_core(self, span):
        """ebit() without gains and losses on investments, for a company that gives them a line of their own: Berkshire's profit moves with the prices of its shares."""
        gains = self.flow(span, GAINS)
        return None if gains is None else add(self.ebit(span), -gains)

    def ebit_net(self, span):
        """Profit before tax and net interest, for a company that gives no interest expense but what is left of it after interest earned."""
        pretax, net = self.flow(span, *PRETAX), self.flow(span, NET_INTEREST)
        return None if None in (pretax, net) else pretax - net

    def cost(self, span):
        """Cost of what was sold, None where the filing has no such line for all revenue."""
        v = self.flow(span, COST)
        return v if v is not None else self.book.earned(self).get("cost", {}).get(span) if self.book and self.book.named("cost", self) else None

    def ocf(self, span, raw=False):
        """Operating cash flow of the business that revenue is of: without one sold, None where the filing does not tell it apart. raw: with it."""
        if raw:
            return self.flow(span, OCF)
        whole, kept, sold = self.flow(span, OCF), self.flow(span, OCF_KEPT), self.flow(span, OCF_SOLD)
        if kept is not None:
            return kept
        return None if whole is None or self.mixed(span) else whole - (sold or 0.0)

    def ni_kept(self, span):
        """Net income of the shareholders without that of a business sold."""
        ni = self.flow(span, "NetIncomeLoss")
        return None if ni is None else ni - (self.flow(span, *NI_SOLD) or 0.0)

    def capex(self, span):
        v = self.flow(span, *CAPEX, *(() if self.stocks.get(LAND) else (CAPEX_OTHER,)))
        return None if v is None or v < 0 else v

    def line(self, name, span, raw=False):
        if name == "da":
            return self.da(span, raw)
        if name == "ebit":
            return self.ebit(span)
        if name == "ocf":
            return self.ocf(span, raw)
        if name == "ocf_whole":
            return self.flow(span, OCF, OCF_KEPT)
        if name == "ni_kept":
            return self.ni_kept(span)
        if name in ("interest", "ebit_core", "ebit_net", "cost"):
            return getattr(self, name)(span)
        if name == "fcf":
            return None if None in (got := (self.ocf(span, raw), self.capex(span))) else got[0] - got[1]
        if name == "capex":
            return self.capex(span)
        if name == "ni_sold":
            return self.flow(span, *NI_SOLD)
        return self.flow(span, {"operating_income": "OperatingIncomeLoss", "ni": "NetIncomeLoss"}[name])

    def debt(self, end):
        return debt_of({t: of[end] for t, of in self.stocks.items() if end in of})


def debt_of(t):
    """(debt, does it hold finance leases?, why not) of one balance sheet from its own lines {tag: value}: (None, False, why) where they leave it open."""
    get = t.get
    later_tag, due_tag = (next((n for n in names if get(n) is not None), None) for names in (LATER, DUE_LONG))
    later, part, whole, given = get(later_tag), get(due_tag), get("LongTermDebt"), get("DebtCurrent")
    paper = [get(n) for n in SHORT[1:] if get(n) is not None]
    short = get("ShortTermBorrowings") if get("ShortTermBorrowings") is not None else sum(paper) if paper else None
    if short and same(short, part, 0.001):
        short = 0.0                     # one amount on both lines
    if given is None and part and short and part <= short <= 1.05 * part and get("CommercialPaper") is None:
        if later is not None and same(get(TOTALS[0]), later + short, 0.001):
            return get(TOTALS[0]), False, None          # the total of the filing settles it: it does
        return None, False, "it does not say whether its short-term debt holds the current part of the long-term debt"
    lines = None if part is None and short is None else (part or 0.0) + (short or 0.0)
    combined = next((get(n) for n in TOTALS if get(n) is not None), None)
    if given is None:
        due = lines
    elif lines is None or same(given, lines, NEAR) or (given >= (part or 0.0) + (short or 0.0) and (part is None or short is None)) or (part and short and part < short and same(given, short, NEAR)):
        due = given                     # the total of what is due; the filing may name only one of its parts, or hold the current portion in its short-term line
    else:                               # the two contradict one another: the total of the filing can settle it
        due = next((x for x in (given, lines) if later is not None and any(same(later + x, y, NEAR / 2) for y in (combined, whole) if y and not same(later, y, 0.001))), None)
        if due is None:
            return None, False, "its lines for the debt due within a year contradict one another"
    if later is None:
        if whole is not None:
            if part and whole < part * 0.98:
                return None, False, NO_LONG
            if part and combined is None:
                return None, False, "it does not say whether its long-term debt holds the part due within a year"
            return whole + (short if short is not None else max(0.0, given - (part or 0.0)) if given is not None and part is not None else 0.0), False, None
        if combined is not None:
            return combined, "DebtLongtermAndShorttermCombinedAmount" not in t, None
        return None, False, NO_LONG if due else "it names no debt line"
    if due is None and whole is not None and whole > later:
        due = whole - later
    total = later + (due or 0.0)
    leases = get("FinanceLeaseLiability") if get("FinanceLeaseLiability") is not None else add(get("FinanceLeaseLiabilityCurrent"), get("FinanceLeaseLiabilityNoncurrent"))
    if leases is None:
        leases = get("CapitalLeaseObligations") if get("CapitalLeaseObligations") is not None else add(get("CapitalLeaseObligationsCurrent"), get("CapitalLeaseObligationsNoncurrent"))
    if not {later_tag, due_tag} & LEASED and not (leases and "DebtLongtermAndShorttermCombinedAmount" not in t and same(combined, total, 0.001)):
        if same(later, whole, 0.001) and (part or short) and not (part is not None and same(later + part, whole, 1e-6)):
            if same(combined, total, 0.001):        # the total of the filing settles it
                return total, False, None
            return None, False, "it gives one figure for all long-term debt and for the part due after a year"
        return total, False, None
    # finance leases stand in the debt of the balance sheet. Subtract them only when the filing's own ex-lease debt reconciles exactly
    if not {later_tag, due_tag} & LEASED:
        return total - leases, False, None
    if whole is not None and leases:
        for y, free in ((total, whole), *((total, whole + x) for x in (short or 0.0, *paper)), (combined, whole + (short or 0.0)), (combined, whole)):
            if same(free + leases, y, 0.005):
                return free, False, None
    return total, True, None


NO_LONG = "it names no long-term debt"
OPEN = "the debt on its balance sheet could not be told from its other liabilities"
WHOLE = {"Assets": "Total assets", "Liabilities": "Total liabilities", "LiabilitiesAndStockholdersEquity": "Total liabilities and equity",        # the totals of a balance sheet, whatever their label
         "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest": "Total equity"}
MONEY = re.compile(r"\b(debt|indebtedness|borrowings?|notes? (?:and loans? )?payable|commercial paper|loans? (?:and notes? )?payable|(?:senior|convertible|exchangeable|subordinated|secured|unsecured) (?:\w+ )?notes?|term loans?|debentures?|mortgages?|credit facilit(?:y|ies)|bank loans?|lines? of credit|term notes?|bonds?|secur(?:ed|itized) (?:financing|debt|borrowings?)|collateralized (?:loan|debt) obligations?)\b", re.I)
NOT_MONEY = re.compile(r"accounts|overdraft|trade|accrued|interest payable|securities (?:sold|loaned|borrowed)|(?:marketable|equity|debt) securities|operating lease|deferred|derivative|definition|servicing|variable interest|\bvie\b", re.I)
SECURITIZED_RECV = re.compile(r"securit\w*.*receivable|receivable.*securit", re.I)


def _excluded(label):
    """Is a balance-sheet line explicitly excluded from debt? Excludes asset-side receivables while allowing receivables securitization borrowings."""
    return bool(NOT_MONEY.search(label) or (re.search(r"receivable", label, re.I) and not SECURITIZED_RECV.search(label)))

PLEDGED = re.compile(r"repurchase agreements|sold under agreements|secured financing|issued by securitization|securitized debt|participations issued", re.I)


def _figure(text):
    return C.num(re.sub(r"[$,\s)]", "", text).replace("(", "-")) if re.search(r"\d", text) else None


def sheet(page):
    """A statement as the SEC shows it for a filing: {"title", "columns": [(months or 0, day)], "rows": [(label, tag, [value, in units])]}, or None. The tag tells a line
    of the taxonomy (us-gaap_...) from one under a name of the company's own, which the company facts leave out."""
    def text(x):
        return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", x))).strip()
    parts = re.findall(r"<tr.*?</tr>", page, re.S)
    heads = [[(int((re.search(r'colspan="(\d+)"', a) or [0, 1])[1]), text(c)) for a, c in re.findall(r"<th([^>]*)>(.*?)</th>", r, re.S)] for r in parts[:2]]
    if not heads or not heads[0]:
        return None
    title, over, columns, at = heads[0][0][1], [t for n, t in heads[0][1:] for _ in range(n)], [], 0
    for n, t in heads[1] if len(heads) > 1 and heads[1] else heads[0][1:]:          # a column of footnotes stands under the day of the figures it goes with
        m = re.match(r"(\w{3})\w*\.? (\d{1,2}), (\d{4})", t)
        span = re.match(r"(\d+) Months? Ended", over[at]) if at < len(over) else None
        at += n
        columns.append((int(span[1]) if span else 0, dt.datetime.strptime(" ".join(m.groups()), "%b %d %Y").date().isoformat()) if m else None)
    units = re.search(r"\$ in (Billions|Millions|Thousands)", title) or re.search(r"(?<!shares) in (Billions|Millions|Thousands)", title)     # Berkshire: "€ in Millions, $ in Millions, ¥ in Billions"
    scale = {"Billions": 1e9, "Millions": 1e6, "Thousands": 1e3}[units[1]] if units else 1.0
    rows = []
    for r in parts:
        cells = [c for a, c in re.findall(r"<td([^>]*)>(.*?)</td>", r, re.S) if not re.search(r'class="(?:th|fn)"', a)]
        tag = re.search(r"defref_([\w-]+)", cells[0]) if len(cells) >= 2 else None        # the explanations under the statement have none
        if tag:
            rows.append([text(cells[0]), tag[1], [None if (v := _figure(text(c))) is None else v * scale for c in cells[1:]]])
    return {"title": title, "columns": columns, "rows": rows}


PAGES = {"cover": re.compile(r"cover|document and entity", re.I), "income": re.compile(r"^(?!.*(?:cash flow|equity|deficit|capital|financial (?:position|condition)|statements? of (?:other |consolidated )?comprehensive)).*(?:statements? of|results of|income statement).*", re.I), "balance": re.compile(r"balance sheet|financial (?:position|condition)", re.I), "cash": re.compile(r"cash flow", re.I)}
WORN = re.compile(r"depreciation|amorti[sz]ation|depletion", re.I)          # and of what it is no depreciation:
NOT_WORN = re.compile(r"\b(?:debt|discounts?|premiums?|financing|issuance|securities|investments?|stock|share-based|compensation|contracts?|commissions?|acquisition costs?|deferred|leases?|benefits?|right-of-use|content|"
                      r"film|nuclear|programming|pension|actuarial|inventor(?:y|ies)|step-up)\b", re.I)

JOINED = re.compile(r"^(?!.*market).*(?:intangibles?(?: assets)?,? and\b|and (?:other )?intangible|depreciation)", re.I)       # on a line that NOT_WORN leaves out


def worn(page):
    """{(months, day): depreciation and amortization} of a cash flow statement: its lines before the operating total. {} where a part of it stands on one line with something else:
    the rest alone is no figure (Broadcom 2022: 4,455 for intangible and right-of-use assets, 529 of depreciation)."""
    rows = []
    for label, _, values in page["rows"]:
        if re.match(r"(total )?(net )?cash (flows? )?(provided|used|from|generated|\(used).*operati", label, re.I) and any(v is not None for v in values):
            break
        name = re.sub(r"\([^)]*(?:\)|$)", "", label)          # what a bracket includes or leaves out is not the line
        if not WORN.search(name) or (re.search("impairment", name, re.I) and not re.match(r"(?:total )?(?:depreciation|depletion|amorti[sz]ation of [^,]*, depreciation)", name, re.I)):
            continue
        if not NOT_WORN.search(name):
            rows.append(values)
        elif JOINED.search(name) and any(values):
            return {}
    out = {}
    for i, c in enumerate(page["columns"]):
        got = [v[i] for v in rows if i < len(v) and v[i] is not None and v[i] >= 0]        # one with a minus is income spread over years (Ford)
        if c and got:
            out[c] = sum(got)
    return out


SOLD_FOR = re.compile(r"^(?:total |other )?costs? of (?:goods|products?|equipment|sales|services?|(?:net )?revenues?)\b", re.I)
RUNNING = re.compile(r"selling|general|administrative|research|development|marketing|advertising|depreciation|amorti[sz]ation|restructuring|impairment|separation|acquisition|litigation|abandonment|"
                     r"other (?:operating )?(?:income|expense|\()|in-process", re.I)


FINANCING = re.compile(r"(?:credit|financ(?:e|ial|ing))\b.*\binterest,? .*expenses?|interest expense of financ|financial services (?:provision|.*expense)|"
                       r"^interest and other borrowing expense|^depreciation and other expenses|^provision for losses on receivables", re.I)         # what a finance arm costs, on lines of their own
WHOLE_COST = re.compile(r"(?:total )?costs? (?:of (?:sales|(?:goods|products?) sold)|applicable to sales)\b", re.I)


def financing(page):
    """The part of revenue that the costs of a finance arm take which the income statement gives apart from the cost of sales, nil without one (Ford 2024: 11,052 of Ford Credit beside 158,434).
    Lines that stand once more by part of the business count once."""
    rows = [(n, v[0]) for n, _, v in page.get("rows", ()) if v and v[0]]
    lines = {n: abs(v) for n, v in reversed(rows) if FINANCING.search(n)}
    revenue = max((v for n, v in rows if re.search(r"revenue|sales", n, re.I) and not re.search("cost", n, re.I)), default=None)
    return sum(lines.values()) / revenue if revenue else 0.0


def earned(page):
    """{"interest": {(months, day): v}, "cost": {...}} of an income statement by its labels. The cost of what was sold may stand by product and service under the statement: it
    counts only when it is all that the other running costs leave of the total."""
    cut = next((i for i, (_, tag, _v) in enumerate(page["rows"]) if tag.endswith("Axis")), len(page["rows"]))
    main, parts = page["rows"][:cut], page["rows"][cut:]
    out = {"interest": {}, "cost": {}}
    head = next((i for i, (n, _, v) in enumerate(main) if re.search(r"costs? and (?:operating )?expenses|operating (?:costs|expenses)", n, re.I) and v[:1] == [None]), 0)
    head = head or next((i for i, (n, _, _v) in enumerate(main) if re.match(r"(?:total )?(?:net )?(?:operating )?(?:sales|revenues?)", n, re.I)), 0)
    last = next((i for i, (n, _, v) in enumerate(main) if i > head and re.match(r"total (?:operating )?costs?|total (?:operating )?expenses", n, re.I) and v[:1] != [None]), None)
    for i, c in enumerate(page["columns"]):
        def of(v, i=i):
            return v[i] if i < len(v) else None
        got = next((v for n, _, v in main if re.match(r"interest (?:and other financial charges|expense)(?!.*(?:income|net))", n, re.I) and of(v) is not None), None)
        if c and got:
            out["interest"][c] = abs(of(got))
        if c is None or last is None:
            continue
        lines = [(n, of(v)) for n, _, v in main[head:last] if of(v) is not None and not re.match(r"total |revenues?$", n, re.I)]
        found = [v for n, v in lines if SOLD_FOR.match(n)] + [of(v) for n, _, v in parts if SOLD_FOR.match(n) and of(v) is not None]
        rest = [(n, v) for n, v in lines if not SOLD_FOR.match(n)]
        total = of(main[last][2])
        if found and total and all(RUNNING.search(n) for n, _ in rest) and same(sum(found) + sum(v for _, v in rest), total, 0.002):
            out["cost"][c] = abs(sum(found))
    return out


def owed(label):
    """Is a line of the liabilities one of debt?"""
    return bool(MONEY.search(label) and not _excluded(label))


def _sums(part):
    """The lines without those that repeat the sum of two or more right before them, under any name ("Debt, net" at W. P. Carey). What makes a sum of debt is debt (GATX: "Recourse")."""
    out = []
    for n, v in part:
        run, at = 0.0, None
        for i, k in enumerate(reversed([k for k, x in enumerate(out) if x[1] is not None])):
            run += out[k][1]
            if v is not None and i and abs(v - run) <= 2e-4 * abs(v):
                at = k
                break
        if at is None:
            out.append((n, v))
        elif owed(n):
            has_lease = any(re.search(r"lease", m, re.I) for m, x in out[at:] if x is not None)
            out[at:] = [(f"{n} (lease)" if has_lease and not re.search(r"lease", n, re.I) else n, v)]
    return out


def _headed(rows):
    """Tag child lines under debt headings: (1) labels repeating under 2+ debt headings (Caterpillar 2019), and
    (2) child lines between a debt heading (v is None) and a matching debt subtotal whose value equals their sum (Kinder Morgan).
    Returns (rows, poisoned): poisoned is True when a verified debt subtotal bundles a nonzero excluded child (fail closed)."""
    under, head, seen = {}, None, []
    for n, v in rows:
        if v is None:
            head, seen = n if owed(n) else None, []
        elif head:
            seen.append(n)
            under.setdefault(n, []).append((head, len(seen)))
    twice = {n for n, at in under.items() if len({h for h, _ in at}) > 1 and len({i for _, i in at}) == 1 and not owed(n)}
    block, poisoned, start = set(), False, None
    for i, (n, v) in enumerate(rows):
        if v is None:
            start = i + 1 if owed(n) else None
        elif start is not None:
            if re.match(r"^total (?:current |non-?current |long[- ]term )?liabilities\b", n.strip(), re.I):
                start = None
            elif owed(n) and i > start:
                kids = [(k, rows[k][1]) for k in range(start, i) if rows[k][1] is not None]
                run = sum(x for _, x in kids)
                if kids and any(x != 0 for _, x in kids) and abs(v - run) <= max(2e-4 * abs(v), 1e-6):
                    if any(_excluded(rows[k][0]) and x != 0 for k, x in kids):
                        poisoned = True
                    else:
                        block.update(k for k, _ in kids if not owed(rows[k][0]))
                    start = None
    out, head = [], None
    for i, (n, v) in enumerate(rows):
        head = head if v is not None else n if owed(n) else None
        out.append((f"{n} (debt)" if v is not None and (i in block or (head and n in twice)) else n, v))
    return out, poisoned


def _owing(rows):
    """([(lines of debt, the other lines)], total) of the liabilities of a balance sheet, ([], None) where it does not say where they begin and end. One reading after another:
    as they stand down to their total (enough where each has a figure), with the lines further down, and without the sums among them."""
    first = next((i for i, (n, _) in enumerate(rows) if re.match(r"total assets", n, re.I)), None)
    last = next((i for i, (n, v) in enumerate(rows) if v is not None and re.match(r"total liabilities$", n.strip(), re.I)), None)
    end = next((i for i, (n, v) in enumerate(rows) if first is not None and i > first and v is not None and re.match(r"total liabilities.* and .*(?:equity|deficit|capital)", n, re.I)), None)
    total = None if last is None else rows[last][1]
    if first is not None and last is None:          # no line for all liabilities: sum current + noncurrent, else what equity leaves of both together
        last = next((i for i, (n, _) in enumerate(rows) if i > first and not re.match(r"liabilities", n, re.I) and re.search(r"\bredeemable|temporary equity|(?:hold|own)ers.{0,3} (?:equity|deficit)|^(?:total )?equity|preferred stock|common stock", n, re.I)), None)
        cur = next((v for n, v in rows[first:last] if v is not None and re.match(r"total current liabilities$", n.strip(), re.I)), None) if last else None
        noncur = next((v for n, v in rows[first:last] if v is not None and re.match(r"total (?:non-?current|long[- ]term) liabilities$", n.strip(), re.I)), None) if last else None
        if cur is not None and noncur is not None:
            total = cur + noncur
        elif end is not None:
            eq_i = next((i for i in range(end - 1, first, -1) if rows[i][1] is not None and re.match(r"total (?:.*(?:holders|owners).{0,3} )?\(?(?:equity|deficit)", rows[i][0], re.I)), None)
            if eq_i is not None:
                temp = sum(v for n, v in rows[last:eq_i] if v is not None and re.search(r"\bredeemable|temporary equity", n, re.I)) if last is not None else 0.0
                total = rows[end][1] - rows[eq_i][1] - temp
    if first is None or last is None or last <= first or total is None or total <= 0:
        return [], None
    rows, poisoned = _headed(rows)
    if poisoned:
        return [], None
    lines = lambda part: [(n, v) for n, v in part if not re.search(r"^total (?:current |non-?current |long[- ]term )?liabilities\b|^total (?:(?:short|long)[- ]term )?(?:debt|borrowings)\b(?! payable within)|\btotal$|^(?:current|non-?current|long[- ]term) liabilities$", n.strip(), re.I)]
    main, head = rows[first + 1:last], ""
    whole, more = {n for n, v in main if v is not None}, []
    scan_from = (end if end is not None and end > last else last) + 1
    for n, v in rows[scan_from:]:                    # lines told apart by party or part of the business stand once more under the statement
        head = n if v is None else head
        if v is not None and n not in whole and (re.search(r"liabilities", head, re.I) or owed(n)):
            more.append((n, v))
    main, part = lines(main), lines([*main, *more])
    pledged = any(v is not None and v > 0.3 * total and re.search(r"repurchase agreements|securities sold under", n, re.I) for n, v in part)
    split = lambda got: [[x for x in got if bool(owed(x[0]) or (pledged and PLEDGED.search(x[0]))) is debt] for debt in (True, False)]
    alone, money, other = split(main), *split(part)
    return [*([alone] if all(v is not None for _, v in alone[0]) else []), (money, other), split(_sums(part)), (_sums(money), _sums(other))], total


def debt_on_face(rows):
    """(debt, does it hold leases?) of a balance sheet read by its labels: the sum of its debt lines, which with the other liabilities must make the total. A line
    split by parts of the business has no figure of its own there: the debt is then what the other liabilities leave of the total. Nil when they make the total without a
    line of debt. (None, False) when it does not add up. A mortgage REIT borrows against its securities: those are its debt too."""
    money, debt = _lines_of_debt(rows)
    return debt, bool(debt) and any(re.search(r"lease", n, re.I) for n, _ in money)


def _lines_of_debt(rows):
    """(the lines of debt, their sum) of the first reading of _owing() that adds up, ([], None) without one."""
    readings, total = _owing(rows)
    for money, other in readings:
        said, left = sum(v for _, v in money if v is not None), total - sum(v for _, v in other if v is not None)
        if abs(left) <= 0.002 * total and not any(v for _, v in money):
            return money, 0.0
        if money and left > 0 and (same(said, left, 0.002) or all(v is None for _, v in money)):
            return money, said or left
    return [], None


class Filed:
    """The filings of one company, and the figures of a period out of the right ones."""

    def __init__(self, got):
        self.stock, self.cik, self.of = got.get("stock"), got.get("cik"), got.get("of") or {}
        self.reports = {a: Report(a, *f) for a, f in got["filings"].items()}
        for tag, rows in got["rows"].items():
            for start, end, v, accn in rows:
                r = self.reports[accn]
                if start:
                    r.flows.setdefault(tag, {})[(start, end)] = v
                else:
                    r.stocks.setdefault(tag, {})[end] = v
        self.at, self._named, self._worn, self._earned, self._debt = {}, {}, {}, {}, {}         # the page of a statement in the last filing; own_name() and named(); worn(); earned(); debt()
        self._basis = self._top = self._interest = self._part = None
        self._made = {}                 # versions() worked out already
        self._read = {}                 # {(statement, yearly?): the filings whose page was asked for}
        self.own = {}                   # {period end: the first filing for the period that ends on it}
        for r in sorted(self.reports.values(), key=lambda r: (r.filed, r.accn)):
            r.book = self
            r.end = max((e for t in ("Assets", "StockholdersEquity") for e in r.stocks.get(t, ())), default="")
            if r.end:
                self.own.setdefault(r.end, r)
        self.fiscal = sorted(e for e, r in self.own.items() if r.yearly)

    def part_cost(self):
        """What the cost of sales on the income statement leaves out: ("production", None) where it is that of goods bought for resale alone, as at a producer of oil and gas, whose costs of
        production stand on lines of their own (Occidental, Chevron; not a mine, which has them in it: Southern Copper, Freeport); ("finance", its part of revenue) for the costs of a finance
        arm; ("apart", None) for depreciation, where the line says so; else (None, 0.0)."""
        if self._part is None:
            year = self._last(True)
            page = (self.page(year, "income") if year and self.cik else None) or {}
            costs = [n for n, _, v in page.get("rows", ()) if WHOLE_COST.match(n)]
            if not costs and any(SEARCH in r.flows for _, r in sorted(self.own.items(), reverse=True)[:24]):
                self._part = "production", None
            elif part := financing(page):
                self._part = "finance", part
            else:
                self._part = ("apart", None) if any(re.search(r"(?:exclusive of|exclud\w+).*(?:depreciation|amorti[sz]ation|items shown separately)", n, re.I) for n in costs) else (None, 0.0)
        return self._part

    def eps_kept(self, end, revenue, quarter):
        """Diluted EPS of the business that goes on, of the fiscal year or quarter to `end`, from the latest filing with this revenue that has it in a column of its own."""
        for parts in self.versions(end, quarter):
            if len(parts) == 1 and self.told(parts, revenue) and (v := parts[0][0].flow(parts[0][1], EPS_KEPT)) is not None:
                return v
        return None

    def loans(self, end):
        """Loans less the allowance for losses as the balance sheet of the day has them, also under a name of the company's own (Wells Fargo)."""
        r = self.own.get(end)
        return next((v for label, v in (self._on_face(r, end) if r and self.cik else ()) if v and re.match(r"net loans|loans(?: and leases)?,? net\b(?! of (?:unearned|deferred|unamortized))", label, re.I)), None)

    # ---- balances
    def debt(self, end):
        """(debt, with leases?, why not) of the balance sheet of the day.
        For SEC filers (cik set), total debt is read face-first from the consolidated balance sheet with mandatory
        control-total verification against Total Liabilities; isolated companyfacts tags never override or fill a
        missing/unreconciled balance sheet (fail closed)."""
        if end in self._debt:
            return self._debt[end]
        out = self._debt_of(end)
        self._debt[end] = out
        return out

    def _debt_of(self, end):
        r = self.own.get(end) or min((x for x in self.reports.values() if end in x.stocks.get("Assets", ())), key=lambda x: x.filed, default=None)      # before its first report: a comparative
        if r is None:
            return None, False, "the filings have no balance sheet of that day"
        if not self.cik:
            return r.debt(end)
        page = self.page(r, "balance")
        if not page:
            return None, False, "its balance sheet could not be read at the SEC"
        at = next((i for i, c in enumerate(page["columns"]) if c and c[1] == end), None)
        if at is None:
            return None, False, "the balance sheet of that filing does not have a column for that day"
        raw_rows = self._face_rows(page, at)
        if not self._scale_ok(r, end, raw_rows):
            return None, False, "the scale of its balance sheet could not be confirmed against the filing"
        face = self._face_pairs(raw_rows)
        lines, seen = _lines_of_debt(face)
        if seen is None or self._below_face_debt(r, end, raw_rows, seen):
            return None, False, OPEN
        if seen == 0.0:          # no line of debt on the face: non-debt liabilities reconcile to Total Liabilities
            return 0.0, False, None
        leased = any(re.search(r"lease", n, re.I) for n, _ in lines) or self._leased(raw_rows)
        return self._unleased(r, end, seen, leased, lines, raw_rows)

    def _below_face_debt(self, r, end, raw_rows, seen):
        """Structural fail-closed floor: if any standard OWED-tagged face balance-sheet debt line/subtotal (or
        3-way disjoint short-term + current-maturities + noncurrent face debt combination) materially exceeds `seen`,
        fail closed rather than emit partial debt."""
        started, tl = False, None
        all_v, debt_cur_v, short_v, due_v, noncur_v = [], [], [], [], []
        short_tags = {"ShortTermBorrowings", "CommercialPaper", "ShortTermBankLoansAndNotesPayable",
                      "ShortTermNonBankLoansAndNotesPayable", "OtherShortTermBorrowings",
                      "TransfersAccountedForAsSecuredBorrowingsAssociatedLiabilitiesCarryingAmount"}
        due_tags = {"LongTermDebtCurrent", "LongTermDebtAndCapitalLeaseObligationsCurrent"}
        noncur_tags = {"LongTermDebtNoncurrent", "LongTermDebtAndCapitalLeaseObligations"}
        for label, tag, v in raw_rows:
            short = tag.removeprefix("us-gaap_")
            if not started:
                if short == "Assets" or re.match(r"total assets", label, re.I):
                    started = True
                continue
            if v is None:
                continue
            if tl is None and (short == "Liabilities" or re.match(r"total liabilities$", label.strip(), re.I)):
                tl = v
            if v <= 0 or short not in OWED or short in NON_DEBT_TAGS or "VariableInterestEntityLiabilities" in short or _excluded(label):
                continue
            all_v.append(v)
            if short == "DebtCurrent":
                debt_cur_v.append(v)
            elif short in short_tags:
                short_v.append(v)
            elif short in due_tags:
                due_v.append(v)
            elif short in noncur_tags:
                noncur_v.append(v)
        if not all_v:
            return False
        tl = tl or r.stock(end, "Liabilities") or 0.0
        floor_gap = max(5e6, 0.01 * tl) if tl > 0 else 5e6
        cur_floor = max(max(debt_cur_v, default=0.0), max(short_v, default=0.0) + max(due_v, default=0.0))
        need = max(max(all_v), cur_floor + max(noncur_v, default=0.0))
        return need > seen * 1.015 and (need - seen) > floor_gap

    def _scale_ok(self, r, end, raw_rows):
        """Verify the HTML balance sheet scale matches XBRL Liabilities/StockholdersEquity when present on the filing."""
        for tag in ("Liabilities", "StockholdersEquity"):
            xbrl = r.stock(end, tag)
            if xbrl is None or xbrl == 0:
                continue
            face_val = next((v for _, t, v in raw_rows if t.removeprefix("us-gaap_") == tag and v is not None), None)
            if face_val is not None and not same(face_val, xbrl, 0.01):
                return False
        return True

    def _unleased(self, r, end, debt, leased, lines, raw_rows):
        """When debt lines on the balance sheet bundle finance/capital leases, subtract disclosed finance/capital leases
        only when the filing's own ex-lease debt tags reconcile cleanly to bundled - leases; otherwise keep bundled and mark."""
        if not leased:
            return debt, False, None
        leases = self.leases(end)
        if leases and 0 < leases < debt:
            of = {k: v[end] for k, v in r.stocks.items() if end in v}
            long = of.get("LongTermDebt")
            held = sum(v or 0.0 for n, v in lines if re.search(r"lease", n, re.I)) or debt
            base = [x for x in (long, of.get(TOTALS[0]),
                                *(add(of.get(due), x) for due in ("DebtCurrent", "LongTermDebtCurrent") for x in (long, of.get("LongTermDebtNoncurrent")))) if x]
            shorts = [v for s in SHORT if (v := of.get(s))]
            short_adds = [*shorts, *([sum(shorts)] if len(shorts) > 1 else [])]
            named = [*base, *(x + sv for x in base for sv in short_adds)]
            if any(same(target - leases, x, 0.005) for target in (held, debt) for x in named if target > leases):
                return debt - leases, False, None
        return debt, True, None

    def _leased(self, raw_rows):
        """Does a balance sheet debt line carry a LEASED taxonomy tag without a standalone finance/capital lease line on the face?"""
        if any((t.removeprefix("us-gaap_") in ("FinanceLeaseLiability", "FinanceLeaseLiabilityCurrent", "FinanceLeaseLiabilityNoncurrent",
                                               "CapitalLeaseObligations", "CapitalLeaseObligationsCurrent", "CapitalLeaseObligationsNoncurrent")
                or (re.search(r"(?:finance|capital) lease", n, re.I) and not MONEY.search(n))) and v for n, t, v in raw_rows):
            return False
        return any(t.removeprefix("us-gaap_") in LEASED and v and not re.match(r"total\b(?! debt payable within)", n, re.I) for n, t, v in raw_rows)

    def leases(self, end):
        """The finance or capital leases of the day, None where its filing does not tell them."""
        r = self.own.get(end) or min((x for x in self.reports.values() if end in x.stocks.get("Assets", ())), key=lambda x: x.filed, default=None)
        if r is None:
            return None
        for whole_t, cur_t, noncur_t in (("FinanceLeaseLiability", "FinanceLeaseLiabilityCurrent", "FinanceLeaseLiabilityNoncurrent"),
                                         ("CapitalLeaseObligations", "CapitalLeaseObligationsCurrent", "CapitalLeaseObligationsNoncurrent")):
            whole = r.stock(end, whole_t)
            if whole is not None:
                return whole
            parts = add(r.stock(end, cur_t), r.stock(end, noncur_t))
            if parts is not None:
                return parts
        return None

    def page(self, r, kind):
        """The balance sheet or cash flow statement of a filing as the SEC shows it, {} without one: for a line under a name of the company's own, which has no
        place in the company facts. A filing does not change, so it is asked for once."""
        self._more(r, kind)
        try:
            got = C.cached_disk(self._name(r, kind), lambda got: 400 * 86400 if got else 7 * 86400, lambda: self._find(r, kind, self.at.get((kind, r.yearly))))
        except C.CompositeError as e:
            C.partial_from(e, "a statement of a filing as filed (SEC EDGAR" + (" sent only part of it)" if str(e) == CUT else ")"))
            return {}
        if not got:
            return {}
        self.at[(kind, r.yearly)] = got["n"]
        return got | {"columns": [c and tuple(c) for c in got["columns"]]}      # keys further on: the saved copy has lists

    @staticmethod
    def _name(r, kind):
        """8: up to 7 (release 1.9 too) a page that came without its end was saved like a whole one, and the saved lines do not show it. Those copies are left unread."""
        return C.disk_name("sec_sheet8_", f"{r.accn}_{kind}")

    def _leaf(self, r, n):
        """Page n of a filing, None when it has none."""
        url = f"{sec_events.ARCHIVES}/data/{int(self.of.get(r.accn) or self.cik)}/{r.accn.replace('-', '')}/R{n}.htm"

        def fetch():
            try:
                return sheet(_paced(url))
            except C.CompositeError as e:
                if getattr(e, "http_status", None) == 404:
                    return None
                raise
        return filing_pages.once(url, fetch)

    def _find(self, r, kind, first):
        """The page of a statement in a filing, looked for around the place it has in another (first)."""
        for n in [1] if kind == "cover" else sorted(range(2, 13), key=lambda n: (first is not None and n != first, abs(n - (first or 2)), n)):
            got = self._leaf(r, n)
            if got and PAGES[kind].search(got["title"]) and not re.search(r"parenthetical", got["title"], re.I):
                return got | {"n": n}
        return {}

    def _more(self, r, kind):
        """Where one filing after the other is read for a statement, the rest of the periods shown will be too: their pages are fetched meanwhile, for a view that has the
        threads for it (filing_pages.AHEAD)."""
        ahead, read = filing_pages.AHEAD.get(), self._read.setdefault((kind, r.yearly), set())
        read.add(r.accn)
        if ahead and kind in ("income", "balance") and len(read) == 2:           # paged() asks for the cash flow statements it needs side by side itself
            ahead.job(self.wave, ahead, kind, [x for x in self._latest(r.yearly) if x.accn not in read])

    def _latest(self, yearly):
        """The latest filings that a grid of five years or eight quarters reads. Of the quarterly ones also the last before each fiscal year end shown: the multiples
        of that day are on the twelve months public then."""
        of = [x for _, x in sorted(self.own.items(), reverse=True) if x.yearly == yearly]
        if yearly:
            return of[:6]
        before = [next((x for x in of if x.end < end), None) for end in self.fiscal[-5:]]
        return of[:10] + [x for x in reversed(before) if x and x not in of[:10]]

    def wave(self, ahead, kind, filings):
        """Fetch the page of a statement of these filings side by side, for page() to find. Changes nothing here: page() looks for them in its own order."""
        filings = [r for r in filings if not (C.CACHE_DIR / f"{self._name(r, kind)}.json").exists()]
        if not filings:
            return
        first = self.at.get((kind, filings[0].yearly))
        if first is None:
            first, filings = self._find(filings[0], kind, None).get("n"), filings[1:]
        for r in filings:
            ahead.page(self._find, r, kind, first)

    def domestic(self):
        """Does the company file quarterly reports with the SEC? A foreign one files 20-Fs, and its statements come from elsewhere."""
        return any(not r.yearly for r in self.own.values())

    def begin(self, ahead, borrows=None):
        """Fetch what every grid reads: the statements of the latest fiscal year and quarter, the cash flow statement paged() sets against the latest, and the balance sheet of
        every period where debt counts (borrows; None: not known yet)."""
        latest = {yearly: self._latest(yearly) for yearly in (True, False)}
        for rs in latest.values():
            if rs and not (C.CACHE_DIR / f"{self._name(rs[0], 'income')}.json").exists():
                for n in range(2, 7):
                    ahead.page(self._leaf, rs[0], n)
        if borrows is None:
            return
        if borrows:
            for rs in latest.values():
                ahead.job(self.wave, ahead, "balance", rs)
        for rs in latest.values():
            if rs:
                ahead.job(self.wave, ahead, "cash", [rs[0], *(x for x in [self._older(self._alike(rs[0]))] if x and rs[0].yearly)])

    def _spanned(self, r, months, day):
        return next((s for s in r.spans(day) if s[0] and abs((_gap(day, s[0]) + 1) / 30.44 - months) < 0.75), None)

    def earned(self, r):
        """earned() of the income statement of a filing, by (start, end)."""
        if r.accn not in self._earned:
            page = self.page(r, "income")
            got = earned(page) if page else {}
            self._earned[r.accn] = {k: {s: v for (months, day), v in of.items() if (s := self._spanned(r, months, day))} for k, of in got.items()}
        return self._earned[r.accn]

    def named(self, what, r):
        """Does the latest filing of this kind, yearly or quarterly, give it in its income statement? Else the others are not asked for."""
        key = (what, r.yearly)
        if key not in self._named:
            last = self._last(r.yearly)
            self._named[key] = bool(last and self.cik and self.earned(last).get(what))
            if self._named[key]:
                self._ahead("income", [x for _, x in sorted(self.own.items(), reverse=True) if x.yearly == r.yearly])
        return self._named[key]

    def _last(self, yearly):
        return next((x for x in sorted(self.own.values(), key=lambda x: x.end, reverse=True) if x.yearly == yearly), None)

    def _ahead(self, kind, filings):
        """Ask for the statement of the filings of the years shown side by side, as each is a page of its own: first of the latest, which shows where it stands in the others."""
        self.page(filings[0], kind)
        with C.cf.ThreadPoolExecutor(max_workers=4) as ex:
            list(ex.map(lambda r: self.page(r, kind), filings[1:7 if filings[0].yearly else 12]))

    def _lines(self, r):
        """Which lines of depreciation a filing names: those that name the same are of one kind."""
        span = self._to_date(r, r.end)
        return r.yearly, tuple(t for t in (*DA_TOTAL, DA_REST, *DEPRECIATION, *AMORTIZATION) if r.flow(span, t) is not None) if span else ()

    def _alike(self, r):
        """The filings that name the same lines of depreciation, latest first."""
        kind = self._lines(r)
        return [x for _, x in sorted(self.own.items(), reverse=True) if self._lines(x) == kind] or [r]

    @staticmethod
    def _older(like):
        return next((x for x in like if _gap(like[0].end, x.end) > 2.5 * 365), None)

    def paged(self, r):
        """Is depreciation of filings like this one (_lines) to be read from the cash flow statement itself? So where the names of the lines lead elsewhere in the latest of them, or in a
        yearly one three years before it (each gives three years): to a line of the company's own (Microsoft), to a note on plant alone (Cisco: 700 and not 2,507), past a second line
        (General Electric). A quarterly report also where the yearly ones do."""
        kind = self._lines(r)
        if kind not in self._named:
            self._named[kind] = False
            if self.cik:
                like = self._alike(r)
                older = self._older(like) if r.yearly else None
                self._named[kind] = any(not self._agrees(x, s, page) for x in (like[0], older) if x for s, page in self.worn(x).items()) or \
                    (not r.yearly and (year := self._last(True)) is not None and self.paged(year))
                if self._named[kind]:
                    self._ahead("cash", like)
        return self._named[kind]

    def _agrees(self, r, span, page):
        """Is depreciation by the names of the lines that of the cash flow statement (page), or the one charged in the income statement, which can be a little less: a landlord's cash flow line
        has the amortization of financing costs too (Simon Property 2024: 1,265 and 1,360)?"""
        v = r.da_tagged(span)
        if same(v, page, 0.01) or v is None or not 0.9 * page < v < page:
            return v is not None and same(v, page, 0.01)
        return any(WORN.search(label) and any(same(v, x, 1e-6) for x in values if x) for label, _, values in (self.page(r, "income") or {}).get("rows", ()))

    def worn(self, r):
        """{(start, end): depreciation and amortization} of the cash flow statement of a filing."""
        if r.accn not in self._worn:
            page = self.page(r, "cash")
            self._worn[r.accn] = {span: v for (months, day), v in (worn(page) if page else {}).items() if (span := self._spanned(r, months, day))}
        return self._worn[r.accn]

    def shares(self, end):
        """(common shares outstanding on the day, the day they are counted on) or (None, None)."""
        r = self.own.get(end)
        if r is None:
            return None, None
        v = r.stock(end, "CommonStockSharesOutstanding")
        issued, held = r.stock(end, "CommonStockSharesIssued"), r.stock(end, "TreasuryStockCommonShares", "TreasuryStockShares")
        cover = r.stocks.get("EntityCommonStockSharesOutstanding", {})
        day = max((d for d in cover if 0 <= _gap(d, end) <= COVER), default=None)
        told = [x for x in (v, issued - held if issued and held is not None else None) if x and x > 0]
        if day and told:                # a class of shares alone, or an amount in thousands, is not the count of the company
            told = [x for x in told if 0.8 < x / cover[day] < 1.25] if cover[day] > 0 else told
        if told:
            return told[0], end
        if not day and self.cik and (got := self._by_class(r, end)):
            return got
        return (cover[day], day) if day and cover[day] > 0 and not (v or issued) else (cover[day], day) if day and cover[day] > 0 else (None, None)

    def _by_class(self, r, end):
        """The count of all classes together from the cover of a filing that gives it class by class, or None. Classes that are not one share each (Berkshire's) do not add
        up to the average count of the income statement."""
        average = next((v for t in AVERAGE for s in r.spans(end) if (v := r.flow(s, t))), None)
        page = self.page(r, "cover") if average else None
        at = [(sum(c), page["columns"][i][1]) for i in range(len(page["columns"])) if page["columns"][i] and (c := [v[i] for _, tag, v in page["rows"] if tag == "dei_EntityCommonStockSharesOutstanding" and i < len(v) and v[i]])] if page else []
        for n, day in at:
            n = next((n / k for k in (1.0, 1e3, 1e6) if 0.8 < n / k / average < 1.25), None)        # the page puts the count in thousands or millions when its dollars are
            if n and 0 <= _gap(day, end) <= COVER:
                return n, day
        return None

    def rows(self, tags):
        """The figures of the registrant before this one, in the shape of valuation._sec_rows."""
        out, seen = [], set()
        for tag in tags:
            got = []
            for accn in self.of:
                r = self.reports[accn]
                for (start, end), v in [*r.flows.get(tag, {}).items(), *((("", e), v) for e, v in r.stocks.get(tag, {}).items())]:
                    days = _gap(end, start) + 1 if start else 0
                    span = "instant" if not start else "quarter" if 60 <= days <= 120 else "annual" if 335 <= days <= 385 and r.yearly else None
                    if span and (span, end) not in seen:
                        got.append({"span": span, "end": end, "begin": start, "value": v, "filed": r.filed, "form": r.form})
            out += got
            seen |= {(g["span"], g["end"]) for g in got}
        return out

    # ---- flows
    def _spans(self, r, end, days):
        return [s for s in (r.spans(end) if r else ()) if days[0] <= _gap(end, s[0]) + 1 <= days[1]]

    def _to_date(self, r, end):
        """The longest period to `end` in the filing: the year to date of a 10-Q, the year of a 10-K."""
        got = [s for s in (r.spans(end) if r else ()) if s[0] and _gap(end, s[0]) + 1 <= 385]
        return got[0] if got else None

    def _before(self, r, span):
        """The same span a year earlier in the same filing."""
        got = [s for of in r.flows.values() for s in of if 335 <= _gap(span[1], s[1]) <= 395 and abs(_gap(s[1], s[0]) - _gap(span[1], span[0])) <= 12]
        return max(got, default=None, key=lambda s: sum(s in of for of in r.flows.values()))

    def year_parts(self, end, by=None):
        """[(filing, span, sign)] that make the twelve months to `end`, or None. by: only filings of up to that day."""
        r = self.own.get(end)
        if r is None or (by and r.filed > by):
            return None
        span = self._to_date(r, end)
        if span is None:
            return None
        if r.yearly:
            return [(r, span, 1)] if _gap(end, span[0]) + 1 >= 335 else None
        base = next((e for e in reversed(self.fiscal) if 0 <= _gap(span[0], e) <= 7), None)
        ago = self._before(r, span)
        full = self._to_date(self.own[base], base) if base else None
        if ago is None or full is None or _gap(base, full[0]) + 1 < 335:
            return None
        return [(self.own[base], full, 1), (r, span, 1), (r, ago, -1)]

    def restated(self, end):
        """Does the filing for `end` state the year to date of a year before again, so that it does not go with the fiscal year as filed?"""
        parts = self.year_parts(end)
        if not parts or len(parts) < 3:
            return False
        r, ago = parts[2][0], parts[2][1]
        first = next((x for e, x in self.own.items() if abs(_gap(e, ago[1])) <= 7), None)
        if first is None or first is r:
            return False
        old = next((s for s in first.spans(ago[1]) if abs(_gap(s[0], ago[0])) <= 7), None)
        if old is None:
            return False
        now, then = r.revenues(ago), first.revenues(old)
        return bool(now and then) and not any(same(a, b) for a in now for b in then)

    def whole(self, parts, name):
        """total(), with the year to date of a year before on the footing of the fiscal year it comes off. The latest filing can split a line anew (Microsoft's depreciation
        in 2026): what it gives for the year before then does not belong to the year as it was filed, and the figure of the time does."""
        if parts and len(parts) == 3:
            (base, full, _), _new, (r, ago, _) = parts
            first = next((x for e, x in self.own.items() if abs(_gap(e, ago[1])) <= 7), None)
            old = next((s for s in first.spans(ago[1]) if abs(_gap(s[0], ago[0])) <= 7), None) if first and first is not r else None
            if old and None not in (a := (first.line(name, old), r.line(name, ago))) and not same(*a, 0.002) and self._as_first(name, first, base, full):
                return self.total([*parts[:2], (first, old, -1)], name)
        return self.total(parts, name)

    def _as_first(self, name, first, base, full):
        """Is the year of `base` on the footing the line had in `first`, a filing of that year? Not when the line was split anew in between: a later annual report then gives the
        same for the year; without one, a filing in between gives another figure for a year before than was first filed."""
        v = base.line(name, full)
        later = next((x for x in sorted(self.reports.values(), key=lambda x: x.filed) if x.yearly and x.filed > base.filed and x.line(name, full) is not None), None)
        if later:
            return not same(v, later.line(name, full), 0.002)
        for r in self.reports.values():
            span = self._to_date(r, r.end) if r.end and first.filed < r.filed <= base.filed else None
            ago = self._before(r, span) if span else None
            was = next((x for e, x in self.own.items() if ago and abs(_gap(e, ago[1])) <= 7), None)
            old = next((s for s in was.spans(ago[1]) if abs(_gap(s[0], ago[0])) <= 7), None) if was and was is not r else None
            if old and None not in (a := (was.line(name, old), r.line(name, ago))) and not same(*a, 0.002):
                return False
        return True

    @staticmethod
    def total(parts, name):
        """One line over year_parts; None when a part lacks it."""
        raw = False
        if len(parts) > 1 and name in ("da", "ocf", "fcf") and any(r.mixed(s) for r, s, _ in parts):
            # a business gone before the periods the two parts do not share is in both, and goes out with the difference
            left, revenue = sum((r.flow(s, *NI_SOLD) or 0.0) * sign for r, s, sign in parts), max(Filed.revenues(parts).values(), default=None)
            raw = bool(revenue) and abs(left) <= 0.002 * abs(revenue) and all(not r.revenues(s) or r.mixed(s) for r, s, _ in (parts if len(parts) == 2 else (parts[0], parts[2])))
        got = [(r.line(name, s, raw), sign) for r, s, sign in parts]
        return None if any(v is None for v, _ in got) else sum(v * sign for v, sign in got)

    @staticmethod
    def told(parts, revenue):
        """Do these filings give, for these spans, the revenue the figure is set against?"""
        return revenue is not None and any(same(v, revenue) for v in Filed.revenues(parts).values())

    def all_revenue(self, end, quarter, revenue):
        """The operating revenue of a utility where `revenue`, that of the standard statements, is only the part under contracts with customers; else `revenue`."""
        for parts in self.versions(end, quarter) if quarter or end in self.fiscal or end not in self.own else [p for p in [self.year_parts(end)] if p]:
            got = self.revenues(parts)
            if quarter and len(parts) > 1 and UTILITY in got and REVENUE[0] not in got and end in self.fiscal and same(got[UTILITY], revenue, 0.25):
                return got[UTILITY]         # a fourth quarter is the year less nine months; the source may have a rounded one out of the notes (NextEra: 6.0 for 6.5 billion)
            if (whole := got.get(UTILITY)) and same(got.get(REVENUE[0], got.get(REVENUE[2])), revenue):
                return whole            # below the contracts when hedges lost (NextEra 2021: 17,069, and 18,800 under contracts)
        return revenue

    def versions(self, end, quarter):
        if (end, quarter) not in self._made:
            self._made[(end, quarter)] = self._versions(end, quarter)
        return self._made[(end, quarter)]

    def _versions(self, end, quarter):
        """The ways the filings make up the period to `end`, the latest first: [parts]. A quarter whose cash flows have no column of their own is the
        year to date less that of the quarter before, both from filings of one year."""
        out = []
        for r in sorted((x for x in self.reports.values() if x.end >= end), key=lambda x: x.filed, reverse=True):
            spans = r.spans(end)
            alone = [[(r, s, 1)] for s in spans if 60 <= _gap(end, s[0]) + 1 <= 120][:1]
            if quarter and alone and r.flow(alone[0][0][1], OCF) is not None:       # its cash flow statement has the quarter in a column of its own (Microsoft)
                out += alone
                alone = []
            if not quarter:
                out += [[(r, s, 1)] for s in spans if 335 <= _gap(end, s[0]) + 1 <= 385][:1]
                continue
            long = next((s for s in spans if s[0] and 150 <= _gap(end, s[0]) + 1 <= 385), None)
            if long is not None:
                near = [x for x in self.reports.values() if x.end and not x.yearly and 0 < _gap(r.end, x.end) < 120]
                for x in sorted(near, key=lambda x: x.filed):
                    s = next((s for of in x.flows.values() for s in of if abs(_gap(s[0], long[0])) <= 3 and 60 <= _gap(end, s[1]) <= 120), None)
                    if s:
                        out.append([(r, long, 1), (x, s, -1)])
                        break
            out += alone
        return out

    def period(self, name, end, revenue, quarter=False):
        """One line of the fiscal year or quarter to `end`, from the latest filings that also give this revenue for it."""
        for parts in self.versions(end, quarter):
            if self.told(parts, revenue):
                v = self.total(parts, name)
                if v is not None:
                    return v
        return None

    def year(self, name, end, revenue):
        """One line of the twelve months to `end` that go with this revenue."""
        if end in self.fiscal or end not in self.own:           # before the company's first report: a comparative
            return self.period(name, end, revenue)
        parts = self.year_parts(end)
        return self.whole(parts, name) if parts and self.told(parts, revenue) else None

    def sale(self, end, revenue, quarter=False, year=False):
        """(do filings give this revenue for the period? do they name a business sold beside it, so that profit and cash flow without it are known?). year: the twelve months to `end`."""
        if year and end not in self.fiscal and end in self.own:
            ways = [p for p in [self.year_parts(end)] if p]
        else:
            ways = self.versions(end, quarter)
        parts = next((p for p in ways if self.told(p, revenue)), None)
        return bool(parts), bool(parts) and any(r.flow(s, *NI_SOLD, OCF_KEPT, OCF_SOLD) is not None for r, s, _ in parts)

    def led_to(self, end, by, revenue):
        """Did the filings out by the day `by` already lead to this revenue for the quarter to `end`: a year to date of theirs less its last quarter, and less the quarters before?
        So a business that a later filing takes out of the quarter was out of the figures already."""
        sums = {}                       # {day: [(first day of the year, revenue from there to the day)]}
        for r in sorted((r for r in self.reports.values() if r.filed <= by), key=lambda r: r.filed):
            spans = {s for of in r.flows.values() for s in of}
            for a, c in spans:
                for b, d in spans:
                    if d == c and 60 <= _gap(c, b) + 1 <= 120 and 60 <= _gap(b, a) <= 290:
                        for whole in r.revenues((a, c)):
                            sums.setdefault((_d(b) - dt.timedelta(days=1)).isoformat(), []).extend((a, whole - v) for v in r.revenues((b, c)))
        before = next((e for e in sums if 60 <= _gap(end, e) <= 120), None)
        return any(same(v - w, revenue) for a, v in sums.get(end, ()) for w in ([0.0] if _gap(end, a) < 120 else [x for s, x in sums.get(before, ()) if s == a]))

    def held(self, end):
        """Is a business still held for sale on the balance sheet of the day, so not gone yet?"""
        r = self.own.get(end)
        v, assets = (None, None) if r is None else (r.stock(end, *HELD), r.stock(end, "Assets"))
        return bool(v and assets) and v > 0.02 * assets

    def cash(self, end):
        r = self.own.get(end)
        v = r and r.stock(end, *CASH)
        if v is None and r and self.cik:
            v = next((v for label, v in self._on_face(r, end) if v is not None and re.match(r"cash and (?:cash )?equivalents\b", label, re.I)), None)
        return v

    def goods(self, end):
        """Inventory: the line of the balance sheet, also under a name of the company's own."""
        r = self.own.get(end)
        v = r and r.stock(end, *GOODS)
        if v is None and r and self.cik:
            v = next((v for label, v in self._on_face(r, end) if v is not None and re.match(r"(?:total |merchandise )?inventor(?:y|ies)\b", label, re.I)), None)
        return v

    def apart(self, end):
        """The part of the day's assets that is a business held for sale which the filing leaves out of revenue: one that earns or loses something beside it, or that
        the year before is stated again without, whatever it earned (Stanley's security business, 2021: 0.6% of revenue)."""
        r = self.own.get(end)
        span = r and self._to_date(r, end)
        v, assets = (None, None) if r is None else (r.stock(end, *HELD), r.stock(end, "Assets"))
        gone, revenue = (r.flow(span, *NI_SOLD), r.revenues(span)) if span else (None, None)
        return v / assets if v and assets and gone and revenue and (abs(gone) > 2 * SOLD * abs(max(revenue)) or self._smaller(r, span)) else 0.0

    def _smaller(self, r, span):
        """Does the filing give the revenue of the year before by more than a hundredth less than the filing of then did?"""
        ago = self._before(r, span)
        first = next((x for e, x in self.own.items() if ago and abs(_gap(e, ago[1])) <= 7), None)
        old = next((s for s in first.spans(ago[1]) if abs(_gap(s[0], ago[0])) <= 7), None) if first else None
        now, then = (r.revenues(ago), first.revenues(old)) if old else ((), ())
        return bool(now and then) and max(now) < 0.99 * max(then)

    def held_out(self, end, worth):
        """Does the filing for `end` leave a business out of revenue that is still held for sale that day, so in the market value, and more than a trifle of it (worth)?"""
        r = self.own.get(end)
        span = self._to_date(r, end)
        gone, revenue = (r.flow(span, *NI_SOLD), r.revenues(span)) if span else (None, None)
        return bool(gone and revenue) and abs(gone) > 2 * SOLD * abs(max(revenue)) and self.held(end) and r.stock(end, *HELD) > 0.05 * worth

    def _face_rows(self, page, at):
        """[(label, tag, value)] of the parent entity's consolidated balance sheet for column `at`, stopping before any
        co-registrant, subsidiary, or consolidated-VIE duplicate balance sheet axis."""
        out, started = [], False
        for label, tag, vals in page["rows"]:
            short = tag.removeprefix("us-gaap_")
            if short == "Assets" or re.match(r"total assets", label, re.I):
                started = True
            if started and tag in DUPLICATE_ENTITY_AXES:
                break
            out.append((label, tag, vals[at] if at < len(vals) else None))
        return out

    def _face_pairs(self, raw_rows):
        """[(normalized_label, value)] for _owing / _lines_of_debt."""
        def name(label, tag, v):
            short = tag.removeprefix("us-gaap_")
            if v is not None and short in WHOLE:
                return WHOLE[short]
            if v is None or short in NON_DEBT_TAGS or "VariableInterestEntityLiabilities" in short or _excluded(label):
                return label
            return f"{label} (debt)" if short in OWED and not MONEY.search(label) else label
        return [(name(label, tag, v), v) for label, tag, v in raw_rows]

    def _on_face(self, r, end):
        """[(label, value of the day)] of the balance sheet of a filing as the SEC shows it."""
        page = self.page(r, "balance")
        at = next((i for i, c in enumerate(page["columns"]) if c and c[1] == end), None) if page else None
        return [] if at is None else self._face_pairs(self._face_rows(page, at))

    def growth(self, name, end, quarter, revenue, whole=True):
        """(figure, the same a year before, do these filings give this revenue for the period?) out of the latest filing that gives both years, so on one footing; None without
        one. For a last quarter out of the year and the nine months, each filing giving both years: whole says that the two go together, else that way is left."""
        for parts in self.versions(end, quarter):
            before = [(r, self._before(r, s), sign) for r, s, sign in parts]
            told = self.told(parts, revenue)
            if any(s is None for _, s, _ in before) or (len(parts) > 1 and not (whole and told)):
                continue
            if name == "revenue":
                line, a = self.top(parts, revenue)
                b = self.revenues(before).get(line)
            else:
                a, b = self.total(parts, name), self.total(before, name)
            if a is not None and b is not None:
                return a, b, told
        return None

    def basis(self):
        """The profit that stands for operating income in every period of the company: the one it states, or for a company that states none profit before tax + interest
        expense ("ebit"), without gains on investments where they have a line ("ebit_core"), or before net interest ("ebit_net"). Told by its filings of the last years."""
        if self._basis is None:
            spans = [(r, s) for e, r in sorted(self.own.items(), reverse=True)[:16] if (s := self._to_date(r, e))]
            have = {k: sum(r.line(k, s) is not None for r, s in spans) for k in ("operating_income", "ebit_core", "ebit", "ebit_net")}
            self._basis = "operating_income" if have["operating_income"] >= 0.6 * len(spans) else max(have, key=have.get)
        return self._basis

    def interest_line(self):
        """(name of the interest expense most filings of the last years give, the names that may stand in for it in one that does not, is it after interest earned?). A filing
        can hold several: 3M's 1,191 of interest expense and the 472 of it on debt, Linde's 256 after interest earned and 555 before."""
        if self._interest is None:
            seen = [of for e, r in sorted(self.own.items(), reverse=True)[:24] if (s := self._to_date(r, e)) and (of := {t: v for t in INTEREST if (v := r.flow(s, t)) is not None})]
            good = [t for t in INTEREST if any(t in of for of in seen) and not any(of.get(t, 0) < 0 for of in seen)]
            tag = max(good, key=lambda t: sum(t in of for of in seen), default=None)
            both = [(of[tag], of[t], t) for of in seen if tag in of for t in of if t != tag]
            self._interest = tag, tuple(t for t in (good if tag else ()) if t != tag and all(same(a, b, NEAR) for a, b, x in both if x == t)), len(net := [b > 1.2 * a for a, b, t in both if t == "InterestExpenseDebt"]) > 1 and all(net)
        return self._interest

    def series(self, since):
        """{"operating_income", "da", "debt", "cash": [(period end, value or None, day public)]}: the lines of an EV multiple as each filing first gave them, for periods from `since` on."""
        out = {k: [] for k in ("operating_income", "da", "debt", "cash")}
        for end, r in sorted(self.own.items()):
            if end < since:
                continue
            year = self.as_known(r.filed, end, self.basis()) or {}
            for k, v in (("operating_income", year.get("operating_income")), ("da", year.get("da")), ("debt", self.debt(end)[0]), ("cash", self.cash(end))):
                out[k].append((end, v, _d(r.filed)))
        return out

    def as_known(self, on, end, ebit="operating_income", like=None):
        """The flows of the twelve months to `end` as the filings out by the day `on` had them, or None when they do not make them up on one footing. like: their revenue in
        the standard statements, which can be of a later filing."""
        parts = self.year_parts(end, by=on)
        revenue = self.top(parts, like)[1] if parts and not self.restated(end) else None
        if revenue is None:
            return None
        return {"revenue": revenue, "operating_income": self.whole(parts, ebit), "da": self.whole(parts, "da"), "fcf": self.whole(parts, "fcf")}

    @staticmethod
    def revenues(parts):
        """{name: revenue over the parts}, of each name that every part has; companies tag their fees or their leases alone with the same names. Without such a name the
        largest line of each filing, under "": NVIDIA went from one name to another within a year."""
        got = {t: [(r.flow(s, t), sign) for r, s, sign in parts] for t in REVENUE}
        out = {t: sum(v * sign for v, sign in line) for t, line in got.items() if all(v is not None for v, _ in line)}
        most = [(max(r.revenues(s), default=None), sign) for r, s, sign in parts]
        return out or ({} if any(v is None for v, _ in most) else {"": sum(v * sign for v, sign in most)})

    def top(self, parts, like):
        """(name, amount) of all revenue over the parts: the line that gives `like`, the revenue of the standard statements; else, as in a filing from before a restatement,
        the line that gave it in a later period, else the largest."""
        got = self.revenues(parts)
        name = min((t for t, v in got.items() if same(v, like)), key=lambda t: abs(got[t] - like), default=None)
        if name:
            self._top = name
        name = name or (self._top if self._top in got else max(got, key=got.get, default=None))
        return name, got.get(name)
