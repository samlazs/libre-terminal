import datetime
import unittest
from urllib.parse import parse_qs, urlsplit

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "terminal"))

from cboe_history import yahoo_history_route, label_yahoo_history


class HistoryFallback(unittest.TestCase):
    query = "/api/v1/etf/historical?symbol=SPY&chart=true&provider=cboe"
    refusal = b'{"detail":"Cboe refused the request (HTTP 403)"}'
    today = datetime.date(2026, 12, 4)

    def test_preserves_explicit_dates_and_never_forwards_provider_cache_option(self):
        route = yahoo_history_route(self.query + "&start_date=2020-01-01&use_cache=true", self.refusal, self.today)
        params = parse_qs(urlsplit(route).query)
        self.assertEqual(params["start_date"], ["2020-01-01"])
        self.assertEqual(params["end_date"], ["2026-12-03"])
        self.assertEqual(params["provider"], ["yfinance"])
        self.assertNotIn("use_cache", params)

    def test_only_daily_charts_and_explicit_refusal(self):
        for suffix in ("&interval=1m", "&adjustment=foo", "&symbol=MSFT"):
            self.assertIsNone(yahoo_history_route(self.query + suffix, self.refusal, self.today))
        self.assertIsNone(yahoo_history_route(self.query, b'{"detail":"unknown symbol"}', self.today))
        self.assertIsNone(label_yahoo_history({"provider": "yfinance", "results": []}))

    def test_price_arrays_follow_trace_dates(self):
        rows = [dict(date=day, open=price, high=price, low=price, close=price, volume=price * 10) for day, price in
                [("2026-12-01", 11), ("2026-12-02", 12)]]
        trace = dict(type="candlestick", x=["2026-12-02", "2026-12-01"], close={"bdata": "..."})
        volume = {"name": "Volume", "type": "bar", "x": trace["x"], "y": {"bdata": "..."}}
        data = {"provider": "yfinance", "results": rows, "chart": {"content": {"data": [trace, volume]}}}
        data["warnings"] = [{"message": "first"}, {"message": "first"}, {"message": "second"}]
        self.assertIs(label_yahoo_history(data), data)
        self.assertEqual(data["warnings"], [{"message": "first"}, {"message": "second"}])
        self.assertEqual(trace["close"], [12, 11])
        self.assertEqual(volume["y"], [120, 110])
        self.assertIn("Yahoo Finance fallback", trace["name"])

class DispatchTest(unittest.IsolatedAsyncioTestCase):
    async def test_yahoo_dispatch_and_error_preservation(self):
        from cboe_history import fallback_response
        scope = dict(path="/api/v1/etf/historical", query_string=b"provider=cboe&chart=true&symbol=SPY")
        payload = {"provider": "yfinance", "results": [{"date": "2020-01-02"}],
                   "chart": {"content": {"data": [{"type": "scatter"}]}}}
        import json
        for status in [200, 503]:
            async def app(retry, receive, send):
                self.assertEqual(retry["path"], "/api/v1/equity/price/historical")
                self.assertIn(b"provider=yfinance", retry["query_string"])
                await send({"type": "http.response.start", "status": status})
                await send({"type": "http.response.body", "body": json.dumps(payload).encode()})
            result = await fallback_response(app, scope, None, HistoryFallback.refusal)
            if status == 200:
                self.assertIn(b"Yahoo Finance fallback", result[1])
            else:
                self.assertIsNone(result)


if __name__ == "__main__":
    unittest.main()
