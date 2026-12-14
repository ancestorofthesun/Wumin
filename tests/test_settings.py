"""Settings and presets: persistence, built-in vs user presets, edit/duplicate/delete, overrides, locks, precedence."""

import json

from engine.config import store
from engine.errors import ConfigError
from tests.base import IsolatedTestCase


class SettingsPersistenceTests(IsolatedTestCase):
    def _svc(self):
        from engine.api.service import EngineService
        return EngineService()

    def test_defaults_persist_across_restarts_and_win_over_architecture(self):
        store.set_user_default("steps", 22)
        store.set_user_default("cfg_scale", 5.5, architecture="anima")
        r, _, _ = self._svc().resolve(None, {})           # a fresh service = a restarted app
        self.assertEqual((r.settings["steps"], r.provenance["steps"]), (22, "user_global"))
        self.assertEqual((r.settings["cfg_scale"], r.provenance["cfg_scale"]), (5.5, "user_architecture"))
        self.assertEqual(r.provenance["sampler"], "architecture")

    def test_full_precedence_chain(self):
        store.set_user_default("steps", 22)
        store.save_preset("mine", {"architecture": "anima", "settings": {"steps": 16, "width": 832}})
        r, _, _ = self._svc().resolve("mine", {"steps": 9})
        self.assertEqual((r.settings["steps"], r.provenance["steps"]), (9, "override"))
        self.assertEqual((r.settings["width"], r.provenance["width"]), (832, "preset"))
        r, _, _ = self._svc().resolve("mine", {})
        self.assertEqual((r.settings["steps"], r.provenance["steps"]), (16, "preset"))

    def test_using_or_saving_a_preset_never_changes_global_defaults(self):
        store.set_user_default("steps", 22)
        before = (self.tmp / "data").rglob("user_defaults*.json")
        snapshot = {p.name: p.read_text() for p in before}
        store.save_preset("mine", {"architecture": "anima", "settings": {"steps": 16}})
        self._svc().resolve("mine", {"steps": 3})
        store.duplicate_preset("mine", "mine2")
        store.delete_preset("mine2")
        after = {p.name: p.read_text() for p in (self.tmp / "data").rglob("user_defaults*.json")}
        self.assertEqual(snapshot, after)
        self.assertEqual(store.load_user_defaults()["global"], {"steps": 22})

    def test_builtin_presets_are_read_only_but_duplicable(self):
        with self.assertRaises(ConfigError):
            store.save_preset("anima-default", {"settings": {"steps": 1}}, overwrite=True)
        with self.assertRaises(ConfigError):
            store.delete_preset("anima-default")
        store.duplicate_preset("anima-default", "my-default", "Mine")
        p = store.load_preset("my-default")
        self.assertEqual((p["source"], p["name"]), ("user", "Mine"))
        store.save_preset("my-default", {**p, "settings": {**p.get("settings", {}), "steps": 12}}, overwrite=True)
        self.assertEqual(store.load_preset("my-default")["settings"]["steps"], 12)
        self.assertEqual(store.load_preset("anima-default")["source"], "builtin")
        store.delete_preset("my-default")
        self.assertNotIn("my-default", [x["id"] for x in store.list_presets()])
        self.assertIn("anima-default", [x["id"] for x in store.list_presets()])

    def test_edit_requires_overwrite_and_ids_cannot_be_paths(self):
        store.save_preset("a", {"settings": {}})
        with self.assertRaises(ConfigError):
            store.save_preset("a", {"settings": {"steps": 2}})
        for bad in ("../x", "a/b", "C:\\x", "", "UPPER"):
            with self.assertRaises(ConfigError):
                store.save_preset(bad, {"settings": {}})

    def test_constraints_apply_after_every_layer(self):
        r, _, _ = self._svc().resolve(None, {"width": 1000, "steps": 999})
        self.assertEqual(r.settings["width"] % 64, 0)
        self.assertLessEqual(r.settings["steps"], 100)
        self.assertTrue(r.warnings)

    def test_locks_from_preset_and_from_override(self):
        r, _, _ = self._svc().resolve("pixel-sprite", {})
        self.assertEqual(set(r.settings["intent_locks"]), {"composition", "setting", "lighting"})
        r, _, _ = self._svc().resolve("anima-default", {"intent_locks": ["lighting"]})
        self.assertEqual(r.settings["intent_locks"], ["lighting"])
        self.assertEqual(r.provenance["intent_locks"], "override")

    def test_writes_are_atomic(self):
        store.set_user_default("steps", 22)
        leftovers = [p for p in (self.tmp / "data").rglob("*.tmp")]
        self.assertEqual(leftovers, [])

    def test_corrupt_settings_file_fails_loudly_not_silently(self):
        store.set_user_default("steps", 22)
        store.user_defaults_path().write_text("{not json")
        with self.assertRaises(ConfigError):
            store.load_user_defaults()

    def test_unset_default_falls_back_to_lower_layer(self):
        store.set_user_default("steps", 22)
        store.set_user_default("steps", None)
        r, _, _ = self._svc().resolve(None, {})
        self.assertEqual(r.provenance["steps"], "architecture")
        self.assertEqual(json.loads(store.user_defaults_path().read_text())["global"], {})
