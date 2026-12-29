"""Observe a real desktop request, click only the matching Puppy card, and verify its reply."""
import argparse
from contextlib import closing
import json
import os
import re
import time
import tkinter as tk

from check_alert_window import click, widgets
from pulse import Monitor, readonly, require_known
from pulse_attention import answered_keys, hook_events, reviewer
from pulse_projects import load_selection, selection_path
from pulse_ui import run
from verify_jump import desktop_route, log_files


def note(event, **fields):
    print(time.strftime("%H:%M:%S"), event, json.dumps(fields, ensure_ascii=False), flush=True)


class Routes:
    def __init__(self):
        self.pos = {f: f.stat().st_size for f in log_files()}
        self.partial = {}

    def match(self, tid):
        found = None
        for f in log_files():
            with f.open("rb") as stream:
                stream.seek(self.pos.get(f, 0))
                lines = (self.partial.get(f, b"") + stream.read(2*1024*1024)).split(b"\n")
                self.pos[f] = stream.tell()
            self.partial[f] = lines.pop()
            for line in lines:
                if desktop_route(line, tid):
                    window = re.search(rb"\bwindowId=(\d+)", line)
                    if window:
                        found = window[1]
        return found


def recent_window(tid):
    """When opening the active chat is idempotent, check the last observed local route."""
    latest = None
    for file in log_files():
        with file.open("rb") as fp:
            fp.seek(max(0, file.stat().st_size - 2 * 1024 * 1024))
            for line in fp:
                if b"[electron-message-handler] IAB_LIFECYCLE received browser sidebar owner sync " not in line:
                    continue
                window = re.search(rb"\bwindowId=(\d+)", line)
                if window and (latest is None or line[:24] > latest[0]):
                    latest = (line[:24], window[1] if desktop_route(line, tid) else None)
    return latest[1] if latest else None


def approval_evidence(home, tid, turn):
    events = hook_events(home, time.time())[0].get((tid, turn), [])
    times = [stamp for stamp, event, _ in events if event == "permission"]
    with closing(readonly(home/"state_5.sqlite")) as db:
        path = db.execute("SELECT rollout_path FROM threads WHERE id=?", (tid,)).fetchone()[0]
    with closing(readonly(home/"thread_history_1.sqlite")) as db:
        policy = reviewer(db, home, path, tid, turn)
        commands = db.execute("""SELECT json_extract(item_json, '$.status'),completed_at_ms
            FROM thread_items WHERE thread_id=? AND turn_id=? AND item_type='commandExecution'
            ORDER BY rollout_ordinal""", (tid, turn)).fetchall()
    return policy, times, [(r[0], r[1]) for r in commands]


def question_evidence(home, tid, turn, keys):
    """Return timing and exact reply match only, without logging any conversation text."""
    with closing(readonly(home / "thread_history_1.sqlite")) as db:
        entries = db.execute("""SELECT item_type,item_id,created_at_ms,item_json FROM thread_items
          WHERE thread_id=? AND turn_id=? AND ((item_type='agentMessage'
          AND json_valid(item_json) AND json_extract(item_json,'$.delivery')='async')
          OR (item_type='userMessage' AND instr(item_json,'<send_user_message_question_reply>')>0))
          ORDER BY rollout_ordinal""", (tid, turn))
        pending = set(keys)
        start = answered = None
        for kind, item, stamp, raw in entries:
            data = json.loads(raw)
            if kind == "agentMessage":
                if any((data.get("id") or item) == k[0] for k in keys):
                    start = stamp
            elif start is not None:
                pending.difference_update(answered_keys(data))
                if not pending:
                    answered = stamp
                    break
        return start, answered


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--approval", action="store_true")
    parser.add_argument("--thread", help="预先建好的官方桌面测试会话 ID，等待其下一轮审批")
    parser.add_argument("--timeout", type=int, default=180)
    args = parser.parse_args()
    caller = os.environ["CODEX_THREAD_ID"]
    target = args.thread or caller
    if args.thread and (target == caller or not args.approval):
        parser.error("--thread 仅用于另一个桌面会话的审批")
    monitor = Monitor()
    rows = monitor.snapshot(load_selection(selection_path()))
    require_known(target, rows)
    turn = next(r["turn"] for r in rows if r["id"] == target)
    baseline = turn
    wanted = {"核实审批", "待审批"} if args.approval else {"待回复"}
    with closing(readonly(monitor.home / "state_5.sqlite")) as db:
        read = {r[0] for r in db.execute("""SELECT thread_id FROM thread_read_receipts
                WHERE first_unread_turn IS NULL AND last_published_turn IS NOT NULL""")}
    other = next((r["id"] for r in rows if r["id"] in read and r["id"] != target
                  and r["status"] == "本轮结束"), None)
    if args.thread:
        require_known(caller, rows)
        other = caller
        turn = None
    summary = dict(visible=False, clicked=False, routed=False, kept=False, cleared=False)
    errors = []
    cursor = None
    opened = 0

    def opener(tid):
        nonlocal cursor, opened
        if tid != target:
            raise ValueError("本次只验证指定会话")
        cursor = Routes()
        result = monitor.open(tid)
        opened = time.monotonic()
        summary["clicked"] = True
        return result

    def ready(root, card, collapse, close):
        first_window = None
        start = time.monotonic()
        seen = switched = cleared = 0
        keys = ()
        last = None
        next(w for w in widgets(root) if isinstance(w, tk.Checkbutton) and w["text"] == "隐私").invoke()
        root.title("Puppy · 实时核验")
        root.after(350, collapse)

        def fail(_kind, exc, _traceback):
            errors.append(exc)
            close()

        root.report_callback_exception = fail

        def step():
            nonlocal seen, switched, first_window, cursor, keys, last, cleared, turn
            now = time.monotonic()
            with monitor._cache_lock:
                row = next((r for r in monitor._cache if r["id"] == target), None)
            state = row["status"] if row else None
            if args.thread and row and turn is None and row["turn"] and row["turn"] != baseline:
                turn = row["turn"]
                note("锁定测试轮次", turn_suffix=turn[-6:])
            if state != last:
                note("状态", status=state, source=row["source"] if row else None)
                last = state
            if now - start > args.timeout:
                if switched and not opened:
                    monitor.open(target)
                note("到时停止")
                return close()
            data = card.data
            match = bool(data and data[0][:2] == (target, turn) and data[1] in wanted
                         and card.winfo_ismapped() and card.winfo_height() >= card.full_height)
            if match and not seen:
                seen = now
                if args.approval:
                    policy, stamps, _ = approval_evidence(monitor.home, target, turn)
                    summary["reviewer"] = policy
                    if stamps:
                        summary["hook_to_card_ms"] = round((time.time()-stamps[-1])*1000)
                else:
                    keys = tuple(k for k in data[0][3] if isinstance(k[1], int))
                summary["visible"] = True
                summary["status"] = data[1]
                if keys:
                    stamp, _ = question_evidence(monitor.home, target, turn, keys)
                    if stamp:
                        summary["created_to_visible_ms"] = int(time.time()*1000 - stamp)
                note("胶囊卡片已展开", **summary)
                if other:
                    cursor = Routes()
                    monitor.open(other)
                    switched = now
            if seen and not opened:
                if switched and not first_window:
                    first_window = cursor.match(other)
                    if not first_window and now-switched > .65:
                        first_window = recent_window(other)
                if match and (first_window or not switched or now - switched > 3):
                    click(card)
                    note("点击卡片", correct_id=summary["clicked"], control_route=bool(first_window))
                elif switched and not match:
                    monitor.open(target)
                    note("点击前请求已结束，已返回")
                    switched = 0
            if opened and not summary["routed"]:
                window = cursor.match(target)
                if window and window == first_window:
                    summary["routed"] = True
                    note("同一窗口精确路由", latency_ms=round(1000*(now-opened)))
            if opened and now-opened > .25 and match:
                summary["kept"] = True
            if (seen and row and row["turn"] == turn and state not in wanted and not match
                    and not (data and data[0][:2] == (target, turn) and data[1] in wanted)
                    and card.winfo_toplevel().winfo_ismapped() and not cleared):
                cleared = now
                summary["cleared"] = True
                if args.approval:
                    policy, stamps, commands = approval_evidence(monitor.home, target, turn)
                    summary["after"] = state
                    if commands and commands[-1][1]:
                        summary["command_to_clear_ms"] = int(time.time()*1000-commands[-1][1])
                if keys:
                    _, answered = question_evidence(monitor.home, target, turn, keys)
                    summary["reply_matched"] = bool(answered)
                    if answered:
                        summary["reply_to_clear_ms"] = int(time.time()*1000-answered)
                note("请求解除", **summary)
            if args.thread and turn and row and row["turn"] == turn and not seen and state in ("本轮结束","失败","已中断"):
                note("本轮已结束，未观察到人工提醒")
                return close()
            if cleared and now-cleared > 1 and (summary["routed"] or now-cleared > 4):
                return close()
            root.after(100, step)

        note("开始真实监听", thread_suffix=target[-6:], control_available=bool(other))
        root.after(500, step)

    run(monitor, opener, on_ready=ready)
    if errors:
        raise errors[0]
    if args.approval and turn:
        policy, stamps, commands = approval_evidence(monitor.home, target, turn)
        summary.update(reviewer=policy, permissions=len(stamps), commands=[c[0] for c in commands])
        summary["manual_decline"] = (policy == "user" and len(stamps) == 1 and
                                     len(commands) == 1 and commands[0][0] == "declined")
    note("结果", **summary)
    return all(summary[k] for k in ("visible", "clicked", "routed", "kept", "cleared")) and (
        summary.get("manual_decline") if args.approval else summary.get("reply_matched"))


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
