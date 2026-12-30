"""A scripted MCP client over real pipes, and a stand-in for the terminal's page server, for test_mcp_cli_*.py."""

import http.server
import json
import os
import select
import subprocess
import sys
import threading
import time
import urllib.parse

from _common import ROOT

import local_paths
from version import VERSION

SERVER = ROOT / "terminal" / "mcp_server.py"
MODERN = "2026-07-28"
META = {"io.modelcontextprotocol/protocolVersion": MODERN, "io.modelcontextprotocol/clientCapabilities": {},
        "io.modelcontextprotocol/clientInfo": {"name": "scripted", "version": "1"}}
HELLO = {"capabilities": {}, "clientInfo": {"name": "scripted", "version": "1"}}


def modern(**params):
    return dict(params, _meta=META)


def snapshot(p):
    return {"content": f"## {p.get('symbol')} \u2026 \u00fcn\u00efcode \u2028", "as_of": "2026-11-27", "currency": "USD", "sources": [{"name": "Fixture"}],
            "results": [{"symbol": p.get("symbol"), "last": 11.0}]}


class Client:
    """One app: starts the server as a child, writes lines, keeps every byte the server wrote to stdout."""

    def __init__(self, port=None, *, argv=None, env=None):
        e = {k: v for k, v in os.environ.items() if k not in ("LT_TURN_TOKEN", "TERMINAL_UI_PORT")}
        e.update(env or {})
        cmd = argv or [sys.executable, str(SERVER)]
        self.p = subprocess.Popen(cmd + (["--ui-port", str(port)] if port else []), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, env=e)
        self.raw, self.err, self.got = [], [], []
        self._cv = threading.Condition()
        self._n = 0
        self._readers = [threading.Thread(target=self._read, daemon=True), threading.Thread(target=self._read_err, daemon=True)]
        for t in self._readers:
            t.start()

    def _read(self):
        try:
            for line in self.p.stdout:
                with self._cv:
                    self.raw.append(line)
                    try:
                        self.got.append(json.loads(line.decode("utf-8")))
                    except ValueError:
                        self.got.append({"not_json": line})
                    self._cv.notify_all()
        except (OSError, ValueError):
            pass  # lt-allow: the app was closed: there is nothing more to read

    def _read_err(self):
        try:
            for line in self.p.stderr:
                self.err.append(line)
        except (OSError, ValueError):
            pass  # lt-allow: the app was closed: there is nothing more to read

    def write(self, data: bytes):
        self.p.stdin.write(data)
        self.p.stdin.flush()

    def send(self, obj):
        self.write(json.dumps(obj).encode("utf-8") + b"\n")

    def ask(self, method, params=None, mid=None):
        """Send a request without waiting; returns its id."""
        self._n += 1
        mid = mid if mid is not None else self._n
        self.send({"jsonrpc": "2.0", "id": mid, "method": method, **({"params": params} if params is not None else {})})
        return mid

    def notify(self, method, params=None):
        self.send({"jsonrpc": "2.0", "method": method, **({"params": params} if params is not None else {})})

    def wait(self, pred, timeout=30.0):
        """The first message the predicate accepts (None after the timeout); it is taken out of the list."""
        end = time.monotonic() + timeout
        with self._cv:
            while True:
                for i, m in enumerate(self.got):
                    if pred(m):
                        return self.got.pop(i)
                left = end - time.monotonic()
                if left <= 0:
                    return None
                self._cv.wait(left)

    def answer(self, mid, timeout=30.0):
        return self.wait(lambda m: isinstance(m, dict) and m.get("id") == mid, timeout)

    def rpc(self, method, params=None, timeout=30.0):
        return self.answer(self.ask(method, params), timeout)

    def tool(self, name, args=None, timeout=30.0):
        """(is_error, payload) of one tools/call."""
        r = self.rpc("tools/call", {"name": name, "arguments": args or {}}, timeout)["result"]
        return r["isError"], json.loads(r["content"][0]["text"])

    def close(self, timeout=15):
        """Close stdin as an app does; the exit code."""
        try:
            self.p.stdin.close()
        except OSError:
            pass  # lt-allow: the server ended first, and its exit code is what counts
        try:
            code = self.p.wait(timeout)
        except subprocess.TimeoutExpired:
            self.p.kill()
            code = None
        for t in self._readers:
            t.join(5)
        return code

    def stderr(self) -> str:
        return b"".join(self.err).decode("utf-8", "replace")


class Terminal:
    """Answers /api/config like the page server, and /x/<view> from `views` ({view: fn(params) -> dict}). A view that is None
    never answers: it notes when the caller hung up. Loopback only."""

    def __init__(self, views=None, *, folder=None, version=VERSION, name=""):
        outer = self
        self.views, self.seen, self.hung_up = dict(views or {}), [], []
        self.config = {"product": "Libre Terminal", "version": version, "folder": folder or local_paths.folder_id(),
                       "backends": [{"id": "v5", "url": "http://127.0.0.1:9"}]}

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass  # lt-allow: a quiet test server

            def do_GET(self):
                u = urllib.parse.urlsplit(self.path)
                params = dict(urllib.parse.parse_qsl(u.query))
                if u.path == "/api/config":
                    return self._json(200, outer.config)
                outer.seen.append((u.path, params))
                fn = outer.views.get(u.path.removeprefix("/x/"), KeyError)
                if fn is None:
                    end = time.monotonic() + 20
                    while time.monotonic() < end:
                        if select.select([self.connection], [], [], 0.02)[0]:
                            try:
                                gone = not self.connection.recv(1)
                            except OSError:
                                gone = True
                            if gone:
                                outer.hung_up.append(time.monotonic())
                                self.close_connection = True
                                return None
                    return None
                if fn is KeyError:
                    return self._json(404, {"error": {"kind": "not_covered", "message": "No such view."}, "sources": []})
                try:
                    return self._json(200, fn(params))
                except LookupError as e:
                    return self._json(502, {"error": {"kind": "upstream", "message": str(e.args[0])}, "sources": []})

            def _json(self, code, obj):
                b = json.dumps(obj).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


def until(cond, timeout=10.0) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.01)
    return bool(cond())
