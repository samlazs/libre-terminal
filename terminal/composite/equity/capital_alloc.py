"""What a U.S. filer does with its cash, year by year, and what it does to its share count (Company > Growth & Ratios).

From the company's own SEC statements (financials.statement_set): the last twelve months when newer than the fiscal year,
then up to five fiscal years.

  buybacks         cash paid to repurchase common stock, before any money raised by issuing shares
  dividends        cash dividends paid, preferred ones too where the filing gives one line
  free cash flow   operating cash flow - capital expenditure
  SBC              stock-based compensation, the noncash cost added back in the cash flow statement
  shares           average diluted shares of the period, on the shares of the latest one (splits taken out); their change on
                   the year is net of everything issued and bought back

A line the filing does not name is blank, never zero. The free cash flow ratios are blank where it is zero or negative, and for
a bank or a mortgage REIT, whose operating cash flow moves with its loans and trading book."""

from __future__ import annotations

import composite as C

from . import financials as F
from . import ratio_rules as rules
from . import ratio_valuation
from . import ratios as R

LINES = {"buybacks": "repurchase_of_common_equity", "dividends": "payment_of_dividends", "sbc": "stock_based_compensation"}
MN = 1e6


def _outflow(v):
    """Money paid out as a positive amount; a figure with the sign of money received is not guessed at."""
    return None if v is None or v > 0 else abs(v)


def _pct(a, b):
    r = R.ratio(a, b, 100.0)
    return None if r == R.NM else r


def _change(now, before):
    r = R.growth(now, before)
    return None if r == R.NM else r


def row(col, cash, shares, shares0, lender):
    """One period. col: ratios.columns; cash: its cash flow row; shares, shares0: average diluted shares, then and a year before."""
    now = col["now"]
    buy, div = (_outflow(C.num((cash or {}).get(LINES[k]))) for k in ("buybacks", "dividends"))
    sbc, fcf = C.num((cash or {}).get(LINES["sbc"])), None if lender else now.get("fcf")
    paid = None if buy is None and div is None else (buy or 0.0) + (div or 0.0)
    out = {"buybacks": buy, "dividends": div, "fcf": fcf, "sbc": sbc, "shares": shares}
    out = {k: None if v is None else round(v / MN, 3) for k, v in out.items()}
    ratios = {"returned_fcf": _pct(paid, fcf), "sbc_revenue": _pct(sbc, now.get("revenue")), "sbc_fcf": _pct(sbc, fcf), "shares_yoy": _change(shares, shares0)}
    return {"period": "LTM" if col["key"] == "LTM" else "FY", "period_ending": col["end"], **out, **{k: None if v is None else round(v, 2) for k, v in ratios.items()}}


def _mixed(rows, st, sym, splits):
    """The periods whose cash flows the ratio grid leaves blank, as they mix figures with and without a business sold or spun off. Changes the rows: what the company bought back
    and paid out is the same either way, free cash flow and SBC are not."""
    if st.filed is None:
        return []
    again = ratio_valuation.filed_again(sym, st, splits)
    ends = [r["period_ending"] for r in rows if "fcf_share" in again.blanks(r["period_ending"], None, False)]
    for r in rows:
        if r["period_ending"] in ends:
            r |= dict.fromkeys(("fcf", "sbc", "returned_fcf", "sbc_revenue", "sbc_fcf"))
    return ends


def notes_of(rows, lender, split, kept=(), mixed=()):
    out = []
    if lender:
        out.append("Bank or mortgage REIT: free cash flow is left out, as its operating cash flow moves with its loans and trading book.")
    elif any(r["fcf"] is not None and r["fcf"] <= 0 for r in rows):
        out.append("Free cash flow at or below zero: the ratios to it are blank.")
    absent = [name for k, name in (("buybacks", "buybacks"), ("dividends", "dividends"), *(() if lender else (("fcf", "capital expenditure (free cash flow)"),)), ("sbc", "stock-based compensation"), ("shares", "diluted shares")) if all(r[k] is None for r in rows)]
    if mixed:
        out.append(f"Free cash flow and SBC of the twelve months to {', '.join(mixed)} are left blank: the filings state some of those quarters again without a business sold or spun off, and others not.")
    if kept:
        out.append(f"Free cash flow of the business that goes on, without one sold: {', '.join(kept)}.")
    if absent:
        out.append(f"No line for {', '.join(absent)} in the standard statements: blank, which does not mean zero.")
    one = [r for r in rows if r["returned_fcf"] is not None and (r["buybacks"] is None or r["dividends"] is None)]
    if one:
        out.append("Returned / FCF counts the lines that are given: a period with buybacks or dividends blank holds the other one only.")
    if split:
        out.append("Shares from before a stock split are restated on the shares of the latest period.")
    return out


def capital_alloc(symbol="AAPL", **_):
    """Buybacks, dividends, stock-based compensation and the share count of a U.S. filer: one row a period, latest first."""
    sym = (C._syms(symbol, 1) or [""])[0]
    if not sym:
        raise C.CompositeError("Enter a ticker.", kind="input", status=400)
    C.us_only(sym, "SEC EDGAR")
    got = F.statement_set(sym, "sec")
    lender = not rules.invested_capital_means_something(R.company_kind(sym))
    st = R.Statements(got)
    filed, splits = R._filings(sym, st), R._splits(sym)
    st.use_filings(filed, None, False)        # free cash flow as in the ratio grid
    cols = R.columns(st, "annual")
    counted = any(C.num(r.get(n)) is not None for r in st.annual["income"] for n in R.LINES["sec"]["income"]["shares"])
    per = R.PerShare(st, R.share_splits(splits, st.counts(filed, splits))) if counted else None

    def shares(end):
        return per.year(end).get("shares") if per and end else None
    rows = [row(c, st._twelve("cash", c["end"]), shares(c["end"]), shares(c["ago"]), lender) for c in cols]
    if not any(r[k] is not None for r in rows for k in ("buybacks", "dividends", "sbc", "shares")):
        raise C.CompositeError(f"The SEC statements of {sym} give no buybacks, dividends, stock-based compensation or diluted shares.", kind="not_covered")
    ccy = got["currency"]
    abroad = ["Capital expenditure is that on property, plant and equipment. The ratio grid takes that of this company from Yahoo Finance, which adds what it paid for intangible assets."] if st.standard == "IFRS" and not lender else []
    split = bool(per) and per.restated(cols[-1]["ago"] or cols[-1]["end"])
    mixed = _mixed(rows, st, sym, splits)
    return {"results": rows, "currency": ccy, "as_of": rows[0]["period_ending"], "sources": [F.SEC_SRC] + ([C.src("Yahoo Finance", "stock splits", C.YAHOO_URL)] if split else []),
            "notes": ([R.NO_LTM] if R.no_ltm(st, cols) else []) + abroad + notes_of(rows, lender, split, [] if lender else [c["end"] for c in cols if c["end"] not in mixed and "fcf_margin" in R.marked(c, st.ebit)], mixed),
            "convention": f"{sym} · SEC EDGAR statements · amounts in millions of {ccy}, shares in millions · buybacks before share issuance · shares: diluted average, "
                          "their change net of shares issued"}


def static_sources(name, p):
    return [F.SEC_SRC]
