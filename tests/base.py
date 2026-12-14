"""Shared test setup: an isolated data dir and a fake Forge install folder per test."""

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock


class IsolatedTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="lis_test_"))
        self._old = os.environ.get("LIS_DATA_DIR")
        os.environ["LIS_DATA_DIR"] = str(self.tmp / "data")
        # fake Forge install folder (structure only)
        self.forge_dir = self.tmp / "forge"
        (self.forge_dir / "modules_forge").mkdir(parents=True)
        (self.forge_dir / "launch.py").write_text("# fake\n")
        (self.forge_dir / "config.json").write_text(json.dumps({"x": 1}))
        (self.forge_dir / "params.txt").write_text("user's last prompt\n")
        # Never see the real machine's Forge: a live Forge on 7861 must not be found (or touched) by a test.
        self._patches = [mock.patch("engine.forge.process.forge_processes", return_value=[]),
                         mock.patch("engine.forge.process.DEFAULT_PORTS", [])]
        for p in self._patches:
            p.start()

    def tearDown(self):
        for p in self._patches:
            p.stop()
        if self._old is None:
            os.environ.pop("LIS_DATA_DIR", None)
        else:
            os.environ["LIS_DATA_DIR"] = self._old
        shutil.rmtree(self.tmp, ignore_errors=True)

    def write_app_settings(self, **kw):
        from engine.config import store
        s = store.load_app_settings()
        for k, v in kw.items():
            s[k].update(v)
        store.save_app_settings(s)
