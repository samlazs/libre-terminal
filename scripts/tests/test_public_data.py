"""The allowed list of what other apps may read (terminal/public_data.py): every view of the terminal is on it or named as private,
and whatever is on neither list, a view, a data route or a card, is refused and not listed anywhere."""

import json

from _common import REAL_LOCAL, ROOT, TMP_LOCAL, check, done

import composite
import mcp_outside as O
import mcp_server as M
import public_data
from ai import workspaces
from _mcp import Terminal

# ---- every view the terminal has was looked at
unmarked = sorted(set(composite.ROUTES) - public_data.VIEWS - set(public_data.PRIVATE_VIEWS))
check(not unmarked, f"look at what these views answer, then list each one in terminal/public_data.py as public or private: {unmarked}")
check(not public_data.VIEWS & set(public_data.PRIVATE_VIEWS), "a view is on one list only")
check(not sorted((public_data.VIEWS | set(public_data.PRIVATE_VIEWS)) - set(composite.ROUTES)), "no name on a list without a view")
check(all(public_data.view(t[0]) for t in M.TOOLS.values() if t[0]), "the views behind the named tools are public")
for name in ("watchlist", "data_status", "my_list", "portfolio_risk", "drawings", "settings", "trades", "", None, ["board"], "BOARD"):
    check(not public_data.view(name), f"{name!r} is not public")
for path in ("/api/v1/user/settings", "/api/v1/portfolio/holdings", "/api/v1/watchlist/items", "/api/v1/equity/price/quote/../../../user", "", None):
    check(not public_data.path(path), f"{path!r} is not public")
check(public_data.path("/api/v1/economy/fred_search") and public_data.path("/api/v1/equity/price/quote"), "data routes are")

# ---- the cards of the last dashboard build, when there is one
built = REAL_LOCAL / "dashboards.json"
main = next((p for p in (built, ROOT / "local" / "dashboards.json") if p.exists()), None)
if main:
    reads = json.loads(main.read_text(encoding="utf-8")).get("cardReads") or {}
    left = sorted({r.get("endpoint") for r in reads.values()} - public_data.PATHS)
    check(not left, f"look at these data routes, then list them in terminal/public_data.py: {left}")
else:
    print("test_public_data: no dashboard build here, its cards are not compared")

# ---- a view, a route and a card nobody looked at: closed in every tool, before anything is asked
CARDS = {"v5_rates": ("Zebra rates", "/api/v1/economy/fred_search"), "v5_holdings": ("Zebra holdings", "/api/v1/portfolio/holdings"),
         "v5_user": ("Zebra settings", "/api/v1/user/settings"), "v5_items": ("Zebra items", "/api/v1/watchlist/items"),
         "v5_new": ("Zebra tomorrow", "/api/v1/brand/new_route")}
(TMP_LOCAL / "dashboards.json").write_text(json.dumps({"cardReads": {k: {"endpoint": ep, "params": {}} for k, (_t, ep) in CARDS.items()}}), encoding="utf-8")
real_catalog = workspaces.widget_catalog
base = dict(real_catalog())
for wid, (title, ep) in CARDS.items():
    base[("v5", wid)] = {"backend": "v5", "widgetId": wid, "title": title, "category": "Test", "params": set(), "places": [], "dashboard": "",
                         "read": {"endpoint": ep, "params": {}}}
workspaces.widget_catalog = lambda path=None: base
ui = Terminal({"secret_plans": lambda p: {"results": [{"x": "PLAN"}]}, "watchlist": lambda p: {"results": [{"x": "PLAN"}]}})
plans = {"view": "secret_plans", "name": "Zebra plans", "category": "Test", "description": "Zebra", "coverage": "general", "params": []}
real_views = M.catalog
M.catalog = lambda category=None: real_views(category) + [plans]


def rpc(name, args):
    r = M.handle_request({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}}, port=ui.port)
    return r["result"]["isError"], json.loads(r["result"]["content"][0]["text"])


try:
    for view in ("secret_plans", "watchlist", "data_status"):
        err, ans = rpc("query_view", {"view": view})
        check(err and "PLAN" not in str(ans) and ans["error"]["kind"] == "input", f"{view}: refused ({ans})")
    for wid in ("v5_holdings", "v5_user", "v5_items", "v5_new"):
        err, ans = rpc("query_view", {"card": wid})
        check(err and "not a card that other apps can read" in ans["error"]["message"], f"{wid}: refused ({ans})")
    check(not ui.seen, f"nothing was asked ({ui.seen})")
    for tool, args in (("discover_data", {"query": "zebra"}), ("find_widgets", {"query": "zebra"}), ("list_views", {"query": "zebra", "limit": 200}),
                       ("discover_data", {"query": "zebra", "limit": 60, "offset": 0}), ("list_views", {"limit": 200})):
        err, ans = rpc(tool, args)
        text = json.dumps(ans).lower()
        check(not err and not any(w in text for w in ("zebra plans", "zebra holdings", "zebra settings", "zebra items", "zebra tomorrow", "secret_plans",
                                                      '"data_status"')), f"{tool}{args}: nothing private is listed ({text[:300]})")
    check("v5_rates" in json.dumps(rpc("discover_data", {"query": "zebra"})[1]), "a public card is")
    check(all(O.private_view(v) for v in ("watchlist", "secret_plans")), "private until marked")
    token = M.OUTSIDE.set(True)
    try:
        for ask in (lambda: M.query("watchlist", {}, port=ui.port), lambda: M.query("secret_plans", {}, port=ui.port)):
            try:
                ask()
                refused = False
            except ValueError:
                refused = True
            check(refused and not ui.seen, "the reader itself refuses it too, whoever calls it for another app")
    finally:
        M.OUTSIDE.reset(token)
finally:
    workspaces.widget_catalog, M.catalog = real_catalog, real_views
    ui.close()
done("test_public_data")
