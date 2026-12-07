"""AI workspaces: typed canvases stored as local/ai/workspaces/<id>.json, never in the saved layout (state.json).

Items are of four kinds, each checked before it is stored:
  card   a real terminal card: its widget id and backend must exist in local/dashboards.json or the /x/ catalog
         (xwidgets.widgets()), its parameters must be ones that card takes, symbols must look like tickers and a
         U.S.-only card is refused for a listing elsewhere (contract.COVERAGE). At most MAX_CARDS live data cards.
  brief  markdown written in the turn, without raw HTML, links limited by verify.sanitize_links.
  chart  rows copied from one recorded tool answer of the turn (tool_call_id + x_field + y_fields): never numbers
         the model typed itself.
  table  rows copied from one recorded tool answer or from calc results of the turn.
Every change keeps an undo snapshot (HISTORY deep); pack_layout() places items on the 40-column grid without overlap.
to_user_dashboard() exports a user:<slug> dashboard the page can save; this module never writes state.json.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import tempfile
import threading
import time
from pathlib import Path

import local_paths
from composite.core import contract
from composite.core.num import finite

ID_RE = re.compile(r"^[a-z0-9_-]{4,40}$")
ITEM_ID_RE = re.compile(r"^[a-z0-9_-]{1,40}$")
TICKER_RE = re.compile(r"^[A-Za-z0-9^][A-Za-z0-9.^=_-]{0,23}$")
WIDGET_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,120}$")
PARAM_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,40}$")
_HTML = re.compile(r"<\s*[A-Za-z!/?]|javascript:|vbscript:|data:text/html", re.I)
GRID_COLS = 40
MAX_CARDS = 8
MAX_ITEMS = 16
MAX_WORKSPACES = 200
HISTORY = 25
MAX_BRIEF = 24_000
MAX_TITLE = 120
MAX_PARAM = 200
MAX_CHART_ROWS = 500
MAX_TABLE_ROWS = 200
MAX_COLUMNS = 12
MAX_CHAT = 20
KINDS = ("card", "brief", "chart", "table")
SIZES = {"brief": (GRID_COLS, 10), "chart": (20, 12), "table": (20, 12), "card": (14, 16)}
SYMBOL_PARAMS = frozenset(contract.COVERAGE_PARAMS) - {"currency", "cusip", "pair"}
_NON_US = re.compile(r"\.(?:[A-Za-z]{2,4}|[LTFVltfv])$|^\d+\.|^\^|=")     # Yahoo suffixes (SAP.DE, 7203.T, VOD.L), indices, FX

_lock = threading.RLock()
_cat_cache: dict = {}


class WorkspaceError(ValueError):
    """A refused change: kind is input (bad request), not_found or limit."""

    def __init__(self, message: str, kind: str = "input"):
        super().__init__(message)
        self.kind = kind


# ------------------------------------------------------------------ catalog of real cards
def _dashboards_index(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return {}
    out: dict = {}
    titles = data.get("titles") if isinstance(data, dict) and isinstance(data.get("titles"), dict) else {}
    for d in (data.get("dashboards") if isinstance(data, dict) else None) or []:
        if not isinstance(d, dict) or not isinstance(d.get("id"), str):
            continue
        for t in d.get("tabs") or []:
            if not isinstance(t, dict):
                continue
            for it in t.get("items") or []:
                if not isinstance(it, dict) or not isinstance(it.get("widgetId"), str):
                    continue
                key = (str(it.get("backend") or ""), it["widgetId"])
                e = out.setdefault(key, {"backend": key[0], "widgetId": key[1], "params": set(), "w": None, "h": None,
                                         "title": "", "description": "", "category": "", "view": None,
                                         "dashboard": d.get("name") or d["id"], "dashboard_id": d["id"],
                                         "tab": t.get("name") or t.get("id") or "", "places": []})
                if isinstance(it.get("params"), dict):
                    e["params"].update(k for k in it["params"] if isinstance(k, str))
                e["w"] = e["w"] or it.get("w")
                e["h"] = e["h"] or it.get("h")
                e["title"] = e["title"] or str(it.get("title") or it.get("name") or titles.get(it["widgetId"]) or "")
                if len(e["places"]) < 6:
                    e["places"].append(f"{d.get('name') or d['id']} / {t.get('name') or t.get('id') or ''}")
                for g in d.get("groups") or []:
                    if isinstance(g, dict) and g.get("paramName") and g.get("name") in (it.get("groups") or []):
                        e["params"].add(str(g["paramName"]))
    return out


def widget_catalog(dashboards_path: Path | None = None) -> dict:
    """{(backend, widgetId): entry} of every real card: local/dashboards.json plus the /x/ catalog (cached by mtime)."""
    path = Path(dashboards_path or local_paths.DASHBOARDS_FILE)
    try:
        st = path.stat()
        sig = (str(path), st.st_mtime_ns, st.st_size)
    except OSError:
        sig = (str(path), None, None)
    with _lock:
        if _cat_cache.get("sig") == sig:
            return _cat_cache["cat"]
    cat = _dashboards_index(path) if sig[1] is not None else {}
    import xwidgets  # noqa: PLC0415
    ws = xwidgets.widgets()
    for wid, w in (ws.items() if isinstance(ws, dict) else []):
        if not isinstance(w, dict):
            continue
        key = ("x", w.get("widgetId") or wid)
        ep = str(w.get("endpoint") or "")
        view = ep[3:].split("?", 1)[0].strip("/") if ep.startswith("/x/") else None
        e = cat.setdefault(key, {"backend": "x", "widgetId": key[1], "params": set(), "w": None, "h": None, "title": "",
                                 "dashboard": "", "dashboard_id": "", "tab": "", "places": []})
        e["params"].update(p.get("paramName") for p in w.get("params") or [] if isinstance(p, dict) and p.get("paramName"))
        e["params"].update(s.get("param") for s in w.get("strip") or [] if isinstance(s, dict) and s.get("param"))
        e["param_specs"] = [{"name": p.get("paramName"), "default": p.get("value"), "description": p.get("description") or "",
                             "options": [o.get("value") for o in p.get("options") or [] if isinstance(o, dict)]}
                            for p in w.get("params") or [] if isinstance(p, dict) and p.get("paramName") and p.get("show", True)]
        grid = w.get("gridData") if isinstance(w.get("gridData"), dict) else {}
        e["w"], e["h"] = e["w"] or grid.get("w"), e["h"] or grid.get("h")
        e["title"] = e["title"] or str(w.get("name") or key[1])
        e["description"] = str(w.get("description") or "")
        e["category"] = " / ".join(str(x) for x in (w.get("category"), w.get("subCategory")) if x)
        e["view"] = view
    for e in cat.values():
        e["coverage"] = contract.COVERAGE.get(e.get("view") or "", "general")
    with _lock:
        _cat_cache.update(sig=sig, cat=cat)
    return cat


# ------------------------------------------------------------------ storage
def ws_dir() -> Path:
    return local_paths.AI_DIR / "workspaces"


def check_id(ws_id) -> str:
    if not isinstance(ws_id, str) or not ID_RE.match(ws_id):
        raise WorkspaceError("Invalid workspace id.", "input")
    return ws_id


def _path(ws_id: str) -> Path:
    return ws_dir() / f"{check_id(ws_id)}.json"


def _write(ws: dict) -> None:
    p = _path(ws["id"])
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".ws-", suffix=".tmp", dir=str(p.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            json.dump(ws, f, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        local_paths.replace_file(tmp, p)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _read(ws_id: str) -> dict:
    p = _path(ws_id)
    try:
        ws = json.loads(p.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise WorkspaceError("No such workspace.", "not_found") from None
    except (OSError, ValueError, UnicodeDecodeError):
        raise WorkspaceError("The workspace file could not be read.", "internal") from None
    if not isinstance(ws, dict) or ws.get("id") != ws_id or not isinstance(ws.get("items"), list):
        raise WorkspaceError("The workspace file is malformed.", "internal")
    ws.setdefault("undo", [])
    ws.setdefault("redo", [])
    ws.setdefault("chat", [])
    return ws


def public(ws: dict) -> dict:
    """The workspace as the page sees it (history depths instead of the snapshots)."""
    out = {k: v for k, v in ws.items() if k not in ("undo", "redo")}
    out["can_undo"], out["can_redo"] = bool(ws.get("undo")), bool(ws.get("redo"))
    out["cards"] = sum(1 for it in ws.get("items", []) if it.get("kind") == "card")
    return out


def _clean_title(t, default: str = "") -> str:
    if t is None:
        return default
    if not isinstance(t, str):
        raise WorkspaceError("A title must be text.")
    t = " ".join(t.split())
    if _HTML.search(t):
        raise WorkspaceError("A title cannot contain HTML or script links.")
    if any(ord(c) < 32 for c in t):
        raise WorkspaceError("A title cannot contain control characters.")
    return t[:MAX_TITLE]


def create(title: str = "") -> dict:
    with _lock:
        d = ws_dir()
        if d.exists() and sum(1 for _ in d.glob("*.json")) >= MAX_WORKSPACES:
            raise WorkspaceError(f"At most {MAX_WORKSPACES} workspaces; delete one first.", "limit")
        ws_id = "ws-" + secrets.token_hex(6)
        now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        ws = {"id": ws_id, "v": 1, "title": _clean_title(title, "Untitled workspace") or "Untitled workspace",
              "created": now, "updated": now, "items": [], "chat": [], "undo": [], "redo": []}
        _write(ws)
        return ws


def get(ws_id: str) -> dict:
    with _lock:
        return _read(check_id(ws_id))


def list_all() -> list:
    out = []
    d = ws_dir()
    if not d.is_dir():
        return out
    for p in sorted(d.glob("*.json")):
        if not ID_RE.match(p.stem):
            continue
        try:
            ws = _read(p.stem)
        except WorkspaceError:
            continue
        out.append({"id": ws["id"], "title": ws.get("title"), "updated": ws.get("updated"), "items": len(ws["items"])})
    out.sort(key=lambda w: str(w.get("updated") or ""), reverse=True)
    return out


def delete(ws_id: str) -> bool:
    with _lock:
        p = _path(ws_id)
        try:
            p.unlink()
            return True
        except FileNotFoundError:
            raise WorkspaceError("No such workspace.", "not_found") from None


def _snapshot(ws: dict) -> dict:
    return json.loads(json.dumps({"title": ws.get("title"), "items": ws.get("items", [])}))


def _mutate(ws_id: str, fn):
    """Load, apply fn(ws) -> result, keep an undo snapshot, pack, write. Returns (ws, result)."""
    with _lock:
        ws = _read(check_id(ws_id))
        before = _snapshot(ws)
        result = fn(ws)
        if _snapshot(ws) != before:
            ws["undo"] = (ws.get("undo") or [])[-(HISTORY - 1):] + [before]
            ws["redo"] = []
            ws["items"] = pack_layout(ws["items"])
            ws["updated"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            _write(ws)
        return ws, result


def undo(ws_id: str) -> dict:
    with _lock:
        ws = _read(check_id(ws_id))
        if not ws["undo"]:
            raise WorkspaceError("Nothing to undo.", "input")
        ws["redo"] = (ws["redo"] + [_snapshot(ws)])[-HISTORY:]
        snap = ws["undo"].pop()
        ws["title"], ws["items"] = snap["title"], snap["items"]
        _write(ws)
        return ws


def redo(ws_id: str) -> dict:
    with _lock:
        ws = _read(check_id(ws_id))
        if not ws["redo"]:
            raise WorkspaceError("Nothing to redo.", "input")
        ws["undo"] = (ws["undo"] + [_snapshot(ws)])[-HISTORY:]
        snap = ws["redo"].pop()
        ws["title"], ws["items"] = snap["title"], snap["items"]
        _write(ws)
        return ws


def add_chat(ws_id: str, role: str, text: str, extra: dict | None = None) -> None:
    """Keep the last MAX_CHAT messages of the workspace's conversation (not an undoable change)."""
    with _lock:
        ws = _read(check_id(ws_id))
        ws["chat"] = (ws.get("chat") or [])[-(MAX_CHAT - 1):] + [dict({"role": role, "text": str(text)[:MAX_BRIEF]}, **(extra or {}))]
        _write(ws)


# ------------------------------------------------------------------ layout
def _clamp(v, lo: int, hi: int, default: int) -> int:
    try:
        v = int(v)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, v))


def pack_layout(items: list) -> list:
    """Items placed on the 40-column grid without overlap: items marked `placed` keep their spot when it is free and
    inside the grid; every other one goes to the lowest, then left-most, free spot (deterministic)."""
    occupied: set = set()

    def free(x, y, w, h):
        return all((cx, cy) not in occupied for cy in range(y, y + h) for cx in range(x, x + w))

    def take(x, y, w, h):
        occupied.update((cx, cy) for cy in range(y, y + h) for cx in range(x, x + w))

    out = [dict(it) for it in items]
    for it in out:
        dw, dh = SIZES.get(it.get("kind"), (14, 12))
        it["w"] = _clamp(it.get("w"), 4, GRID_COLS, dw)
        it["h"] = _clamp(it.get("h"), 3, 60, dh)
    pending = []
    for it in out:
        x, y = it.get("x"), it.get("y")
        if (it.get("placed") and isinstance(x, int) and isinstance(y, int) and 0 <= x and x + it["w"] <= GRID_COLS
                and 0 <= y and free(x, y, it["w"], it["h"])):
            take(x, y, it["w"], it["h"])
        else:
            it.pop("placed", None)
            pending.append(it)
    for it in pending:
        w, h = it["w"], it["h"]
        y = 0
        while True:
            spot = next((x for x in range(0, GRID_COLS - w + 1) if free(x, y, w, h)), None)
            if spot is not None:
                it["x"], it["y"] = spot, y
                take(spot, y, w, h)
                break
            y += 1
    return out


def overlaps(items: list) -> bool:
    seen: set = set()
    for it in items:
        cells = {(cx, cy) for cy in range(it["y"], it["y"] + it["h"]) for cx in range(it["x"], it["x"] + it["w"])}
        if cells & seen:
            return True
        seen |= cells
    return False


# ------------------------------------------------------------------ item checks
def _new_item_id(ws: dict, prefix: str) -> str:
    used = {it.get("id") for it in ws["items"]}
    n = 1
    while f"{prefix}{n}" in used:
        n += 1
    return f"{prefix}{n}"


def _counts(ws: dict) -> tuple:
    cards = sum(1 for it in ws["items"] if it.get("kind") == "card")
    return cards, len(ws["items"])


def _check_room(ws: dict, kind: str) -> None:
    cards, total = _counts(ws)
    if total >= MAX_ITEMS:
        raise WorkspaceError(f"A workspace holds at most {MAX_ITEMS} items; remove one first.", "limit")
    if kind == "card" and cards >= MAX_CARDS:
        raise WorkspaceError(f"A workspace holds at most {MAX_CARDS} live data cards; remove one first.", "limit")


def _param_value(name: str, v, coverage: str):
    if isinstance(v, bool):
        v = "yes" if v else "no"
    if isinstance(v, (int, float)):
        if finite(v) is None:
            raise WorkspaceError(f"Parameter {name!r} is not a finite number.")
        v = str(v)
    if not isinstance(v, str):
        raise WorkspaceError(f"Parameter {name!r} must be text, a number or true/false.")
    v = v.strip()
    if len(v) > MAX_PARAM or any(ord(c) < 32 for c in v) or _HTML.search(v):
        raise WorkspaceError(f"Parameter {name!r} is not a plain value.")
    if name in SYMBOL_PARAMS and v:
        parts = [p.strip() for p in v.split(",")] if name == "symbols" else [v]
        if len(parts) > 20 or not all(TICKER_RE.match(p) for p in parts):
            raise WorkspaceError(f"Parameter {name!r} must be a ticker (e.g. AAPL, SAP.DE).")
        if coverage == "us_only" and any(_NON_US.search(p) for p in parts):
            raise WorkspaceError(f"This card covers U.S. SEC filers only; {v} is listed elsewhere.", "not_covered")
    return v


def validate_card(spec: dict, catalog: dict | None = None) -> dict:
    """A card item from a tool's arguments (widgetId, backend, params, title), or WorkspaceError."""
    if not isinstance(spec, dict):
        raise WorkspaceError("A card must be an object.")
    wid, backend = spec.get("widgetId"), spec.get("backend")
    if not isinstance(wid, str) or not WIDGET_RE.match(wid):
        raise WorkspaceError("widgetId must be a card id from find_widgets.")
    cat = catalog if catalog is not None else widget_catalog()
    if backend is None:
        backend = next((b for b, w in cat if w == wid), None)
    entry = cat.get((backend, wid)) if isinstance(backend, str) else None
    if entry is None:
        raise WorkspaceError(f"Unknown card {wid!r}: use a widgetId returned by find_widgets.", "not_found")
    params = spec.get("params") or {}
    if not isinstance(params, dict):
        raise WorkspaceError("params must be an object.")
    if len(params) > 12:
        raise WorkspaceError("Too many parameters.")
    clean = {}
    for k, v in params.items():
        if not isinstance(k, str) or not PARAM_RE.match(k) or k not in entry["params"]:
            raise WorkspaceError(f"The card {wid!r} takes no parameter {str(k)[:40]!r}"
                                 + (f" (it takes: {', '.join(sorted(entry['params']))})." if entry["params"] else "."))
        if v is None:
            continue
        clean[k] = _param_value(k, v, entry.get("coverage", "general"))
    item = {"kind": "card", "backend": backend, "widgetId": wid, "params": clean,
            "title": _clean_title(spec.get("title"), entry.get("title") or wid) or wid,
            "coverage": entry.get("coverage", "general"),
            "w": _clamp(spec.get("w"), 4, GRID_COLS, _clamp(entry.get("w"), 4, GRID_COLS, 14)),
            "h": _clamp(spec.get("h"), 3, 60, _clamp(entry.get("h"), 3, 60, 16))}
    return item


def add_card(ws_id: str, spec: dict, catalog: dict | None = None) -> tuple:
    item = validate_card(spec, catalog)

    def fn(ws):
        _check_room(ws, "card")
        item["id"] = _new_item_id(ws, "c")
        ws["items"].append(item)
        return item["id"]
    return _mutate(ws_id, fn)


def _find(ws: dict, item_id) -> dict:
    if not isinstance(item_id, str) or not ITEM_ID_RE.match(item_id):
        raise WorkspaceError("Invalid item id.")
    for it in ws["items"]:
        if it.get("id") == item_id:
            return it
    raise WorkspaceError(f"No item {item_id!r} in this workspace.", "not_found")


def update_card(ws_id: str, item_id: str, changes: dict, catalog: dict | None = None) -> tuple:
    if not isinstance(changes, dict):
        raise WorkspaceError("changes must be an object.")

    def fn(ws):
        it = _find(ws, item_id)
        if it.get("kind") != "card":
            raise WorkspaceError("Only a card's parameters, title and size can be changed.")
        spec = {"widgetId": it["widgetId"], "backend": it["backend"], "params": dict(it.get("params") or {}),
                "title": it.get("title"), "w": it.get("w"), "h": it.get("h")}
        if "params" in changes:
            if not isinstance(changes["params"], dict):
                raise WorkspaceError("params must be an object.")
            spec["params"].update(changes["params"])
        for k in ("title", "w", "h"):
            if k in changes and changes[k] is not None:
                spec[k] = changes[k]
        new = validate_card(spec, catalog)
        for k in ("params", "title", "w", "h", "coverage"):
            it[k] = new[k]
        it.pop("placed", None)
        return item_id
    return _mutate(ws_id, fn)


def remove_item(ws_id: str, item_id: str) -> tuple:
    def fn(ws):
        it = _find(ws, item_id)
        ws["items"].remove(it)
        return item_id
    return _mutate(ws_id, fn)


def set_brief(ws_id: str, markdown: str, *, verification: dict | None = None, allowed_urls: list | None = None) -> tuple:
    """Replace the workspace brief (markdown already passed through verify.sanitize_links by the caller)."""
    if not isinstance(markdown, str) or not markdown.strip():
        raise WorkspaceError("The brief must be non-empty markdown.")
    if len(markdown) > MAX_BRIEF:
        raise WorkspaceError(f"The brief is longer than {MAX_BRIEF} characters.")
    if _HTML.search(markdown):
        raise WorkspaceError("The brief cannot contain raw HTML or script links; write markdown.")

    def fn(ws):
        old = next((it for it in ws["items"] if it.get("kind") == "brief"), None)
        if old is None:
            _check_room(ws, "brief")
            old = {"kind": "brief", "id": _new_item_id(ws, "b")}
            ws["items"].insert(0, old)
        old["markdown"] = markdown
        old["verification"] = verification or {"verified": [], "unverified": [], "checked": 0}
        old["allowed_urls"] = list(allowed_urls or [])[:50]
        old.setdefault("w", GRID_COLS)
        old["h"] = max(6, min(30, 6 + len(markdown) // 300))
        old.pop("placed", None)
        return old["id"]
    return _mutate(ws_id, fn)


def _rows_of(payload) -> list:
    rows = payload.get("results") if isinstance(payload, dict) else None
    return rows if isinstance(rows, list) else []


def _sources_of(payload) -> list:
    src = payload.get("sources") if isinstance(payload, dict) else None
    return [s for s in src if isinstance(s, dict)][:10] if isinstance(src, list) else []


def _str_list(v, name: str, limit: int) -> list:
    if not isinstance(v, list) or not v or len(v) > limit or not all(isinstance(x, str) and 0 < len(x) <= 80 for x in v):
        raise WorkspaceError(f"{name} must be a list of 1 to {limit} column names.")
    return list(dict.fromkeys(v))


def add_chart(ws_id: str, spec: dict, cache: dict) -> tuple:
    """A chart bound to one recorded tool answer of this turn: rows of `x_field` and numeric `y_fields` copied from it."""
    if not isinstance(spec, dict):
        raise WorkspaceError("A chart must be an object.")
    for k in ("x", "y", "values", "data", "points", "series"):
        if k in spec:
            raise WorkspaceError("A chart takes no literal numbers: bind it to a tool_call_id and its column names.")
    tid = spec.get("tool_call_id")
    if not isinstance(tid, str) or tid not in cache:
        raise WorkspaceError("tool_call_id must name a data tool answer recorded in this turn.", "not_found")
    rows = _rows_of(cache[tid].get("payload"))
    if not rows or not all(isinstance(r, dict) for r in rows):
        raise WorkspaceError("That tool answer has no table rows to chart.")
    xf = spec.get("x_field")
    if not isinstance(xf, str) or not any(xf in r for r in rows):
        raise WorkspaceError(f"x_field {str(xf)[:40]!r} is not a column of that answer.")
    yfs = _str_list(spec.get("y_fields"), "y_fields", 6)
    out_rows = []
    for r in rows[:MAX_CHART_ROWS]:
        row = {xf: r.get(xf)}
        for y in yfs:
            v = r.get(y)
            if v is not None and (isinstance(v, bool) or finite(v) is None):
                raise WorkspaceError(f"y_field {y!r} is not numeric in that answer.")
            row[y] = v
        out_rows.append(row)
    if not any(r.get(y) is not None for r in out_rows for y in yfs):
        raise WorkspaceError("Those y_fields have no values in that answer.")
    ctype = spec.get("chart_type") or "line"
    if ctype not in ("line", "bar"):
        raise WorkspaceError("chart_type must be line or bar.")
    payload = cache[tid].get("payload") or {}
    item = {"kind": "chart", "title": _clean_title(spec.get("title"), "Chart") or "Chart", "chart_type": ctype,
            "x_field": xf, "y_fields": yfs, "rows": out_rows, "source_tool": cache[tid].get("name"), "tool_call_id": tid,
            "sources": _sources_of(payload), "as_of": payload.get("as_of"), "currency": payload.get("currency")}

    def fn(ws):
        _check_room(ws, "chart")
        item["id"] = _new_item_id(ws, "g")
        ws["items"].append(item)
        return item["id"]
    return _mutate(ws_id, fn)


def add_table(ws_id: str, spec: dict, cache: dict) -> tuple:
    """A table from one recorded tool answer (optionally some columns) or from recorded calc results."""
    if not isinstance(spec, dict):
        raise WorkspaceError("A table must be an object.")
    for k in ("rows", "data", "values", "cells"):
        if k in spec:
            raise WorkspaceError("A table takes no literal values: bind it to a tool_call_id or calc_call_ids.")
    tid, calc_ids = spec.get("tool_call_id"), spec.get("calc_call_ids")
    sources: list = []
    payload: dict = {}
    if tid:
        if not isinstance(tid, str) or tid not in cache:
            raise WorkspaceError("tool_call_id must name a data tool answer recorded in this turn.", "not_found")
        payload = cache[tid].get("payload") or {}
        rows = _rows_of(payload)
        if not rows or not all(isinstance(r, dict) for r in rows):
            raise WorkspaceError("That tool answer has no table rows.")
        cols = spec.get("columns")
        if cols is not None:
            cols = _str_list(cols, "columns", MAX_COLUMNS)
            missing = [c for c in cols if not any(c in r for r in rows)]
            if missing:
                raise WorkspaceError(f"Not columns of that answer: {', '.join(missing)}.")
        else:
            cols = list(dict.fromkeys(k for r in rows[:50] for k in r))[:MAX_COLUMNS]
        out_rows = [{c: r.get(c) for c in cols} for r in rows[:MAX_TABLE_ROWS]]
        sources = _sources_of(payload)
    elif calc_ids:
        ids = _str_list(calc_ids, "calc_call_ids", 20)
        cols = ["label", "expression", "result"]
        out_rows = []
        for i in ids:
            rec = cache.get(i)
            if not rec or rec.get("name") != "calc" or not isinstance(rec.get("payload"), dict):
                raise WorkspaceError(f"{i!r} is not a calc result of this turn.", "not_found")
            p = rec["payload"]
            out_rows.append({"label": p.get("label") or p.get("expression"), "expression": p.get("expression"), "result": p.get("result")})
    else:
        raise WorkspaceError("A table needs tool_call_id or calc_call_ids.")
    for r in out_rows:
        for v in r.values():
            if isinstance(v, str) and _HTML.search(v):
                raise WorkspaceError("That answer holds markup; it cannot be shown as a table.")
    item = {"kind": "table", "title": _clean_title(spec.get("title"), "Table") or "Table", "columns": cols, "rows": out_rows,
            "tool_call_id": tid or None, "sources": sources, "as_of": payload.get("as_of"), "currency": payload.get("currency")}

    def fn(ws):
        _check_room(ws, "table")
        item["id"] = _new_item_id(ws, "t")
        ws["items"].append(item)
        return item["id"]
    return _mutate(ws_id, fn)


def update(ws_id: str, body: dict) -> dict:
    """The page's own edits: {title?, layout?: [{id, x, y, w, h}], remove?: [ids]}."""
    if not isinstance(body, dict) or not body or set(body) - {"title", "layout", "remove"}:
        raise WorkspaceError("Send {title}, {layout: [{id, x, y, w, h}]} and/or {remove: [ids]}.")

    def fn(ws):
        if "title" in body:
            ws["title"] = _clean_title(body["title"]) or ws["title"]
        for item_id in body.get("remove") or []:
            ws["items"].remove(_find(ws, item_id))
        lay = body.get("layout")
        if lay is not None:
            if not isinstance(lay, list) or len(lay) > MAX_ITEMS:
                raise WorkspaceError("layout must be a list of {id, x, y, w, h}.")
            for p in lay:
                if not isinstance(p, dict):
                    raise WorkspaceError("layout must be a list of {id, x, y, w, h}.")
                it = _find(ws, p.get("id"))
                vals = {}
                for k, lo, hi in (("x", 0, GRID_COLS - 1), ("y", 0, 10_000), ("w", 4, GRID_COLS), ("h", 3, 60)):
                    v = p.get(k, it.get(k))
                    if not isinstance(v, int) or isinstance(v, bool) or not lo <= v <= hi:
                        raise WorkspaceError(f"layout {k} of {it['id']} is out of range.")
                    vals[k] = v
                if vals["x"] + vals["w"] > GRID_COLS:
                    raise WorkspaceError(f"{it['id']} would leave the {GRID_COLS}-column grid.")
                it.update(vals, placed=True)
            placed = [it for it in ws["items"] if it.get("placed")]
            if overlaps(placed):
                raise WorkspaceError("Those positions overlap.")
        return None
    ws, _ = _mutate(ws_id, fn)
    return ws


# ------------------------------------------------------------------ export
def _slug(title: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (title or "").lower()).strip("-")[:32].strip("-")
    return s or "workspace"


def to_user_dashboard(ws: dict) -> dict:
    """{"id": "user:<slug>", "dashboard": {...}} with only the validated cards as tab items and the brief, charts and
    tables (all data-bound) as aiBlocks. The page saves it through its own state save; nothing is written here."""
    cat = widget_catalog()
    items, blocks = [], []
    for it in pack_layout(ws.get("items") or []):
        if it.get("kind") == "card":
            try:
                ok = validate_card({k: it.get(k) for k in ("widgetId", "backend", "params", "title", "w", "h")}, cat)
            except WorkspaceError:
                continue
            items.append({"uid": f"ai-{it['id']}", "widgetId": ok["widgetId"], "backend": ok["backend"], "params": ok["params"],
                          "title": ok["title"], "x": it["x"], "y": it["y"], "w": it["w"], "h": it["h"], "groups": []})
        elif it.get("kind") in ("brief", "chart", "table"):
            blocks.append({k: v for k, v in it.items() if k != "placed"})
    slug = _slug(ws.get("title") or "")
    did = f"user:{slug}-{str(ws.get('id', ''))[-6:]}"
    dash = {"id": did, "name": ws.get("title") or "AI workspace", "description": "", "source": "user",
            "tabs": [{"id": "main", "name": "Workspace", "items": items}], "groups": [], "aiBlocks": blocks,
            "aiWorkspace": ws.get("id")}
    return {"id": did, "dashboard": dash}
