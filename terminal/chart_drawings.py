"""Drawings on the TradingView chart, saved per ticker in local/state/chart-drawings.json.

The chart page (served by the V5 backend) loads a ticker's drawings when that ticker's chart opens and saves them
whenever they change (chart_drawings.js). The backend answers at PATH, inside its request guard:

  GET  PATH?symbol=AAPL                      -> 200 {"symbol", "rev", "drawings"}
  PUT  PATH  {"symbol", "rev", "drawings"}   -> 200 {"symbol", "rev"}; 409 {"symbol", "rev", "drawings"} when "rev" is
                                                 not the stored revision (another chart of the same ticker saved first)

Each ticker carries a revision that goes up by one on every save, so two charts of one ticker never overwrite each
other's work unseen: the page merges what the other saved and saves again. A file that cannot be parsed is moved
aside (chart-drawings.corrupt-<time>.json), never overwritten.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from pathlib import Path

import local_paths

PATH = "/_terminal/chart_drawings"
FILE_NAME = "chart-drawings.json"
MAX_DRAWINGS = 1000                 # per ticker
MAX_TICKER_BYTES = 256 * 1024       # one ticker's drawings, as JSON
MAX_BODY = 512 * 1024               # one PUT
MAX_TICKERS = 5000
_SYMBOL = re.compile(r"[A-Z0-9^][A-Z0-9^.=_&-]{0,39}")
_SCRIPT = Path(__file__).with_name("chart_drawings.js")


class Invalid(ValueError):
    """The request cannot be stored (bad ticker, not a list of drawings, too large)."""


class Conflict(Exception):
    """The stored revision is not the one the page started from."""

    def __init__(self, current: dict):
        super().__init__("stale revision")
        self.current = current


def norm_symbol(raw) -> str | None:
    """'aapl ' -> 'AAPL'; None for anything that is not a plain ticker (^GSPC, EURUSD=X, BRK-B, 0700.HK pass)."""
    if not isinstance(raw, str):
        return None
    s = raw.strip().upper()
    return s if _SYMBOL.fullmatch(s) and re.search(r"[A-Z0-9]", s) else None


def check_drawings(drawings) -> str:
    """The drawings as compact JSON, or Invalid. Each drawing is an object with a short string "type"."""
    if not isinstance(drawings, list):
        raise Invalid("drawings must be a list")
    if len(drawings) > MAX_DRAWINGS:
        raise Invalid(f"at most {MAX_DRAWINGS} drawings per ticker")
    for d in drawings:
        if not isinstance(d, dict) or not isinstance(d.get("type"), str) or not 0 < len(d["type"]) <= 40:
            raise Invalid("each drawing must be an object with a type")
    try:
        text = json.dumps(drawings, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    except ValueError as e:
        raise Invalid("drawings must be finite JSON") from e
    if len(text.encode("utf-8")) > MAX_TICKER_BYTES:
        raise Invalid(f"drawings for one ticker are limited to {MAX_TICKER_BYTES // 1024} KB")
    return text


class Store:
    """The drawings file, read once and reread when another process changed it; writes are atomic."""

    def __init__(self, path: Path | str | None = None):
        self.path = Path(path) if path else local_paths.STATE_DIR / FILE_NAME
        self._lock = threading.Lock()
        self._data: dict | None = None
        self._stamp = None

    def _file_stamp(self):
        try:
            st = self.path.stat()
            return (st.st_mtime_ns, st.st_size)
        except FileNotFoundError:
            return None

    def _load(self) -> dict:
        stamp = self._file_stamp()
        if self._data is not None and stamp == self._stamp:
            return self._data
        data = {"v": 1, "symbols": {}}
        if stamp is not None:
            raw = self.path.read_bytes()        # OSError (a scanner holding the file) fails this request, nothing cached
            try:
                obj = json.loads(raw.decode("utf-8"))
                if not isinstance(obj, dict) or not isinstance(obj.get("symbols"), dict):
                    raise ValueError("not a drawings file")
                for sym, rec in obj["symbols"].items():
                    if (norm_symbol(sym) == sym and isinstance(rec, dict) and isinstance(rec.get("drawings"), list)
                            and isinstance(rec.get("rev"), int) and not isinstance(rec.get("rev"), bool)):
                        data["symbols"][sym] = rec
            except ValueError:                  # not JSON or not UTF-8 (UnicodeDecodeError is a ValueError)
                aside = self.path.with_name(f"chart-drawings.corrupt-{time.strftime('%Y%m%d-%H%M%S')}.json")
                local_paths.replace_file(self.path, aside)      # OSError: fail the request, never write over it
                stamp = self._file_stamp()
        self._data, self._stamp = data, stamp
        return data

    def _write(self, data: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(f"{self.path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        try:
            with open(tmp, "w", encoding="utf-8", newline="\n") as f:
                json.dump(data, f, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
                f.flush()
                os.fsync(f.fileno())
            local_paths.replace_file(tmp, self.path)
        finally:
            if tmp.exists():
                try:
                    tmp.unlink()
                except OSError:
                    pass
        self._data, self._stamp = data, self._file_stamp()

    def get(self, symbol: str) -> dict:
        with self._lock:
            rec = self._load()["symbols"].get(symbol) or {}
            return {"symbol": symbol, "rev": rec.get("rev", 0), "drawings": list(rec.get("drawings") or [])}

    def put(self, symbol: str, drawings, base_rev) -> int:
        """Store a ticker's drawings and return the new revision; Conflict when base_rev is stale."""
        if isinstance(base_rev, bool) or not isinstance(base_rev, int) or base_rev < 0:
            raise Invalid("rev must be the revision the drawings were loaded at")
        check_drawings(drawings)
        with self._lock:
            data = self._load()
            rec = data["symbols"].get(symbol)
            cur = rec["rev"] if rec else 0
            if base_rev != cur:
                raise Conflict({"symbol": symbol, "rev": cur, "drawings": list(rec["drawings"]) if rec else []})
            if rec is None and not drawings:
                return 0                                    # nothing saved, nothing to save
            if rec is None and len(data["symbols"]) >= MAX_TICKERS:
                raise Invalid(f"drawings are kept for at most {MAX_TICKERS} tickers")
            symbols = dict(data["symbols"])
            symbols[symbol] = {"rev": cur + 1, "updated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                               "drawings": drawings}
            self._write({"v": 1, "symbols": symbols})
            return cur + 1


_STORE: Store | None = None


def store() -> Store:
    global _STORE
    if _STORE is None:
        _STORE = Store()
    return _STORE


def handle(method: str, query: str, body: bytes, content_type: str, st: Store | None = None) -> tuple[int, dict]:
    """One request to PATH: (HTTP status, JSON answer). A file that cannot be read or written: 503, nothing changed."""
    st = st or store()
    try:
        return _handle(method, query, body, content_type, st)
    except OSError:
        return 503, {"error": "the drawings file cannot be read or written right now"}


def _handle(method: str, query: str, body: bytes, content_type: str, st: Store) -> tuple[int, dict]:
    from urllib.parse import parse_qs

    if method == "GET":
        sym = norm_symbol((parse_qs(query).get("symbol") or [""])[0])
        if not sym:
            return 400, {"error": "symbol is missing or not a ticker"}
        return 200, st.get(sym)
    if method != "PUT":
        return 405, {"error": "use GET or PUT"}
    if content_type.split(";")[0].strip().lower() != "application/json":
        return 415, {"error": "send JSON"}
    if len(body) > MAX_BODY:
        return 413, {"error": f"at most {MAX_BODY // 1024} KB per save"}
    try:
        req = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return 400, {"error": "body is not JSON"}
    if not isinstance(req, dict):
        return 400, {"error": "body must be an object"}
    sym = norm_symbol(req.get("symbol"))
    if not sym:
        return 400, {"error": "symbol is missing or not a ticker"}
    try:
        rev = st.put(sym, req.get("drawings"), req.get("rev"))
    except Invalid as e:
        return 400, {"error": str(e)}
    except Conflict as c:
        return 409, c.current
    return 200, {"symbol": sym, "rev": rev}


def client_script() -> str:
    """The chart page's loader and saver, as a <script> element."""
    return "<script>" + _SCRIPT.read_text(encoding="utf-8") + "</script>"
