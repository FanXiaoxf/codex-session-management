"""Synthetic desktop history, event logs and the same bridge used by the GUI."""
from datetime import datetime, timezone
import io
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from pulse import Monitor
from pulse_bridge import Bridge
from pulse_rpc import Observer
import pulse_rollout


TID = "11111111-1111-4111-8111-111111111111"
OTHER = "22222222-2222-4222-8222-222222222222"


def event(kind, stamp, turn="current", **fields):
    payload = dict(type=kind, turn_id=turn, **fields)
    when = datetime.fromtimestamp(stamp, timezone.utc).isoformat()
    return (json.dumps(dict(type="event_msg", timestamp=when, payload=payload)) + "\n").encode()


class RolloutRecovery(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        (self.home / "sqlite").mkdir()
        (self.home / "sessions").mkdir()
        self.path = self.home / "sessions" / "segment.jsonl"
        self.header = (json.dumps(dict(type="session_meta", payload=dict(id=TID))) + "\n").encode()
        self.path.write_bytes(self.header)
        self.clock = self.enterContext(patch("pulse.time.time", return_value=2000))

        def db(name, sql):
            c = sqlite3.connect(self.home / name, isolation_level=None)
            self.addCleanup(c.close)
            c.executescript(sql)
            return c

        self.catalog = db("sqlite/codex.db", f"""
            CREATE TABLE local_thread_catalog(thread_id,display_title,cwd,host_id,source_kind,originator);
            INSERT INTO local_thread_catalog VALUES ('{TID}', 'Test', '/a', 'local', 'vscode', NULL);
            CREATE TABLE active_chat_turns(thread_id,observed_at_ms);
            INSERT INTO active_chat_turns VALUES ('{TID}', 1900000);
        """)
        self.state = db("state_5.sqlite", """
            CREATE TABLE threads(id,name,cwd,updated_at,originator,source,rollout_path,archived);
        """)
        self.state.execute("INSERT INTO threads VALUES (?, 'Test', '/a', 1999, NULL, 'vscode', ?, 0)",
                           (TID, str(self.path)))
        self.history = db("thread_history_1.sqlite", f"""
            CREATE TABLE thread_turns(thread_id,turn_id,rollout_ordinal,status,started_at,completed_at);
            INSERT INTO thread_turns VALUES ('{TID}', 'old', 1, 'interrupted', 1, 10);
            CREATE TABLE thread_history_projection_state(thread_id PRIMARY KEY,next_rollout_byte_offset);
            INSERT INTO thread_history_projection_state VALUES ('{TID}', 23);
        """)
        self.monitor = Monitor(self.home)
        self.monitor.rpc = Observer(self.monitor)
        self.bridge = Bridge(self.monitor, self.home / "projects.json")

    def append(self, data):
        with self.path.open("ab") as fp:
            fp.write(data)

    def check(self, status, group):
        self.bridge.refresh()
        frame = self.bridge.snapshot()
        self.assertFalse(frame["error"])
        row, = frame["rows"]
        self.assertEqual((row["status"], row["group"]), (status, group))
        return row

    def test_new_turn_complete_and_index_catchup_do_not_duplicate_alert(self):
        self.append(event("task_started", 1800) + event("item_completed", 1998))
        self.assertEqual(self.check("运行中", 2)["source"], "会话日志")
        self.assertEqual(self.monitor.rpc.targets, {TID})
        self.assertFalse(self.bridge.snapshot()["alerts"])
        self.monitor.signals.feed({"method": "thread/status/changed", "params": {
            "threadId": TID, "status": {"type": "active", "activeFlags": ["waitingOnApproval"]}}})
        self.assertEqual(self.check("待审批", 1)["source"], "实时")
        self.catalog.execute("DELETE FROM active_chat_turns")
        self.append(event("task_complete", 2000, started_at=1800, completed_at=2000,
                          last_agent_message="private-test"))
        row = self.check("本轮结束", 3)
        self.assertFalse(self.monitor.rpc.targets)
        self.assertNotIn("private-test", repr(self.monitor.rollouts.tails))
        self.assertEqual(self.bridge.snapshot()["alerts"], [dict(id=TID, token=row["token"])])
        self.bridge.alerts.dismiss(TID)
        self.history.execute("INSERT INTO thread_turns VALUES (?, 'current', 2, 'completed', 1800, 2000)", (TID,))
        self.history.execute("UPDATE thread_history_projection_state SET next_rollout_byte_offset=?",
                             (self.path.stat().st_size,))
        self.assertEqual(self.check("本轮结束", 3)["token"], row["token"])
        self.assertFalse(self.bridge.snapshot()["alerts"])
        self.assertFalse(self.monitor.rollouts.tails)

    def test_large_tail_partial_line_and_append_only_cursor(self):
        self.append(event("task_started", 1960) + b"x" * 1100000 + b"\n")
        self.check("运行中", 2)
        offset = self.path.stat().st_size
        with patch("pulse_rollout._scan", side_effect=AssertionError("unchanged log reread")):
            self.check("运行中", 2)
        end = event("turn_aborted", 1999, reason="interrupted")
        self.append(end[:-1])
        self.check("运行中", 2)
        self.assertEqual(self.monitor.rollouts.tails[TID].offset, offset)
        self.append(b"\n")
        self.check("已中断", 3)
        self.assertEqual(self.monitor.rollouts.tails[TID].offset, self.path.stat().st_size)

    def test_segment_rotation_truncation_and_legacy_schema(self):
        self.history.execute("UPDATE thread_history_projection_state SET next_rollout_byte_offset=999999")
        self.append(event("task_started", 1960) + event("task_complete", 1970))
        self.check("本轮结束", 3)
        self.path.write_bytes(self.header + event("task_started", 1980, "next"))
        self.check("运行中", 2)
        self.history.execute("DROP TABLE thread_history_projection_state")
        self.append(event("task_failed", 1990, "next"))
        self.check("失败", 1)
        self.history.execute("DROP TABLE thread_turns")
        self.append(event("task_started", 1995, "latest"))
        self.check("运行中", 2)

    def test_foreign_thread_fake_events_and_outside_files_are_ignored(self):
        self.path.write_bytes(self.header.replace(TID.encode(), OTHER.encode()) + event("task_started", 1990))
        self.check("待核实", 0)
        self.path.write_bytes(self.header + b"invalid\n" + event("task_started", 1990, thread_id=OTHER)
                              + event("task_started", 1991).replace(b'"event_msg"', b'"response_item"')
                              + event("task_started", 3000))
        self.check("待核实", 0)
        outside = self.home / "other.jsonl"
        outside.write_bytes(self.header + event("task_started", 1995))
        self.state.execute("UPDATE threads SET rollout_path=?", (str(outside),))
        self.check("待核实", 0)
        self.assertFalse(self.monitor.rollouts.tails)

    def test_old_log_cannot_resurrect_an_indexed_terminal_or_cross_scope(self):
        self.catalog.execute("DELETE FROM active_chat_turns")
        self.history.execute("UPDATE thread_turns SET started_at=1900, completed_at=1990")
        self.append(event("task_started", 1800))
        self.assertEqual(self.check("已中断", 3)["source"], "本机")
        self.append(event("task_started", 1995, "old"))
        self.check("已中断", 3)
        with patch("pulse_rollout.session_file", side_effect=AssertionError("outside scope")):
            self.assertEqual(self.monitor.snapshot({"other"}), [])
        self.assertFalse(self.monitor.rollouts.tails)

    def test_progress_must_match_recovered_turn_and_postdate_retry(self):
        self.catalog.execute("DELETE FROM active_chat_turns")
        self.append(event("task_started", 1000) + event("item_completed", 1999, "old"))
        self.check("待核实", 0)
        logs = sqlite3.connect(self.home / "logs_2.sqlite", isolation_level=None)
        self.addCleanup(logs.close)
        logs.execute("CREATE TABLE logs(id INTEGER PRIMARY KEY, thread_id, ts, target, feedback_log_body)")
        logs.execute("INSERT INTO logs VALUES(1, ?, 1980, 'codex_core::responses_retry', "
                     "'retrying response stream')", (TID,))
        self.check("重连中", 2)
        self.append(event("item_completed", 1999, thread_id=TID))
        self.check("运行中", 2)
        self.clock.return_value = 2090
        self.check("待核实", 0)

    def test_fresh_observer_can_report_active_while_new_turn_is_missing(self):
        self.check("待核实", 0)
        self.monitor.signals.feed({"method": "thread/status/changed", "params": {
            "threadId": TID, "status": {"type": "active", "activeFlags": []}}})
        self.assertEqual(self.check("运行中", 2)["source"], "实时")

    def test_file_can_advance_before_desktop_activity_or_updated_at(self):
        self.catalog.execute("DELETE FROM active_chat_turns")
        self.state.execute("UPDATE threads SET updated_at=10")
        self.history.execute("UPDATE thread_history_projection_state SET next_rollout_byte_offset=?",
                             (len(self.header),))
        self.check("已中断", 3)
        self.append(event("task_started", 1995))
        self.assertEqual(self.check("运行中", 2)["source"], "会话日志")

    def test_replayed_completion_cannot_replace_new_turn_even_on_cold_scan(self):
        self.catalog.execute("DELETE FROM active_chat_turns")
        finish = event("task_complete", 1960, "a", started_at=1950)
        self.append(event("task_started", 1950, "a") + finish)
        self.check("本轮结束", 3)
        self.bridge.alerts.dismiss(TID)
        self.append(event("task_started", 1985, "b"))
        new = self.check("运行中", 2)
        self.append(finish + event("item_completed", 1999, "b"))
        for cold in (False, True):
            if cold:
                self.monitor.rollouts.tails.clear()
            self.assertEqual(self.check("运行中", 2)["token"], new["token"])
            self.assertFalse(self.bridge.snapshot()["alerts"])
            self.assertEqual(self.monitor.rollouts.tails[TID].turn["progress"], 1999)

    def test_replayed_start_preserves_terminal_and_dismissal(self):
        start = event("task_started", 1980)
        self.append(start)
        self.check("运行中", 2)
        self.append(event("task_complete", 1999))
        done = self.check("本轮结束", 3)
        self.append(start)
        self.assertEqual(self.check("本轮结束", 3)["token"], done["token"])
        self.assertEqual(len(self.bridge.snapshot()["alerts"]), 1)
        self.bridge.alerts.dismiss(TID)
        self.monitor.rollouts.tails.clear()
        self.append(start * 15)
        self.check("本轮结束", 3)
        self.assertFalse(self.bridge.snapshot()["alerts"])

    def test_cold_replay_across_megabytes_of_valid_output(self):
        self.catalog.execute("DELETE FROM active_chat_turns")
        finish = event("task_complete", 1960, "a", started_at=1950)
        prefix = event("task_started", 1950, "a") + finish + event("task_started", 1985, "b")
        line = json.dumps(dict(type="response_item", payload=dict(text="x" * 65000))).encode() + b"\n"
        for replay in (finish, event("task_complete", 1998, "a")):
            with self.subTest(replay=replay):
                self.monitor.rollouts.tails.clear()
                self.path.write_bytes(self.header + prefix + line * 24 + replay +
                                      event("item_completed", 1999, "b"))
                self.check("运行中", 2)
                turn = self.monitor.rollouts.tails[TID].turn
                self.assertEqual((turn["turn_id"], turn["progress"]), ("b", 1999))
                self.assertFalse(self.bridge.snapshot()["alerts"])

    def test_cold_scan_skips_oversized_line_and_stops_at_previous_turn(self):
        block = pulse_rollout._BLOCK
        ancient = b"ignored\n" * block
        gap = b'{"type":"response_item","payload":"' + b"x" * (block * 9) + b'"}\n'
        data = (ancient + event("task_complete", 1960, "a") + event("task_started", 1985, "b")
                + gap + event("task_complete", 1998, "a"))
        fp = io.BytesIO(data)
        tail = pulse_rollout._Tail((), len(data), 0)
        with patch.object(fp, "read", wraps=fp.read) as reads:
            pulse_rollout._scan(fp, tail, TID, 2000)
        self.assertEqual(tail.turn["turn_id"], "b")
        self.assertEqual(tail.offset, len(data))
        self.assertLessEqual(sum(call.args[0] for call in reads.call_args_list),
                             len(data) - len(ancient) + block)

    def test_first_terminal_without_start_or_prior_turn_is_still_valid(self):
        self.catalog.execute("DELETE FROM active_chat_turns")
        self.history.execute("DELETE FROM thread_turns")
        self.append(event("task_complete", 1998, "finish-only"))
        self.check("本轮结束", 3)
        self.assertEqual(self.monitor.rollouts.tails[TID].turn["turn_id"], "finish-only")

    def test_distinct_short_turns_in_one_second_with_delayed_duplicates(self):
        for tid in ("a", "b", "c"):
            self.append(event("task_started", 1999, tid) + event("task_complete", 1999, tid))
        self.append(event("task_started", 1999, "d") + event("task_complete", 1999, "a"))
        self.check("运行中", 2)
        self.assertEqual(self.monitor.rollouts.tails[TID].turn["turn_id"], "d")
        self.append(event("task_complete", 2000, "b"))
        self.check("运行中", 2)
        self.append(event("task_complete", 2000, "d"))
        self.check("本轮结束", 3)
        self.assertEqual(self.monitor.rollouts.tails[TID].turn["turn_id"], "d")

    def test_late_unseen_older_start_cannot_replace_newer_finish(self):
        self.append(event("task_started", 1950) + event("task_complete", 1999))
        self.check("本轮结束", 3)
        self.append(event("task_started", 1960, "stale"))
        self.check("本轮结束", 3)
        self.assertEqual(self.monitor.rollouts.tails[TID].turn["turn_id"], "current")

    def test_subsecond_new_turn_after_fractional_indexed_finish(self):
        self.history.execute("UPDATE thread_turns SET completed_at=1999.3")
        self.append(event("task_complete", 1999.3, "old"))
        self.append(event("task_started", 1999.6, "next", started_at=1999))
        self.check("运行中", 2)
        self.assertEqual(self.monitor.rollouts.tails[TID].turn["turn_id"], "next")

    def test_completion_during_slow_snapshot_is_retried_without_another_write(self):
        self.append(event("task_started", 1980))
        self.check("运行中", 2)
        catalog = self.monitor._catalog

        def delayed_catalog():
            self.clock.return_value = 2003
            self.append(event("task_complete", 2003))
            return catalog()

        with patch.object(self.monitor, "_catalog", side_effect=delayed_catalog):
            self.check("运行中", 2)
        self.clock.return_value = 2005
        self.check("本轮结束", 3)
        self.assertEqual(len(self.bridge.snapshot()["alerts"]), 1)
        self.bridge.alerts.dismiss(TID)
        with patch("pulse_rollout._scan", side_effect=AssertionError("unnecessary rescan")):
            self.clock.return_value = 2155
            self.check("本轮结束", 3)
            self.assertFalse(self.bridge.snapshot()["alerts"])

    def test_locked_history_does_not_realert_or_erase_an_unanswered_question(self):
        self.append(event("task_started", 1995))
        self.history.execute("INSERT INTO thread_turns VALUES (?, 'current', 2, 'inProgress', 1995, NULL)", (TID,))
        self.history.execute("CREATE TABLE thread_items(thread_id,turn_id,item_type,item_id,item_json,rollout_ordinal)")
        def ask(key):
            self.history.execute("INSERT INTO thread_items VALUES (?, 'current', 'agentMessage', ?, ?, 1)",
                                 (TID, key, json.dumps(dict(delivery="async", questions=[dict(title="private")]))))
        ask("first")
        original = self.check("待回复", 1)
        self.assertEqual(len(self.bridge.snapshot()["alerts"]), 1)
        self.bridge.alerts.dismiss(TID)
        self.history.execute("BEGIN EXCLUSIVE")
        try:
            stale = self.check("待回复", 1)
            self.assertEqual(stale["token"], original["token"])
            self.assertIn("暂不可用", stale["evidence"])
            self.assertFalse(self.bridge.snapshot()["alerts"])
        finally:
            self.history.execute("ROLLBACK")
        self.check("待回复", 1)
        self.assertFalse(self.bridge.snapshot()["alerts"])
        ask("second")
        self.assertNotEqual(self.check("待回复", 1)["token"], original["token"])
        self.assertEqual(len(self.bridge.snapshot()["alerts"]), 1)
        self.append(event("task_started", 1999, "next"))
        with patch("pulse.read_questions", return_value=None):
            self.check("运行中", 2)
        self.assertFalse(self.bridge.snapshot()["alerts"])

    def test_in_place_foreign_rewrite_does_not_invent_completion(self):
        self.catalog.execute("DELETE FROM active_chat_turns")
        start = event("task_started", 1980)
        self.append(start)
        original = self.check("运行中", 2)
        foreign = self.header.replace(TID.encode(), OTHER.encode())
        self.path.write_bytes(foreign + start + event("task_complete", 1999, "other"))
        for _ in range(2):
            self.assertEqual(self.check("运行中", 2)["token"], original["token"])
            self.assertFalse(self.bridge.snapshot()["alerts"])
        self.clock.return_value = 2100
        self.check("待核实", 0)
        self.path.write_bytes(self.header + start + event("task_complete", 2100, "current"))
        self.check("本轮结束", 3)
        self.assertEqual(self.monitor.rollouts.tails[TID].turn["turn_id"], "current")


if __name__ == "__main__":
    unittest.main()
