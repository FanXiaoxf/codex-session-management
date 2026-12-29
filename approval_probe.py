"""Local-only control experiment for Codex approvals. No desktop thread is touched.

The model is a deterministic loopback HTTP fixture. The server, its status events
and its approval request come from the installed Codex CLI. Never grants approval.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import queue
import shutil
import subprocess
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class ProbeError(RuntimeError):
    """A diagnostic that is safe to display without including the CLI's raw log."""


def _fixture_handler(stats):
    class LocalModel(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            if self.path != "/v1/responses" or self.headers.get("Authorization"):
                self.send_error(403)
                return
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 8_000_000:
                self.send_error(400)
                return
            request = json.loads(self.rfile.read(length))
            stats["responses"] += 1
            n = stats["responses"]
            if n == 1:
                names = {tool.get("name") for tool in request.get("tools", [])}
                tool = next((x for x in ("exec_command", "shell_command", "shell") if x in names), None)
                if not tool:
                    stats["missing_shell"] = True
                    self.send_error(400)
                    return
                args = {"sandbox_permissions": "require_escalated",
                        "justification": "Isolated Codex approval test. Decline this request."}
                if tool == "shell":
                    args["command"] = ["powershell.exe", "-NoProfile", "-Command", "Get-Date"]
                else:
                    args["cmd" if tool == "exec_command" else "command"] = "Get-Date"
                item = {"type": "function_call", "id": "fc_probe", "call_id": "call_probe",
                        "name": tool, "arguments": json.dumps(args)}
            else:
                item = {"type": "message", "id": "msg_probe", "role": "assistant",
                        "content": [{"type": "output_text", "text": "End of approval test."}]}
            response = {"id": "resp_probe_" + str(n), "object": "response", "model": "gpt-5.4"}
            events = [
                {"type": "response.created", "response": {**response, "status": "in_progress"}},
                {"type": "response.output_item.added", "output_index": 0, "item": item},
                {"type": "response.output_item.done", "output_index": 0, "item": item},
                {"type": "response.completed",
                 "response": {**response, "status": "completed", "output": [item]}},
            ]
            payload = "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
    return LocalModel


def _environment(root, home):
    # Inherit no provider keys, account variables, Codex settings or project paths.
    allowed = {"SYSTEMROOT", "WINDIR", "PATH", "PATHEXT", "COMSPEC", "PROGRAMFILES",
               "SYSTEMDRIVE", "PROCESSOR_ARCHITECTURE", "PROGRAMFILES(X86)", "PROGRAMW6432", "OS"}
    env = {k: v for k, v in os.environ.items() if k.upper() in allowed}
    env.update(CODEX_HOME=str(home), HOME=str(home), USERPROFILE=str(home),
               APPDATA=str(home), LOCALAPPDATA=str(home), TEMP=str(root), TMP=str(root),
               NO_PROXY="127.0.0.1", HTTP_PROXY="http://127.0.0.1:1", HTTPS_PROXY="http://127.0.0.1:1")
    return env


def _protocol(proc, cwd, stats, emit, hold_seconds):
    messages = queue.Queue()

    def reader():
        for line in proc.stdout:
            try:
                messages.put(json.loads(line))
            except ValueError:
                continue
        messages.put(None)

    threading.Thread(target=reader, daemon=True).start()

    def send(**body):
        proc.stdin.write((json.dumps(body) + "\n").encode())
        proc.stdin.flush()

    def publish(method, params, **extra):
        stats["events"].append(method)
        if emit:
            emit({"method": method, "params": params, **extra})

    send(id=1, method="initialize", params={"clientInfo": {
        "name": "pulse_lab", "title": "Pulse approval lab", "version": "1.0"}})
    deadline = time.monotonic() + 35 + hold_seconds
    thread_id = None
    pending = None
    checking = False

    def decline():
        # Only the ephemeral fixture's server request; no access to desktop requests.
        time.sleep(hold_seconds)
        send(id=pending, result={"decision": "decline"})
        stats["declined"] = True

    while True:
        try:
            msg = messages.get(timeout=max(0.1, deadline - time.monotonic()))
        except queue.Empty:
            raise ProbeError("Timed out waiting for Codex events") from None
        if msg is None or time.monotonic() > deadline:
            raise ProbeError("Codex stream ended early or timed out")
        method, params = msg.get("method"), msg.get("params", {})
        if not method:
            if msg.get("id") in (4, 5) and checking and not stats["declined"]:
                if msg["id"] == 4:
                    stats["visible_to_list"] = thread_id in msg.get("result",{}).get("data",[])
                    send(id=5, method="thread/read", params={"threadId":thread_id,"includeTurns":False})
                else:
                    t = msg.get("result",{}).get("thread",{})
                    flags = t.get("status",{}).get("activeFlags",[])
                    stats["visible_to_read"] = (t.get("id") == thread_id and "waitingOnApproval" in flags)
                    decline()
                continue
            if "error" in msg:
                raise ProbeError("Codex RPC failed at step " + str(msg.get("id")))
            if msg.get("id") == 1:
                send(method="initialized")
                send(id=2, method="thread/start", params={
                    "cwd": str(cwd), "modelProvider": "pulse_fixture", "model": "gpt-5.4",
                    "ephemeral": True, "sandbox": "read-only", "approvalPolicy": "on-request",
                    "approvalsReviewer": "user"})
            elif msg.get("id") == 2:
                thread_id = msg["result"]["thread"]["id"]
                send(id=3, method="turn/start", params={"threadId": thread_id, "input": [
                    {"type": "text", "text": "Run the local approval protocol fixture."}]})
            continue
        if params.get("threadId") != thread_id or not thread_id:
            continue
        safe = {k: params[k] for k in ("threadId", "turnId", "itemId", "requestId") if k in params}
        if method == "thread/status/changed":
            status = params["status"]
            waiting = "waitingOnApproval" in status.get("activeFlags", [])
            stats["waiting"] |= waiting
            stats["statuses"].append("waitingOnApproval" if waiting else status["type"])
            publish(method, {**safe, "status": status})
        elif method == "item/commandExecution/requestApproval":
            pending = msg["id"]
            stats["requested"] = True
            publish(method, safe, id=pending)
        elif method == "serverRequest/resolved":
            stats["resolved"] = params.get("requestId") == pending
            publish(method, safe)
        elif method == "turn/started":
            turn = params["turn"]
            publish(method, {**safe, "turn": {"id": turn["id"], "status": turn["status"]}})
        elif method == "turn/completed":
            turn = params["turn"]
            stats["turn"] = turn["status"]
            publish(method, {**safe, "turn": {"id": turn["id"], "status": turn["status"]}})
            return
        elif method == "item/completed" and params.get("item", {}).get("type") == "commandExecution":
            stats["command_status"] = params["item"]["status"]
        elif method == "error":
            stats["error"] = True
        if pending is not None and stats["waiting"] and not checking:
            checking = True
            send(id=4, method="thread/loaded/list", params={"cursor":None,"limit":100})


def _codex_cli():
    # Keep existing npm launchers working and support standalone Windows installs.
    codex = shutil.which("codex.cmd") or shutil.which("codex.exe")
    if not codex:
        raise ProbeError("Neither codex.cmd nor codex.exe is on PATH")
    return codex


def run_probe(emit=None, hold_seconds=0):
    """Call emit(message) for sanitized protocol events. Return a summary without IDs."""
    if not 0 <= hold_seconds <= 30:
        raise ValueError("hold_seconds must be between 0 and 30")
    codex = _codex_cli()
    stats = {"responses": 0, "events": [], "statuses": [], "requested": False,
             "waiting": False, "declined": False, "resolved": False, "turn": None}
    with tempfile.TemporaryDirectory(prefix="pulse-approval-") as tmp:
        root = Path(tmp)
        home, cwd = root / "home", root / "work"
        home.mkdir()
        cwd.mkdir()
        with ThreadingHTTPServer(("127.0.0.1", 0), _fixture_handler(stats)) as server:
            (home / "config.toml").write_text(f'''model_provider = "pulse_fixture"
model = "gpt-5.4"
check_for_update_on_startup = false
cli_auth_credentials_store = "file"
[analytics]
enabled = false
[model_providers.pulse_fixture]
name = "Local approval fixture"
base_url = "http://127.0.0.1:{server.server_port}/v1"
wire_api = "responses"
requires_openai_auth = false
request_max_retries = 0
stream_max_retries = 0
''', encoding="utf-8")
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                with subprocess.Popen([codex, "app-server", "--stdio"], cwd=cwd,
                                      env=_environment(root, home), stdin=subprocess.PIPE,
                                      stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                      creationflags=subprocess.CREATE_NO_WINDOW) as proc:
                    try:
                        _protocol(proc, cwd, stats, emit, hold_seconds)
                    except ProbeError as exc:
                        stats["diagnostic"] = str(exc)
                    finally:
                        proc.stdin.close()
                        try:
                            proc.wait(timeout=5)
                        except subprocess.TimeoutExpired:
                            # Only this experiment's process tree, never the user's desktop server.
                            subprocess.run(["taskkill.exe", "/PID", str(proc.pid), "/T", "/F"],
                                           capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW,
                                           timeout=8, check=True)
            finally:
                server.shutdown()
    stats["ok"] = (stats["requested"] and stats["waiting"] and stats["declined"]
                   and stats["resolved"] and stats.get("command_status") == "declined"
                   and stats["statuses"][-1:] == ["idle"] and stats["turn"] == "completed")
    return stats


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hold", type=float, default=0, help="seconds to show waiting state before declining")
    result = run_probe(hold_seconds=parser.parse_args().hold)
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result["ok"] else 1)
