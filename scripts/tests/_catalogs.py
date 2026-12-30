"""Disposable layout catalogs. Only public route and widget identities are real.

Rows specify endpoint, provider (- for none), optional chart flag and optional
nonstandard widget ID. No responses, credential settings or user data.
"""

import json
import os
from pathlib import Path

from _common import REAL_LOCAL, TMP_LOCAL

FIXTURES = Path(__file__).parent / "fixtures" / "layout-v1"


def catalog(backend):
    recorded = REAL_LOCAL / "cache" / f"catalog-{backend}.json"
    if not os.environ.get("LT_STRICT_CHILD") and all((REAL_LOCAL / "cache" / f"catalog-{b}.json").is_file() for b in ("v4", "v5")):
        return recorded
    path = TMP_LOCAL / f"catalog-{backend}.json"
    source = FIXTURES / f"{backend}.txt"
    if not source.is_file():
        return path
    widgets = {}
    for row in source.read_text(encoding="ascii").splitlines():
        endpoint, provider, *flags = row.split()
        chart = flags[:1] == ["chart"]
        custom = flags[int(chart):]
        wid = endpoint.replace("/", "_") + "_" + ("custom" if provider == "-" else provider) + "_obb"
        wid = custom[0] if custom else wid + ("_chart" if chart else "")
        if wid in widgets or len(custom) > 1:
            raise ValueError(f"invalid layout fixture row: {row}")
        params = [{"paramName": "symbol"}]
        if provider != "-":
            params.append({"paramName": "provider", "value": provider})
        if chart:
            params.append({"paramName": "chart"})
        widgets[wid] = {"name": endpoint, "endpoint": "/api/v1/" + endpoint,
                        "type": "chart" if chart else "table", "params": params}
    if not widgets:
        raise ValueError(f"empty {backend} layout fixture")
    path.write_text(json.dumps(widgets), encoding="utf-8")
    return path
