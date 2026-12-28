"""Observe structured desktop questions without persisting prompts or answers."""
import json
import re
import sqlite3
from contextlib import closing
from pathlib import Path


REPLY = re.compile(
    r"\s*<send_user_message_question_reply>\s*(.*?)\s*</send_user_message_question_reply>\s*",
    re.DOTALL,
)


def answered_keys(data):
    """Match the desktop's exact reply envelope, never free text containing a question."""
    content = data.get("content")
    if not isinstance(content, list):
        return
    for part in content:
        if not isinstance(part, dict) or not isinstance(part.get("text"), str):
            continue
        match = REPLY.fullmatch(part["text"])
        if not match:
            continue
        try:
            replies = json.loads(match[1])
        except ValueError:
            continue
        if not isinstance(replies, list):
            continue
        for reply in replies:
            if not isinstance(reply, dict) or "answer" not in reply:
                continue
            try:
                key = json.loads(reply["questionItemId"])
            except (KeyError, TypeError, ValueError):
                continue
            if (isinstance(key, list) and len(key) == 3 and key[0]=="request_user_input_async"
                    and isinstance(key[1], str)
                    and type(key[2]) is int and key[2] >= 0):
                yield key[1], key[2]


def pending_questions(items, *, with_keys=False):
    pending = set()
    for kind, row_id, body in items:
        try:
            data = json.loads(body)
        except (TypeError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        if kind == "agentMessage" and data.get("delivery") == "async":
            questions = data.get("questions")
            item_id = data.get("id") or row_id
            if not isinstance(questions, list) or not isinstance(item_id, str):
                continue
            pending.update((item_id, i) for i, q in enumerate(questions)
                           if isinstance(q, dict) and q.get("title"))
        elif kind == "userMessage" and pending:
            pending.difference_update(answered_keys(data))
    return tuple(sorted(pending)) if with_keys else len(pending)


def read_questions(db, tid, turn, *, with_keys=False):
    if not turn or turn["status"] != "inProgress":
        return () if with_keys else 0
    # Scope by (thread, turn). SQLite filters ordinary messages before any text
    # crosses the boundary. No prompt or reply is logged or written to disk.
    try:
        rows = db.execute("""
          SELECT item_type, item_id, item_json FROM thread_items
          WHERE thread_id=? AND turn_id=? AND (
            (item_type='agentMessage' AND json_valid(item_json)
              AND json_extract(item_json,'$.delivery')='async'
              AND json_array_length(item_json,'$.questions')>0)
            OR (item_type='userMessage'
              AND instr(item_json,'<send_user_message_question_reply>')>0)
          ) ORDER BY rollout_ordinal
        """, (tid, turn["turn_id"]))
        return pending_questions(rows, with_keys=with_keys)
    except sqlite3.OperationalError as exc:
        # Missing JSON functions should not hide an otherwise readable turn index.
        if any(reason in str(exc) for reason in ("no such table", "no such column", "no such function")):
            return None
        raise


def hook_events(home, now):
    """Recent events only. A registration on disk does not imply the hook is trusted."""
    cache = home / "pulse-observer" / "events.sqlite"
    if not cache.is_file():
        registered = False
        try:
            registered = ("pulse_listener.py" in (home/"hooks.json").read_text(encoding="utf-8-sig")
                          and (cache.parent/"pulse_listener.py").is_file())
        except (OSError, UnicodeError):
            pass
        return {}, ("Hook 未见事件" if registered else "未安装 Hook")
    result = {}
    try:
        with closing(sqlite3.connect(cache.resolve().as_uri()+"?mode=ro",uri=True,timeout=.1)) as c:
            for stamp,tid,turn,kind,call in c.execute("""
                SELECT t,tid,turn,kind,call FROM pulse_events
                WHERE t BETWEEN ? AND ? ORDER BY t,rowid""",(now-86400, now+1)):
                result.setdefault((tid,turn),[]).append((stamp,kind,call))
    except (OSError,sqlite3.Error):
        return {}, "Hook 索引不可用"
    return result, "Hook 有记录" if result else "Hook 未见近期事件"


def session_file(home, path):
    """Accept local POSIX or Windows rollouts only beneath the resolved home's sessions."""
    def normalize(value):
        raw = str(value)
        if re.match(r"^\\\\\?\\[A-Za-z]:\\", raw):
            raw = raw[4:]
        return Path(raw)
    file = normalize(path)
    if not file.is_absolute() or file.suffix != ".jsonl":
        return None
    try:
        file = normalize(file.resolve())
    except (OSError, RuntimeError, ValueError):  # Includes broken symlink loops.
        return None
    if file.suffix == ".jsonl" and file.is_relative_to(normalize(home) / "sessions"):
        return file
    return None


def reviewer(db, home, path, tid, turn_id):
    """Only use a turn-scoped, exact reviewer. Never inherit another turn's policy."""
    try:
        pos = db.execute("""SELECT rollout_byte_offset FROM thread_turns
                       WHERE thread_id=? AND turn_id=?""",(tid,turn_id)).fetchone()
        if not pos or pos[0] is None or not path:
            return None
        path = session_file(home, path)
        if path is None:
            return None
        with path.open("rb") as fp:
            fp.seek(pos[0])
            # A first desktop turn can include >96 KiB of setup before turn_context.
            # Stop as soon as its own record is found; never inherit a later turn.
            remaining = 1024*1024
            for _ in range(48):
                line = fp.readline(remaining)
                if not line:
                    break
                remaining -= len(line)
                if b'"turn_context"' not in line:
                    continue
                doc = json.loads(line)
                p = doc.get("payload", {})
                if doc.get("type")=="turn_context":
                    return p.get("approvals_reviewer") if p.get("turn_id")==turn_id else None
    except (sqlite3.Error,OSError,ValueError,TypeError,AttributeError):
        pass
    return None


def hook_attention(db, home, thread, turn, events, now, notices=None):
    """Corroborate open permission hooks before marking them as human approvals."""
    if not turn or turn["status"]!="inProgress" or not events:
        return None
    pending = set()
    permissions = {}
    for stamp,kind,call in events:
        if kind == "question":
            pending.add(call)
        elif kind == "answered":
            pending.discard(call)
        elif kind == "permission":
            permissions[call] = stamp
    tid, turn_id = thread["id"], turn["turn_id"]
    if not pending and not permissions:
        return None
    try:
        # Exact item matches are usable even if other tools run concurrently.
        # Without a call ID, only use later activity to drop a tentative alert,
        # never to claim that a decision was made.
        last = 0
        for item_id, etype, stamp in db.execute("""
            SELECT item_id,item_type,completed_at_ms FROM thread_items
            WHERE thread_id=? AND turn_id=? AND completed_at_ms IS NOT NULL
              AND item_type IN ('commandExecution','fileChange','mcpToolCall',
                                'agentMessage','userMessage','dynamicToolCall')""",(tid,turn_id)):
            if item_id:
                permissions.pop(item_id,None)
                pending.discard(item_id)
            last = max(last,(stamp or 0)/1000)
        if "" in permissions and last >= permissions[""]:
            permissions.pop("")
        if "" in pending and last >= events[-1][0]:
            pending.discard("")
    except sqlite3.Error:
        # Different or unsupported schema. Do not infer permission status.
        permissions.clear()
    if pending:
        return "待回复", "同步提问已发出 · Hook", True
    if not permissions:
        return None
    age = now - max(permissions.values())
    policy = reviewer(db,home,thread["rollout_path"],tid,turn_id)
    if (0<=age<=1800 and policy=="user" and notices is not None and
            notices(tid,turn_id,max(permissions.values()),now)):
        return "待审批", "本轮人工审批请求与桌面审批通知匹配", True
    if policy in ("auto_review","guardian_subagent","guardian"):
        if age <= 45:
            return "权限检查", "本轮自动审查 · 未确认需人工介入", False
        return None
    if age < 2:
        return "权限检查", "审批流程启动 · 正在核对", False
    if age > 1800:
        return None
    if policy == "user":
        return "核实审批", "人工审批策略 · 等待结果待核实", True
    return "核实审批", "权限请求 · 无法确认审批人", True
