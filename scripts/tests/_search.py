"""The real dashboards of this checkout for the search suites, built from the recorded V5 widget list (fixtures/search/cards.json)."""
import contextlib
import io
import json

import _common  # noqa: F401  (puts terminal/ and scripts/ on the path, with a temporary local/)
import build_dashboards as bd
import xwidgets

HERE = _common.ROOT / "scripts" / "tests"


def cards():
    """The V5 widget list, as far as search and the layout build read it."""
    raw = json.loads((HERE / "fixtures" / "search" / "cards.json").read_text(encoding="utf-8"))
    return {wid: {**d, "widgetId": wid, "params": [{"paramName": p[0], "value": p[1] if len(p) > 1 else None, **({"options": [{"label": o, "value": o} for o in p[2]]} if len(p) > 2 else {})} for p in d["params"]]} for wid, d in raw.items()}


def layouts(keys=None):
    """The built-in dashboards as the page gets them, and the few fields of each card definition that search reads. keys: those that are set; all, if not said."""
    v5, own = cards(), xwidgets.widgets()
    bd.load = lambda: {"x": xwidgets.widgets(), "v5": cards(), "v4": {}}
    bd.credentials = lambda: set(bd.KEYS.values()) if keys is None else keys
    with contextlib.redirect_stdout(io.StringIO()):
        out = bd.build()
    keep = ("name", "description", "source", "category", "subCategory", "titleParam", "titlePrefix", "titleParam2")

    def small(d):
        titled = {d.get("titleParam"), d.get("titleParam2"), "country"} - {None}
        return {**{k: d[k] for k in keep if d.get(k)}, "params": [{"paramName": p["paramName"], "options": p.get("options")} for p in d.get("params", []) if p["paramName"] in titled]}
    return {"dashboards": out["dashboards"], "sections": out["sections"], "guide": out["guide"], "defs": {"x": {k: small(d) for k, d in own.items()}, "v5": {k: small(d) for k, d in v5.items()}}}
