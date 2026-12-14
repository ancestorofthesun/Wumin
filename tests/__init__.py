"""Test-run safety net, applied before any test module is imported.

Every test, isolated or not, and every engine the tests start as a subprocess, gets a throwaway data folder, so
no test can read the real run file (data/run/forge.json) and mistake a real Forge for one it owns. On top of that,
the real machine's Forge processes are invisible and nothing may stop a Forge or kill a process tree outside the
fakes the tests start themselves. (Stage 4.5: a test once stopped the developer's live Forge this way.)
"""

import atexit
import os
import shutil
import tempfile

_ROOT = tempfile.mkdtemp(prefix="lis_tests_")
os.environ["LIS_DATA_DIR"] = os.path.join(_ROOT, "data")
os.environ["LIS_TESTING"] = "1"
# Every test (and every engine a test starts) uses a throwaway key file, never the real Windows Credential Manager:
# a saved Civitai key once reached a test's request headers and its failure message.
os.environ["WUMIN_CREDENTIALS_FILE"] = os.path.join(_ROOT, "credentials.json")
atexit.register(shutil.rmtree, _ROOT, True)
# Invented LoRA profiles and two test presets live with the tests, never in engine/profiles/builtin
# (the shipped set is curated). Tests see both.
os.environ["LIS_EXTRA_PROFILES_DIR"] = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "dev_profiles")

# The ports a real Forge listens on. Fakes always use random free ports.
REAL_FORGE_PORTS = {7860, 7861, 7862, 7863, 7864}


def _install_guards() -> None:
    from urllib.parse import urlparse

    import engine.forge.client as fc
    import engine.forge.process as fp
    import engine.util.proc as up

    real_stop = fc.ForgeClient.server_stop

    def guarded_stop(self, *a, **kw):
        if urlparse(self.base if hasattr(self, "base") else self.url).port in REAL_FORGE_PORTS:
            raise AssertionError(f"a test tried to stop a real Forge at {getattr(self, 'base', '')}")
        return real_stop(self, *a, **kw)

    fc.ForgeClient.server_stop = guarded_stop

    real_kill = up.kill_tree
    spawned = set()       # pids the tests started themselves (subprocess.Popen below)

    def guarded_kill(pid, *a, **kw):
        if int(pid) not in spawned:
            raise AssertionError(f"a test tried to kill process tree {pid}, which no test started")
        return real_kill(pid, *a, **kw)

    up.kill_tree = guarded_kill
    if hasattr(fp, "kill_tree"):
        fp.kill_tree = guarded_kill

    import subprocess
    real_popen_init = subprocess.Popen.__init__

    def tracking_init(self, *a, **kw):
        real_popen_init(self, *a, **kw)
        spawned.add(self.pid)

    subprocess.Popen.__init__ = tracking_init

    # The real machine's Forge processes are never listed to a test (isolated tests patch this too).
    fp.forge_processes = lambda *a, **kw: []

    # No test reaches the internet (final milestone: UI tests once sent real requests to civitai.com). Every fake
    # listens on 127.0.0.1; anything else fails the way an offline PC does. LIS_TESTS_ALLOW_NET=1 lifts this for
    # the hand-run live checks.
    if os.environ.get("LIS_TESTS_ALLOW_NET") != "1":
        import http.client

        real_connect = http.client.HTTPConnection.connect

        def offline_connect(self):
            host = (getattr(self, "_tunnel_host", None) or self.host or "").strip("[]").lower()
            if host not in ("127.0.0.1", "localhost", "::1"):
                raise ConnectionRefusedError(f"tests are offline: no connection to {host}")
            return real_connect(self)

        http.client.HTTPConnection.connect = offline_connect


_install_guards()
