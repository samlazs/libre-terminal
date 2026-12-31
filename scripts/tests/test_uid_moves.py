"""Card ids across releases: every built-in card of the last release either keeps its id or is in MOVED_UIDS.

Saved per-card preferences are keyed by card id ("{tab}-{n}"); a release that moves or drops a card without saying so
would hand them to whatever card now has that id. The current layout is replayed offline from the recorded V5 catalog
(local/cache/catalog-v5.json, every key treated as set) and compared to scripts/dashboards/uid_baseline.json; on a clean
checkout and in strict runs use the public layout fixture. The proposal logic is checked on hand-made layouts.
"""

import contextlib
import io
import json

from _catalogs import catalog
from _common import ROOT, check, done

import build_dashboards as bd
import xwidgets
from dashboards import moved as mv

BASE = json.loads((ROOT / "scripts" / "dashboards" / "uid_baseline.json").read_text(encoding="utf-8"))

def require_history(doc):
    generations = {**doc.get("earlier", {}), doc["rev"]: doc["dashboards"]}
    expected = {"1.7.1": 748, "1.9.2": 803, "2.0": 827}
    for key, count in expected.items():
        if sum(map(len, generations.get(key, {}).values())) != count:
            raise AssertionError(f"missing or incomplete UID generation {key}")
    return generations


history = require_history(BASE)
for missing in history:
    try:
        require_history({"earlier": {k: v for k, v in history.items() if k != missing}, "rev": "test", "dashboards": {}})
    except AssertionError as exc:
        check(str(exc) == f"missing or incomplete UID generation {missing}", f"replay identifies missing {missing}")
    else:
        raise AssertionError(f"replay accepted missing {missing}")

# ---- the table itself
revs = list(mv.MOVED_UIDS)
check(revs and mv.layout_rev() == revs[-1], "layoutRev is the last release key")
check(all(isinstance(r, str) and r.replace(".", "").isdigit() for r in revs), "release keys are dotted numbers")
check([tuple(int(x) for x in r.split(".")) for r in revs] == sorted(tuple(int(x) for x in r.split(".")) for r in revs), "release keys in release order")
base_rev = BASE.get("rev")
valid_base = isinstance(base_rev, str) and bool(base_rev) and all(p.isdigit() for p in base_rev.split("."))
check(valid_base, f"baseline rev {base_rev!r} is a dotted number")
check(valid_base and tuple(int(x) for x in base_rev.split(".")) >= tuple(int(x) for x in revs[-1].split(".")),
      f"baseline rev {base_rev!r} is at or after the latest MOVED_UIDS release {revs[-1]!r}")
check(BASE["dashboards"] and all(d.startswith("d:") for d in BASE["dashboards"]), "baseline lists built-in dashboards only")
check(all(isinstance(s, str) and len(s) == 10 for d in BASE["dashboards"].values() for s in d.values()), "baseline signatures are 10 hex characters")
for rev, m in mv.MOVED_UIDS.items():
    for did, dm in m.items():
        check(did.startswith("d:") and isinstance(dm, dict) and dm, f"{rev}: {did} is a built-in dashboard with moves")
        check(all(isinstance(k, str) and (v is None or isinstance(v, str)) and k != v for k, v in dm.items()), f"{rev}: {did} maps ids to ids or None")
        check(dict(mv.moved_for(did)).get(rev) == dm, f"{rev}: {did} reaches the page as 'moved'")

# ---- signatures
a = {"uid": "t-0", "backend": "v5", "widgetId": "w", "params": {"b": 1, "a": 2}}
check(mv.card_sig(a) == mv.card_sig(dict(a, params={"a": 2, "b": 1}, x=3, title="t")), "sig: parameter order, place and title do not count")
check(mv.card_sig(a) != mv.card_sig(dict(a, params={"a": 3, "b": 1})), "sig: parameter values count")
check(mv.card_sig(dict(a, choices=[{"w": "c1"}, {"w": "c2"}])) != mv.card_sig(dict(a, choices=[{"w": "c2"}, {"w": "c1"}])), "sig: a library's first choice counts")
check(mv.layout_sigs([{"id": "app:v5:x", "tabs": [{"items": [a]}]}, {"id": "d:y", "tabs": [{"items": [a]}]}]) == {"d:y": {"t-0": mv.card_sig(a)}}, "layout_sigs: d:* only")


# ---- proposal and validation on hand-made layouts
def lay(**tabs):
    return {f"{t}-{i}": s for t, sigs in tabs.items() for i, s in enumerate(sigs)}


old = {"d:a": lay(t1=["A", "B", "C", "D"], t2=["E"], gone=["F"])}
cur = {"d:a": lay(t1=["B", "A", "D"], t2=["E", "C"], merged=["F"])}
moves, flags = mv.propose(old, cur, {"a": {"gone": "merged"}})
check(moves == {"d:a": {"t1-0": "t1-1", "t1-1": "t1-0", "t1-2": "t2-1", "t1-3": "t1-2", "gone-0": "merged-0"}} and not flags,
      f"propose: swap, cross-tab move, shift and renamed tab ({moves}, {flags})")
check(not mv.problems(old, cur, moves), "problems: the proposal explains the change")
moves2, _ = mv.propose({"d:a": lay(t1=["A", "B"])}, {"d:a": lay(t1=["A", "X"])})
check(moves2 == {"d:a": {"t1-1": None}}, "propose: a card replaced in place is dropped")
dup_old = {"d:a": lay(t1=["A", "A", "Q"], t2=["A"])}
dup_cur = {"d:a": lay(t1=["Q", "A"], t2=["Z", "A"], t3=["A"])}
moves3, flags3 = mv.propose(dup_old, dup_cur)
check(moves3 == {"d:a": {"t1-2": "t1-0", "t2-0": "t2-1"}} and len(flags3) == 1 and "t1-0 (A)" in flags3[0],
      f"propose: duplicates resolved by tab when unique, else flagged ({moves3}, {flags3})")
check(mv.problems(dup_old, dup_cur, moves3), "problems: unresolved duplicates are reported")
check(mv.problems({"d:a": lay(t1=["A"])}, {"d:a": lay(t1=["B"])}, {}), "problems: an unmapped change is reported")
check(mv.problems({"d:a": lay(t1=["A", "B"])}, {"d:a": lay(t1=["A", "A"])}, {"d:a": {"t1-1": "t1-0"}}), "problems: a target that keeps its own baseline card")
check(mv.problems({"d:a": lay(t1=["A", "B"])}, {"d:a": lay(t1=["B", "B"])}, {"d:a": {"t1-0": None, "t1-1": "t1-5"}}), "problems: a target that does not exist")
check(mv.problems({"d:a": lay(t1=["A", "B"])}, {"d:a": lay(t1=["C", "A"])}, {"d:a": {"t1-0": "t1-1", "t1-1": "t1-0"}}), "problems: a target that shows another card")
check(mv.problems({"d:a": lay(t1=["A", "A"])}, {"d:a": lay(t2=["A"])}, {"d:a": {"t1-0": "t2-0", "t1-1": "t2-0"}}), "problems: two cards on one target")
check(mv.problems({"d:a": lay(t1=["A"])}, {"d:a": lay(t1=["A"])}, {"d:a": {"t1-9": None}}), "problems: a moved id that was never a card")
check(mv.problems({"d:a": lay(t1=["A"])}, {"d:a": lay(t1=["A"])}, {"d:z": {"t1-0": None}}), "problems: a dashboard that was never built")
check(not mv.problems({"d:a": lay(t1=["A", "B"])}, {"d:a": lay(t1=["B", "A"])}, {"d:a": {"t1-0": "t1-1", "t1-1": "t1-0"}}), "problems: a swap is fine")

# ---- the real layout against the last release
cat = catalog("v5")
if not cat.exists():
    raise AssertionError("missing V5 layout fixture")
else:
    defs = {"x": xwidgets.widgets(), "v5": json.loads(cat.read_text(encoding="utf-8")), "v4": {}}
    bd.load = lambda: defs
    bd.credentials = lambda: set(bd.KEYS.values())      # the same layout on every computer: keyed cards as with keys
    with contextlib.redirect_stdout(io.StringIO()):
        out = bd.build()
    check(out.get("layoutRev") == mv.layout_rev(), "dashboards.json carries layoutRev")
    for d in out["dashboards"]:
        check(d.get("moved", []) == mv.moved_for(d["id"]), f"{d['id']}: moved entries as in MOVED_UIDS")
        check("moved" not in d or d["id"].startswith("d:"), f"{d['id']}: moved only on built-in dashboards")
    cat4 = catalog("v4")
    if cat4.exists():                                   # with the legacy backend, ids differ from the map: nothing is remapped
        defs4 = dict(defs, v4=json.loads(cat4.read_text(encoding="utf-8")))
        bd.load = lambda: defs4
        with contextlib.redirect_stdout(io.StringIO()):
            out4 = bd.build()
        check(not any("moved" in d for d in out4["dashboards"]), "V5+V4 build: no 'moved' entries (the map is for the default build)")
        check(out4.get("layoutRev") == "", "V5+V4 build: no layoutRev, so the page never records a release it did not apply")
        print("CASE legacy")
    cur = mv.layout_sigs(out["dashboards"])
    bad = mv.problems(BASE["dashboards"], cur, mv.MOVED_UIDS.get(BASE["rev"], {}))   # no key yet: nothing may have moved
    check(not bad, f"every card of the last release keeps its id or is in MOVED_UIDS[{BASE['rev']!r}] "
                   f"(run local/tools/derive_uid_moves.py): {bad[:6]}")
    # a state saved on any layout still in use (the last release, and one that ran between two releases) ends on the same cards
    for first, layout in history.items():
        wrong, lost, kept = [], [], 0
        for did, old in layout.items():
            new, ends, gone = cur.get(did, {}), {}, []
            for u, s in old.items():
                t = mv.follow(did, u, first)
                if t is None:
                    gone.append((u, s))
                elif new.get(t) != s or t in ends:
                    wrong.append(f"{did}: {u} -> {t}")
                else:
                    ends[t], kept = u, kept + 1
            # a dropped card whose like stands on the dashboard, where no other old card ends: its picks had a place to go
            lost += [f"{did}: {u}" for u, s in gone if any(x == s and v not in ends for v, x in new.items())]
        check(kept > 600 and not wrong, f"a state from before {first}: every saved pick ends on its own card ({kept} cards, {wrong[:6]})")
        check(not lost, f"a state from before {first}: a card still on its dashboard keeps its picks ({lost[:6]})")
    print("CASE layout")

done("test_uid_moves")
