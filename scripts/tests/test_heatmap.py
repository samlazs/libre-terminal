"""Market heatmap (terminal/heatmap.py): a two-sector, four-stock treemap worked by hand (cap-weighted sector and top
returns, sizes that add up), rows without a return or a market cap left out, click ids, and the view through dispatch."""

from _common import check, check_as_of, done

import composite as C
import heatmap as H


def near(a, b, tol=1e-9):
    return a is not None and abs(a - b) < tol


# ---- universes
check(len(H.SECTORS_LEADERS) == 11 and all(len(s) == 5 for _, s in H.SECTORS_LEADERS) and len(set(H.LEADERS)) == 55, "11 sectors x 5 leaders")
check([s for s, _ in H.SECTOR_ETFS] == ["XLK", "XLF", "XLV", "XLY", "XLC", "XLI", "XLP", "XLE", "XLU", "XLRE", "XLB"], "the 11 SPDR sector ETFs")

# ---- hand-computed: Tech AAPL 3000 (+2%), MSFT 2000 (-1%); Energy XOM 500 (+4%), CVX 500 (0%)
#   Tech:   cap 5000, (3000 x 2 + 2000 x -1) / 5000 = +0.80%
#   Energy: cap 1000, (500 x 4 + 500 x 0) / 1000     = +2.00%
#   Top:    cap 6000, (6000 - 2000 + 2000) / 6000    = +1.00%
ITEMS = [
    {"symbol": "AAPL", "name": "Apple", "sector": "Tech", "ret": 0.02, "mcap_usd": 3000},
    {"symbol": "MSFT", "name": "Microsoft", "sector": "Tech", "ret": -0.01, "mcap_usd": 2000},
    {"symbol": "XOM", "name": "Exxon", "sector": "Energy", "ret": 0.04, "mcap_usd": 500},
    {"symbol": "CVX", "name": "Chevron", "sector": "Energy", "ret": 0.0, "mcap_usd": 500},
    {"symbol": "ZERO", "sector": "Energy", "ret": 0.05, "mcap_usd": 0},          # no weight: left out, never guessed
    {"symbol": "NOCAP", "sector": "Tech", "ret": 0.05, "mcap_usd": None},
    {"symbol": "NORET", "sector": "Tech", "ret": None, "mcap_usd": 100},
    {"symbol": "NAN", "sector": "Tech", "ret": float("nan"), "mcap_usd": 100},
]
fig = H.build_treemap(ITEMS, "1D", "mcap", "Test universe", "2026-11-20")
t = fig["data"][0]
at = {i: k for k, i in enumerate(t["ids"])}
check(t["type"] == "treemap" and t["branchvalues"] == "total", "a treemap, parents = sum of children")
check(set(t["ids"]) == {"root", "sector:Tech", "sector:Energy", "AAPL", "MSFT", "XOM", "CVX"}, f"root, two sectors, four stocks ({t['ids']})")
check(sorted(fig["dropped"]) == ["NAN", "NOCAP", "NORET", "ZERO"] and len(fig["results"]) == 4, f"missing return / cap left out ({fig['dropped']})")
check(t["parents"][at["AAPL"]] == "sector:Tech" and t["parents"][at["XOM"]] == "sector:Energy" and t["parents"][at["sector:Tech"]] == "root"
      and t["parents"][at["root"]] == "", "tree: root -> sector -> stock")
v = lambda i: t["values"][at[i]]  # noqa: E731
check(v("AAPL") == 3_000_000 and v("MSFT") == 2_000_000 and v("sector:Tech") == 5_000_000, "Tech: 3000 + 2000 = 5000 (USD bn -> whole mn)")
check(v("sector:Energy") == 1_000_000 and v("root") == 6_000_000 and v("root") == v("sector:Tech") + v("sector:Energy"), "Energy 1000, top 6000")
c = lambda i: t["marker"]["colors"][at[i]]  # noqa: E731
check(near(c("AAPL"), 2.0) and near(c("MSFT"), -1.0) and near(c("XOM"), 4.0) and near(c("CVX"), 0.0), "leaf colours in percent")
check(near(c("sector:Tech"), 0.8) and near(c("sector:Energy"), 2.0) and near(c("root"), 1.0), "cap-weighted: Tech +0.80%, Energy +2.00%, top +1.00%")
check(t["text"][at["sector:Tech"]] == "+0.80%" and t["text"][at["MSFT"]] == "-1.00%", "labels in percent")
check(t["customdata"][at["AAPL"]] == "AAPL" and t["customdata"][at["sector:Tech"]] == "" and t["customdata"][at["root"]] == "", "click ids: tickers on leaves only")
check(fig["layout"]["meta"] == {"clickParam": "__open"}, "a click opens the company")
m = t["marker"]
check(m["cmid"] == 0 and m["cmin"] == -3.0 and m["cmax"] == 3.0 and m["colorscale"][0][1] == "#b71c1c" and m["colorscale"][1][1] == "#2a2a2d"
      and m["colorscale"][-1][1] == "#16803c", "diverging scale around 0, 1D clipped at +/-3%")
check(H.build_treemap(ITEMS, "1Y")["data"][0]["marker"]["cmax"] == 30.0 and H.build_treemap(ITEMS, "YTD")["data"][0]["marker"]["cmin"] == -20.0, "horizon clip")
note = fig["layout"]["annotations"][0]["text"]
check("Test universe" in note and "market cap" in note and "1D" in note and "2026-11-20" in note, f"the note names universe, size, horizon, date ({note})")

# equal tiles: plain means, no market cap needed
eq = H.build_treemap([dict(i, mcap_usd=None) for i in ITEMS[:4]], "1W", "equal", "Equal")["data"][0]
ea = {i: k for k, i in enumerate(eq["ids"])}
check(eq["values"][ea["root"]] == 4 and eq["values"][ea["sector:Tech"]] == 2, "equal: one unit per tile")
check(near(eq["marker"]["colors"][ea["sector:Tech"]], 0.5) and near(eq["marker"]["colors"][ea["root"]], 1.25), "equal: Tech (2-1)/2 = 0.5%, top 5/4 = 1.25%")
try:
    H.build_treemap([ITEMS[4], ITEMS[6]], "1D")
    check(False, "nothing to draw is an error")
except C.CompositeError:
    pass

# ---- through dispatch (Yahoo answers faked): 54 leaders at 100 bn +1% over the day, AAPL 1000 bn +2%, NEM without a cap
#   top = (53 x 100 x 1 + 1000 x 2) / (53 x 100 + 1000) = 7300 / 6300 = +1.158730...%
D1, D2 = "2026-11-19", "2026-11-20"


def fake_history(syms, start, interval="1d", last=D2):
    return {s: [(D1, 100.0), (last, 102.0 if s in ("AAPL", "XLK") else 101.0)] for s in syms}


saved = {k: getattr(C, k) for k in ("history", "_profiles", "_usd_rates")}
try:
    C.history = fake_history
    C._profiles = lambda syms: {s: {"name": s + " Inc", "market_cap": None if s == "NEM" else 1e12 if s == "AAPL" else 1e11, "currency": "USD"} for s in syms}
    C._usd_rates = lambda ccys: {"USD": 1.0}
    C._cache.clear()
    out = C.dispatch("heatmap", {})
    tr = out["data"][0]
    ix = {i: k for k, i in enumerate(tr["ids"])}
    check(near(tr["marker"]["colors"][ix["root"]], round(7300 / 6300, 4)), f"top tile cap-weighted (got {tr['marker']['colors'][ix['root']]})")
    check(near(tr["marker"]["colors"][ix["sector:Information Technology"]], round((1000 * 2 + 400 * 1) / 1400, 4)), "IT sector: (1000x2 + 4x100x1) / 1400")
    check(len(out["results"]) == 54 and "NEM" not in ix and any("NEM" in n for n in out.get("notes", [])), "NEM left out and named")
    r0 = next(r for r in out["results"] if r["symbol"] == "AAPL")
    check(near(r0["ret"], 0.02) and near(r0["mcap_usd"], 1000.0) and r0["price"] == 102.0 and r0["sector"] == "Information Technology"
          and r0["name"] == "AAPL Inc" and r0["as_of"] == D2, f"results row: fraction return, USD bn ({r0})")
    check(out["controls"] == {"period": "1D", "universe": "leaders"} and out["sources"][0]["name"] == "Yahoo Finance"
          and out["layout"]["meta"]["clickParam"] == "__open" and out["status"] == "ok", "envelope")
    check_as_of("heatmap", out, "2026-11-20", "leaders 1D")
    mega = C.dispatch("heatmap", {"universe": "megacaps"})
    check(len(mega["results"]) == 20 and mega["results"][0]["symbol"] == "AAPL", "megacaps: the 20 largest leaders")
    C.history = lambda syms, start, interval="1d": fake_history(syms, start, interval, "2026-11-24")
    C._cache.clear()
    sec = C.dispatch("heatmap", {"universe": "sectors", "period": "1D"})
    st = sec["data"][0]
    sx = {i: k for k, i in enumerate(st["ids"])}
    check(len(st["ids"]) == 12 and all(p in ("", "root") for p in st["parents"]) and st["values"][sx["root"]] == 11, "sectors: 11 equal ETF tiles")
    check(near(st["marker"]["colors"][sx["root"]], round((10 * 1 + 2) / 11, 4)) and "equal-weighted" in st["labels"][sx["root"]], "sectors: equal-weighted mean")
    check_as_of("heatmap", sec, "2026-11-24", "sector ETFs")
    prev_prof = C._profiles
    try:
        C._profiles = lambda syms: {s: {"name": s + " Inc", "market_cap": 1e12} for s in syms}
        noccy_caps, _ = H._caps(["AAPL"])
        check(noccy_caps["AAPL"] is None, "missing currency in profile leaves market cap None (never guessed as USD)")
    finally:
        C._profiles = prev_prof
    for bad in ({"universe": "world"}, {"period": "5Y"}):
        try:
            C.dispatch("heatmap", bad)
            check(False, f"{bad} refused")
        except C.CompositeError as e:
            check(C.kind_of(e) == "input", f"{bad}: input error")
finally:
    for k, val in saved.items():
        setattr(C, k, val)
    C._cache.clear()

check(C.static_sources("heatmap", {})[0]["name"] == "Yahoo Finance", "static source")
done("test_heatmap")
