"""Darwin adapter tests use temporary data and never launch desktop applications."""

from contextlib import closing
from datetime import datetime, timezone
import os
from pathlib import Path
import sqlite3
import subprocess
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from pulse import Monitor, codex_home
from pulse_attention import read_questions, session_file
from pulse_notices import DesktopNotices, log_files
from pulse_projects import inventory, load_selection, project_key, save_selection, selection_path
from pulse_rpc import Observer
from pulse_sources import load_sources, save_sources


THREAD = "11111111-2222-3333-4444-555555555555"
OTHER = "aaaaaaaa-2222-3333-4444-555555555555"
PROJECT = "/Users/demo/项目 #1/Atlas"


class DarwinTests(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(TemporaryDirectory(prefix="Puppy #测试 % "))
        self.home = Path(temp).resolve()
        # Exercise the adapters without changing the platform of stdlib imports.
        for module in ("pulse", "pulse_projects", "pulse_notices", "pulse_rpc"):
            self.enterContext(patch(f"{module}.sys", SimpleNamespace(platform="darwin")))
        self.enterContext(patch.object(Path, "home", return_value=self.home))
        self.enterContext(patch.dict(os.environ, CODEX_HOME="", LOCALAPPDATA=str(self.home / "ignored")))

    def test_preferences_and_custom_home_are_independent(self):
        self.assertEqual(codex_home(), self.home / ".codex")
        os.environ["CODEX_HOME"] = str(self.home / "另一个目录")
        self.assertEqual(codex_home(), self.home / "另一个目录")
        path = selection_path()
        self.assertEqual(path, self.home / "Library/Application Support/Puppy/projects.json")
        picked = {project_key(PROJECT)}
        save_selection(path, picked)
        self.assertEqual(load_selection(path), picked)
        self.assertNotIn("Atlas", path.read_text(encoding="utf-8"))
        self.assertFalse(codex_home().exists())

    def test_renamed_app_reuses_existing_profile_without_creating_a_new_one(self):
        current = selection_path()
        legacy = current.parent.with_name("Pulse") / current.name
        save_selection(legacy, {project_key(PROJECT)})
        save_sources(legacy, ["Codex", "WorkBuddy"])
        self.assertEqual(selection_path(), legacy)
        self.assertEqual(load_selection(selection_path()), {project_key(PROJECT)})
        self.assertEqual(load_sources(selection_path()), ("Codex", "WorkBuddy"))
        self.assertFalse(current.parent.exists())
        current.parent.mkdir()
        self.assertEqual(selection_path(), current)
        self.assertEqual(load_sources(selection_path()), ("Codex",))

    def test_case_sensitive_projects_and_duplicate_names(self):
        self.assertEqual(project_key(PROJECT), project_key(PROJECT + "/src/.././"))
        self.assertNotEqual(project_key(PROJECT), project_key(PROJECT.lower()))
        self.assertNotEqual(project_key(PROJECT + r"\src"), project_key(PROJECT + "/src"))
        roots = [PROJECT, PROJECT + "/", "/Volumes/SSD/Atlas", r"C:\archive\Atlas"]
        projects, keys = inventory([dict(id=i, cwd=root) for i, root in enumerate(roots)], {})
        self.assertEqual(keys[0], keys[1])
        self.assertEqual(len(projects), 3)
        self.assertEqual(projects[keys[0]].count, 2)
        self.assertEqual(projects[keys[0]].hint, "/Users/demo/项目 #1")
        self.assertEqual(projects[keys[2]].hint, "/Volumes/SSD")
        self.assertEqual(len({p.label for p in projects.values()}), 3)

    def test_open_checks_catalog_selection_and_known_thread(self):
        home = codex_home()
        (home / "sqlite").mkdir(parents=True)
        with closing(sqlite3.connect(home / "sqlite/codex.db")) as db:
            db.executescript("""
                CREATE TABLE local_thread_catalog(
                    thread_id,display_title,cwd,host_id,source_kind,originator);
            """)
            db.executemany("INSERT INTO local_thread_catalog VALUES(?,?,?,?,'vscode','Codex Desktop')",
                           [(THREAD, "中文标题", PROJECT, "local"), (OTHER, "remote", PROJECT, "remote")])
            db.commit()
        with closing(sqlite3.connect(home / "state_5.sqlite")) as db:
            db.execute("CREATE TABLE threads(id,name,cwd,updated_at,originator,source,rollout_path,archived)")
            db.executemany("INSERT INTO threads VALUES(?,NULL,?,10,'Codex Desktop','vscode',NULL,0)",
                           [(tid, PROJECT) for tid in (THREAD, OTHER)])
            db.commit()
        monitor = Monitor()
        row, = monitor.snapshot()
        self.assertEqual((row["id"], row["title"], row["project"]), (THREAD, "中文标题", "Atlas"))
        self.assertFalse((home / "thread_history_1.sqlite").exists())
        with patch("pulse.subprocess.run") as launch:
            for invalid in (OTHER, THREAD + "?new=true", "https://example.invalid", None):
                with self.assertRaises(ValueError):
                    monitor.open(invalid)
            launch.assert_not_called()
            self.assertIn("macOS", monitor.open(THREAD))
            launch.assert_called_once_with(
                ["/usr/bin/open", "codex://threads/" + THREAD], check=True, timeout=5,
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            launch.side_effect = subprocess.CalledProcessError(1, "open")
            with self.assertRaises(subprocess.CalledProcessError):
                monitor.open(THREAD)
            self.assertEqual(monitor.snapshot({project_key(PROJECT.lower())}), [])
            with self.assertRaises(ValueError):
                monitor.open(THREAD)
            self.assertEqual(launch.call_count, 2)

    def test_rollout_boundary(self):
        folder = self.home / "sessions"
        folder.mkdir()
        file = folder / "会话.jsonl"
        file.touch()
        self.assertEqual(session_file(self.home, str(file)), file)
        for outside in (folder / ".." / "other.jsonl", folder / "note.txt",
                        Path("relative.jsonl"), self.home / "sessions-old" / "thread.jsonl"):
            self.assertIsNone(session_file(self.home, str(outside)))
        if os.name == "posix":
            outside = self.home / "other.jsonl"
            outside.touch()
            alias = folder / "alias.jsonl"
            alias.symlink_to(outside)
            self.assertIsNone(session_file(self.home, str(alias)))

    def test_missing_json_functions_downgrades_only_question_index(self):
        db = Mock()
        db.execute.side_effect = sqlite3.OperationalError("no such function: json_valid")
        self.assertIsNone(read_questions(db, THREAD, dict(status="inProgress", turn_id="a")))

    def test_desktop_log_matching_and_age(self):
        root = self.home / "Library/Logs/com.openai.codex/2026/01/14"
        root.mkdir(parents=True)
        current = root / "codex-desktop-example.log"
        stamp = datetime.now(timezone.utc)
        current.write_text(f"{stamp.isoformat()} info [electron-message-handler] [desktop-notifications] "
                           f"show notification conversationId={THREAD} kind=approval\n", encoding="ascii")
        old = root / "codex-desktop-old.log"
        old.touch()
        os.utime(old, (stamp.timestamp()-7200,) * 2)
        (root / "other.log").touch()
        self.assertEqual(list(log_files()), [current])
        notices = DesktopNotices()
        self.assertTrue(notices(THREAD, "turn", stamp.timestamp()-1, stamp.timestamp()))
        self.assertFalse(notices(OTHER, "turn", stamp.timestamp()-1, stamp.timestamp()))

    def test_proxy_uses_codex_on_path(self):
        observer = Observer(Monitor(self.home))
        with patch("pulse_rpc.shutil.which", return_value=None) as which, patch("pulse_rpc.subprocess.Popen") as popen:
            observer._run()
            which.assert_called_once_with("codex")
            popen.assert_not_called()
            self.assertEqual(observer.state, "未找到 codex")
            which.return_value = "/opt/homebrew/bin/codex"
            with patch.object(observer, "_poll"):
                observer._run()
            self.assertEqual(popen.call_args.args[0], [which.return_value, "app-server", "proxy"])


if __name__ == "__main__":
    unittest.main()
