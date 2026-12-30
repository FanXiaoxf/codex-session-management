"""Offline Claude Code demonstration. All records and settings live in a temporary profile."""
from contextlib import contextmanager
import json
from pathlib import Path
import tempfile
import time
from uuid import uuid4

from pulse import Monitor
from pulse_sources import save_sources


def _write(path, data, *, append=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a" if append else "w", encoding="utf-8") as stream:
        stream.write(json.dumps(data, ensure_ascii=False) + "\n")


class ClaudeSimulation(Monitor):
    simulation = True

    def __init__(self, home):
        super().__init__(home/".codex", dsh_home=home/".dsh", workbuddy_home=home/".workbuddy",
                         claude_home=home/".claude", claude_desktop_home=home/"Claude-3p")
        self.demo_home = home
        self.cases = {}
        self.sources = ("Claude Code",)
        for title, client, project, state in (
            ("确认配色方案", "claude-desktop", "设计稿", "待回复"),
            ("整理目录结构", "claude-desktop", "示例项目", "运行中"),
            ("补齐单元测试", "claude-desktop", "示例项目", "本轮结束"),
            ("检查页面布局", "claude-vscode", "设计稿", "本轮结束"),
            ("运行构建检查", "cli", "示例项目", "本轮结束"),
        ):
            tid = str(uuid4())
            self.cases["claudecode:" + tid] = dict(sessionId=tid, entrypoint=client, cwd=str(home/project))
            log = self.claude.root / project / (tid + ".jsonl")
            if client == "claude-desktop":
                sid = "local_" + str(uuid4())
                path = home / "Claude-3p/claude-code-sessions/demo/user" / (sid + ".json")
                _write(path, dict(sessionId=sid, cliSessionId=tid, cwd=str(home/project), title=title,
                                  lastActivityAt=int(time.time()*1000), isArchived=False))
            else:
                _write(log, dict(type="ai-title", aiTitle=title))
            self._append(self.cases["claudecode:" + tid], state)

    def _append(self, case, state, previous=None):
        path = self.claude.root / Path(case["cwd"]).name / (case["sessionId"] + ".jsonl")

        def event(role, content, reason=None):
            _write(path, dict(case, type=role, timestamp=time.time(), uuid=str(uuid4()),
                              message=dict(content=content, stop_reason=reason)), append=True)

        if previous == "待回复":
            event("user", [dict(type="tool_result", tool_use_id="demo-question", content="模拟回复")])
        elif previous != "运行中":
            event("user", "本地演示")
        if state == "待回复":
            event("assistant", [dict(type="tool_use", id="demo-question", name="AskUserQuestion")], "tool_use")
        elif state == "本轮结束":
            event("assistant", "模拟完成", "end_turn")

    def open(self, thread_id):
        # A demo click advances a turn, never launching an external application.
        current = next(row["status"] for row in self._cache if row["id"] == thread_id)
        state = {"待回复": "运行中", "运行中": "本轮结束", "本轮结束": "待回复"}.get(current, "运行中")
        self._append(self.cases[thread_id], state, current)


@contextmanager
def simulation():
    with tempfile.TemporaryDirectory(prefix="Puppy-Claude-") as folder:
        root = Path(folder)
        prefs = root / "Puppy/projects.json"
        save_sources(prefs, ["Claude Code"])
        yield ClaudeSimulation(root), prefs
