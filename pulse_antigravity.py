"""Read-only local conversation metadata for the Google Antigravity desktop app."""
from contextlib import closing
from datetime import datetime
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from urllib.parse import unquote, urlsplit

from pulse_projects import updated_seconds
from pulse_sources import readonly, session_row, valid_id


# Select metadata by name. In particular, never select preview, raw_summary,
# user_body or agent_body from the summary and full-text indexes.
FIELDS = (
    "conversation_id", "title", "step_count", "last_modified_time", "workspace_uris",
    "status", "project_id", "parent_conversation_id", "nesting_depth", "not_fully_idle",
    "killed", "last_user_input_time", "last_user_input_step_index", "app_data_dir",
    "archived", "internal", "cloud", "deleted",
)
STATES = {
    "RUNNING": ("运行中", "Agent Manager 正在处理"),
    "WAITING_FOR_USER": ("待确认", "等待用户处理，请在 Agent Manager 核实"),
    "WAITING_FOR_INPUT": ("待回复", "等待用户输入"),
    "IDLE": ("本轮结束", "会话已空闲，未区分结果"),
    "COMPLETED": ("本轮结束", "本轮已结束"),
    "FAILED": ("失败", "会话报告失败"),
    "ERROR": ("失败", "会话报告错误"),
    "CANCELLED": ("已中断", "会话已取消"),
    "CANCELED": ("已中断", "会话已取消"),
    "KILLED": ("已中断", "会话已终止"),
}


def _stamp(value):
    if isinstance(value, str):
        try:
            return updated_seconds(datetime.fromisoformat(value).timestamp())
        except (ValueError, OverflowError, OSError):
            pass
    return updated_seconds(value)


def _folder(uri):
    if not isinstance(uri, str):
        return ""
    if uri.lower().startswith("file:"):
        parts = urlsplit(uri)
        path = unquote(parts.path)
        if parts.netloc == "~":
            path = str(Path.home()) + path
        elif parts.netloc and parts.netloc.lower() != "localhost":
            path = "//" + parts.netloc + path
        elif re.match(r"^/[a-zA-Z]:/", path):
            path = path[1:]
    elif uri.startswith("/") or re.match(r"^[A-Za-z]:[\\/]", uri):
        path = uri
    else:
        return ""
    if "\0" in path:
        return ""
    path.encode("utf-8")
    return path


def _workspace(value):
    if isinstance(value, str):
        if value.lstrip().startswith("["):
            value = json.loads(value)
        else:
            return _folder(value)
    if isinstance(value, list):
        for uri in value:
            if path := _folder(uri):
                return path
    return ""


def _project_folder(root, pid):
    if not valid_id(pid):
        return ""
    path = root.parent / "config/projects" / (pid + ".json")
    try:
        data = json.loads(path.read_bytes())
        for resource in data["projectResources"]["resources"]:
            for kind in ("gitFolder", "localFolder", "folder"):
                folder = resource.get(kind) or {}
                if cwd := _folder(folder.get("folderUri")):
                    return cwd
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
        pass
    return ""


def _flag(value):
    return value in (1, "1", "true", "True")


def _summary(item, now, cwd, title):
    state = str(item.get("status") or "").upper().removeprefix("CASCADE_RUN_STATUS_")
    if _flag(item.get("killed")):
        state = "KILLED"
    if state == "IDLE" and _flag(item.get("not_fully_idle")):
        state = ""
    status, evidence = STATES.get(state, ("待核实", "索引缺少明确的本轮状态"))
    prompt = _stamp(item.get("last_user_input_time"))
    updated = max(_stamp(item.get("last_modified_time")), prompt)
    if status in ("运行中", "待回复", "待确认") and now - updated > 1800:
        status, evidence = "待核实", "活动状态长时间未更新"
    # Renaming a conversation can change its modification date without
    # introducing a new turn or a new request.
    index = item.get("last_user_input_step_index")
    turn = prompt or (str(index) if isinstance(index, int) and index >= 0 else None)
    steps = item.get("step_count")
    requests = (str(steps),) if steps and status in ("待回复", "待确认") else ()
    row = session_row("Antigravity", item["conversation_id"], cwd, title, updated,
                      status, evidence, turn, requests)
    row["source"] = "Agent Manager"
    return row


class AntigravityIndex:
    def __init__(self, home=None):
        self.root = Path(home or os.getenv("ANTIGRAVITY_HOME") or Path.home() / ".gemini/antigravity")
        self.annotations = {}

    def _annotation(self, tid, cache):
        path = self.root / "annotations" / (tid + ".pbtxt")
        try:
            stat = path.stat()
        except FileNotFoundError:
            return "", False
        key = (tid, stat.st_size, stat.st_mtime_ns)
        if key in self.annotations:
            cache[key] = self.annotations[key]
        else:
            with path.open("rb") as stream:
                text = stream.read(65536).decode("utf-8", "replace")
            match = re.search(r'(?:^|\s)title:\s*("(?:[^"\\]|\\.)*")', text)
            title = json.loads(match[1])[:160] if match else ""
            archived = bool(re.search(r"(?:^|\s)archived:\s*true\b", text))
            cache[key] = title, archived
        return cache[key]

    def _entries(self, path):
        if not path.exists():
            # Older Agent Manager versions may have only per-session files.
            # Inspect names and timestamps only, never parse private .pb data.
            folder = self.root / "conversations"
            if not folder.is_dir():
                raise FileNotFoundError("未找到 Antigravity 桌面会话目录")
            for file in folder.iterdir():
                if file.suffix in (".pb", ".db") and valid_id(file.stem) and file.is_file():
                    info = file.stat()
                    if info.st_size:
                        yield dict(conversation_id=file.stem, last_modified_time=info.st_mtime)
            return
        with closing(readonly(path)) as db:
            # Parent links, archive flags and summaries must describe the same refresh.
            db.execute("BEGIN")
            columns = {r["name"] for r in db.execute("PRAGMA table_info(conversation_summaries)")}
            if "conversation_id" not in columns:
                raise ValueError("无法识别 Antigravity 会话索引")
            fields = ",".join(name for name in FIELDS if name in columns)
            excluded = set()
            parents = {r["name"] for r in db.execute("PRAGMA table_info(conversation_parents)")}
            if {"conversation_id", "parent_id"} <= parents:
                excluded.update(r[0] for r in db.execute(
                    "SELECT conversation_id FROM conversation_parents WHERE parent_id != ''"))
            if "archived" not in columns:
                metadata = {r["name"] for r in db.execute("PRAGMA table_info(conversations_fts)")}
                if {"conversation_id", "archived", "chunk_index"} <= metadata:
                    # UNINDEXED FTS5 columns may contain either text or integers.
                    excluded.update(r[0] for r in db.execute(
                        "SELECT conversation_id FROM conversations_fts "
                        "WHERE chunk_index IN (-1, '-1') AND archived IN (1, '1', 'true')"))
            for r in db.execute("SELECT " + fields + " FROM conversation_summaries"):
                item = dict(r)
                if (item["conversation_id"] in excluded or item.get("parent_conversation_id")
                        or item.get("nesting_depth") or item.get("step_count") == 0
                        or any(_flag(item.get(k)) for k in ("archived", "deleted", "internal", "cloud"))
                        or item.get("app_data_dir") not in (None, "", "antigravity")
                        or str(item.get("status")).upper() in ("DELETED", "ARCHIVED")):
                    continue
                yield item

    def read(self, now):
        path = self.root / "conversation_summaries.db"
        rows, projects, cache = {}, {}, {}
        skipped = False
        for item in self._entries(path):
            tid = item["conversation_id"]
            if not valid_id(tid):
                continue
            try:
                title, archived = self._annotation(tid, cache)
            except (ValueError, OSError):
                title, archived, skipped = "", False, True
            if archived:
                continue
            try:
                cwd = _workspace(item.get("workspace_uris"))
            except (ValueError, RecursionError):
                cwd, skipped = "", True
            pid = item.get("project_id")
            if not cwd and valid_id(pid):
                if pid not in projects:
                    projects[pid] = _project_folder(self.root, pid)
                cwd = projects[pid]
            row = _summary(item, now, cwd, title or item.get("title"))
            if tid not in rows or row["updated"] > rows[tid]["updated"]:
                rows[tid] = row
        self.annotations = cache
        warning = "Antigravity 部分元数据无法读取" if skipped else ""
        if rows and not path.exists():
            warning = "Antigravity 仅有会话文件，状态待核实"
        return list(rows.values()), warning


def open_manager():
    # There is no documented URI for selecting an existing conversation.
    # Never feed the app a prompt, path or URL supplied by the index.
    if sys.platform == "darwin":
        subprocess.run(["/usr/bin/open", "-a", "Antigravity"], check=True, timeout=5,
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return "已请求打开 Antigravity，按 ⌘K 搜索会话"
    for env, folder in (("LOCALAPPDATA", "Programs"), ("ProgramFiles", "")):
        if os.getenv(env):
            exe = Path(os.environ[env]) / folder / "Antigravity/Antigravity.exe"
            if exe.is_file():
                os.startfile(str(exe))
                break
    else:
        os.startfile("antigravity://")
    return "已请求打开 Antigravity，按 Ctrl+K 搜索会话"
