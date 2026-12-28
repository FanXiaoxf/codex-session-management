"""Tests for passive hooks. Only temporary homes, synthetic events and in-memory history."""

from contextlib import closing, redirect_stdout
import io
import json
from pathlib import Path
import re
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

from manage_hooks import EVENTS, FOLDER, manage
from pulse_attention import hook_attention, hook_events
from pulse_listener import record


THREAD = "aaaaaaaa-0000-1111-2222-333333333333"
TURN = "bbbbbbbb-0000-1111-2222-333333333333"
OTHER = "cccccccc-0000-1111-2222-333333333333"
NOW = 100_000
PRIVATE = "private-payload-never-store"


def payload(name="PermissionRequest", **fields):
    return dict({"hook_event_name": name, "session_id": THREAD, "turn_id": TURN,
                 "tool_use_id": "call_1", "tool_name": "request_user_input",
                 "cwd": PRIVATE, "prompt": PRIVATE, "tool_input": {"command": PRIVATE},
                 "tool_response": {"answer": PRIVATE}}, **fields)


class SyntheticHome(unittest.TestCase):
    def setUp(self):
        # Registration requires a shell-safe home. Either the sandbox TEMP
        # directory or the checkout itself can contain spaces.
        parent = Path(__file__).resolve().parent
        if not re.fullmatch(r"[\w:\\./-]+", str(parent)):
            parent = Path(tempfile.gettempdir()).resolve()
        temp = tempfile.TemporaryDirectory(dir=parent)
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.config = self.home / "hooks.json"
        self.dest = self.home / FOLDER
        self.cache = self.dest / "events.sqlite"


class ListenerTests(SyntheticHome):
    def setUp(self):
        super().setUp()
        self.dest.mkdir()

    def test_allowlist_no_output_no_content(self):
        out = io.StringIO()
        with redirect_stdout(out):
            record(payload("PreToolUse"), self.dest, NOW)
            record(payload("PostToolUse"), self.dest, NOW)
            record(payload(thread_id=OTHER, tool_use_id=None, call_id="alt-2"), self.dest, NOW)
            record(payload(tool_use_id="bad " + PRIVATE), self.dest, NOW)
        self.assertEqual(out.getvalue(), "")
        events, _ = hook_events(self.home, NOW)
        self.assertEqual(events, {
            (THREAD, TURN): [(NOW, "question", "call_1"), (NOW, "answered", "call_1"),
                             (NOW, "permission", "")],
            (OTHER, TURN): [(NOW, "permission", "alt-2")],
        })
        with closing(sqlite3.connect(self.cache)) as db:
            self.assertEqual([r[1] for r in db.execute("PRAGMA table_info(pulse_events)")],
                             ["t", "tid", "turn", "kind", "call"])
        self.assertNotIn(PRIVATE.encode(), self.cache.read_bytes())

    def test_unrelated_events_and_bad_ids_are_ignored(self):
        for event in (payload("Stop"), payload("PreToolUse", tool_name="exec_command"),
                      payload("PostToolUse", tool_name="request_user_input_async"),
                      payload(session_id="not-a-thread"), payload(turn_id=TURN + "\n"),
                      payload(turn_id=None), {}):
            record(event, self.dest, NOW)
        self.assertFalse(self.cache.exists())

    def test_retention_clock_skew_and_turn_boundaries(self):
        record(payload(), self.dest, NOW - 86401)
        record(payload(), self.dest, NOW - 86400)
        record(payload(turn_id=OTHER), self.dest, NOW)
        with closing(sqlite3.connect(self.cache)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM pulse_events").fetchone()[0], 2)
            # Simulate an out-of-window timestamp without triggering listener cleanup.
            db.execute("UPDATE pulse_events SET t=? WHERE turn=?", (NOW + 5, OTHER))
            db.commit()
        self.assertEqual(hook_events(self.home, NOW)[0],
                         {(THREAD, TURN): [(NOW - 86400, "permission", "call_1")]})
        self.assertFalse(hook_events(self.home, NOW + 86406)[0])

    def test_missing_or_corrupt_cache_has_no_events(self):
        self.assertEqual(hook_events(self.home, NOW)[0], {})
        self.assertFalse(self.cache.exists())
        self.cache.write_bytes(b"not a database")
        events, notice = hook_events(self.home, NOW)
        self.assertEqual(events, {})
        self.assertIn("不可用", notice)
        self.assertEqual(self.cache.read_bytes(), b"not a database")


class RegistrationTests(SyntheticHome):
    def setUp(self):
        super().setUp()
        self.exe = Path(sys.executable).resolve()
        if not re.fullmatch(r"[\w:\\./-]+", str(self.exe)):
            # Register (never run) a supported fixture path for the round trip.
            # Verify rejection of unsupported interpreter paths separately.
            self.exe = self.home / "python.exe"
            self.enterContext(patch("manage_hooks.sys", executable=str(self.exe)))

    def test_rejects_unsafe_paths_before_writing(self):
        for bad in ("with spaces", "with&shell"):
            with self.subTest(path=bad):
                with self.assertRaisesRegex(ValueError, "安装路径"):
                    manage(self.home / bad, "install")
                with patch("manage_hooks.sys.executable", str(self.home / bad / "python.exe")), \
                        self.assertRaisesRegex(ValueError, "安装路径"):
                    manage(self.home, "install")
                self.assertEqual(list(self.home.iterdir()), [])

    def test_round_trip_and_no_hook_execution(self):
        existing = {"other": 1, "hooks": {
            "PreToolUse": [{"matcher": ".*", "hooks": [{"type": "command", "command": "other"}]}],
            "Stop": [{"hooks": [{"type": "command", "command": "keep"}]}],
        }}
        self.config.write_text(json.dumps(existing), encoding="utf-8-sig")
        manage(self.home, "install")
        installed = self.config.read_bytes()
        manage(self.home, "install")
        self.assertEqual(self.config.read_bytes(), installed)
        self.assertIn("3/3", manage(self.home, "status"))
        self.assertEqual(self.config.read_bytes(), installed)
        self.assertFalse(self.cache.exists())
        self.assertIn("未见事件", hook_events(self.home, NOW)[1])
        config = json.loads(installed)
        for event in EVENTS:
            group = config["hooks"][event][-1]
            self.assertEqual(group["hooks"][0]["command"],
                             f"{self.exe} -I -S -B {self.dest / 'pulse_listener.py'}")
            if event != "PermissionRequest":
                self.assertEqual(group["matcher"], "^request_user_input$")
        # Another tool edits a group after installation. Uninstall must preserve its hook.
        extra = {"type": "command", "command": "added-later"}
        config["hooks"]["PermissionRequest"][0]["hooks"].append(extra)
        self.config.write_text(json.dumps(config), encoding="utf-8")
        manage(self.home, "uninstall")
        existing["hooks"]["PermissionRequest"] = [{"hooks": [extra]}]
        self.assertEqual(json.loads(self.config.read_bytes()), existing)
        self.assertFalse(self.dest.exists())

    def test_clean_home_and_only_owned_artifacts_removed(self):
        manage(self.home, "uninstall")
        self.assertEqual(list(self.home.iterdir()), [])
        manage(self.home, "install")
        record(payload(), self.dest, NOW)
        self.assertIn((THREAD, TURN), hook_events(self.home, NOW)[0])
        keep = self.dest / "unrelated.txt"
        keep.write_text("keep", encoding="utf-8")
        manage(self.home, "uninstall")
        manage(self.home, "uninstall")
        self.assertFalse(self.config.exists())
        self.assertEqual(list(self.dest.iterdir()), [keep])

    def test_invalid_user_config_is_preserved(self):
        for raw in (b"{", b'{"hooks":[]}', b"null"):
            self.config.write_bytes(raw)
            with self.assertRaises(ValueError):
                manage(self.home, "install")
            self.assertEqual(self.config.read_bytes(), raw)
            self.assertFalse(self.dest.exists())

    def test_reinstall_rejects_an_unexpected_interpreter(self):
        manage(self.home, "install")
        installed = self.config.read_bytes()
        marker = self.dest / "installation.json"
        data = json.loads(marker.read_bytes())
        data["command"] = "unexpected.exe " + data["command"].split(" ", 1)[1]
        marker.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaises(RuntimeError):
            manage(self.home, "install")
        self.assertEqual(self.config.read_bytes(), installed)


class AttentionTests(SyntheticHome):
    def setUp(self):
        super().setUp()
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.executescript("""
            CREATE TABLE thread_turns(thread_id,turn_id,rollout_byte_offset);
            CREATE TABLE thread_items(thread_id,turn_id,item_id,item_type,completed_at_ms);
        """)
        self.db.execute("INSERT INTO thread_turns VALUES(?,?,0)", (THREAD, TURN))
        (self.home / "sessions").mkdir()
        self.path = self.home / "sessions" / "synthetic.jsonl"
        self.thread = {"id": THREAD, "rollout_path": str(self.path)}
        self.turn = {"turn_id": TURN, "status": "inProgress"}
        self.permission = [(NOW - 3, "permission", "call_1")]

    def policy(self, reviewer, turn=TURN):
        body = {"type": "turn_context", "payload": {"turn_id": turn, "approvals_reviewer": reviewer}}
        self.path.write_text(json.dumps(body) + "\n", encoding="utf-8")

    def check(self, events, label=None, pending=False, age=0):
        actual = hook_attention(self.db, self.home, self.thread, self.turn, events, NOW + age)
        if label is None:
            self.assertIsNone(actual)
        else:
            self.assertIsNotNone(actual)
            self.assertEqual((actual[0], actual[2]), (label, pending))
            self.assertNotIn(PRIVATE, actual[1])

    def test_reviewer_scoped_to_current_turn_and_time(self):
        self.policy("user")
        self.check([(NOW, "permission", "x")], "权限检查")
        self.check(self.permission, "核实审批", True)
        self.check(self.permission, age=1800)
        self.policy("auto_review")
        self.check(self.permission, "权限检查")
        self.check(self.permission, age=45)
        self.policy("auto_review", OTHER)
        self.check(self.permission, "核实审批", True)

    @unittest.skipUnless(Path("C:/").is_absolute(), "Windows drive paths")
    def test_extended_desktop_path(self):
        self.policy("auto_review")
        self.thread["rollout_path"] = "\\\\?\\" + str(self.path)
        self.check(self.permission, "权限检查")
        outside = self.home / "unrelated.jsonl"
        outside.write_bytes(self.path.read_bytes())
        self.thread["rollout_path"] = "\\\\?\\" + str(outside)
        self.check(self.permission, "核实审批", True)

    def test_matched_completion_only(self):
        self.policy("user")
        for tid, turn, call in ((OTHER, TURN, "call_1"), (THREAD, OTHER, "call_1"),
                                (THREAD, TURN, "unrelated")):
            self.db.execute("INSERT INTO thread_items VALUES(?,?,?,'commandExecution',?)",
                            (tid, turn, call, NOW * 1000))
        self.check(self.permission, "核实审批", True)
        self.check([(NOW-1, "permission", "")])
        self.db.execute("INSERT INTO thread_items VALUES(?,?,'call_1','commandExecution',?)",
                        (THREAD, TURN, NOW * 1000))
        self.check(self.permission)

    def test_desktop_confirmation_requires_current_open_user_request(self):
        def status():
            return hook_attention(self.db,self.home,self.thread,self.turn,self.permission,NOW,
                                  lambda *args:args==(THREAD,TURN,NOW-3,NOW))
        self.policy("auto_review")
        self.assertEqual(status()[0],"权限检查")
        self.policy("user",OTHER)
        self.assertEqual(status()[0],"核实审批")
        self.policy("user")
        self.assertEqual(status()[0],"待审批")
        self.db.execute("INSERT INTO thread_items VALUES(?,?,?,'commandExecution',?)",
                        (THREAD,TURN,"call_1",NOW*1000))
        self.assertIsNone(status())

    def test_notification_does_not_cross_threads_or_reuse_older_request(self):
        from pulse_notices import matches_approval
        line=(b"2026-12-27T18:28:42.000Z info [electron-message-handler] "
              b"[desktop-notifications] show notification conversationId="+THREAD.encode()+
              b" kind=approval requestId=123")
        self.assertTrue(matches_approval(line,THREAD,1798396121,1798396123))
        self.assertFalse(matches_approval(line,OTHER,1798396121,1798396123))
        self.assertFalse(matches_approval(line,THREAD,1798396123,1798396124))
        self.assertFalse(matches_approval(line.replace(b"approval",b"question"),THREAD,
                                          1798396121,1798396123))

    def test_long_desktop_setup_does_not_hide_auto_review(self):
        self.policy("auto_review")
        context = self.path.read_text(encoding="utf-8")
        setup = json.dumps({"type": "response_item", "payload": "x" * 115000})
        self.path.write_text(setup + "\n" + context, encoding="utf-8")
        self.check(self.permission, "权限检查")

    def test_pending_question_wins_until_matching_answer(self):
        self.policy("auto_review")
        events = self.permission + [(NOW-2, "question", "a"), (NOW-2, "question", "b"),
                                    (NOW-1, "answered", "b"), (NOW, "answered", "b")]
        self.check(events, "待回复", True)
        self.check(events + [(NOW, "answered", "a")], "权限检查")
        for state in ("completed", "failed", "interrupted"):
            self.turn["status"] = state
            self.check(events)

    def test_unsupported_schema_does_not_invent_approval(self):
        self.policy("user")
        self.db.execute("DROP TABLE thread_items")
        self.check(self.permission)
        self.check([(NOW, "question", "a")], "待回复", True)


if __name__ == "__main__":
    unittest.main()
