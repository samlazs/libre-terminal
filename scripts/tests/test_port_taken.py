"""The page while another program has the port of the data service: the real page in a headless browser on the real server. It names the cause and the remedy,
promises no data, asks the other program nothing, and goes on by itself once the data service was started after all. Skipped without a Chromium browser."""

import http.server
import json
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from unittest.mock import patch

from _browser import find_browser
from _common import browser_server, check, done

browser = find_browser()
if not browser:
    print("test_port_taken: skipped: Microsoft Edge / Chrome not found")
    print("test_port_taken: 0 checks passed")
    sys.exit(0)  # lt-allow: no browser on this computer; run_all counts the 'skipped' line above as a skip

import local_paths  # noqa: E402
import server  # noqa: E402

local_paths.ensure()
server.log = lambda _m: None
NOTE = local_paths.RUN_DIR / "v5.stopped.json"
asked = []


class Other(http.server.BaseHTTPRequestHandler):
    """The other program, of the most misleading kind: it answers everything, for any page."""

    def log_message(self, *a):
        return None

    def do_GET(self):
        asked.append(self.path)
        self.send_response(200)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"{}")


# what the page shows, written into the page by itself: at first, and after the note was changed (AFTER)
LOOK = """<script>(async function () {
  var T = window.T, end = Date.now() + 20000, all = [];
  function wait(ms) { return new Promise(function (r) { setTimeout(r, ms); }); }
  function look() {
    var v5 = T.S.backends.filter(function (b) { return b.id === "v5"; })[0];
    var text = function (id) { var n = document.getElementById(id); return n && !n.classList.contains("hidden") ? n.innerText : ""; };
    all.push({ service: v5.service, up: v5.up, banner: text("banner"), warm: text("warm-banner") + text("warm-status"), side: document.getElementById("backend-status").innerText,
      command: (document.querySelector("#banner code") || {}).textContent || "", cards: (document.querySelector("#grid") || document.body).innerText });
  }
  while (!(T && T.S && T.S.booted) && Date.now() < end) await wait(50);
  await wait(3000); look();
  await wait(9000); look();
  await fetch("/test/after"); await wait(17000); look();
  var pre = document.createElement("pre"); pre.id = "seen"; pre.textContent = encodeURIComponent(JSON.stringify(all)); document.body.appendChild(pre);
})();</script></body>"""
after = [None]


class Handler(server.Handler):
    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/":
            page = (server.STATIC / "index.html").read_text(encoding="utf-8")
            return self._send(200, page.replace("</body>", LOOK).encode("utf-8"), "text/html; charset=utf-8")
        if path == "/api/warm":                # the first boards are being loaded: they do not need the data service
            return self._json(200, {"phase": "landing", "done": 1, "total": 4, "landing_ready": False})
        if path == "/test/after":
            after[0]()
            return self._json(200, {})
        if path.startswith("/x/") and path != "/x/widgets.json":
            return self._json(502, {"error": {"kind": "upstream", "message": "not in this test"}})
        return super().do_GET()


class Srv(server.ThreadingHTTPServer):
    daemon_threads = True


other = browser_server(http.server.ThreadingHTTPServer, Other)
threading.Thread(target=other.serve_forever, daemon=True).start()
port = other.server_address[1]
httpd = browser_server(Srv, Handler)
threading.Thread(target=httpd.serve_forever, daemon=True).start()
COMMAND = f"Start.cmd --v5-port {port + 100}"
COMING = re.compile(r"starting|restarting|load by themselves|loads? by itself|appear automatically|as soon as|waiting for the data|Warming|Preparing", re.I)
config = dict(server.CONFIG, backends=[dict(b, url=f"http://127.0.0.1:{port}") if b["id"] == "v5" else b for b in server.CONFIG["backends"]])


def seen(then):
    asked.clear()
    after[0] = then
    (local_paths.RUN_DIR / "v5.json").unlink(missing_ok=True)
    NOTE.write_text(json.dumps({"why": f"port {port} is used by another program", "port": port, "command": COMMAND}), encoding="utf-8")
    profile = tempfile.mkdtemp(prefix="terminal-edge-")
    try:
        r = subprocess.run([browser, "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check", "--disable-extensions", "--window-size=2560,1440",
                            f"--user-data-dir={profile}", "--virtual-time-budget=60000", "--dump-dom", f"http://127.0.0.1:{httpd.server_address[1]}/"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90)
    finally:
        shutil.rmtree(profile, ignore_errors=True)
    found = re.search(r'<pre id="seen">([^<]+)</pre>', r.stdout)
    check(found, f"the page was looked at ({r.stdout[-300:]})")
    from urllib.parse import unquote
    return json.loads(unquote(found[1]))


def start_again():
    """What a start does once the port is free: the note goes, the supervisor writes its pid file, and the data service answers there."""
    NOTE.unlink()
    (local_paths.RUN_DIR / "v5.json").write_text("{}", encoding="utf-8")


def start_elsewhere():
    start_again()
    server.V5_PORT = str(port + 100)


with patch.object(server, "V5_PORT", str(port)), patch.object(server, "CONFIG", config):
    first, later, freed = seen(start_again)
    for when, s in (("at once", first), ("after 12 s", later)):
        check(f"port {port} is used by another program" in s["banner"] and s["command"] == COMMAND, f"{when}: the banner names the cause and the command ({s['banner']})")
        check(not COMING.search(s["banner"] + s["warm"] + s["side"]) and s["service"] == "blocked" and "port in use" in s["side"], f"{when}: nothing says that data is coming ({s['banner']} | {s['warm']} | {s['side']})")
        check(not re.search(r"backend is starting|data service is starting|waiting for the data", s["cards"]), f"{when}: no card says so either")
    check(freed["service"] == "running" and freed["up"] is True and "cannot start" not in freed["banner"], f"the page goes on by itself when the data service was started after all ({freed})")
    first, later, moved = seen(start_elsewhere)
    check(not asked and moved["service"] == "moved" and "Reload the page" in moved["banner"] and "cannot start" not in moved["banner"], f"started on another port: the page says to reload it, and the other program was asked nothing ({asked[:3]}, {moved['banner']})")

done("test_port_taken")
