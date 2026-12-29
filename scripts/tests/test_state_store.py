"""Real HTTP, only an isolated root. Keep tagged compatibility and fault checks here."""
import http.client
import json
import threading
from unittest.mock import patch

from _common import TMP_LOCAL, check, done
import server
import state_store

server.log = lambda *_: None
srv = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
threading.Thread(target=srv.serve_forever, daemon=True).start()
file = server.STATE_FILE
assert file.is_relative_to(TMP_LOCAL)


def request(data=None, base="", operation="a", action="save", path="/api/state"):
    c = http.client.HTTPConnection("127.0.0.1", srv.server_port, timeout=6)
    headers = {"Content-Type": "application/json", "X-State-Base": base, "X-State-Op": operation, "X-State-Action": action}
    c.request("PUT" if data is not None else "GET", path, json.dumps(data) if data is not None else None, headers)
    response = c.getresponse()
    body = json.loads(response.read())
    c.close()
    return response.status, body, response.getheader("X-State-Base")


code, initial, base = request()
check(code == 200 and base and not initial, "fresh root has a write identity")
draft = {"v": 4, "uidrev": "1.9.2", "groups": {"one": {"Symbol": "A"}}}
check(request({**draft, "_rev": 9}, base)[0] == 409, "reject stale revision against empty store")
code, receipt, first = request(draft, base)
check(code == 200 and receipt["rev"] == 1 and first != base, "bound save returns next token")
check(request(draft, base)[0] == 409 and request()[1]["_op"] == "a", "lost reply identified on readback")
second = {**draft, "_rev": 1, "ui": {"addr": False}}
check(request(second, base, "b")[0] == 409, "reject token mismatch even at same revision")
check(request(second, "", "b")[0] != 200, "unbound page cannot overwrite bound state")
with patch.object(state_store, "WAIT", 0.05), server._state_lock:
    check(request(second, first, "b")[0] == 503, "busy writer times out")
code, receipt, token = request(second, first, "b")
check(code == 200 and receipt["rev"] == 2 and token != first, "lock released")
candidate = {**draft, "_rev": 2, "ui": {"addr": True}, "private": {"v": 1, "notes": {"bad": "no"}}}
check(request(candidate, token, "x", "import")[0] == 400, "layout import cannot smuggle private fields or consent")
candidate.pop("private")
candidate["ui"]["addr"] = False
with patch.object(state_store, "preserve", side_effect=OSError(28, "full")):
    check(request(candidate, token, "x", "import")[0] == 503 and request()[2] == token, "missing preimage aborts import")
file.write_bytes(b"{")
with patch.object(server, "atomic_write", side_effect=OSError(28, "full")):
    check(request()[0] == 503 and file.read_bytes() == b"{", "repair failure keeps damaged file in place")
check(request()[1]["groups"] == draft["groups"], "repair remains possible")
file.unlink()
check(request()[0] == 503 and request(second, token)[0] == 503 and not file.exists(), "missing state blocks defaults")

srv.shutdown()
srv.server_close()
done("test_state_store")
