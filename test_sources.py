"""Isolated tests of the local providers, project inventory and source switching."""
from contextlib import closing
from datetime import datetime, timezone
import io
import json
from pathlib import Path
import sqlite3
import tempfile
import time
import unittest
from unittest.mock import patch

from macos.smoke import _fixture, QUESTION, RUNNING
from pulse import Monitor, require_known
from pulse_bridge import Bridge, serve
from pulse_projects import project_key, save_selection
from pulse_sources import PROVIDERS, load_sources, save_sources


SECRET = "private prompt preview"


class Sources(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        _fixture(self.home)
        self.project = str(self.home / "示例项目")
        self.config = self.home / "pulse" / "projects.json"
        self.dsh = self.home / ".dsh"
        self.storage = self.dsh / "storages"
        self.cache = self.storage / "session_projcache" / "sessions"
        self.cache.mkdir(parents=True)
        self.wb = self.home / ".workbuddy"
        self.wb.mkdir()
        self.db = self.enterContext(closing(sqlite3.connect(self.wb / "workbuddy.db")))
        self.db.execute("PRAGMA journal_mode=wal")
        self.db.execute("""CREATE TABLE sessions(
            id TEXT PRIMARY KEY,cwd,title,custom_title,status,updated_at,last_activity_at,
            deleted_at,is_background_automation,visibility,transport,session_settings)""")
        self.now = int(time.time())
        self.claude = self.home / ".claude"
        (self.claude / "projects" / "demo").mkdir(parents=True)
        self.ag = self.home / ".gemini/antigravity"
        (self.ag / "conversations").mkdir(parents=True)
        self.monitor = Monitor(self.home / ".codex", dsh_home=self.dsh, workbuddy_home=self.wb,
                               claude_home=self.claude, antigravity_home=self.ag)

    def write_dsh(self, tid=QUESTION, *, turn=1, opened=None, question=None, child=False, blank=False):
        values = dict(title="DSH 标题", sessionListMetadata=dict(lastPromptAt=self.now*1000, blank=blank),
                      turnBoundary=dict(lastTurn=turn, openTurnStartSeq=opened),
                      subagent={"identity": {"id": "child"}} if child else {},
                      turnOutline={"turns": [{"prompt": SECRET}]},
                      userQuestions={"questions": {"active": [] if not question else [
                          {"state": "continued", "callId": question, "questions": [SECRET]}]}})
        record = {"identity": {"cwd": self.project}, "rows": {k: {"val": v} for k,v in values.items()}}
        path = self.cache / ("session-" + tid + ".json")
        path.write_text(json.dumps({"record": record}), encoding="utf-8")
        return path

    def insert_wb(self, tid=QUESTION, state="Completed", cwd=None, updated=None):
        self.db.execute("INSERT INTO sessions VALUES(?,?,?,?,?,?,?,NULL,0,NULL,'local',?)",
                        (tid, cwd or self.project, "默认标题", "自定义", state,
                         (updated or self.now)*1000, (updated or self.now)*1000, SECRET))
        self.db.commit()

    def start(self, sources=PROVIDERS):
        save_sources(self.config, list(sources))
        bridge = Bridge(self.monitor, self.config)
        bridge.refresh()
        return bridge

    def test_existing_preferences_only_read_codex(self):
        save_selection(self.config, {project_key(self.project)}, 7)
        with (patch.object(self.monitor.dsh, "read") as dsh, patch("pulse.workbuddy_sessions") as wb,
              patch.object(self.monitor.claude, "read") as claude,
              patch.object(self.monitor.antigravity, "read") as antigravity):
            bridge = Bridge(self.monitor, self.config)
            bridge.refresh()
            self.assertEqual(bridge.snapshot()["sources"], ["Codex"])
            self.assertEqual(list(bridge.rows), [QUESTION])
            dsh.assert_not_called()
            wb.assert_not_called()
            claude.assert_not_called()
            antigravity.assert_not_called()
        self.assertFalse(self.config.with_name("sources.json").exists())

    def test_merge_same_project_and_uuid_across_sources(self):
        self.write_dsh(question="opaque-call-id")
        self.insert_wb(state="pending")
        with closing(sqlite3.connect(self.ag / "conversation_summaries.db")) as ag, ag:
            ag.execute("CREATE TABLE conversation_summaries(conversation_id,workspace_uris,last_modified_time,status)")
            ag.execute("INSERT INTO conversation_summaries VALUES(?,?,?,?)",
                       (QUESTION, json.dumps([Path(self.project).as_uri()]), self.now, "CASCADE_RUN_STATUS_RUNNING"))
        (self.claude / "projects" / "demo" / (QUESTION + ".jsonl")).write_text(json.dumps(
            dict(type="user", uuid=RUNNING, sessionId=QUESTION, timestamp=self.now,
                 cwd=self.project, message=dict(content=SECRET))), encoding="utf-8")
        bridge = self.start()
        snap = bridge.snapshot()
        self.assertNotIn(SECRET, json.dumps(snap))
        self.assertEqual(len(snap["projects"]), 2)
        shared = next(p for p in snap["projects"] if p["key"] == project_key(self.project))
        self.assertEqual(shared["count"], 5)
        self.assertEqual(shared["ages"], [dict(days=1, total=5, active=5)])
        self.assertEqual(len({a["id"] for a in snap["alerts"]}), 3)
        self.assertEqual(len({r["token"] for r in snap["rows"]}), 6)
        self.assertEqual(bridge.rows["antigravity:"+QUESTION]["status"], "运行中")
        self.assertEqual(bridge.rows["claudecode:"+QUESTION]["status"], "运行中")
        self.assertEqual(bridge.rows["workbuddy:"+QUESTION]["title"], "自定义")
        self.assertEqual(bridge.rows["workbuddy:"+QUESTION]["status"], "待确认")
        self.assertEqual(bridge.rows["dsh:session-"+QUESTION]["status"], "待回复")
        self.assertFalse(any("cwd" in r for r in self.monitor._cache))
        self.assertNotIn(SECRET, str(self.monitor.dsh.cache))
        self.assertNotIn("opaque-call-id", json.dumps(snap))
        bridge.command(dict(op="select", keys=[shared["key"]], max_days=3))
        self.assertEqual({r["provider"] for r in bridge.rows.values()}, set(PROVIDERS))
        self.assertEqual(len(bridge.rows), 5)
        self.assertEqual(load_sources(self.config), PROVIDERS)

    def test_retry_only_affects_codex_when_sources_share_a_session_id(self):
        self.write_dsh(RUNNING, opened=1)
        self.insert_wb(RUNNING, state="pending")
        with closing(sqlite3.connect(self.monitor.home / "logs_2.sqlite")) as logs:
            logs.execute("CREATE TABLE logs(id INTEGER PRIMARY KEY, thread_id, ts, target, feedback_log_body)")
            logs.execute("INSERT INTO logs VALUES(1,?,?,?,?)",
                         (RUNNING, self.now, "codex_core::responses_retry", "retrying response stream"))
            logs.commit()
        bridge = self.start()
        snapshot = bridge.snapshot()
        states = {r["provider"]: (r["status"], r["group"]) for r in snapshot["rows"]
                  if r["id"].endswith(RUNNING)}
        self.assertEqual(states, {"Codex": ("重连中", 2), "DSH": ("运行中", 2), "WorkBuddy": ("待确认", 1)})
        self.assertEqual({a["id"] for a in snapshot["alerts"]}, {QUESTION, "workbuddy:" + RUNNING})

    def test_side_chat_rollout_and_split_ack_are_scoped_to_codex(self):
        # All three clients have the same raw ID and project. Only Codex has
        # a parent and a newer turn in its rollout than in the history index.
        side = "33333333-3333-4333-8333-333333333333"
        self.write_dsh(side, question="dsh-call")
        self.insert_wb(side, state="pending")
        path = self.monitor.home / "sessions" / "side.jsonl"
        path.parent.mkdir()
        path.write_text(json.dumps(dict(type="session_meta", payload=dict(id=side))) + "\n", encoding="utf-8")

        def append(kind, stamp):
            when = datetime.fromtimestamp(stamp, timezone.utc).isoformat()
            payload = dict(type=kind, turn_id="side-turn", started_at=self.now - 3)
            with path.open("a", encoding="utf-8") as fp:
                fp.write(json.dumps(dict(type="event_msg", timestamp=when, payload=payload)) + "\n")

        with closing(sqlite3.connect(self.monitor.home / "state_5.sqlite")) as db, db:
            db.execute("ALTER TABLE threads ADD COLUMN attached_thread_parent_id")
            db.execute("INSERT INTO threads VALUES (?, 'Detail', NULL, ?, 'Codex Desktop', 'vscode', ?, 0, ?)",
                       (side, self.now, str(path), QUESTION))
        append("task_started", self.now - 3)
        bridge = self.start()
        self.assertEqual(bridge.rows[side]["source"], "会话日志")
        self.assertEqual(bridge.rows[side]["project_key"], project_key(self.project))
        append("task_complete", self.now)
        bridge.refresh()
        wd, dsh = "workbuddy:" + side, "dsh:session-" + side
        alerts = {a["id"]: a for a in bridge.snapshot()["alerts"]}
        self.assertEqual(set(alerts), {QUESTION, side, wd, dsh})
        with patch("pulse.sys.platform", "win32"), patch("os.startfile", create=True) as launch:
            packet = bridge.command(dict(op="open", split=True, **alerts[side]))
            self.assertEqual((packet["type"], packet["parent_id"]), ("side_chat", QUESTION))
            launch.assert_called_once_with("codex://threads/" + QUESTION)
            bridge.command(dict(op="side_opened", **alerts[side]))
            self.assertEqual({a["id"] for a in bridge.snapshot()["alerts"]}, {QUESTION, wd, dsh})
            with patch("pulse._side_details") as lookup:
                self.assertIsNone(bridge.command(dict(op="open", split=True, **alerts[wd])))
                launch.assert_called_with("workbuddy://chat/" + side)
                reply = bridge.command(dict(op="open", split=True, **alerts[dsh]))
                self.assertIn("主窗口", reply["text"])
                launch.assert_called_with("dsh://open")
                lookup.assert_not_called()

    def test_disabling_codex_invalidates_split_and_stale_clicks(self):
        self.insert_wb(state="pending")
        bridge = self.start(["Codex", "WorkBuddy"])
        alert = next(a for a in bridge.snapshot()["alerts"] if a["id"] == QUESTION)
        with patch.object(self.monitor, "open", return_value={"type": "side_chat"}) as launch:
            bridge.command(dict(op="open", split=True, **alert))
            self.assertIsNotNone(bridge.pending_side)
            bridge.command(dict(op="sources", sources=["WorkBuddy"]))
            self.assertIsNone(bridge.pending_side)
            bridge.command(dict(op="side_opened", **alert))
            self.assertTrue(bridge.command(dict(op="open", split=True, **alert))["error"])
            launch.assert_called_once()
        self.assertEqual([a["id"] for a in bridge.snapshot()["alerts"]], ["workbuddy:" + QUESTION])

    def test_offline_source_does_not_block_others_or_keep_disabled_rows(self):
        self.insert_wb(state="pending")
        self.monitor.home = self.home / "absent"
        bridge = self.start(["Codex", "WorkBuddy"])
        self.assertFalse(bridge.error)
        self.assertIn("Codex", bridge.snapshot()["warning"])
        alert, = bridge.snapshot()["alerts"]
        with patch.object(self.monitor, "_catalog") as codex, patch("pulse.workbuddy_sessions") as wb:
            self.monitor.dsh.storage = self.home / "absent"
            bridge.command(dict(op="sources", sources=["DSH"]))
            self.assertIn("DSH", bridge.error)
            self.assertFalse(bridge.rows or bridge.projects or bridge.alerts.items)
            self.assertTrue(bridge.command(dict(op="open", **alert))["error"])
            codex.assert_not_called()
            wb.assert_not_called()
        self.assertFalse(self.monitor.home.exists())

    def test_restart_and_invalid_or_failed_selection(self):
        self.write_dsh()
        save_selection(self.config, None, 14, True)
        bridge = self.start(["DSH"])
        for values in ([], None, "Codex", ["other"], ["Codex", {}]):
            self.assertTrue(bridge.command(dict(op="sources", sources=values))["error"])
        with patch("os.replace", side_effect=OSError(SECRET)):
            self.assertTrue(bridge.command(dict(op="sources", sources=["Codex"]))["error"])
        self.assertEqual(load_sources(self.config), ("DSH",))
        self.assertEqual(bridge.snapshot()["sources"], ["DSH"])
        bridge.command(dict(op="sources", sources=["WorkBuddy", "Codex"]))
        restored = Bridge(self.monitor, self.config)
        self.assertEqual(restored.snapshot()["sources"], ["Codex", "WorkBuddy"])
        self.assertEqual((restored.max_days, restored.keep_active), (14, True))
        self.config.with_name("sources.json").write_text("{}", encoding="utf-8")
        broken = Bridge(self.monitor, self.config)
        with patch.object(self.monitor, "snapshot") as scan:
            broken.refresh()
            scan.assert_not_called()
        self.assertTrue(broken.error)
        broken.command(dict(op="sources", sources=["DSH"]))
        self.assertFalse(broken.error)
        self.assertEqual(len(broken.rows), 1)

    def test_dsh_archived_blank_children_and_bad_records(self):
        path = self.write_dsh()
        self.write_dsh(RUNNING, child=True)
        self.write_dsh("33333333-2222-4444-8888-333333333333", blank=True)
        (self.cache / "44444444-2222-4444-8888-333333333333.json").write_text("{", encoding="utf-8")
        bridge = self.start(["DSH"])
        self.assertEqual(len(bridge.rows), 1)
        self.assertIn("DSH", bridge.snapshot()["warning"])
        self.assertFalse(bridge.alerts.items)
        (self.storage / "workspace.json").write_text(json.dumps(
            {"global": {"archivedSessionIds": [path.stem]}}), encoding="utf-8")
        bridge.refresh()
        self.assertFalse(bridge.rows)

    def test_dsh_legacy_index_and_events(self):
        path = self.write_dsh(opened=0)
        record = json.loads(path.read_text(encoding="utf-8"))["record"]
        self.cache.rename(self.cache.with_name("old"))
        def write():
            (self.storage / "session_projcache.json").write_text(json.dumps(
                {"tables": {"sessions": {path.stem: record}}}), encoding="utf-8")
        write()
        bridge = self.start(["DSH"])
        self.assertEqual(next(iter(bridge.rows.values()))["status"], "运行中")
        record["rows"]["turnBoundary"]["val"]["openTurnStartSeq"] = None
        write()
        bridge.refresh()
        alert, = bridge.snapshot()["alerts"]
        with patch("os.startfile", create=True) as launch, patch("sys.platform", "win32"):
            message = bridge.command(dict(op="open", **alert))
            self.assertFalse(message["error"])
            self.assertIn("主窗口", message["text"])
            launch.assert_called_once_with("dsh://open")
        self.assertEqual(bridge.snapshot()["alerts"], [alert])

    def test_workbuddy_conservative_states_filters_and_live_wal(self):
        self.insert_wb(state="working")
        self.insert_wb(RUNNING, state="active", cwd=str(self.home / "other"))
        self.insert_wb("bad?id=1")
        bridge = self.start(["WorkBuddy"])
        self.assertEqual([r["status"] for r in bridge.rows.values()], ["运行中", "待核实"])
        self.db.execute("UPDATE sessions SET status='completed' WHERE id=?", (QUESTION,))
        self.db.commit()
        bridge.refresh()
        alert, = bridge.snapshot()["alerts"]
        with patch("os.startfile", create=True) as launch, patch("sys.platform", "win32"):
            self.assertIsNone(bridge.command(dict(op="open", **alert)))
            launch.assert_called_once_with("workbuddy://chat/" + QUESTION)
        self.assertFalse(bridge.alerts.items)
        self.db.execute("UPDATE sessions SET status='archived' WHERE id=?", (RUNNING,))
        for field, value in (("deleted_at", 123), ("visibility", "hidden"),
                             ("is_background_automation", 1), ("transport", "cloud")):
            self.db.execute(f"UPDATE sessions SET {field}=? WHERE id=?", (value, QUESTION))
            self.db.commit()
            bridge.refresh()
            self.assertFalse(bridge.rows)
            self.db.execute(f"UPDATE sessions SET {field}=NULL WHERE id=?", (QUESTION,))

    def test_time_filter_and_stale_run(self):
        self.insert_wb(state="working", updated=self.now-200000)
        self.write_dsh()
        bridge = self.start(["DSH", "WorkBuddy"])
        self.assertEqual(bridge.rows["workbuddy:"+QUESTION]["status"], "待核实")
        bridge.command(dict(op="select", keys=None, max_days=1, keep_active=True))
        self.assertEqual(list(bridge.rows), ["dsh:session-"+QUESTION])
        self.assertEqual(bridge.projects[0]["count"], 2)

    def test_only_known_native_ids_can_launch(self):
        for provider, value in (("WorkBuddy", "workbuddy:"+QUESTION+"?test"),
                                ("Codex", "workbuddy:"+QUESTION), ("DSH", "dsh:../"+QUESTION)):
            with self.assertRaises(ValueError):
                require_known(value, [dict(id=value, provider=provider)])

    def test_sources_command_controls_observer_lifetime(self):
        save_sources(self.config, ["DSH"])
        stream = io.StringIO('{"op":"sources","sources":["Codex"],"ticket":"1"}\n'
                             '{"op":"sources","sources":["WorkBuddy"],"ticket":"2"}\n')
        sink = io.StringIO()
        with patch("pulse_rpc.available", return_value=True) as available, patch("pulse_rpc.Observer") as rpc:
            rpc.return_value.state = "连接"
            serve(self.monitor, self.config, stream, sink)
            available.assert_called_once()
            rpc.return_value.start.assert_called_once()
            rpc.return_value.close.assert_called_once()
        frames = [json.loads(line) for line in sink.getvalue().splitlines()]
        self.assertEqual([f["sources"] for f in frames], [["DSH"], ["Codex"], ["WorkBuddy"]])
        self.assertEqual([f.get("ticket") for f in frames], [None, "1", "2"])


if __name__ == "__main__":
    unittest.main()
