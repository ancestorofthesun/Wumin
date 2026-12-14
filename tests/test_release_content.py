"""The shipped built-in content is the curated release set and nothing else (final milestone).

Exactly 11 curated style presets (6 Anima, 5 Illustrious XL), plain base-model presets, and only the LoRA profiles
those presets and the adjustment controls need. Test-only or personal LoRA profiles must never appear here."""
import json
import unittest
from pathlib import Path

from engine.paths import builtin_profiles_dir

B = builtin_profiles_dir()

CURATED = {
    "anima": {"Anime Through the Lens", "Flat Color", "Madruga3D", "MeMaAni",
              "Painterly", "Wumin's Enhanced"},
    "illustrious": {"Marvel Rivals", "Xu Er Thick Paint", "Disney Golden Age", "Breath of the Wild", "Pixel Art"},
}


def _presets():
    return {f.stem: json.loads(f.read_text(encoding="utf-8")) for f in (B / "presets").glob("*.json")}


class ReleaseContentTests(unittest.TestCase):
    def test_exactly_eleven_curated_style_presets(self):
        fams = {}
        for p in _presets().values():
            st = p.get("style")
            if st:
                fams.setdefault(p["architecture"], set()).add(st["family_name"])
        self.assertEqual(fams, CURATED)
        self.assertEqual(sum(len(v) for v in fams.values()), 11)

    def test_plain_presets_are_unmodified_base_models(self):
        for pid, p in _presets().items():
            if not p.get("style"):
                self.assertTrue(pid.endswith("-default"), pid)
                self.assertFalse((p.get("settings") or {}).get("loras"), pid)

    def test_wumin_enhanced_uses_the_original_boost_lora(self):
        p = _presets()["style-anima-wumin-enhanced"]
        r = p["style"]["requires"]
        self.assertEqual([(x["lora"], x["civitai_version_id"], x["weight"]) for x in r],
                         [("anima-highres-aesthetic-boost", 2855073, 0.6)])
        self.assertNotIn("positive_extra", p["settings"])   # the boost has no trigger words

    def test_only_required_lora_profiles_ship(self):
        needed = set()
        for p in _presets().values():
            for r in (p.get("style") or {}).get("requires") or []:
                needed.add(r["lora"])
        adj = json.loads((B / "adjustments.json").read_text(encoding="utf-8"))["adjustments"]
        needed |= {a["lora"] for a in adj if a.get("lora")}
        shipped = {json.loads(f.read_text(encoding="utf-8"))["id"] for f in (B / "loras").glob("*.json")}
        self.assertEqual(shipped, needed)

    def test_every_shipped_preset_has_its_example_picture(self):
        for pid, p in _presets().items():
            name = (p.get("style") or {}).get("example") or p.get("example")
            if p.get("style") or pid in ("anima-default", "illustrious-default"):
                self.assertTrue(name and (B / "preset_images" / name).is_file(), pid)

    def test_no_development_data_in_builtin_profiles(self):
        for f in B.rglob("*.json"):
            t = f.read_text(encoding="utf-8")
            for bad in ("installed_at", "C:\\\\Users", "C:\\\\Projects", "/home/", "Aden"):
                self.assertNotIn(bad, t, f"{f.name}: {bad}")
        traits = json.loads((B / "lora_traits.json").read_text(encoding="utf-8"))
        shipped = {json.loads(f.read_text(encoding="utf-8"))["id"] for f in (B / "loras").glob("*.json")}
        self.assertLessEqual(set(traits) - {"_about"}, shipped)


if __name__ == "__main__":
    unittest.main()
