"""How a desk remembers its changes and where its blocks stand (used by workspaces.py; nothing here reads or writes a file).

The grid is the one every dashboard uses (terminal/static/grid.js): 40 columns, rows of 22 px. compact() is the same
packing, so a block lies in the same place on the desk, on the page and in the file.

A step holds, for every block it touched, the block as it was before (None = it did not exist). All changes of one answer
are one step, on top while the answer is being written. A change the person makes meanwhile is put below it: undoing the
answer then brings back exactly the desk before it, with the person's own change kept.
"""

from __future__ import annotations

import difflib
import hashlib
import json

COLS = 40
MIN_W, MIN_H = 6, 5
PLACE = ("x", "y", "w", "h")
HISTORY = 25
HISTORY_BYTES = 6 * 1024 * 1024
FORMAT = 2
_DATA = ("widgetId", "backend", "params", "rows", "extra_series", "ref_lines", "tiles", "x_field", "y_fields", "y2_fields",
         "columns", "label_field", "size_field")


# ------------------------------------------------------------------ the grid
def _hit(a: dict, b: dict) -> bool:
    return a["x"] < b["x"] + b["w"] and a["x"] + a["w"] > b["x"] and a["y"] < b["y"] + b["h"] and a["y"] + a["h"] > b["y"]


def compact(items: list, first=None, fixed=()) -> None:
    """Close the gaps upwards without overlap. `first` (an id) wins its place, blocks in `fixed` do not move at all."""
    placed = [it for it in items if it["id"] in fixed]
    rest = [it for it in items if it["id"] not in fixed]
    for it in sorted(rest, key=lambda i: (i["y"] - (0.5 if i["id"] == first else 0), i["x"])):
        while it["y"] > 0 and not any(_hit(p, dict(it, y=it["y"] - 1)) for p in placed):
            it["y"] -= 1
        while any(_hit(p, it) for p in placed):
            it["y"] += 1
        placed.append(it)


def place_new(items: list, ids) -> None:
    """Find a place for the blocks in `ids`: the one asked for (x, y) when it is free, else the highest, then left-most
    free one. Every other block stays where it is."""
    ids = set(ids)
    placed = [it for it in items if it["id"] not in ids]
    for it in items:
        if it["id"] not in ids:
            continue
        want = isinstance(it.get("x"), int) and isinstance(it.get("y"), int) and it["x"] + it["w"] <= COLS and min(it["x"], it["y"]) >= 0
        if not (want and not any(_hit(p, it) for p in placed)):
            y = 0
            while True:
                x = next((x for x in range(COLS - it["w"] + 1) if not any(_hit(p, dict(it, x=x, y=y)) for p in placed)), None)
                if x is not None:
                    it.update(x=x, y=y)
                    break
                y += 1
        placed.append(it)


def push_aside(items: list, item_id: str, fixed=()) -> None:
    """Give one block the place it asks for: the blocks in its way go down below it. A block in `fixed` stays, and then
    the asking one takes the first free place instead."""
    it = next(i for i in items if i["id"] == item_id)
    others = [p for p in items if p is not it]
    if any(_hit(p, it) for p in others if p["id"] in fixed):
        return place_new(items, [item_id])
    placed = [it, *(p for p in others if p["id"] in fixed)]
    for p in sorted((p for p in others if p["id"] not in fixed), key=lambda i: (i["y"], i["x"])):
        while any(_hit(q, p) for q in placed):
            p["y"] += 1
        placed.append(p)


def arrange(items: list) -> None:
    """A desk made in one go without places of its own: the figures on top, the text first below them, then the rest."""
    rank = {"kpi": 0, "brief": 1}
    for it in items:
        it.pop("x", None), it.pop("y", None)
    items.sort(key=lambda it: rank.get(it["kind"], 2))
    place_new(items, [it["id"] for it in items])


def fill(items: list) -> None:
    """Use the room left beside such blocks: to the right up to twice their width, down to the end of their neighbour."""
    for it in sorted(items, key=lambda i: (i["y"], -i["x"])):
        rest, w = [p for p in items if p is not it], it["w"]
        while it["x"] + it["w"] < COLS and it["w"] < 2 * w and not any(_hit(p, dict(it, w=it["w"] + 1)) for p in rest):
            it["w"] += 1
    for it in items:
        rest = [p for p in items if p is not it]
        ends = [p["y"] + p["h"] for p in rest if p["y"] == it["y"] and 0 < p["y"] + p["h"] - it["y"] - it["h"] <= 6]
        if ends and not any(_hit(p, dict(it, h=max(ends) - it["y"])) for p in rest):
            it["h"] = max(ends) - it["y"]


# ------------------------------------------------------------------ steps
def state(ws: dict) -> dict:
    return json.loads(json.dumps({"title": ws.get("title"), "items": ws.get("items") or []}))


def content(item: dict | None):
    return None if item is None else {k: v for k, v in item.items() if k not in PLACE}


def _by_id(st: dict) -> dict:
    return {it["id"]: it for it in st["items"]}


def step(before: dict, after: dict, **meta) -> dict | None:
    """The step from one state to the next (None when nothing changed): what undo needs, and what the page says of it."""
    a, b = _by_id(before), _by_id(after)
    was = {i: a.get(i) for i in dict.fromkeys([*a, *b]) if a.get(i) != b.get(i)}
    if not was and before["title"] == after["title"]:
        return None
    out = {**meta, "was": was, "order": [it["id"] for it in before["items"]],
           "added": [i for i in b if i not in a], "removed": [a[i].get("title") or a[i]["kind"] for i in a if i not in b],
           "changed": [i for i in a if i in b and content(a[i]) != content(b[i])],
           "moved": [i for i in a if i in b and content(a[i]) == content(b[i]) and a[i] != b[i]]}
    if before["title"] != after["title"]:
        out["title"] = before["title"]
    return out


def back(st: dict, s: dict) -> dict:
    """The state before step `s`, from the state after it."""
    items = _by_id(st)
    items.update({i: it for i, it in s["was"].items()})
    order = [i for i in s["order"] if items.get(i)] + [i for i in items if items[i] and i not in s["order"]]
    return json.loads(json.dumps({"title": s.get("title", st["title"]), "items": [items[i] for i in order]}))


def push(ws: dict, s: dict | None) -> None:
    if s is None:
        return
    ws["_n"] = s["id"] = int(ws.get("_n") or 0) + 1
    s["size"] = len(json.dumps(s["was"]))
    ws["undo"] = ((ws.get("undo") or []) + [s])[-HISTORY:]
    while len(ws["undo"]) > 1 and sum(u.get("size") or 0 for u in ws["undo"]) > HISTORY_BYTES:
        ws["undo"].pop(0)


def record(ws: dict, before: dict, *, turn=None, hand=False, replay=None) -> None:
    """Remember the change from `before` to what `ws` holds now. turn: the answer that made it. hand: the person made it;
    replay(state) makes the same change on another state (or answers None when it means nothing there)."""
    now, undo = state(ws), ws.setdefault("undo", [])
    ws["redo"] = []
    top = undo[-1] if undo else None
    writing = (ws.get("_open") or {}).get("turn")
    if top and top.get("turn") and top["turn"] == (writing if hand else turn):
        undo.pop()
        base = back(before, top)
        if hand:
            below = replay(json.loads(json.dumps(base))) if replay else None
            if below is not None:
                push(ws, step(base, below, by="you"))
                base = below
        push(ws, step(base, now, by="answer", turn=top["turn"]))
    else:
        push(ws, step(before, now, by="you" if hand else "answer", **({"turn": turn} if turn else {})))


def swap(ws: dict, source: str, target: str) -> None:
    """Undo (source "undo", target "redo") or redo: the reverse of the step goes onto the other pile."""
    s = ws[source].pop()
    now = state(ws)
    then, here = back(now, s), _by_id(now)
    other = {**s, "was": {i: here.get(i) for i in s["was"]}, "order": [it["id"] for it in now["items"]]}
    if "title" in s:
        other["title"] = now["title"]
    ws["title"], ws["items"] = then["title"], then["items"]
    ws[target] = (ws.get(target) or [])[-(HISTORY - 1):] + [other]


# ------------------------------------------------------------------ what a text was written from
def data_sig(item: dict) -> str:
    """The data a block shows, as one short word: the same data gives the same word, whatever its title, look or place."""
    seen = {k: item[k] for k in _DATA if item.get(k) is not None}
    return hashlib.sha256(json.dumps(seen, sort_keys=True, default=str).encode()).hexdigest()[:12]


def calls_of(item: dict) -> set:
    out = {item.get("tool_call_id"), *(item.get("calc_call_ids") or [])}
    out.update(s.get("tool_call_id") for k in ("extra_series", "join_calls") for s in item.get(k) or [])
    for t in item.get("tiles") or []:
        out.update(s.get("tool_call_id") for s in (t.get("source") or {}, t.get("delta_source") or {}))
    return out - {None}


def note_basis(ws: dict, turn: str) -> None:
    """At the end of an answer: every text it wrote keeps the blocks it was written with, so that a later change of one
    of them can be named beside the text."""
    for text in ws["items"]:
        if text.get("kind") != "brief" or text.get("turn") != turn:
            continue
        cited = {(f.get("fact") or {}).get("dataset") for f in (text.get("verification") or {}).get("figures") or []}
        basis = {}
        for it in ws["items"]:
            if it.get("kind") != "brief" and (it.get("turn") == turn or calls_of(it) & cited):
                basis[it["id"]] = {"title": it.get("title") or it["kind"], "sig": data_sig(it),
                                   **({"params": it.get("params") or {}} if it["kind"] == "card" else {})}
        text["basis"] = basis


# ------------------------------------------------------------------ a text edited by hand
def _starts(lines: list) -> list:
    out, n = [], 0
    for line in lines:
        out.append(n)
        n += len(line.encode("utf-16-le")) // 2
    return out


def keep_figures(old: str, new: str, figures: list) -> list:
    """The checked figures of the lines that were not edited, at their new places (offsets as the page counts them)."""
    a, b = old.splitlines(keepends=True), new.splitlines(keepends=True)
    sa, sb = _starts(a), _starts(b)
    out = []
    for m in difflib.SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks():
        for i in range(m.size):
            lo, shift = sa[m.a + i], sb[m.b + i] - sa[m.a + i]
            hi = lo + len(a[m.a + i].encode("utf-16-le")) // 2
            out += [dict(f, start=f["start"] + shift, end=f["end"] + shift) for f in figures if lo <= f["start"] and f["end"] <= hi]
    return out


# ------------------------------------------------------------------ desks of 1.9
def _to_rows(items: list) -> list:
    """Rows of 28 px became rows of 22 px; the blocks keep their size on the screen."""
    out = [dict(it) for it in items if isinstance(it, dict) and it.get("id")]
    for it in out:
        it.pop("placed", None)
        x, y, w, h = (it.get(k) if isinstance(it.get(k), int) else d for k, d in zip(PLACE, (0, 0, 20, 12)))
        w = max(MIN_W, min(COLS, w))
        it.update(x=max(0, min(COLS - w, x)), y=round(y * 28 / 22), w=w, h=max(MIN_H, round(h * 28 / 22)))
    compact(out)
    return out


def migrate(ws: dict) -> dict:
    """A desk of 1.9 (whole copies of the desk as its history, rows of 28 px) in the form of today."""
    if ws.get("v") == FORMAT:
        return ws

    def pile(copies, end):
        states = [{"title": s.get("title"), "items": _to_rows(s.get("items") or [])} for s in copies or [] if isinstance(s, dict)]
        out = []
        for k, a in enumerate(states):
            s = step(a, states[k + 1] if k + 1 < len(states) else end, by="earlier")
            if s:
                out.append(s)
        return out
    now = {"title": ws.get("title"), "items": _to_rows(ws["items"])}
    undo, redo = pile(ws.get("undo"), now), pile(ws.get("redo"), now)
    ws.update(v=FORMAT, items=now["items"], undo=undo, redo=redo, rev=0)
    for n, s in enumerate(undo + redo, 1):
        s["id"], s["size"] = n, len(json.dumps(s["was"]))
    ws["_n"] = len(undo) + len(redo)
    return ws
