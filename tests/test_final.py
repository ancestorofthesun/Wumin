"""Final functional milestone: style presets, appearance controls, Safe/Mature, character discovery."""

from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest import mock

from tests.base import IsolatedTestCase


class StubRegistry:
    def __init__(self, loras: dict):
        self.loras = loras

    def all(self, kind):
        return self.loras if kind == "loras" else {}

    def get(self, kind, pid):
        return self.loras[pid]


def lora(file, vid):
    return {"file": file, "civitai": {"versionId": vid}}


# Installed LoRAs as Forge would list them: two style LoRAs from different style presets, the age and skin sliders.
LORAS = {
    "ZeldaBotWXL_Style-12": lora("ZeldaBotWXL_Style-12.safetensors", 1461900),
    "pixel-Illustrius": lora("pixel-Illustrius.safetensors", 1352325),
    "age_slider000200": lora("age_slider000200.safetensors", 2987396),
    "StS_Age_Slider_Illustrious_v1": lora("StS_Age_Slider_Illustrious_v1.safetensors", 1150298),
    "Skin color slider": lora("Skin color slider.safetensors", 1961346),
    "my-character": lora("my-character.safetensors", 999),
}


class Base(IsolatedTestCase):
    def svc(self, content="safe", loras=LORAS):
        files = {p["file"] for p in loras.values()}
        return SimpleNamespace(registry=StubRegistry(loras), _installed_lora_names=lambda: files,
                               settings={"generation": {"content": content}})

    def run_apply(self, *, desc="a person in a park", preset=None, arch_id="anima", loras=(), appearance=None,
                  content="safe", ckpt=None, svc=None):
        from engine import creative
        from engine.config import store
        arch = store.load_architecture(arch_id) if hasattr(store, "load_architecture") else None
        if arch is None:
            import json
            from engine.paths import builtin_profiles_dir
            arch = json.loads((builtin_profiles_dir() / "architectures" / f"{arch_id}.json").read_text(encoding="utf-8"))
        arch.setdefault("id", arch_id)
        resolved = SimpleNamespace(settings={"loras": [{"id": x, "weight": 1.0} for x in loras]},
                                   preset=preset)
        req = SimpleNamespace(description=desc, appearance=appearance or {}, scene=None)
        out = creative.apply(svc=svc or self.svc(content), req=req, resolved=resolved, arch=arch,
                             ckpt=ckpt or {"id": "anima-base-v1.0"})
        return out, resolved.settings


class Styles(Base):
    def test_every_builtin_style_preset_is_complete(self):
        from engine.config import store
        found = {}
        for p in store.list_presets():
            full = store.load_preset(p["id"])
            st = full.get("style")
            if not st:
                continue
            found[p["id"]] = full
            self.assertIn(full["architecture"], ("anima", "illustrious"))
            self.assertTrue(st["summary"] and st["llm"] and st["family"] and st["family_name"], p["id"])
            self.assertTrue(st["requires"] and all(r["civitai_version_id"] and r["weight"] for r in st["requires"]))
            self.assertNotIn("width", full["settings"])          # aspect ratio stays the user's
            self.assertTrue(full["settings"].get("sampler") and full["settings"].get("steps"))
        self.assertEqual(len(found), 13)
        anima = {k for k, v in found.items() if v["architecture"] == "anima"}
        self.assertEqual(len(anima), 8)
        self.assertEqual(len({found[k]["style"]["family"] for k in anima}), 6)  # painterly has 3 variants
        pixel = found["style-ill-pixel-art"]["style"]["requires"]
        self.assertEqual({r["civitai_version_id"] for r in pixel}, {1352325, 1936862})

    def test_bind_uses_installed_files_and_reports_missing(self):
        from engine import styles
        from engine.config import store
        p = store.load_preset("style-ill-botw")
        info = styles.bind(p, StubRegistry(LORAS), {x["file"] for x in LORAS.values()})
        self.assertEqual(info["missing"], [])
        self.assertEqual(info["lora_ids"], ["ZeldaBotWXL_Style-12"])
        self.assertEqual(p["settings"]["loras"][0]["id"], "ZeldaBotWXL_Style-12")
        info = styles.bind(store.load_preset("style-ill-pixel-art"), StubRegistry(LORAS), {x["file"] for x in LORAS.values()})
        self.assertEqual([m["civitai_version_id"] for m in info["missing"]], [1936862])

    def test_missing_style_lora_is_refused_with_names(self):
        from engine.errors import ConfigError
        from engine.config import store
        with self.assertRaises(ConfigError) as cm:
            self.run_apply(preset=store.load_preset("style-ill-pixel-art"), arch_id="illustrious")
        self.assertIn("isn't installed", str(cm.exception).replace("aren't", "isn't"))

    def test_two_style_families_cant_be_mixed_but_other_loras_can(self):
        from engine.errors import ConfigError
        from engine.config import store
        loras = dict(LORAS, **{"pixel-2": lora("pixel2.safetensors", 1936862)})
        botw = store.load_preset("style-ill-botw")
        out, s = self.run_apply(preset=botw, arch_id="illustrious", loras=["ZeldaBotWXL_Style-12", "my-character"],
                                svc=self.svc(loras=loras))
        self.assertEqual(out["style"]["preset"], "style-ill-botw")
        self.assertTrue(any(x.startswith("Style chosen by the user") for x in out["llm_extra"]))
        with self.assertRaises(ConfigError):
            self.run_apply(preset=botw, arch_id="illustrious", loras=["ZeldaBotWXL_Style-12", "pixel-Illustrius"],
                           svc=self.svc(loras=loras))


class Appearance(Base):
    def test_age_on_anima_is_wording_only(self):
        # The Anima age LoRA changed the art style even at gentle weights, so Anima uses wording alone.
        out, s = self.run_apply(appearance={"age": "elderly"}, svc=self.svc(loras={}))
        self.assertEqual(s["loras"], [])
        self.assertIn("elderly", s["positive_extra"])
        self.assertTrue(any("70-85" in x for x in out["llm_extra"]))

    def test_age_on_illustrious_adds_the_slider_and_wording(self):
        out, s = self.run_apply(arch_id="illustrious", appearance={"age": "elderly"}, ckpt={"id": "x"})
        self.assertEqual(s["loras"][-1], {"id": "StS_Age_Slider_Illustrious_v1", "weight": 2.0})
        self.assertTrue(any("70-85" in x for x in out["llm_extra"]))

    def test_young_adult_needs_no_lora(self):
        out, s = self.run_apply(appearance={"age": "young_adult"}, svc=self.svc(loras={}))
        self.assertEqual(s["loras"], [])
        self.assertTrue(out["appearance"]["age"]["applied"])

    def test_users_words_win_over_the_control(self):
        out, s = self.run_apply(desc="an old man feeding pigeons", appearance={"age": "young_adult"})
        self.assertFalse(out["appearance"]["age"]["applied"])
        self.assertTrue(any("already says" in w for w in out["warnings"]))
        out, s = self.run_apply(desc="a young swordswoman on an old bridge", appearance={"age": "elderly"})
        self.assertTrue(out["appearance"]["age"]["applied"])

    def test_skin_tone_on_illustrious_and_absent_on_anima(self):
        from engine.errors import ConfigError
        out, s = self.run_apply(arch_id="illustrious", appearance={"skin_tone": "dark"}, ckpt={"id": "x"})
        self.assertIn({"id": "Skin color slider", "weight": 1.2}, s["loras"])
        self.assertIn("dark skin", s["positive_extra"])
        out, s = self.run_apply(arch_id="illustrious", desc="a pale-skinned vampire", appearance={"skin_tone": "dark"},
                                ckpt={"id": "x"})
        self.assertFalse(out["appearance"]["skin_tone"]["applied"])
        with self.assertRaises(ConfigError):
            self.run_apply(appearance={"skin_tone": "dark"})


class Content(Base):
    def test_safe_adds_model_terms_and_tells_the_assistant(self):
        out, s = self.run_apply()
        self.assertIn("nsfw", s["negative_extra"])
        self.assertNotIn("safe", s.get("positive_extra") or [])          # ordinary model: no rating tag pushed
        self.assertTrue(any(x.startswith("Content preference: SAFE") for x in out["llm_extra"]))

    def test_nsfw_primary_model_gets_the_rating_tag(self):
        out, s = self.run_apply(arch_id="illustrious", ckpt={"id": "WAI-Nsfw-Illustrious-17"})
        self.assertEqual(s["positive_extra"][0], "general")
        self.assertTrue(out["content"]["nsfw_primary_model"])

    def test_mature_adds_nothing_by_itself(self):
        out, s = self.run_apply(content="mature")
        self.assertFalse(s.get("negative_extra"))
        self.assertEqual(out["content"]["effective"], "mature")

    def test_minors_are_always_safe(self):
        for kw in ({"desc": "a teenage girl at a festival"}, {"appearance": {"age": "child"}}):
            out, s = self.run_apply(content="mature", **kw)
            self.assertEqual(out["content"]["effective"], "safe")
            self.assertIn("nsfw", s["negative_extra"])
            self.assertTrue(any("never makes mature images" in w for w in out["warnings"]))

    def test_explicit_words_in_safe_mode_warn(self):
        out, _ = self.run_apply(desc="a nude figure study")
        self.assertTrue(any("Switch to Mature" in w for w in out["warnings"]))


class UserStyle(IsolatedTestCase):
    def test_deleting_a_user_style_removes_its_example_copy(self):
        from engine.config import store
        from engine.paths import presets_dir
        store.save_preset("my-ink", {"name": "Ink", "architecture": "anima", "settings": {"steps": 20},
                                     "style": {"family": "my-ink", "family_name": "Ink", "summary": "ink", "llm": "", "requires": []}})
        (presets_dir() / "images").mkdir(parents=True, exist_ok=True)
        (presets_dir() / "images" / "my-ink.jpg").write_bytes(b"x")
        store.delete_preset("my-ink")
        self.assertFalse((presets_dir() / "images" / "my-ink.jpg").exists())


class LoraNames(unittest.TestCase):
    def test_forge_name_is_the_file_stem_not_the_id(self):
        from engine.api.service import forge_lora_name
        from engine.prompting.validate import check_loras
        prof = {"id": "Pixel-Art Style _v4 _illustrious by Skormino_.safetensors", "architecture": "illustrious",
                "file": "Pixel-Art Style 🔥v4 (illustrious by Skormino).safetensors.safetensors", "weight": {"min": 0, "max": 2}}
        fn = forge_lora_name(prof, prof["id"])
        self.assertEqual(fn, "Pixel-Art Style 🔥v4 (illustrious by Skormino).safetensors")
        sel = [{"id": prof["id"], "weight": 0.6, "profile": prof, "forge_name": fn}]
        self.assertEqual(check_loras(sel, architecture="illustrious", installed_names={fn}, composition=None).errors, [])
        self.assertEqual(forge_lora_name(None, "x"), "x")

    def test_prompt_uses_the_forge_name(self):
        from engine.prompting import compiler
        import inspect
        self.assertIn("forge_name", inspect.getsource(compiler.compile_prompt))

    def test_new_downloads_get_matching_names(self):
        from engine.api.library_routes import forge_name
        from engine.library.index import slug
        for raw in ("Pixel-Art Style 🔥v4 (illustrious by Skormino).safetensors.safetensors", "a & b [c].safetensors",
                    "绪儿 厚涂构图光影质感增强V3.safetensors"):
            n = forge_name(raw, "lora")
            self.assertTrue(n.endswith(".safetensors") and not n.endswith(".safetensors.safetensors"))
            stem = n[: -len(".safetensors")]
            self.assertEqual(slug(stem), stem)
        self.assertEqual(forge_name("m (v2).safetensors.safetensors", "checkpoint"), "m (v2).safetensors")

    def test_forge_started_by_wumin_writes_utf8(self):
        import inspect
        from engine.forge import process
        self.assertIn('"PYTHONIOENCODING": "utf-8"', inspect.getsource(process))


class Discovery(unittest.TestCase):
    def test_candidates(self):
        from engine.discovery import candidates
        names = lambda t: [c["name"] for c in candidates(t)]  # noqa: E731
        self.assertEqual(names("Velka from Iron Saw Saga drinking coffee"), ["Velka"])
        self.assertEqual(names("velka (iron saw saga) sitting"), ["velka"])
        self.assertEqual(names("Toren Vale and Aqua arguing"), ["Toren Vale", "Aqua"])
        self.assertEqual(names("Walking through the rain"), [])
        self.assertEqual(names("a quiet street at night with a lantern"), [])

    def test_search_filters_people_other_families_and_non_characters(self):
        from engine import discovery
        discovery._cache.clear()
        items = {"items": [
            {"id": 1, "name": "Velka (real cosplay)", "poi": True, "tags": ["character"],
             "modelVersions": [{"id": 11, "baseModel": "Illustrious", "files": [{"sizeKB": 100, "primary": True}]}]},
            {"id": 2, "name": "Velka - Iron Saw Saga", "tags": ["character", "anime"],
             "modelVersions": [{"id": 21, "baseModel": "Illustrious", "trainedWords": ["velka"], "files": [{"sizeKB": 200, "primary": True}]}]},
            {"id": 3, "name": "Velka style", "tags": ["style"],
             "modelVersions": [{"id": 31, "baseModel": "Illustrious", "files": [{"sizeKB": 1}]}]},
            {"id": 4, "name": "Velka", "tags": ["character"],
             "modelVersions": [{"id": 41, "baseModel": "Pony", "files": [{"sizeKB": 1}]}]},
        ]}
        with mock.patch.object(discovery, "get_json", return_value=items) as gj:
            r = discovery.search("Velka", "illustrious", installed_by_version={"21": "velka-lora"}, installed_by_model={})
        self.assertEqual([x["version_id"] for x in r], ["21"])
        self.assertEqual(r[0]["installed_id"], "velka-lora")
        self.assertEqual(r[0]["bytes"], 200 * 1024)
        self.assertEqual(gj.call_args.kwargs["params"]["nsfw"], "false")
        self.assertEqual(discovery.search("Velka", "sd15-unknown", installed_by_version={}, installed_by_model={}), [])

    def test_same_series_or_passing_mentions_dont_match(self):
        from engine.discovery import _matches
        self.assertFalse(_matches("Frieren", {"name": "Fern [3 outfits] | Illustrious | Sousou no Frieren"}, {"trainedWords": ["fern, purple hair"]}))
        self.assertTrue(_matches("Frieren", {"name": "Frieren [4 outfits] | Illustrious"}, {"trainedWords": ["frieren, elf"]}))
        self.assertFalse(_matches("Tokyo", {"name": "Rei Ayanami - Neon Genesis Evangelion"}, {"trainedWords": ["ayanami rei, tokyo-3"]}))
        self.assertFalse(_matches("Tokyo", {"name": "Aki from Tokyo Ghoul: Jack"}, {"trainedWords": ["aki"]}))
        self.assertTrue(_matches("Velka", {"name": "Velka || Iron Saw Saga"}, {"trainedWords": []}))


if __name__ == "__main__":
    unittest.main()


class CredentialIsolation(unittest.TestCase):
    def test_tests_never_use_the_real_key_store(self):
        import os
        from engine.util import credentials
        self.assertTrue(os.environ.get("WUMIN_CREDENTIALS_FILE"))
        self.assertEqual(credentials.backend(), "file_owner_only")
        with mock.patch.dict(os.environ, {"WUMIN_CREDENTIALS_FILE": ""}), mock.patch.object(credentials.sys, "platform", "win32"):
            self.assertFalse(credentials._use_windows())          # LIS_TESTING alone also blocks it
        self.assertIsNone(credentials.get("civitai"))
