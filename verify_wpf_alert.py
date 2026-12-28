"""Opt-in live test. Only invoke the new question in this thread. Never answer it."""
from contextlib import closing
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

from pulse import Monitor, readonly
from pulse_bridge import _token
from pulse_desktop import ROOT, build
from pulse_projects import load_selection, selection_path
from verify_live_alert import Routes, note, question_evidence


def wait(check, timeout, label):
    until = time.monotonic() + timeout
    while time.monotonic() < until:
        result = check()
        if result:
            return result
        time.sleep(.04)
    raise TimeoutError(label)


def verify(directory, monitor, target, other, scope):
    env = dict(os.environ, PULSE_CHECK_DIR=str(directory))
    process = subprocess.Popen([str(build()), sys.executable, "--verify-alert"], cwd=ROOT, env=env)

    def signal(name, timeout=6):
        path = directory / name
        def check():
            if path.exists() and path.stat().st_size:
                return round(path.stat().st_mtime * 1000)
            if process.poll() is not None:
                raise RuntimeError("window exited before " + name)
        return wait(check, timeout, name)

    restore = False
    try:
        signal("ready", 15)
        note("READY")
        shown = signal("shown", 110)
        token = (directory/"shown").read_text()
        row = next(r for r in monitor.snapshot(scope) if r["id"] == target)
        keys = tuple(k for k in row["request_ids"] if isinstance(k[1], int))
        if not keys or row["status"] != "待回复" or _token(row) != token:
            raise RuntimeError("request changed")
        evidence = lambda: question_evidence(monitor.home, target, row["turn"], keys)
        created, answered = evidence()
        if created is None or answered:
            raise RuntimeError("no open matching request")
        note("shown", ms=shown-created)
        before = Routes()
        if not before.pos:
            raise RuntimeError("desktop logs unavailable")
        monitor.open(other)
        restore = True
        window = wait(lambda: before.match(other), 5, "control route")
        route = Routes()
        (directory/"pending").write_text(token)
        (directory/"pending").rename(directory/"go")
        clicked = signal("clicked")
        wait(lambda: route.match(target) == window, 6, "same-window return")
        restore = False
        note("routed", same_window=True, ms=round(time.time()*1000)-clicked)
        if (directory/"motion").exists():
            note("motion", stats=(directory/"motion").read_text())
        signal("kept")
        note("kept")
        cleared = signal("cleared", 126)
        answered = wait(lambda: evidence()[1], 3, "reply")
        if process.wait(timeout=5) != 0:
            raise RuntimeError("check failed")
        note("PASS", shown_ms=shown-created, cleared_ms=cleared-answered,
             end=(directory/"cleared").read_text())
    finally:
        (directory/"stop").touch()
        if restore:
            monitor.open(target)
        process.wait(timeout=12)


def main():
    target = os.environ["CODEX_THREAD_ID"]
    monitor = Monitor()
    scope = load_selection(selection_path())
    rows = monitor.snapshot(scope)
    with closing(readonly(monitor.home/"state_5.sqlite")) as db:
        read = {r[0] for r in db.execute("""SELECT thread_id FROM thread_read_receipts
            WHERE first_unread_turn IS NULL AND last_published_turn IS NOT NULL""")}
    other = next((r["id"] for r in rows if r["id"] != target and r["id"] in read
                  and r["status"] == "本轮结束" and r.get("openable", True)), None)
    if not other or not any(r["id"] == target for r in rows):
        raise RuntimeError("need the current thread and a read control in scope")
    with tempfile.TemporaryDirectory(prefix="pulse-check-") as path:
        verify(Path(path), monitor, target, other, scope)


if __name__ == "__main__":
    main()
