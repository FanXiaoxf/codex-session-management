"""Project filtering contracts with temporary configuration and synthetic SQLite data."""

from contextlib import closing
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from pulse import Monitor, main
from pulse_attention import read_questions
from pulse_projects import load_filters, load_selection, project_key, save_selection, selection_path, within_days


ALPHA = r"D:\work\alpha\atlas"
BETA = r"E:\work\beta\atlas"
WEB = r"D:\work\alpha\web"
GONE = r"D:\work\removed"


def tid(index):
    return f"11111111-2222-3333-4444-{index:012d}"


def keys(*paths):
    return frozenset(project_key(path) for path in paths)


class TemporaryHome(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name).resolve()
        self.config = self.home / "selection.json"


class ProjectSelection(TemporaryHome):
    def test_windows_profile_uses_puppy_and_recognizes_existing_pulse(self):
        with patch.dict("os.environ", LOCALAPPDATA=str(self.home)), patch("pulse_projects.sys") as platform:
            platform.platform = "win32"
            current = self.home / "Puppy" / "projects.json"
            self.assertEqual(selection_path(), current)
            legacy = self.home / "Pulse" / "projects.json"
            save_selection(legacy, keys(ALPHA))
            self.assertEqual(load_selection(selection_path()), keys(ALPHA))
            save_selection(current, keys(BETA))
            self.assertEqual(load_selection(selection_path()), keys(BETA))
            self.assertEqual(load_selection(legacy), keys(ALPHA))

    def test_windows_path_aliases_and_independent_same_named_roots(self):
        key = project_key(ALPHA)
        self.assertRegex(key, r"^[0-9a-fA-F]{64}$")
        for alias in ("d:/WORK/alpha/AtLas/", ALPHA + "\\", r"\\?\D:\WORK\alpha\atlas"):
            with self.subTest(path=alias):
                self.assertEqual(project_key(alias), key)
        self.assertNotEqual(key, project_key(BETA))
        self.assertNotEqual(key, project_key(ALPHA + r"\subfolder"))
        self.assertEqual(project_key(r"\\files\share\atlas"), project_key(r"\\?\UNC\FILES\Share\Atlas"))

    def test_selection_round_trip_and_reset(self):
        self.assertIsNone(load_selection(self.config))
        self.assertFalse(self.config.exists())
        selected = keys(ALPHA, BETA)
        save_selection(self.config, selected)
        loaded = load_selection(self.config)
        self.assertIsInstance(loaded, frozenset)
        self.assertEqual(loaded, selected)
        self.assertNotIn("atlas", self.config.read_text(encoding="utf-8").lower())
        save_selection(self.config, keys(WEB))
        self.assertEqual(load_selection(self.config), keys(WEB))
        save_selection(self.config, None)
        self.assertIsNone(load_selection(self.config))

    def test_days_default_to_unlimited_and_round_trip_with_projects(self):
        self.assertEqual(load_filters(self.config), (None, 0))
        selected = keys(ALPHA)
        legacy = json.dumps({"version": 1, "projects": list(selected)})
        self.config.write_text(legacy, encoding="utf-8")
        self.assertEqual(load_filters(self.config), (selected, 0))
        for scope, days in ((None, 1), (selected, 9999), (None, 0)):
            save_selection(self.config, scope, days)
            self.assertEqual(load_filters(self.config), (scope, days))
            self.assertEqual(load_selection(self.config), scope)

    def test_invalid_days_never_widen_scope_or_replace_saved_filters(self):
        for invalid in (-1, 10000, False, True, 1.0, "7", None, [], {}):
            with self.subTest(invalid=invalid):
                save_selection(self.config, keys(ALPHA), 3)
                before = self.config.read_bytes()
                with self.assertRaises(ValueError):
                    save_selection(self.config, None, invalid)
                self.assertEqual(self.config.read_bytes(), before)
                bad = json.dumps({"version": 1, "projects": None, "max_days": invalid})
                self.config.write_text(bad, encoding="utf-8")
                with self.assertRaises(ValueError):
                    load_filters(self.config)

    def test_rolling_cutoff_includes_boundary_and_unknown_times(self):
        now = 1710000000.125
        cutoff = now - 3 * 86400
        for scale in (1, 1000):
            self.assertTrue(within_days(cutoff * scale, 3, now))
            self.assertFalse(within_days((cutoff - .001) * scale, 3, now))
            self.assertTrue(within_days((cutoff + .001) * scale, 3, now))
            self.assertTrue(within_days((now + 10) * scale, 3, now))
        self.assertTrue(within_days(1, 0, now))
        for value in (None, 0, -1, "unknown", float("nan"), float("inf")):
            self.assertTrue(within_days(value, 1, now))

    def test_invalid_save_preserves_existing_selection(self):
        save_selection(self.config, keys(ALPHA))
        before = self.config.read_bytes()
        for invalid in (frozenset(), frozenset({"a" * 63}), frozenset({"g" * 64}),
                        keys(ALPHA) | {"bad"}, frozenset({project_key(WEB) + "\n"})):
            with self.subTest(invalid=invalid):
                with self.assertRaises(ValueError):
                    save_selection(self.config, invalid)
                self.assertEqual(self.config.read_bytes(), before)

    def test_corrupt_config_cannot_silently_expand_scope(self):
        for raw in (b'{"projects": ["incomplete"', b'{"version":1,"projects":[]}',
                    b'{"version":1,"projects":["invalid"]}', b'{"version":1,"projects":"all"}',
                    b'{"version":1}', b'{"version":2,"projects":null}'):
            with self.subTest(raw=raw):
                self.config.write_bytes(raw)
                with self.assertRaises(ValueError):
                    load_selection(self.config)
                self.assertEqual(self.config.read_bytes(), raw)

    def test_atomic_replace_failure_preserves_last_good_file(self):
        save_selection(self.config, keys(ALPHA))
        before = self.config.read_bytes()
        with patch("os.replace", side_effect=PermissionError("synthetic failure")):
            with self.assertRaises(OSError):
                save_selection(self.config, keys(BETA))
        self.assertEqual(self.config.read_bytes(), before)
        self.assertEqual(list(self.home.iterdir()), [self.config])


class FakeObserver:
    state = "synthetic"

    def __init__(self):
        self.targets = None

    def update_targets(self, targets):
        self.targets = set(targets)


class ProjectSnapshots(TemporaryHome):
    def setUp(self):
        super().setUp()
        (self.home / "sqlite").mkdir()
        # Same path with two spellings, a different project also named atlas,
        # another eligible project, one archived session and one remote session.
        roots = (ALPHA, "d:/work/ALPHA/atlas/", BETA, WEB, GONE, GONE)
        with closing(sqlite3.connect(self.home / "sqlite/codex.db")) as catalog, \
             closing(sqlite3.connect(self.home / "state_5.sqlite")) as state, \
             closing(sqlite3.connect(self.home / "thread_history_1.sqlite")) as history:
            catalog.executescript("""
                CREATE TABLE local_thread_catalog(thread_id, display_title, cwd, source_updated_at,
                    host_id, source_kind, originator);
                CREATE TABLE active_chat_turns(thread_id, observed_at_ms);
            """)
            state.execute("""CREATE TABLE threads(
                id, name, cwd, updated_at, originator, source, rollout_path, archived)""")
            history.executescript("""
                CREATE TABLE thread_turns(thread_id,turn_id,rollout_ordinal,status,started_at,completed_at);
                CREATE TABLE thread_items(thread_id,turn_id,rollout_ordinal,item_type,item_id,item_json);
            """)
            for i, cwd in enumerate(roots, 1):
                catalog.execute("""INSERT INTO local_thread_catalog
                    VALUES(?, 'title', ?, 0, ?, 'vscode', NULL)""",
                    (tid(i), cwd, "remote" if i == 6 else "local"))
                catalog.execute("INSERT INTO active_chat_turns VALUES(?, 1000000)", (tid(i),))
                state.execute("""INSERT INTO threads
                    VALUES(?, 'title', ?, 1000, NULL, 'vscode', NULL, ?)""", (tid(i), cwd, int(i == 5)))
                history.execute("""INSERT INTO thread_turns
                    VALUES(?, ?, 1, 'inProgress', 1000, NULL)""", (tid(i), f"turn-{i}"))
            for db in (catalog, state, history):
                db.commit()
        self.monitor = Monitor(self.home)
        self.monitor.rpc = FakeObserver()
        clock = patch("pulse.time.time", return_value=1005)
        clock.start()
        self.addCleanup(clock.stop)

    def check_scope(self, selected, expected):
        with patch("pulse.read_questions", wraps=read_questions) as questions:
            rows = self.monitor.snapshot(selected=selected)
        self.assertEqual({r["id"] for r in rows}, expected)
        self.assertEqual(len(rows), len(expected))
        self.assertEqual(self.monitor.rpc.targets, expected)
        self.assertEqual({call.args[1] for call in questions.call_args_list}, expected)
        counts = {project_key(ALPHA): 2, project_key(BETA): 1, project_key(WEB): 1}
        self.assertEqual({k: p.count for k, p in self.monitor.projects.items()}, counts)
        self.assertNotEqual(self.monitor.projects[project_key(ALPHA)].label,
                            self.monitor.projects[project_key(BETA)].label)
        for row in rows:
            key = row["project_key"]
            self.assertEqual(row["project"], self.monitor.projects[key].label)
            if selected is not None:
                self.assertIn(key, selected)
        return rows

    def test_full_catalog_while_switching_between_same_named_projects(self):
        self.check_scope(keys(ALPHA), {tid(1), tid(2)})
        self.check_scope(keys(BETA), {tid(3)})
        self.check_scope(keys(BETA, WEB), {tid(3), tid(4)})
        rows = self.check_scope(None, {tid(i) for i in range(1, 5)})
        self.assertEqual({r["id"]: r["project_key"] for r in rows},
                         {tid(1): project_key(ALPHA), tid(2): project_key(ALPHA),
                          tid(3): project_key(BETA), tid(4): project_key(WEB)})

    def test_summary_and_watch_use_latest_update_and_saved_filters(self):
        now = 1710000000
        self.monitor.rpc = None
        save_selection(self.config, keys(ALPHA), 1)
        with closing(sqlite3.connect(self.home / "state_5.sqlite")) as db, db:
            db.execute("UPDATE threads SET updated_at=?", (now * 1000,))
            db.execute("UPDATE threads SET updated_at=? WHERE id IN (?, ?)",
                       ((now-2*86400)*1000, tid(1), tid(2)))
        with closing(sqlite3.connect(self.home / "thread_history_1.sqlite")) as db, db:
            # A recent turn in seconds supersedes an older thread timestamp in milliseconds.
            db.execute("UPDATE thread_turns SET started_at=? WHERE thread_id=?", (now-1, tid(1)))
        with patch("pulse.time.time", return_value=now), patch("pulse.selection_path", return_value=self.config), \
             patch("pulse.Monitor", return_value=self.monitor), patch("pulse_rpc.available", return_value=False):
            for args in (["--summary"], ["--watch", "0"]):
                with self.subTest(args=args), patch("sys.argv", ["pulse.py", *args]), patch("builtins.print") as log:
                    main()
                    first = log.call_args_list[0].args
                    stats = json.loads(first[0]) if args[0]=="--summary" else first[2]
                    self.assertEqual(stats, {"sessions": 1, "projects": 1, "states": {"运行中": 1}})

    def test_missing_saved_project_clears_targets_without_falling_back_to_all(self):
        self.check_scope(keys(BETA), {tid(3)})
        save_selection(self.config, keys(GONE))
        self.check_scope(load_selection(self.config), set())
        self.assertEqual(load_selection(self.config), keys(GONE))
        self.check_scope(keys(GONE, WEB), {tid(4)})


if __name__ == "__main__":
    unittest.main()
