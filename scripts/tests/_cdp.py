"""A page in a headless browser with the keys, the pointer and the input method of a real one: events that JavaScript in a page cannot make.
The browser's debugging protocol over a WebSocket on 127.0.0.1, with the standard library."""
import base64
import contextlib
import json
import os
import shutil
import socket
import struct
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path

from _browser import headless

HOME = {k: os.environ[k] for k in ("USERPROFILE", "HOME") if k in os.environ}      # a suite may move its own home before the browser starts; Edge does not start in an empty one everywhere
KEYS = {"Enter": 13, "Escape": 27, "Tab": 9, "Backspace": 8, "ArrowUp": 38, "ArrowDown": 40, "ArrowLeft": 37, "ArrowRight": 39}
CTRL, SHIFT = 2, 8


class Page:
    covered = ""                                                  # what lay over the place of the last click

    def __init__(self, url, width=1440, height=900):
        self.profile = tempfile.mkdtemp(prefix="terminal-edge-")
        self.proc = subprocess.Popen(headless(self.profile, "--remote-debugging-port=0", "--remote-debugging-address=127.0.0.1", f"--window-size={width},{height}",
                                              "--disable-renderer-backgrounding", "--host-resolver-rules=MAP * ~NOTFOUND,EXCLUDE 127.0.0.1", "about:blank"), env={**os.environ, **HOME},
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.sock, self.buf, self.last, self.events = None, b"", 0, []
        port = Path(self.profile) / "DevToolsActivePort"
        end, first = time.monotonic() + 40, None
        while first is None and time.monotonic() < end:
            with contextlib.suppress(OSError, IndexError, ValueError):
                self.port = int(port.read_text().split()[0])
                first = next(iter(self.windows()), None)
            time.sleep(0.05)
        assert first, "the browser opened its debugging port"
        self._join(first["webSocketDebuggerUrl"])
        self.size(width, height)
        self.call("Page.navigate", url=url)

    def windows(self):
        """The pages this browser has open now, newest first."""
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/json/list", timeout=3) as r:
            return [t for t in json.load(r) if t["type"] == "page"]

    def second(self, known, seconds=20):
        """The window that opened since windows() gave `known`, with keys and a pointer of its own. It ends with this one."""
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            new = next((t for t in self.windows() if t["id"] not in {k["id"] for k in known}), None)
            if new:
                other = object.__new__(Page)
                other.profile, other.proc, other.port, other.sock, other.buf, other.last, other.events = self.profile, None, self.port, None, b"", 0, []
                other._join(new["webSocketDebuggerUrl"])
                return other
            time.sleep(0.05)
        raise AssertionError("never: a second window")

    def _join(self, target):
        host, path = target.split("://", 1)[1].split("/", 1)
        self.sock = socket.create_connection((host.split(":")[0], int(host.split(":")[1])), timeout=60)
        self.sock.sendall((f"GET /{path} HTTP/1.1\r\nHost: {host}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Version: 13\r\n"
                           f"Sec-WebSocket-Key: {base64.b64encode(os.urandom(16)).decode()}\r\n\r\n").encode())
        while b"\r\n\r\n" not in self.buf:
            self.buf += self.sock.recv(4096)
        self.buf = self.buf.split(b"\r\n\r\n", 1)[1]
        for domain in ("Page", "Runtime", "Network"):
            self.call(domain + ".enable")

    def _read(self, n):
        while len(self.buf) < n:
            got = self.sock.recv(65536)
            assert got, "the browser is still there"
            self.buf += got
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def _message(self):
        text = b""
        while True:
            first, size = self._read(2)
            size = struct.unpack("!H", self._read(2))[0] if size == 126 else struct.unpack("!Q", self._read(8))[0] if size == 127 else size
            text += self._read(size)
            if first & 0x80:
                return json.loads(text)

    def calls(self, *several):
        """Sends all, then waits for all: [(method, params), ...]. Returns the answer to the last."""
        out = b""
        for method, params in several:
            self.last += 1
            body, mask = json.dumps({"id": self.last, "method": method, "params": params}).encode(), os.urandom(4)
            size = bytes([0x80 | len(body)]) if len(body) < 126 else b"\xfe" + struct.pack("!H", len(body)) if len(body) < 65536 else b"\xff" + struct.pack("!Q", len(body))
            out += b"\x81" + size + mask + bytes(b ^ mask[i & 3] for i, b in enumerate(body))
        self.sock.sendall(out)
        while True:
            m = self._message()
            if "method" in m:
                self.events.append(m)
            elif "error" in m:
                raise AssertionError(f"the browser refused: {m['error']}")
            elif m.get("id") == self.last:
                return m["result"]

    def call(self, method, **params):
        return self.calls((method, params))

    def js(self, code):
        got = self.call("Runtime.evaluate", expression=code, returnByValue=True, awaitPromise=True)
        assert "exceptionDetails" not in got, f"in the page: {code[:200]}: {got.get('exceptionDetails')}"
        return got["result"].get("value")

    def until(self, code, what, seconds=20):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            try:
                got = self.js(code)
            except AssertionError as e:                       # one page goes, the next one comes
                if "navigated or closed" not in str(e) and "Cannot find context" not in str(e):
                    raise
                got = None
            if got:
                return got
            time.sleep(0.02)
        with contextlib.suppress(AssertionError, OSError):
            what += ": " + " ".join(self.js("([...document.querySelectorAll('.modal')].at(-1) || document.body).innerText").split())[:600]
        raise AssertionError("never: " + (f"[the last click landed on {self.covered}] " if self.covered else "") + what)

    def type(self, text):
        self.calls(*[("Input.dispatchKeyEvent", {"type": t, "key": c, **({"text": c, "unmodifiedText": c} if t == "keyDown" else {})}) for c in text for t in ("keyDown", "keyUp")])

    def press(self, key, mod=0, times=1):
        base = {"key": key, "windowsVirtualKeyCode": KEYS.get(key) or ord(key.upper()), "modifiers": mod}
        self.calls(*[("Input.dispatchKeyEvent", {**base, "type": t, **({"text": "\r"} if key == "Enter" and t == "keyDown" else {})}) for _ in range(times) for t in ("keyDown" if key == "Enter" else "rawKeyDown", "keyUp")])

    def clear(self):
        self.calls(("Input.dispatchKeyEvent", {"type": "rawKeyDown", "key": "a", "windowsVirtualKeyCode": 65, "modifiers": CTRL, "commands": ["selectAll"]}), ("Input.dispatchKeyEvent", {"type": "keyUp", "key": "a"}))
        self.press("Backspace")

    def at(self, selector):
        return self.js("(() => { const r = document.querySelector(%s).getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; })()" % json.dumps(selector))

    def move(self, x, y):
        self.call("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y)

    def click(self, selector):
        """As a person does: scroll to it when it is out of sight, press once it stands still and nothing lies over it. What still did after three
        seconds is named by the next until() that waits in vain."""
        self.js("document.querySelector(%s).scrollIntoView({block: 'nearest', inline: 'nearest'}); 1" % json.dumps(selector))
        x, y, end, self.covered = *self.at(selector), time.monotonic() + 3, ""
        while time.monotonic() < end:
            time.sleep(0.02)
            was, (x, y) = (x, y), self.at(selector)
            self.covered = self.js("(() => { const n = document.querySelector(%s), o = document.elementFromPoint(%s, %s); return !o ? 'outside the window at %s' : n.contains(o) || o.contains(n) ? '' : o.outerHTML.slice(0, 160); })()"
                                   % (json.dumps(selector), x, y, (x, y)))
            if was == (x, y) and not self.covered:
                break
        self.calls(*[("Input.dispatchMouseEvent", {"type": t, "x": x, "y": y, "button": "left", "clickCount": 1}) for t in ("mousePressed", "mouseReleased")])

    def size(self, width, height):
        self.call("Emulation.setDeviceMetricsOverride", width=width, height=height, deviceScaleFactor=1, mobile=False)

    def picture(self, path, clip=None):
        got = self.call("Page.captureScreenshot", format="png", **({"clip": {**dict(zip(("x", "y", "width", "height"), clip, strict=True)), "scale": 1}} if clip else {}))
        Path(path).write_bytes(base64.b64decode(got["data"]))

    def close(self):
        if self.sock:
            self.sock.close()
        if not self.proc:
            return
        self.proc.kill()
        with contextlib.suppress(subprocess.TimeoutExpired):
            self.proc.wait(20)
        shutil.rmtree(self.profile, ignore_errors=True)
