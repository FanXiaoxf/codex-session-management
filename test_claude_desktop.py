"""Isolated Claude Desktop Code index and transcript integration checks."""
import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from pulse import Monitor
from pulse_bridge import Bridge
from pulse_claude import ClaudeIndex, open_claude
from pulse_claude_demo import simulation
from pulse_projects import project_key
from pulse_sources import save_sources


def uid(n):
    return f"60000000-1111-4222-8333-{n:012d}"


def local(n):
    return "local_" + uid(100 + n)


def key(n):
    return "claudecode:" + uid(n)


def desktop_file(home, n):
    return home / "Claude-3p/claude-code-sessions" / uid(50) / uid(51) / (local(n) + ".json")


def write_index(home, n, **changes):
    now = int(time.time()*1000)
    data = dict(sessionId=local(n), cliSessionId=uid(n), cwd=str(home / "Demo"),
                title=f"演示会话 {n}", lastActivityAt=now, createdAt=now-5000,
                isArchived=False, remoteMcpServersConfig={"never-display": "private-test-value"})
    data.update(changes)
    p = desktop_file(home, n)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data), encoding="utf-8")
    return p


def append_message(home, n, reason=None, client="claude-desktop", stamp=None):
    message = dict(content="private-test-value")
    if reason:
        message["stop_reason"] = reason
    if reason == "tool_use":
        message["content"] = [dict(type="tool_use", name="AskUserQuestion", id="opaque-question")]
    record = dict(type="assistant" if reason else "user", uuid=uid(n+200),
                  entrypoint=client, sessionId=uid(n), timestamp=stamp or time.time(),
                  cwd=str(home / "Demo"), message=message)
    log = home / ".claude/projects/demo" / (uid(n) + ".jsonl")
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(record) + "\n")
    return log


def demo(home):
    """Three Desktop sessions with CLI counterparts, plus an editor and a terminal."""
    for n, title in enumerate(("确认配色方案", "整理目录结构", "补齐单元测试"), start=1):
        write_index(home, n, title=title)
        append_message(home, n)
    append_message(home, 1, "tool_use")
    append_message(home, 3, "end_turn")
    for n, client, title in ((4, "claude-vscode", "检查页面布局"), (5, "cli", "运行构建检查")):
        log = append_message(home, n, "end_turn", client)
        with log.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(dict(type="ai-title", aiTitle=title)) + "\n")


class ClaudeDesktop(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.config = self.home / "Puppy/projects.json"
        save_sources(self.config, ["Claude Code"])
        self.monitor = Monitor(claude_home=self.home / ".claude", claude_desktop_home=self.home / "Claude-3p")
        self.bridge = Bridge(self.monitor, self.config)

    def refresh(self):
        self.bridge.refresh()
        frame = self.bridge.snapshot()
        self.assertFalse(frame["error"])
        self.assertNotIn("private-test-value", json.dumps(frame))
        self.assertNotIn("private-test-value", repr(self.monitor.claude.desktop_cache))
        self.assertNotIn("opaque-question", json.dumps(frame))
        return frame

    def test_mixed_clients_deduplicate_and_follow_turns(self):
        demo(self.home)
        frame = self.refresh()
        self.assertEqual(frame["source_counts"], {"Claude Code": 5})
        self.assertEqual(frame["projects"][0]["count"], 5)
        self.assertEqual([self.bridge.rows[key(n)]["source"] for n in range(1,6)],
                         ["桌面版"]*3 + ["VS Code", "终端"])
        self.assertEqual([self.bridge.rows[key(n)]["status"] for n in range(1,4)],
                         ["待回复", "运行中", "本轮结束"])
        self.assertEqual(self.bridge.rows[key(1)]["title"], "确认配色方案")
        self.assertEqual([a["id"] for a in frame["alerts"]], [key(1)])
        self.assertNotIn(local(1), json.dumps(frame))
        append_message(self.home, 2, "end_turn")
        self.assertEqual({a["id"] for a in self.refresh()["alerts"]}, {key(1), key(2)})
        append_message(self.home, 1, "end_turn")
        self.refresh()
        self.assertEqual(self.bridge.rows[key(1)]["status"], "本轮结束")

    def test_index_only_when_transcripts_expire(self):
        stamp = int((time.time()-10*86400)*1000)
        cwd = str(self.home/"Original")
        write_index(self.home, 1, lastActivityAt=stamp, originCwd=cwd, lastFocusedAt=time.time()*1000,
                    completedTurns=5, error="private-test-value", errorAt=stamp-86400000)
        write_index(self.home, 2, lastActivityAt=stamp, errorAt=stamp-1, error="private-test-value")
        write_index(self.home, 3, isArchived=True)
        write_index(self.home, 4, cliSessionId=None)
        write_index(self.home, 5, title="", completedTurns=0)
        frame = self.refresh()
        self.assertFalse(frame["alerts"])
        self.assertEqual(set(self.bridge.rows), {key(1), key(2), "claudecode:"+local(4)})
        self.assertEqual(self.bridge.rows[key(1)]["status"], "待核实")
        self.assertEqual(self.bridge.rows[key(2)]["status"], "失败")
        self.assertEqual(self.bridge.rows[key(1)]["project_key"], project_key(cwd))
        self.bridge.command(dict(op="select", keys=[project_key(cwd)], max_days=1))
        self.assertFalse(self.bridge.rows)
        self.assertEqual(self.bridge.snapshot()["source_counts"], {"Claude Code": 1})

    def test_only_known_desktop_id_can_open(self):
        write_index(self.home, 1)
        self.refresh()
        cmd = dict(op="open", id=key(1), token=self.bridge.rows[key(1)]["token"])
        with patch("pulse_claude._open_url") as launch, patch("pulse_claude._executable") as exe:
            self.assertIsNone(self.bridge.command(cmd))
            launch.assert_called_once_with("claude://claude.ai/epitaxy/" + local(1))
            launch.side_effect = OSError("private-test-value")
            result = self.bridge.command(cmd)
            self.assertIn("Claude 桌面版", result["text"])
            self.assertNotIn("private-test-value", str(result))
            with self.assertRaises(ValueError):
                open_claude(uid(1), "", False, local(1)+"?prompt=bad")
            launch.reset_mock()
            write_index(self.home, 1, isArchived=True)
            self.assertTrue(self.bridge.command(cmd)["error"])
            launch.assert_not_called()
            exe.assert_not_called()

    def test_corrupt_wrong_ids_and_duplicate_metadata(self):
        write_index(self.home, 1, title="早期记录", lastActivityAt=1)
        write_index(self.home, 2, cliSessionId=uid(1), title="更新记录")
        write_index(self.home, 3, sessionId=local(4))
        write_index(self.home, 4, cliSessionId="bad-id")
        broken = write_index(self.home, 5)
        broken.write_bytes(b"{")
        frame = self.refresh()
        self.assertTrue(frame["warning"])
        self.assertEqual(list(self.bridge.rows), [key(1)])
        self.assertEqual(self.bridge.rows[key(1)]["title"], "更新记录")
        write_index(self.home, 5)
        self.assertFalse(self.refresh()["warning"])
        broken.unlink()
        self.assertEqual(len(self.refresh()["rows"]), 1)

    def test_stale_click_after_desktop_reimport(self):
        write_index(self.home, 1, lastActivityAt=100)
        self.refresh()
        cmd = dict(op="open", id=key(1), token=self.bridge.rows[key(1)]["token"])
        write_index(self.home, 2, cliSessionId=uid(1), lastActivityAt=200)
        with patch("pulse_claude._open_url") as launch:
            self.assertTrue(self.bridge.command(cmd)["error"])
            launch.assert_not_called()

    def test_desktop_and_terminal_handoff(self):
        write_index(self.home, 1, title="桌面标题", lastActivityAt=100)
        log = append_message(self.home, 1, "end_turn", client="cli")
        with log.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(dict(type="custom-title", customTitle="手动命名")) + "\n")
        row = self.refresh()["rows"][0]
        self.assertEqual((row["source"], row["title"]), ("终端", "手动命名"))
        write_index(self.home, 1, isArchived=True)
        write_index(self.home, 2, isArchived=True)
        append_message(self.home, 2, "end_turn")
        self.assertEqual([r["id"] for r in self.refresh()["rows"]], [key(1)])

    def test_profile_discovery_and_cache(self):
        write_index(self.home, 1)
        with (patch.dict(os.environ, {"LOCALAPPDATA": str(self.home), "APPDATA": str(self.home/"roaming"),
                                     "CLAUDE_CONFIG_DIR": "", "CLAUDE_DESKTOP_HOME": ""}),
              patch("pulse_claude.sys.platform", "win32"), patch("pathlib.Path.home", return_value=self.home)):
            idx = ClaudeIndex()
            self.assertEqual(len(idx.read(time.time())[0]), 1)
            with patch("pulse_claude.json.loads", side_effect=AssertionError("reparsed unchanged index")):
                self.assertEqual(len(idx.read(time.time())[0]), 1)
            with patch.dict(os.environ, CLAUDE_CONFIG_DIR=str(self.home/"custom"), CLAUDE_DESKTOP_HOME=str(self.home/"Claude-3p")):
                self.assertEqual(len(ClaudeIndex().read(time.time())[0]), 1)

    def test_offline_demo_cycles_without_opening_a_client_or_real_sources(self):
        with (simulation() as (monitor, prefs), patch("pulse.open_claude") as launch,
              patch.object(monitor, "_catalog") as codex, patch("pulse_claude._desktop_roots") as discover):
            bridge = Bridge(monitor, prefs)
            bridge.refresh()
            self.assertEqual(len(bridge.rows), 5)
            self.assertEqual(sum(r["source"] == "桌面版" for r in bridge.rows.values()), 3)
            for command in [dict(op="sources", sources=["Codex"]), dict(op="lab")]:
                self.assertTrue(bridge.command(command)["error"])
            self.assertEqual(monitor.sources, ("Claude Code",))
            tid = next(t for t, row in bridge.rows.items() if row["status"] == "待回复")
            for expected in ["运行中", "本轮结束", "待回复"]:
                click = dict(op="open", id=tid, token=bridge.rows[tid]["token"])
                self.assertIsNone(bridge.command(click))
                self.assertEqual(bridge.rows[tid]["status"], expected)
                self.assertTrue(bridge.command(click)["error"])
            launch.assert_not_called()
            codex.assert_not_called()
            discover.assert_not_called()
        self.assertFalse(prefs.parent.parent.exists())
