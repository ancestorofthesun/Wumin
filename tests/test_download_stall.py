"""Repeated Pause/Cancel on a stalled download: every call returns at once and the job settles."""
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from engine.downloads.manager import DownloadManager


class Stall(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(10_000_000))
        self.end_headers()
        self.wfile.write(b"\0" * 65536)
        self.wfile.flush()
        time.sleep(30)                      # stall without closing

    def log_message(self, *a):
        pass


class StalledDownload(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), Stall)
        self.srv.daemon_threads = True
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.mgr = DownloadManager(data_dir=self.tmp, dest_dir_for=lambda k: self.tmp / k).start()

    def tearDown(self):
        self.mgr.stop()
        self.srv.shutdown()

    def run_case(self, presses, end):
        url = f"http://127.0.0.1:{self.srv.server_port}/m.safetensors"
        jid = self.mgr.add({"source": "url", "url": url, "kind": "lora", "file_name": "m.safetensors"})["id"]
        t = time.time()
        while self.mgr.get(jid)["bytes_done"] < 65536 and time.time() - t < 10:
            time.sleep(0.05)
        self.assertEqual(self.mgr.get(jid)["state"], "downloading")
        for a in presses:                    # hammer the buttons
            t0 = time.time()
            getattr(self.mgr, a)(jid)
            self.assertLess(time.time() - t0, 0.5, f"{a} blocked")
        t = time.time()
        while self.mgr.get(jid)["state"] not in ("paused", "cancelled", "failed") and time.time() - t < 5:
            time.sleep(0.05)
        self.assertEqual(self.mgr.get(jid)["state"], end)     # settles in seconds, not after the 60 s read timeout
        for a in presses:                    # further presses on the settled job stay harmless
            getattr(self.mgr, a)(jid)
        return jid

    def test_repeated_pause_then_cancel(self):
        self.run_case(["pause"] * 5 + ["cancel"] * 5 + ["pause"] * 3, "cancelled")

    def test_repeated_pause(self):
        self.run_case(["pause"] * 8, "paused")


if __name__ == "__main__":
    unittest.main()
