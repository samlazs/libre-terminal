"""What the terminal has to show before its data service has answered: the dashboards of the last start, or those that came
with this version, and how far a start is.

The page asks for the dashboards as soon as this server answers, and the data service needs up to a minute more. So a set that
is what this computer would build anyway is served at once, while `launcher.py dashboards --when-ready` builds a new one. Card
ids are places in a set: they change with the version, with the legacy data service, with the packages of the data service and
with the keys. made_for() names all four, every set carries it, and only a set made for exactly what is here now counts, also right after a
build (a set built without the legacy service, because that did not come up, is an earlier one):
  built     local/dashboards.json, of the last start
  bundled   the copy that came with this version (build_dashboards.py --seed: no keys, no legacy data service)
  earlier   local/dashboards.json made for something else. The launcher opens the page once the new one is there, so this is
            seen only when it could not be built
  missing   none of these (/api/services says so; the page gets an error)
Only `built` may move the card ids of a saved layout or stamp its uidrev: the others are answered without a layoutRev, so the
page leaves both alone, and what it would save with ids that mean other cards later is refused (unsaved)."""

from __future__ import annotations

import gzip
import hashlib
import http.client
import json
import threading
from pathlib import Path

import keys_api

SEED = Path(__file__).resolve().parent / "dashboards.seed.json.gz"
V5_ENV = Path(__file__).resolve().parents[1] / ".venv-v5"
BY_ID = ("v", "uidrev", "dashboards", "cardview", "srcsel", "viewsel", "colsel", "libsel")          # what a saved state says about cards by their id


def keys_set() -> set:
    """The names of the API keys that are set (never their values): in OpenBB's settings, or outside them, where the data service finds them too."""
    outside = keys_api.environment_ids()
    try:
        return outside | {k for k, v in json.loads((Path.home() / ".openbb_platform" / "user_settings.json").read_text(encoding="utf-8")).get("credentials", {}).items() if v}
    except (OSError, ValueError, AttributeError):
        return outside


def packages() -> str:
    """A short name for the exact versions of the data service installed here."""
    found = {d.name.lower() for lib in ("Lib/site-packages", "lib/python*/site-packages") for d in V5_ENV.glob(f"{lib}/openbb*.dist-info")}
    return hashlib.sha1("\n".join(sorted(found)).encode()).hexdigest()[:12]


def made_for(version: str, v4: bool, keys) -> dict:
    """What the cards of a set of dashboards and their ids depend on."""
    return {"app": version, "v4": bool(v4), "keys": sorted(keys), "packages": packages()}


WHO = "/_terminal/service"            # answered by scripts/run_backend.py itself, whatever OpenBB has at that moment


def who_answers(name: str, port: int, timeout: float = 1.0) -> bool | None:
    """Is it the data service `name` ("v5" or "v4") that answers on this port? False: another program does. None: nobody, or not in time."""
    c = http.client.HTTPConnection("127.0.0.1", int(port), timeout=timeout)
    try:
        c.request("GET", WHO)
        r = c.getresponse()
        return r.status == 200 and json.loads(r.read(500)).get("service") == name
    except OSError:
        return None  # lt-allow: nobody there, or one that is too busy to say: the caller is told exactly that
    except (http.client.HTTPException, ValueError, AttributeError):
        return False
    finally:
        c.close()


def port_taken(run_dir, name: str) -> dict | None:
    """{port, why, command} when the last start left out this data service because another program has its port (launcher.port_taken), else None. The command
    starts the terminal on another one."""
    try:
        st = json.loads((Path(run_dir) / f"{name}.stopped.json").read_text(encoding="utf-8"))
        return {"port": int(st["port"]), "why": str(st["why"])[:300], "command": str(st["command"])[:200]}
    except (OSError, ValueError, KeyError, TypeError):
        return None  # lt-allow: no such note, or one of a service that gave up for another reason (server.service_status says that one)


def job_state(run_dir) -> tuple[str, str]:
    """How far the build of this start is, and why it failed."""
    try:
        st = json.loads((Path(run_dir) / "dashboards.json").read_text(encoding="utf-8"))
        return str(st.get("state") or "none"), str(st.get("why") or "")[:300]
    except (OSError, ValueError, AttributeError):
        return "none", ""


class Damaged(ValueError):
    """The file is there and is no set of dashboards."""


class Dashboards:
    """The answer of /api/dashboards: bytes and ETag, read again only when a file changed. source: "built", "bundled" or "earlier" (above).
    now: gives made_for() of this moment. run_dir: where the build of this start says how far it is."""

    def __init__(self, path: Path, now, run_dir: Path, log=lambda _m: None):
        self.path, self.now, self.run_dir, self.log = Path(path), now, Path(run_dir), log
        self.lock, self.held, self.source, self.rev, self.on_page = threading.Lock(), {}, None, None, None

    def _read(self, path, unpack=lambda raw: raw):
        """(bytes, ETag, what it was made for, the reason it cannot be used, its layoutRev) of a file; OSError without one."""
        st = path.stat()
        key = (st.st_mtime_ns, st.st_size)
        if (self.held.get(path) or (None,))[0] != key:
            try:
                raw = unpack(path.read_bytes())
                got = json.loads(raw.decode("utf-8"))
                if not isinstance(got, dict) or not isinstance(got.get("dashboards"), list):
                    raise ValueError("no dashboards in it")
                made = got.get("madeFor")
                new = (raw, _etag(raw), made if isinstance(made, dict) else {"app": got.get("app")}, None, got.get("layoutRev"))
            except (ValueError, EOFError, gzip.BadGzipFile) as e:         # UnicodeDecodeError and JSONDecodeError are ValueErrors
                self.log(f"{path.name} unreadable: {type(e).__name__}: {e}")
                new = (None, None, None, str(e), None)
            self.held[path] = (key, new)
        return self.held[path][1]

    def _try(self, path, unpack=lambda raw: raw):
        try:
            return self._read(path, unpack)
        except OSError:
            return None  # lt-allow: no such file: get() answers with the next set, or says that there is none

    def _still(self, got):
        """The set without its layoutRev."""
        if not got[4]:
            return got[:2]
        kept = self.held.get("still")
        if not kept or kept[0] != got[1]:
            raw = json.dumps({**json.loads(got[0]), "layoutRev": ""}).encode("utf-8")
            kept = self.held["still"] = (got[1], raw, _etag(raw))
        return kept[1:]

    def get(self, for_page=False):
        """(bytes, ETag). Raises FileNotFoundError without any copy, Damaged when the only one cannot be read. for_page: it is on screen from now on."""
        with self.lock:
            if for_page:
                self.on_page = "missing"                # unless one of these can be shown
            now, own = self.now(), self._try(self.path)
            usable = bool(own and own[0])
            if usable and own[2] == now:
                self.source, out = "built", self._still(own) if now["v4"] else own[:2]
            elif (seed := self._try(SEED, gzip.decompress)) and seed[0] and seed[2] == now:
                self.source, out = "bundled", self._still(seed)
            elif usable:
                self.source, out = "earlier", self._still(own)
            else:
                self.source = self.rev = None
                raise FileNotFoundError(self.path) if own is None else Damaged(own[3])
            self.rev = out[1]
            if for_page:
                self.on_page = self.source
            return out

    def fits(self) -> bool:
        """Is there a set that is what this computer would build now?"""
        try:
            self.get()
        except (OSError, ValueError):
            return False
        return self.source != "earlier"

    def unsaved(self, state_file: Path, new: dict) -> str | None:
        """Why this state is not saved, or None. While the page shows a set that is not `built`, changes to cards by their id are refused; lists, notes and the
        rest are saved. On the bundled set they are saved too for a layout that is on its ids already. A page opened before this server was started has the
        ids and the uidrev of its own set and saves both together: they are moved at its next load like any older layout."""
        shown = self.on_page
        if shown in (None, "built"):
            return None
        try:
            old = json.loads(Path(state_file).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            old = {}
        same_ids = shown == "bundled" and old.get("v") == new.get("v") and old.get("uidrev") == new.get("uidrev") == self._try(SEED, gzip.decompress)[4]
        if same_ids or _by_id({"v": new.get("v"), **old}) == _by_id(new):
            return None
        self.log(f"a changed layout was not saved: the dashboards on screen are not the ones built here ({shown})")
        return ("these dashboards are from before an update or a new key. Restart the terminal, then change them" if shown == "earlier"
                else "the dashboards are still being prepared. Reload the page in a minute, then change them")


def _etag(raw: bytes) -> str:
    return '"' + hashlib.sha1(raw).hexdigest()[:20] + '"'


def _by_id(state: dict) -> str:
    def bare(v):                                    # {} and no entry mean the same
        return {k: b for k, x in v.items() if (b := bare(x)) not in ({}, [], None)} if isinstance(v, dict) else v
    state = state if isinstance(state, dict) else {}
    private = state.get("private") if isinstance(state.get("private"), dict) else {}
    return json.dumps(bare({**{k: state.get(k) for k in BY_ID}, "wlsel": private.get("wlsel", state.get("wlsel"))}), sort_keys=True)


def dashboards_status(shown: Dashboards) -> dict:
    """For /api/services: which copy the page gets now ("shown", "rev" is its ETag: another one, and there is a newer set to load), and what the build of this start
    does: "waiting" for the data service, "building", "ready", "failed" (with why) or "none"."""
    shown.fits()
    state, why = job_state(shown.run_dir)
    return {"state": state, "why": why, "shown": shown.source or "missing", "rev": shown.rev}
