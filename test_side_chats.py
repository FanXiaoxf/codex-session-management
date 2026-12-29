"""Exercise desktop side chats with temporary indexes and a disconnected observer."""
import json
from pathlib import Path
import sqlite3
import tempfile
import time
import unittest
from unittest.mock import patch
from uuid import UUID

from pulse import Monitor, require_known
from pulse_bridge import Bridge
from pulse_projects import project_key
from pulse_rpc import Observer


PARENT, SIDE, UNKNOWN = (str(UUID(int=i)) for i in (1, 2, 3))


class SideChats(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        (root / "sqlite").mkdir()

        def database(name, sql):
            db = sqlite3.connect(root / name, isolation_level=None)
            self.addCleanup(db.close)
            db.executescript(sql)
            return db

        self.catalog = database("sqlite/codex.db", """
            CREATE TABLE local_thread_catalog(thread_id, display_title, cwd, host_id, source_kind, originator);
            CREATE TABLE active_chat_turns(thread_id, observed_at_ms);
        """)
        self.catalog.execute("INSERT INTO local_thread_catalog VALUES(?, 'Main', '/a', 'local', "
                             "'vscode', 'Codex Desktop')", (PARENT,))
        self.state = database("state_5.sqlite", """
            CREATE TABLE threads(id PRIMARY KEY, name, title, cwd, updated_at, originator, source,
                                 rollout_path, archived, thread_source, attached_thread_parent_id);
        """)
        self.thread(PARENT, None)
        self.thread(SIDE, PARENT)
        self.history = database("thread_history_1.sqlite", """
            CREATE TABLE thread_turns(thread_id, turn_id, rollout_ordinal, status, started_at, completed_at);
            CREATE TABLE thread_items(thread_id, turn_id, rollout_ordinal, item_type, item_id, item_json);
        """)
        self.history.execute("INSERT INTO thread_turns VALUES(?, 'main', 1, 'completed', 1, 2)", (PARENT,))
        self.history.execute("INSERT INTO thread_turns VALUES(?, 'side', 1, 'inProgress', ?, NULL)",
                             (SIDE, time.time() - 5))
        self.monitor = Monitor(root)
        self.monitor.rpc = Observer(self.monitor)  # Record targets without opening a socket.
        self.bridge = Bridge(self.monitor, root / "projects.json")

    def thread(self, tid, parent, *, origin="Codex Desktop", source="vscode", kind="user", archived=0):
        self.state.execute("INSERT INTO threads VALUES(?, 'Chat', 'Topic', '/a', 1, ?, ?, NULL, ?, ?, ?)",
                           (tid, origin, source, archived, kind, parent))

    def scan(self, status):
        self.bridge.refresh()
        snapshot = self.bridge.snapshot()
        self.assertFalse(snapshot["error"])
        rows = {r["id"]: r for r in snapshot["rows"]}
        self.assertEqual(set(rows), {PARENT, SIDE})
        self.assertEqual(rows[PARENT]["status"], "本轮结束")
        self.assertEqual(rows[SIDE]["status"], status)
        self.assertEqual(rows[SIDE]["title"], "侧边聊天 · Chat")
        self.assertEqual(rows[SIDE]["project_key"], project_key("/a"))
        expected = [] if status in ("运行中", "重连中") else [dict(id=SIDE, token=rows[SIDE]["token"])]
        self.assertEqual(snapshot["alerts"], expected)
        self.assertEqual(self.monitor.rpc.targets, set() if status == "本轮结束" else {SIDE})

    def test_independent_turn_questions_approval_and_completion(self):
        self.scan("运行中")
        self.history.execute("""INSERT INTO thread_items VALUES(?, 'side', 1, 'agentMessage', 'q',
            '{"delivery":"async","questions":[{"title":"test"}]}')""", (SIDE,))
        self.scan("待回复")
        self.monitor.signals.feed({"method": "item/commandExecution/requestApproval", "id": 1,
                                   "params": {"threadId": SIDE, "turnId": "side"}})
        self.scan("待审批")
        self.history.execute("UPDATE thread_turns SET status='completed', completed_at=? WHERE thread_id=?",
                             (time.time(), SIDE))
        self.scan("本轮结束")

    def test_project_selection_restricts_side_chats_and_observer(self):
        self.scan("运行中")
        self.assertEqual(self.monitor.snapshot({project_key("/b")}), [])
        self.assertFalse(self.monitor.rpc.targets)
        self.assertEqual(self.monitor.projects[project_key("/a")].count, 2)

    def test_new_side_chat_uses_own_age_id_and_opens_verified_parent(self):
        self.bridge.max_days = 1
        self.state.execute("UPDATE threads SET attached_thread_parent_id=NULL WHERE id=?", (SIDE,))
        self.bridge.refresh()
        self.assertFalse(self.bridge.snapshot()["rows"])
        self.state.execute("UPDATE threads SET attached_thread_parent_id=? WHERE id=?", (PARENT, SIDE))
        self.bridge.refresh()
        row, = self.bridge.snapshot()["rows"]
        self.assertEqual(row["id"], SIDE)
        command = dict(op="open", id=SIDE, token=row["token"])
        with patch("pulse.sys.platform", "win32"), patch("pulse.os.startfile", create=True) as launch:
            self.assertIsNone(self.bridge.command(command))
            launch.assert_called_once_with("codex://threads/" + PARENT)
            self.state.execute("UPDATE threads SET archived=1 WHERE id=?", (PARENT,))
            self.assertTrue(self.bridge.command(command)["error"])
            self.assertFalse(self.monitor.rpc.targets)
            launch.assert_called_once()

    def test_open_rejects_invalid_missing_or_unavailable_parent(self):
        for parent in (PARENT, SIDE, UNKNOWN, "invalid", PARENT + "?tab=1"):
            rows = [dict(id=SIDE, parent_id=parent), dict(id=PARENT, openable=False)]
            with self.assertRaises(ValueError):
                require_known(SIDE, rows)

    def test_reassigned_parent_invalidates_click_even_if_turn_did_not_change(self):
        self.bridge.refresh()
        old_token = self.bridge.rows[SIDE]["token"]
        self.thread(UNKNOWN, None)
        self.catalog.execute("INSERT INTO local_thread_catalog VALUES(?, 'Other', '/a', 'local', "
                             "'vscode', 'Codex Desktop')", (UNKNOWN,))
        self.state.execute("UPDATE threads SET attached_thread_parent_id=? WHERE id=?", (UNKNOWN, SIDE))
        with patch.object(self.monitor, "open") as launch:
            reply = self.bridge.command(dict(op="open", id=SIDE, token=old_token, split=True))
            self.assertTrue(reply["error"])
            launch.assert_not_called()

    def test_reassignment_above_immediate_parent_invalidates_click_and_ack(self):
        other = str(UUID(int=4))
        self.thread(other, None)
        self.catalog.execute("INSERT INTO local_thread_catalog VALUES(?, 'Other', '/a', 'local', "
                             "'vscode', 'Codex Desktop')", (other,))
        self.thread(UNKNOWN, SIDE)
        packet = self.split(UNKNOWN)
        self.assertNotIn("parent_path", json.dumps(self.bridge.snapshot()))
        self.state.execute("UPDATE threads SET attached_thread_parent_id=? WHERE id=?", (other, SIDE))
        with patch.object(self.monitor, "open") as launch:
            reply = self.bridge.command(dict(op="open", id=UNKNOWN, token=packet["token"], split=True))
            launch.assert_not_called()
            self.assertTrue(reply["error"])
        self.assertIsNone(self.bridge.pending_side)
        self.assertNotEqual(self.bridge.rows[UNKNOWN]["token"], packet["token"])
        with patch("pulse.sys.platform", "win32"), patch("pulse.os.startfile", create=True) as launch:
            fresh = self.bridge.command(dict(op="open", id=UNKNOWN, split=True,
                                             token=self.bridge.rows[UNKNOWN]["token"]))
            launch.assert_called_once_with("codex://threads/" + other)
            self.assertEqual(fresh["parent_id"], other)

    def test_reparenting_within_same_root_invalidates_pending_ack(self):
        middle = str(UUID(int=4))
        self.thread(middle, PARENT)
        self.thread(UNKNOWN, SIDE)
        packet = self.split(UNKNOWN)
        self.assertIsNotNone(self.bridge.pending_side)
        self.state.execute("UPDATE threads SET attached_thread_parent_id=? WHERE id=?", (middle, SIDE))
        with patch.object(self.monitor, "side_matches", return_value=True) as confirm:
            self.bridge.command(dict(op="side_opened", id=UNKNOWN, token=packet["token"]))
            confirm.assert_not_called()
        self.assertIsNone(self.bridge.pending_side)
        self.assertNotEqual(self.bridge.rows[UNKNOWN]["token"], packet["token"])

    def split(self, tid=SIDE):
        self.bridge.refresh()
        row = self.bridge.rows[tid]
        with patch("pulse.sys.platform", "win32"), patch("pulse.os.startfile", create=True) as launch:
            result = self.bridge.command(dict(op="open", id=tid, token=row["token"], split=True,
                                              parent_id=UNKNOWN, side_title="untrusted"))
            launch.assert_called_once_with("codex://threads/" + PARENT)
        return result

    def test_split_delays_completion_alert_until_matching_ack(self):
        self.scan("运行中")
        self.history.execute("UPDATE thread_turns SET status='completed', completed_at=? WHERE thread_id=?",
                             (time.time(), SIDE))
        self.scan("本轮结束")
        snapshot = self.bridge.snapshot()
        for key in ("parent_id", "parent_title", "side_name", "side_title", "side_visible"):
            self.assertNotIn(key, json.dumps(snapshot))
        alert, = snapshot["alerts"]
        ack = dict(op="side_opened", **alert)
        self.bridge.command(ack)
        self.assertEqual(self.bridge.snapshot()["alerts"], [alert])
        self.assertEqual(self.split(), dict(type="side_chat", parent_id=PARENT, parent_title="Main",
                                             side_title="Chat", side_visible=False, **alert))
        self.bridge.command(dict(ack, token="bad"))
        self.bridge.command(dict(ack, id=PARENT))
        self.assertEqual(self.bridge.snapshot()["alerts"], [alert])
        with patch.object(self.bridge.alerts, "opened", wraps=self.bridge.alerts.opened) as opened:
            self.bridge.command(ack)
            self.bridge.command(ack)
            opened.assert_called_once_with(SIDE)
        self.assertFalse(self.bridge.snapshot()["alerts"])
        self.assertIsNone(self.split(PARENT))

    def test_old_ack_cannot_complete_a_second_click_on_same_event(self):
        self.scan("运行中")
        self.history.execute("UPDATE thread_turns SET status='completed', completed_at=? WHERE thread_id=?",
                             (time.time(), SIDE))
        self.scan("本轮结束")
        alert, = self.bridge.snapshot()["alerts"]
        with patch("pulse.sys.platform", "win32"), patch("pulse.os.startfile", create=True):
            for jump in ("first", "second"):
                packet = self.bridge.command(dict(op="open", split=True, jump_id=jump, **alert))
        for stale in ("first", None):
            self.bridge.command(dict(op="side_opened", jump_id=stale, **alert))
            self.assertEqual(self.bridge.snapshot()["alerts"], [alert])
        self.assertEqual(packet["jump_id"], "second")
        self.bridge.command(dict(op="side_opened", jump_id=packet["jump_id"], **alert))
        self.assertFalse(self.bridge.snapshot()["alerts"])

    def test_late_ack_does_not_clear_new_turn(self):
        packet = self.split()
        self.history.execute("INSERT INTO thread_turns VALUES(?, 'next', 2, 'completed', 3, 4)", (SIDE,))
        self.bridge.command(dict(op="side_opened", id=SIDE, token=packet["token"]))
        alert, = self.bridge.snapshot()["alerts"]
        self.assertNotEqual(alert["token"], packet["token"])
        self.split()
        with patch("pulse_bridge.time.monotonic", return_value=time.monotonic() + 60):
            self.bridge.command(dict(op="side_opened", **alert))
        self.assertEqual(self.bridge.snapshot()["alerts"], [alert])

    def test_only_unique_labels_or_verified_tab_routes_can_select_a_side_chat(self):
        self.state.execute("UPDATE threads SET name=NULL WHERE id=?", (SIDE,))
        self.assertEqual(self.split()["side_title"], "")
        self.state.execute("UPDATE threads SET name='Chat' WHERE id=?", (SIDE,))
        self.thread(UNKNOWN, PARENT)
        self.assertEqual(self.split()["side_title"], "")
        db = sqlite3.connect(self.monitor.home / ".codex-global-state.sqlite", isolation_level=None)
        self.addCleanup(db.close)
        db.execute("CREATE TABLE settings(scope, key, value)")
        params = dict(hostId="local", attached=True, conversationId=SIDE, sourceConversationId=PARENT,
                      title="Renamed")
        tab = "sidechat:" + SIDE
        route = dict(kind="local-side-chat", params=params, tabId=tab)
        right = dict(activeTabId=tab, tabIds=[tab], open=True)
        data = dict(routes=[route], topology=dict(right=right, rightPanelFullWidth=False))
        db.execute("INSERT INTO settings VALUES('atom', ?, ?)",
                   ("thread-tab-routes-v1:" + PARENT, json.dumps(data)))
        packet = self.split()
        self.assertEqual(packet["side_title"], "Renamed")
        self.assertTrue(packet["side_visible"])
        for override in (dict(hostId="remote"), dict(sourceConversationId=UNKNOWN), dict(attached=False)):
            route["params"] = dict(params, **override)
            db.execute("UPDATE settings SET value=?", (json.dumps(data),))
            packet = self.split()
            self.assertEqual(packet["side_title"], "")
            self.assertFalse(packet["side_visible"])

    def complete(self):
        self.scan("运行中")
        self.history.execute("UPDATE thread_turns SET status='completed', completed_at=? WHERE thread_id=?",
                             (time.time(), SIDE))
        self.scan("本轮结束")
        return self.bridge.snapshot()["alerts"][0]

    def test_renamed_side_or_new_duplicate_must_not_acknowledge_stale_selection(self):
        alert = self.complete()
        self.split()
        self.state.execute("UPDATE threads SET name='Renamed' WHERE id=?", (SIDE,))
        self.thread(UNKNOWN, PARENT)
        self.bridge.command(dict(op="side_opened", **alert))
        self.assertEqual(self.bridge.snapshot()["alerts"], [alert])
        self.assertEqual(self.split()["side_title"], "Renamed")
        self.state.execute("UPDATE threads SET name='  RENAMED ' WHERE id=?", (UNKNOWN,))
        self.bridge.command(dict(op="side_opened", **alert))
        self.assertEqual(self.bridge.snapshot()["alerts"], [alert])

    def test_project_filter_cannot_hide_ambiguous_siblings_or_duplicate_root_titles(self):
        self.thread(UNKNOWN, PARENT)
        self.state.execute("UPDATE threads SET cwd='/b' WHERE id=?", (UNKNOWN,))
        self.bridge.selected = frozenset({project_key("/a")})
        self.assertEqual(self.split()["side_title"], "")
        self.assertNotIn(UNKNOWN, self.bridge.rows)
        self.state.execute("UPDATE threads SET attached_thread_parent_id=NULL WHERE id=?", (UNKNOWN,))
        self.catalog.execute("INSERT INTO local_thread_catalog VALUES(?, ' MAIN ', '/b', 'local', "
                             "'vscode', 'Codex Desktop')", (UNKNOWN,))
        self.assertEqual(self.split()["side_title"], "")

    def test_unselected_parent_has_specific_message_without_opening_another_project(self):
        self.state.execute("UPDATE threads SET cwd='/b' WHERE id=?", (SIDE,))
        self.bridge.selected = frozenset({project_key("/b")})
        self.bridge.refresh()
        self.assertEqual(set(self.bridge.rows), {SIDE})
        with patch("pulse.os.startfile", create=True) as win, patch("pulse.subprocess.run") as mac:
            reply = self.bridge.command(dict(op="open", id=SIDE, token=self.bridge.rows[SIDE]["token"], split=True))
            self.assertTrue(reply["error"])
            self.assertIn("主会话", reply["text"])
            self.assertIn("项目", reply["text"])
            win.assert_not_called()
            mac.assert_not_called()

    def test_parent_only_launch_preserves_side_completion_on_mac_and_tk(self):
        alert = self.complete()
        with patch("pulse.sys.platform", "darwin"), patch("pulse.subprocess.run") as launch:
            self.bridge.command(dict(op="open", **alert))
            self.assertEqual(launch.call_args.args[0], ["/usr/bin/open", "codex://threads/" + PARENT])
        self.assertEqual(self.bridge.snapshot()["alerts"], [alert])
        self.bridge.alerts.launched(SIDE)
        self.assertEqual(self.bridge.snapshot()["alerts"], [alert])
        self.bridge.command(dict(op="dismiss", **alert))
        self.assertFalse(self.bridge.snapshot()["alerts"])

    def test_nested_jump_requires_full_chain_and_never_guesses_a_root_tab(self):
        self.thread(UNKNOWN, SIDE)
        packet = self.split(UNKNOWN)
        self.assertEqual(packet["parent_id"], PARENT)
        self.assertEqual(packet["parent_title"], "Main")
        self.assertFalse(packet["side_title"])
        with self.assertRaises(ValueError):
            require_known(UNKNOWN, [dict(id=UNKNOWN, parent_id=SIDE), dict(id=SIDE, parent_id=UNKNOWN)])

    def test_verified_tab_rename_before_ack_preserves_completion(self):
        alert = self.complete()
        self.split()
        db = sqlite3.connect(self.monitor.home / ".codex-global-state.sqlite", isolation_level=None)
        self.addCleanup(db.close)
        db.execute("CREATE TABLE settings(scope, key, value)")
        route = dict(kind="local-side-chat", params=dict(hostId="local", attached=True,
                     sourceConversationId=PARENT, conversationId=SIDE, title="New tab"))
        db.execute("INSERT INTO settings VALUES('atom', ?, ?)",
                   ("thread-tab-routes-v1:" + PARENT, json.dumps(dict(routes=[route]))))
        self.bridge.command(dict(op="side_opened", **alert))
        self.assertEqual(self.bridge.snapshot()["alerts"], [alert])
        self.assertEqual(self.split()["side_title"], "New tab")

    def test_retry_on_side_thread_does_not_change_parent(self):
        logs = sqlite3.connect(self.monitor.home / "logs_2.sqlite", isolation_level=None)
        self.addCleanup(logs.close)
        logs.execute("CREATE TABLE logs(id INTEGER PRIMARY KEY, thread_id, ts, target, feedback_log_body)")
        logs.execute("INSERT INTO logs VALUES(1, ?, ?, 'codex_core::responses_retry', "
                     "'retrying response stream')", (SIDE, int(time.time())))
        self.scan("重连中")

    def test_nested_chats_inherit_missing_project_and_ignore_cycles(self):
        nested, a, b = (str(UUID(int=i)) for i in (4, 5, 6))
        self.thread(nested, SIDE)
        self.thread(a, b)
        self.thread(b, a)
        self.state.execute("UPDATE threads SET cwd=NULL")
        rows = self.monitor.snapshot()
        self.assertCountEqual([r["id"] for r in rows], [PARENT, SIDE, nested])
        self.assertEqual({r["project_key"] for r in rows}, {project_key("/a")})

    def test_catalog_entry_does_not_duplicate_side_chat(self):
        self.catalog.execute("INSERT INTO local_thread_catalog VALUES(?, 'Topic', '/a', 'local', "
                             "'vscode', 'Codex Desktop')", (SIDE,))
        rows = self.monitor.snapshot()
        self.assertCountEqual([r["id"] for r in rows if r["openable"]], [PARENT, SIDE])
        self.assertEqual(next(r["title"] for r in rows if r["id"] == SIDE), "侧边聊天 · Topic")
        self.assertEqual(self.monitor.projects[project_key("/a")].count, 2)

    def test_only_desktop_user_threads_with_valid_parents(self):
        self.thread(UNKNOWN, None)  # Local state alone does not establish a desktop parent.
        self.thread("bad-id", PARENT)
        self.thread(str(UUID(int=4)), "bad-id")
        self.thread(str(UUID(int=5)), UNKNOWN)
        for i, overrides in enumerate([dict(archived=1), dict(origin="codex_vscode"),
                                       dict(source="cli"), dict(source="subagent"),
                                       dict(kind="subagent")], 6):
            self.thread(str(UUID(int=i)), PARENT, **overrides)
        self.assertCountEqual([r["id"] for r in self.monitor.snapshot()], [PARENT, SIDE])
        self.state.execute("UPDATE threads SET archived=1 WHERE id=?", (PARENT,))
        self.assertEqual(self.monitor.snapshot(), [])
        self.assertFalse(self.monitor.rpc.targets)


if __name__ == "__main__":
    unittest.main()
