"""Read-only local session indexes and Puppy's source selection."""
from contextlib import closing
import json
import os
from pathlib import Path
import re
import sqlite3

from pulse_projects import save_json, updated_seconds


PROVIDERS = ("Codex", "DSH", "WorkBuddy", "Claude Code", "Antigravity")
DEFAULT_SOURCES = ("Codex",)
ID = re.compile(r"[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}", re.I)


def valid_id(value):
    return isinstance(value, str) and ID.fullmatch(value) is not None


def readonly(path):
    # A live WAL must be visible. immutable=1 can hide current turns.
    db = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=.6)
    db.execute("PRAGMA query_only=ON")
    db.row_factory = sqlite3.Row
    return db


def validate_sources(values):
    if not isinstance(values, list) or not values or any(v not in PROVIDERS for v in values):
        raise ValueError("请选择会话来源")
    return tuple(name for name in PROVIDERS if name in values)


def load_sources(preferences):
    try:
        data = json.loads(preferences.with_name("sources.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return DEFAULT_SOURCES
    if not isinstance(data, dict) or data.get("version") != 1:
        raise ValueError("无法识别会话来源设置")
    return validate_sources(data.get("sources"))


def save_sources(preferences, values):
    sources = validate_sources(values)
    save_json(preferences.with_name("sources.json"), dict(version=1, sources=sources))
    return sources


def _title(value, tid):
    if isinstance(value, str) and value.strip():
        return value.strip()[:160].encode("utf-8", "replace").decode("utf-8")
    return "会话 " + tid[-6:]


def session_row(provider, tid, cwd, title, updated, status, evidence, turn=None, requests=()):
    return dict(id=provider.lower().replace(" ", "") + ":" + tid, provider=provider, cwd=cwd,
                title=_title(title, tid), updated_at=updated, updated=updated,
                status=status, evidence=evidence, source="本机索引", turn=turn,
                pending=status in ("待回复", "待确认"), openable=True,
                request_ids=requests, questions=len(requests),
                completed_at=updated if status in ("本轮结束", "已中断", "失败") else None)


def _dsh_record(tid, record, modified):
    identity, rows = record["identity"], record["rows"]

    def value(name):
        return rows.get(name, {}).get("val")

    meta = value("sessionListMetadata") or {}
    if meta.get("blank") or (value("subagent") or {}).get("identity"):
        return None
    cwd = identity.get("cwd") or value("workingDirectory") or ""
    if not isinstance(cwd, str):
        raise ValueError("无效的工作目录")
    cwd.encode("utf-8")
    boundary = value("turnBoundary") or {}
    turn = boundary.get("lastTurn")
    if type(turn) is not int or turn <= 0:
        turn = None
    questions = (value("userQuestions") or {}).get("questions") or {}
    active = tuple(q["callId"] for q in questions.get("active", [])
                   if q.get("state") in ("open", "continued") and isinstance(q.get("callId"), str))
    updated = updated_seconds(meta.get("lastPromptAt")) or updated_seconds(identity.get("createdAt")) or modified
    if active:
        status, evidence = "待回复", "索引中有未答问题"
    elif type(boundary.get("openTurnStartSeq")) is int:
        status, evidence = "运行中", "本轮尚未结束"
        updated = max(updated, modified)
    elif turn and "openTurnStartSeq" in boundary and boundary["openTurnStartSeq"] is None:
        status, evidence = "本轮结束", "本轮已关闭，未区分结果"
    else:
        status, evidence = "待核实", "缺少本轮状态"
    return session_row("DSH", tid, cwd, value("title"), updated, status, evidence, turn, active)


class DshIndex:
    """Cache only display fields, never retain the prompt/response previews in the index."""

    def __init__(self, home=None):
        self.storage = Path(home or os.getenv("DSH_HOME") or Path.home() / ".dsh") / "storages"
        self.cache = {}

    def read(self):
        root = self.storage / "session_projcache"
        workspace = self.storage / "workspace.json"
        archived = set()
        if workspace.is_file():
            data = json.loads(workspace.read_text(encoding="utf-8"))
            ids = data["global"].get("archivedSessionIds", [])
            if not isinstance(ids, list):
                raise ValueError("无法识别 DSH 归档清单")
            archived = set(ids)
        # The per-session store supersedes the older, shared JSON cache.
        directory = root / "sessions"
        if directory.is_dir():
            files = {p.stem: p for p in directory.glob("*.json")}
            legacy = {}
        else:
            path = root.with_suffix(".json")
            legacy = json.loads(path.read_text(encoding="utf-8"))["tables"]["sessions"]
            files = dict.fromkeys(legacy, path)
        result, cache, skipped = [], {}, 0
        logs = None
        for tid, path in files.items():
            if tid in archived or not valid_id(tid.removeprefix("session-")):
                continue
            try:
                stat = path.stat()
                key = (path, stat.st_mtime_ns, stat.st_size)
                if tid in self.cache and self.cache[tid][0] == key:
                    row = self.cache[tid][1]
                else:
                    record = legacy[tid] if legacy else json.loads(path.read_text(encoding="utf-8"))["record"]
                    row = _dsh_record(tid, record, stat.st_mtime)
                    if row:
                        # A cache rebuild can postdate the last turn by days. Only
                        # inspect file metadata, never decompress conversation logs.
                        if logs is None:
                            logs = {f.parent.name: f for f in
                                    (self.storage.parent / "sessions").glob("*/*/session.v4.jsonl.zstd")}
                        if tid in logs:
                            stamp = max(row["updated"], logs[tid].stat().st_mtime)
                            row.update(updated=stamp, updated_at=stamp)
                            if row["completed_at"] is not None:
                                row["completed_at"] = stamp
                cache[tid] = (key, row)
                if row:
                    result.append(row.copy())
            except (OSError, ValueError, KeyError, AttributeError, TypeError, RecursionError):
                skipped += 1
        self.cache = cache
        return result, ("DSH 部分索引无法读取" if skipped else "")


WORKBUDDY_STATES = {
    "working": "运行中", "planning": "运行中", "running": "运行中", "connecting": "运行中",
    "pending": "待确认", "completed": "本轮结束", "failed": "失败", "error": "失败",
    "terminated": "已中断", "interrupted": "已中断", "cancelled": "已中断",
}


def workbuddy_sessions(home=None):
    root = Path(home or os.getenv("WORKBUDDY_HOME") or Path.home() / ".workbuddy")
    rows = []
    with closing(readonly(root / "workbuddy.db")) as db:
        columns = {r["name"] for r in db.execute("PRAGMA table_info(sessions)")}
        fields = ["id", "cwd", "status", "updated_at", "substr(title,1,160) AS title"]
        if "custom_title" in columns:
            fields.append("substr(custom_title,1,160) AS custom_title")
        if "last_activity_at" in columns:
            fields.append("last_activity_at")
        filters = ["lower(trim(coalesce(status,''))) NOT IN ('archived','deleted')"]
        for name, condition in (
                ("deleted_at", "deleted_at IS NULL"),
                ("is_background_automation", "NOT coalesce(is_background_automation,0)"),
                ("visibility", "lower(coalesce(visibility,'')) NOT IN ('hidden','internal','archived')"),
                ("transport", "coalesce(transport,'local')='local'")):
            if name in columns:
                filters.append(condition)
        query = "SELECT " + ",".join(fields) + " FROM sessions WHERE " + " AND ".join(filters)
        for item in db.execute(query):
            data = dict(item)
            tid, cwd = data["id"], data["cwd"] or ""
            if not valid_id(tid) or not isinstance(cwd, str):
                continue
            title = data.get("custom_title") or data["title"]
            activity = updated_seconds(data.get("last_activity_at"))
            updated = max(activity, updated_seconds(data["updated_at"]))
            state = str(data["status"]).strip().lower()
            status = WORKBUDDY_STATES.get(state, "待核实")
            evidence = "任务状态 " + state if state in WORKBUDDY_STATES else "没有明确的任务状态"
            # No turn ID is stored here. Use actual task activity, never the
            # updated_at of a title edit, to distinguish successive events.
            rows.append(session_row("WorkBuddy", tid, cwd, title, updated, status, evidence, activity or None))
    return rows
