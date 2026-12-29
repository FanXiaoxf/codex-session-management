"""Exercise the source launcher and staged Python resources without Apple frameworks."""
from contextlib import redirect_stderr
from io import StringIO
import json
import os
from pathlib import Path
import plistlib
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from macos import build, smoke
import pulse


class MacBundleTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="Puppy 测试 "))).resolve()
        binary = self.home / "stand-in"
        binary.write_bytes(b"not executable")
        self.app = build.assemble(self.home / "staging", binary, Path(sys.executable))
        self.content = self.app / "Contents"

    def test_assembly_copies_only_required_backend(self):
        info = plistlib.loads((self.content / "Info.plist").read_bytes())
        self.assertEqual(self.app.name, "Puppy.app")
        for key in ("CFBundleExecutable", "CFBundleName", "CFBundleDisplayName"):
            self.assertEqual(info[key], "Puppy")
        self.assertEqual(info["PuppyPython"], sys.executable)
        self.assertEqual(info["CFBundleIdentifier"], build.IDENTIFIER)
        self.assertEqual(build.IDENTIFIER, "local.pulse.codex.sessions")
        self.assertTrue(info["LSUIElement"])
        self.assertTrue((self.content / "MacOS" / info["CFBundleExecutable"]).is_file())
        files = {p.name for p in (self.content / "Resources/backend").iterdir()}
        self.assertEqual(files, set(build.BACKEND))
        self.assertTrue({"pulse_rollout.py", "pulse_sources.py"} <= files)
        self.assertFalse(files.intersection({"pulse_ui.py", "manage_hooks.py", "pulse_desktop.py"}))

    def test_launch_forwards_all_custom_source_homes(self):
        homes = {key: str(self.home / key) for key in ("CODEX_HOME", "DSH_HOME", "WORKBUDDY_HOME")}
        with patch.dict(os.environ, homes), patch("sys.argv", ["build.py", "--run"]), \
                patch("macos.build.build", return_value=self.app), patch("builtins.print"), \
                patch("macos.build.subprocess.run") as run:
            self.assertEqual(build.main(), 0)
        args = [arg for key, home in homes.items() for arg in ("--env", f"{key}={home}")]
        run.assert_called_once_with(["/usr/bin/open", *args, self.app], check=True)

    def test_wrong_build_python_stops_before_swift(self):
        with patch.object(build, "sys", platform="darwin", version_info=(3, 13, 0)), \
                patch("macos.build.subprocess.run") as run:
            with self.assertRaisesRegex(RuntimeError, r"3\.12"):
                build.build()
            run.assert_not_called()

    def test_keeps_unrelated_bundle_and_rolls_back_on_error(self):
        dest = self.home / "Puppy.app"
        dest.mkdir()
        with self.assertRaises(RuntimeError):
            build.install(self.app, dest)
        self.assertTrue(self.app.is_dir())
        dest.rmdir()
        build.install(self.app, dest)
        replacement = build.assemble(self.home / "new", self.home / "stand-in", Path(sys.executable))
        rename = Path.rename

        def fail(source, target):
            if source == replacement:
                raise OSError("simulated rename failure")
            return rename(source, target)

        with patch.object(Path, "rename", fail), self.assertRaises(OSError):
            build.install(replacement, dest)
        self.assertTrue((dest / "Contents/Info.plist").is_file())

    def test_image_publication_failure_rolls_back_app_and_allows_retry(self):
        dist = self.home / "dist"
        dist.mkdir()
        dest = dist / "Puppy.app"
        image = self.app.parent / "Puppy.dmg"
        output = dist / image.name
        image.write_bytes(b"new")
        output.write_bytes(b"old")
        with patch.object(Path, "replace", side_effect=PermissionError("image in use")):
            with self.assertRaises(PermissionError):
                build.install(self.app, dest, disk_image=image)
            self.assertFalse(dest.exists())
            self.assertTrue(self.app.exists())
            prior = build.assemble(self.home / "prior", self.home / "stand-in", Path(sys.executable))
            build.install(prior, dest)
            marker = dest / "old-build"
            marker.touch()
            with self.assertRaises(PermissionError):
                build.install(self.app, dest, disk_image=image)
            self.assertTrue(marker.exists())
            self.assertEqual(output.read_bytes(), b"old")
            self.assertEqual(set(dist.iterdir()), {dest, output})
        build.install(self.app, dest, disk_image=image)
        self.assertFalse(marker.exists())
        self.assertEqual(output.read_bytes(), b"new")
        self.assertEqual(set(dist.iterdir()), {dest, output})

    def test_previous_app_survives_a_second_error_during_rollback(self):
        dist = self.home / "dist"
        dist.mkdir()
        dest = dist / "Puppy.app"
        prior = build.assemble(self.home / "prior", self.home / "stand-in", Path(sys.executable))
        build.install(prior, dest)
        (dest / "old-build").touch()
        rename = Path.rename

        def fail_on_restore(source, target):
            if target == dest and source != self.app:
                raise PermissionError("restore blocked")
            return rename(source, target)

        with patch.object(Path, "rename", fail_on_restore), patch.object(Path, "replace", side_effect=OSError):
            with self.assertRaisesRegex(PermissionError, "restore blocked"):
                build.install(self.app, dest, disk_image=self.home / "Puppy.dmg")
        backup, = dist.glob(".puppy-backup-*/Puppy.app")
        self.assertTrue((backup / "old-build").exists())

    def test_bundled_bridge_in_isolated_home(self):
        env = smoke._fixture(self.home)
        backend = self.content / "Resources/backend"
        flags = [sys.executable, "-E", "-s", "-S", "-B", "-u", "-X", "utf8"]
        def run(*args, data=b""):
            return subprocess.run([*flags, *args], cwd=backend, env=env, input=data,
                                  capture_output=True, check=True, timeout=12).stdout.splitlines()

        # Exact command and resources used by the Swift client.
        lines = run("pulse_bridge.py", data=b'{"op":"quit"}\n')
        snap = json.loads(lines[0])
        self.assertFalse(snap["error"])
        self.assertEqual([r["group"] for r in snap["rows"]], [1, 2])
        self.assertEqual(snap["rows"][0]["title"], "检查浮窗")
        self.assertEqual(len(snap["alerts"]), 1)
        # Only the preference adapter should see Darwin. Path.as_uri() can
        # import urllib.request lazily, which needs the host's real platform.
        boot = ("import sys; sys.modules['tkinter']=None; "
                "from types import SimpleNamespace; import pulse_bridge, pulse_projects; "
                "pulse_projects.sys = SimpleNamespace(platform='darwin'); pulse_bridge.main()")
        initial = json.loads(run("-c", boot)[0])
        self.assertFalse(initial["error"], initial["error"])
        self.assertEqual([r["group"] for r in initial["rows"]], [1, 2])
        self.assertEqual(len(initial["alerts"]), 1)
        key = initial["rows"][0]["project_key"]
        (Path(env["DSH_HOME"]) / "storages/session_projcache/sessions").mkdir(parents=True)
        ops = [{"op": "select", "keys": [key], "ticket": "filter"},
               {"op": "dismiss", **initial["alerts"][0]},
               {"op": "select", "keys": None, "ticket": "restore"},
               {"op": "sources", "sources": ["DSH"], "ticket": "switch"},
               {"op": "quit"}]
        frames = [json.loads(line) for line in run("-c", boot, data=b"".join(
            json.dumps(op).encode() + b"\n" for op in ops))]
        self.assertFalse(any(f["error"] for f in frames))
        filtered = next(f for f in frames if f.get("ticket") == "filter")
        self.assertEqual(filtered["selected"], [key])
        self.assertEqual(len(filtered["rows"]), 1)
        self.assertTrue(filtered["alerts"])
        self.assertTrue(any(len(f["rows"]) == 1 and not f["alerts"] for f in frames))
        restored = next(f for f in frames if f.get("ticket") == "restore")
        self.assertIsNone(restored["selected"])
        self.assertEqual(len(restored["rows"]), 2)
        self.assertEqual(restored["alerts"], [])
        path = self.home / "Library/Application Support/Puppy/projects.json"
        self.assertIsNone(json.loads(path.read_text(encoding="utf-8"))["projects"])
        switched = next(f for f in frames if f.get("ticket") == "switch")
        self.assertEqual(switched["sources"], ["DSH"])
        self.assertEqual(switched["rows"], [])
        self.assertEqual(json.loads(path.with_name("sources.json").read_text(encoding="utf-8"))["sources"], ["DSH"])

    def test_mac_entry_routes_gui_and_preserves_cli(self):
        with patch.object(pulse, "sys", platform="darwin", executable=sys.executable, stdout=sys.stdout), \
                patch("pulse.subprocess.call", return_value=0) as call:
            with patch("sys.argv", ["pulse.py"]), self.assertRaises(SystemExit) as result:
                pulse.main()
            self.assertEqual(result.exception.code, 0)
            call.assert_called_once_with([sys.executable, "-B", str(build.PACKAGE / "build.py"), "--run"])
            with patch("sys.argv", ["pulse.py", "--tk"]), redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                pulse.main()
            with patch("sys.argv", ["pulse.py", "--summary"]), patch("pulse.Monitor") as monitor, \
                    patch("pulse.selection_path", return_value=self.home / "projects.json"), \
                    patch("pulse.load_scope", return_value=(None, 0, False)), patch("builtins.print"):
                monitor.return_value.snapshot.return_value = []
                pulse.main()
                monitor.return_value.snapshot.assert_called_once_with(None)
            self.assertEqual(call.call_count, 1)


if __name__ == "__main__":
    unittest.main()
