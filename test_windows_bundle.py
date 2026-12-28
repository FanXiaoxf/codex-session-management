"""Check the distribution boundary without a network connection or a GUI."""
from hashlib import sha256
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import pack_windows as pack


class WindowsBundleTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="Pulse 分享 ")))
        build = self.home / "build"
        build.mkdir()
        self.python = build / pack.PYTHON
        with ZipFile(self.python, "w") as runtime:
            runtime.writestr("python.exe", b"runtime")
            runtime.writestr("LICENSE.txt", b"license")

    def test_rejects_unverified_runtime(self):
        with patch.object(pack, "ROOT", self.home), self.assertRaises(ValueError):
            pack.runtime_archive()

    def test_payload_contains_only_runtime_and_selected_backend(self):
        bundle = self.home / "payload.zip"
        pack.payload(self.python, bundle)
        with ZipFile(bundle) as archive:
            files = {"python.exe", "LICENSE.txt", *pack.BACKEND}
            self.assertEqual(set(archive.namelist()), files | {"SHA256SUMS"})
            self.assertTrue({"pulse_bridge.py", "approval_probe.py"} <= files)
            self.assertFalse({"pulse_desktop.py", "pulse_ui.py", "manage_hooks.py"} & files)
            lines = archive.read("SHA256SUMS").decode("ascii").splitlines()
            self.assertCountEqual(lines, [sha256(archive.read(name)).hexdigest().upper() + "  " + name
                                          for name in files])

    def test_share_contains_exactly_exe_instructions_and_license(self):
        exe = self.home / "Pulse.exe"
        exe.write_bytes(b"application")
        (self.home / "projects.json").write_bytes(b"private")
        share = self.home / pack.ARCHIVE
        pack.share_zip(exe, self.python, share)
        with ZipFile(share) as archive:
            self.assertCountEqual(archive.namelist(), [
                "Pulse/Pulse.exe", "Pulse/使用说明.txt", "Pulse/Python-License.txt"])
            self.assertEqual(archive.read("Pulse/Pulse.exe"), exe.read_bytes())
            self.assertIn("Pulse.exe", archive.read("Pulse/使用说明.txt").decode("utf-8-sig"))
            self.assertEqual(archive.read("Pulse/Python-License.txt"), b"license")
