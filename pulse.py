"""Puppy for Windows and macOS. Read-only local session monitoring."""
import argparse
from collections import Counter, defaultdict, deque
from contextlib import ExitStack, closing
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import threading
import time
from pulse_attention import read_questions, hook_events, hook_attention, session_file
from pulse_antigravity import AntigravityIndex, open_manager
from pulse_claude import ClaudeIndex, open_claude
from pulse_projects import inventory, load_scope, project_key, recent_rows, selection_path, updated_seconds
from pulse_sources import (DEFAULT_SOURCES, PROVIDERS, DshIndex, load_sources, readonly,
                           save_sources, valid_id, workbuddy_sessions)
from pulse_notices import DesktopNotices
from pulse_rollout import RolloutReader

RANK = {s: i for i, s in enumerate(
    ("待审批", "待回复", "待确认", "核实审批", "失败", "权限检查", "重连中", "运行中", "待核实", "本轮结束", "已中断", "未知"))}
ALLOWED = {"Codex Desktop", "codex_work_desktop", None, ""}
END = {"completed": "本轮结束", "interrupted": "已中断", "failed": "失败"}


def codex_home():
    return Path(os.getenv("CODEX_HOME") or Path.home() / ".codex").resolve()


class ParentOutOfScope(ValueError):
    """A visible side chat cannot authorize opening an unselected project."""


def require_known(thread_id, rows):
    known = {r["id"]: r for r in rows if r.get("openable", True)}
    if not isinstance(thread_id, str) or thread_id not in known:
        raise ValueError("找不到这个本机桌面会话")
    row = known[thread_id]
    provider = row.get("provider", "Codex")
    if provider == "Codex" and valid_id(thread_id):
        # A side URI launches a standalone chat. Every ancestor up to the
        # desktop root must still belong to the selected projects.
        seen = {thread_id}
        while (parent := known[thread_id].get("parent_id")) is not None:
            if not valid_id(parent) or parent in seen:
                raise ValueError("侧边聊天的关联无效")
            if parent not in known or known[parent].get("provider", "Codex") != "Codex":
                raise ParentOutOfScope("主会话不在当前范围内，请同时选择主会话所在的项目")
            seen.add(parent)
            thread_id = parent
        return "codex://threads/" + thread_id
    prefix, _, tid = thread_id.partition(":")
    if provider == "WorkBuddy" and prefix == "workbuddy" and valid_id(tid):
        return "workbuddy://chat/" + tid
    if provider == "DSH" and prefix == "dsh" and valid_id(tid.removeprefix("session-")):
        return "dsh://open"
    if provider == "Antigravity" and prefix == "antigravity" and valid_id(tid):
        return "antigravity://"
    raise ValueError("找不到这个本机桌面会话")


def _tab_routes(home, parent):
    """Optional desktop layout, read only on a split-view click."""
    path = home / ".codex-global-state.sqlite"
    try:
        if path.is_file():
            with closing(readonly(path)) as db:
                row = db.execute("SELECT value FROM settings WHERE scope='atom' AND key=?",
                                 ("thread-tab-routes-v1:" + parent,)).fetchone()
            data = json.loads(row[0]) if row else None
            if isinstance(data, dict) and isinstance(data.get("routes"), list):
                return data
    except (OSError, sqlite3.Error, ValueError, TypeError, RecursionError):
        pass
    return {"routes": []}


def _label(text):
    return " ".join(text.split()) if isinstance(text, str) else ""


def _desktop_labels(sessions, catalog):
    """Only names for collision checks. Never inspect out-of-scope turns or send these maps to the UI."""
    names = defaultdict(dict)
    for s in sessions:
        if s["source"] != "vscode":
            continue
        tid, parent = s["id"], s["parent_id"]
        title = catalog[tid]["title"] if tid in catalog else None
        label = (s["name"] or title) if parent else (title or s["name"])
        names[parent][tid] = _label(label)
    return names


def _side_details(home, tid, parent, labels):
    """Use only labels from the verified root, including siblings hidden by a filter."""
    if parent == tid:
        return None
    roots = labels.get(None, {})
    main = roots.get(parent, "")
    unique = main and not any(k != parent and v.casefold() == main.casefold() for k, v in roots.items())
    names = labels.get(parent, {}).copy()
    layout = _tab_routes(home, parent)
    tab = None
    for route in layout["routes"]:
        if not isinstance(route, dict) or route.get("kind") != "local-side-chat":
            continue
        params = route.get("params")
        if (not isinstance(params, dict) or params.get("hostId") != "local"
                or params.get("sourceConversationId") != parent or params.get("attached") is not True):
            continue
        child, title = params.get("conversationId"), params.get("title")
        if not valid_id(child):
            continue
        if isinstance(title, str) and title.strip():
            names[child] = title.strip()
        if child == tid:
            tab = route.get("tabId")
    # Native accessibility names collapse whitespace. Compare the same way so
    # two similar sibling labels never cause a guessed selection.
    # A nested chat can only be auto-selected if a route explicitly places
    # it on this root. Otherwise leave selection to the user.
    title = _label(names.get(tid)) if unique else ""
    if any(other != tid and _label(label).casefold() == title.casefold() for other, label in names.items()):
        title = ""
    topology = layout.get("topology")
    right = topology.get("right") if isinstance(topology, dict) else None
    visible = (isinstance(tab, str) and bool(tab) and isinstance(right, dict)
               and right.get("open") is True and right.get("activeTabId") == tab
               and isinstance(right.get("tabIds"), list) and tab in right["tabIds"]
               and topology.get("rightPanelFullWidth") is False)
    return dict(type="side_chat", id=tid, parent_id=parent, parent_title=main,
                side_title=title, side_visible=bool(title and visible))


class Signals:
    """Per-connection App Server notifications. Never responds to a request."""
    approvals = {"item/commandExecution/requestApproval", "item/fileChange/requestApproval",
                 "item/permissions/requestApproval", "execCommandApproval", "applyPatchApproval"}
    questions = {"item/tool/requestUserInput"}

    def __init__(self):
        self.lock = threading.RLock()
        self.states = {}
        self.requests = {}
        self.turns = {}

    def clear(self):
        with self.lock:
            self.states.clear()
            self.requests.clear()
            self.turns.clear()

    def sync_turn(self, tid, turn, terminal=False):
        with self.lock:
            previous = self.turns.get(tid)
            if terminal or (previous and previous != turn):
                self._forget(tid)
                self.states.pop(tid, None)
            if turn:
                self.turns[tid] = turn

    def feed(self, message):
        with self.lock:
            self._feed(message)

    def _feed(self, message):
        method = message.get("method")
        p = message.get("params") or {}
        tid = p.get("threadId") or p.get("conversationId")
        if not valid_id(tid):
            return
        now = time.monotonic()
        wire_turn = p.get("turnId") or (p.get("turn") or {}).get("id")
        if method == "turn/started":
            self.sync_turn(tid, wire_turn)
            return
        if wire_turn and tid in self.turns and self.turns[tid] != wire_turn:
            return
        if wire_turn:
            self.turns[tid] = wire_turn
        if method == "thread/status/changed":
            status = p.get("status") or {}
            flagset = set(status.get("activeFlags") or [])
            kind = status.get("type")
            if kind == "active":
                for key, (reason, _) in list(self.requests.items()):
                    if key[0] == tid and reason not in flagset:
                        del self.requests[key]
            else:
                self._forget(tid)
            self.states[tid] = (kind, flagset, now)
        elif method in self.approvals | self.questions and message.get("id") is not None:
            reason = "waitingOnApproval" if method in self.approvals else "waitingOnUserInput"
            self.requests[tid, message["id"]] = (reason, now)
        elif method == "serverRequest/resolved":
            item = self.requests.pop((tid, p.get("requestId")), None)
            if item and tid in self.states:
                self.states[tid][1].discard(item[0])
        elif method in {"turn/completed", "thread/closed", "thread/archived"}:
            self._forget(tid)
            self.states.pop(tid, None)

    def _forget(self, tid):
        for key in list(self.requests):
            if key[0] == tid:
                del self.requests[key]

    def current(self, tid):
        with self.lock:
            now = time.monotonic()
            kind, flags, stamp = self.states.get(tid, (None, set(), 0))
            if now-stamp > 12:
                kind, flags = None, set()
            flags = set(flags)
            flags.update(reason for (key, _), (reason, t) in self.requests.items()
                         if key == tid and now-t < 12)
        if "waitingOnApproval" in flags:
            return "待审批", "明确权限请求" + ("，另有问题" if "waitingOnUserInput" in flags else "")
        if "waitingOnUserInput" in flags:
            return "待回复", "明确的输入请求"
        if kind == "active":
            return "运行中", "实时状态 active"
        if kind == "systemError":
            return "待核实", "Codex 报告系统错误，暂时无法确认本轮状态"
        return None


class ReviewCounter:
    """Only aggregate auto reviews. These log records lack a reliable thread id."""
    events = ("item/autoApprovalReview/started", "item/autoApprovalReview/completed",
              "autoApprovalReview/strictReviewRequired")

    def __init__(self, home):
        self.path, self.cursor, self.last = home/"logs_2.sqlite", None, None

    def poll(self):
        if not self.path.is_file():
            return []
        with closing(readonly(self.path)) as c:
            high = c.execute("SELECT IFNULL(MAX(id),0) FROM logs").fetchone()[0]
            if self.cursor is None:
                self.cursor = high
                return []
            lo = self.cursor if high >= self.cursor else 0
            rows = c.execute("""SELECT ts, substr(feedback_log_body,1,100)
                FROM logs WHERE id>? AND id<=? AND target='codex_app_server::outgoing_message'
                AND feedback_log_body LIKE 'app-server event: %ApprovalReview/%'
                ORDER BY id""", (lo, high))
            changes = []
            for stamp, body in rows:
                for event in self.events:
                    if body.startswith("app-server event: " + event + " "):
                        self.last = (stamp, event)
                        changes.append(self.last)
            self.cursor = high
            return changes


def recent_progress(history, windows, now):
    """Keep current-turn progress for its own 90 seconds, independent of log availability."""
    result = {}
    try:
        fields = {r[1] for r in history.execute("PRAGMA table_info(thread_items)")}
        # One lookup per indexed (thread, turn). Filter each clock before MAX
        # so an item recorded after the snapshot cannot hide an earlier item.
        columns = ", ".join(
            f"MAX(CASE WHEN {k} BETWEEN :since AND :now THEN {k} END)"
            for k in ("created_at_ms", "started_at_ms", "completed_at_ms") if k in fields)
        if not columns:
            return result
        query = f"""SELECT {columns} FROM thread_items
                    WHERE thread_id=:tid AND turn_id=:turn"""
        for tid, (turn_id, since) in windows.items():
            latest = history.execute(query, {"tid": tid, "turn": turn_id,
                "since": since * 1000, "now": now * 1000}).fetchone()
            progress = max((t for t in latest if isinstance(t, (int, float))), default=0)
            if progress:
                result[tid] = progress / 1000
    except sqlite3.Error:
        pass
    return result


def retry_activity(home, history, turns, now, rollout_progress=None):
    """Return (last activity, still retrying) for selected desktop turns only."""
    windows = {}
    for tid, turn in turns.items():
        start = updated_seconds(turn["started_at"])
        if 0 < start <= now and turn["turn_id"]:
            windows[tid] = (turn["turn_id"], max(start, now - 90))
    if not windows:
        return {}
    progress = recent_progress(history, windows, now) if history is not None else {}
    for tid, stamp in (rollout_progress or {}).items():
        if tid in windows and windows[tid][1] <= stamp <= now:
            progress[tid] = max(progress.get(tid, 0), stamp)
    result = {tid: (stamp, False) for tid, stamp in progress.items()}
    try:
        with closing(readonly(home / "logs_2.sqlite")) as logs:
            logs.execute("PRAGMA busy_timeout=30")
            # The current schema has a (thread_id, ts, ts_nanos, id) index.
            # Bound the lookup on older databases without that index.
            indexed = any(r[1] == "idx_logs_thread_id_ts" for r in logs.execute("PRAGMA index_list(logs)"))
            tail = "" if indexed else "AND rowid > (SELECT MAX(rowid) - 2048 FROM logs)"
            nanos = any(r[1] == "ts_nanos" for r in logs.execute("PRAGMA table_info(logs)"))
            fraction = "COALESCE(ts_nanos,0)/1e9" if nanos else "0"
            order = "ts_nanos DESC," if nanos else ""
            # Test the latest event, including failures. No log text leaves SQLite.
            query = f"""SELECT ts + {fraction}, instr(feedback_log_body,'retrying response stream') > 0
                FROM logs WHERE thread_id=? AND ts BETWEEN ? AND ?
                AND ts + {fraction} BETWEEN ? AND ?
                AND target='codex_core::responses_retry' {tail}
                ORDER BY ts DESC,{order}id DESC LIMIT 1"""
            for tid, (_, since) in windows.items():
                event = logs.execute(query, (tid, int(since), int(now), since, now)).fetchone()
                # A retry can itself touch the rollout file. Only newer items
                # of this exact turn are evidence that the stream resumed.
                if event and event[1] and event[0] >= progress.get(tid, 0):
                    result[tid] = (event[0], True)
    except (OSError, sqlite3.Error):
        # This optional database may be locked, missing, or use an older schema.
        pass
    return result


def classify(live, turn, stamp, now):
    if not turn:
        return ("待核实", "桌面有活动，但还没读到本轮记录") if live else ("未知", "没有本轮索引")
    status = turn["status"]
    if status in END:
        if live and live > (turn["completed_at"] or 0) + 1:
            return "待核实", "上轮已结束，正在等待新一轮记录"
        return END[status], "本轮 " + status
    if status == "inProgress":
        if live and now - max(stamp, live) < 1800:
            return "运行中", "桌面活动与本轮一致"
        if now-stamp < 90:
            return "运行中", "最近活动推断"
        return "待核实", "本轮没有结束记录，最近 90 秒也没有检测到进展"
    return "未知", "不认识的本轮状态"


def discover_sessions(db, catalog, workers=False):
    """Resolve desktop roots and attached user chats before applying project filters."""
    fields = {r[1] for r in db.execute("PRAGMA table_info(threads)")}
    parent = "attached_thread_parent_id" if "attached_thread_parent_id" in fields else "NULL"
    kind = "thread_source" if "thread_source" in fields else "'user'"
    sources = "source='vscode'" + (" OR source LIKE '%subagent%'" if workers else "")
    query = f"""SELECT id, substr(name,1,160) AS name, cwd, updated_at, originator,
                       source, rollout_path, {parent} AS parent_id, {kind} AS kind
                FROM threads WHERE archived=0 AND ({sources})"""
    pending, attached, tasks = deque(), defaultdict(list), []
    for row in db.execute(query):
        tid = row["id"]
        if not valid_id(tid):
            continue
        if row["source"] != "vscode":
            tasks.append(row)
            continue
        if row["originator"] not in ALLOWED:
            continue
        if not row["cwd"] and tid in catalog:
            row = dict(row, cwd=catalog[tid]["cwd"])
        parent_id = row["parent_id"]
        if parent_id is None:
            if tid in catalog:
                pending.append(row)
        elif row["kind"] == "user" and valid_id(parent_id):
            attached[parent_id].append(row)

    # Side chats often have no catalog entry. Only follow explicit links from
    # verified roots. Orphans, cycles and diagnostic workers cannot seed a tree.
    sessions = []
    while pending:
        row = pending.popleft()
        sessions.append(row)
        children = attached.pop(row["id"], ())
        if children:
            # Bind clicks to the entire route even when a filtered ancestor
            # moves. Compute it once per parent, with bounded space per row.
            prefix = row["parent_path"] if row["parent_id"] else ""
            path = hashlib.sha256((prefix + "/" + row["id"]).encode("utf-8")).hexdigest()
            for child in children:
                pending.append(dict(child, cwd=child["cwd"] or row["cwd"], parent_path=path))
    return sessions + tasks


class Monitor:
    def __init__(self, home=None, workers=False, *, dsh_home=None, workbuddy_home=None,
                 claude_home=None, claude_desktop_home=None, antigravity_home=None):
        self.home = (Path(home) if home else codex_home()).resolve()
        self.sources = DEFAULT_SOURCES
        self.dsh = DshIndex(dsh_home)
        self.workbuddy_home = workbuddy_home
        self.claude = ClaudeIndex(claude_home, claude_desktop_home)
        self.antigravity = AntigravityIndex(antigravity_home)
        self._claude_targets = {}
        self.warning = ""
        self.workers = workers
        self.signals = Signals()
        self.reviews = ReviewCounter(self.home)
        self.notices = DesktopNotices()
        self.rollouts = RolloutReader(self.home)
        self.event_log = []
        self.rpc = None
        self.projects = {}
        self._cache = ()
        self._labels = {}
        self._question_ids = {}
        self._cache_lock = threading.Lock()
        self.notice = "实时审批未连接"

    def _catalog(self):
        with closing(readonly(self.home / "sqlite/codex.db")) as c:
            catalog = {x["thread_id"]: x for x in c.execute("""
                SELECT thread_id, substr(display_title,1,160) AS title, cwd
                FROM local_thread_catalog WHERE host_id='local' AND source_kind='vscode'
                AND (originator IS NULL OR originator IN ('','Codex Desktop','codex_work_desktop'))""")
                       if valid_id(x["thread_id"])}
            try:
                live = {r[0]:r[1]/1000 for r in c.execute(
                    "SELECT thread_id,MAX(observed_at_ms) FROM active_chat_turns GROUP BY thread_id")}
            except sqlite3.OperationalError:
                live = {}
        return catalog, live

    def _codex_rows(self, selected, now):
        catalog, live = self._catalog()
        rows = []
        events, hooks_notice = hook_events(self.home, now)
        hook_states = {}
        with closing(readonly(self.home / "state_5.sqlite")) as c:
            sessions = discover_sessions(c, catalog, self.workers)
        # Windows title matching must remain unambiguous across the whole desktop.
        labels = _desktop_labels(sessions, catalog) if any(s["parent_id"] for s in sessions) else {}
        # Keep the picker complete, but only inspect turns and questions in scope.
        entries = [dict(id=s["id"], cwd=s["cwd"] or (catalog[s["id"]]["cwd"] if s["id"] in catalog else ""),
                        updated_at=s["updated_at"]) for s in sessions]
        keys = {e["id"]: project_key(e["cwd"]) for e in entries}
        if selected is not None:
            sessions = [s for s in sessions if keys[s["id"]] in selected]
        desktop_ids = {s["id"] for s in sessions if s["source"] == "vscode"}
        questions = {}
        with ExitStack() as stack:
            try:
                c = stack.enter_context(closing(readonly(self.home / "thread_history_1.sqlite")))
                c.execute("BEGIN")
                turns = {s["id"]:c.execute("""SELECT status,started_at,completed_at,turn_id
                         FROM thread_turns WHERE thread_id=? ORDER BY rollout_ordinal DESC LIMIT 1""",
                         (s["id"],)).fetchone() for s in sessions}
            except sqlite3.OperationalError:
                c, turns = None, {}
            recovered = self.rollouts.reconcile(c, sessions, turns, live, now)
            retries = retry_activity(self.home, c, {
                tid: turn for tid, turn in turns.items() if tid in desktop_ids and turn
                and turn["status"] == "inProgress" and turn["completed_at"] is None
            }, now, recovered)
            if c is not None:
                for tid, turn in turns.items():
                    if turn and turn["status"] == "inProgress":
                        try:
                            questions[tid] = read_questions(c, tid, turn, with_keys=True)
                        except sqlite3.OperationalError:
                            questions[tid] = None  # Keep independently recovered turn status.
                for s in sessions:
                    turn = turns.get(s["id"])
                    if not turn:
                        continue
                    values = events.get((s["id"],turn["turn_id"]))
                    if values:
                        hook_states[s["id"]] = hook_attention(c,self.home,s,turn,values,now,self.notices)
            q_ok = c is not None and bool(turns) and None not in questions.values()
        # A locked question index is not evidence of an answer. A rollout can
        # still identify the exact active turn. Never carry IDs into a new turn.
        remembered = {}
        for tid, turn in turns.items():
            if not turn or turn["status"] != "inProgress" or not turn["turn_id"]:
                continue
            identity = (tid, turn["turn_id"], keys[tid])
            ids = questions.get(tid)
            if ids is None:
                ids = self._question_ids.get(identity)
            if ids:
                remembered[identity] = ids
        self._question_ids = remembered
        if self.rpc:
            self.rpc.update_targets([tid for tid in desktop_ids if tid in live or
                (turns.get(tid) and turns[tid]["status"] == "inProgress")])
        for s in sessions:
            tid = s["id"]
            cat = catalog.get(tid)
            worker = tid not in desktop_ids
            key = keys[tid]
            title = (cat["title"] if cat else None) or s["name"] or ("子任务 " if worker else "会话 ") + tid[-6:]
            if not worker and s["parent_id"] is not None:
                title = "侧边聊天 · " + title
            turn = turns.get(tid)
            stamp = max(updated_seconds(s["updated_at"]), recovered.get(tid, 0))
            if turn:
                stamp = max(stamp, updated_seconds(turn["completed_at"] or turn["started_at"]))
            if tid not in recovered and turn and turn["status"] == "inProgress":
                try:
                    path = session_file(self.home, s["rollout_path"])
                    if path is not None:
                        stamp = max(stamp, path.stat().st_mtime)
                except (OSError, ValueError, TypeError):
                    pass
            waiting_for_index = (turn and turn["status"] in END and
                                 live.get(tid, 0) > (turn["completed_at"] or 0) + 1)
            if turn and not waiting_for_index:
                self.signals.sync_turn(tid, turn["turn_id"], turn["status"] in END)
            activity, retrying = retries.get(tid, (0, False))
            stamp = max(stamp, activity)
            state = self.signals.current(tid) if (not turn or waiting_for_index or turn["status"] not in END) else None
            # A metadata edit or a copied log is not proof of progress on this turn.
            activity_stamp = max(turn["started_at"], recovered[tid], activity) if tid in recovered else stamp
            status, evidence = state or classify(live.get(tid), turn, activity_stamp, now)
            source = "实时" if state else ("会话日志" if tid in recovered else "子任务" if worker else "本机")
            if retrying and status in {"运行中", "待核实"}:
                status, evidence, source = "重连中", "本轮响应中断，Codex 正在自动重试", "本机"
            pending = status in {"待审批","待回复"}
            hook = hook_states.get(tid)
            if hook and not pending and not (state and hook[0] in ("核实审批","权限检查")):
                status,evidence,pending = hook
                source = "Hook"
            question_ids = remembered.get((tid, turn["turn_id"], key), ()) if turn else ()
            unanswered = len(question_ids)
            if unanswered:
                if status == "待审批":
                    evidence = f"权限请求，另有 {unanswered} 个问题"
                else:
                    status = "待回复"
                    evidence = f"{unanswered} 个未答问题 · 任务可继续"
                    if hook and hook[0] == "核实审批":
                        evidence = f"{unanswered} 个未答问题 · 另需核实权限"
                    source = "异步提问"
                    pending = True
                if questions.get(tid) is None:
                    evidence += " · 问题索引暂不可用，沿用上次记录"
            # Use identifiers only, never the request text, to distinguish successive prompts.
            request_ids = question_ids
            if turn and status in {"核实审批", "待审批", "待回复"}:
                kind = "question" if status == "待回复" else "permission"
                latest = next(((call or stamp) for stamp, name, call in
                               reversed(events.get((tid, turn["turn_id"]), ())) if name == kind), None)
                if latest is not None:
                    request_ids += ((kind, latest),)
            rows.append(dict(id=tid, provider="Codex", project_key=key,
                             title=title, status=status, updated=stamp,
                             pending=pending, evidence=evidence,
                             source=source, questions=unanswered,
                             openable=not worker, request_ids=request_ids,
                             completed_at=turn["completed_at"] if turn else None,
                             turn=turn["turn_id"] if turn else None))
            if not worker and s["parent_id"] is not None:
                rows[-1]["parent_id"] = s["parent_id"]
                rows[-1]["parent_path"] = s["parent_path"]
        # Automatic review events have no project attribution.
        try:
            self.event_log = self.reviews.poll() if selected is None else []
        except sqlite3.Error:
            self.event_log = []
        self.notice = ("问题监听中" if q_ok else "问题索引不可用") + " · " + (
            self.rpc.state if self.rpc else hooks_notice)
        if not sessions:
            self.notice = "暂无匹配的会话"
        if selected is None and self.reviews.last and now-self.reviews.last[0] < 16:
            event = self.reviews.last[1]
            self.notice = {"started":"全局自动审查中", "completed":"全局自动审查结束",
                           "strictReviewRequired":"全局严格审查"}[event.split("/")[-1]]
        return rows, entries, labels

    def snapshot(self, selected=None):
        now = time.time()
        labels = {}
        rows, entries, notices, warnings, errors = [], [], [], [], []
        self.event_log = []
        for name in self.sources:
            try:
                if name == "Codex":
                    codex, projects, labels = self._codex_rows(selected, now)
                    rows.extend(codex)
                    entries.extend(projects)
                    notices.append(self.notice)
                    continue
                warning = ""
                if name == "DSH":
                    extra, warning = self.dsh.read()
                elif name == "Claude Code":
                    extra, warning = self.claude.read(now)
                elif name == "Antigravity":
                    extra, warning = self.antigravity.read(now)
                elif name == "WorkBuddy":
                    extra = workbuddy_sessions(self.workbuddy_home)
                else:
                    raise ValueError("无法识别会话来源")
                if warning:
                    warnings.append(warning)
                notices.append(f"{name} {len(extra)} 条")
                entries.extend(extra)
                rows.extend(extra)
            except (OSError, sqlite3.Error, ValueError, KeyError, TypeError, AttributeError, RecursionError) as exc:
                errors.append(exc)
                if name == "Antigravity" and isinstance(exc, FileNotFoundError):
                    warnings.append("未找到 Antigravity 桌面会话")
                else:
                    warnings.append(name + " 索引不可用")
                if name == "Codex" and self.rpc:
                    self.rpc.update_targets([])
        if "Codex" not in self.sources:
            self._question_ids.clear()
        self.warning = " · ".join(warnings)
        if errors and len(errors) == len(self.sources):
            raise errors[0]
        projects, keys = inventory(entries, {}, now)
        if selected is not None:
            rows = [row for row in rows if keys[row["id"]] in selected]
        targets = {}
        for row in rows:
            key = keys[row["id"]]
            row["project_key"], row["project"] = key, projects[key].label
            if row["provider"] == "Claude Code":
                targets[row["id"]] = (row["cwd"], row["source"] == "VS Code", row.get("desktop_id"))
            row.pop("cwd", None)
            row.pop("updated_at", None)
            if row["provider"] != "Codex" and row["status"] == "运行中" and now-row["updated"] > 1800:
                row["status"], row["evidence"] = "待核实", "运行状态长时间未更新"
        rows.sort(key=lambda r:(RANK[r["status"]], -r["updated"], r["id"]))
        self.notice = " · ".join(warnings + notices)
        with self._cache_lock:
            self.projects = projects
            self._claude_targets = targets
            self._cache, self._labels = tuple(rows), labels
        return rows

    def side_matches(self, target):
        """Recheck a reported selection without launching anything a second time."""
        if not target.get("side_title"):
            return False
        with self._cache_lock:
            rows, labels = self._cache, self._labels
        tid = target["id"]
        try:
            root = require_known(tid, rows).removeprefix("codex://threads/")
        except ValueError:
            return False
        if root != target["parent_id"]:
            return False
        current = _side_details(self.home, tid, root, labels)
        return bool(current and current["parent_title"] == target["parent_title"]
                    and current["side_title"] == target["side_title"])

    def open(self, thread_id, *, split=False):
        with self._cache_lock:
            rows, labels = self._cache, self._labels
            target = self._claude_targets.get(thread_id) if "Claude Code" in self.sources else None
        if target:
            open_claude(thread_id.removeprefix("claudecode:"), *target)
            return "已请求恢复 Claude Code 会话 · " + thread_id[-6:]
        uri = require_known(thread_id, rows)
        if uri == "antigravity://":
            if "Antigravity" not in self.sources:
                raise ValueError("未启用 Antigravity")
            return open_manager()
        root = uri.removeprefix("codex://threads/")
        is_side = uri.startswith("codex://threads/") and root != thread_id
        details = _side_details(self.home, thread_id, root, labels) if split and is_side else None
        if sys.platform == "darwin":
            # Never pass a user-supplied URL or the bridge's stdio to Launch Services.
            subprocess.run(["/usr/bin/open", uri], check=True, timeout=5,
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            os.startfile(uri)
        if uri == "dsh://open":
            return "已请求打开 DSH，请在主窗口选择会话"
        if is_side and not split:
            return "已请求打开主会话，请在摘要中选择对应的侧边聊天"
        system = "macOS" if sys.platform == "darwin" else "Windows"
        return details or f"已向 {system} 请求打开会话 · " + thread_id[-6:]


def brief(rows):
    return {"sessions":len(rows), "projects":len({s["project_key"] for s in rows}),
            "states":dict(Counter(s["status"] for s in rows))}


def watch(monitor, seconds, interval=.75, selected=None, max_days=0, keep_active=False):
    until = time.monotonic()+seconds
    old = {}
    first = True
    def log(*args):
        print(datetime.now().isoformat(timespec="seconds"), *args, flush=True)
    while True:
        rows = recent_rows(monitor.snapshot(selected), max_days, keep_active)
        new = {r["id"]:(r["status"],r["turn"],r["evidence"]) for r in rows}
        if first:
            log("初始", brief(rows), monitor.notice)
        for row in rows:
            tid = row["id"]
            if (not first or row["status"] in {"运行中", "重连中"} or row["pending"]) and old.get(tid)!=new[tid]:
                log(tid[-6:], row["source"], old.get(tid, ("新发现",))[0], "→",
                    row["status"], row["evidence"])
        for tid in old.keys()-new.keys():
            log(tid[-6:], "离开目录")
        for _, event in monitor.event_log:
            log("全局",event,"无线程归属")
        first, old = False, new
        if time.monotonic() >= until:
            return
        time.sleep(interval)


def main():
    if sys.stdout and not sys.stdout.isatty():
        sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description="Puppy · 本机桌面会话验证")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--summary",action="store_true",help="输出脱敏统计")
    mode.add_argument("--watch",type=float,metavar="SECONDS",help="监听并打印脱敏变更")
    mode.add_argument("--open",metavar="THREAD_ID",help="只允许打开已发现的本地线程")
    source_names = {name.lower().replace(" ", ""): name for name in PROVIDERS}
    mode.add_argument("--set-sources", nargs="+", choices=PROVIDERS,
                      type=lambda s: source_names.get(s.lower().replace(" ", ""), s),
                      help="保存要监听的会话来源")
    mode.add_argument("--probe-approval",action="store_true",help="隔离的 App Server 审批实验")
    mode.add_argument("--check-proxy",action="store_true",help="检查是否存在共享的 App Server")
    mode.add_argument("--tk", action="store_true", help="使用原版 Tk 兼容窗口")
    p.add_argument("--include-workers",action="store_true",help="仅供 --watch 诊断子任务")
    args=p.parse_args()
    if args.include_workers and args.watch is None:
        p.error("--include-workers 仅用于 --watch")
    if args.set_sources:
        print("已保存会话来源 · " + "、".join(save_sources(selection_path(), args.set_sources)))
        return
    if sys.platform == "darwin" and args.tk:
        p.error("Tk 兼容浮窗仅支持 Windows。请去掉 --tk 启动 Mac 原生版。")
    if args.probe_approval:
        from approval_probe import run_probe
        tracker=Signals()
        observed=[]
        def receive(msg):
            tracker.feed(msg)
            tid=msg.get("params",{}).get("threadId")
            current=tracker.current(tid)
            label=current[0] if current else "无明确待办"
            observed.append(label)
            print(msg.get("method"),"→",label,flush=True)
        report = run_probe(emit=receive)
        if not report["ok"] or "待审批" not in observed or observed[-1]=="待审批":
            raise RuntimeError("未观测到完整审批周期")
        print("同实例 loaded/list 匹配", report.get("visible_to_list"),
              "· read 读取待审批", report.get("visible_to_read"))
        print("隔离实验通过 · 命令被拒绝，未执行 · 已回到 idle")
        return
    gui = not args.tk and not args.summary and args.watch is None and not args.open and not args.check_proxy
    if sys.platform == "darwin" and gui:
        builder = Path(__file__).resolve().parent / "macos" / "build.py"
        raise SystemExit(subprocess.call([sys.executable, "-B", str(builder), "--run"]))
    if os.name == "nt" and gui:
        from pulse_desktop import launch
        if launch():
            return
    monitor=Monitor(workers=args.include_workers)
    if not args.check_proxy:
        try:
            monitor.sources = load_sources(selection_path())
        except (ValueError, OSError):
            p.error("来源设置无法读取，请用 --set-sources 重新选择")
    if args.summary or args.watch is not None or args.open:
        try:
            selected, max_days, keep_active = load_scope(selection_path())
        except (ValueError, OSError):
            p.error("项目设置无法读取，请在 Puppy 窗口中重新选择项目")
    if args.summary:
        print(json.dumps(brief(recent_rows(monitor.snapshot(selected), max_days, keep_active)), ensure_ascii=False))
    elif args.open:
        rows = recent_rows(monitor.snapshot(selected), max_days, keep_active)
        if not any(r["id"] == args.open for r in rows):
            p.error("当前监控范围内没有这个会话")
        try:
            print(monitor.open(args.open))
        except ParentOutOfScope as exc:
            p.error(str(exc))
    else:
        from pulse_rpc import Observer, available
        if args.check_proxy or ("Codex" in monitor.sources and available(monitor.home)):
            monitor.rpc = Observer(monitor)
            if args.check_proxy:
                monitor.snapshot()
            monitor.rpc.start()
        try:
            if args.check_proxy:
                end=time.monotonic()+6
                while time.monotonic()<end and monitor.rpc.state=="未连接":
                    time.sleep(.1)
                print(monitor.rpc.state)
                if not monitor.rpc.connected:
                    raise SystemExit(2)
            elif args.watch is not None:
                watch(monitor,args.watch,selected=selected,max_days=max_days,keep_active=keep_active)
            else:
                from pulse_ui import run
                run(monitor,monitor.open)
        finally:
            if monitor.rpc:
                monitor.rpc.close()


if __name__ == "__main__":
    if sys.version_info[:2] != (3, 12):
        raise SystemExit("Puppy 源码版需要 Python 3.12。请使用 Puppy.cmd 或 Puppy-Mac.command 启动。")
    try:
        main()
    except KeyboardInterrupt:
        pass
