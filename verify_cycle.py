"""Opt-in WPF test against a new turn of the user's dedicated desktop test chat."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

from pulse import Monitor
from pulse_bridge import _token
from pulse_desktop import ROOT, build
from pulse_projects import load_selection, selection_path, project_key
from verify_live_alert import Routes, approval_evidence, note, recent_window
from verify_wpf_alert import wait


def stamp(file):
    if file.exists() and file.stat().st_size:
        return round(file.stat().st_mtime * 1000)


def start(d, tid, **extra):
    env = dict(os.environ, PULSE_VERIFY_THREAD=tid, PULSE_CHECK_DIR=str(d), **extra)
    return subprocess.Popen([str(build()), sys.executable, "--verify-cycle"], cwd=ROOT, env=env)


def send(d, name, value):
    tmp = d / (name+".pending")
    tmp.write_text(value)
    tmp.rename(d/name)


def locate(rows, target, caller):
    if not target:
        candidates = [r["id"] for r in rows if r["project_key"]==project_key(ROOT)
                      and r["title"] in ("Puppy 人工审批实测", "Pulse 人工审批实测")]
        if len(candidates)!=1:
            raise RuntimeError("本项目监控范围内须有且仅有一个「Puppy 人工审批实测」或旧名「Pulse 人工审批实测」会话")
        target = candidates[0]
    if not caller:
        caller = next((r["id"] for r in rows if r["id"]!=target and
                       r["project_key"]==project_key(ROOT) and recent_window(r["id"])),None)
    row = next((r for r in rows if r["id"] == target),None)
    if not row or row["status"] != "本轮结束" or target == caller or not any(r["id"] == caller for r in rows):
        raise RuntimeError("请在 Codex 显示本项目的普通对话，确认测试会话已空闲并纳入监控。")
    return row, caller


def desktop(d, target, composer=False, preflight=False):
    monitor = Monitor()
    scope = load_selection(selection_path())
    rows = monitor.snapshot(scope)
    row, caller = locate(rows,target,os.environ.get("CODEX_THREAD_ID"))
    target = row["id"]
    if preflight:
        note("定位检查通过",target=target[-6:],control=caller[-6:])
        return
    baseline = row["turn"]
    proc = start(d, target)
    opened = False
    try:
        wait(lambda: stamp(d/"ready"), 14, "baseline")
        if composer:
            cursor = Routes()
            monitor.open(target)
            opened = True
            wait(lambda:cursor.match(target) or recent_window(target), 7, "test composer")
            note("COMPOSER", target=target[-6:])
        note("READY", previous=row["status"])
        until = time.monotonic()+256
        states = []
        observed = {}
        turn = None
        jumped = False
        clicked_approval = None
        desktop_confirmed = False
        while time.monotonic()<until:
            if proc.poll() is not None:
                raise RuntimeError("test exited")
            row = next(r for r in monitor.snapshot(scope) if r["id"] == target)
            if not row["turn"] or row["turn"] == baseline:
                time.sleep(.35)
                continue
            if turn and row["turn"] != turn:
                raise RuntimeError("turn changed")
            if not turn and row["turn"]:
                if composer:
                    cursor = Routes()
                    monitor.open(caller)
                    wait(lambda:cursor.match(caller) or recent_window(caller), 7, "control")
                    note("CONTROL", confirmed=True)
                    opened = False
                note("TURN", suffix=row["turn"][-6:],
                     reviewer=approval_evidence(monitor.home,target,row["turn"])[0])
            turn = row["turn"]
            status = row["status"]
            if not states or states[-1] != status:
                states.append(status)
                observed[status] = round(time.time()*1000)
                note("state", value=status)
            end = status == "本轮结束"
            kind = "end" if end else "approval"
            def file(key):
                return d/(kind+"."+key)
            if stamp(file("light")) and not stamp(file("go")) and not stamp(file("expired")):
                visible_token = file("shown").read_text()
                # The WPF bridge can have a live RPC flag unavailable to this
                # separate verifier. Only accept an exact same-request token.
                if not end and status=="核实审批" and _token(dict(row,status="待审批"))==visible_token:
                    status="待审批"
                    observed.setdefault(status,observed["核实审批"])
                elif _token(row) != visible_token:
                    time.sleep(.1)
                    continue
                policy, events, commands = approval_evidence(monitor.home,target,turn)
                if not end and status!="待审批" and policy!="user":
                    time.sleep(.3)
                    continue
                note(kind, reviewer=policy, hooks=len(events), statuses=[r[0] for r in commands],
                     observed_to_card_ms=stamp(file("shown"))-observed[status], light=file("light").read_text())
                if not end:
                    desktop_confirmed = status=="待审批"
                window = recent_window(caller)
                if not window:
                    cursor = Routes()
                    monitor.open(caller)
                    window = wait(lambda: cursor.match(caller),6,"control")
                cursor = Routes()
                send(d,kind+".go",visible_token)
                clicked = wait(lambda:stamp(file("clicked")),4,"click")
                wait(lambda:cursor.match(target)==window,8,"route")
                opened = True
                note("exact desktop route", kind=kind, ms=round(time.time()*1000)-clicked)
                if end:
                    cleared = wait(lambda:stamp(file("cleared")),6,"clear")
                    note("END PASS", click_to_clear_ms=cleared-clicked, result=file("cleared").read_text())
                    decisions=[ts for state,ts in commands if state=="declined" and ts]
                    cleared_approval=stamp(d/"approval.cleared")
                    full = bool(desktop_confirmed and jumped and stamp(d/"approval.kept") and cleared_approval and
                                len(events)==1 and len(commands)==1 and len(decisions)==1 and
                                events[0]*1000 <= clicked_approval <= decisions[0] <= cleared_approval and policy=="user")
                    note("NATIVE", verified=full, denial_to_clear_ms=(
                        cleared_approval-decisions[0] if full else None))
                    if proc.wait(timeout=6):
                        raise RuntimeError("window")
                    if composer and not full:
                        raise RuntimeError("native approval not proven")
                    return
                jumped=True
                clicked_approval=clicked
                note("awaiting manual refusal",kept=bool(stamp(file("kept"))))
            if stamp(d/"approval.cleared") and not stamp(d/"reported"):
                (d/"reported").write_text("1")
                note("approval cleared", result=(d/"approval.cleared").read_text())
            time.sleep(.22)
        raise TimeoutError("未检测到新的官方桌面轮次" if not turn else "未收到完整的原生审批与结束事件")
    finally:
        (d/"stop").touch()
        if opened and not recent_window(caller):
            cursor = Routes()
            monitor.open(caller)
            note("restored", confirmed=bool(wait(lambda:cursor.match(caller),6,"restore")))
        proc.wait(timeout=10)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("target",nargs="?")
    parser.add_argument("--composer",action="store_true")
    parser.add_argument("--preflight",action="store_true")
    args=parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="pulse-cycle-") as tmp:
        try:
            desktop(Path(tmp),args.target,args.composer,args.preflight)
        except (TimeoutError,RuntimeError) as exc:
            raise SystemExit("未通过 · "+str(exc))
