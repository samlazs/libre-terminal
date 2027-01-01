"""AI workspaces: typed canvases stored as local/ai/workspaces/<id>.json, never in the saved layout (state.json).

Items are of five kinds, each checked before it is stored:
  card   a real terminal card: its widget id and backend must exist in local/dashboards.json or the /x/ catalog
         (xwidgets.widgets()), its parameters must be ones that card takes, symbols must look like tickers and a
         U.S.-only card is refused for a listing elsewhere (contract.COVERAGE). At most MAX_CARDS live data cards.
  brief  markdown written in the turn, without raw HTML, links limited by verify.sanitize_links.
  chart  rows copied from recorded tool answers of the turn (tool_call_id + x_field + y_fields, extra_series from other
         answers); reference lines computed here from those rows or taken from calc results: never numbers the model
         typed itself. A dataset id (a stored answer of this or a recent turn, or a derived d1) binds every stored row:
         the item keeps a live binding {view, tool, params, x, y} (raw view) or the recipe (derived), and a snapshot
         downsampled by LTTB to MAX_SNAPSHOT_POINTS per series (MAX_SNAPSHOT_BYTES of snapshots per workspace).
  table  rows copied from one recorded tool answer (optionally left-joined with others) or from calc results.
  kpi    a strip of 1-6 tiles, each one cell of a recorded answer or one calc result (and an optional bound delta).
Formats are declared, never inferred from values: usd_compact is raw dollars, bn_usd / mn_usd are figures already in
billions / millions, percent is already in percent and fraction_pct a decimal shown as a percent.
Every change is one step to undo, all changes of one answer together (desk.py, which also holds the grid). An answer
never moves, changes or removes a block the person touched while it was being written.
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

from . import desk

ID_RE = re.compile(r"^[a-z0-9_-]{4,40}$")
ITEM_ID_RE = re.compile(r"^[a-z0-9_-]{1,40}$")
TICKER_RE = re.compile(r"^[A-Za-z0-9^][A-Za-z0-9.^=_-]{0,23}$")
WIDGET_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,120}$")
PARAM_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,40}$")
_HTML = re.compile(r"<\s*[A-Za-z!/?]|javascript:|vbscript:|data:text/html", re.I)
GRID_COLS = 40
MAX_CARDS = 12
MAX_ITEMS = 24
MAX_WORKSPACES = 200
HISTORY = desk.HISTORY
MAX_BRIEF = 24_000
MAX_TITLE = 120
MAX_PARAM = 200
MAX_CHART_ROWS = 500            # rows of a chart bound to an answer that is not a stored dataset
MAX_SNAPSHOT_POINTS = 1_500     # points per series kept in a store-bound chart's persisted snapshot (LTTB)
MAX_SNAPSHOT_BYTES = 2 * 1024 * 1024    # serialized snapshot rows of store-bound items per workspace
MAX_TABLE_ROWS = 200
MAX_COLUMNS = 12
MAX_JOIN_COLUMNS = 20
MAX_CALC_ROWS = 60
MAX_CHAT = 20
MAX_TILES = 6
KINDS = ("card", "brief", "chart", "table", "kpi")
SIZES = {"brief": (20, 15), "chart": (20, 15), "table": (20, 15), "card": (14, 16), "kpi": (GRID_COLS, 6)}
FORMATS = ("number", "int", "usd", "currency", "usd_compact", "bn_usd", "mn_usd", "percent", "fraction_pct", "bp", "multiple")
DELTA_FORMATS = FORMATS + ("delta_pct", "delta_fraction_pct", "delta_bp")
CHART_TYPES = ("line", "bar", "stacked_bar", "combo", "scatter")
REF_STATS = ("mean", "median", "plus_1sd", "minus_1sd")
_LITERAL_KEYS = ("x", "y", "values", "value", "data", "points", "series", "delta", "rows", "cells")
SYMBOL_PARAMS = frozenset(contract.COVERAGE_PARAMS) - {"currency", "cusip", "pair"}
_NON_US = re.compile(r"\.(?:[A-Za-z]{2,4}|[LTFVltfv])$|^\d+\.|^\^|=")     # Yahoo suffixes (SAP.DE, 7203.T, VOD.L), indices, FX

_lock = threading.RLock()
_cat_cache: dict = {}
_live: set = set()              # answers being written now; after a restart no desk is still waiting for one


class WorkspaceError(ValueError):
    """A refused change: kind is input (bad request), not_found, limit or conflict."""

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
    for wid, spec in (data.get("cardReads") or {}).items() if isinstance(data, dict) else ():
        e = out.get(("v5", wid))
        if e and isinstance(spec, dict):
            e["read"] = spec
            e["formats"] = ((data.get("columns") or {}).get(wid) or {}).get("f") or {}          # how the card shows its columns
            e["param_specs"] = [dict(rule, name=name) for name, rule in spec["params"].items() if name != "provider"]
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


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _write(ws: dict) -> None:
    p = _path(ws["id"])
    ws["rev"] = int(ws.get("rev") or 0) + 1          # every write counts: a page never takes an older desk for the newer one
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".ws-", suffix=".tmp", dir=str(p.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            json.dump(ws, f, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        local_paths.replace_file(tmp, p)
        _rows.pop(p, None)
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
    if (ws.get("_open") or {}).get("turn") not in _live:
        ws.pop("_open", None)
    # S11a and 1.9: no surprise notifications for old answers. A question left by
    # a dead process stays interrupted even after a follow-up is asked.
    ws.setdefault("archived", False)
    ws.setdefault("unread", False)
    last = ws["chat"][-1] if ws["chat"] else {}
    if not ws.get("_open") and last.get("role") == "user" and last.get("turn_id"):
        top = _step_view(ws["undo"]) if ws.get("v") == desk.FORMAT else None
        changes = top if top and top.get("turn") == last["turn_id"] else None
        _append(ws, {"role": "assistant", "text": "", "outcome": "lost", "turn_id": last["turn_id"],
                     **({"changes": changes} if changes else {})})
        ws["unread"] = True
    return desk.migrate(ws)


def _step_view(steps: list):
    return {k: steps[-1].get(k) for k in ("id", "by", "turn", "added", "changed", "moved", "removed")} if steps else None


def _can_refresh(it: dict) -> bool:
    """Its rows are one answer of the terminal as it came, so the same question can be asked again."""
    return bool(it.get("kind") in ("table", "chart") and (it.get("binding") or {}).get("tool")
                and not any(it.get(k) for k in ("recipe", "join_calls", "extra_series", "ref_lines")))


def _shown(it: dict) -> dict:
    out = {k: v for k, v in it.items() if not k.startswith("_")}
    if it.get("kind") not in ("brief", "card"):
        out.update(sig=desk.data_sig(it), can_refresh=_can_refresh(it))
    return out


def activity(ws: dict) -> dict:
    last = ws["chat"][-1] if ws.get("chat") else {}
    running = (ws.get("_open") or {}).get("turn")
    state = last.get("outcome") or ("lost" if last.get("role") == "user" else "complete" if last else "empty")
    return {"writing": bool(running), "turn_id": running or last.get("turn_id"),
            "state": "running" if running else "waiting" if last.get("needs_reply") else state,
            "archived": ws.get("archived", False), "unread": ws.get("unread", False)}


def mark(ws_id: str, body: dict) -> dict:
    """Only the answer actually seen can be marked read or filed away."""
    with _lock:
        ws = _read(check_id(ws_id))
        if ws.get("_open") or activity(ws)["turn_id"] != body.get("turn_id"):
            raise WorkspaceError("The desk changed. Open it again.", "conflict")
        if isinstance(body.get("archived"), bool):
            ws["archived"] = body["archived"]
        elif body.get("read") is True:
            if not ws["unread"]:
                return ws
            ws["unread"] = False
        else:
            raise WorkspaceError("Choose read or archived.")
        _write(ws)
        return ws


def public(ws: dict) -> dict:
    """The workspace as the page sees it: the last step instead of the history, and a short word for each block's data."""
    out = {k: v for k, v in ws.items() if k not in ("undo", "redo") and not k.startswith("_")}
    out["items"] = [_shown(it) for it in ws.get("items", [])]
    out.update(activity(ws))
    out["undo_step"], out["redo_step"] = _step_view(ws.get("undo") or []), _step_view(ws.get("redo") or [])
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
        now = _now()
        ws = {"id": ws_id, "v": desk.FORMAT, "title": _clean_title(title, "Untitled workspace") or "Untitled workspace",
              "created": now, "updated": now, "archived": False, "unread": False, "items": [], "chat": [], "undo": [], "redo": []}
        _write(ws)
        return ws


def get(ws_id: str) -> dict:
    with _lock:
        return _read(check_id(ws_id))


_rows: dict = {}


def list_all() -> list:
    out = []
    d = ws_dir()
    if not d.is_dir():
        return out
    # A poll should not decode hundreds of charts and undo histories.
    with _lock:
        paths = {p for p in d.glob("*.json") if ID_RE.match(p.stem)}
        for p in _rows.keys() - paths:
            del _rows[p]
        for p in sorted(paths):
            try:
                stamp = p.stat().st_mtime_ns
                if p not in _rows or _rows[p][0] != stamp:
                    ws = _read(p.stem)
                    _rows[p] = stamp, {"id": ws["id"], "title": ws.get("title"), "updated": ws.get("updated"),
                                       "items": len(ws["items"]), "rev": ws.get("rev", 0), **activity(ws)}
                out.append(dict(_rows[p][1]))
            except (OSError, WorkspaceError):  # lt-allow: one unreadable desk must not hide the rest of the list
                continue
    out.sort(key=lambda w: str(w.get("updated") or ""), reverse=True)
    return out


def delete(ws_id: str) -> bool:
    with _lock:
        p = _path(ws_id)
        if _read(ws_id).get("_open"):
            raise WorkspaceError("Stop the answer before deleting this desk.", "conflict")
        try:
            p.unlink()
            return True
        except FileNotFoundError:
            raise WorkspaceError("No such workspace.", "not_found") from None


def _mutate(ws_id: str, fn, *, turn: str | None = None, hand: bool = False, same: tuple = (), first=None):
    """Load, apply fn(ws) -> result, find places, remember the step, write. Returns (ws, result).

    An answer's new blocks go to free places and move nothing; one it moves pushes others aside, but none the person has
    touched meanwhile. The person's own change packs the grid as every dashboard does. `first` is the block they dragged.
    `same` names blocks whose accepted content must survive undoing the answer."""
    def change(ws, before):
        result = fn(ws)
        was = {it["id"]: it for it in before["items"]}
        for it in ws["items"]:
            dw, dh = SIZES.get(it.get("kind"), (14, 12))
            it["w"], it["h"] = _clamp(it.get("w"), desk.MIN_W, GRID_COLS, dw), _clamp(it.get("h"), desk.MIN_H, 60, dh)
        moved = [it["id"] for it in ws["items"] if it["id"] not in was
                 or any(it.get(k) != was[it["id"]].get(k) for k in desk.PLACE)]
        if turn and _made_at_once(ws, before, turn):
            desk.arrange(ws["items"])
        else:
            desk.place_new(ws["items"], [i for i in moved if i not in was])
            for i in moved if not hand else ():
                if i in was:
                    desk.push_aside(ws["items"], i, (ws.get("_open") or {}).get("touched") or ())
        if hand:
            desk.compact(ws["items"], first)
        return result, moved

    with _lock:
        ws = _read(check_id(ws_id))
        before = desk.state(ws)
        result, moved = change(ws, before)
        now = desk.state(ws)
        if now != before:
            here = {it["id"]: desk.content(it) for it in before["items"]}

            def replay(base):
                mine = {it["id"]: desk.content(it) for it in base["items"]}
                if any(mine.get(i) != here.get(i) for i in same):
                    # The person took over a block the answer already changed. Preserve the
                    # accepted content on its old footprint, without replaying stale preconditions.
                    for it in base["items"]:
                        if it["id"] in same:
                            fresh = _find(now, it["id"])
                            saved = {k: it[k] for k in desk.PLACE}
                            it.clear()
                            it.update(fresh, **saved)
                    return base
                try:
                    replayed, _ = change(base, json.loads(json.dumps(base)))
                    if isinstance(result, str) and result not in here and replayed != result:
                        # An answer added a card first. Keep the library card's id for later edits.
                        _find(base, replayed)["id"] = result
                except WorkspaceError:  # lt-allow: what does not fit the desk as it was before the answer stays part of the answer's step
                    return None
                return base
            if hand and ws.get("_open"):
                edited = [i for i, c in here.items() if c != {it["id"]: desk.content(it) for it in ws["items"]}.get(i)]
                ws["_open"]["touched"] = sorted({*ws["_open"]["touched"], *edited, *([first] if first else moved)})
            desk.record(ws, before, turn=turn, hand=hand, replay=replay)
            ws["updated"] = _now()
            _write(ws)
        return ws, result


def _made_at_once(ws: dict, before: dict, turn: str) -> bool:
    """True while an answer fills an empty desk, gives no block a place of its own and the person has touched none."""
    top = ws["undo"][-1] if ws["undo"] else {}
    empty = not top.get("order") if top.get("turn") == turn else not before["items"]
    return empty and not (ws.get("_open") or {}).get("touched") and all(it.get("_auto") for it in ws["items"])


def begin_turn(ws_id: str, turn: str, only: str | None = None, *, rev=None, question=None) -> None:
    """An answer starts: from now on, blocks the person touches are theirs. only: the one block the question is about."""
    with _lock:
        ws = _read(check_id(ws_id))
        if rev is not None and ws.get("rev") != rev:
            raise WorkspaceError("The desk changed. Review the question before sending.", "conflict")
        if only:
            _find(ws, only)
        if ws.get("_open"):
            raise WorkspaceError("An answer is already being written.", "conflict")
        if question:
            _append(ws, question)
            ws.update(archived=False, unread=False, updated=_now())
        ws["_open"] = {"turn": turn, "touched": [], "only": only}
        _write(ws)
        _live.add(turn)


def finish_turn(ws_id: str, turn: str, reply=None) -> dict:
    """An answer ends, whichever way: close the gaps it left, note what its texts were written from, and say what it did:
    {step, added, changed, moved, removed}, empty when it left the desk as it was."""
    with _lock:
        ws = _read(check_id(ws_id))
        _live.discard(turn)
        mine = (ws.get("_open") or {}).get("turn") == turn
        touched = ws["_open"]["touched"] if mine else ()
        if mine:
            ws.pop("_open")
        if ws["undo"] and ws["undo"][-1].get("turn") == turn:
            before = desk.state(ws)
            desk.compact(ws["items"], fixed=touched)
            if _made_at_once(ws, before, turn) and not touched:
                desk.fill(ws["items"])
            for it in ws["items"]:
                it.pop("_auto", None)
            desk.note_basis(ws, turn)
            if desk.state(ws) != before:
                desk.record(ws, before, turn=turn)
        if not mine:
            return {}
        top = _step_view(ws["undo"])
        changes = top if top and top.get("turn") == turn else {}
        if reply is not None:
            if changes:
                reply["changes"] = changes
            elif not reply["text"].strip() and not reply.get("error"):
                reply.update(outcome="failed", error="The AI returned no answer and made no changes.")
            _append(ws, reply)
            ws.update(unread=True, updated=_now())
        _write(ws)
        return changes


def _guard(ws: dict, turn, item_id=None) -> None:
    """Refuse an answer's change to a block the person touched meanwhile, or to any but the one the question is about."""
    now = ws.get("_open") or {}
    if not turn or now.get("turn") != turn:
        return
    if item_id in now["touched"]:
        raise WorkspaceError(f"The person changed {item_id} while you were working: leave it as it is and say so.", "conflict")
    if now.get("only") and item_id != now["only"]:
        raise WorkspaceError(f"This question is about {now['only']} only: change nothing else.", "conflict")


def _step(ws_id: str, source: str, target: str, step) -> dict:
    with _lock:
        ws = _read(check_id(ws_id))
        if ws.get("_open"):
            raise WorkspaceError("An answer is being written on this desk. Undo is possible when it has ended.", "conflict")
        if not ws[source]:
            raise WorkspaceError(f"Nothing to {source}.", "input")
        if step is not None and ws[source][-1].get("id") != step:
            raise WorkspaceError("This desk changed in another window. Look at it again.", "conflict")
        desk.swap(ws, source, target)
        ws["updated"] = _now()
        _write(ws)
        return ws


def undo(ws_id: str, step=None) -> dict:
    return _step(ws_id, "undo", "redo", step)


def redo(ws_id: str, step=None) -> dict:
    return _step(ws_id, "redo", "undo", step)


def remember_handles(ws_id, calls, derived):
    """Keep the counters even when old chat messages and datasets roll off."""
    with _lock:
        ws = _read(check_id(ws_id))
        ws["_handles"] = {"t": calls, "d": derived}
        _write(ws)


def _append(ws, message):
    ws["chat"] = ws["chat"][-(MAX_CHAT - 1):] + [{**message, "text": str(message["text"])[:MAX_BRIEF]}]


def add_chat(ws_id: str, role: str, text: str, extra: dict | None = None) -> None:
    """Keep the last MAX_CHAT messages of the workspace's conversation (not an undoable change)."""
    with _lock:
        ws = _read(check_id(ws_id))
        _append(ws, {"role": role, "text": text, **(extra or {})})
        _write(ws)


# ------------------------------------------------------------------ layout
def _clamp(v, lo: int, hi: int, default: int) -> int:
    try:
        v = int(v)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, v))


def pack_layout(items: list) -> list:
    """Every block in the first free place (deterministic)."""
    out = [dict(it, id=it.get("id") or f"_{n}") for n, it in enumerate(items)]
    for it in out:
        dw, dh = SIZES.get(it.get("kind"), (14, 12))
        it["w"], it["h"] = _clamp(it.get("w"), desk.MIN_W, GRID_COLS, dw), _clamp(it.get("h"), desk.MIN_H, 60, dh)
    desk.place_new(out, [it["id"] for it in out])
    return out


_GRID_BOUNDS = (("x", 0, GRID_COLS - 4), ("y", 0, 10_000), ("w", 4, GRID_COLS), ("h", 3, 60))


def _grid_int(spec: dict, k: str, lo: int, hi: int):
    v = spec.get(k)
    if v is None:
        return None
    if not isinstance(v, int) or isinstance(v, bool) or not lo <= v <= hi:
        raise WorkspaceError(f"{k} must be a whole number from {lo} to {hi}.")
    return v


def apply_position(item: dict, spec: dict, *, require_pair: bool = True) -> None:
    """Copy w / h and an asked-for slot (x and y) from a tool's arguments onto an item. It gets the slot when it is free,
    else the next free place (desk.place_new)."""
    vals = {k: _grid_int(spec, k, lo, hi) for k, lo, hi in _GRID_BOUNDS}
    for k in ("w", "h"):
        if vals[k] is not None:
            item[k] = vals[k]
    x, y = vals["x"], vals["y"]
    if x is None and y is None:
        return
    if require_pair and (x is None or y is None):
        raise WorkspaceError("Give both x and y to place an item (or neither to let the grid place it).")
    x = item.get("x") if x is None else x
    y = item.get("y") if y is None else y
    if not isinstance(x, int) or not isinstance(y, int):
        raise WorkspaceError("Give both x and y to place this item.")
    w = item.get("w") if isinstance(item.get("w"), int) else SIZES.get(item.get("kind"), (14, 12))[0]
    if x + w > GRID_COLS:
        raise WorkspaceError(f"x {x} + width {w} would leave the {GRID_COLS}-column grid.")
    item.update(x=x, y=y)
    item.pop("_auto", None)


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
    if ws.get("_open") and ws["undo"] and ws["undo"][-1].get("turn") == ws["_open"]["turn"]:
        used.update(ws["undo"][-1]["order"])  # an item removed by this answer can come back with Undo
    n = 1
    while f"{prefix}{n}" in used:
        n += 1
    return f"{prefix}{n}"


def _counts(ws: dict) -> tuple:
    cards = sum(1 for it in ws["items"] if it.get("kind") == "card")
    return cards, len(ws["items"])


def _check_room(ws: dict, kind: str, replacing: dict | None = None) -> None:
    cards, total = _counts(ws)
    if replacing is not None:
        total, cards = total - 1, cards - (replacing.get("kind") == "card")
    if total >= MAX_ITEMS:
        raise WorkspaceError(f"A workspace holds at most {MAX_ITEMS} items; remove one first.", "limit")
    if kind == "card" and cards >= MAX_CARDS:
        raise WorkspaceError(f"A workspace holds at most {MAX_CARDS} live data cards; remove one first.", "limit")


def _put(ws: dict, item: dict, prefix: str, spec: dict, turn, fit=None) -> str:
    """Add the item, or put it in the place of the block named replace_item_id (which keeps its id, place and size)."""
    rid = spec.get("replace_item_id")
    old = _find(ws, rid) if rid else None
    if old is not None and old.get("kind") == "brief":
        raise WorkspaceError("Change a text with workspace_set_brief.")
    _guard(ws, turn, rid)
    _check_room(ws, item["kind"], old)
    at = len(ws["items"]) if old is None else ws["items"].index(old)
    ws["items"][at:at + 1] = []
    if fit:
        fit(ws)
    item["id"] = rid or _new_item_id(ws, prefix)
    if turn:
        item["turn"] = turn
    if old is not None:
        item.update({k: old[k] for k in desk.PLACE if spec.get(k) is None})
    if spec.get("x") is None and (old is None or old.get("_auto")):
        item["_auto"] = True
    ws["items"].insert(at, item)
    return item["id"]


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


def add_card(ws_id: str, spec: dict, catalog: dict | None = None, *, recipient=None, turn=None, hand=False) -> tuple:
    item = validate_card(spec, catalog)
    if recipient:
        item["_recipient"] = recipient
    apply_position(item, spec)

    def fn(ws):
        return _put(ws, dict(item), "c", spec, turn)
    return _mutate(ws_id, fn, turn=turn, hand=hand)


def _find(ws: dict, item_id) -> dict:
    if not isinstance(item_id, str) or not ITEM_ID_RE.match(item_id):
        raise WorkspaceError("Invalid item id.")
    for it in ws["items"]:
        if it.get("id") == item_id:
            return it
    raise WorkspaceError(f"No item {item_id!r} in this workspace.", "not_found")


def update_card(ws_id: str, item_id: str, changes: dict, catalog: dict | None = None, *, recipient=None, turn=None,
                hand=False) -> tuple:
    if not isinstance(changes, dict):
        raise WorkspaceError("changes must be an object.")

    unknown = set(changes) - {"params", "title", "x", "y", "w", "h"}
    if unknown:
        raise WorkspaceError(f"Cannot change {', '.join(sorted(map(str, unknown)))} of an item.")

    def fn(ws):
        it = _find(ws, item_id)
        _guard(ws, turn, item_id)
        pos = {k: changes[k] for k in ("x", "y", "w", "h") if changes.get(k) is not None}
        if it.get("kind") == "card":
            spec = {"widgetId": it["widgetId"], "backend": it["backend"], "params": dict(it.get("params") or {}),
                    "title": it.get("title"), "w": it.get("w"), "h": it.get("h")}
            if "params" in changes:
                if not isinstance(changes["params"], dict):
                    raise WorkspaceError("params must be an object.")
                spec["params"].update(changes["params"])
                spec["params"] = {k: v for k, v in spec["params"].items() if v is not None}
            if changes.get("title") is not None:
                spec["title"] = changes["title"]
            new = validate_card(spec, catalog)
            if ("title" in changes or "params" in changes) and it.get("_recipient") != recipient:
                it.pop("_recipient", None)
            for k in ("params", "title", "coverage"):
                it[k] = new[k]
        else:
            if changes.get("params") is not None:
                raise WorkspaceError("Only a card has parameters; a chart, table, KPI strip or brief can change its title, "
                                     "position and size.")
            if changes.get("title") is not None:
                it["title"] = _clean_title(changes["title"], it.get("title") or "") or it.get("title")
                if it.get("_recipient") != recipient:
                    it.pop("_recipient", None)
        apply_position(it, pos, require_pair=False)
        return item_id
    return _mutate(ws_id, fn, turn=turn, hand=hand, same=(item_id,) if {"params", "title"} & set(changes) else ())


def remove_item(ws_id: str, item_id: str, *, turn=None) -> tuple:
    def fn(ws):
        it = _find(ws, item_id)
        _guard(ws, turn, item_id)
        ws["items"].remove(it)
        return item_id
    return _mutate(ws_id, fn, turn=turn)


def _check_text(markdown) -> None:
    if not isinstance(markdown, str) or not markdown.strip():
        raise WorkspaceError("The brief must be non-empty markdown.")
    if len(markdown) > MAX_BRIEF:
        raise WorkspaceError(f"The brief is longer than {MAX_BRIEF} characters.")
    if _HTML.search(markdown):
        raise WorkspaceError("The brief cannot contain raw HTML or script links; write markdown.")


def _text_rows(markdown: str, w: int) -> int:
    """Rows a text of this width needs, so that a short one shows whole and a long one scrolls."""
    lines = sum(1 + len(line) // max(20, int(w * 6.2)) for line in markdown.splitlines() if line.strip())
    gaps = markdown.count("\n\n") * 0.35
    return max(8, min(26, round(3.5 + lines * 1.15 + gaps)))


def set_brief(ws_id: str, markdown: str, *, verification: dict | None = None, allowed_urls: list | None = None,
              spec: dict | None = None, recipient=None, turn=None) -> tuple:
    """Write the desk's text, or change it in place (markdown already passed through verify.sanitize_links by the caller).
    A text the person edited stays: the answer's text becomes a block of its own, unless the question is about that text."""
    _check_text(markdown)
    spec = {k: v for k, v in (spec or {}).items() if k in ("title", "item_id", *desk.PLACE)}

    def fn(ws):
        now = ws.get("_open") or {}
        texts = {it["id"]: it for it in ws["items"] if it.get("kind") == "brief"}
        free = [i for i, it in texts.items() if not it.get("edited_at") and i not in now.get("touched", ())]
        if spec.get("item_id") and _find(ws, spec["item_id"]) and spec["item_id"] not in texts:
            raise WorkspaceError(f"{spec['item_id']} is not a text.")
        pick = now["only"] if now.get("only") in texts else spec.get("item_id") or (free[-1] if free else None)
        old = texts.get(pick) if pick in free or pick == now.get("only") else None
        _guard(ws, turn, old["id"] if old else None)
        if old is None:
            _check_room(ws, "brief")
            old = {"kind": "brief", "id": _new_item_id(ws, "b")}
            ws["items"].insert(0, old)
            w = spec.get("w") if isinstance(spec.get("w"), int) else SIZES["brief"][0]
            old.update(w=w, h=_text_rows(markdown, w), **({"_auto": True} if spec.get("x") is None else {}))
        for k in ("edited_at", "basis", "_recipient"):
            old.pop(k, None)
        old.update(markdown=markdown, written_at=_now(), allowed_urls=list(allowed_urls or [])[:50],
                   verification=verification or {"figures": [], "verified": [], "unverified": [], "checked": 0},
                   title=_clean_title(spec.get("title"), old.get("title") or "Summary") or "Summary")
        old.update({**({"turn": turn} if turn else {}), **({"_recipient": recipient} if recipient else {})})
        apply_position(old, spec)
        return old["id"]
    return _mutate(ws_id, fn, turn=turn)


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


def _refuse_literals(spec: dict, keys, what: str) -> None:
    """Refuse typed data. x and y as whole numbers are a grid slot (apply_position), anything else is literal data."""
    for k in keys:
        if k in ("x", "y") and (spec.get(k) is None or (isinstance(spec[k], int) and not isinstance(spec[k], bool))):
            continue
        if k in spec:
            raise WorkspaceError(f"{what} takes no literal numbers ({k!r}): bind it to a tool_call_id and its column names.")


def _recorded(cache: dict, tid, what: str = "tool_call_id") -> dict:
    if not isinstance(tid, str) or tid not in cache or not isinstance(cache[tid], dict):
        raise WorkspaceError(f"{what} must name a data tool answer recorded in this turn.", "not_found")
    if cache[tid].get("is_error"):
        raise WorkspaceError(f"{tid} is an error answer; it has no data to bind.", "input")
    return cache[tid]


def _table_rows(cache: dict, tid, what: str = "tool_call_id") -> tuple:
    rec = _recorded(cache, tid, what)
    payload = rec.get("payload") or {}
    rows = _rows_of(payload)
    if not rows or not all(isinstance(r, dict) for r in rows):
        raise WorkspaceError(f"{tid} has no table rows.")
    return rec, payload, rows


def _is_number(v) -> bool:
    return not isinstance(v, bool) and finite(v) is not None


def _numeric_col(rows: list, field: str, what: str) -> None:
    if not any(field in r for r in rows):
        raise WorkspaceError(f"{what} {field[:40]!r} is not a column of that answer.")
    for r in rows:
        v = r.get(field)
        if v is not None and not _is_number(v):
            raise WorkspaceError(f"{what} {field!r} is not numeric in that answer.")


def _short_label(v, name: str, limit: int = 60):
    if v is None:
        return None
    t = _clean_title(v, "")
    if not t:
        return None
    return t[:limit]


def _format(v, name: str, allowed=FORMATS):
    if v is None:
        return None
    if v not in allowed:
        raise WorkspaceError(f"{name} must be one of: {', '.join(allowed)} (declared, never inferred).")
    return v


def _merge_sources(*lists) -> list:
    out = []
    for lst in lists:
        for s in lst:
            if s not in out and len(out) < 12:
                out.append(s)
    return out


def _calc_values(cache: dict, cid) -> dict:
    """{label: result} of one recorded calc call (single or batch), in order."""
    rec = cache.get(cid) if isinstance(cid, str) else None
    if not rec or rec.get("name") != "calc" or rec.get("is_error") or not isinstance(rec.get("payload"), dict):
        raise WorkspaceError(f"{str(cid)[:40]!r} is not a calc result of this turn.", "not_found")
    p = rec["payload"]
    if p.get("dataset"):
        raise WorkspaceError(f"{cid} is a series calc (dataset {p['dataset']}); bind it with tool_call_id and its columns.")
    pairs = ([(str(r.get("label")), r.get("result")) for r in p.get("results") or [] if isinstance(r, dict)] if p.get("batch")
             else [(str(p.get("label") or p.get("expression")), p.get("result"))])
    out = {}
    for lab, v in pairs:
        if isinstance(v, dict):                          # several named results (bs_greeks): label.delta, ...
            out.update({f"{lab}.{k}": x for k, x in v.items()})
        else:
            out[lab] = v
    return out


def _calc_rows(cache: dict, cid) -> list:
    rec = cache.get(cid) if isinstance(cid, str) else None
    _calc_values(cache, cid)                                    # refuses anything but a calc answer
    p = rec["payload"]
    src = p.get("results") if p.get("batch") else [p]
    return [{"label": r.get("label") or r.get("expression"), "expression": r.get("expression"), "result": r.get("result")}
            for r in src if isinstance(r, dict)]


def _calc_pick(cache: dict, cid, label, what: str):
    vals = _calc_values(cache, cid)
    if label is not None:
        if not isinstance(label, str) or label not in vals:
            raise WorkspaceError(f"{what}: {str(label)[:40]!r} is not a label of calc {cid}.", "not_found")
        return vals[label], label
    if len(vals) != 1:
        raise WorkspaceError(f"{what}: calc {cid} is a batch; name the item with its calc label.")
    lab = next(iter(vals))
    return vals[lab], lab


def ref_stat(values: list, stat: str):
    """mean, median, or mean +/- one population standard deviation of the finite values (None when there are none)."""
    vals = [float(v) for v in values if _is_number(v)]
    if not vals:
        return None
    n = len(vals)
    mean = sum(vals) / n
    if stat == "mean":
        return mean
    if stat == "median":
        s = sorted(vals)
        k = n // 2
        return s[k] if n % 2 else (s[k - 1] + s[k]) / 2
    sd = (sum((v - mean) ** 2 for v in vals) / n) ** 0.5
    return mean + sd if stat == "plus_1sd" else mean - sd


def _chart_ref_lines(spec_lines, rows: list, axis_of: dict, cache: dict) -> list:
    if spec_lines is None:
        return []
    if not isinstance(spec_lines, list) or len(spec_lines) > 4:
        raise WorkspaceError("ref_lines must be a list of at most 4 objects.")
    out = []
    for i, ref in enumerate(spec_lines, 1):
        if not isinstance(ref, dict):
            raise WorkspaceError(f"ref_lines {i} must be an object.")
        bad = set(ref) - {"stat", "field", "calc_call_id", "calc_label", "label", "axis"}
        if bad:
            raise WorkspaceError(f"ref_lines {i} takes no {', '.join(sorted(map(str, bad)))}: bind it to a statistic of the chart "
                                 "data or to a calc_call_id, never a typed value.")
        axis = ref.get("axis")
        if axis is not None and axis not in ("y1", "y2"):
            raise WorkspaceError(f"ref_lines {i}: axis must be y1 or y2.")
        if ref.get("calc_call_id") is not None:
            if ref.get("stat") is not None:
                raise WorkspaceError(f"ref_lines {i}: give stat or calc_call_id, not both.")
            value, lab = _calc_pick(cache, ref["calc_call_id"], ref.get("calc_label"), f"ref_lines {i}")
            if not _is_number(value):
                raise WorkspaceError(f"ref_lines {i}: that calc has no numeric result.")
            line = {"value": float(value), "calc_call_id": ref["calc_call_id"], "calc_label": lab,
                    "label": _short_label(ref.get("label"), "label") or lab[:60], "axis": axis or "y1"}
        else:
            stat = ref.get("stat")
            if stat not in REF_STATS:
                raise WorkspaceError(f"ref_lines {i}: stat must be one of {', '.join(REF_STATS)} (or give calc_call_id).")
            field = ref.get("field") or next(iter(axis_of))
            if field not in axis_of:
                raise WorkspaceError(f"ref_lines {i}: field {str(field)[:40]!r} is not a y or y2 field of this chart.")
            value = ref_stat([r.get(field) for r in rows], stat)
            if value is None:
                raise WorkspaceError(f"ref_lines {i}: {field!r} has no values.")
            line = {"value": value, "stat": stat, "field": field,
                    "label": _short_label(ref.get("label"), "label") or f"{field} {stat.replace('_', ' ')}"[:60],
                    "axis": axis or axis_of[field]}
        out.append(line)
    return out


def _extra_series(spec_series, cache: dict) -> tuple:
    if spec_series is None:
        return [], []
    if not isinstance(spec_series, list) or len(spec_series) > 4:
        raise WorkspaceError("extra_series must be a list of at most 4 objects.")
    out, sources = [], []
    for i, s in enumerate(spec_series, 1):
        if not isinstance(s, dict):
            raise WorkspaceError(f"extra_series {i} must be an object.")
        bad = set(s) - {"tool_call_id", "x_field", "y_field", "label", "axis", "series_type"}
        if bad:
            raise WorkspaceError(f"extra_series {i} takes no {', '.join(sorted(map(str, bad)))}: bind it to a tool_call_id "
                                 "and its columns, never literal numbers.")
        rec, payload, rows = _table_rows(cache, s.get("tool_call_id"), f"extra_series {i} tool_call_id")
        rows = [r for r in rows if not r.get("_pin")]
        xf, yf = s.get("x_field"), s.get("y_field")
        if not isinstance(xf, str) or not any(xf in r for r in rows):
            raise WorkspaceError(f"extra_series {i}: x_field {str(xf)[:40]!r} is not a column of that answer.")
        if not isinstance(yf, str):
            raise WorkspaceError(f"extra_series {i}: y_field must be a column name.")
        _numeric_col(rows, yf, f"extra_series {i} y_field")
        axis = s.get("axis") or "y1"
        st = s.get("series_type") or "line"
        if axis not in ("y1", "y2") or st not in ("line", "bar"):
            raise WorkspaceError(f"extra_series {i}: axis is y1 or y2, series_type line or bar.")
        ds = rec.get("dataset")
        bound = rows if ds is not None else rows[:MAX_CHART_ROWS]
        points = [[r.get(xf), r.get(yf)] for r in bound]
        if not any(p[1] is not None for p in points):
            raise WorkspaceError(f"extra_series {i}: {yf!r} has no values in that answer.")
        ser = {"tool_call_id": s["tool_call_id"], "source_tool": rec.get("name"), "x_field": xf, "y_field": yf,
               "label": _short_label(s.get("label"), "label") or f"{yf} ({s['tool_call_id']})", "axis": axis,
               "series_type": st, "points": points, "as_of": payload.get("as_of")}
        if ds is not None:
            ser.update(_store_meta(rec, xf, [yf]), points_total=len(points))
            desc = getattr(ds, "order", "") == "desc"
            ser["points"] = [[r.get(xf), r.get(yf)] for r in _downsample(bound, [yf], MAX_SNAPSHOT_POINTS, desc)]
            ser["_rows"] = bound
            ser["_desc"] = desc
        out.append(ser)
        sources.append(_sources_of(payload))
    return out, sources


def lttb(values: list, threshold: int) -> list:
    """Indices kept by Largest-Triangle-Three-Buckets over (position, value) pairs (None values skipped): the first and
    last point and, per bucket, the point making the largest triangle with its neighbours, so peaks and troughs stay."""
    pts = [i for i, v in enumerate(values) if _is_number(v)]
    if threshold >= len(pts) or threshold < 3:
        return pts if threshold >= len(pts) else pts[:1] + pts[-1:]
    out = [pts[0]]
    every = (len(pts) - 2) / (threshold - 2)
    a = 0
    for i in range(threshold - 2):
        lo, hi = int(i * every) + 1, int((i + 1) * every) + 1
        nlo, nhi = hi, min(int((i + 2) * every) + 1, len(pts))
        nxt = pts[nlo:nhi] or pts[-1:]
        ax, ay = pts[a], float(values[pts[a]])
        cx = sum(nxt) / len(nxt)
        cy = sum(float(values[j]) for j in nxt) / len(nxt)
        best, best_area = lo, -1.0
        for k in range(lo, min(hi, len(pts) - 1)):
            j = pts[k]
            area = abs((ax - cx) * (float(values[j]) - ay) - (ax - j) * (cy - ay))
            if area > best_area:
                best, best_area = k, area
        out.append(pts[best])
        a = best
    out.append(pts[-1])
    return out


def _downsample(rows: list, fields: list, cap: int, chron_desc: bool) -> list:
    """rows (stored order) kept for a persisted snapshot: at most cap points per series, LTTB per field on the rows in
    time order, the union of what each field keeps."""
    if len(rows) <= cap:
        return rows
    seq = rows[::-1] if chron_desc else rows
    budget = max(3, cap // max(1, len(fields)))
    keep = set()
    for f in fields:
        keep.update(lttb([r.get(f) for r in seq], budget))
    idx = sorted(keep)
    if len(idx) > cap:
        step = len(idx) / cap
        idx = [idx[int(i * step)] for i in range(cap)]
    picked = [seq[i] for i in idx]
    return picked[::-1] if chron_desc else picked


def _stride(rows: list, cap: int) -> list:
    if len(rows) <= cap:
        return rows
    step = len(rows) / cap
    return [rows[int(i * step)] for i in range(cap)]


def _written(item: dict, cache: dict, recipient) -> None:
    """When the data in the block was read (the oldest of its answers), and for whom it was written."""
    ats = [cache[t]["at"] for t in desk.calls_of(item) if isinstance(cache.get(t), dict) and cache[t].get("at")]
    item["read_at"] = min(ats) if ats else _now()
    if recipient:
        item["_recipient"] = recipient


def _store_meta(rec: dict, x, ys: list) -> dict:
    """The persisted binding of a store-bound item: {dataset, binding: {view, tool, params, x, y}} for a raw view's
    answer, {dataset, recipe: {..., x, y}} for a derived dataset."""
    ds = rec.get("dataset")
    b = rec.get("binding") or {}
    out = {"dataset": getattr(ds, "id", None)}
    if b.get("recipe"):
        out["recipe"] = dict(b["recipe"], x=x, y=list(ys))
    else:
        out["binding"] = {"view": b.get("view"), "tool": b.get("tool"), "params": b.get("params") or {}, "x": x, "y": list(ys)}
    return out


def refresh_item(item: dict, port: int | None) -> dict:
    """Re-run a stored raw binding for display only. Recipes and joins stay dated snapshots."""
    import mcp_server as mcp  # noqa: PLC0415
    from . import datasets  # noqa: PLC0415

    binding = item.get("binding") or {}
    name, args = binding.get("tool"), binding.get("params")
    if (name not in mcp.TOOLS or (name != "query_view" and not mcp.TOOLS[name][0]) or
            not isinstance(args, dict) or item.get("kind") not in ("table", "chart") or
            any(item.get(k) for k in ("recipe", "join_calls", "extra_series", "ref_lines"))):
        raise WorkspaceError("This item has no single live data source.")
    mcp._check_args(name, args)
    rows = []
    try:
        data = mcp.run_tool_local(name, args, port=port, rows_out=rows)
    except mcp.QueryError:
        raise WorkspaceError("The source is unavailable. Showing the saved snapshot.") from None
    if not rows or data.get("status") in ("partial", "error") or data.get("stale"):
        raise WorkspaceError("No complete current answer. Showing the saved snapshot.")
    fields = list(binding["y"])
    if item["kind"] == "chart":
        rows = [r for r in rows if not r.get("_pin")]
        for y in fields:
            _numeric_col(rows, y, "y_field")
        fields += [binding["x"]] + [item[k] for k in ("label_field", "size_field") if item.get(k)]
    if not all(any(r.get(k) is not None for r in rows) for k in fields):
        raise WorkspaceError("Source columns changed.")
    projected = [{k: r.get(k) for k in fields} for r in rows]
    if any(_HTML.search(v) for r in projected for v in r.values() if isinstance(v, str)):
        raise WorkspaceError("This answer contains markup.")
    if item["kind"] == "table":
        shown = projected[:MAX_TABLE_ROWS]
        if item.get("sort_by"):
            shown = _sort_rows(shown, item["sort_by"], item.get("sort_dir") == "desc")
    elif item.get("chart_type") == "scatter":
        shown = _stride(projected, MAX_SNAPSHOT_POINTS)
    else:
        desc = datasets.build("live", projected, data, {}).order == "desc"
        shown = _downsample(projected, binding["y"], MAX_SNAPSHOT_POINTS, desc)
    if len(json.dumps(shown).encode()) > MAX_SNAPSHOT_BYTES:
        raise WorkspaceError("Refreshed data exceeds display limits.")
    return {"rows": shown, "as_of": data.get("as_of"), "currency": data.get("currency"),
            "sources": _sources_of(data), "points": len(projected), "rows_total": len(projected),
            "downsampled": len(shown) < len(projected), "refetched": True}


def _snapshot_bytes(ws: dict) -> int:
    n = 0
    for it in ws.get("items") or []:
        if it.get("dataset"):
            n += len(json.dumps(it.get("rows") or [], separators=(",", ":")))
        for s in it.get("extra_series") or []:
            if s.get("dataset"):
                n += len(json.dumps(s.get("points") or [], separators=(",", ":")))
    return n


def _fit_snapshot(ws: dict, item: dict, shrink) -> None:
    """Keep the workspace's store-bound snapshots within MAX_SNAPSHOT_BYTES: halve this item's points until it fits."""
    if not item.get("dataset") and not any(s.get("dataset") for s in item.get("extra_series") or []):
        return
    used = _snapshot_bytes(ws)
    cap = MAX_SNAPSHOT_POINTS
    while True:
        size = len(json.dumps(item.get("rows") or [], separators=(",", ":")) if item.get("dataset") else "") + sum(
            len(json.dumps(s.get("points") or [], separators=(",", ":"))) for s in item.get("extra_series") or [] if s.get("dataset"))
        if used + size <= MAX_SNAPSHOT_BYTES:
            return
        cap //= 2
        if cap < 50:
            raise WorkspaceError(f"The workspace holds {MAX_SNAPSHOT_BYTES // (1024 * 1024)} MB of chart snapshots; remove a "
                                 "chart or table first.", "limit")
        shrink(cap)
        item["downsampled"] = True


def add_chart(ws_id: str, spec: dict, cache: dict, *, recipient=None, turn=None) -> tuple:
    """A chart bound to recorded tool answers of this turn: rows of `x_field` and numeric `y_fields` (and `y2_fields`)
    copied from one answer, series of other answers, reference lines from the data or from calc results."""
    if not isinstance(spec, dict):
        raise WorkspaceError("A chart must be an object.")
    _refuse_literals(spec, ("x", "y", "values", "value", "data", "points", "series"), "A chart")
    tid = spec.get("tool_call_id")
    rec, payload, rows = _table_rows(cache, tid)
    rows = [r for r in rows if not r.get("_pin")]
    xf = spec.get("x_field")
    if not isinstance(xf, str) or not any(xf in r for r in rows):
        raise WorkspaceError(f"x_field {str(xf)[:40]!r} is not a column of that answer.")
    yfs = _str_list(spec.get("y_fields"), "y_fields", 6)
    y2s = _str_list(spec["y2_fields"], "y2_fields", 4) if spec.get("y2_fields") else []
    ctype = spec.get("chart_type") or "line"
    if ctype not in CHART_TYPES:
        raise WorkspaceError(f"chart_type must be one of: {', '.join(CHART_TYPES)}.")
    for y in yfs:
        _numeric_col(rows, y, "y_field")
    for y in y2s:
        if y in yfs:
            raise WorkspaceError(f"{y!r} is in both y_fields and y2_fields.")
        _numeric_col(rows, y, "y2_field")
    lf, sf = spec.get("label_field"), spec.get("size_field")
    if (lf or sf) and ctype != "scatter":
        raise WorkspaceError("label_field and size_field are for a scatter chart.")
    if ctype == "scatter":
        _numeric_col(rows, xf, "x_field")
        if lf is not None and (not isinstance(lf, str) or not any(lf in r for r in rows)):
            raise WorkspaceError(f"label_field {str(lf)[:40]!r} is not a column of that answer.")
        if sf is not None:
            if not isinstance(sf, str):
                raise WorkspaceError("size_field must be a column name.")
            _numeric_col(rows, sf, "size_field")
    keep = list(dict.fromkeys([xf] + yfs + y2s + [c for c in (lf, sf) if c]))
    ds = rec.get("dataset")
    out_rows = [{c: r.get(c) for c in keep} for r in (rows if ds is not None else rows[:MAX_CHART_ROWS])]
    for r in out_rows:
        if lf and isinstance(r.get(lf), str) and _HTML.search(r[lf]):
            raise WorkspaceError("label_field holds markup; it cannot label points.")
    if not any(r.get(y) is not None for r in out_rows for y in yfs + y2s):
        raise WorkspaceError("Those y_fields have no values in that answer.")
    extra, extra_src = _extra_series(spec.get("extra_series"), cache)
    if ctype == "combo" and not (y2s or extra):
        raise WorkspaceError("A combo chart needs y2_fields (lines on the right axis) or extra_series.")
    axis_of = dict({y: "y1" for y in yfs}, **{y: "y2" for y in y2s})
    refs = _chart_ref_lines(spec.get("ref_lines"), out_rows, axis_of, cache)
    item = {"kind": "chart", "title": _clean_title(spec.get("title"), "Chart") or "Chart", "chart_type": ctype,
            "x_field": xf, "y_fields": yfs, "rows": out_rows, "source_tool": rec.get("name"), "tool_call_id": tid,
            "sources": _merge_sources(_sources_of(payload), *extra_src), "as_of": payload.get("as_of"),
            "currency": payload.get("currency")}
    desc = getattr(ds, "order", "") == "desc"
    fields = yfs + y2s + ([sf] if sf else [])
    if ds is not None:
        item.update(_store_meta(rec, xf, yfs + y2s), points=len(out_rows))
        item["rows"] = _stride(out_rows, MAX_SNAPSHOT_POINTS) if ctype == "scatter" else _downsample(out_rows, fields, MAX_SNAPSHOT_POINTS, desc)
        if len(item["rows"]) < len(out_rows):
            item["downsampled"] = True
        item["snapshot_as_of"] = payload.get("as_of")
    if y2s:
        item["y2_fields"] = y2s
    sources_rows = {}
    for ser in extra:
        sources_rows[id(ser)] = (ser.pop("_rows", None), ser.pop("_desc", False))
    if extra:
        item["extra_series"] = extra
    if refs:
        item["ref_lines"] = refs
    if lf:
        item["label_field"] = lf
    if sf:
        item["size_field"] = sf
    for k in ("x_format", "y_format", "y2_format"):
        f = _format(spec.get(k), k)
        if f:
            item[k] = f
    for k in ("x_label", "y_label", "y2_label"):
        lab = _short_label(spec.get(k), k)
        if lab:
            item[k] = lab
    _written(item, cache, recipient)
    apply_position(item, spec)

    def shrink(cap):
        if ds is not None:
            item["rows"] = _stride(out_rows, cap) if ctype == "scatter" else _downsample(out_rows, fields, cap, desc)
        for ser in extra:
            bound, sdesc = sources_rows.get(id(ser), (None, False))
            if bound is not None:
                ser["points"] = [[r.get(ser["x_field"]), r.get(ser["y_field"])]
                                 for r in _downsample(bound, [ser["y_field"]], cap, sdesc)]

    def fn(ws):
        return _put(ws, item, "g", spec, turn, lambda ws: _fit_snapshot(ws, item, shrink))
    return _mutate(ws_id, fn, turn=turn)


def _join_key(v):
    if isinstance(v, str):
        v = v.strip()
        return v.upper() if v else None
    if _is_number(v):
        return float(v)
    return None


def _sort_rows(rows: list, col: str, desc: bool) -> list:
    """Rows sorted by one column (numbers, then text; missing values last either way); _pin summary rows stay last."""
    body = [r for r in rows if not r.get("_pin")]
    pins = [r for r in rows if r.get("_pin")]
    have = [r for r in body if r.get(col) is not None and r.get(col) != ""]
    none = [r for r in body if r.get(col) is None or r.get(col) == ""]
    nums = sorted((r for r in have if _is_number(r[col])), key=lambda r: float(r[col]), reverse=desc)
    texts = sorted((r for r in have if not _is_number(r[col])), key=lambda r: str(r[col]).lower(), reverse=desc)
    return nums + texts + none + pins


def add_table(ws_id: str, spec: dict, cache: dict, *, recipient=None, turn=None) -> tuple:
    """A table from one recorded tool answer (some columns, other answers left-joined on a key) or from recorded calc
    results (single or batch), with declared headers and formats and an optional sort."""
    if not isinstance(spec, dict):
        raise WorkspaceError("A table must be an object.")
    for k in ("rows", "data", "values", "cells"):
        if k in spec:
            raise WorkspaceError("A table takes no literal values: bind it to a tool_call_id or calc_call_ids.")
    tid, calc_ids, joins = spec.get("tool_call_id"), spec.get("calc_call_ids"), spec.get("join_calls")
    sources: list = []
    payload: dict = {}
    if tid and calc_ids:
        raise WorkspaceError("Give tool_call_id (with join_calls) or calc_call_ids, not both.")
    if joins and not tid:
        raise WorkspaceError("join_calls need a primary tool_call_id.")
    store_meta = None
    if tid:
        _rec, payload, rows = _table_rows(cache, tid)
        cols = spec.get("columns")
        if cols is not None:
            cols = _str_list(cols, "columns", MAX_COLUMNS)
            missing = [c for c in cols if not any(c in r for r in rows)]
            if missing:
                raise WorkspaceError(f"Not columns of that answer: {', '.join(missing)}.")
        else:
            cols = [k for k in dict.fromkeys(k for r in rows[:50] for k in r) if not k.startswith("_")][:MAX_COLUMNS]
        if _rec.get("dataset") is not None:
            store_meta = dict(_store_meta(_rec, None, cols), rows_total=len(rows))
        out_rows = []
        for r in rows[:MAX_TABLE_ROWS]:
            row = {c: r.get(c) for c in cols}
            if r.get("_pin"):
                row["_pin"] = True
            out_rows.append(row)
        sources = [_sources_of(payload)]
        if joins is not None:
            if not isinstance(joins, list) or len(joins) > 4:
                raise WorkspaceError("join_calls must be a list of at most 4 {tool_call_id, on, columns}.")
            for i, j in enumerate(joins, 1):
                if not isinstance(j, dict) or set(j) - {"tool_call_id", "on", "columns"}:
                    raise WorkspaceError(f"join_calls {i} must be {{tool_call_id, on, columns}}.")
                _jrec, jpayload, jrows = _table_rows(cache, j.get("tool_call_id"), f"join_calls {i} tool_call_id")
                on = j.get("on")
                if not isinstance(on, str) or not any(on in r for r in rows) or not any(on in r for r in jrows):
                    raise WorkspaceError(f"join_calls {i}: on {str(on)[:40]!r} must be a column of both answers.")
                jcols = _str_list(j.get("columns"), f"join_calls {i} columns", 8)
                miss = [c for c in jcols if not any(c in r for r in jrows)]
                if miss:
                    raise WorkspaceError(f"join_calls {i}: not columns of {j['tool_call_id']}: {', '.join(miss)}.")
                index: dict = {}
                for r in jrows:
                    key = _join_key(r.get(on))
                    if key is not None and key not in index:
                        index[key] = r
                names = {c: (c if c not in cols else f"{c}_{j['tool_call_id']}") for c in jcols}
                for src_row, row in zip(rows[:MAX_TABLE_ROWS], out_rows):
                    hit = index.get(_join_key(src_row.get(on)))
                    for c, name in names.items():
                        row[name] = hit.get(c) if hit else None
                cols = cols + [n for n in names.values() if n not in cols]
                if len(cols) > MAX_JOIN_COLUMNS:
                    raise WorkspaceError(f"A table shows at most {MAX_JOIN_COLUMNS} columns.")
                sources.append(_sources_of(jpayload))
    elif calc_ids:
        ids = _str_list(calc_ids, "calc_call_ids", 20)
        cols = ["label", "expression", "result"]
        out_rows = [r for i in ids for r in _calc_rows(cache, i)]
        if len(out_rows) > MAX_CALC_ROWS:
            raise WorkspaceError(f"A calc table shows at most {MAX_CALC_ROWS} results.")
    else:
        raise WorkspaceError("A table needs tool_call_id or calc_call_ids.")
    for r in out_rows:
        for v in r.values():
            if isinstance(v, str) and _HTML.search(v):
                raise WorkspaceError("That answer holds markup; it cannot be shown as a table.")
    if not isinstance(spec.get("column_labels") or {}, dict) or not isinstance(spec.get("column_formats") or {}, dict):
        raise WorkspaceError("column_labels and column_formats must be objects.")
    labels, formats = {}, {}
    for k, v in (spec.get("column_labels") or {}).items():
        if k not in cols:
            raise WorkspaceError(f"column_labels: {str(k)[:40]!r} is not a column of this table.")
        lab = _short_label(v, "column label")
        if lab:
            labels[k] = lab
    for k, v in (spec.get("column_formats") or {}).items():
        if k not in cols:
            raise WorkspaceError(f"column_formats: {str(k)[:40]!r} is not a column of this table.")
        formats[k] = _format(v, f"column_formats[{k}]", DELTA_FORMATS)
    sort_by, sort_dir = spec.get("sort_by"), spec.get("sort_dir") or "asc"
    if sort_dir not in ("asc", "desc"):
        raise WorkspaceError("sort_dir must be asc or desc.")
    if sort_by is not None:
        if sort_by not in cols:
            raise WorkspaceError(f"sort_by {str(sort_by)[:40]!r} is not a column of this table.")
        out_rows = _sort_rows(out_rows, sort_by, sort_dir == "desc")
    item = {"kind": "table", "title": _clean_title(spec.get("title"), "Table") or "Table", "columns": cols, "rows": out_rows,
            "tool_call_id": tid or None, "sources": _merge_sources(*sources), "as_of": payload.get("as_of"),
            "currency": payload.get("currency")}
    if labels:
        item["column_labels"] = labels
    if formats:
        item["column_formats"] = formats
    if sort_by is not None:
        item.update(sort_by=sort_by, sort_dir=sort_dir)
    if joins:
        item["join_calls"] = [{"tool_call_id": j["tool_call_id"], "on": j["on"]} for j in joins]
    if calc_ids:
        item["calc_call_ids"] = list(dict.fromkeys(calc_ids))
    if store_meta:
        item.update(store_meta)
    _written(item, cache, recipient)
    apply_position(item, spec)

    def fn(ws):
        return _put(ws, item, "t", spec, turn)
    return _mutate(ws_id, fn, turn=turn)


_TILE_KEYS = frozenset({"label", "tool_call_id", "field", "row_index", "match", "calc_call_id", "calc_label", "format",
                        "delta_tool_call_id", "delta_field", "delta_row_index", "delta_match", "delta_calc_call_id",
                        "delta_calc_label", "delta_format", "sub"})


def _cell(cache: dict, tid, field, row_index, match, what: str, *, text_ok: bool = False) -> tuple:
    """(value, binding, payload) of one cell of a recorded answer: a row by index (default 0) or by match."""
    _rec, payload, rows = _table_rows(cache, tid, f"{what} tool_call_id")
    if not isinstance(field, str) or not any(field in r for r in rows):
        raise WorkspaceError(f"{what}: field {str(field)[:40]!r} is not a column of {tid}.")
    bind = {"tool_call_id": tid, "field": field}
    if match is not None:
        if row_index is not None:
            raise WorkspaceError(f"{what}: give row_index or match, not both.")
        if not isinstance(match, dict) or set(match) != {"column", "equals"}:
            raise WorkspaceError(f"{what}: match must be {{column, equals}}.")
        col, want = match["column"], _join_key(match["equals"])
        if not isinstance(col, str) or want is None:
            raise WorkspaceError(f"{what}: match needs a column name and a text or number to equal.")
        row = next((r for r in rows if _join_key(r.get(col)) == want), None)
        if row is None:
            raise WorkspaceError(f"{what}: no row of {tid} has {col} = {str(match['equals'])[:40]}.", "not_found")
        bind["match"] = {"column": col, "equals": match["equals"]}
    else:
        idx = 0 if row_index is None else row_index
        if isinstance(idx, bool) or not isinstance(idx, int) or not -len(rows) <= idx < len(rows):
            raise WorkspaceError(f"{what}: row_index {idx} is outside the {len(rows)} rows of {tid}.")
        row = rows[idx]
        bind["row_index"] = idx
    v = row.get(field)
    if v is not None and not _is_number(v):
        if not (text_ok and isinstance(v, str) and len(v) <= 60 and not _HTML.search(v)):
            raise WorkspaceError(f"{what}: {field!r} is not numeric in that row" + ("." if text_ok else " (use format text for words)."))
    return v, bind, payload


def _tile(t, i: int, cache: dict) -> tuple:
    if not isinstance(t, dict):
        raise WorkspaceError(f"tile {i} must be an object.")
    bad = set(t) - _TILE_KEYS
    if bad:
        raise WorkspaceError(f"tile {i} takes no {', '.join(sorted(map(str, bad)))}: bind value and delta to a tool_call_id "
                             "cell or a calc_call_id, never typed numbers.")
    label = _short_label(t.get("label"), "label")
    if not label:
        raise WorkspaceError(f"tile {i} needs a label.")
    fmt = _format(t.get("format"), f"tile {i} format", FORMATS + ("text",))
    out = {"label": label}
    payloads = []
    if t.get("calc_call_id") is not None:
        if t.get("tool_call_id") is not None:
            raise WorkspaceError(f"tile {i}: give tool_call_id or calc_call_id, not both.")
        v, lab = _calc_pick(cache, t["calc_call_id"], t.get("calc_label"), f"tile {i}")
        out.update(value=v, source={"calc_call_id": t["calc_call_id"], "calc_label": lab})
    elif t.get("tool_call_id") is not None:
        v, bind, payload = _cell(cache, t["tool_call_id"], t.get("field"), t.get("row_index"), t.get("match"), f"tile {i}",
                                 text_ok=fmt == "text")
        out.update(value=v, source=bind)
        payloads.append(payload)
        if payload.get("as_of"):
            out["as_of"] = payload["as_of"]
        if payload.get("currency"):
            out["currency"] = payload["currency"]
    else:
        raise WorkspaceError(f"tile {i} needs tool_call_id + field or calc_call_id.")
    if out["value"] is None:
        out["note"] = "Not reported in the bound answer."
    if fmt:
        out["format"] = fmt
    if t.get("delta_calc_call_id") is not None:
        if t.get("delta_tool_call_id") is not None:
            raise WorkspaceError(f"tile {i}: give delta_tool_call_id or delta_calc_call_id, not both.")
        dv, dlab = _calc_pick(cache, t["delta_calc_call_id"], t.get("delta_calc_label"), f"tile {i} delta")
        out.update(delta=dv, delta_source={"calc_call_id": t["delta_calc_call_id"], "calc_label": dlab})
    elif t.get("delta_tool_call_id") is not None:
        dv, dbind, dpayload = _cell(cache, t["delta_tool_call_id"], t.get("delta_field"), t.get("delta_row_index"),
                                    t.get("delta_match"), f"tile {i} delta")
        out.update(delta=dv, delta_source=dbind)
        payloads.append(dpayload)
        if dpayload.get("currency"):
            out["delta_currency"] = dpayload["currency"]
    elif any(t.get(k) is not None for k in ("delta_field", "delta_row_index", "delta_match", "delta_calc_label", "delta_format")):
        raise WorkspaceError(f"tile {i}: a delta needs delta_tool_call_id + delta_field or delta_calc_call_id.")
    if "delta" in out:
        if out["delta"] is not None and not _is_number(out["delta"]):
            raise WorkspaceError(f"tile {i}: the delta is not a number.")
        df = _format(t.get("delta_format"), f"tile {i} delta_format", DELTA_FORMATS)
        if df:
            out["delta_format"] = df
    sub = t.get("sub")
    if sub is not None:
        if not isinstance(sub, str) or len(sub) > 80:
            raise WorkspaceError(f"tile {i}: sub must be a short text.")
        clean = _clean_title(sub, "")
        if clean:
            out["sub"] = clean[:80]
    return out, payloads


def add_kpi_strip(ws_id: str, spec: dict, cache: dict, *, recipient=None, turn=None) -> tuple:
    """A strip of 1-6 KPI tiles; every value and delta is one cell of a recorded answer or one calc result."""
    if not isinstance(spec, dict):
        raise WorkspaceError("A KPI strip must be an object.")
    _refuse_literals(spec, _LITERAL_KEYS, "A KPI strip")
    tiles = spec.get("tiles")
    if not isinstance(tiles, list) or not 1 <= len(tiles) <= MAX_TILES:
        raise WorkspaceError(f"tiles must be a list of 1 to {MAX_TILES} tiles.")
    out, srcs, as_of, currencies = [], [], None, set()
    for i, t in enumerate(tiles, 1):
        tile, payloads = _tile(t, i, cache)
        out.append(tile)
        for p in payloads:
            srcs.append(_sources_of(p))
            as_of = as_of or p.get("as_of")
            if p.get("currency"):
                currencies.add(p["currency"])
    item = {"kind": "kpi", "title": _clean_title(spec.get("title"), "Key figures") or "Key figures", "tiles": out,
            "sources": _merge_sources(*srcs), "as_of": as_of}
    if len(currencies) == 1:
        item["currency"] = next(iter(currencies))
    _written(item, cache, recipient)
    apply_position(item, spec)

    def fn(ws):
        return _put(ws, item, "k", spec, turn)
    return _mutate(ws_id, fn, turn=turn)


def _slot(ws: dict, p) -> dict:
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
    it.update(vals)
    return it


def _edit_text(it: dict, text: dict) -> None:
    """The person's words: figures in lines they left alone keep their mark, every other mark goes."""
    if it.get("kind") != "brief":
        raise WorkspaceError("Only a text can be edited.")
    new = text.get("markdown")
    _check_text(new)
    check = it.get("verification") or {}
    kept = desk.keep_figures(it.get("markdown") or "", new, check.get("figures") or [])
    good = {(f["start"], f["end"]) for f in kept}
    urls = re.findall(r"https?://[^\s)>\]\"']+", new)
    it.update(markdown=new, edited_at=_now(), verification={"figures": kept, "checked": len(good), "verified": [], "unverified": []},
              allowed_urls=list(dict.fromkeys([*(it.get("allowed_urls") or []), *urls]))[:50])
    it.pop("_recipient", None)


_EDITS = {"title", "layout", "remove", "move", "text", "card", "add"}


def update(ws_id: str, body: dict) -> dict:
    """The page's own edits: {title}, {move: {id, x, y, w, h}} (one block dragged, the rest closes up as on a dashboard),
    {layout: [{id, x, y, w, h}]}, {remove: [ids]}, {text: {id, markdown, was}}, {card: {id, title?, params?}}, {add: card}."""
    if not isinstance(body, dict) or not body or set(body) - _EDITS:
        raise WorkspaceError(f"Send one or more of: {', '.join(sorted(_EDITS))}.")
    text, card, move = body.get("text"), body.get("card"), body.get("move")
    for k in ("text", "card", "move", "add"):
        if k in body and not isinstance(body[k], dict):
            raise WorkspaceError(f"{k} must be an object.")
    if card:
        return update_card(ws_id, card.get("id"), {k: card[k] for k in ("title", "params") if k in card}, hand=True)[0]
    if body.get("add"):
        return add_card(ws_id, body["add"], hand=True)[0]

    def fn(ws):
        if "title" in body:
            ws["title"] = _clean_title(body["title"]) or ws["title"]
        for item_id in body.get("remove") or []:
            ws["items"].remove(_find(ws, item_id))
        if text:
            it = _find(ws, text.get("id"))
            if "was" in text and text["was"] != it.get("markdown"):
                raise WorkspaceError("This text was changed meanwhile. Your version is still in the box; copy it before you look at the new one.", "conflict")
            _edit_text(it, text)
        if move:
            _slot(ws, move)
        lay = body.get("layout")
        if lay is not None:
            if not isinstance(lay, list) or len(lay) > MAX_ITEMS:
                raise WorkspaceError("layout must be a list of {id, x, y, w, h}.")
            if overlaps([_slot(ws, p) for p in lay]):
                raise WorkspaceError("Those positions overlap.")
        return None
    ws, _ = _mutate(ws_id, fn, hand=True, first=move.get("id") if move else None, same=(text["id"],) if text else ())
    return ws


def edit_block_text(block: dict, markdown) -> dict:
    """The person's words in a text kept on a dashboard; the page stores the answer."""
    block = dict(block)
    _edit_text(block, {"markdown": markdown})
    return block


def store_refresh(ws_id: str, item_ids, port: int | None) -> tuple:
    """Read blocks again and keep them, all as one step to undo. A block that cannot be read stays as it was: (desk, {id: why})."""
    ids = [item_ids] if isinstance(item_ids, str) else list(dict.fromkeys(item_ids)) if isinstance(item_ids, list) else []
    if not ids or len(ids) > MAX_ITEMS or not all(isinstance(i, str) for i in ids):
        raise WorkspaceError("Send the blocks to read again.")
    ws = get(ws_id)
    asked, fresh, failed = {i: _find(ws, i) for i in ids}, {}, {}
    for i, item in asked.items():
        try:
            fresh[i] = refresh_item(item, port)
        except (WorkspaceError, ValueError) as e:
            failed[i] = str(e)

    def fn(ws):
        for i, new in fresh.items():
            it = next((x for x in ws["items"] if x["id"] == i), None)
            if it is None or desk.data_sig(it) != desk.data_sig(asked[i]):
                failed[i] = "This block was changed meanwhile. Refresh it again."
                continue
            keep_refresh(it, new)
            _fit_snapshot({"items": [x for x in ws["items"] if x is not it]}, it, lambda cap, it=it, new=new: it.update(rows=_stride(new["rows"], cap)))
    return _mutate(ws_id, fn, hand=True, same=tuple(fresh))[0] if fresh else ws, failed


def keep_refresh(it: dict, fresh: dict) -> dict:
    """A block with newly read data in it (also for a block kept on a dashboard)."""
    it.update(rows=fresh["rows"], as_of=fresh.get("as_of"), sources=fresh.get("sources") or it.get("sources"), read_at=_now())
    for k, src in (("snapshot_as_of", "as_of"), ("points", "points"), ("rows_total", "rows_total"), ("currency", "currency")):
        if k in it:
            it[k] = fresh.get(src)
    it.pop("downsampled", None)
    if fresh.get("downsampled"):
        it["downsampled"] = True
    return it


# ------------------------------------------------------------------ export
def _slug(title: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (title or "").lower()).strip("-")[:32].strip("-")
    return s or "workspace"


MAX_DASHBOARD_BYTES = 256 * 1024
_ON_PAGE = ("turn", "_auto", "_recipient")


def to_user_dashboard(ws: dict) -> dict:
    """The desk as an ordinary dashboard: every block a card of its one tab, at the place it has on the desk. The page saves
    it through its own state save; nothing is written here. left: live cards this version no longer offers. thinned:
    blocks saved with fewer points, so that one dashboard cannot fill the saved work."""
    cat, items, left, thinned = widget_catalog(), [], [], []
    for it in ws.get("items") or []:
        item = {"uid": f"ai-{it['id']}", "groups": [], **{k: it[k] for k in desk.PLACE}}
        if it.get("kind") == "card":
            try:
                ok = validate_card({k: it.get(k) for k in ("widgetId", "backend", "params", "title", "w", "h")}, cat)
            except WorkspaceError:
                left.append(it.get("title") or it.get("widgetId") or "a card")
                continue
            items.append({**item, **{k: ok[k] for k in ("widgetId", "backend", "params", "title")}})
        else:
            block = {k: v for k, v in _shown(it).items() if k not in _ON_PAGE and k not in desk.PLACE}
            items.append({**item, "widgetId": "ai_block", "backend": "ai", "params": {}, "title": it.get("title"), "block": block})
    while len(json.dumps(items)) > MAX_DASHBOARD_BYTES:
        big = max((i["block"] for i in items if len(i.get("block", {}).get("rows") or []) > 24), key=lambda b: len(json.dumps(b["rows"])), default=None)
        if big is None:
            break
        big.setdefault("points", len(big["rows"]))
        big.update(rows=_stride(big["rows"], max(24, len(big["rows"]) // 2)), downsampled=True)
        if big.get("title") not in thinned:
            thinned.append(big.get("title"))
    did = f"user:{_slug(ws.get('title') or '')}-{str(ws.get('id', ''))[-6:]}"
    dash = {"id": did, "name": ws.get("title") or "Desk", "description": "", "source": "user", "groups": [],
            "tabs": [{"id": "main", "name": "Main", "items": items}], "aiWorkspace": ws.get("id")}
    return {"id": did, "dashboard": dash, "left": left, "thinned": thinned}
