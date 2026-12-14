"""Desktop-integration pieces of the engine: sidecar handshake, single-engine lock, parent watchdog, event replay,
validated app settings, media token, history migrations, status cache. All offline."""

import http.client
import json
import os
import sqlite3
import subprocess
import sys
import time
import unittest
from pathlib import Path

from tests.base import IsolatedTestCase
from tests.fakes import FakeForge, make_png

ROOT = Path(__file__).resolve().parent.parent
TOKEN = "t" * 40


def _engine(*args, env=None):
    return subprocess.Popen([sys.executable, "-m", "engine", "serve", "--ready-json", *args], cwd=ROOT,
                            env={**os.environ, **(env or {})}, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


def _first_event(proc, timeout=30):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        line = proc.stdout.readline()
        if not line:
            break
        line = line.strip()
        if line.startswith("{"):
            return json.loads(line)
    raise AssertionError(f"no JSON line from engine; stderr: {proc.stderr.read()[-2000:]}")


def _get(port, path, token=TOKEN):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    c.request("GET", "/api/v1" + path, headers={"Host": f"127.0.0.1:{port}", "Authorization": f"Bearer {token}"})
    r = c.getresponse()
    body = r.read()
    c.close()
    return r.status, body


class SidecarTests(IsolatedTestCase):
    def _engine(self, *args, env=None):
        p = _engine(*args, env=env)

        def close():
            if p.poll() is None:
                p.kill()
            p.wait()
            p.stdout.close()
            p.stderr.close()
        self.addCleanup(close)
        return p

    def test_handshake_lock_and_parent_watchdog(self):
        parent = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
        eng = self._engine("--parent-pid", str(parent.pid), env={"LIS_API_TOKEN": TOKEN})
        try:
            ready = _first_event(eng)
            self.assertEqual(ready["event"], "ready")
            self.assertTrue(ready["token_from_env"])
            self.assertTrue(ready["media_token"])
            st, body = _get(ready["port"], "/health")
            self.assertEqual(st, 200)
            self.assertEqual(json.loads(body)["instance_id"], ready["instance_id"])
            self.assertEqual(_get(ready["port"], "/health", token="wrong" * 10)[0], 401)
            # a second engine for the same data folder is refused, with a machine-readable reason
            second = self._engine(env={"LIS_API_TOKEN": TOKEN})
            ev = _first_event(second)
            self.assertEqual(ev["code"], "engine_already_running")
            self.assertEqual(second.wait(15), 4)
            # the app disappears -> the engine stops by itself
            parent.kill()
            parent.wait()
            self.assertEqual(eng.wait(20), 0)
            rest = eng.stdout.read()
            self.assertIn('"parent_gone"', rest)
            self.assertIn('"stopped"', rest)
            # and the lock is free again
            third = self._engine(env={"LIS_API_TOKEN": TOKEN})
            self.assertEqual(_first_event(third)["event"], "ready")
            third.kill()
            third.wait()
        finally:
            for p in (parent, eng):
                if p.poll() is None:
                    p.kill()
                    p.wait()

    def test_lock_released_when_engine_is_killed(self):
        eng = self._engine(env={"LIS_API_TOKEN": TOKEN})
        self.assertEqual(_first_event(eng)["event"], "ready")
        eng.kill()                                   # no cleanup runs: the OS must drop the lock
        eng.wait()
        again = self._engine(env={"LIS_API_TOKEN": TOKEN})
        try:
            self.assertEqual(_first_event(again)["event"], "ready")
        finally:
            again.kill()
            again.wait()

    def test_short_token_is_refused(self):
        eng = self._engine(env={"LIS_API_TOKEN": "short"})
        self.assertEqual(_first_event(eng)["code"], "bad_token")
        self.assertEqual(eng.wait(15), 2)


class EngineLockUnitTest(IsolatedTestCase):
    def test_second_holder_refused_and_info_readable(self):
        from engine.api.runtime import EngineAlreadyRunning, EngineLock
        a = EngineLock().acquire({"pid": 123})
        try:
            with self.assertRaises(EngineAlreadyRunning) as cm:
                EngineLock().acquire({"pid": 456})
            self.assertEqual(cm.exception.info["pid"], 123)
        finally:
            a.release()
        EngineLock().acquire({"pid": 789}).release()


class WatchdogUnitTest(unittest.TestCase):
    def test_calls_back_once_parent_gone(self):
        from engine.api.runtime import ParentWatchdog
        state = {"alive": True, "gone": 0}
        dog = ParentWatchdog(1, lambda: state.__setitem__("gone", state["gone"] + 1), interval=0.05,
                             alive=lambda pid: state["alive"])
        dog.start()
        time.sleep(0.2)
        self.assertEqual(state["gone"], 0)
        state["alive"] = False
        dog.join(2)
        self.assertEqual(state["gone"], 1)

    def test_pid_alive(self):
        from engine.api.runtime import pid_alive
        self.assertTrue(pid_alive(os.getpid()))
        p = subprocess.Popen([sys.executable, "-c", "pass"])
        p.wait()
        self.assertFalse(pid_alive(p.pid))


class EventReplayTest(unittest.TestCase):
    def test_seq_and_replay(self):
        from engine.jobs.queue import JobQueue
        q = JobQueue(None, {"generate": lambda s, r, ev, c: ev("progress", {"step": 1}) or {}}, recover_history=False)
        try:
            j1 = q.submit("generate", {})
            q.wait(j1.id, 5)
            mid = q.last_seq
            j2 = q.submit("generate", {})
            q.wait(j2.id, 5)
            r = q.events_after(mid)
            self.assertTrue(r["complete"])
            self.assertTrue(r["events"])
            self.assertTrue(all(e["seq"] > mid and e["job_id"] == j2.id for e in r["events"]))
            seqs = [e["seq"] for e in q.events_after(0)["events"]]
            self.assertEqual(seqs, sorted(seqs))
            self.assertEqual(len(seqs), len(set(seqs)))
        finally:
            q.shutdown(wait_s=2)

    def test_incomplete_when_buffer_overflowed(self):
        import engine.jobs.queue as qm
        from engine.jobs.queue import JobQueue
        old = qm.EVENT_BUFFER
        qm.EVENT_BUFFER = 5
        try:
            q = JobQueue(None, {"generate": lambda s, r, ev, c: [ev("progress", {"i": i}) for i in range(20)] and {}},
                         recover_history=False)
            j = q.submit("generate", {})
            q.wait(j.id, 5)
            self.assertFalse(q.events_after(0)["complete"])
            self.assertTrue(q.events_after(q.last_seq - 2)["complete"])
            q.shutdown(wait_s=2)
        finally:
            qm.EVENT_BUFFER = old


class HistoryMigrationTests(IsolatedTestCase):
    def test_fresh_db_is_at_latest_schema(self):
        from engine.storage.history import MIGRATIONS, History
        self.assertEqual(History().schema_version(), MIGRATIONS[-1][0])

    def test_pre_migration_db_is_adopted_with_backup_and_rows_kept(self):
        from engine.paths import history_db
        from engine.storage.history import _DDL, History
        db = history_db()
        db.parent.mkdir(parents=True, exist_ok=True)
        c = sqlite3.connect(db)
        c.executescript(_DDL)
        c.execute("INSERT INTO generations(id, created_at, updated_at, status) VALUES ('20261206_000000_abcdef','x','x','done')")
        c.commit()
        c.close()
        h = History()
        self.assertEqual(h.migrated_from, 0)
        self.assertEqual(h.schema_version(), 2)
        self.assertEqual(h.get("20261206_000000_abcdef")["status"], "done")
        self.assertTrue(db.with_name(db.name + ".bak-v0").exists())

    def test_newer_db_is_refused_not_downgraded(self):
        from engine.errors import ConfigError
        from engine.paths import history_db
        from engine.storage.history import History
        History()
        c = sqlite3.connect(history_db())
        c.execute("PRAGMA user_version = 99")
        c.commit()
        c.close()
        with self.assertRaises(ConfigError):
            History()

    def test_extra_migration_runs_in_order(self):
        import engine.storage.history as hm
        h = hm.History()
        latest = hm.MIGRATIONS[-1][0]
        self.assertEqual(h.schema_version(), latest)
        added = []
        nxt = latest + 1
        hm.MIGRATIONS.append((nxt, lambda c: (added.append(nxt), c.execute("ALTER TABLE generations ADD COLUMN favorite INTEGER"))))
        try:
            h2 = hm.History()
            self.assertEqual((h2.migrated_from, h2.schema_version(), added), (latest, nxt, [nxt]))
            self.assertEqual(hm.History().migrated_from, nxt)   # idempotent
            self.assertEqual(added, [nxt])
        finally:
            hm.MIGRATIONS.pop()

    def test_own_image_check(self):
        from engine.storage.history import History
        h = History()
        jid = h.create("x", None)
        p = h.save_image(jid, make_png(8, 8))
        self.assertTrue(h.is_own_image(p))
        outside = self.tmp / "elsewhere.png"
        outside.write_bytes(make_png(8, 8))
        self.assertFalse(h.is_own_image(outside))
        self.assertFalse(h.is_own_image(p.with_suffix(".json")))


class SettingsAndMediaApiTests(IsolatedTestCase):
    def setUp(self):
        super().setUp()
        self.forge = FakeForge()
        self.write_app_settings(forge={"path": str(self.forge_dir), "preferred_port": self.forge.port})
        from engine.api.server import EngineAPI
        from engine.api.service import EngineService
        self.api = EngineAPI(EngineService()).start()

    def tearDown(self):
        self.api.stop()
        self.forge.close()
        super().tearDown()

    def call(self, method, path, body=None, token=True):
        c = http.client.HTTPConnection("127.0.0.1", self.api.port, timeout=15)
        h = {"Host": f"127.0.0.1:{self.api.port}"}
        if token:
            h["Authorization"] = f"Bearer {self.api.token}"
        data = json.dumps(body).encode() if body is not None else None
        if data:
            h["Content-Type"] = "application/json"
        c.request(method, "/api/v1" + path, body=data, headers=h)
        r = c.getresponse()
        raw = r.read()
        c.close()
        return r.status, (json.loads(raw) if r.getheader("Content-Type") == "application/json" else raw), r

    def test_settings_roundtrip_validation_and_persistence(self):
        st, s, _ = self.call("GET", "/settings/app")
        self.assertEqual(st, 200)
        self.assertIsNone(s["ui"]["mode"])
        st, s, _ = self.call("PUT", "/settings/app", {"ui": {"mode": "simple", "recommendations_enabled": False}})
        self.assertEqual((st, s["ui"]["mode"], s["ui"]["recommendations_enabled"]), (200, "simple", False))
        from engine.config import store
        self.assertEqual(store.load_app_settings()["ui"]["mode"], "simple")       # on disk
        self.assertEqual(store.load_app_settings()["forge"]["path"], str(self.forge_dir))  # untouched sibling
        for bad in ({"ui": {"mode": "expert"}}, {"forge": {"preferred_port": 1}}, {"secret": {"x": 1}},
                    {"outputs": {"dir": "relative/folder"}}, {"forge": {"path": str(self.tmp)}}):
            self.assertEqual(self.call("PUT", "/settings/app", bad)[0], 400, bad)
        self.assertEqual(store.load_app_settings()["ui"]["mode"], "simple")

    def test_lm_model_changes_only_when_asked(self):
        from engine.config import store
        before = store.load_app_settings()["lmstudio"]["model"]
        self.call("PUT", "/settings/app", {"ui": {"theme": "light"}})
        self.assertEqual(store.load_app_settings()["lmstudio"]["model"], before)

    def test_outputs_dir_switch_and_media_token(self):
        new_out = self.tmp / "Pictures" / "Wumin"
        st, s, _ = self.call("PUT", "/settings/app", {"outputs": {"dir": str(new_out)}})
        self.assertEqual((st, s["effective"]["outputs_dir"]), (200, str(new_out)))
        st, r, _ = self.call("POST", "/jobs", {"description": "a cat", "preset": "anima-quicktest", "assist": "off"})
        job = self.api.queue.wait(r["job"]["id"], 20)
        self.assertEqual(job.state, "completed", job.error)
        path = Path(job.result["image"]["path"])
        self.assertIn(new_out.resolve(), path.resolve().parents)
        url = f"/history/{job.history_id}/image"
        st, png, resp = self.call("GET", url + f"?mt={self.api.media_token}", token=False)
        self.assertEqual(st, 200)
        self.assertTrue(png.startswith(b"\x89PNG"))
        self.assertIn("immutable", resp.getheader("Cache-Control"))
        self.assertEqual(self.call("GET", url + "?mt=wrong", token=False)[0], 401)
        # the media token opens images only
        self.assertEqual(self.call("GET", f"/history/{job.history_id}?mt={self.api.media_token}", token=False)[0], 401)
        self.assertEqual(self.call("GET", f"/status?mt={self.api.media_token}", token=False)[0], 401)

    def test_unwritable_outputs_dir_refused(self):
        blocker = self.tmp / "file_not_folder"
        blocker.write_text("x")
        st, r, _ = self.call("PUT", "/settings/app", {"outputs": {"dir": str(blocker / "sub")}})
        self.assertEqual(st, 400)

    def test_events_endpoint_and_status_cache(self):
        st, ev, _ = self.call("GET", "/events?after=0")
        self.assertEqual(st, 200)
        self.assertEqual(ev["instance_id"], self.api.queue.instance_id)
        self.assertEqual(self.call("GET", "/events?after=abc")[0], 400)
        a = self.call("GET", "/status")[1]
        b = self.call("GET", "/status")[1]
        c = self.call("GET", "/status?fresh=1")[1]
        self.assertEqual((a["cached"], b["cached"], c["cached"]), (False, True, False))
        self.assertIn("took_ms", a)


class ShutdownRaceTest(IsolatedTestCase):
    def test_shutdown_request_finishes_cleanup_before_returning(self):
        """POST /shutdown runs stop() on a helper thread while serve_until_stopped also stops: the second caller must
        wait for the first, so the runtime file and the queue are cleaned up before the process can exit."""
        import threading
        from engine.api.server import EngineAPI, runtime_file
        from engine.api.service import EngineService
        api = EngineAPI(EngineService()).start()
        self.assertTrue(runtime_file().exists())
        t = threading.Thread(target=api.serve_until_stopped)
        t.start()
        c = http.client.HTTPConnection("127.0.0.1", api.port, timeout=5)
        c.request("POST", "/api/v1/shutdown", headers={"Host": f"127.0.0.1:{api.port}", "Authorization": f"Bearer {api.token}"})
        self.assertEqual(c.getresponse().status, 200)
        c.close()
        t.join(20)
        self.assertFalse(t.is_alive())
        self.assertFalse(runtime_file().exists())
        self.assertTrue(api._stop_done.is_set())

    def test_sidecar_mode_writes_no_token_file(self):
        from engine.api.server import runtime_file
        eng = _engine(env={"LIS_API_TOKEN": TOKEN})
        try:
            self.assertEqual(_first_event(eng)["event"], "ready")
            self.assertFalse(runtime_file().exists())
        finally:
            eng.kill()
            eng.wait()
            eng.stdout.close()
            eng.stderr.close()


PARENT_SCRIPT = r"""
import os, subprocess, sys
p = subprocess.Popen([sys.executable, "-m", "engine", "serve", "--ready-json", "--parent-pid", str(os.getpid())],
                     stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
line = p.stdout.readline()
print(p.pid, flush=True)
os._exit(0)          # the app vanishes: its end of the engine's stdout pipe closes with it
"""


class ParentDeathWithClosedPipeTest(IsolatedTestCase):
    def test_engine_stops_even_though_its_stdout_is_gone(self):
        """Regression (found on Windows): the watchdog wrote 'parent_gone' to a stdout whose reader had died, the
        write raised, and the engine never stopped."""
        from engine.api.runtime import pid_alive
        r = subprocess.run([sys.executable, "-c", PARENT_SCRIPT], cwd=ROOT, capture_output=True, text=True,
                           env={**os.environ, "LIS_API_TOKEN": TOKEN}, timeout=60)
        engine_pid = int(r.stdout.strip().splitlines()[-1])
        end = time.monotonic() + 10
        while time.monotonic() < end and pid_alive(engine_pid):
            time.sleep(0.2)
        alive = pid_alive(engine_pid)
        if alive:
            os.kill(engine_pid, 9)
        self.assertFalse(alive, "engine kept running after its app died")


ORPHAN_HOLDER = r"""
# -m engine serve  (marker: this stand-in is recognised as an engine process)
import sys, time
sys.path.insert(0, ".")
from engine.api.runtime import EngineLock
LOCK = EngineLock().acquire({"pid": __import__("os").getpid(), "parent_pid": int(sys.argv[1])})
print("held", flush=True)
time.sleep(120)
"""


class OrphanReplacementTest(IsolatedTestCase):
    def test_orphan_of_a_dead_app_is_replaced(self):
        dead = subprocess.Popen([sys.executable, "-c", "pass"])
        dead.wait()
        holder = subprocess.Popen([sys.executable, "-c", ORPHAN_HOLDER, str(dead.pid)], cwd=ROOT, stdout=subprocess.PIPE, text=True)
        try:
            self.assertEqual(holder.stdout.readline().strip(), "held")
            from engine.api.runtime import EngineLock, acquire_or_replace_orphan
            lock = EngineLock()
            r = acquire_or_replace_orphan(lock, {"pid": os.getpid()}, wait_s=1.0)
            self.assertEqual(r["orphan_pid"], holder.pid)
            self.assertEqual(holder.wait(10) != 0, True)
            lock.release()
        finally:
            if holder.poll() is None:
                holder.kill()
                holder.wait()
            holder.stdout.close()

    def test_engine_of_a_live_app_is_never_touched(self):
        from engine.api.runtime import EngineAlreadyRunning, EngineLock, acquire_or_replace_orphan
        holder = subprocess.Popen([sys.executable, "-c", ORPHAN_HOLDER, str(os.getpid())], cwd=ROOT, stdout=subprocess.PIPE, text=True)
        try:
            self.assertEqual(holder.stdout.readline().strip(), "held")
            with self.assertRaises(EngineAlreadyRunning):
                acquire_or_replace_orphan(EngineLock(), {"pid": os.getpid()}, wait_s=0.5)
            self.assertIsNone(holder.poll())
        finally:
            holder.kill()
            holder.wait()
            holder.stdout.close()
