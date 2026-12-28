"""Real, ephemeral Codex approval. Only a human pressing 拒绝 can send a decision.

This client owns its isolated stdio connection. It never changes a desktop thread
or supplies approval events to the local desktop catalog.
"""
import argparse
from pathlib import Path
import tempfile
import threading
import time
import tkinter as tk

from check_alert_window import click
from pulse_projects import Project, project_key
from pulse_ui import run, FACE
from verify_live_alert import note
from verify_native import run_native


class Review:
    def __init__(self):
        self.ready = threading.Event()
        self.open_requested = threading.Event()
        self.confirmed = threading.Event()
        self.cancel = threading.Event()
        self.target = self.decision = self.opened = None
        self.requested_at = self.resolved_at = self.refused_at = None
        self.key = project_key(Path.cwd())
        self.projects = {self.key: Project("隔离只读测试", 1)}
        self.notice = "等待 Codex 实际请求"

    def bind(self, tid, turn, request, command, signals):
        self.target = (tid, turn, request)
        self.command, self.signals = command, signals
        self.notice = "原生 App Server · 隔离线程"
        self.ready.set()
        note("Codex 返回待审批标记", thread_suffix=tid[-6:])

    def snapshot(self, scope):
        if not self.ready.is_set() or (scope is not None and self.key not in scope):
            return []
        tid, turn, request = self.target
        state = self.signals.current(tid)
        if not state:
            return []
        return [dict(id=tid, turn=turn, openable=True, request_ids=(request,),
                     project_key=self.key, project=self.projects[self.key].label,
                     status=state[0], evidence=state[1], pending=state[0] == "待审批",
                     updated=time.time(), source="实时", title="只读日期检查 · 请拒绝")]

    def open(self, tid):
        if not self.ready.is_set() or self.target[0] != tid or self.resolved_at:
            raise ValueError("目标请求不可用")
        self.opened = self.target
        self.open_requested.set()
        return "正在核对隔离线程"

    def confirm_target(self, tid, turn, request):
        if self.opened == (tid, turn, request) == self.target:
            self.confirmed.set()

    def matches_decision(self, tid, turn, request):
        return self.confirmed.is_set() and self.decision == (tid, turn, request) == self.target


def show_request(root, review, done):
    window = tk.Toplevel(root)
    window.title("Pulse · Codex 隔离线程")
    window.attributes("-topmost", True)
    window.configure(bg="white")
    scale = window.winfo_fpixels("1i") / 96
    width = round(416*scale)
    tid, turn, request = review.target

    def label(text, size, color, bold=False):
        item = tk.Label(window, text=text, bg="white", fg=color,
                        font=(FACE, size, "bold" if bold else "normal"),
                        justify="left", anchor="w", wraplength=width)
        item.pack(fill="x", padx=24, pady=6)
        return item

    label("Codex 正在等待你的决定", 14, "#181a21", True)
    label(f"隔离只读线程   ·   {tid[-6:]}   ·   本轮 {turn[-6:]}", 10, "#526079")
    label("以下是本次真实权限请求。请点击「拒绝」完成测试。", 10, "#181a21")
    label(review.command, 9, "#404555")
    state = label("本窗口没有批准入口。关闭窗口会取消测试。", 9, "#646974")

    def refuse():
        if not review.confirmed.is_set() or review.resolved_at or done.is_set():
            return
        review.refused_at = time.monotonic()
        review.decision = (tid, turn, request)
        button.configure(state="disabled", text="已点击拒绝")
        state.configure(text="正在等待 Codex 确认请求已解除…")
        note("收到用户手动拒绝")

    button = tk.Button(window, text="拒绝", font=(FACE, 11, "bold"),
                       bg="#b32636", fg="white", relief="flat", cursor="hand2",
                       padx=32, pady=9, command=refuse)
    button.pack(anchor="e", padx=24, pady=(6, 18))
    window.protocol("WM_DELETE_WINDOW", review.cancel.set)
    window.update_idletasks()
    x = (window.winfo_screenwidth() - window.winfo_reqwidth())//2
    y = (window.winfo_screenheight() - window.winfo_reqheight())//2
    window.geometry(f"+{x}+{y}")
    window.lift()
    return window, state


def exercise(cli):
    review = Review()
    outcome = {}
    report = {}
    done = threading.Event()
    errors = []

    def native():
        try:
            outcome.update(run_native(cli, manual=review))
        finally:
            done.set()

    worker = threading.Thread(target=native)

    def ready(root, card, collapse, close):
        dialog = None
        clicked_at = None
        collapse()
        worker.start()
        note("等待隔离线程产生真实人工请求")

        def fail(_kind, exc, _traceback):
            errors.append(exc)
            close()

        root.report_callback_exception = fail


        def step():
            nonlocal dialog, clicked_at
            now = time.monotonic()
            data = card.data
            visible = (review.ready.is_set() and data and data[1] == "待审批"
                       and data[0][:2] == review.target[:2] and data[0][3] == (review.target[2],)
                       and card.winfo_ismapped() and card.winfo_height() >= card.full_height)
            if visible and not clicked_at:
                report["request_to_card_ms"] = round((now-review.requested_at)*1000)
                note("胶囊已展开", **report)
                click(card)
                clicked_at = now
            if visible and clicked_at and not review.refused_at and now-clicked_at >= .3:
                report["kept_until_action"] = True
            if review.confirmed.is_set() and not dialog and clicked_at and not done.is_set():
                dialog = show_request(root, review, done)
            if dialog and dialog[0].winfo_ismapped() and not report.get("same_target"):
                report["same_target"] = review.opened == review.target
                report["click_to_window_ms"] = round((now-clicked_at)*1000)
                note("App Server 复核同一线程，拒绝窗口已显示", **report)
            if review.resolved_at and review.refused_at and not visible and not data and (
                    not card.winfo_ismapped() and card.winfo_toplevel().winfo_ismapped()):
                if not report.get("removed"):
                    report["removed"] = True
                    report["click_refuse_to_clear_ms"] = round((now-review.refused_at)*1000)
                    report["resolved_to_clear_ms"] = round((now-review.resolved_at)*1000)
                    note("原生请求解除，胶囊提醒已自动消失", **report)
                    if dialog:
                        dialog[1].configure(text="Codex 已确认请求解除，提醒已撤下。")
            if done.is_set() and (not review.resolved_at or now-review.resolved_at > 3):
                return close()
            root.after(100, step)

        root.after(100, step)

    try:
        with tempfile.TemporaryDirectory() as folder:
            run(review, review.open, Path(folder)/"selection.json", on_ready=ready)
    finally:
        review.cancel.set()
        if worker.ident:
            worker.join(timeout=15)
    if errors:
        raise errors[0]
    note("协议结果", **outcome)
    note("浮窗结果", **report)
    return outcome.get("ok") and all(report.get(k) for k in
                                     ("same_target", "kept_until_action", "removed"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", required=True, help="本机 Codex 引擎路径")
    raise SystemExit(0 if exercise(parser.parse_args().cli) else 1)
