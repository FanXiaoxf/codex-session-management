"""Synthetic stdio and state tests. Never launch Codex or open the user's preferences."""

import io
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from contextlib import closing
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import Mock, patch

from pulse_bridge import Bridge, serve
from pulse_projects import Project, load_filters, load_selection, save_selection


A, B = "a" * 64, "b" * 64
TID = "11111111-2222-3333-4444-555555555555"
OTHER = "22222222-2222-3333-4444-555555555555"
SECRET = "never-send-this"


def row(status="待回复", **fields):
    return dict({"id": TID, "project_key": A, "project": "甲", "title": "项目测试",
                 "updated": 1710000000123, "evidence": "有问题", "source": "示例", "status": status,
                 "request_ids": ((SECRET, 0),), "turn": SECRET, "openable": True,
                 "questions": int(status == "待回复")}, **fields)


class FakeMonitor:
    def __init__(self, home):
        self.home = home
        self.projects = {A: Project("甲", 1), B: Project("乙", 1, "test")}
        self.notice = "模拟数据"
        self.rows = [row()]
        self.rpc = None
        self.open = Mock(return_value=SECRET)
        self.fail = False

    def snapshot(self, selected):
        if self.fail:
            raise OSError(SECRET)
        # Deliberately return everything. The bridge must enforce the same boundary.
        return self.rows


class BridgeTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        home = Path(directory.name)
        self.monitor = FakeMonitor(home)
        self.path = home / "preferences.json"
        self.bridge = Bridge(self.monitor, self.path)

    def scan(self):
        self.bridge.refresh()
        result = self.bridge.snapshot()
        self.assertFalse(result["error"])
        return result

    def test_first_start_without_a_codex_database(self):
        from pulse import Monitor
        home = self.monitor.home / "missing"
        bridge = Bridge(Monitor(home), self.path)
        bridge.refresh()
        self.assertEqual(bridge.snapshot()["error"], "无法打开本机会话库")
        self.assertFalse(home.exists())

    def test_protocol_uses_allowlist_stable_tokens_and_seconds(self):
        self.monitor.rows += [row("待审批", id=OTHER, openable=False)]
        snapshot = self.scan()
        self.assertEqual(set(snapshot), {"type", "rows", "projects", "selected", "max_days", "keep_active",
                                         "alerts", "notice", "error", "sources", "source_counts", "warning"})
        self.assertEqual(snapshot["sources"], ["Codex"])
        self.assertEqual(snapshot["type"], "snapshot")
        self.assertIsNone(snapshot["selected"])
        self.assertEqual(snapshot["max_days"], 0)
        self.assertNotIn(SECRET, json.dumps(snapshot))
        self.assertEqual(snapshot["projects"][1], {"key": B, "label": "乙", "hint": "test", "count": 1})
        record, = snapshot["rows"]
        self.assertEqual(set(record), {"id", "project_key", "project", "title", "status", "updated",
                                       "evidence", "source", "provider", "group", "token"})
        self.assertEqual(record["group"], 1)
        self.assertEqual(record["updated"], 1710000000)
        self.assertRegex(record["token"], r"^[0-9a-f]{64}$")
        self.assertEqual(snapshot["alerts"], [dict(id=TID, token=record["token"])])
        self.monitor.rows = [row(updated=1710000010.5, title="edited")]
        self.assertEqual(self.scan()["alerts"], snapshot["alerts"])
        self.monitor.rows = [row(request_ids=(("next", 0),))]
        self.assertNotEqual(self.scan()["alerts"], snapshot["alerts"])

    def test_open_does_not_resolve_question_and_dismiss_stays_dismissed(self):
        item, = self.scan()["alerts"]
        self.assertIsNone(self.bridge.command(dict(op="open", **item)))
        self.monitor.open.assert_called_once_with(TID)
        self.assertEqual(self.bridge.snapshot()["alerts"], [item])
        self.assertIsNone(self.bridge.command(dict(op="dismiss", **item)))
        self.assertFalse(self.scan()["alerts"])
        self.assertTrue(self.bridge.command(dict(op="dismiss", **item))["error"])
        self.monitor.rows = [row(questions=2)]
        self.assertTrue(self.scan()["alerts"])

    def test_failed_open_keeps_completion_for_retry(self):
        self.monitor.rows = [row("运行中")]
        self.assertFalse(self.scan()["alerts"])
        self.monitor.rows = [row("本轮结束")]
        item, = self.scan()["alerts"]
        self.monitor.open.side_effect = OSError(SECRET)
        failure = self.bridge.command(dict(op="open", **item))
        self.assertTrue(failure["error"])
        self.assertNotIn(SECRET, failure["text"])
        self.assertEqual(self.bridge.snapshot()["alerts"], [item])
        self.monitor.open.side_effect = None
        self.assertIsNone(self.bridge.command(dict(op="open", **item)))
        self.assertFalse(self.scan()["alerts"])

    def test_stale_event_cannot_open_or_remove_replacement(self):
        old, = self.scan()["alerts"]
        self.monitor.rows = [row(request_ids=(("new-question", 0),))]
        for op in ("open", "dismiss"):
            self.assertTrue(self.bridge.command(dict(op=op, **old))["error"])
        new, = self.scan()["alerts"]
        self.assertNotEqual(new["token"], old["token"])
        for fields in ({"id": OTHER, "token": new["token"]}, {"id": TID}, {"id": []}):
            self.assertTrue(self.bridge.command(dict(op="open", **fields))["error"])
        self.monitor.open.assert_not_called()

    def test_failed_poll_retains_display_but_no_out_of_scope_commands(self):
        self.monitor.rows = [row(), row("待审批", id=OTHER, project_key=B, project="乙")]
        snapshot = self.scan()
        other, first = snapshot["alerts"]
        self.monitor.fail = True
        self.bridge.command({"op": "refresh"})
        stale = self.bridge.snapshot()
        self.assertTrue(stale["error"])
        self.assertNotIn(SECRET, stale["error"])
        self.assertEqual(stale["rows"], snapshot["rows"])
        self.assertTrue(self.bridge.command(dict(op="open", **first))["error"])
        self.assertIsNone(self.bridge.command({"op": "select", "keys": [A]}))
        self.assertEqual(self.bridge.snapshot()["alerts"], [first])
        self.assertEqual([r["id"] for r in self.bridge.snapshot()["rows"]], [TID])
        self.monitor.fail = False
        self.assertTrue(self.bridge.command(dict(op="open", **other))["error"])
        self.monitor.open.assert_not_called()
        self.assertEqual(load_selection(self.path), frozenset({A}))
        self.assertEqual(self.scan()["selected"], [A])
        self.bridge.command({"op": "select", "keys": None})
        self.assertIsNone(load_selection(self.path))
        self.assertEqual(len(self.scan()["rows"]), 2)

    def test_days_apply_to_all_states_without_changing_project_totals(self):
        now = 1710000000.125
        cutoff = now - 86400
        self.monitor.projects[A] = Project("甲", 2)
        self.monitor.rows = [
            row(updated=cutoff * 1000),
            row("待审批", id=OTHER, updated=cutoff - .001),
            row(id="excluded", project_key=B, updated=now),
        ]
        with patch("pulse_bridge.time.time", return_value=now):
            self.assertIsNone(self.bridge.command(dict(op="select", keys=[A], max_days=1)))
            for status in ("待审批", "待回复", "核实审批", "运行中", "本轮结束", "已中断", "失败", "未知"):
                self.monitor.rows[1] = row(status, id=OTHER, updated=cutoff - .001)
                result = self.scan()
                self.assertEqual([r["id"] for r in result["rows"]], [TID])
                self.assertEqual([r["id"] for r in result["alerts"]], [TID])
                self.assertEqual([(p["key"], p["count"]) for p in result["projects"]], [(A, 2), (B, 1)])
            self.monitor.rows[1] = row(id=OTHER, updated=None)
            self.assertEqual([r["updated"] for r in self.scan()["rows"]], [int(cutoff), 0])

    def test_days_are_saved_preserved_for_legacy_clients_and_validated_atomically(self):
        self.assertIsNone(self.bridge.command(dict(op="select", keys=None, max_days=7)))
        self.bridge = Bridge(self.monitor, self.path)
        self.assertEqual(self.scan()["max_days"], 7)
        self.assertIsNone(self.bridge.command(dict(op="select", keys=[A])))
        before = self.path.read_bytes()
        self.assertEqual(load_filters(self.path), (frozenset({A}), 7))
        for bad in (-1, 10000, 1.5, True, "1", None):
            self.assertTrue(self.bridge.command(dict(op="select", keys=None, max_days=bad))["error"])
            self.assertEqual(self.path.read_bytes(), before)
            self.assertEqual(self.bridge.snapshot()["max_days"], 7)
            self.assertEqual(self.bridge.snapshot()["selected"], [A])
        self.assertIsNone(self.bridge.command(dict(op="select", keys=None, max_days=0)))
        self.assertEqual(load_filters(self.path), (None, 0))

    def test_protected_statuses_can_bypass_age_but_never_project_selection(self):
        now = 1710000000
        self.monitor.projects[A] = Project("甲", 3)
        self.monitor.projects[B] = Project("乙", 1, ages=(9,))
        self.monitor.rows = [
            row(updated=now-8*86400), row("运行中", id=OTHER, updated=now-9*86400),
            row("本轮结束", id="done", updated=now-8*86400),
            row("待审批", id="excluded", project_key=B, updated=now),
        ]
        with patch("pulse_bridge.time.time", return_value=now):
            self.assertIsNone(self.bridge.command(dict(op="select", keys=[A], max_days=3)))
            baseline = self.scan()
            self.assertFalse(baseline["keep_active"])
            self.assertFalse(baseline["rows"])
            self.assertEqual(baseline["projects"][0]["ages"], [
                {"days": 8, "total": 2, "active": 1}, {"days": 9, "total": 1, "active": 1}])
            self.assertEqual(baseline["projects"][1]["ages"], [{"days": 9, "total": 1, "active": 0}])
            self.assertIsNone(self.bridge.command(dict(op="select", keys=[A], max_days=3, keep_active=True)))
            self.bridge = Bridge(self.monitor, self.path)
            fresh = self.scan()
            self.assertTrue(fresh["keep_active"])
            self.assertEqual([r["id"] for r in fresh["rows"]], [TID, OTHER])
            item, = fresh["alerts"]
            self.assertIsNone(self.bridge.command(dict(op="open", **item)))
            self.monitor.open.assert_called_once_with(TID)
            self.monitor.rows[1]["status"] = "本轮结束"
            self.assertEqual([r["id"] for r in self.scan()["rows"]], [TID])
            self.monitor.fail = True
            self.bridge.command(dict(op="select", keys=[A], max_days=3, keep_active=False))
            self.assertFalse(self.bridge.snapshot()["rows"])
            self.assertFalse(self.bridge.snapshot()["alerts"])

    def test_reconnecting_counts_as_running_without_alerting(self):
        for status, group in (("运行中", 2), ("重连中", 2), ("运行中", 2), ("待核实", 0)):
            self.monitor.rows = [row(status)]
            snapshot = self.scan()
            record, = snapshot["rows"]
            self.assertEqual((record["status"], record["group"]), (status, group))
            self.assertFalse(snapshot["alerts"])

    def test_age_protection_keeps_reconnecting_but_not_unverified(self):
        now = 1710000000
        self.monitor.projects[A] = Project("甲", 2)
        self.monitor.rows = [row("重连中", updated=now-3*86400),
                             row("待核实", id=OTHER, updated=now-3*86400)]
        with patch("pulse_bridge.time.time", return_value=now):
            self.assertIsNone(self.bridge.command(dict(op="select", keys=[A], max_days=1, keep_active=True)))
            result = self.scan()
            self.assertEqual([r["id"] for r in result["rows"]], [TID])
            self.assertEqual(result["projects"][0]["ages"], [{"days": 3, "total": 2, "active": 1}])
            self.assertFalse(result["alerts"])

    def test_bad_active_filter_cannot_replace_previous_scope(self):
        self.bridge.command(dict(op="select", keys=[A], max_days=5, keep_active=True))
        self.bridge.command(dict(op="select", keys=[B], max_days=7))
        self.assertTrue(self.scan()["keep_active"])
        previous = self.path.read_bytes()
        for bad in (0, 1, "false", [], None):
            self.assertTrue(self.bridge.command(dict(op="select", keys=None, keep_active=bad))["error"])
            self.assertEqual(previous, self.path.read_bytes())
        self.path.write_text('{"version":1,"projects":null,"keep_active":"yes"}', encoding="utf-8")
        other = Bridge(self.monitor, self.path)
        other.refresh()
        self.assertTrue(other.snapshot()["error"])
        self.assertEqual(other.snapshot()["rows"], [])

    def test_shorter_window_and_elapsed_time_expire_cached_rows_even_during_outage(self):
        now = 1710000000.125
        self.monitor.rows = [row(updated=now - 86400), row("待审批", id=OTHER, updated=now - 86401)]
        with patch("pulse_bridge.time.time", return_value=now) as clock:
            old, boundary = self.scan()["alerts"]
            self.monitor.fail = True
            self.assertIsNone(self.bridge.command(dict(op="select", keys=None, max_days=1)))
            result = self.bridge.snapshot()
            self.assertTrue(result["error"])
            self.assertEqual([r["id"] for r in result["rows"]], [TID])
            self.assertEqual(result["alerts"], [boundary])
            clock.return_value += .001
            self.bridge.refresh()
            self.assertFalse(self.bridge.snapshot()["rows"])
            self.assertFalse(self.bridge.snapshot()["alerts"])
            self.monitor.fail = False
            for item in (old, boundary):
                for op in ("open", "dismiss"):
                    self.assertTrue(self.bridge.command(dict(op=op, **item))["error"])
            self.monitor.open.assert_not_called()

    def test_widening_window_does_not_replay_dismissed_requests(self):
        now = 1710000000
        self.monitor.rows = [row(updated=now - 2 * 86400)]
        with patch("pulse_bridge.time.time", return_value=now):
            item, = self.scan()["alerts"]
            self.assertIsNone(self.bridge.command(dict(op="dismiss", **item)))
            self.bridge.command(dict(op="select", keys=None, max_days=1))
            self.assertFalse(self.scan()["rows"])
            self.bridge.command(dict(op="select", keys=None, max_days=2))
            self.assertEqual(len(self.scan()["rows"]), 1)
            self.assertFalse(self.scan()["alerts"])
            self.monitor.rows = [row(updated=now, request_ids=(("replacement", 0),))]
            self.assertTrue(self.scan()["alerts"])

    def test_bad_preferences_fail_closed_and_invalid_changes_do_not_overwrite(self):
        self.path.write_bytes(b"{")
        self.bridge = Bridge(self.monitor, self.path)
        self.bridge.refresh()
        bad = self.bridge.snapshot()
        self.assertTrue(bad["error"])
        self.assertEqual(bad["selected"], [])
        self.assertFalse(bad["rows"])
        self.bridge.command(dict(op="select", keys=[A]))
        self.assertEqual(self.scan()["selected"], [A])
        for cmd in (dict(op="select"), dict(op="select", keys=[]), dict(op="select", keys=[{}]),
                    dict(op="select", keys="all"), dict(op="select", keys=["invalid"])):
            self.assertTrue(self.bridge.command(cmd)["error"])
            self.assertEqual(load_selection(self.path), frozenset({A}))
        with patch("pulse_bridge.save_selection", side_effect=PermissionError(SECRET)):
            msg = self.bridge.command(dict(op="select", keys=[B]))
            self.assertTrue(msg["error"])
            self.assertNotIn(SECRET, msg["text"])
            self.assertEqual(self.bridge.snapshot()["selected"], [A])

    def test_lab_is_manual_and_cannot_overlap(self):
        release = threading.Event()

        def fake_lab(events):
            events.put(("待审批", "amber", False))
            release.wait(2)
            events.put(("通过", "green", True))

        with patch("pulse_bridge._run_lab", side_effect=fake_lab) as lab:
            before = self.scan()
            lab.assert_not_called()
            self.bridge.command({"op": "lab"})
            self.assertIsNotNone(self.bridge.command({"op": "lab"}))
            self.assertIn("待审批", self.bridge.lab_message(self.bridge.inbox.get(timeout=2))["text"])
            release.set()
            done = self.bridge.lab_message(self.bridge.inbox.get(timeout=3))
            self.assertFalse(done["error"])
            self.assertIn("通过", done["text"])
            lab.assert_called_once()
            self.assertEqual(self.scan(), before)

    def test_lab_reports_simulated_transitions_without_a_ui(self):
        def probe(emit, hold_seconds):
            emit({"id": 1, "method": "item/commandExecution/requestApproval",
                  "params": {"threadId": TID}})
            emit({"method": "serverRequest/resolved", "params": {"threadId": TID, "requestId": 1}})
            return {"ok": True, "command_status": "declined"}

        with patch.dict(sys.modules, {"approval_probe": Mock(run_probe=probe)}):
            self.bridge.command({"op": "lab"})
            results = [self.bridge.lab_message(self.bridge.inbox.get(timeout=2)) for _ in range(3)]
        self.assertIn("待审批，2 秒后自动拒绝", results[0]["text"])
        self.assertIn("待审批已解除", results[1]["text"])
        self.assertIn("通过", results[2]["text"])
        self.assertFalse(any(frame["error"] for frame in results))
        self.assertIsNone(self.bridge.lab_thread)

    def test_stdio_bom_messages_quit_and_observer_shutdown(self):
        save_selection(self.path, frozenset({A}))
        source = io.StringIO('\ufeff{"op":"refresh"}\nINVALID\n{"op":"quit"}\n{"op":"select","keys":null}\n')
        sink = io.StringIO()
        with patch("pulse_rpc.available", return_value=True), patch("pulse_rpc.Observer") as observer:
            serve(self.monitor, self.path, source, sink)
            observer.return_value.start.assert_called_once()
            observer.return_value.close.assert_called_once()
        frames = [json.loads(line) for line in sink.getvalue().splitlines()]
        self.assertEqual([f["type"] for f in frames], ["snapshot", "snapshot", "message", "snapshot"])
        self.assertEqual(set(frames[2]), {"type", "text", "error"})
        self.assertTrue(frames[2]["error"])
        self.assertEqual(frames[0]["selected"], [A])
        self.assertNotIn(SECRET, sink.getvalue())
        self.assertEqual(load_selection(self.path), frozenset({A}))

    def test_only_selection_response_echoes_ticket_even_if_save_failed(self):
        source = io.StringIO('{"op":"select","ticket":"first","keys":null}\n'
                             '{"op":"select","ticket":"bad","keys":[]}\n'
                             '{"op":"refresh","ticket":"other"}\n')
        sink = io.StringIO()
        serve(self.monitor, self.path, source, sink)
        frames = [json.loads(line) for line in sink.getvalue().splitlines()]
        self.assertEqual([x.get("ticket") for x in frames], [None, "first", None, "bad", None])
        self.assertEqual(frames[2]["type"], "message")
        self.assertTrue(frames[2]["error"])

    def test_periodic_snapshots_and_eof(self):
        finished = threading.Event()

        def reader():
            if not finished.wait(2):
                raise TimeoutError("No periodic snapshot")
            yield from ()

        class Sink(io.StringIO):
            def flush(self):
                if len(self.getvalue().splitlines()) >= 2:
                    finished.set()

        sink = Sink()
        with patch("pulse_bridge.INTERVAL", .02), patch("pulse_rpc.available", return_value=False):
            serve(self.monitor, self.path, reader(), sink)
        self.assertTrue(finished.is_set())
        self.assertGreaterEqual(len(sink.getvalue().splitlines()), 2)

    def pipe_settings(self):
        # Keep both the Codex indexes and platform-specific Puppy preferences isolated.
        home = str(self.monitor.home)
        return dict(cwd=Path(__file__).resolve().parent,
                    env=dict(os.environ, CODEX_HOME=home, LOCALAPPDATA=home,
                             HOME=home, USERPROFILE=home),
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))

    def test_real_pipe_without_tk_utf8_and_eof(self):
        home = self.monitor.home
        (home / "sqlite").mkdir()
        with closing(sqlite3.connect(home / "sqlite/codex.db")) as db:
            db.executescript(f"""
                CREATE TABLE local_thread_catalog(thread_id,display_title,cwd,source_updated_at,
                                                 host_id,source_kind,originator);
                INSERT INTO local_thread_catalog VALUES('{TID}','中文标题','/demo',0,'local','vscode',NULL);
            """)
        with closing(sqlite3.connect(home / "state_5.sqlite")) as db:
            db.executescript(f"""
                CREATE TABLE threads(id,name,cwd,updated_at,originator,source,rollout_path,archived);
                INSERT INTO threads VALUES('{TID}','test','/demo',1000,NULL,'vscode',NULL,0);
            """)
        boot = ("import sys; sys.modules['tkinter'] = None; import pulse_bridge; "
                "pulse_bridge.main(); assert 'pulse_ui' not in sys.modules; "
                "assert 'approval_probe' not in sys.modules")
        child = subprocess.run(
            [sys.executable, "-B", "-u", "-c", boot], **self.pipe_settings(),
            input='{"op":"refresh","note":"项目🌙"}\n'.encode("utf-8"),
            capture_output=True, check=True, timeout=10)
        self.assertEqual(child.stderr, b"")
        frames = [json.loads(line.decode("utf-8")) for line in child.stdout.splitlines()]
        self.assertGreaterEqual(len(frames), 2)
        for frame in frames:
            self.assertFalse(frame["error"])
            self.assertEqual(frame["rows"][0]["title"], "中文标题")

    def test_child_exits_if_ui_stops_reading_even_with_stdin_open(self):
        with subprocess.Popen([sys.executable, "-B", "-u", "pulse_bridge.py"],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              **self.pipe_settings()) as child:
            child.stdout.close()
            try:
                child.wait(timeout=8)
            except subprocess.TimeoutExpired:
                child.kill()
                raise
            self.assertEqual(child.stderr.read(), b"")
            self.assertEqual(child.returncode, 0)


if __name__ == "__main__":
    unittest.main()
