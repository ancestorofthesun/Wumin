"""Forge's start environment (final milestone): Forge exits at start when GitPython finds no git, which happened in
the installed app on a PATH without Git."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from engine.forge import process


class ForgeGitEnvTests(unittest.TestCase):
    def test_no_git_anywhere_quiets_gitpython(self):
        with tempfile.TemporaryDirectory() as d, mock.patch("engine.setup.forge_installer.tools_dir", return_value=Path(d)):
            env = process.with_git({"PATH": d})
        self.assertEqual(env["GIT_PYTHON_REFRESH"], "quiet")
        self.assertEqual(env["PATH"], d)

    def test_portable_git_is_put_on_path(self):
        with tempfile.TemporaryDirectory() as d:
            cmd = Path(d) / "mingit" / "cmd"
            cmd.mkdir(parents=True)
            exe = cmd / ("git.exe" if os.name == "nt" else "git")
            exe.write_text("")
            exe.chmod(0o755)
            with mock.patch("engine.setup.forge_installer.tools_dir", return_value=Path(d)):
                env = process.with_git({"PATH": str(Path(d) / "empty")})
        self.assertTrue(env["PATH"].startswith(str(cmd) + os.pathsep))
        self.assertNotIn("GIT_PYTHON_REFRESH", env)

    def test_computer_git_is_left_alone(self):
        with tempfile.TemporaryDirectory() as d:
            exe = Path(d) / ("git.exe" if os.name == "nt" else "git")
            exe.write_text("")
            exe.chmod(0o755)
            env = process.with_git({"PATH": d})
        self.assertEqual(env, {"PATH": d})


if __name__ == "__main__":
    unittest.main()
