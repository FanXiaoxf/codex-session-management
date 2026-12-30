"""Claude Code main session, incremental indexing and local launch tests."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch

from pulse import Monitor
from pulse_bridge import Bridge
from pulse_claude import ClaudeIndex, open_claude
from pulse_projects import project_key
from pulse_sources import save_sources


TID = "12345678-1234-1234-1234-123456789abc"
TURN = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
KEY = "claudecode:" + TID
SECRET = "private text and tool arguments"


class ClaudeSessions(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.project = self.home / "项目 & tests"
        self.project.mkdir()
        self.path = self.home / "projects/demo" / (TID + ".jsonl")
        self.path.parent.mkdir(parents=True)
        self.preferences = self.home / "prefs/projects.json"
        save_sources(self.preferences, ["Claude Code"])
        self.monitor = Monitor(claude_home=self.home)
        self.bridge = Bridge(self.monitor, self.preferences)

    def append(self, *records):
        with self.path.open("ab") as stream:
            for record in records:
                stream.write(json.dumps(record).encode() + b"\n")

    def user(self, content=SECRET, **fields):
        return dict(type="user", message=dict(content=content), sessionId=TID, cwd=str(self.project),
                    uuid=TURN, timestamp=time.time(), **fields)

    def answer(self, reason="end_turn", blocks=None, **fields):
        return dict(type="assistant", sessionId=TID, timestamp=time.time(),
                    message=dict(content=blocks or [dict(type="text", text=SECRET)], stop_reason=reason), **fields)

    def current(self):
        self.bridge.refresh()
        packet = self.bridge.snapshot()
        self.assertFalse(packet["error"])
        self.assertNotIn(SECRET, json.dumps(packet))
        self.assertNotIn(SECRET, repr(self.monitor.claude.cache))
        self.assertEqual(len(packet["rows"]), 1)
        return packet["rows"][0]

    def test_main_sessions_metadata_and_time_filter(self):
        self.append(self.user(entrypoint="claude-vscode") | dict(timestamp="2020-01-01T00:00:00Z"),
                    self.answer(cwd=str(self.home)) | dict(timestamp="2020-01-02T08:00:00+08:00"),
                    dict(type="custom-title", customTitle="自定义"), dict(type="ai-title", aiTitle="自动"),
                    self.user(isCompactSummary=True), self.user(isMeta=True), self.user(isSidechain=True),
                    self.user("<local-command-stdout>test"), self.user("<command-name>/clear"),
                    self.user() | dict(sessionId=TURN), dict(type="last-prompt", lastPrompt=SECRET))
        self.path.with_name("agent-other.jsonl").write_bytes(self.path.read_bytes())
        nested = self.path.parent / TID / "subagents"
        nested.mkdir(parents=True)
        (nested / (TURN + ".jsonl")).write_text(json.dumps(self.user() | dict(sessionId=TURN)))
        self.path.with_name(TURN + ".jsonl").write_text(json.dumps(self.user(isSidechain=True) | dict(sessionId=TURN)))
        with patch.dict(os.environ, CLAUDE_CONFIG_DIR=str(self.home)):
            self.assertEqual(ClaudeIndex().root, self.home / "projects")
        row = self.current()
        self.assertEqual((row["title"], row["status"], row["updated"]), ("自定义", "本轮结束", 1577923200))
        self.assertEqual((row["id"], row["project_key"], row["source"]), (KEY, project_key(self.project), "VS Code"))
        self.assertNotIn("cwd", row)
        self.assertFalse(self.bridge.snapshot()["alerts"])
        self.bridge.command(dict(op="select", keys=None, max_days=1))
        self.assertFalse(self.bridge.rows)
        self.assertEqual(self.bridge.snapshot()["source_counts"], {"Claude Code": 1})
        self.bridge.command(dict(op="select", keys=None, max_days=0))
        self.assertIn(KEY, self.bridge.rows)
        self.bridge.command(dict(op="select", keys=[project_key(self.home)]))
        self.assertFalse(self.bridge.snapshot()["source_counts"])
        with self.assertRaises(ValueError):
            self.monitor.open(KEY)

    def test_follow_appends_partial_line_corruption_reset_and_deletion(self):
        self.append(self.user())
        self.assertEqual(self.current()["status"], "运行中")
        with patch("pulse_claude.json.loads", side_effect=AssertionError("unchanged file was parsed")):
            self.current()
        data = json.dumps(self.answer()).encode()
        with self.path.open("ab") as stream:
            stream.write(b"{bad json}\n" + data[:50])
            stream.flush()
            self.assertEqual(self.current()["status"], "运行中")
            stream.write(data[50:])
            stream.flush()
            self.assertEqual(self.current()["status"], "本轮结束")
        self.assertEqual(len(self.bridge.snapshot()["alerts"]), 1)
        self.path.write_text(json.dumps(self.user("[Request interrupted by user]")))
        self.assertEqual(self.current()["status"], "已中断")
        self.path.write_text(json.dumps(self.user(SECRET * 50)) + "\n" + json.dumps(self.answer()))
        self.assertEqual(self.current()["status"], "本轮结束")
        self.path.unlink()
        self.assertEqual(self.monitor.snapshot(), [])
        self.assertFalse(self.monitor.claude.cache)

    def test_questions_stable_turn_and_completion_alert(self):
        self.append(self.user([dict(type="text", text=SECRET)]))
        self.current()
        for name, status in (("AskUserQuestion", "待回复"), ("ExitPlanMode", "待确认"), ("Read", "运行中")):
            call = "toolu_" + name
            self.append(self.answer("tool_use", [dict(type="tool_use", id=call, name=name, input=SECRET)]))
            row = self.current()
            self.assertEqual(row["status"], status)
            self.assertEqual(bool(self.bridge.snapshot()["alerts"]), name != "Read")
            self.assertNotIn(call, json.dumps(self.bridge.snapshot()))
            self.append(dict(type="ai-title", aiTitle="标题"))
            self.assertEqual(self.current()["token"], row["token"])
            self.append(self.user([dict(type="tool_result", tool_use_id=call, content=SECRET)]) | dict(uuid=TID))
            self.assertEqual(self.current()["status"], "运行中")
            self.assertEqual(self.monitor._cache[0]["turn"], TURN)
            self.assertFalse(self.bridge.snapshot()["alerts"])
        self.append(self.answer())
        self.assertEqual(self.current()["status"], "本轮结束")
        self.assertEqual(self.bridge.snapshot()["alerts"][0]["id"], KEY)
        self.append(self.user(), self.answer(isApiErrorMessage=True))
        self.assertEqual(self.current()["status"], "失败")

    def test_stale_activity_is_not_a_live_request(self):
        old = {"timestamp": time.time() - 1900}
        self.append(self.user() | old)
        self.assertEqual(self.current()["status"], "待核实")
        self.append(self.answer("tool_use", [dict(type="tool_use", name="AskUserQuestion", id="id")]) | old)
        self.assertEqual(self.current()["status"], "待核实")
        self.assertFalse(self.bridge.snapshot()["alerts"])

    def test_open_requires_current_row_and_enabled_source(self):
        self.append(self.user(entrypoint="claude-vscode"))
        row = self.current()
        command = dict(op="open", id=KEY, token=row["token"])
        with patch("pulse.open_claude") as launch:
            self.assertIsNone(self.bridge.command(command))
            launch.assert_called_once_with(TID, str(self.project), True, None)
            launch.reset_mock()
            self.append(self.answer())
            self.assertTrue(self.bridge.command(command)["error"])
            self.bridge.command(dict(op="sources", sources=["DSH"]))
            with self.assertRaises(ValueError):
                self.monitor.open(KEY)
            launch.assert_not_called()

    def test_windows_uri_and_cli_fallback(self):
        cwd = str(self.project)
        with (patch("pulse_claude.sys.platform", "win32"),
              patch("pulse_claude._has_extension", return_value=True),
              patch("pulse_claude._executable", return_value="claude.exe"),
              patch("os.startfile", create=True) as start, patch("subprocess.Popen") as launch,
              patch("subprocess.CREATE_NEW_CONSOLE", 16, create=True)):
            open_claude(TID, cwd, True)
            start.assert_called_once_with("vscode://anthropic.claude-code/open?session=" + TID)
            launch.assert_not_called()
            start.side_effect = OSError()
            open_claude(TID, cwd, True)
            launch.assert_called_once_with(["claude.exe", "--resume", TID], cwd=cwd, creationflags=16)
            with self.assertRaises(ValueError):
                open_claude(TID + "&prompt=test", cwd, True)
            with self.assertRaises(FileNotFoundError):
                open_claude(TID, str(self.project / "missing"), False)

    def test_mac_terminal_arguments_are_data(self):
        cwd = str(self.project)
        with (patch("pulse_claude.sys.platform", "darwin"), patch("subprocess.run") as run,
              patch("pulse_claude._executable", return_value="/bin/claude"),
              patch.dict(os.environ, CLAUDE_CONFIG_DIR=str(self.home))):
            open_claude(TID, cwd, False)
            args = run.call_args.args[0]
            self.assertEqual(args[3:], [cwd, "/bin/claude", TID, str(self.home)])
            self.assertNotIn(cwd, args[2])
            self.assertEqual(run.call_args.kwargs["stdin"], subprocess.DEVNULL)
