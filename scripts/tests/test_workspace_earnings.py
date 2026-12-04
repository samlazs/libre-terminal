"""Exercise the published iframe contract without reaching Yahoo or SEC."""
from contextlib import closing
import datetime as dt
import http.client
import json
import threading

from _common import check, done
import server
from composite.equity.earnings import _current_quarter, _relative_release
from unittest.mock import patch

url = "https://www.sec.gov/Archives/edgar/data/123/filing.htm"
frame = {"_frame": "/sec/filing_viewer_app?document_url=test", "sources": [{"url": url, "detail": "Exhibit 99.1"}]}
choices = [{"label": "Latest report", "value": ""}, {"label": "Earlier", "value": "2026-07-30"}]
requests = []


def dispatch(name, params):
    requests.append((name, params))
    if name == "earnings_reports":
        return {"results": choices, "sources": []}
    return frame if params.get("symbol") == "AAPL" else {"_message": "No filing", "sources": []}


# Month-end issuer with a June year end. The October filing covers September.
quarters = {f"2026-{month}": (dt.date.fromisoformat(f"2026-{month}-{day}"), year, quarter)
            for month, day, year, quarter in [("03", 31, 2026, 3), ("06", 30, 2026, 4),
                                                ("09", 30, 2027, 1), ("12", 31, 2027, 2)]}
model = {"latest": {"date": "2027-01-25"}, "history": [{"date": "2026-10-25"}]}
periods = {"2027-01-25": "2026-12", "2026-10-25": "2026-09"}
with patch.object(server.composite, "_report_info", side_effect=lambda _, date: {"period": periods[date]}), \
     patch.object(server.composite, "_earnings_release", return_value={"date": "filed"}):
    for expr in ("FY0", "FQ-1"):
        check(_relative_release("MSFT", model, expr, quarters, dt.date(2027, 2, 1)) == "2027-01-25", expr)
    check(_current_quarter(quarters, dt.date(2027, 3, 31)) == (2027, 3), "quarter end inclusive")
    check(_current_quarter(quarters, dt.date(2027, 4, 1)) == (2027, 4), "quarter rolls the next day")
    try:
        _relative_release("MSFT", model, "FQ-1", quarters, dt.date(2027, 4, 1))
    except server.composite.CompositeError as exc:
        check("Q3 FY2027" in str(exc), "missing prior quarter is named")
    else:
        raise AssertionError("an older filing was returned for an unreported quarter")

server.composite.dispatch = dispatch
server.composite.api = lambda base, path, **kw: {"content": "Quarterly results"} if kw == {"url": url} else {}
server.EXTRA_ORIGINS = frozenset({"tauri://localhost"})
with server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler) as srv:
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        def get(path, **headers):
            with closing(http.client.HTTPConnection(*srv.server_address)) as conn:
                conn.request("GET", path, headers=headers)
                res = conn.getresponse()
                return res.status, dict(res.getheaders()), res.read()

        wid = json.loads(get("/widgets.json")[2])["x_earnings_release"]
        check(wid["endpoint"] == f"http://127.0.0.1:{srv.server_port}/x/earnings_release", "navigable iframe URL")
        status, headers, body = get("/x/earnings_release", Accept="text/html")
        check(status == 200 and b"openbb-connect" in body and b"openbb-params-update" in body, "OpenBB frame page")
        check(headers["Content-Security-Policy"].strip() == "frame-ancestors 'self' tauri://localhost", "only trusted ancestors")
        check("Accept" in headers["Vary"], "cache distinguishes page and JSON")
        status, headers, body = get("/x/earnings_release?symbol=AAPL", Accept="application/json")
        check(status == 200 and json.loads(body)["frame"].endswith("document_url=test"), "Libre JSON client")
        options = next(p["optionsEndpoint"] for p in wid["params"] if p["paramName"] == "report")
        check([o["value"] for o in json.loads(get(options + "?symbol=AAPL")[2])] == ["", "FY0", "FQ-1", "2026-07-30"], "relative and dated picker options")
        check(json.loads(get("/x/earnings_reports?symbol=AAPL")[2])["results"] == choices, "native picker envelope")
        check(json.loads(get("/x/workspace_earnings_release?symbol=AAPL&report=2026-07-30")[2])["content"] == "Quarterly results",
              "filing text for the selected quarter")
        check(requests[-1] == ("earnings_release", {"symbol": "AAPL", "report": "2026-07-30", "fiscal_label": True}), "selection forwarded")
        check(get("/x/workspace_earnings_release?symbol=OTHER")[0] == 404, "no filing")
        check(get("/x/workspace_earnings_release?symbol=AAPL", Origin="https://example.com")[0] == 403, "origin guard")
    finally:
        srv.shutdown()
done("test_workspace_earnings")
