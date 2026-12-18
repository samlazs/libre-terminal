"""Offline deployment, export and cloud-summary regression tests."""
import io
import json
import os
import pathlib
import sqlite3
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from unittest.mock import patch

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "terminal"))
sys.path.insert(0, str(ROOT / "deploy/hyperliquid"))
sys.path.insert(0, str(ROOT / "scripts"))
import worker
import sync_hyperliquid as syncer
from composite.markets import hyperliquid as H
from composite.markets import hyperliquid_collect as HC


class RailwayTests(unittest.TestCase):
    def test_require_volume(self):
        with tempfile.TemporaryDirectory() as d, patch.object(H, "DB", pathlib.Path(d) / "db"):
            with patch.dict(os.environ, {"RAILWAY_VOLUME_MOUNT_PATH": "/wrong"}):
                with self.assertRaises(RuntimeError):
                    worker.validate_volume()
            with patch.dict(os.environ, {"RAILWAY_VOLUME_MOUNT_PATH": d}):
                worker.validate_volume()

    def test_snapshot_auth_and_consistency(self):
        with tempfile.TemporaryDirectory() as d, patch.object(H, "DB", pathlib.Path(d) / "db"):
            with HC._db() as db:
                db.execute("INSERT INTO auto_cohort VALUES (?,?,?,?)", ("BTC", "now", "[]", 0))
            token = "A" * 40
            server = worker.ThreadingHTTPServer(("127.0.0.1", 0), worker.handler(token))
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base = "http://127.0.0.1:" + str(server.server_port)
            try:
                with self.assertRaises(urllib.error.HTTPError) as err:
                    urllib.request.urlopen(base+"/snapshot", timeout=3)
                self.assertEqual(err.exception.code, 401)
                req=urllib.request.Request(base+"/snapshot", headers={"Authorization":"Bearer "+token})
                with urllib.request.urlopen(req,timeout=3) as response:
                    snapshot = response.read()
                copy=pathlib.Path(d)/"copy"
                copy.write_bytes(snapshot)
                with sqlite3.connect(copy) as db:
                    self.assertEqual(db.execute("SELECT coin FROM auto_cohort").fetchone(),("BTC",))
                with urllib.request.urlopen(base+"/healthz",timeout=3) as response:
                    self.assertTrue(json.loads(response.read())["ok"])
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=3)

    def test_backfill_runs_once(self):
        with tempfile.TemporaryDirectory() as d, patch.object(H, "DB", pathlib.Path(d) / "db"), patch.object(HC,"backfill",return_value={"covered_days":3}) as backfill:
            worker.backfill_due("BTC",("a",),90)
            worker.backfill_due("BTC",("a",),90)
            backfill.assert_called_once_with("BTC",90)

    def test_sync_validates_and_replaces_only_cloud_copy(self):
        class FakeOpener:
            def __init__(self, data):
                self.data = data
            def open(self, request, timeout):
                self.request = request
                return io.BytesIO(self.data)
        with tempfile.TemporaryDirectory() as d, patch.object(H, "DB", pathlib.Path(d) / "local.sqlite"):
            with HC._db() as db:
                db.execute("INSERT INTO auto_cohort VALUES (?,?,?,?)", ("BTC", "now", "[]", 0))
            before = H.DB.read_bytes()
            fake = FakeOpener(worker.snapshot_bytes())
            dest = pathlib.Path(d) / "hyperliquid-cloud.sqlite3"
            with patch.object(syncer.urllib.request, "build_opener", return_value=fake):
                self.assertGreater(syncer.sync("https://worker.example", "token", dest), 0)
                self.assertEqual(fake.request.get_header("Authorization"), "Bearer token")
            self.assertEqual(before, H.DB.read_bytes())
            saved = dest.read_bytes()
            with patch.object(syncer.urllib.request, "build_opener", return_value=FakeOpener(b"not SQLite")):
                with self.assertRaises((ValueError, sqlite3.Error)):
                    syncer.sync("https://worker.example", "token", dest)
            self.assertEqual(saved, dest.read_bytes())

    def test_sync_refuses_insecure_url(self):
        with self.assertRaises(ValueError):
            syncer.sync("http://worker.example", "token", pathlib.Path("never-written"))
        self.assertIsNone(syncer.NoRedirect().redirect_request(None, None, 302, "", {}, "https://other.example"))

    def test_cloud_summary_read_only(self):
        wallet="0x"+"a"*40
        with tempfile.TemporaryDirectory() as d, patch.object(H, "DB", pathlib.Path(d) / "db"):
            HC.publish({"BTC":(wallet,)},{"BTC":{wallet:100}})
            H.record(H.cohort_key((wallet,), "BTC"), "2026-12-17T12:00:00+00:00", {"net_usd":-20})
            H.record(H.cohort_key((wallet,), "BTC"), "2026-12-18T12:00:00+00:00", {"net_usd":-50})
            with patch.object(H,"CLOUD_READ",True):
                report=H.hyperliquid_whales("BTC")
                self.assertEqual(report["results"][0]["observed_short_days"],2)
                self.assertEqual(report["results"][0]["net_usd"],-50)
                self.assertEqual(report["as_of"],"2026-12-18T12:00:00+00:00")
                with self.assertRaises(ValueError):
                    H.record("a","2026-12-18T13:00:00+00:00",{})
                self.assertEqual(len(HC.history("BTC")["results"]),2)


if __name__=="__main__":
    unittest.main()
