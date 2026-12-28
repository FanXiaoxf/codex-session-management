"""Synthetic desktop events only. No user databases, live RPC or GUI."""

from contextlib import closing
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import approval_probe
from pulse import Monitor, Signals
from pulse_attention import answered_keys, pending_questions, read_questions


TID = "11111111-2222-3333-4444-555555555555"
OTHER = "00000000-2222-3333-4444-555555555555"
ASYNC = "request_user_input_async"
TAG = "send_user_message_question_reply"
ITEMS = """CREATE TABLE thread_items(
    thread_id, turn_id, rollout_ordinal, item_type, item_id, item_json)"""


def question(call="a", count=1):
    return "agentMessage", call, json.dumps({
        "id": call, "delivery": "async",
        "questions": [{"title": f"private-question-{i}"} for i in range(count)],
    })


def key(call, index, tool=ASYNC):
    return {"questionItemId": json.dumps([tool, call, index]), "answer": "private-answer"}


def envelope(*entries):
    return f"<{TAG}>\n{json.dumps(entries)}\n</{TAG}>"


def reply(*entries):
    part = {"type": "text", "text": envelope(*entries)}
    return "userMessage", "u", json.dumps({"content": [part]})


def flag(turn, *waiting):
    return {"method": "thread/status/changed", "params": {
        "threadId": TID, "turnId": turn, "status": {"type": "active", "activeFlags": list(waiting)}
    }}


def insert(db, seq, item, tid=TID, turn="b"):
    db.execute("INSERT INTO thread_items VALUES(?,?,?,?,?,?)", (tid, turn, seq, *item))


class ApprovalProbe(unittest.TestCase):
    def test_windows_cli_resolution(self):
        for names, expected in ((("codex.exe",), "codex.exe"),
                                (("codex.cmd",), "codex.cmd"),
                                (("codex.cmd", "codex.exe"), "codex.cmd")):
            available = {name: "cli/" + name for name in names}
            with self.subTest(names=names), patch("approval_probe.shutil.which", side_effect=available.get):
                self.assertEqual(approval_probe._codex_cli(), available[expected])

    def test_missing_cli_stops_before_starting_fixture(self):
        with patch("approval_probe.shutil.which", return_value=None), \
                patch("approval_probe.ThreadingHTTPServer") as server:
            with self.assertRaisesRegex(approval_probe.ProbeError, r"codex\.cmd.*codex\.exe"):
                approval_probe.run_probe()
            server.assert_not_called()


class Questions(unittest.TestCase):
    def test_exact_envelope_and_indices(self):
        data = {"content": [
            {"text": envelope(key("a", 0), key("a", 1))},
            {"text": "Example: " + envelope(key("b", 0))},
            {"text": "  " + envelope(key("c", 0)) + "\n"},
            {"text": envelope(key("d", -1), key("d", False), key("d", "0"))},
            {"text": envelope({"questionItemId": "not JSON", "answer": "x"}, {}, None)},
            {"text": f"<{TAG}>not JSON</{TAG}>"},
            {"text": f"<{TAG}>{{}}</{TAG}>"},
            {"text": 123}, None,
        ]}
        self.assertEqual(list(answered_keys(data)), [("a", 0), ("a", 1), ("c", 0)])

    def test_wrong_tool_and_invalid_content_do_not_acknowledge(self):
        for content in ([{"text": envelope(key("a", 0, "other_tool"))}], 42, None, []):
            with self.subTest(content=content):
                self.assertEqual(list(answered_keys({"content": content})), [])

    def test_repeated_partial_replies_and_parallel_calls(self):
        items = [question("a", 2), question("b"), question("b")]
        self.assertEqual(pending_questions(items), 3)
        items.extend([reply(key("a", 1))] * 2)
        items.append(reply(key("unrelated", 0), key("b", 5)))
        self.assertEqual(pending_questions(items), 2)
        items.append(reply(key("a", 0), key("b", 0)))
        self.assertEqual(pending_questions(items), 0)

    def test_async_survives_tool_activity_and_unrelated_messages(self):
        items = [question(),
                 ("commandExecution", "a", '{"status":"completed"}'),
                 ("agentMessage", "p", '{"text":"Continue?"}'),
                 ("userMessage", "u", '{"content":[{"text":"OK"}]}'),
                 ("agentMessage", "q", '{"delivery":"sync","questions":[{"title":"q"}]}'),
                 ("userMessage", "u", "not JSON"), ("agentMessage", "r", "null"),
                 ("agentMessage", "fake", reply(key("a", 0))[2])]
        self.assertEqual(pending_questions(items), 1)

    def test_row_id_fallback_preserves_indices(self):
        items = [("agentMessage", "a", json.dumps({
            "delivery": "async", "questions": [None, {}, {"title": "question"}]
        })), reply(key("a", 0))]
        self.assertEqual(pending_questions(items), 1)
        self.assertEqual(pending_questions(items + [reply(key("a", 2))]), 0)

    def test_sql_scopes_thread_turn_ordinal_and_terminal_state(self):
        with closing(sqlite3.connect(":memory:")) as db:
            turn = dict(turn_id="b", status="inProgress")
            self.assertIsNone(read_questions(db, TID, turn))
            db.execute(ITEMS)
            insert(db, 2, reply(key("a", 0)))
            insert(db, 1, question("a", 2))
            insert(db, 3, reply(key("a", 1)), turn="old")
            insert(db, 4, reply(key("a", 1)), tid=OTHER)
            insert(db, 5, question("other"), tid=OTHER)
            insert(db, 6, question("old"), turn="old")
            insert(db, 7, ("agentMessage", "bad", "{"))
            self.assertEqual(read_questions(db, TID, turn), 1)
            for terminal in ("completed", "interrupted", "failed"):
                self.assertEqual(read_questions(db, TID, dict(turn, status=terminal)), 0)
            self.assertEqual(read_questions(db, TID, None), 0)
            insert(db, 8, reply(key("a", 1)))
            self.assertEqual(read_questions(db, TID, turn), 0)


class AttentionIntegration(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        (root / "sqlite").mkdir()
        with closing(sqlite3.connect(root / "sqlite/codex.db")) as db:
            db.executescript(f"""
                CREATE TABLE local_thread_catalog(thread_id, display_title, cwd, source_updated_at,
                    host_id, source_kind, originator);
                INSERT INTO local_thread_catalog VALUES('{TID}','test','/proj',0,'local','vscode',NULL);
                CREATE TABLE active_chat_turns(thread_id, observed_at_ms);
            """)
        with closing(sqlite3.connect(root / "state_5.sqlite")) as db:
            db.executescript(f"""
                CREATE TABLE threads(id, name, cwd, updated_at, originator, source, rollout_path, archived);
                INSERT INTO threads VALUES('{TID}','test','/proj',1000,NULL,'vscode',NULL,0);
            """)
        self.db = sqlite3.connect(root / "thread_history_1.sqlite", isolation_level=None)
        self.addCleanup(self.db.close)
        self.db.execute(ITEMS)
        self.db.execute("""CREATE TABLE thread_turns(
            thread_id, turn_id, rollout_ordinal, status, started_at, completed_at)""")
        self.db.execute("INSERT INTO thread_turns VALUES(?, 'b', 1, 'inProgress', 1000, NULL)", (TID,))
        self.monitor = Monitor(root)
        clock = patch("pulse.time.time", return_value=1005)
        clock.start()
        self.addCleanup(clock.stop)

    def check_row(self, status, questions):
        row, = self.monitor.snapshot()
        self.assertEqual((row["status"], row["questions"]), (status, questions))
        self.assertEqual(row["pending"], status in ("待审批", "待回复"))
        self.assertNotIn("private-", repr(row))

    def test_active_flag_cannot_clear_local_questions(self):
        insert(self.db, 1, question("a", 2))
        self.check_row("待回复", 2)
        self.monitor.signals.feed(flag("b"))
        self.check_row("待回复", 2)
        self.monitor.signals.feed(flag("b", "waitingOnApproval"))
        self.check_row("待审批", 2)
        insert(self.db, 2, reply(key("a", 0)))
        self.check_row("待审批", 1)
        self.monitor.signals.feed(flag("b"))
        self.check_row("待回复", 1)
        self.monitor.signals.clear()
        self.check_row("待回复", 1)
        insert(self.db, 3, reply(key("a", 1)))
        self.check_row("运行中", 0)

    def test_terminal_and_next_turn_clear_old_requests(self):
        insert(self.db, 1, question())
        self.check_row("待回复", 1)
        self.monitor.signals.feed(flag("b", "waitingOnApproval"))
        self.check_row("待审批", 1)
        self.db.execute("UPDATE thread_turns SET status='completed', completed_at=1001")
        self.check_row("本轮结束", 0)
        self.db.execute("INSERT INTO thread_turns VALUES(?, 'c', 2, 'inProgress', 1002, NULL)", (TID,))
        self.check_row("运行中", 0)
        self.monitor.signals.feed(flag("b", "waitingOnApproval"))
        self.check_row("运行中", 0)
        self.monitor.signals.feed(flag("c", "waitingOnUserInput"))
        self.monitor.signals.feed({"method": "turn/completed",
                                   "params": {"threadId": TID, "turn": {"id": "b"}}})
        self.check_row("待回复", 0)

    def test_turn_change_even_when_terminal_snapshot_was_missed(self):
        self.check_row("运行中", 0)
        self.monitor.signals.feed(flag("b", "waitingOnApproval"))
        self.db.execute("INSERT INTO thread_turns VALUES(?, 'c', 2, 'inProgress', 1002, NULL)", (TID,))
        self.check_row("运行中", 0)

    def test_wire_request_before_first_local_turn_sync(self):
        signals = Signals()
        signals.feed({"method": "item/commandExecution/requestApproval", "id": 4,
                      "params": {"threadId": TID, "turnId": "old"}})
        signals.sync_turn(TID, "b")
        self.assertIsNone(signals.current(TID))


if __name__ == "__main__":
    unittest.main()
