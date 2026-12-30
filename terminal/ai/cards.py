"""Read-only bindings to generated V5 data cards. No paths or hosts from tool arguments."""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request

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
            if name == "provider":
                params[name] = {"default": default, "options": [default] if default else [], "required": False}
            else:
                params[name] = {"default": default, "options": enum or options, "required": bool(prop.get("required"))}
        if any(v.get("required") and k not in params for k, v in props.items()):
            continue
        result[wid] = {"endpoint": ep, "params": params}
    return result


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def _http_detail(exc) -> str:
    """Extract a short, redacted single-line reason from a V5 HTTP error body."""
    try:
        raw = exc.read(4096) if hasattr(exc, "read") else b""
        obj = json.loads(raw.decode("utf-8", "replace")) if raw else {}
    except (OSError, ValueError):
        obj = {}
    msg = ""
    if isinstance(obj, dict):
        det = obj.get("detail")
        if isinstance(det, str):
            msg = det
        elif isinstance(det, list) and det and isinstance(det[0], dict):
            loc = ".".join(str(x) for x in (det[0].get("loc") or []) if x != "query")
            msg = f"{loc}: {det[0].get('msg', '')}".strip(": ")
        elif isinstance(obj.get("error"), dict):
            msg = str(obj["error"].get("message") or "")
    msg = re.sub(r"https?://\S+", "", msg)
    msg = re.sub(r"\s+", " ", redact.redact(msg)).strip()
    return msg[:180]


def _get(endpoint, params, v5_port=None, ui_port=None):
    import mcp_server as M  # noqa: PLC0415
    from . import tools  # noqa: PLC0415

    if not _PATH.fullmatch(endpoint):
        raise ValueError("Not a V5 data path.")
    if v5_port:
        base = f"http://127.0.0.1:{int(v5_port)}"
    else:
        base = tools.v5_base(ui_port)
    url = f"{base}{endpoint}?" + urllib.parse.urlencode(params)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    req = urllib.request.Request(url, headers=M.caller_headers("X-Terminal-Pool"))
    try:
        with M.place(), opener.open(req, timeout=45) as r:
            if getattr(r, "status", 200) == 204:
                return {"results": []}
            raw = r.read(_MAX + 1)
        if len(raw) > _MAX:
            raise M.QueryError(502, "upstream", "Response too large. Narrow the range or parameters.")
        if not raw or not raw.strip():
            return {"results": []}
        return json.loads(raw)
    except urllib.error.HTTPError as exc:
        code = int(getattr(exc, "code", 502) or 502)
        kind = {400: "input", 404: "not_covered", 422: "input", 429: "rate_limited"}.get(code, "upstream")
        detail = _http_detail(exc)
        suffix = f": {detail}" if detail else ". Check coverage, optional key and parameters, or narrow the range."
        raise M.QueryError(code if code < 500 else 502, kind, f"Card read failed (HTTP {code}){suffix}") from None
    except M.QueryError:
        raise
    except (OSError, ValueError) as exc:
        if "timed out" in str(exc).lower():
            raise M.QueryError(504, "timeout", "Card read timed out. Try again or narrow the range.") from None
        raise M.QueryError(503, "unavailable", "Card read failed. Check that the data service is running.") from None


def read(wid, params, v5_port=None, ui_port=None):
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
        if isinstance(value, list):
            if not all(isinstance(x, (str, int, float, bool)) for x in value):
                raise ValueError(f"Invalid {key}.")
            value = ",".join(map(str, value))
        if not isinstance(value, (str, int, float, bool)) or len(str(value)) > 2048 or "://" in str(value):
            raise ValueError(f"Invalid {key}.")
        if key in params and rule["options"] and value not in rule["options"]:
            raise ValueError(f"Choose an available {key}.")
        query[key] = value
    data = _get(spec["endpoint"], query, v5_port=v5_port, ui_port=ui_port)
    rows = data.get("results") if isinstance(data, dict) else data
    if not isinstance(rows, list) or any(not isinstance(r, dict) for r in rows):
        import mcp_server as M  # noqa: PLC0415
        raise M.QueryError(502, "upstream", "This card did not return tabular data.")
    return {"results": redact.redact_obj(rows), "sources": [{"name": query.get("provider") or "OpenBB", "card": wid}],
            "as_of_na": "Raw provider rows. Check each observation date.", "status": "ok"}


def _search_terms(query: str) -> str:
    """Normalize a user query into safe ';'-separated literal terms for OpenBB's regex-based fred_search post-filter."""
    raw = query.strip()
    if ";" in raw:
        parts = [re.sub(r"[^A-Za-z0-9_.\s-]+", " ", p).strip() for p in raw.split(";")]
    else:
        parts = [re.sub(r"[^A-Za-z0-9_.\s-]+", " ", m.group(1) or m.group(2)).strip()
                 for m in re.finditer(r'"([^"]+)"|(\S+)', raw)]
    terms = list(dict.fromkeys(" ".join(p.split()) for p in parts if p and p.strip()))
    if not terms:
        raise ValueError("Give a FRED series name or keyword.")
    return ";".join(terms)


def series(query, v5_port=None, ui_port=None):
    if not isinstance(query, str) or not query.strip():
        raise ValueError("Give a FRED series name or keyword.")
    terms = _search_terms(query)
    data = read("economy_fred_search_fred_obb", {"query": terms, "order_by": "search_rank", "limit": 13},
                v5_port=v5_port, ui_port=ui_port)
    rows = [{"id": r.get("series_id") or r.get("id"), "title": r.get("title"),
             "frequency": r.get("frequency") or r.get("frequency_short"), "units": r.get("units") or r.get("units_short"),
             "last_date": r.get("observation_end")} for r in data["results"] if r.get("series_id") or r.get("id")]
    return {"view": "find_widgets", "results": rows[:12], "truncated": len(rows) > 12, "returned": min(len(rows), 12),
            "total": None if len(rows) > 12 else len(rows), "range": None, "sources": [{"name": "FRED"}]}
