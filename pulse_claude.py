"""Join Claude Desktop's local Code index to CLI and VS Code transcripts."""
from dataclasses import dataclass, field
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

from pulse_projects import updated_seconds
from pulse_sources import session_row, valid_id


def _timestamp(value):
    if isinstance(value, str):
        try:
            return updated_seconds(datetime.fromisoformat(value).timestamp())
        except (ValueError, OverflowError, OSError):
            pass
    return updated_seconds(value)


@dataclass
class _Transcript:
    # Keep only display and event metadata. Never retain message bodies or tool input.
    cwd: str = ""
    client: str = "本机记录"
    custom: str = ""
    title: str = ""
    turn: str = ""
    updated: float = 0
    status: str = ""
    pending: dict = field(default_factory=dict)
    offset: int = 0
    boundary: bytes = b""

    def consume(self, record, tid, modified):
        if (not isinstance(record, dict) or record.get("isSidechain")
                or record.get("sessionId", tid) != tid):
            return
        kind = record.get("type")
        if kind in ("custom-title", "ai-title"):
            custom = kind == "custom-title"
            title = record.get("customTitle" if custom else "aiTitle")
            if isinstance(title, str):
                setattr(self, "custom" if custom else "title", title.strip()[:160])
            return
        msg = record.get("message")
        if (kind not in ("user", "assistant") or not isinstance(msg, dict)
                or record.get("isMeta") or record.get("isCompactSummary")):
            return
        content = msg.get("content")
        blocks = [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []
        if kind == "user":
            results = [b for b in blocks if b.get("type") == "tool_result"]
            if results:
                # Tool results are user-role messages, but belong to the same turn.
                if self.status != "运行中":
                    return
                for block in results:
                    call = block.get("tool_use_id")
                    if isinstance(call, str):
                        self.pending.pop(call, None)
            else:
                text = content if isinstance(content, str) else next(
                    (b["text"] for b in blocks if b.get("type") == "text" and isinstance(b.get("text"), str)), "")
                text = text.lstrip()
                if text.startswith(("<command-", "<local-command-", "<system-reminder>", "<task-notification>")):
                    return
                if not text and not any(b.get("type") in ("image", "document") for b in blocks):
                    return
                self.pending.clear()
                if text.startswith("[Request interrupted by user"):
                    self.status = "已中断"
                else:
                    ident = record.get("uuid")
                    self.turn = ident if valid_id(ident) else str(self.offset)
                    self.status = "运行中"
        else:
            reason = msg.get("stop_reason")
            if record.get("isApiErrorMessage") or reason == "error":
                self.status = "失败"
            elif reason in ("end_turn", "stop_sequence", "max_tokens", "refusal"):
                self.status = "本轮结束"
            else:
                self.status = "运行中"
                for block in blocks:
                    call, name = block.get("id"), block.get("name")
                    if (block.get("type") == "tool_use" and name in ("AskUserQuestion", "ExitPlanMode")
                            and isinstance(call, str) and call):
                        self.pending[call] = "待回复" if name == "AskUserQuestion" else "待确认"
            if self.status != "运行中":
                self.pending.clear()
        cwd = record.get("cwd")
        if not self.cwd and isinstance(cwd, str) and cwd and "\0" not in cwd:
            self.cwd = cwd.encode("utf-8", "replace").decode("utf-8")
        entry = record.get("entrypoint")
        if entry == "claude-vscode":
            self.client = "VS Code"
        elif entry in ("cli", "claude-cli"):
            self.client = "终端"
        elif entry in ("claude-desktop", "desktop"):
            self.client = "桌面版"
        self.updated = _timestamp(record.get("timestamp")) or modified

    def row(self, tid, now):
        if not self.status:
            return None
        status = self.status
        if self.pending:
            status = "待回复" if "待回复" in self.pending.values() else "待确认"
            if now - self.updated > 1800:
                status = "待核实"
        evidence = {"运行中": "本轮尚无结束记录", "本轮结束": "助手已结束本轮响应",
                    "待回复": "有未返回结果的提问", "待确认": "计划等待确认",
                    "待核实": "等待状态长时间未更新", "失败": "接口返回错误",
                    "已中断": "用户中断了本轮响应"}[status]
        row = session_row("Claude Code", tid, self.cwd, self.custom or self.title,
                          self.updated, status, evidence, self.turn, tuple(self.pending))
        row["source"] = self.client
        return row


def _desktop_roots():
    if sys.platform == "darwin":
        folders = [Path.home() / "Library/Application Support"]
    else:
        folders = [Path(os.environ[key]) for key in ("LOCALAPPDATA", "APPDATA") if os.getenv(key)]
        if os.getenv("LOCALAPPDATA"):
            packages = Path(os.environ["LOCALAPPDATA"]) / "Packages"
            for app in packages.glob("Claude_*"):
                folders.extend((app / "LocalCache/Local", app / "LocalCache/Roaming"))
    for base in folders:
        for name in ("Claude", "Claude-3p"):
            yield base / name / "claude-code-sessions"


def _local_id(sid):
    return isinstance(sid, str) and sid.startswith("local_") and valid_id(sid[6:])


@dataclass(frozen=True)
class _Desktop:
    sid: str
    tid: str
    cwd: str
    title: str
    updated: float
    failed: bool
    archived: bool

    @classmethod
    def parse(cls, path):
        data = json.loads(path.read_bytes())
        if not isinstance(data, dict) or data.get("sessionId") != path.stem:
            return None
        cli = data.get("cliSessionId")
        if cli and not valid_id(cli):
            return None
        cwd = data.get("originCwd") or data.get("cwd") or ""
        title = data.get("title")
        if not isinstance(cwd, str) or "\0" in cwd:
            return None
        cwd.encode("utf-8")
        activity = _timestamp(data.get("lastActivityAt")) or _timestamp(data.get("createdAt"))
        error = _timestamp(data.get("errorAt")) if data.get("error") else 0
        # lastFocusedAt is navigation, not work. completedTurns is cumulative
        # and doesn't say whether the *current* turn has finished.
        return cls(path.stem, cli or path.stem, cwd, title.strip()[:160] if isinstance(title, str) else "",
                   max(activity, error), bool(error and error >= activity - 1), bool(data.get("isArchived")))

    def merge(self, row, *, renamed):
        if self.archived:
            # An independent terminal or editor session can outlive its Desktop entry.
            return row if row and row["source"] in ("VS Code", "终端") else None
        if not row:
            if not self.updated or not (self.title or self.failed):
                return None
            status = "失败" if self.failed else "待核实"
            evidence = "桌面版记录了错误" if self.failed else "仅有桌面索引，缺少本轮记录"
            row = session_row("Claude Code", self.tid, self.cwd, self.title, self.updated,
                              status, evidence, self.updated if self.failed else None)
        else:
            if self.title and not renamed:
                row["title"] = self.title.encode("utf-8", "replace").decode("utf-8")
            if row["updated"] > self.updated and row["source"] in ("VS Code", "终端"):
                return row
            if self.failed and self.updated > row["updated"]:
                row = session_row("Claude Code", self.tid, row["cwd"], row["title"], self.updated,
                                  "失败", "桌面版记录了错误", row["turn"])
            row["cwd"] = self.cwd or row["cwd"]
        row["source"] = "桌面版"
        row["desktop_id"] = self.sid
        return row


class ClaudeIndex:
    def __init__(self, home=None, desktop_home=None):
        self.root = Path(home or os.getenv("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "projects"
        desktop = desktop_home or os.getenv("CLAUDE_DESKTOP_HOME")
        self.desktop_roots = ([Path(desktop) / "claude-code-sessions"] if desktop else
                              [] if home or os.getenv("CLAUDE_CONFIG_DIR") else None)
        self.cache = {}
        self.desktop_cache = {}

    @staticmethod
    def _boundary(stream, offset):
        # An in-place rewrite can grow the file, too. Compare a small sample at
        # the last parsed boundary without keeping transcript bytes in the cache.
        size = min(offset, 256)
        stream.seek(offset - size)
        return hashlib.sha256(stream.read(size)).digest()

    def _read(self, path):
        stat = path.stat()
        key = (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns)
        old, state = self.cache.get(path, (None, None))
        if key == old:
            return key, state
        if not old or old[:2] != key[:2] or stat.st_size <= old[2]:
            state = _Transcript()
        with path.open("rb") as stream:
            if state.offset and state.boundary != self._boundary(stream, state.offset):
                state = _Transcript()
            stream.seek(state.offset)
            while state.offset < stat.st_size:
                line = stream.readline(stat.st_size - state.offset)
                if not line:
                    break
                try:
                    record = json.loads(line)
                except (ValueError, RecursionError):
                    if not line.endswith(b"\n"):
                        break  # Retry a partially appended line after the next write.
                else:
                    state.consume(record, path.stem, stat.st_mtime)
                state.offset = stream.tell()
            state.boundary = self._boundary(stream, state.offset)
        return key, state

    def read(self, now):
        rows, cache, skipped = {}, {}, False
        renamed = {}
        try:
            projects = list(self.root.iterdir())
        except FileNotFoundError:
            projects = []
        except OSError:
            projects, skipped = [], True
        # Only direct children are main sessions. Subagents have their own nested logs.
        for project in projects:
            if not project.is_dir():
                continue
            for path in project.glob("*.jsonl"):
                if not valid_id(path.stem):
                    continue
                try:
                    cache[path] = self._read(path)
                except OSError:
                    skipped = True
                    continue
                row = cache[path][1].row(path.stem, now)
                if row and (path.stem not in rows or rows[path.stem]["updated"] < row["updated"]):
                    rows[path.stem] = row
                    renamed[path.stem] = bool(cache[path][1].custom)
        self.cache = cache
        roots = self.desktop_roots if self.desktop_roots is not None else _desktop_roots()
        desktop, current = {}, {}
        found = False
        for root in roots:
            if not root.is_dir():
                continue
            found = True
            for path in root.glob("*/*/local_*.json"):
                if not _local_id(path.stem):
                    continue
                try:
                    info = path.stat()
                    key = (path, info.st_mtime_ns, info.st_size, info.st_ino)
                    item = self.desktop_cache[key] if key in self.desktop_cache else _Desktop.parse(path)
                except (OSError, ValueError, RecursionError):
                    skipped = True
                    continue
                current[key] = item
                if item and (item.tid not in desktop or desktop[item.tid].updated < item.updated):
                    desktop[item.tid] = item
        self.desktop_cache = current
        if not found and not self.root.is_dir():
            raise FileNotFoundError("未找到 Claude Code 本机记录")
        for tid, item in desktop.items():
            merged = item.merge(rows.pop(tid, None), renamed=renamed.get(tid, False))
            if merged:
                rows[tid] = merged
        return list(rows.values()), ("Claude Code 部分记录无法读取" if skipped else "")


def _has_extension():
    return any((p / "package.json").is_file() for p in
               (Path.home() / ".vscode/extensions").glob("anthropic.claude-code-*"))


def _executable():
    mac = sys.platform == "darwin"
    name = "claude" if mac else "claude.exe"
    folders = [Path.home() / ".local/bin"]
    if mac:
        folders.extend([Path("/opt/homebrew/bin"), Path("/usr/local/bin")])
    elif os.getenv("LOCALAPPDATA"):
        folders.append(Path(os.environ["LOCALAPPDATA"]) / "Microsoft/WinGet/Links")
    installed = shutil.which(name)
    if installed:
        return os.path.abspath(installed)
    for folder in folders:
        if (folder / name).is_file():
            return str(folder / name)
    if not mac and (npm := shutil.which("claude.cmd")):
        return os.path.abspath(npm)
    raise FileNotFoundError(name)


_TERMINAL = """on run argv
    set cmd to "cd -- " & quoted form of (item 1 of argv) & " && " & quoted form of (item 2 of argv) & " --resume " & quoted form of (item 3 of argv)
    if (count argv) > 3 then set cmd to "export CLAUDE_CONFIG_DIR=" & quoted form of (item 4 of argv) & " && " & cmd
    tell application "Terminal"
        do script cmd
        activate
    end tell
end run"""


def _open_url(uri):
    if sys.platform == "darwin":
        subprocess.run(["/usr/bin/open", uri], check=True, timeout=5, stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        os.startfile(uri)


def open_claude(tid, cwd, vscode, desktop_id=None):
    if desktop_id is not None:
        if not _local_id(desktop_id) or not (tid == desktop_id or valid_id(tid)):
            raise ValueError("无效的 Claude 桌面会话")
        # Use Desktop's own Copy Link target. A CLI resume can open a different
        # client and is not possible at all for index-only rows.
        _open_url("claude://claude.ai/epitaxy/" + desktop_id)
        return
    if not valid_id(tid):
        raise ValueError("无效的 Claude Code 会话")
    mac = sys.platform == "darwin"
    if vscode and _has_extension():
        try:
            _open_url("vscode://anthropic.claude-code/open?session=" + tid)
            return
        except (OSError, subprocess.CalledProcessError):
            pass  # No registered VS Code URL handler. Try the local CLI instead.
    if not Path(cwd).is_absolute() or not os.path.isdir(cwd):
        raise FileNotFoundError("原项目目录不可用")
    exe = _executable()
    if mac:
        args = ["/usr/bin/osascript", "-e", _TERMINAL, cwd, exe, tid]
        if os.getenv("CLAUDE_CONFIG_DIR"):
            args.append(os.environ["CLAUDE_CONFIG_DIR"])
        subprocess.run(args, check=True, timeout=10, stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        subprocess.Popen([exe, "--resume", tid], cwd=cwd, creationflags=subprocess.CREATE_NEW_CONSOLE)
