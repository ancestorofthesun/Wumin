"""Full-cleanup uninstall: Wumin records the Forge folders it installed; the NSIS hook removes only those."""
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from engine.setup import forge_installer as fi

ROOT = Path(__file__).resolve().parent.parent
HOOK = ROOT / "app" / "src-tauri" / "windows" / "uninstall-hooks.nsh"


class ManagedList(unittest.TestCase):
    def test_records_each_folder_once(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"LIS_DATA_DIR": d}):
            fi.remember_managed(Path(d) / "Forge-Neo")
            fi.remember_managed(Path(d) / "Forge-Neo")
            fi.remember_managed(Path(d) / "Other")
            lines = (Path(d) / fi.MANAGED_LIST).read_text(encoding="utf-8").splitlines()
            self.assertEqual(lines, [str(Path(d) / "Forge-Neo"), str(Path(d) / "Other")])

    def test_unrelated_folder_never_recorded(self):
        # A non-empty folder without Wumin's marker is refused by check() and so never gets a marker or a record.
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"LIS_DATA_DIR": d}):
            other = Path(d) / "mine"
            other.mkdir()
            (other / "keep.txt").write_text("x")
            self.assertFalse(fi.ForgeInstaller.__new__(fi.ForgeInstaller).check_target(str(other))["ok"])
            self.assertFalse((Path(d) / fi.MANAGED_LIST).exists())


class Hook(unittest.TestCase):
    src = HOOK.read_text(encoding="utf-8")

    def test_registered(self):
        self.assertIn('"installerHooks": "windows/uninstall-hooks.nsh"',
                      (ROOT / "app" / "src-tauri" / "tauri.conf.json").read_text(encoding="utf-8"))

    def test_only_full_cleanup_and_never_on_update(self):
        for macro in ("NSIS_HOOK_PREUNINSTALL", "NSIS_HOOK_POSTUNINSTALL"):
            body = self.src.split(f"!macro {macro}")[1].split("!macroend")[0]
            self.assertIn("${If} $DeleteAppDataCheckboxState = 1", body)
            self.assertIn("${AndIf} $UpdateMode <> 1", body)

    def test_only_marked_folders_are_deleted(self):
        code = "\n".join(l.split(";")[0] for l in self.src.splitlines())
        forge_fn = code.split("Function un.WuminRemoveForge")[1].split("FunctionEnd")[0]
        lm_fn = code.split("Function un.WuminRemoveLMStudio")[1].split("FunctionEnd")[0]
        self.assertEqual(re.findall(r'RMDir\s+/r\s+("[^"]+")', forge_fn), ['"$R1"'])
        lm = re.findall(r'RMDir\s+/r\s+("[^"]+")', lm_fn)
        self.assertEqual(len(re.findall(r"RMDir\s+/r", code)), 1 + len(lm))     # no recursive delete anywhere else
        self.assertTrue(all("LM Studio" in p or "lmstudio" in p or "lm-studio" in p for p in lm), lm)
        self.assertLess(lm_fn.index("MB_DEFBUTTON2"), lm_fn.index("RMDir /r"))  # asked first, No is the default
        self.assertIn("/SD IDNO", lm_fn)
        self.assertIn("/delete:Wumin/civitai", code)
        fn = code.split("Function un.WuminRemoveForge")[1].split("FunctionEnd")[0]
        self.assertIn('${FileExists} "$R1\\.wumin-install.json"', fn)
        self.assertLess(fn.index("FileExists"), fn.index("RMDir /r"))
        self.assertIn("/SD IDNO", fn)                         # silent uninstall keeps Forge
        self.assertIn("MB_DEFBUTTON2", fn)                    # No is the default button
        self.assertRegex(code, r'RMDir "C:\\Wumin"')          # non-recursive: removed only when empty

    def test_confirmation_explains_what_is_deleted(self):
        for word in ("permanently", "model", "LoRA", "extension", "can't be undone", "keep Forge Neo"):
            self.assertIn(word, self.src)


if __name__ == "__main__":
    unittest.main()
