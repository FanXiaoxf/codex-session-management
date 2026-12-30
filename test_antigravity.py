"""Agent Manager tests using throwaway desktop summary indexes."""
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import time
import unittest
from unittest.mock import patch
from uuid import uuid4

from pulse import Monitor, require_known
from pulse_antigravity import AntigravityIndex, open_manager
from pulse_antigravity_demo import simulation
from pulse_bridge import Bridge
from pulse_projects import project_key
from pulse_sources import load_sources, save_sources


PRIVATE = "private message preview"


class AgentManager(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.root = self.home / ".gemini/antigravity"
        self.root.mkdir(parents=True)
        self.prefs = self.home / "Puppy/projects.json"
        save_sources(self.prefs, ["Antigravity"])
        self.monitor = Monitor(self.home/".codex", antigravity_home=self.root)
        self.bridge = Bridge(self.monitor, self.prefs)
        self.path = self.root / "conversation_summaries.db"
        self.db = self.enterContext(closing(sqlite3.connect(self.path)))
        self.db.execute("PRAGMA journal_mode=wal")
        self.db.execute("""CREATE TABLE conversation_summaries(
            conversation_id TEXT PRIMARY KEY, title TEXT, preview TEXT, step_count INT,
            last_modified_time DATETIME, workspace_uris TEXT, status TEXT,
            app_data_dir TEXT, parent_conversation_id TEXT, nesting_depth INT,
            last_user_input_time DATETIME, last_user_input_step_index INT,
            project_id TEXT, killed NUMERIC, not_fully_idle NUMERIC, raw_summary BLOB)""")
        self.db.execute("CREATE TABLE conversation_parents(conversation_id TEXT, parent_id TEXT)")
        self.db.execute("CREATE TABLE conversations_fts(conversation_id TEXT, chunk_index INT, archived INT)")
        self.now = time.time()
        self.cwd = self.home / "项目 #1"

    def insert(self, **changes):
        data = dict(conversation_id=str(uuid4()), title="测试会话", step_count=5,
                    last_modified_time=self.now, last_user_input_time=self.now-60,
                    workspace_uris=json.dumps([self.cwd.as_uri()]), status="CASCADE_RUN_STATUS_RUNNING",
                    app_data_dir="antigravity", preview=PRIVATE, raw_summary=PRIVATE.encode())
        data.update(changes)
        self.db.execute("INSERT INTO conversation_summaries (" + ",".join(data) + ") VALUES (" +
                        ",".join("?" for _ in data) + ")", list(data.values()))
        self.db.commit()
        return data["conversation_id"]

    def update(self, tid, **values):
        self.db.execute("UPDATE conversation_summaries SET " + ",".join(k+"=?" for k in values) +
                        " WHERE conversation_id=?", [*values.values(),tid])
        self.db.commit()

    def refresh(self):
        self.bridge.refresh()
        frame = self.bridge.snapshot()
        self.assertFalse(frame["error"])
        self.assertNotIn(PRIVATE, json.dumps(frame))
        self.assertNotIn(PRIVATE, str(self.monitor._cache))
        return frame

    def test_project_paths_and_rolling_time(self):
        tid = self.insert()
        self.insert(last_modified_time="2020-01-01 00:00:00.123456789+00:00",
                    last_user_input_time="0001-01-01 00:00:00+00:00", status="CASCADE_RUN_STATUS_IDLE",
                    workspace_uris='["file:///c%3A/Code/Tool%20A"]')
        frame = self.refresh()
        self.assertEqual(frame["sources"], ["Antigravity"])
        self.assertEqual(frame["source_counts"], {"Antigravity": 2})
        row = self.bridge.rows["antigravity:"+tid]
        self.assertEqual((row["source"], row["project_key"]), ("Agent Manager",project_key(self.cwd)))
        self.assertNotIn("cwd", row)
        old = frame["rows"][1]
        self.assertEqual(old["project_key"], project_key(r"C:\Code\Tool A"))
        self.assertEqual(old["updated"], 1577836800)
        self.bridge.command(dict(op="select", keys=None, max_days=1))
        self.assertEqual(list(self.bridge.rows), ["antigravity:"+tid])
        self.bridge.command(dict(op="select", keys=[old["project_key"]], max_days=0))
        self.assertEqual(list(self.bridge.rows), [old["id"]])
        self.assertEqual(load_sources(self.prefs), ("Antigravity",))

    def test_live_turn_and_alert_identity(self):
        tid = self.insert()
        self.assertFalse(self.refresh()["alerts"])
        self.update(tid,status="CASCADE_RUN_STATUS_WAITING_FOR_USER")
        frame = self.refresh()
        self.assertEqual(frame["rows"][0]["status"], "待确认")
        click = dict(op="dismiss", **frame["alerts"][0])
        self.assertIsNone(self.bridge.command(click))
        self.update(tid,title="已重命名",last_modified_time=self.now+2)
        self.assertFalse(self.refresh()["alerts"])
        self.update(tid,step_count=8)
        second = self.refresh()["alerts"][0]
        self.assertNotEqual(second["token"], click["token"])
        self.assertTrue(self.bridge.command(click)["error"])
        self.update(tid,status="CASCADE_RUN_STATUS_IDLE")
        frame = self.refresh()
        self.assertEqual(frame["rows"][0]["status"], "本轮结束")
        self.assertEqual(len(frame["alerts"]),1)
        self.update(tid,killed=1)
        self.assertEqual(self.refresh()["rows"][0]["status"], "已中断")

    def test_only_desktop_main_conversations(self):
        self.insert(parent_conversation_id=str(uuid4()))
        self.insert(nesting_depth=1)
        self.insert(app_data_dir="antigravity-cli")
        self.insert(app_data_dir="antigravity-ide")
        self.insert(conversation_id="bad-id?prompt=test")
        self.insert(step_count=0)
        self.db.execute("INSERT INTO conversations_fts VALUES (?, -1, 1)",(self.insert(),))
        self.db.execute("INSERT INTO conversation_parents VALUES (?, ?)",(self.insert(),str(uuid4())))
        self.db.commit()
        visible = self.insert(title="", workspace_uris="[]", project_id="outside-of-project")
        rows = self.refresh()["rows"]
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]["title"], "会话 "+visible[-6:])

    def test_fts_archive_flags_and_optional_parent_columns(self):
        self.db.execute("DROP TABLE conversation_parents")
        self.db.execute("CREATE TABLE conversation_parents(conversation_id TEXT)")
        self.db.execute("DROP TABLE conversations_fts")
        try:
            self.db.execute("""CREATE VIRTUAL TABLE conversations_fts USING fts5(
                conversation_id UNINDEXED, chunk_index UNINDEXED, archived UNINDEXED, user_body)""")
        except sqlite3.OperationalError as error:
            if "no such module: fts5" in str(error):
                self.skipTest("SQLite without FTS5")
            raise
        visible = self.insert()
        self.db.executemany("INSERT INTO conversations_fts VALUES (?,?,?,?)", [
            (self.insert(), "-1", "1", PRIVATE), (self.insert(), -1, 1, PRIVATE),
            (visible, "-1", "0", PRIVATE), (visible, 0, 1, PRIVATE)])
        self.db.commit()
        row, = self.refresh()["rows"]
        self.assertEqual(row["id"], "antigravity:"+visible)

    def test_metadata_title_project_and_archive(self):
        pid = str(uuid4())
        path = self.root.parent / "config/projects" / (pid+".json")
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({"projectResources":{"resources":[{"gitFolder":{"folderUri":self.cwd.as_uri()}}]}}))
        tid = self.insert(workspace_uris="[]", project_id=pid)
        note = self.root/"annotations"/(tid+".pbtxt")
        note.parent.mkdir()
        note.write_text('title: "测试 \\"标题\\""\n', encoding="utf-8")
        row, = self.refresh()["rows"]
        self.assertEqual((row["title"], row["project_key"]), ('测试 "标题"',project_key(self.cwd)))
        note.write_text("archived: true\n",encoding="utf-8")
        self.assertFalse(self.refresh()["rows"])

    def test_uncertain_status_stale_and_unknown_fields(self):
        self.insert(status="SOMETHING_NEW", workspace_uris="[invalid", project_id="../bad")
        self.insert(status="IDLE",not_fully_idle=True)
        self.insert(status="WAITING_FOR_USER",last_modified_time=self.now-2400,last_user_input_time=self.now-2500)
        self.insert(status="CASCADE_RUN_STATUS_FAILED")
        frame = self.refresh()
        self.assertEqual(sorted(r["status"] for r in frame["rows"]), sorted(["待核实"]*3+["失败"]))
        self.assertFalse(frame["alerts"])
        self.assertTrue(frame["warning"])

    def test_only_open_known_visible_records_and_keep_alert(self):
        tid = self.insert(status="WAITING_FOR_USER")
        alert, = self.refresh()["alerts"]
        with patch("pulse.open_manager", return_value="按 Ctrl+K 搜索会话") as launch:
            result = self.bridge.command(dict(op="open", **alert))
            self.assertIn("Ctrl+K", result["text"])
            self.assertEqual(self.bridge.snapshot()["alerts"], [alert])
            launch.assert_called_once_with()
            with self.assertRaises(ValueError):
                self.monitor.open("antigravity:"+tid+"?bad")
            with self.assertRaises(ValueError):
                require_known("antigravity:"+tid, [dict(id="antigravity:"+tid,provider="DSH")])
            self.update(tid,status="IDLE")
            self.assertTrue(self.bridge.command(dict(op="open", **alert))["error"])
            message = self.bridge.command(dict(op="sources", sources=["Codex"]))
            self.assertIsNone(message)
            with self.assertRaises(ValueError):
                self.monitor.open("antigravity:"+tid)
            self.assertEqual(launch.call_count,1)

    def test_legacy_files_and_missing_source(self):
        root = self.home/"legacy"
        with patch.dict(os.environ, ANTIGRAVITY_HOME=str(root)):
            idx = AntigravityIndex()
        with self.assertRaises(FileNotFoundError):
            idx.read(self.now)
        self.assertFalse(root.exists())
        folder = root/"conversations"
        folder.mkdir(parents=True)
        tid = str(uuid4())
        (folder/(tid+".pb")).write_text(PRIVATE)
        (folder/(tid+".db")).write_text(PRIVATE)
        (folder/"invalid.pb").write_text(PRIVATE)
        rows, warning = idx.read(self.now)
        self.assertEqual(len(rows),1)
        self.assertTrue(warning)
        self.assertNotIn(PRIVATE, str(rows))
        self.assertEqual(rows[0]["status"],"待核实")

    def test_platform_launch_never_sends_a_prompt(self):
        with (patch("sys.platform","win32"),patch.dict(os.environ,LOCALAPPDATA=str(self.home),ProgramFiles=""),
              patch("os.startfile",create=True) as start):
            open_manager()
            start.assert_called_once_with("antigravity://")
            exe = self.home/"Programs/Antigravity/Antigravity.exe"
            exe.parent.mkdir(parents=True)
            exe.touch()
            open_manager()
            start.assert_called_with(str(exe))
        with patch("sys.platform","darwin"), patch("subprocess.run") as run:
            self.assertIn("⌘K", open_manager())
            self.assertEqual(run.call_args.args[0], ["/usr/bin/open", "-a", "Antigravity"])

    def test_offline_demo(self):
        with simulation() as (monitor, prefs), patch("pulse.open_manager") as launch:
            bridge = Bridge(monitor,prefs)
            bridge.refresh()
            self.assertEqual(len(bridge.rows),3)
            tid = next(k for k,v in bridge.rows.items() if v["status"]=="待确认")
            for expected in ("运行中","本轮结束","待确认"):
                click = dict(op="open",id=tid,token=bridge.rows[tid]["token"])
                self.assertIsNone(bridge.command(click))
                self.assertEqual(bridge.rows[tid]["status"],expected)
            self.assertTrue(bridge.command(dict(op="sources",sources=["Codex"]))["error"])
            launch.assert_not_called()
        self.assertFalse(prefs.parent.parent.exists())
