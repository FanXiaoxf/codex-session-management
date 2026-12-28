"""User-operated real approval for an isolated read-only Codex thread in WPF."""
from contextlib import redirect_stdout
import json
import os
from pathlib import Path
import queue
import sys
import tempfile
import threading
import time
import tkinter as tk

from pulse_bridge import Bridge, _read_commands
from verify_cycle import start, send, stamp
from verify_live_alert import note
from verify_manual import Review, show_request
from verify_native import run_native
from verify_wpf_alert import wait


def backend(d, sink):
    review = Review()
    bridge = Bridge(review, d/"selection.json")
    root = tk.Tk()
    root.withdraw()
    done = threading.Event()
    dialog = None

    def native():
        try:
            result = run_native(os.environ["PULSE_NATIVE_CLI"], manual=review)
            send(d,"result",json.dumps(result))
        finally:
            done.set()

    worker = threading.Thread(target=native)
    threading.Thread(target=_read_commands, args=(sys.stdin,bridge.inbox), daemon=True).start()
    last = None

    def step():
        nonlocal dialog, last
        if (d/"ready").exists() and worker.ident is None:
            worker.start()
        if (d/"stop").exists():
            root.quit()
            return
        try:
            cmd = bridge.inbox.get_nowait()
            if cmd is None:
                root.quit()
                return
            if cmd.get("op")=="open":
                bridge.command(cmd)
        except queue.Empty:
            pass
        bridge.refresh()
        packet = bridge.snapshot()
        if review.ready.is_set() and packet["alerts"] and not (d/"target").exists():
            send(d,"requested",str(round((time.time()-time.monotonic()+review.requested_at)*1000)))
            send(d,"expected",packet["alerts"][0]["token"])
            send(d,"target",review.target[0])
        if packet != last:
            print(json.dumps(packet),file=sink,flush=True)
            last = packet
        if review.confirmed.is_set() and review.target==review.opened and not dialog and not done.is_set():
            dialog = show_request(root,review,done)
        if dialog and dialog[0].winfo_ismapped() and not (d/"dialog").exists():
            send(d,"dialog","1")
        for key,value in [("refused",review.refused_at),("resolved",review.resolved_at)]:
            if value and not (d/key).exists():
                send(d,key,str(round((time.time()-time.monotonic()+value)*1000)))
        if dialog and review.resolved_at:
            dialog[0].destroy()
            dialog = None
            review.confirmed.clear()
        root.after(65,step)

    root.report_callback_exception=lambda *args:root.quit()
    try:
        root.after(0,step)
        root.mainloop()
    finally:
        review.cancel.set()
        root.destroy()
        if worker.ident:
            worker.join(timeout=16)


def exercise(d,cli):
    proc = start(d,"manual",PULSE_NATIVE_CLI=cli)
    def signal(key, timeout=12):
        def check():
            if stamp(d/key):
                return stamp(d/key)
            if (d/"result").exists():
                result = json.loads((d/"result").read_text())
                if not result.get("ok"):
                    note("stopped",result=result)
                    raise RuntimeError("no verified refusal")
            if proc.poll() is not None:
                raise RuntimeError("window exited before "+key)
        return wait(check,timeout,key)
    try:
        signal("ready",20)
        note("Waiting for native live request")
        shown = signal("approval.shown",100)
        token = (d/"approval.shown").read_text()
        if token != (d/"expected").read_text():
            raise RuntimeError("request mismatch")
        signal("approval.light")
        note("waitingOnApproval", request_to_shown_ms=shown-int((d/"requested").read_text()),
             animation=(d/"approval.light").read_text())
        send(d,"approval.go",token)
        click = signal("approval.clicked")
        visible = signal("dialog")
        signal("approval.kept")
        note("MANUAL", same_thread=True, click_to_dialog_ms=visible-click, kept=True)
        signal("refused",198)
        signal("resolved")
        cleared = signal("approval.cleared")
        signal("result",25)
        result = json.loads((d/"result").read_text())
        if not result["ok"] or (d/"approval.cleared").read_text()!="folded":
            raise RuntimeError("refusal or removal unverified")
        note("PASS", declined=result["command_declined"], human=result["manual_refusal"],
             resolved=result["resolved"], hooks=result["permission_events"],
             refuse_to_clear_ms=cleared-int((d/"refused").read_text()),
             resolved_to_clear_ms=cleared-int((d/"resolved").read_text()))
        send(d,"finish","1")
        if proc.wait(timeout=8):
            raise RuntimeError("WPF exited")
    finally:
        (d/"stop").touch()
        proc.wait(timeout=10)


if __name__=="__main__":
    if sys.argv[1:]==["--bridge"]:
        sink=sys.stdout
        with redirect_stdout(sys.stderr):
            backend(Path(os.environ["PULSE_CHECK_DIR"]),sink)
    elif len(sys.argv)==3 and sys.argv[1]=="--cli":
        with tempfile.TemporaryDirectory(prefix="pulse-check-") as tmp:
            exercise(Path(tmp),sys.argv[2])
    else:
        raise SystemExit("requires --cli <local Codex executable>")
