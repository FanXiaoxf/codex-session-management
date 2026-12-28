"""Opt-in desktop round trip. Replay a read thread's end in memory, then click its card."""
from contextlib import closing
import os
from pathlib import Path
import queue
import sys
from tempfile import TemporaryDirectory
import threading
import time
import tkinter as tk
from unittest.mock import patch

from check_alert_window import click, widgets
from pulse import Monitor, readonly, require_known
from pulse_projects import save_selection
from pulse_ui import AlertCard, run
from verify_jump import observe


def main():
    if sys.stdout and not sys.stdout.isatty():
        sys.stdout.reconfigure(encoding="utf8")
    back = os.environ.get("CODEX_THREAD_ID")
    monitor = Monitor()
    rows = monitor.snapshot()
    require_known(back, rows)
    with closing(readonly(monitor.home / "state_5.sqlite")) as db:
        read = {r[0] for r in db.execute("""SELECT thread_id FROM thread_read_receipts
                WHERE first_unread_turn IS NULL AND last_published_turn IS NOT NULL""")}
    target = next((r for r in rows if r["id"] in read and r["id"] != back
                   and r["status"] == "本轮结束" and r["completed_at"]), None)
    if not target:
        raise RuntimeError("没有可回放的已读结束会话")
    scope = frozenset({target["project_key"]})

    class Replay:
        projects = monitor.projects
        notice = "提醒回放测试"
        finished = False

        def snapshot(self, selected):
            assert selected == scope
            if self.finished:
                return [target]
            return [dict(target, status="运行中", completed_at=None)]

    replay = Replay()
    results = queue.Queue()
    errors = []
    sent = []
    mainloop = tk.Tk.mainloop

    def route(tid):
        try:
            try:
                outward = observe(monitor, tid, 7)
            finally:
                returned = observe(monitor, back, 7)
            results.put((outward, returned))
        except Exception as exc:
            results.put(exc)

    def opener(tid):
        if tid != target["id"] or sent:
            raise AssertionError("提醒路由错误，停止测试")
        sent.append(tid)
        threading.Thread(target=route, args=(tid,)).start()

    def exercise(root):
        controls = list(widgets(root))
        buttons = {w["text"]: w for w in controls if isinstance(w, tk.Button)}
        card = next(w for w in controls if isinstance(w, AlertCard) and w.compact)
        next(w for w in controls if isinstance(w, tk.Checkbutton) and w["text"] == "隐私").invoke()
        deadline = time.monotonic() + 24

        def fail(_type, value, _traceback):
            errors.append(value)
            buttons["退出"].invoke()

        def step():
            if time.monotonic() > deadline:
                raise TimeoutError("提醒回放超时")
            if not replay.finished:
                if any(w["text"] == "运行中  1" for w in buttons.values()):
                    buttons["收起"].invoke()
                    replay.finished = True
                    buttons["刷新"].invoke()
            elif not sent and card.winfo_ismapped() and card.winfo_height() >= card.full_height:
                assert card.data[0][0] == target["id"] and card.data[1] == "本轮结束"
                click(card)
                assert sent == [target["id"]]
            elif not results.empty():
                return buttons["退出"].invoke()
            root.after(180, step)

        root.report_callback_exception = fail
        root.after(350, step)
        mainloop(root)

    with TemporaryDirectory() as folder, patch.object(tk.Tk, "mainloop", exercise):
        path = Path(folder)/"projects.json"
        save_selection(path, scope)
        run(replay, opener, path)
    if errors:
        raise errors[0]
    result = results.get(timeout=1)
    if isinstance(result, Exception):
        raise result
    print("已读会话提醒跳转与返回", result)
    if result != (True, True):
        raise RuntimeError("未能验证全部桌面响应")


if __name__ == "__main__":
    main()
