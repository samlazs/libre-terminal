"""Serve a visibly attributed Yahoo chart when the primary Cboe history request is refused."""
import json
from datetime import datetime, timedelta
from urllib.parse import parse_qs, urlencode, urlsplit
from zoneinfo import ZoneInfo


HISTORY_ROUTES = {"/api/v1/equity/price/historical", "/api/v1/etf/historical"}


def yahoo_history_route(path, body, today):
    """Retry only a refused single-symbol Cboe daily chart. Keep explicitly requested dates."""
    url = urlsplit(path)
    params = parse_qs(url.query)
    if (url.path not in HISTORY_ROUTES or params.get("provider") != ["cboe"]
            or params.get("chart") != ["true"] or params.get("interval", ["1d"]) != ["1d"]
            or len(params.get("symbol", [])) != 1 or "," in params["symbol"][0]
            or set(params) - {"provider", "symbol", "start_date", "end_date", "interval", "chart", "theme", "use_cache"}):
        return None
    try:
        detail = json.loads(body).get("detail", "")
    except (ValueError, AttributeError):
        return None
    if not isinstance(detail, str) or not ("Cboe refused the request (HTTP 403)" in detail
            or "ContentTypeError -> 403" in detail):
        return None
    params.pop("use_cache", None)
    params["provider"] = ["yfinance"]
    params.setdefault("start_date", ["1950-01-01"])
    params.setdefault("end_date", [(today - timedelta(days=1)).isoformat()])
    return "/api/v1/equity/price/historical?" + urlencode(params, doseq=True)


def label_yahoo_history(data):
    if data.get("provider") != "yfinance" or not data.get("results"):
        return None
    content = (data.get("chart") or {}).get("content") or {}
    traces = content.get("data") or []
    if not traces:
        return None
    if isinstance(data.get("warnings"), list):
        distinct = {}
        for warning in data["warnings"]:
            distinct.setdefault(json.dumps(warning, sort_keys=True), warning)
        data["warnings"] = list(distinct.values())
    label = "Yahoo Finance fallback (Cboe unavailable)"
    content.setdefault("layout", {})["title"] = {"text": label}
    bars = {str(row["date"])[:10]: row for row in data["results"]}
    for trace in traces:
        # V10 needs plain arrays for Plotly's binary-encoded OHLC and volume.
        fields = {}
        if trace.get("type") == "candlestick":
            fields = {field: field for field in ("open", "high", "low", "close")}
        elif trace.get("type") == "bar" and trace.get("name") == "Volume":
            fields = {"y": "volume"}
        try:
            for field, column in fields.items():
                if isinstance(trace.get(field), dict):
                    trace[field] = [bars[str(stamp)[:10]][column] for stamp in trace["x"]]
        except KeyError:
            return None
        trace["name"] = (trace.get("name") or "Price") + " · Yahoo Finance fallback"
        trace["showlegend"] = True
    return data


async def fallback_response(app, scope, receive, body):
    """Dispatch the normal Yahoo route inside this backend, retaining caller context."""
    path = scope["path"] + "?" + scope.get("query_string", b"").decode("latin-1")
    route = yahoo_history_route(path, body, datetime.now(ZoneInfo("America/New_York")).date())
    if not route:
        return None
    url = urlsplit(route)
    headers = [(k, v) for k, v in scope.get("headers", []) if k.lower() != b"accept-encoding"]
    retry = dict(scope, path=url.path, raw_path=url.path.encode(), query_string=url.query.encode(),
                 headers=headers + [(b"accept-encoding", b"identity")])
    response = {}
    chunks = []

    async def capture(message):
        if message["type"] == "http.response.start":
            response.update(message)
        elif message["type"] == "http.response.body" and response.get("status") == 200:
            chunks.append(message.get("body", b""))

    try:
        await app(retry, receive, capture)
        if response.get("status") != 200:
            return None
        data = label_yahoo_history(json.loads(b"".join(chunks)))
        if data is None:
            return None
        raw = json.dumps(data, allow_nan=False).encode()
    except Exception:
        # A failed secondary provider must leave the primary error and its status intact.
        return None
    replaced = {b"content-length", b"etag", b"content-encoding"}
    response["headers"] = [(k, v) for k, v in response.get("headers", []) if k.lower() not in replaced]
    response["headers"].append((b"content-length", str(len(raw)).encode()))
    return response, raw
