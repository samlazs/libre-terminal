"""Download an authenticated Railway SQLite snapshot into a separate local read-only copy."""
from __future__ import annotations

import os
import pathlib
import sqlite3
import sys
import tempfile
import urllib.parse
import urllib.request

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "terminal"))
from local_paths import LOCAL

LIMIT = 32 * 1024 * 1024


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def sync(url, token, dest):
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password or parts.query or parts.fragment or parts.path not in ("", "/", "/snapshot"):
        raise ValueError("Use the worker's HTTPS origin or /snapshot URL")
    if not token:
        raise ValueError("HL_EXPORT_TOKEN is required")
    request = urllib.request.Request(urllib.parse.urlunsplit(("https", parts.netloc, "/snapshot", "", "")),
                                     headers={"Authorization": "Bearer " + token})
    dest.parent.mkdir(parents=True, exist_ok=True)
    opener = urllib.request.build_opener(NoRedirect())
    tmp = None
    try:
        with opener.open(request, timeout=30) as response:
            with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as f:
                tmp = pathlib.Path(f.name)
                total = 0
                while chunk := response.read(64 * 1024):
                    total += len(chunk)
                    if total > LIMIT:
                        raise ValueError("Snapshot exceeds size limit")
                    f.write(chunk)
        db = sqlite3.connect(tmp.resolve().as_uri() + "?mode=ro", uri=True)
        try:
            db.execute("PRAGMA trusted_schema=OFF")
            if db.execute("PRAGMA quick_check").fetchone() != ("ok",):
                raise ValueError("Invalid SQLite snapshot")
            names = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if not {"auto_cohort", "replay"}.issubset(names):
                raise ValueError("Not a Hyperliquid collector database")
        finally:
            db.close()
        os.replace(tmp, dest)
        tmp = None
        return total
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


if __name__ == "__main__":
    result = sync(os.environ.get("HL_WORKER_URL", ""), os.environ.get("HL_EXPORT_TOKEN", ""),
                  LOCAL / "hyperliquid-cloud.sqlite3")
    print(f"Downloaded {result} bytes to the separate cloud snapshot. Set HL_CLOUD_READ=1 before starting Libre Terminal.")
