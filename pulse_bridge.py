"""Puppy native desktop child process. Protocol output uses one UTF-8 writer."""

import hashlib
import json
from collections import Counter, defaultdict
import queue
import sqlite3
import sys
import threading
import time

from pulse import Monitor, ParentOutOfScope
from pulse_alerts import AlertQueue, event_key
from pulse_display import group as _group, run_lab as _run_lab
from pulse_projects import days_needed, load_scope, matches_time, save_selection, selection_path, updated_seconds
from pulse_rpc import sync_observer
from pulse_sources import load_sources, save_sources


INTERVAL = 1.5
LAB = "隔离实验 · 本机模拟模型 · "
ROW_FIELDS = ("id", "project_key", "project", "title", "status", "evidence", "source")


def _token(row):
    key = event_key(row)
    if row.get("parent_id"):
        key += (row["parent_id"], row.get("parent_path"))  # Invalidate stale nested routes too.
    # Desktop can re-import the same CLI history under a new local ID.
    # A stale click must never target the replacement window.
    if row.get("desktop_id"):
        key += (row["desktop_id"],)
    identity = json.dumps(key, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(identity.encode("utf-8")).hexdigest()


def _public_row(row):
    # request_ids and turn identify an event locally. Neither leaves this process.
    return dict({name: row[name] for name in ROW_FIELDS}, provider=row.get("provider", "Codex"), updated=row.get("updated"),
                group=_group(row), token=_token(row))


def _message(text, error=True):
    return {"type": "message", "text": text, "error": error}


def _project_counts(projects, rows, selected, now):
    # Only day buckets cross the pipe. A newly selected project is estimated
    # from the inventory until Apply permits inspecting its turn history.
    totals, active = defaultdict(Counter), defaultdict(Counter)
    for row in rows:
        key = row["project_key"]
        if not row.get("openable", True) or (selected is not None and key not in selected):
            continue
        days = days_needed(row.get("updated"), now)
        totals[key][days] += 1
        if _group(row) in (1, 2):
            active[key][days] += 1
    result = []
    for key, project in projects.items():
        counts = totals.get(key) or Counter(project.ages)
        item = dict(key=key, label=project.label, hint=project.hint, count=project.count)
        if counts:
            item["ages"] = [dict(days=d, total=n, active=active[key][d]) for d, n in sorted(counts.items())]
        result.append(item)
    return result


class Bridge:
    """One owner for the monitor, project filter, visible tokens and alert lifecycle."""

    def __init__(self, monitor, preferences):
        self.monitor = monitor
        self.preferences = preferences
        self.alerts = AlertQueue()
        self.pending_side = None
        self.rows = {}
        self.source_counts = {}
        self.projects = []
        self.notice = ""
        self.error = ""
        self.lab_thread = None
        self.inbox = queue.Queue()
        self.manage_observer = False
        try:
            self.monitor.sources = load_sources(preferences)
        except (OSError, ValueError):
            self.monitor.sources = ()
        try:
            self.selected, self.max_days, self.keep_active = load_scope(preferences)
        except (OSError, ValueError):
            self.selected = frozenset()  # Never widen a damaged allowlist.
            self.max_days = 0
            self.keep_active = False

    def _in_scope(self, row, now):
        return (row.get("provider", "Codex") in self.monitor.sources
                and (self.selected is None or row["project_key"] in self.selected)
                and matches_time(row, self.max_days, self.keep_active, now))

    def _restrict_cached_rows(self):
        now = time.time()
        self.rows = {tid: row for tid, row in self.rows.items() if self._in_scope(row, now)}

    def refresh(self):
        if not self.monitor.sources:
            self.error = "来源设置无法读取，请重新选择会话来源"
            return
        try:
            rows = self.monitor.snapshot(self.selected)
            now = time.time()
            public = {r["id"]: _public_row(r) for r in rows
                      if r.get("openable", True) and self._in_scope(r, now)}
            projects = _project_counts(self.monitor.projects, rows, self.selected, now)
            # Track the full selected projects so widening the time window does
            # not turn a dismissed request into a new one.
            self.alerts.update(rows, self.selected)
            self.source_counts = Counter(r.get("provider", "Codex") for r in rows
                                         if r.get("openable", True) and
                                         (self.selected is None or r["project_key"] in self.selected))
            self.rows, self.projects = public, projects
            self.notice = self.monitor.notice
            self.error = "项目设置无法读取，请重新选择项目" if self.selected == frozenset() else ""
        except Exception as exc:
            # Avoid disclosing local paths or exception payloads over the pipe.
            if getattr(self.monitor, "warning", "") and self.monitor.sources != ("Codex",):
                self.error = self.monitor.warning
            elif (getattr(exc, "sqlite_errorcode", None) == sqlite3.SQLITE_CANTOPEN
                    and not self.rows):
                self.error = "无法打开本机会话库"
            else:
                self.error = f"同步失败 · {type(exc).__name__}，保留上次结果"
        if self.pending_side:
            tid, token, deadline, _ = self.pending_side
            if self.error or time.monotonic() >= deadline or not self._matches("open", tid, token):
                self.pending_side = None

    def snapshot(self):
        # Cached results can age out even when a scan fails. Keep subsecond
        # precision internally until the final conversion for native clients.
        if self.max_days:
            self._restrict_cached_rows()
        rows = [dict(row, updated=int(updated_seconds(row["updated"]))) for row in self.rows.values()]
        # During a brief history outage AlertQueue may remember a previous event.
        # Only publish clickable alerts that still match a visible row.
        alerts = []
        for event in self.alerts.items:
            row = self.rows.get(event["id"])
            if row and row["token"] == _token(event):
                alerts.append({"id": row["id"], "token": row["token"]})
        return dict(type="snapshot", rows=rows, projects=self.projects, max_days=self.max_days,
                    sources=list(self.monitor.sources), source_counts=dict(self.source_counts),
                    warning=getattr(self.monitor, "warning", ""),
                    keep_active=self.keep_active,
                    selected=None if self.selected is None else sorted(self.selected),
                    alerts=alerts, notice=self.notice, error=self.error)

    def _select(self, keys, max_days, keep_active):
        if keys is not None and not isinstance(keys, list):
            raise ValueError("项目列表格式不正确")
        selected = None if keys is None else frozenset(keys)
        save_selection(self.preferences, selected, max_days, keep_active)
        self.selected, self.max_days, self.keep_active = selected, max_days, keep_active
        self.pending_side = None
        self.source_counts = {}
        self.alerts.restrict(selected)
        # If the next scan fails, neither the cached rows nor the observer may
        # continue exposing a project which the user just switched off.
        self._restrict_cached_rows()
        if self.monitor.rpc:
            self.monitor.rpc.update_targets([])

    def _matches(self, op, tid, token):
        row = self.rows.get(tid) if isinstance(tid, str) else None
        if not row or not self._in_scope(row, time.time()) or token != row["token"]:
            return False
        return op == "open" or any(item["id"] == tid and _token(item) == token
                                   for item in self.alerts.items)

    def _sources(self, values):
        sources = save_sources(self.preferences, values)
        if sources == self.monitor.sources:
            return
        self.monitor.sources = sources
        if "Codex" not in sources:
            self.pending_side = None
        self.source_counts = {}
        self.alerts.restrict_sources(sources)
        self._restrict_cached_rows()
        self.projects = []
        self.notice = ""
        if self.manage_observer:
            sync_observer(self.monitor)

    def _activate(self, op, tid, token, split=False, jump_id=None):
        # Compare both the displayed snapshot and a fresh sample. A mouse click
        # must never consume a replacement request from the same conversation.
        shown = self._matches(op, tid, token)
        self.refresh()
        if self.error or not shown or not self._matches(op, tid, token):
            return _message("会话状态已变化或无法核实，请刷新后重试")
        if op == "dismiss":
            self.alerts.dismiss(tid)
        else:
            self.pending_side = None
            name = self.rows[tid]["provider"]
            try:
                result = self.monitor.open(tid, split=True) if split and name == "Codex" else self.monitor.open(tid)
            except ParentOutOfScope as exc:
                return _message(str(exc))
            except Exception:
                if name == "Claude Code":
                    if self.rows[tid]["source"] == "桌面版":
                        return _message("无法打开 Claude 桌面版，请检查应用安装和会话是否仍可用")
                    return _message("无法恢复，请检查原项目目录和 Claude Code 命令")
                return _message(f"打开失败，请检查 {name} 客户端后重试")
            if name == "DSH":
                return _message("已请求打开 DSH，请在主窗口选择会话", False)
            if name == "Antigravity" and result:
                return _message(result, False)
            if split and isinstance(result, dict) and result.get("type") == "side_chat":
                # Launching the parent alone does not confirm that the side tab opened.
                # Event tokens survive a second click. Correlate each Windows
                # selection separately, including when the first reply is late.
                if isinstance(jump_id, str) and 0 < len(jump_id) <= 64:
                    result = dict(result, jump_id=jump_id)
                self.pending_side = tid, token, time.monotonic() + 30, result
                return dict(result, token=token)
            if not self.alerts.launched(tid):
                return _message("已请求打开主会话，请在摘要中选择对应的侧边聊天", False)
            if getattr(self.monitor, "simulation", False) is True:
                self.refresh()

    def command(self, cmd):
        """Process a single input. Return an optional message before the next snapshot."""
        op = cmd.get("op")
        if getattr(self.monitor, "simulation", False) is True and op not in ("open", "dismiss", "select", "refresh"):
            return _message("模拟窗口仅使用临时会话")
        if op in ("open", "dismiss"):
            return self._activate(op, cmd.get("id"), cmd.get("token"), cmd.get("split") is True,
                                  cmd.get("jump_id"))
        if op == "side_opened":
            self.refresh()
            if self.pending_side and self.pending_side[:2] == (cmd.get("id"), cmd.get("token")):
                target = self.pending_side[3]
                if target.get("jump_id") != cmd.get("jump_id"):
                    return None
                self.pending_side = None
                if self.monitor.side_matches(target):
                    self.alerts.opened(cmd["id"])
            return None
        message = None
        if op == "sources":
            try:
                self._sources(cmd.get("sources"))
            except (ValueError, TypeError, OSError):
                message = _message("来源未保存，请至少选择一个有效来源并检查目录权限")
        elif op == "select":
            try:
                self._select(cmd["keys"], cmd.get("max_days", self.max_days),
                             cmd.get("keep_active", self.keep_active))
            except (KeyError, ValueError, TypeError, OSError):
                message = _message("筛选未保存，请检查项目、天数和设置目录权限")
        elif op == "lab":
            if self.lab_thread is not None:
                message = _message(LAB + "正在运行，请稍候", False)
            else:
                self.lab_thread = threading.Thread(target=_run_lab, args=(self.inbox,), daemon=False)
                try:
                    self.lab_thread.start()
                    message = _message(LAB + "启动中…", False)
                except RuntimeError:
                    self.lab_thread = None
                    message = _message(LAB + "启动失败")
        elif op != "refresh":
            message = _message("无法识别操作")
        self.refresh()
        return message

    def lab_message(self, event):
        text, color, finished = event
        if finished:
            self.lab_thread.join()
            self.lab_thread = None
        return _message(LAB + text, finished and color == "#b32030")


def _read_commands(stream, inbox):
    try:
        for line in stream:
            try:
                cmd = json.loads(line.lstrip("\ufeff"))
            except (ValueError, RecursionError):
                cmd = {}
            if not isinstance(cmd, dict):
                cmd = {}
            if cmd.get("op") == "quit":
                break
            inbox.put(cmd)
    except (OSError, UnicodeError):
        pass
    finally:
        inbox.put(None)


def serve(monitor, preferences, source, sink):
    def emit(obj):
        line = json.dumps(obj, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n"
        try:
            sink.write(line)
            sink.flush()
        except OSError as exc:
            # A disconnected anonymous pipe may surface as EINVAL on Windows.
            raise BrokenPipeError from exc

    bridge = Bridge(monitor, preferences)
    bridge.manage_observer = True
    try:
        sync_observer(monitor)
        threading.Thread(target=_read_commands, args=(source, bridge.inbox), daemon=True).start()
        bridge.refresh()
        emit(bridge.snapshot())
        deadline = time.monotonic() + INTERVAL
        while True:
            try:
                cmd = bridge.inbox.get(timeout=max(0, deadline - time.monotonic()))
            except queue.Empty:
                cmd = {"op": "refresh"}
            if cmd is None:
                break
            if isinstance(cmd, tuple):  # Trusted in-process lab event, never JSON input.
                emit(bridge.lab_message(cmd))
                continue
            message = bridge.command(cmd)
            if message:
                emit(message)
            snapshot = bridge.snapshot()
            # Let clients distinguish a selection result (including a failed
            # save) from a periodic snapshot already in the pipe.
            ticket = cmd.get("ticket")
            if cmd.get("op") in ("select", "sources") and isinstance(ticket, str) and 0 < len(ticket) <= 64:
                snapshot["ticket"] = ticket
            emit(snapshot)
            deadline = time.monotonic() + INTERVAL
    finally:
        if monitor.rpc:
            monitor.rpc.close()


def main():
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8", errors="replace", newline="\n", write_through=True)
    try:
        if sys.argv[1:] in (["--claude-demo"], ["--antigravity-demo"]):
            if sys.argv[1] == "--antigravity-demo":
                from pulse_antigravity_demo import simulation
            else:
                from pulse_claude_demo import simulation
            with simulation() as (monitor, preferences):
                serve(monitor, preferences, sys.stdin, sys.stdout)
        else:
            serve(Monitor(), selection_path(), sys.stdin, sys.stdout)
    except (BrokenPipeError, KeyboardInterrupt):
        pass


if __name__ == "__main__":
    main()
