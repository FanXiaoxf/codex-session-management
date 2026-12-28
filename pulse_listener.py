"""Pulse passive hook. No stdout, no decisions, no command or answer storage."""
import json
from pathlib import Path
import re
import sqlite3
import sys
import time

UUID = re.compile(r"[\da-f]{8}-(?:[\da-f]{4}-){3}[\da-f]{12}", re.I)
ROOT = Path(__file__).resolve().parent


def record(payload, directory, now):
    event = payload.get("hook_event_name")
    tid = payload.get("thread_id") or payload.get("session_id")
    turn = payload.get("turn_id")
    if not all(isinstance(k, str) and UUID.fullmatch(k) for k in (tid, turn)):
        return
    call = payload.get("tool_use_id") or payload.get("call_id") or ""
    if not isinstance(call, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,160}", call):
        call = ""
    if event == "PermissionRequest":
        event = "permission"
    elif payload.get("tool_name") == "request_user_input" and event in ("PreToolUse","PostToolUse"):
        event = "question" if event == "PreToolUse" else "answered"
    else:
        return
    db = sqlite3.connect(Path(directory)/"events.sqlite", timeout=.18)
    try:
        with db:
            db.execute("""CREATE TABLE IF NOT EXISTS pulse_events(
                t REAL NOT NULL, tid TEXT NOT NULL, turn TEXT NOT NULL,
                kind TEXT NOT NULL, call TEXT NOT NULL)""")
            db.execute("DELETE FROM pulse_events WHERE t < ?", (now-86400,))
            db.execute("INSERT INTO pulse_events VALUES(?,?,?,?,?)", (now, tid, turn, event, call))
    finally:
        db.close()


if __name__ == "__main__":
    try:
        payload = json.loads(sys.stdin.buffer.read(4194304))
        record(payload, ROOT, time.time())
    except Exception:
        # Even a full disk, parse failure or lock cannot deny or approve a command.
        pass
