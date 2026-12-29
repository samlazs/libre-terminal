"""What the terminal has to show before its data service has answered: the dashboards of the last start, or those that came
with this version, and how far a start is.

The page asks for the dashboards as soon as this server answers, and the data service needs up to a minute more. So the last
good copy (local/dashboards.json) is served at once, while `launcher.py dashboards --when-ready` builds a new one. A first
start has none, an update leaves one of the version before, and a file can be damaged: then the copy that came with
this version is served (build_dashboards.py --seed makes it, without keys and without the legacy data service)."""

from __future__ import annotations

import gzip
import hashlib
import json
import threading
from pathlib import Path

SEED = Path(__file__).resolve().parent / "dashboards.seed.json.gz"


class Damaged(ValueError):
    """The file is there and is no set of dashboards."""


class Dashboards:
    """The answer of /api/dashboards: bytes and ETag, read again only when a file changed. source: "built" (on this computer), "earlier" (by a version before
    this one, and no copy of this version) or "bundled"."""

    def __init__(self, path: Path, version: str, log=lambda _m: None):
        self.path, self.version, self.log = Path(path), version, log
        self.lock, self.held, self.source, self.rev = threading.Lock(), {}, None, None

    def _read(self, path, unpack=lambda raw: raw):
        """(bytes, ETag, version it was built by, the reason it cannot be used) of a file; OSError without one."""
        st = path.stat()
        key = (st.st_mtime_ns, st.st_size)
        if (self.held.get(path) or (None,))[0] != key:
            try:
                raw = unpack(path.read_bytes())
                got = json.loads(raw.decode("utf-8"))
                if not isinstance(got, dict) or not isinstance(got.get("dashboards"), list):
                    raise ValueError("no dashboards in it")
                new = (raw, '"' + hashlib.sha1(raw).hexdigest()[:20] + '"', got.get("app"), None)
            except (ValueError, EOFError, gzip.BadGzipFile) as e:         # UnicodeDecodeError and JSONDecodeError are ValueErrors
                self.log(f"{path.name} unreadable: {type(e).__name__}: {e}")
                new = (None, None, None, str(e))
            self.held[path] = (key, new)
        return self.held[path][1]

    def _try(self, path, unpack=lambda raw: raw):
        try:
            return self._read(path, unpack)
        except OSError:
            return None

    def get(self):
        """(bytes, ETag). Raises FileNotFoundError without any copy, Damaged when the only one cannot be read."""
        with self.lock:
            own = self._try(self.path)
            if not (own and own[0] and own[2] == self.version):
                seed = self._try(SEED, gzip.decompress)
                if seed and seed[0] and (not (own and own[0]) or seed[2] == self.version):
                    self.source, self.rev = "bundled", seed[1]
                    return seed[:2]
            if own is None or own[0] is None:
                self.source = self.rev = None
                raise FileNotFoundError(self.path) if own is None else Damaged(own[3])
            self.source, self.rev = "built" if own[2] == self.version else "earlier", own[1]
            return own[:2]


def dashboards_status(shown: Dashboards, run_dir: Path) -> dict:
    """For /api/services: which copy the page gets now ("shown", "rev" is its ETag: another one, and there is a newer set to load), and what the build of this start
    does: "waiting" for the data service, "building", "ready", "failed" (with why) or "none"."""
    try:
        shown.get()
    except (OSError, ValueError):
        pass
    try:
        st = json.loads((Path(run_dir) / "dashboards.json").read_text(encoding="utf-8"))
        state, why = str(st.get("state") or "none"), str(st.get("why") or "")[:300]
    except (OSError, ValueError, AttributeError):
        state, why = "none", ""
    return {"state": state, "why": why, "shown": shown.source or "missing", "rev": shown.rev}
