"""Selkie Research historical portfolio stress analysis, using local cached Yahoo history."""
from __future__ import annotations

import datetime as dt
import math
import re
import statistics

import composite as C
import risk

MAX_ASSETS = 60
PRESETS = {
    "covid": ("2020-02-12", "2020-03-31"),
    "gfc": ("2007-10-09", "2009-03-09"),
    "euro": ("2010-04-01", "2012-07-26"),
    "rates": ("2022-01-03", "2022-10-14"),
    "banks": ("2023-03-08", "2023-05-04"),
    "custom": (None, None),
}
PRESET_OPTIONS = [{"label": label, "value": key} for key, label in [
    ("covid", "COVID 2020"), ("gfc", "Financial crisis"), ("euro", "Euro debt crisis"),
    ("rates", "2022 inflation shock"), ("banks", "2023 bank crisis"), ("custom", "Custom dates")]]
MODES = {"performance":"Value of investment", "drawdown":"Drawdowns", "before":"Pre-crisis correlations",
         "during":"Crisis correlations", "rolling":"Rolling vs first ticker", "metrics":"Risk statistics",
         "contribution":"Risk contribution"}


def err(message):
    raise C.CompositeError(message, kind="input")


def parse_symbols(raw):
    syms = [s.strip().upper() for s in re.split(r"[,;\s]+", str(raw or "")) if s.strip()]
    if not syms or len(syms) > MAX_ASSETS:
        err(f"Enter 1–{MAX_ASSETS} Yahoo tickers, separated by commas.")
    if len(set(syms)) != len(syms):
        err("Duplicate tickers are not allowed.")
    if any(not re.fullmatch(r"[A-Z0-9.^=\-&]{1,32}", s) for s in syms):
        err("Invalid ticker format.")
    return syms


def weights_for(raw, n):
    if raw is None or not str(raw).strip():
        return [1/n]*n
    try:
        weights = [float(x.strip().rstrip("%")) for x in str(raw).split(",")]
    except ValueError:
        err("Enter comma-separated weights as percentages, in ticker order.")
    if len(weights) != n or any(not math.isfinite(w) or w < 0 for w in weights) or not math.isclose(sum(weights), 100, abs_tol=0.01):
        err("Weights must match ticker count, be nonnegative and total 100%.")
    return [w/sum(weights) for w in weights]


def dates_for(scenario, start, end, baseline, today):
    if scenario not in PRESETS:
        err("Unknown scenario.")
    a,b = PRESETS[scenario]
    try:
        start = dt.date.fromisoformat(str(start or a))
        end = dt.date.fromisoformat(str(end or b))
        prior = dt.date.fromisoformat(str(baseline)) if baseline else C.minus_months(start, 36)
    except ValueError:
        err("Enter valid ISO dates (YYYY-MM-DD) for the custom scenario.")
    if not prior < start < end <= today or (end-prior).days > 7305:
        err("Require baseline start < stress start < end <= today; maximum total span 20 years.")
    return prior,start,end


def common_prices(series, syms, start, end, freq):
    """Align prices first, then sample. Returns never mix unmatched holding intervals."""
    maps = [{d:float(v) for d,v in series.get(s,[]) if start <= d <= end and
             v is not None and math.isfinite(float(v)) and float(v)>0} for s in syms]
    dates = sorted(set.intersection(*(set(m) for m in maps))) if maps else []
    if freq == "weekly":
        # Last common weekday close of each ISO week. Retain the actual observation date.
        weeks = {}
        for d in dates:
            day = dt.date.fromisoformat(d)
            if day.weekday() < 5:
                weeks[day.isocalendar()[:2]] = d
        dates = list(weeks.values())
    return dates, [[m[d] for d in dates] for m in maps]


def normalized(prices, initial, weights, dates, rebalance):
    """All lines start at initial units; constituent weights drift unless explicitly rebalanced."""
    lines = [[initial*p/seq[0] for p in seq] for seq in prices]
    holdings = [initial*w/seq[0] for seq,w in zip(prices,weights)]
    portfolio = [initial]
    for i in range(1,len(dates)):
        value = sum(h*seq[i] for h,seq in zip(holdings,prices))
        portfolio.append(value)
        if rebalance == "each" or (rebalance == "monthly" and dates[i][:7] != dates[i-1][:7]):
            holdings = [value*w/seq[i] for w,seq in zip(weights,prices)]
    return lines,portfolio


def returns(values):
    return [b/a-1 for a,b in zip(values,values[1:])]


def drawdowns(values):
    peak=values[0]
    out=[]
    for v in values:
        peak=max(peak,v)
        out.append((v/peak-1)*100)
    return out


def drawdown_details(values, dates):
    dd=drawdowns(values)
    i=min(range(len(dd)),key=dd.__getitem__)
    peak=max(range(i+1),key=values.__getitem__)
    recovery=next((j for j in range(i+1,len(values)) if values[j]>=values[peak]),None)
    elapsed=0 if dd[i]==0 else (dt.date.fromisoformat(dates[recovery])-dt.date.fromisoformat(dates[peak])).days if recovery is not None else None
    return dd[i], dates[i], elapsed


def metrics(values, dates, annual):
    rs=returns(values)
    n=len(rs)
    avg=statistics.mean(rs)
    sd=statistics.stdev(rs) if n>=2 else None
    downside=math.sqrt(statistics.mean([min(0,r)**2 for r in rs]))
    dd,trough,recovery=drawdown_details(values,dates)
    years=(dt.date.fromisoformat(dates[-1])-dt.date.fromisoformat(dates[0])).days/365.25
    cagr=(values[-1]/values[0])**(1/years)-1 if years>=1 else None
    # Historical 95% loss quantile, conservative nearest rank; ES over worst ceil(5%*n) observations.
    tail=sorted(rs)[:math.ceil(n*.05)] if n>=40 else []
    return [(values[-1]/values[0]-1)*100,dd,trough,recovery,sd*math.sqrt(annual)*100 if sd is not None else None,
            avg/sd*math.sqrt(annual) if sd else None,avg/downside*math.sqrt(annual) if downside else None,
            cagr*100 if cagr is not None else None,cagr/(-dd/100) if cagr is not None and dd<0 else None,
            max(0,-tail[-1]*100) if tail else None,max(0,-statistics.mean(tail)*100) if tail else None]


def correlation_matrix(prices):
    rs=[returns(seq) for seq in prices]
    return [[risk.corr(a,b) for b in rs] for a in rs]


def contributions(prices, weights):
    rs=[returns(seq) for seq in prices]
    if len(rs[0])<3:
        return None
    rp=[sum(x*w for x,w in zip(row,weights)) for row in zip(*rs)]
    mean=statistics.mean(rp)
    var=sum((x-mean)**2 for x in rp)
    if not var:
        return None
    means=[statistics.mean(r) for r in rs]
    return [100*w*sum((x-m)*(y-mean) for x,y in zip(r,rp))/var for w,r,m in zip(weights,rs,means)]


def static_sources(name=None, p=None):
    return [risk.YAHOO_TOTAL if (p or {}).get("basis")=="total" else risk.YAHOO]


def fmt(v):
    return "—" if v is None else f"{v:.2f}" if isinstance(v,float) else str(v)


def stress_test(symbols="SPY,BTC-USD", weights="", scenario="covid", start=None, end=None, baseline=None,
                capital="100", rebalance="hold", basis="price", freq="daily", analysis="performance", rolling="30", today=None):
    today=today or dt.datetime.now(dt.timezone.utc).date()-dt.timedelta(days=1)
    syms=parse_symbols(symbols)
    ws=weights_for(weights,len(syms))
    prior,a,b=dates_for(scenario,start,end,baseline,today)
    try:
        initial=float(capital)
        window=int(rolling)
    except (ValueError,TypeError):
        err("Capital must be numeric, and rolling window an integer.")
    if not math.isfinite(initial) or initial<=0 or initial>1e12 or window not in (30,60,90):
        err("Capital must be positive and no more than 1 trillion; rolling window 30, 60 or 90 periods.")
    if basis not in ("price","total") or freq not in ("daily","weekly") or rebalance not in ("hold","monthly","each") or analysis not in MODES:
        err("Unknown research setting.")
    # Existing history loader caches independently and batches 20 assets per upstream request.
    hist=C.history(syms,prior) or {}
    series={s:hist.get(s,[]) for s in syms}
    if basis=="total":
        divs=getattr(hist,"divs",{}) or {}
        series={s:C.total_return(rows,divs.get(s)) if C.is_security(s) else rows for s,rows in series.items()}
    dates,prices=common_prices(series,syms,a.isoformat(),b.isoformat(),freq)
    if len(dates)<3:
        err("Fewer than three common stress-period closes. Check history or remove newly listed/missing tickers.")
    # Prevent silent shortening by a missing/new listing, with a weekend/market holiday grace.
    tolerance=10 if freq=="weekly" else 7
    if (dt.date.fromisoformat(dates[0])-a).days>tolerance or (b-dt.date.fromisoformat(dates[-1])).days>tolerance:
        err(f"Common closes cover {dates[0]} to {dates[-1]}, not the requested stress window. Check ticker histories.")
    pre_dates,pre_prices=common_prices(series,syms,prior.isoformat(),(a-dt.timedelta(days=1)).isoformat(),freq)
    pre_valid=len(pre_dates)>=11
    lines,port=normalized(prices,initial,ws,dates,rebalance)
    allnames=syms+["Portfolio"]
    annual=52 if freq=="weekly" else (365 if all(risk.market_of(s)=="crypto" for s in syms) else 252)
    lay=C._layout(True)
    notes=[f"Actual common closing dates {dates[0]}–{dates[-1]} ({len(dates)-1} aligned return intervals). No forward filling.",
           "Normalized quote-currency returns, no FX conversion; mixed-currency portfolios are synthetic. Futures are price proxies, not margined strategies.",
           "No fees, taxes or financing. Price basis excludes distributions; total basis reinvests available security distributions.",
           f"Allocation: {', '.join(f'{s} {100*w:.2f}%' for s,w in zip(syms,ws))}. Rebalance: {rebalance} (monthly = first common close of a new month).",
           "Daily closes across markets may not be simultaneous; choose weekly to reduce timing mismatch. Missing dates reduce the sample."]
    if pre_valid:
        notes.append(f"Pre-crisis sample {pre_dates[0]}–{pre_dates[-1]} ({len(pre_dates)-1} return intervals).")
        if (dt.date.fromisoformat(pre_dates[0])-prior).days>10:
            notes.append("Pre-crisis history starts after the requested baseline; correlation uses the shorter shared sample.")
    else:
        notes.append("Insufficient pre-crisis common history (need at least 10 return intervals).")
    traces=[]
    export=[]
    asof=dates[-1]
    if analysis in ("performance","drawdown"):
        for i,(name,values) in enumerate(zip(allnames,lines+[port])):
            dd,trough,_=drawdown_details(values,dates)
            y=drawdowns(values) if analysis=="drawdown" else values
            traces.append({"type":"scatter","mode":"lines","x":dates,"y":y,"name":f"{name} · MDD {dd:.1f}%",
                           "line":{"width":3 if name=="Portfolio" else 1.5,"color":"#f0efec" if name=="Portfolio" else C.PALETTE[i%len(C.PALETTE)]},
                           "hovertemplate":"%{y:.2f}<extra>"+name+"</extra>"})
            if len(syms)<=12 and analysis=="performance":
                idx=dates.index(trough)
                traces.append({"type":"scatter","mode":"markers","x":[trough],"y":[values[idx]],"showlegend":False,
                               "marker":{"size":6,"color":traces[-1]["line"]["color"]},"name":name+" drawdown trough"})
        lay["yaxis"]["title"]={"text":"Drawdown (%)" if analysis=="drawdown" else "Investment value (base units)"}
    elif analysis in ("before","during"):
        valid=pre_valid if analysis=="before" else len(dates)>=11
        if not valid:
            err("Fewer than 10 aligned return intervals for the selected correlation window.")
        selected=pre_prices if analysis=="before" else prices
        selected_dates=pre_dates if analysis=="before" else dates
        z=correlation_matrix(selected)
        export=[{"symbol":a,"comparison":b,"correlation":z[i][j]} for i,a in enumerate(syms) for j,b in enumerate(syms)]
        traces=[{"type":"heatmap","x":syms,"y":syms,"z":z,"zmin":-1,"zmax":1,
                 "colorscale":[[0,"#3987e5"],[.5,"#2c2c2a"],[1,"#d95926"]],
                 "hovertemplate":"%{y} / %{x}: %{z:.3f}<extra></extra>"}]
        if len(syms)<=15:
            traces[0].update(text=[[fmt(v) for v in row] for row in z],texttemplate="%{text}")
        lay["yaxis"].update(autorange="reversed")
        asof=selected_dates[-1]
    elif analysis=="rolling":
        # Use the contiguous common date grid across the baseline and stress periods.
        full_dates,full=common_prices(series,syms,prior.isoformat(),b.isoformat(),freq)
        if len(full_dates)<=window or len(syms)<2:
            err("Need two assets and more than the selected rolling window of common closes.")
        base=returns(full[0])
        for i,s in enumerate(syms[1:],1):
            rs=returns(full[i])
            points=[risk.corr(base[k-window:k],rs[k-window:k]) for k in range(window,len(rs)+1)]
            traces.append({"type":"scatter","mode":"lines","x":full_dates[window:],"y":points,"name":f"{syms[0]} / {s}"})
        lay["yaxis"].update(range=[-1,1],title={"text":"Pearson correlation"})
        notes.append(f"Trailing {window} aligned {freq} returns versus first ticker, not a calendar-day window.")
    elif analysis=="contribution":
        rc=contributions(prices,ws)
        if rc is None:
            err("Insufficient variation for variance contribution.")
        traces=[{"type":"bar","x":syms,"y":rc,"name":"Variance contribution (%)"}]
        export=[{"symbol":s,"contribution":v} for s,v in zip(syms,rc)]
        lay["yaxis"]["title"]={"text":"Percent contribution"}
        notes.append("Variance contributions use fixed initial weights and stress-period covariance; negative contributions are possible, and are not drawdown attribution.")
        rs=[returns(seq) for seq in prices]
        basket=[sum(r*w for r,w in zip(row,ws)) for row in zip(*rs)]
        sd=statistics.stdev(basket)
        if sd:
            dr=sum(w*statistics.stdev(r) for w,r in zip(ws,rs))/sd
            notes.append(f"Fixed-weight diversification ratio (weighted constituent volatility / basket volatility): {dr:.3f}.")
    else:
        matrix=[metrics(v,dates,annual) for v in lines+[port]]
        columns=["Asset","Return %","Max DD %","Trough","Recovery days","Ann. vol %","Sharpe","Sortino","CAGR %","Calmar","VaR 95%","ES 95%"]
        keys=["return_pct","max_dd","trough","recovery_days","vol","sharpe","sortino","cagr","calmar","var95","es95"]
        export=[dict(symbol=name,**dict(zip(keys,row))) for name,row in zip(allnames,matrix)]
        traces=[{"type":"table","header":{"values":columns,"fill":{"color":"#283440"},"font":{"color":"#f0efec","size":11}},
                 "cells":{"values":[allnames]+[[fmt(row[i]) for row in matrix] for i in range(len(columns)-1)],
                          "fill":{"color":"#222220"},"font":{"color":"#f0efec","size":11},"height":22}}]
        lay["xaxis"]["visible"]=False
        lay["yaxis"]["visible"]=False
        notes.append("Risk-free rate/target = 0. Annualization uses 252 daily (365 for crypto-only), 52 weekly. VaR/ES are one-period empirical loss percentages (min. 40 returns); CAGR/Calmar omitted for windows under one year. Recovery days measured from peak to recovery; dash if not recovered.")
    return {"data":traces,"layout":lay,"as_of":asof,"sources":static_sources(p={"basis":basis}),"notes":notes, "results":export}
