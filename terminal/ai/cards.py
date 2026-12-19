"""Read-only bindings to generated V5 data cards. No paths or hosts from tool arguments."""
from __future__ import annotations

import json
import os
import re
import urllib.parse
import urllib.request

import local_paths
import redact

_PATH = re.compile(r"/api/v1/(?:[a-zA-Z0-9_-]+/)*[a-zA-Z0-9_-]+")
_PRIVATE = re.compile(r"key|token|secret|credential|password|url|file|path|cookie|auth|watchlist|reviewed|checkpoint|portfolio|private|notes|header|webhook|callback", re.I)
_MAX = 16 * 1024 * 1024


def schemas(widgets, paths):
    """Intersect the generator's table widgets with OpenAPI GET operations."""
    result = {}
    for wid, w in widgets.items():
        ep = w.get("endpoint") or ""
        get = paths.get(ep, {}).get("get")
        if not get or w.get("type") != "table" or not _PATH.fullmatch(ep):
            continue
        props = {p["name"]: p for p in get.get("parameters", []) if p.get("in") == "query"}
        params = {}
        # Some widgets supply required inputs only via a dashboard group.
        fields = list(w.get("params") or [])
        names = {p.get("paramName") for p in fields}
        fields.extend({"paramName": k} for k, v in props.items() if k not in names and v.get("required"))
        for p in fields:
            name = p.get("paramName") or ""
            if not re.fullmatch(r"[a-zA-Z_]\w*", name) or _PRIVATE.search(name):
                continue
            prop = props.get(name, {})
            schema = prop.get("schema") or {}
            options = [o.get("value") for o in p.get("options") or [] if isinstance(o, dict)]
            variants = [schema, *schema.get("anyOf", [])]
            enum = next((v["enum"] for v in variants if v.get("enum")), [])
            default = p.get("value") if p.get("value") is not None else schema.get("default")
            params[name] = {"default": default, "options": enum or options, "required": bool(prop.get("required"))}
        if any(v.get("required") and k not in params for k, v in props.items()):
            continue
        result[wid] = {"endpoint": ep, "params": params}
    return result


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def _get(endpoint, params, v5_port=None):
    if not _PATH.fullmatch(endpoint):
        raise ValueError("Not a V5 data path.")
    port = int(v5_port or os.environ.get("TERMINAL_V5_PORT") or local_paths.saved_ports().get("v5") or 6900)
    url = f"http://127.0.0.1:{port}{endpoint}?" + urllib.parse.urlencode(params)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    try:
        with opener.open(url, timeout=45) as r:
            raw = r.read(_MAX + 1)
        if len(raw) > _MAX:
            raise ValueError("Response too large.")
        return json.loads(raw)
    except (OSError, ValueError) as exc:
        code = getattr(exc, "code", None)
        raise ValueError("Card read failed" + (f" (HTTP {code})" if code else "") +
                         ". Check coverage, optional key and parameters, or narrow the range.") from None


def read(wid, params, v5_port=None):
    from . import workspaces  # noqa: PLC0415
    spec = workspaces.widget_catalog().get(("v5", wid), {}).get("read")
    if not spec:
        raise ValueError("Use a readable V5 card ID from find_widgets.")
    allowed = spec["params"]
    if not isinstance(params, dict) or params.keys() - allowed.keys():
        raise ValueError("Only the named card parameters are allowed.")
    query = {}
    for key, rule in allowed.items():
        default = rule["default"]
        value = params.get(key, default)
        if key == "provider" and value != default:
            raise ValueError("The provider is fixed by the card.")
        if value is None or value == "":
            if rule["required"]:
                raise ValueError(f"Missing {key}.")
            continue
        if isinstance(value, list) and key not in params:
            value = ",".join(map(str, value))
        if not isinstance(value, (str, int, float, bool)) or len(str(value)) > 2048 or "://" in str(value):
            raise ValueError(f"Invalid {key}.")
        if key in params and rule["options"] and value not in rule["options"]:
            raise ValueError(f"Choose an available {key}.")
        query[key] = value
    data = _get(spec["endpoint"], query, v5_port=v5_port)
    rows = data.get("results") if isinstance(data, dict) else data
    if not isinstance(rows, list) or any(not isinstance(r, dict) for r in rows):
        raise ValueError("This card did not return tabular data.")
    return {"results": redact.redact_obj(rows), "sources": [{"name": query.get("provider") or "OpenBB", "card": wid}],
            "as_of_na": "Raw provider rows. Check each observation date.", "status": "ok"}


def series(query, v5_port=None):
    if not isinstance(query, str) or not query.strip():
        raise ValueError("Give a FRED series name or keyword.")
    data = read("economy_fred_search_fred_obb", {"query": query, "limit": 13}, v5_port=v5_port)
    rows = [{"id": r.get("series_id") or r.get("id"), "title": r.get("title"),
             "frequency": r.get("frequency") or r.get("frequency_short"), "units": r.get("units") or r.get("units_short"),
             "last_date": r.get("observation_end")} for r in data["results"] if r.get("series_id") or r.get("id")]
    return {"view": "find_widgets", "results": rows[:12], "truncated": len(rows) > 12, "returned": min(len(rows), 12),
            "total": None if len(rows) > 12 else len(rows), "range": None, "sources": [{"name": "FRED"}]}
