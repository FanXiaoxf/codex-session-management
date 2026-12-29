"""Check the distribution boundary without a network connection or a GUI."""
from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import venv
from zipfile import ZipFile

import pack_windows as pack


class WindowsBundleTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="Puppy 分享 ")))
        build = self.home / "build"
        build.mkdir()
        self.python = build / pack.PYTHON
        with ZipFile(self.python, "w") as runtime:
            runtime.writestr("python.exe", b"runtime")
            runtime.writestr("LICENSE.txt", b"license")

    def test_rejects_unverified_runtime(self):
        with patch.object(pack, "ROOT", self.home), self.assertRaises(ValueError):
            pack.runtime_archive()

    def test_wrong_build_python_stops_before_download(self):
        for minor in (11, 13, 14):
            with self.subTest(minor=minor), patch("pulse_desktop.sys", version_info=(3, minor, 0)), \
                    patch("sys.argv", ["pack_windows.py"]), patch.object(pack, "runtime_archive") as archive:
                with self.assertRaisesRegex(SystemExit, r"3\.12"):
                    pack.main()
                archive.assert_not_called()

    @unittest.skipUnless(os.name == "nt", "Windows launcher")
    def test_launcher_validates_local_venv_without_python_on_path(self):
        shutil.copyfile(pack.ROOT / "Puppy-Python.cmd", self.home / "Puppy-Python.cmd")
        venv.create(self.home / ".venv", with_pip=False)
        (self.home / "probe.py").write_text(
            "from pathlib import Path\nimport sys\n"
            "assert sys.version_info[:2] == (3, 12)\n"
            "assert Path(sys.executable) == Path.cwd() / '.venv/Scripts/python.exe'\n"
            "sys.exit(17)\n", encoding="utf-8")
        result = subprocess.run([os.environ["COMSPEC"], "/d", "/c", "Puppy-Python.cmd -I -B probe.py"],
                                cwd=self.home, env=dict(os.environ, PATH=os.environ["SystemRoot"]),
                                capture_output=True, timeout=10)
        if sys.version_info[:2] == (3, 12):
            self.assertEqual(result.returncode, 17, result.stderr)
        else:
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertIn(b"Puppy requires Python 3.12", result.stderr)

    def test_payload_contains_only_runtime_and_selected_backend(self):
        bundle = self.home / "payload.zip"
        pack.payload(self.python, bundle)
        with ZipFile(bundle) as archive:
            files = {"python.exe", "LICENSE.txt", *pack.BACKEND}
            self.assertEqual(set(archive.namelist()), files | {"SHA256SUMS"})
            self.assertTrue({"pulse_bridge.py", "pulse_rollout.py", "pulse_sources.py", "approval_probe.py"} <= files)
            self.assertFalse({"pulse_desktop.py", "pulse_ui.py", "manage_hooks.py"} & files)
            lines = archive.read("SHA256SUMS").decode("ascii").splitlines()
            self.assertCountEqual(lines, [sha256(archive.read(name)).hexdigest().upper() + "  " + name
                                          for name in files])

    def test_share_contains_exactly_exe_instructions_and_license(self):
        self.assertEqual(pack.ARCHIVE, f"Puppy-{pack.VERSION.rsplit('.', 1)[0]}-Windows-x64.zip")
        exe = self.home / "Puppy.exe"
        exe.write_bytes(b"application")
        (self.home / "projects.json").write_bytes(b"private")
        share = self.home / pack.ARCHIVE
        pack.share_zip(exe, self.python, share)
        with ZipFile(share) as archive:
            self.assertCountEqual(archive.namelist(), [
                "Puppy/Puppy.exe", "Puppy/使用说明.txt", "Puppy/Python-License.txt"])
            self.assertEqual(archive.read("Puppy/Puppy.exe"), exe.read_bytes())
            guide = archive.read("Puppy/使用说明.txt").decode("utf-8-sig")
            self.assertIn("Puppy.exe", guide)
            for feature in ("侧边聊天", "DSH", "WorkBuddy", "轻抚头顶", "小爱心"):
                self.assertIn(feature, guide)
            self.assertNotIn("Pulse.exe", guide)
            self.assertIn("Pulse 目录", guide)
            self.assertIn(r"%LOCALAPPDATA%\Puppy\runtime", guide)
            self.assertEqual(archive.read("Puppy/Python-License.txt"), b"license")
