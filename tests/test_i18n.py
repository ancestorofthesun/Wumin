"""Engine localization (final milestone): catalogs are complete, placeholders survive, and only readable fields change."""
import json
import re
import subprocess
import sys
import unittest
from pathlib import Path

from engine import i18n

ROOT = Path(__file__).resolve().parent.parent
STRINGS = json.loads((ROOT / "tools" / "i18n" / "engine_strings.json").read_text(encoding="utf-8"))
KEEP = set(json.loads((ROOT / "tools" / "i18n" / "keep_english.json").read_text(encoding="utf-8")))
PH = re.compile(r"\{\w+\}")
LANGS = [l for l in i18n.LANGS if l != "en"]


def _cat(lang):
    return json.loads((i18n.LOCALES_DIR / f"{lang}.json").read_text(encoding="utf-8"))


class CatalogTests(unittest.TestCase):
    def test_every_engine_string_is_translated_or_kept_on_purpose(self):
        for lang in LANGS:
            cat = _cat(lang)
            missing = [s for s in STRINGS if s not in cat and s not in KEEP]
            self.assertEqual(missing, [], lang)

    def test_placeholders_match(self):
        for lang in LANGS:
            bad = [k for k, v in _cat(lang).items() if sorted(PH.findall(k)) != sorted(PH.findall(v))]
            self.assertEqual(bad, [], lang)

    def test_no_stale_or_empty_entries(self):
        known = set(STRINGS)
        for lang in LANGS:
            cat = _cat(lang)
            self.assertEqual([k for k in cat if k not in known], [], lang)
            self.assertEqual([k for k, v in cat.items() if not v.strip()], [], lang)

    def test_extracted_lists_are_current(self):
        r = subprocess.run([sys.executable, str(ROOT / "tools" / "i18n_engine_extract.py"), "--check"],
                           capture_output=True, text=True, cwd=ROOT)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


class TranslateTests(unittest.TestCase):
    def tearDown(self):
        i18n.set_language("en")

    def test_english_is_untouched(self):
        self.assertEqual(i18n.tr("Upscale was cancelled.", "en"), "Upscale was cancelled.")

    def test_exact_and_template(self):
        self.assertEqual(i18n.tr("Upscale was cancelled.", "sv"), "Förstoringen avbröts.")
        self.assertEqual(i18n.tr("Civitai answered with error 503.", "fr"), "Civitai a répondu avec l'erreur 503.")

    def test_values_are_carried_over_verbatim(self):
        out = i18n.tr("You already have this file (C:\\Forge\\models\\Lora\\x.safetensors).", "ja")
        self.assertIn("C:\\Forge\\models\\Lora\\x.safetensors", out)
        self.assertNotIn("You already", out)

    def test_unknown_text_is_left_alone(self):
        s = "masterpiece, 1girl, red lantern"
        self.assertEqual(i18n.tr(s, "zh-CN"), s)

    def test_localize_touches_only_readable_fields(self):
        resp = {"message": "Upscale was cancelled.", "id": "Upscale was cancelled.",
                "prompt": "Upscale was cancelled.", "items": [{"hint": "Upscale was cancelled."}]}
        out = i18n.localize(resp, "ko")
        self.assertNotEqual(out["message"], resp["message"])
        self.assertEqual(out["id"], resp["id"])
        self.assertEqual(out["prompt"], resp["prompt"])
        self.assertEqual(out["items"][0]["hint"], out["message"])
        self.assertEqual(resp["message"], "Upscale was cancelled.")   # input not mutated

    def test_exact_keys_never_use_templates(self):
        out = i18n.localize({"name": "Civitai answered with error 503."}, "es")
        self.assertEqual(out["name"], "Civitai answered with error 503.")

    def test_unknown_language_falls_back_to_english(self):
        i18n.set_language("de")
        self.assertEqual(i18n.language(), "en")


if __name__ == "__main__":
    unittest.main()
