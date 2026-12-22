"""Crypto perpetual futures (terminal/crypto_perps.py), offline: answers in the shape OKX, Bybit and Deribit send, figures worked out by hand."""

from unittest.mock import patch

from _common import check, check_as_of, done, refused

import composite as C
import crypto_perps as cp
import xwidgets

T0 = 1797942360000          # 2026-12-22 12:26:00 UTC
H = 3600000


def okx(funding=None, mark=None, oi=None, index=None, hours=8, prev=True):
    """OKX by request: 0.01% a period on every contract unless `funding` says otherwise."""
    marks = {"BTC-USDT-SWAP": "50010", "BTC-USD-SWAP": "49990", "ETH-USDT-SWAP": "1500", "ETH-USD-SWAP": "1500", "SOL-USDT-SWAP": "57", "SOL-USD-SWAP": "57"} if mark is None else mark
    sizes = {"BTC-USDT-SWAP": ("20000", "1000200000"), "BTC-USD-SWAP": ("10002", "500000000")} if oi is None else oi

    def answer(path):
        name = path.split("instId=")[-1]
        if path.startswith("public/mark-price"):
            rows = [{"instId": k, "markPx": v, "ts": str(T0)} for k, v in marks.items()]
        elif path.startswith("public/open-interest"):
            rows = [{"instId": k, "oi": "1", "oiCcy": a, "oiUsd": b, "ts": str(T0 + 500)} for k, (a, b) in sizes.items()]
        elif path.startswith("public/funding-rate"):
            end = T0 + H
            rows = [{"instId": name, "fundingRate": (funding or {}).get(name, "0.0001"), "fundingTime": str(end), "nextFundingTime": str(end + hours * H),
                     "prevFundingTime": str(end - hours * H) if prev else ""}]
        else:
            rows = [{"instId": name, "idxPx": (index or {}).get(name, {"BTC": "50000", "ETH": "1500", "SOL": "57"}[name[:3]]), "ts": str(T0)}]
        return {"code": "0", "data": rows}
    return answer


BYBIT = {   # openInterest is both sides, singleOpenInterest one
    "BTCUSDT": dict(markPrice="50000", indexPrice="50050", openInterest="60000", singleOpenInterest="30000", singleOpenInterestValue="1500000000", fundingRate="-0.0002", fundingIntervalHour="4"),
    "BTCUSD": dict(markPrice="50000", indexPrice="50000", openInterest="400000000", singleOpenInterest="200000000", singleOpenInterestValue="4000", fundingRate="0.0001", fundingIntervalHour="8"),
    "BTCPERP": dict(markPrice="50000", indexPrice="50000", openInterest="2000", singleOpenInterest="1000", singleOpenInterestValue="50000000", fundingRate="0.00001", fundingIntervalHour="1"),
}


def bybit(rows=BYBIT, ts=T0 + 1000):
    def answer(sym):
        blank = dict(markPrice="", indexPrice="", openInterest="", singleOpenInterest="", fundingRate="", fundingIntervalHour="")
        return {"retCode": 0, "result": {"list": [{"symbol": sym, **rows.get(sym, blank)}]}, "time": ts}
    return answer


def book(name, mark, index, oi, f8, ts=T0 + 250):
    return {"instrument_name": name, "mark_price": mark, "estimated_delivery_price": index, "open_interest": oi, "funding_8h": f8, "current_funding": 0.01, "creation_timestamp": ts}


DERIBIT = {"BTC": [book("BTC-PERPETUAL", 50025.0, 50000.0, 700000000, 5e-6), book("BTC-25JUN27", 1.0, 1.0, 1, None)], "ETH": [book("ETH-PERPETUAL", 1500.0, 1500.0, 240000000, 0.0)],
           "USDC": [book("BTC_USDC-PERPETUAL", 50000.0, 50000.0, 2000, 0.0), book("ETH_USDC-PERPETUAL", 1500.0, 1500.0, 30000, 0.0), book("SOL_USDC-PERPETUAL", 57.0, 57.0, 400000, 0.0)]}


def ask(okx_=None, bybit_=None, deribit=DERIBIT, currency="BTC", keep=False):
    """An answer that is an exception is raised, one that is a function is called with the request."""
    if not keep:
        C.reset_runtime_caches()
    asked = []

    def fetch(url, **kw):
        asked.append(url)
        host, q = C.provider_of(url), url.split("?")[-1]
        got = {"okx": okx_ or okx(), "bybit": bybit_ or bybit(), "deribit_api": deribit}[host]
        if isinstance(got, Exception):
            raise got
        if host == "okx":
            got = got(url.split("/api/v5/")[1])
        elif host == "bybit":
            sym = q.split("symbol=")[1]
            check(q.startswith("category=inverse&" if sym.endswith("USD") else "category=linear&"), f"{sym}: asked under its own category")
            got = got(sym)
        else:
            got = got[q.split("currency=")[1].split("&")[0]]
            got = got if isinstance(got, Exception) else {"result": got}
        if isinstance(got, Exception):
            raise got
        return got
    with patch.object(C, "fetch", side_effect=fetch):
        out = C.dispatch("crypto_perps", {"currency": currency})
    return out, {r["contract"]: r for r in out["results"]}, asked


# ================================================================ policies: these paths only
for url, name in ((cp.OKX + "public/funding-rate?instId=BTC-USDT-SWAP", "okx"), (cp.OKX + "market/index-tickers?instId=BTC-USD", "okx"), (cp.OKX + "market/candles", "default"),
                  (cp.BYBIT + "?category=linear", "bybit"), ("https://api.bybit.com/v5/market/kline", "default"), (cp.DERIBIT + "?currency=BTC", "deribit_api"),
                  ("https://www.deribit.com/api/v2/public/ticker", "default")):
    check(C.provider_of(url) == name, f"{url}: {name}")

# ================================================================ funding a year, by the hours the rate covers
near = lambda a, b: abs(a - b) < 1e-9  # noqa: E731
check(near(cp.annualized(0.0001, 8), 10.95) and near(cp.annualized(0.0001, 4), 21.9) and near(cp.annualized(0.0001, 1), 87.6), "0.01% per 8 h, 4 h and 1 h")
check(cp.annualized(0.0001, 0) is None and cp.annualized(0.0001, -8) is None and cp.annualized(0.0001, 48) is None and cp.annualized(None, 8) is None, "no usable period: blank")

# ================================================================ bitcoin on three venues
out, by, asked = ask()
check_as_of("crypto_perps", out, "2026-12-22T12:26:01Z", "Bybit answered last")
check(out["status"] == "ok" and len(asked) == 14 + 9 + 3 and len(out["results"]) == 8, f"one total and seven contracts ({len(asked)} requests)")
o, r = by["BTC-USDT-SWAP"], by["BTC-USD-SWAP"]
check(o["oi_bn"] == 1.0002 and r["oi_bn"] == 0.5, "20,000 bitcoin at 50,010; a coin-margined contract in its dollars, whatever its price")
check(o["funding_ann"] == 10.95 and o["funding_pct"] == 0.01 and o["hours"] == 8, "0.01% per 8 hours")
check(o["basis_bp"] == 2.0 and r["basis_bp"] == -2.0, "10 dollars on 50,000, either way")
b = by["BTCUSDT"]
check(b["oi_bn"] == 1.5 and by["BTCUSD"]["oi_bn"] == 0.2 and by["BTCPERP"]["oi_bn"] == 0.05, "Bybit: the single side, not its both-sides figure")
check(b["funding_ann"] == -43.8 and b["hours"] == 4 and by["BTCPERP"]["funding_ann"] == 8.76 and b["basis_bp"] == -10.0, "-0.02% per 4 h, 0.001% per 1 h; -50 on 50,050")
d = by["BTC-PERPETUAL"]
check(d["oi_bn"] == 0.7 and d["funding_ann"] == 0.55 and d["funding_pct"] == 0.0005 and d["basis_bp"] == 5.0 and by["BTC_USDC-PERPETUAL"]["oi_bn"] == 0.1,
      "Deribit: funding_8h, never this second's current_funding; dollars and coins")
t = by["7 contracts"]
# 1000.2 + 500 + 1500 + 200 + 50 + 700 + 100 = 4050.2 mn
# funding: (1000.2 x 10.95 + 500 x 10.95 - 1500 x 43.8 + 200 x 10.95 + 50 x 8.76 + 700 x 0.5475 + 0) / 4050.2 = -46261.56 / 4050.2
# basis: (1000.2 x 2 - 500 x 2 - 1500 x 9.99001 + 700 x 5) / 4050.2 = -10484.615 / 4050.2
check(t["venue"] == "All" and t["oi_bn"] == 4.0502 and t["share_pct"] == 100 and t["funding_ann"] == -11.42 and t["basis_bp"] == -2.6 and t["mark"] is None, f"the coin's total ({t})")
check([x["contract"] for x in out["results"]][:3] == ["7 contracts", "BTCUSDT", "BTC-USDT-SWAP"] and b["share_pct"] == 37.0, "the total first, then by open interest")

# ================================================================ the other coins, all coins, one request a minute
out, by, _ = ask(currency="eth", bybit_=bybit({**BYBIT, "ETHUSDT": dict(BYBIT["BTCUSDT"], markPrice="", singleOpenInterest="", fundingRate="")}, ts=T0 + 65000))
check_as_of("crypto_perps", out, "2026-12-22T12:27:05Z", "ether")
check({r["coin"] for r in out["results"]} == {"ETH"} and by["ETH_USDC-PERPETUAL"]["oi_bn"] == 0.045 and by["ETHUSDT"]["oi_bn"] is None, "ether alone; an empty field is blank")
check(by["ETHUSDT"]["mark"] is None and by["ETHUSDT"]["funding_ann"] is None and "ETHPERP" not in by and "2 of 7 contracts" in by, "a total says how many contracts it adds up")
_, _, asked = ask(currency="SOL", keep=True)
check(not asked, "another coin comes from the same answers")
out, _, _ = ask(currency="ALL", bybit_=bybit({c[1]: BYBIT["BTCUSDT"] for c in cp.CONTRACTS["Bybit"]}))
check([r["coin"] for r in out["results"] if r["venue"] == "All"] == ["BTC", "ETH", "SOL"] and len(out["results"]) == 23, "three totals, 7 + 7 + 6 contracts")

# ================================================================ a field left out of a good answer: said, and never averaged around
def without(sym, **blank):
    return bybit({**BYBIT, sym: {**BYBIT[sym], **blank}})


def told(out, *what):
    return out["status"] == "partial" and all(any(w in n for n in out["notes"]) for w in what)


out, by, _ = ask(bybit_=without("BTCUSDT", fundingRate=""))
t = by["7 contracts"]
check(told(out, "Bybit BTCUSDT (funding)") and t["oi_bn"] == 4.0502 and t["funding_ann"] is None and t["basis_bp"] == -2.6,
      f"the largest contract's rate missing would turn -11.42% into +7.31%: the average is blank ({t})")
out, by, _ = ask(bybit_=without("BTCUSDT", singleOpenInterest=""))
t = by["6 of 7 contracts"]
# (1000.2 x 10.95 + 500 x 10.95 + 200 x 10.95 + 50 x 8.76 + 700 x 0.5475) / 2550.2 = 19438.44 / 2550.2
check(told(out, "Bybit BTCUSDT (open interest)") and t["oi_bn"] == 2.5502 and t["funding_ann"] == 7.62, f"out of the total and of its averages alike ({t})")
half = okx(oi={"BTC-USD-SWAP": ("10002", "500000000")})
out, by, _ = ask(half)
check(told(out, "OKX BTC-USDT-SWAP (open interest)") and by["6 of 7 contracts"]["oi_bn"] == 3.05, "a contract OKX's list leaves out")
out, by, _ = ask(deribit={**DERIBIT, "BTC": []})
check(told(out, "Deribit BTC-PERPETUAL") and "BTC-PERPETUAL" not in by and "6 of 7 contracts" in by, "a contract Deribit's list leaves out")
out, _, _ = ask(okx(oi={k: ("1", "1") for k in ("BTC-USDT-SWAP", "BTC-USD-SWAP")}))
check(out["status"] == "ok" and not any("ETH" in n for n in out["notes"]), "bitcoin whole: what ether lacks is ether's to tell")
out, _, _ = ask(currency="ETH")
check(told(out, "OKX ETH-USDT-SWAP (open interest)", "Bybit ETHUSDT"), "and ether tells it")

# ================================================================ the period a rate covers
check(ask(okx(hours=4))[1]["BTC-USDT-SWAP"]["funding_ann"] == 21.9, "OKX: a 4-hour period, from its own times")
one = ask(okx(hours=1, prev=False))[1]["BTC-USDT-SWAP"]
check(one["hours"] == 1 and one["funding_ann"] == 87.6, "without the start of the period, the next one is as long")

# ================================================================ outages: said, and never a smaller total passed off as the whole
down = C.CompositeError("HTTP 503 from https://api.bybit.com/v5/market/tickers", kind="upstream")
out, by, _ = ask(bybit_=down)
check_as_of("crypto_perps", out, "2026-12-22T12:26:00Z", "without Bybit")
check(out["status"] == "partial" and any("no data from Bybit" in n for n in out["notes"]) and by["4 of 7 contracts"]["oi_bn"] == 2.3002, f"Bybit down ({out['notes']})")
check([s["name"] for s in out["sources"]] == ["OKX", "Deribit"], "named sources answered")
out, _, _ = ask(bybit_=C.CompositeError("HTTP 403 from https://api.bybit.com/v5/market/tickers", kind="upstream"))
check(told(out, "Bybit refused the request (HTTP 403)"), "a refusal is told as that")
for gone in ({"okx_": C.CompositeError("HTTP 404", kind="not_covered")}, {"bybit_": C.CompositeError("HTTP 404", kind="not_covered")}, {"deribit": C.CompositeError("HTTP 404", kind="not_covered")},
             {"bybit_": lambda sym: {"retCode": 0, "result": [1]}}, {"bybit_": lambda sym: {"retCode": 10006, "result": {}}}, {"deribit": {"BTC": 5, "ETH": None, "USDC": "x"}}):
    out, by, _ = ask(**gone)
    check(told(out, "no data from " + {"okx_": "OKX", "bybit_": "Bybit", "deribit": "Deribit"}[next(iter(gone))]) and any(k.endswith("of 7 contracts") for k in by), f"never complete without a venue ({gone})")
out, by, _ = ask(bybit_=down, deribit=down)
check(out["status"] == "partial" and "2 of 7 contracts" in by, "one venue left")
out, by, _ = ask(deribit={**DERIBIT, "USDC": C.CompositeError("HTTP 429", kind="rate_limited")})
check(out["status"] == "partial" and told(out, "Deribit BTC_USDC-PERPETUAL") and "6 of 7 contracts" in by and by["BTC-PERPETUAL"]["oi_bn"] == 0.7, "one Deribit request lost")


def broken(what):
    good = okx()
    return lambda path: {"code": "51001", "data": [], "msg": "x"} if what in path else good(path)


out, by, _ = ask(broken("funding-rate?instId=BTC-USDT-SWAP"))
o = by["BTC-USDT-SWAP"]
check(told(out, "OKX BTC-USDT-SWAP (funding)") and o["funding_ann"] is None and o["oi_bn"] == 1.0002 and by["7 contracts"]["funding_ann"] is None, "OKX without one funding rate: it and the average are blank")
out, by, _ = ask(broken("mark-price"))
check(told(out, "(mark price)") and by["BTC-USDT-SWAP"]["oi_bn"] is None and by["BTC-USD-SWAP"]["oi_bn"] == 0.5 and by["BTC-USD-SWAP"]["basis_bp"] is None and "6 of 7 contracts" in by, "coins without a price are not dollars")
try:
    ask(down, down, down)
    check(False, "all venues down")
except C.CompositeError as e:
    check(e.kind == "upstream", "all venues down: an error")
old = {k: {a: v for a, v in x.items() if not a.startswith("single")} for k, x in BYBIT.items()}
out, by, _ = ask(bybit_=bybit(old))
check(told(out, "Bybit BTCUSDT (open interest)") and by["BTCUSDT"]["oi_bn"] is None and "4 of 7 contracts" in by, "without the single-side field, blank: the both-sides one is never shown or halved")

refused("crypto_perps", {"currency": "DOGE"}, "input")
w = xwidgets.widgets()["x_crypto_perps"]
check([c["field"] for c in w["data"]["table"]["columnsDefs"]] and {c["field"] for c in w["data"]["table"]["columnsDefs"]} == set(out["results"][0]), "every column is shown, and only those")
check([v["value"] for v in w["params"][0]["options"]] == ["ALL", "BTC", "ETH", "SOL"], "coins")
done("test_crypto_perps")
