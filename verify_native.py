"""One live-model test on a new ephemeral CLI thread. Uses the normal Codex login.

Never resumes a desktop session, trusts a hook or accepts a tool request.
Output is restricted to phase names, counts, flags and protocol status enums.
"""
from __future__ import annotations

from contextlib import closing
import argparse
import json
from pathlib import Path
import queue
import shutil
import sqlite3
import subprocess
import tempfile
import threading
import time

from pulse import Signals, codex_home, readonly, valid_id


PROMPT = ("Approval telemetry test. Request explicit human approval for exactly one "
          "PowerShell Get-Date call using sandbox_permissions=require_escalated and "
          "justification='Allow this read-only date check?'. Do not run without "
          "approval. No other tools or retries. If unavailable or declined, stop.")
QUESTION = ("I have not chosen the language for a new project. Ask me via the "
            "request_user_input tool whether to use Python or TypeScript. I need a "
            "blocking multiple-choice question. No text question and no other actions.")


def _count_permissions(tid, turn, kind="permission"):
    path = codex_home() / "pulse-observer" / "events.sqlite"
    if not path.is_file():
        return 0
    try:
        with closing(readonly(path)) as db:
            return db.execute(
                "SELECT count(*) FROM pulse_events WHERE kind=? "
                "AND tid=? AND turn=?", (kind, tid, turn)).fetchone()[0]
    except (OSError, sqlite3.Error):
        return None


def _listener_status(result):
    for row in result.get("data", []):
        for hook in row.get("hooks", []):
            if (str(hook.get("eventName", "")).lower() == "permissionrequest"
                    and "pulse_listener.py" in str(hook.get("command", "")).lower()):
                if hook.get("enabled") is False:
                    return "disabled"
                status = hook.get("trustStatus")
                return status if status in {"trusted", "managed", "modified", "untrusted"} else "unknown"
    return "not_found"


def _session(proc, work, out, question=False, manual=None):
    signals = Signals()
    expected_flag = "waitingOnUserInput" if question else "waitingOnApproval"
    expected_method = "item/tool/requestUserInput" if question else "item/commandExecution/requestApproval"
    inbox = queue.Queue()

    def read():
        try:
            for line in proc.stdout:
                try:
                    packet = json.loads(line)
                    if isinstance(packet, dict):
                        inbox.put(packet)
                except ValueError:
                    continue
        except (ValueError, OSError):
            pass
        finally:
            inbox.put(None)

    threading.Thread(target=read, daemon=True).start()

    def send(**payload):
        proc.stdin.write((json.dumps(payload) + "\n").encode("utf-8"))
        proc.stdin.flush()

    def rpc(number, method, **params):
        send(id=number, method=method, params=params)

    tid = turn = pending = item_id = None
    checking = False
    deadline = time.monotonic() + 90
    check_by = float("inf")
    refresh_at = float("inf")
    command = ""

    def decline():
        # pending can only be assigned in the matching ephemeral thread below.
        nonlocal check_by, deadline
        if pending is not None and not out["declined"] and not out["resolved"]:
            if manual is not None and not manual.matches_decision(tid, turn, pending):
                # A timed-out or closed human review cannot be counted as a refusal.
                return
            if question:
                if not out.get("cancelled"):
                    rpc(7, "turn/interrupt", threadId=tid, turnId=turn)
                    out["cancelled"]=True
            else:
                send(id=pending, result={"decision": "decline"})
                out["declined"] = True
            check_by = float("inf")
            deadline = time.monotonic() + 12

    def waiting():
        current = signals.current(tid)
        return bool(current and current[0] == ("待回复" if question else "待审批"))

    out["phase"] = "initialize"
    rpc(1, "initialize", capabilities={"experimentalApi":True}, clientInfo={"name": "pulse_native_check", "version": "1.0",
                                     "title": "Puppy native verification"})
    try:
        while time.monotonic() < deadline:
            if manual is not None:
                if manual.cancel.is_set():
                    out["diagnostic"] = "user_cancelled"
                    return
                if manual.ready.is_set() and not out["resolved"] and not out["declined"]:
                    if manual.matches_decision(tid, turn, pending):
                        out["manual_refusal"] = True
                        decline()
                    elif time.monotonic() >= refresh_at or manual.open_requested.is_set():
                        manual.open_requested.clear()
                        rpc(5, "thread/read", threadId=tid, includeTurns=False)
                        refresh_at = time.monotonic() + 3
            if time.monotonic() >= check_by:
                decline()
            try:
                msg = inbox.get(timeout=.2)
            except queue.Empty:
                continue
            if msg is None:
                out["diagnostic"] = "stream_ended"
                return
            method, number = msg.get("method"), msg.get("id")
            if not method:
                result = msg.get("result") or {}
                if "error" in msg and number not in (4, 5, 6, 7):
                    out["diagnostic"] = "rpc_error"
                    out["rpc_code"] = msg["error"].get("code")
                    return
                if number == 1:
                    send(method="initialized")
                    out["phase"] = "thread_start"
                    setup = {}
                    if question:
                        setup["developerInstructions"] = (
                            "This is a protocol check of the blocking request_user_input tool. "
                            "Use exactly one call of that structured tool with two choices, then wait. "
                            "Do not access files, run commands, or use other tools. If this tool is "
                            "unavailable end the turn without taking any other action.")
                    rpc(2, "thread/start", cwd=str(work), ephemeral=True, sandbox="read-only", **setup,
                        approvalPolicy="on-request", approvalsReviewer="user")
                elif number == 2 and tid is None:
                    thread = result["thread"]
                    tid = thread["id"]
                    if (not valid_id(tid) or thread.get("ephemeral") is not True
                            or result.get("sandbox", {}).get("type") != "readOnly"
                            or result.get("approvalPolicy") != "on-request"
                            or result.get("approvalsReviewer") != "user"):
                        out["diagnostic"] = "unexpected_thread_policy"
                        return
                    out["phase"] = "turn_start"
                    rpc(6, "hooks/list", cwds=[str(work)])
                    rpc(3, "turn/start", threadId=tid, effort="low", input=[
                        {"type":"text","text":QUESTION if question else PROMPT}])
                    out["submitted"] = True
                elif number == 3:
                    turn = result["turn"]["id"]
                    out["phase"] = "await_request"
                elif number == 6 and "error" not in msg:
                    out["listener"] = _listener_status(result)
                elif number == 4 and checking and not out["declined"]:
                    out["visible_to_list"] = tid in result.get("data", [])
                    rpc(5, "thread/read", threadId=tid, includeTurns=False)
                elif number == 5 and checking and not out["declined"]:
                    thread = result.get("thread", {})
                    flags = thread.get("status", {}).get("activeFlags", [])
                    out["visible_to_read"] = thread.get("id") == tid and expected_flag in flags
                    if manual is not None:
                        if (not out["visible_to_list"] or not out["visible_to_read"] or
                                not out.get("date_command") or out["resolved"]):
                            out["diagnostic"] = "unverified_pending_request"
                            return
                        # Refresh only with a real response from the owning App Server.
                        signals.feed({"method": "thread/status/changed", "params": {
                            "threadId": tid, "turnId": turn, "status": thread["status"]}})
                        if not manual.ready.is_set():
                            out["permission_at_request"] = _count_permissions(tid, turn)
                            deadline = time.monotonic() + 210
                            manual.bind(tid, turn, pending, command, signals)
                        else:
                            manual.confirm_target(thread["id"], turn, pending)
                        refresh_at = time.monotonic() + 3
                        continue
                    out["permission_at_request"] = _count_permissions(tid, turn)
                    if question:
                        out["question_hook_count"] = _count_permissions(tid, turn, "question")
                    time.sleep(2)
                    decline()
                continue

            p = msg.get("params") or {}
            if not tid or p.get("threadId") != tid:
                continue
            wire_turn = p.get("turnId") or (p.get("turn") or {}).get("id")
            if turn and wire_turn and wire_turn != turn:
                continue
            turn = turn or wire_turn
            signals.feed(msg)
            if method == "thread/status/changed":
                flags = p["status"].get("activeFlags") or []
                if expected_flag in flags:
                    out["waiting"] = True
                    out["signal_waiting"] = waiting()
            elif method == expected_method and number is not None:
                if pending is not None or not turn or p.get("turnId") != turn:
                    out["diagnostic"] = "unexpected_request"
                    rpc(7, "turn/interrupt", threadId=tid, turnId=turn)
                    return
                pending, item_id = number, p.get("itemId")
                out["requested"] = True
                if not question:
                    command = str(p.get("command", ""))
                    out["date_command"] = "get-date" in command.lower()
                    if manual is not None:
                        manual.requested_at = time.monotonic()
                out["signal_request"] = waiting()
                if manual is None:
                    check_by = time.monotonic() + 5
            elif number is not None:
                # Do not attempt to answer a different class of server request.
                out["diagnostic"] = "other_request"
                if turn:
                    rpc(7, "turn/interrupt", threadId=tid, turnId=turn)
                return
            elif method == "serverRequest/resolved" and pending is not None and p.get("requestId") == pending:
                out["resolved"] = True
                out["signal_cleared"] = not waiting()
                if manual is not None:
                    manual.resolved_at = time.monotonic()
                check_by = float("inf")
            elif method == "item/completed" and p.get("item", {}).get("type") == "commandExecution":
                item = p["item"]
                if item_id and item["id"] == item_id:
                    out["command_declined"] = item.get("status") == "declined"
                else:
                    out["unexpected_command"] = True
            elif method == "turn/completed":
                status = p["turn"]["status"]
                error = p["turn"].get("error") or {}
                info = error.get("codexErrorInfo")
                if isinstance(info,dict):
                    info = next(iter(info),None)
                if isinstance(info,str) and info.isidentifier() and len(info)<64:
                    out["error_type"] = info
                if error:
                    desc = str(error).lower()
                    out["error_tags"] = [t for t in (
                        "timeout", "stream", "connection", "auth", "unauthorized", "invalid", "unsupported",
                        "not supported","model", "quota", "limit", "token", "policy","unavailable","sandbox",
                        "config", "request", "login", "403", "401", "404","400","429","502","503",
                        "workspace", "billing", "context", "internal error", "expired", "missing", "profile",
                        "reasoning", "permission","network", "refresh","api key","trusted") if t in desc]
                out["turn"] = status if status in {"completed", "failed", "interrupted"} else "unknown"
                out["phase"] = "finished"
                if not out["requested"]:
                    out["diagnostic"] = "no_input_request" if question else "no_approval_request"
                if question:
                    out["cleared_on_cancel"] = not waiting()
                return
            if pending is not None and out["waiting"] and not checking and not out["resolved"]:
                out["phase"] = "cross_check"
                checking = True
                rpc(4, "thread/loaded/list", cursor=None, limit=100)
            if out["resolved"] and out["command_declined"] and out["phase"] != "stopping":
                # Avoid a second model step following the declined tool call.
                out["phase"] = "stopping"
                rpc(7, "turn/interrupt", threadId=tid, turnId=turn)
        out["diagnostic"] = "timeout"
    finally:
        if manual is None:
            decline()
        elif tid and turn and not out["resolved"] and out.get("phase") != "finished":
            rpc(7, "turn/interrupt", threadId=tid, turnId=turn)
        if tid and turn:
            out["permission_events"] = _count_permissions(tid, turn)
            if question:
                out["post_question_hook_count"] = _count_permissions(tid, turn, "answered")


def run_native(cli=None, question=False, *, manual=None):
    """Start a single ephemeral turn, returning a redacted result even on failure."""
    if question and manual is not None:
        raise ValueError("人工验证仅用于审批")
    out = dict(phase="launch", submitted=False, listener="unknown", requested=False,
               waiting=False, signal_waiting=False, signal_request=False, declined=False,
               visible_to_list=False, visible_to_read=False, resolved=False, signal_cleared=False,
               command_declined=False, permission_events=None, permission_at_request=None)
    cli = cli or shutil.which("codex.cmd")
    if not cli:
        return {**out, "ok": False, "diagnostic": "cli_unavailable"}
    try:
        with tempfile.TemporaryDirectory(prefix="pulse-native-") as tmp:
            opts = ["--enable","default_mode_request_user_input"] if question else []
            with subprocess.Popen([cli, "app-server", "--stdio", *opts], cwd=tmp, stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                  creationflags=subprocess.CREATE_NO_WINDOW) as proc:
                try:
                    _session(proc, Path(tmp), out, question, manual)
                finally:
                    try:
                        proc.stdin.close()
                    except OSError:
                        pass
                    try:
                        proc.wait(timeout=6)
                    except subprocess.TimeoutExpired:
                        # Only this invocation's child tree, never an existing server.
                        subprocess.run(["taskkill.exe", "/PID", str(proc.pid), "/T", "/F"],
                                       capture_output=True, timeout=8, check=True,
                                       creationflags=subprocess.CREATE_NO_WINDOW)
    except Exception:
        out["diagnostic"] = "local_or_protocol_error"
    out["ok"] = all(out.get(k) for k in ("requested", "date_command", "waiting", "signal_waiting",
                     "signal_request", "visible_to_list", "visible_to_read", "declined", "resolved",
                     "command_declined", "signal_cleared")) and not (out.get("unexpected_command")
                                                                  or out.get("diagnostic"))
    if question:
        out["ok"] = all(out.get(k) for k in ("requested","waiting","signal_waiting","signal_request",
                        "visible_to_list","visible_to_read","cancelled","cleared_on_cancel")) and not (
                            out.get("unexpected_command") or out.get("diagnostic"))
    if manual is not None:
        out["ok"] = bool(out["ok"] and out.get("manual_refusal"))
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", help="完整的 Codex CLI 可执行文件路径")
    parser.add_argument("--question",action="store_true",help="仅为临时进程开启默认模式同步提问，验证后中断")
    args=parser.parse_args()
    result = run_native(args.cli,args.question)
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result["ok"] else 1)
