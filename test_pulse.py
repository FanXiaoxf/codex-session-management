"""All unit tests use synthetic databases and thread IDs. No real desktop commands."""
import sqlite3
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from pulse import Monitor, Signals, classify, require_known, readonly, ReviewCounter
from pulse_rpc import sample
from pulse_display import group as _group
from pulse_projects import project_key

TID = "11111111-2222-3333-4444-555555555555"
OTHER = "aaaa1111-2222-3333-4444-555555555555"


def status(flags, kind="active"):
    return {"method":"thread/status/changed", "params":{"threadId":TID,
            "status":{"type":kind, "activeFlags":flags}}}


class Cases(unittest.TestCase):
    def test_groups(self):
        self.assertEqual([_group(dict(status=x)) for x in
            ("待审批","待回复","失败","运行中","重连中","本轮结束","已中断","待核实")], [1,1,1,2,2,3,3,0])

    def test_flags(self):
        s = Signals()
        s.feed(status(["waitingOnApproval","waitingOnUserInput"]))
        self.assertEqual(s.current(TID)[0],"待审批")
        self.assertIsNone(s.current(OTHER))
        s.feed(status(["waitingOnUserInput"]))
        self.assertEqual(s.current(TID)[0],"待回复")
        s.feed(status([], "idle"))
        self.assertIsNone(s.current(TID))

    def test_parallel(self):
        s=Signals()
        for i in (6,7):
            s.feed({"id":i,"method":"item/commandExecution/requestApproval","params":{"threadId":TID}})
        for i in (6,6,7):
            self.assertEqual(s.current(TID)[0],"待审批")
            s.feed({"method":"serverRequest/resolved","params":{"threadId":TID,"requestId":i}})
        self.assertIsNone(s.current(TID))

    def test_auto_never_implies_manual(self):
        s=Signals()
        for name in ("item/autoApprovalReview/started","item/autoApprovalReview/completed"):
            s.feed({"method":name,"params":{"threadId":TID}})
        self.assertIsNone(s.current(TID))

    def test_stale_and_terminal(self):
        s=Signals()
        with patch("pulse.time.monotonic",return_value=10):
            s.feed(status(["waitingOnApproval"]))
        with patch("pulse.time.monotonic",return_value=25):
            self.assertIsNone(s.current(TID))
        s.feed(status(["waitingOnApproval"]))
        s.feed({"method":"turn/completed","params":{"threadId":TID}})
        self.assertIsNone(s.current(TID))
        self.assertEqual(classify(None,dict(status="inProgress"),10,800)[0],"待核实")
        self.assertEqual(classify(None,None,10,800)[0],"未知")

    def test_jump_restrictions(self):
        rows = [{"id":TID},{"id":OTHER,"openable":False}]
        self.assertEqual(require_known(TID,rows),"codex://threads/"+TID)
        for bad in ("new","https://example.invalid",TID+"?a=1",TID+"\n",OTHER,None):
            with self.assertRaises(ValueError):
                require_known(bad,rows)

    def test_observer_skips_empty_targets(self):
        def call(method, params):
            self.fail(f"Unexpected RPC with no targets: {method}")

        self.assertEqual(sample(call, [], Signals()), set())

    def test_observer_stops_when_all_targets_are_loaded(self):
        methods = []
        def call(method, params):
            methods.append(method)
            if method == "thread/loaded/list":
                self.assertIsNone(params["cursor"])
                return {"data": [OTHER, TID], "nextCursor": "unneeded"}
            self.assertEqual(method, "thread/read")
            self.assertEqual(params, {"threadId": TID, "includeTurns": False})
            return {"thread": {"id": TID, "status": {"type": "active"}}}

        self.assertEqual(sample(call, [TID], Signals()), {TID})
        self.assertEqual(methods, ["thread/loaded/list", "thread/read"])

    def test_observer_keeps_paging_until_every_target_is_found(self):
        cursors = []
        def call(method, params):
            if method == "thread/loaded/list":
                cursors.append(params["cursor"])
                if params["cursor"] is None:
                    return {"data": [OTHER], "nextCursor": "second"}
                return {"data": [TID], "nextCursor": "unneeded"}
            return {"thread": {"id": params["threadId"], "status": {"type": "active"}}}

        self.assertEqual(sample(call, [OTHER, TID], Signals()), {OTHER, TID})
        self.assertEqual(cursors, [None, "second"])

    def test_observer(self):
        s=Signals()
        methods=[]
        def call(method,p):
            methods.append(method)
            if method=="thread/loaded/list":
                return {"data":[OTHER],"nextCursor":"x"} if not p["cursor"] else {"data":[TID]}
            self.assertEqual(p,{"threadId":TID,"includeTurns":False})
            return {"thread":{"id":TID,"status":{"type":"active","activeFlags":["waitingOnApproval"]}}}
        self.assertEqual(sample(call,[TID],s),{TID})
        self.assertEqual(methods,["thread/loaded/list","thread/loaded/list","thread/read"])
        self.assertEqual(s.current(TID)[0],"待审批")

    def test_live_wal(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            (root/"sqlite").mkdir()
            dbs=[]
            def setup(name,sql):
                c=sqlite3.connect(root/name)
                dbs.append(c)
                c.execute("PRAGMA journal_mode=WAL")
                c.executescript(sql)
                return c
            try:
                setup("sqlite/codex.db",f"""
                    CREATE TABLE local_thread_catalog(thread_id,display_title,cwd,source_updated_at,
                        host_id,source_kind,originator);
                    INSERT INTO local_thread_catalog VALUES('{TID}','A','/proj',0,'local','vscode',NULL);
                    INSERT INTO local_thread_catalog VALUES('{OTHER}','B','/proj',0,'other','vscode',NULL);
                    CREATE TABLE active_chat_turns(thread_id,observed_at_ms);""")
                setup("state_5.sqlite",f"""
                    CREATE TABLE threads(id,name,cwd,updated_at,originator,source,rollout_path,archived);
                    INSERT INTO threads VALUES('{TID}','A','/proj',1,NULL,'vscode','',0);
                    INSERT INTO threads VALUES('{OTHER}','B','/proj',1,NULL,'vscode','',0);""")
                h=setup("thread_history_1.sqlite",f"""
                    CREATE TABLE thread_turns(thread_id,turn_id,rollout_ordinal,status,started_at,completed_at);
                    INSERT INTO thread_turns VALUES('{TID}','a',1,'completed',5,8);""")
                logs=setup("logs_2.sqlite","CREATE TABLE logs(id INTEGER PRIMARY KEY,ts,target,feedback_log_body)")
                mon=Monitor(root)
                rows=mon.snapshot()
                self.assertEqual([x["id"] for x in rows],[TID])
                self.assertEqual(rows[0]["status"],"本轮结束")
                h.execute("INSERT INTO thread_turns VALUES(?, 'b', 2, 'inProgress',strftime('%s','now')+0,NULL)",(TID,))
                h.commit()
                self.assertEqual(mon.snapshot()[0]["status"],"运行中")
                logs.execute("INSERT INTO logs VALUES(1,0,'codex_app_server::outgoing_message',?)",
                    ("app-server event: "+ReviewCounter.events[0]+" targeted_connections=1",))
                logs.commit()
                self.assertEqual(mon.snapshot()[0]["status"],"运行中")
                self.assertEqual(len(mon.event_log),1)
                mon.signals.feed(status(["waitingOnApproval"]))
                self.assertEqual(mon.snapshot()[0]["status"],"待审批")
                with patch("pulse.sys", platform="win32"), patch("pulse.os.startfile",create=True) as launch:
                    mon.open(TID)
                    launch.assert_called_once_with("codex://threads/"+TID)
                self.assertEqual(mon.snapshot()[0]["status"],"待审批")
                self.assertFalse(mon.event_log)
                for state,label in (("interrupted","已中断"),("failed","失败"),("completed","本轮结束")):
                    h.execute("UPDATE thread_turns SET status=? WHERE turn_id='b'",(state,))
                    h.commit()
                    self.assertEqual(mon.snapshot()[0]["status"],label)
                ro=readonly(root/"thread_history_1.sqlite")
                with self.assertRaises(sqlite3.OperationalError):
                    ro.execute("DELETE FROM thread_turns")
                ro.close()
            finally:
                for c in dbs:
                    c.close()


class Reconnect(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        (self.root / "sqlite").mkdir()
        self.monitor = Monitor(self.root)
        clock = patch("pulse.time.time", return_value=2000)
        self.now = clock.start()
        self.addCleanup(clock.stop)

        def setup(name, sql):
            db = sqlite3.connect(self.root / name, isolation_level=None)
            self.addCleanup(db.close)
            db.executescript(sql)
            return db

        setup("sqlite/codex.db", f"""
            CREATE TABLE local_thread_catalog(thread_id, display_title, cwd, host_id, source_kind, originator);
            INSERT INTO local_thread_catalog VALUES('{TID}', 'A', '/a', 'local', 'vscode', NULL);
            CREATE TABLE active_chat_turns(thread_id, observed_at_ms);
        """)
        self.state = setup("state_5.sqlite", f"""
            CREATE TABLE threads(id, name, cwd, updated_at, originator, source, rollout_path, archived);
            INSERT INTO threads VALUES('{TID}', 'A', '/a', 1000, NULL, 'vscode', NULL, 0);
        """)
        self.history = setup("thread_history_1.sqlite", f"""
            CREATE TABLE thread_turns(thread_id, turn_id, rollout_ordinal, status, started_at, completed_at);
            INSERT INTO thread_turns VALUES('{TID}', 'current', 2, 'inProgress', 1000, NULL);
            CREATE TABLE thread_items(thread_id, turn_id, rollout_ordinal, item_type, item_id,
                item_json, created_at_ms, started_at_ms, completed_at_ms);
        """)
        self.logs = setup("logs_2.sqlite", """
            PRAGMA journal_mode=WAL;
            CREATE TABLE logs(id INTEGER PRIMARY KEY, thread_id, ts, ts_nanos, target, feedback_log_body);
            CREATE INDEX idx_logs_thread_id_ts ON logs(thread_id, ts, ts_nanos, id);
        """)

    def event(self, stamp=1980, tid=TID, body="retrying response stream", nanos=0,
              target="codex_core::responses_retry"):
        self.logs.execute("INSERT INTO logs VALUES(NULL,?,?,?,?,?)",
                          (tid, stamp, nanos, target, "private-log " + body))

    def check(self, name):
        row, = self.monitor.snapshot({project_key("/a")})
        self.assertEqual(row["status"], name)
        self.assertNotIn("private-log", repr(row))
        return row

    def test_stale_current_turn_retries_then_expires(self):
        self.assertIn("90 秒", self.check("待核实")["evidence"])
        self.event()
        row = self.check("重连中")
        self.assertFalse(row["pending"])
        self.assertEqual(row["updated"], 1980)
        self.now.return_value = 2071
        self.check("待核实")
        self.event(2070)
        self.check("重连中")

    def test_retry_scope_and_failure(self):
        self.event(tid=OTHER)
        self.event(target="codex_core::session::startup_prewarm")
        self.event(body="retrying unrelated operation")
        self.event(stamp=2001)
        self.check("待核实")
        self.event(stamp=1990, nanos=200000000, body="request failed")
        self.event(stamp=1990, nanos=100000000)
        self.check("待核实")
        self.event(stamp=1991)
        self.check("重连中")
        self.history.execute("UPDATE thread_turns SET started_at=1992")
        self.check("运行中")
        self.event(stamp=1995)
        self.check("重连中")
        self.history.execute("UPDATE thread_turns SET status='failed', completed_at=1999")
        self.check("失败")

    def test_no_log_lookup_outside_selected_desktop_turns(self):
        self.event()
        self.event(tid=OTHER)
        self.monitor.workers = True
        self.state.execute("INSERT INTO threads VALUES(?, 'B', '/b', 1000, NULL, 'subagent', NULL, 0)",
                           (OTHER,))
        self.history.execute("INSERT INTO thread_turns VALUES(?, 'b', 1, 'inProgress', 1000, NULL)",
                             (OTHER,))
        with patch("pulse.readonly", wraps=readonly) as opened:
            worker, = self.monitor.snapshot({project_key("/b")})
            self.assertEqual(worker["status"], "待核实")
            self.assertNotIn("logs_2.sqlite", [call.args[0].name for call in opened.call_args_list])
        self.check("重连中")

    def test_retry_ends_on_actual_progress_not_metadata_update(self):
        self.event()
        self.state.execute("UPDATE threads SET updated_at=1995")
        self.history.execute("""INSERT INTO thread_items(thread_id,turn_id,completed_at_ms)
                                VALUES(?, 'old', 1999000)""", (TID,))
        self.check("重连中")
        self.history.execute("UPDATE thread_items SET turn_id='current'")
        self.check("运行中")

    def test_progress_remains_recent_after_retry_expires(self):
        self.event(stamp=1980)
        self.history.execute("""INSERT INTO thread_items(thread_id,turn_id,completed_at_ms)
                                VALUES(?, 'current', 1999000)""", (TID,))
        self.assertEqual(self.check("运行中")["updated"], 1999)
        self.now.return_value = 2071
        self.assertEqual(self.check("运行中")["updated"], 1999)
        self.now.return_value = 2090
        self.check("待核实")

    def test_future_fraction_does_not_hide_previous_retry(self):
        self.event(stamp=1980)
        self.event(stamp=2000, nanos=900000000, body="request failed")
        self.now.return_value = 2000.5
        self.assertEqual(self.check("重连中")["updated"], 1980)
        self.now.return_value = 2001
        self.check("待核实")

    def test_future_item_does_not_hide_valid_progress_in_same_column(self):
        self.event(stamp=1980)
        self.history.executemany("""INSERT INTO thread_items(thread_id,turn_id,created_at_ms)
                                    VALUES(?, 'current', ?)""", [(TID, 1999000), (TID, 2001000)])
        self.assertEqual(self.check("运行中")["updated"], 1999)

    def test_live_and_pending_priorities(self):
        signals = self.monitor.signals
        signals.feed(status([], "systemError"))
        self.check("待核实")
        self.event()
        self.check("重连中")
        signals.feed(status([]))
        self.check("重连中")
        signals.feed(status(["waitingOnApproval"]))
        self.check("待审批")
        signals.feed(status(["waitingOnUserInput"]))
        self.check("待回复")
        signals.clear()
        self.history.execute("""INSERT INTO thread_items VALUES(?, 'current', 1, 'agentMessage', 'a',
            '{"delivery":"async","questions":[{"title":"test"}]}', 1900000, NULL, NULL)""", (TID,))
        self.check("待回复")

    def test_older_or_missing_log_schema(self):
        self.logs.executescript("""
            DROP TABLE logs;
            CREATE TABLE logs(id INTEGER PRIMARY KEY, thread_id, ts, target, feedback_log_body);
            INSERT INTO logs VALUES(1, '%s', 1980, 'codex_core::responses_retry', 'retrying response stream');
        """ % TID)
        self.check("重连中")
        self.logs.execute("DROP TABLE logs")
        self.check("待核实")
        self.logs.execute("CREATE TABLE logs(id INTEGER PRIMARY KEY, ts)")
        self.check("待核实")


if __name__=="__main__":
    unittest.main()
