"""Exercise Puppy's real Tk alerts with synthetic snapshots and a fake URI opener."""

from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import time
import tkinter as tk
from unittest.mock import patch

from pulse_projects import Project, load_filters, load_selection, save_selection
import pulse_ui


ALPHA, BETA, HIDDEN = ("a" * 64, "b" * 64, "c" * 64)
SELECTED = frozenset({ALPHA, BETA})
PROJECTS = {ALPHA: "Alpha", BETA: "Beta", HIDDEN: "Excluded"}
TITLES = {1: "历史任务", 2: "构建服务", 3: "选择参数", 4: "发布确认",
          5: "请求复核", 6: "其他项目"}
ROOTS = {1: ALPHA, 2: ALPHA, 3: BETA, 4: ALPHA, 5: BETA, 6: HIDDEN}


def thread_id(n):
    return f"11111111-2222-3333-4444-{n:012d}"


def session(n, status):
    project = ROOTS[n]
    stamp = time.time() - (3600 if n == 1 else 0)
    return dict(id=thread_id(n), turn=f"turn-{n}", project_key=project,
                project=PROJECTS[project], title=TITLES[n], status=status, updated=stamp,
                completed_at=stamp if status == "本轮结束" else None,
                questions=int(status == "待回复"), request_ids=(), openable=True,
                pending=status in ("待审批", "待回复", "核实审批"), source="测试", evidence="合成数据")


class FakeMonitor:
    def __init__(self):
        self.projects = {}
        self.notice = "合成数据"
        self.scopes = []
        self.rows = (session(1, "本轮结束"), session(2, "运行中"), session(3, "运行中"),
                     session(4, "运行中"), session(5, "运行中"), session(6, "待审批"))

    def snapshot(self, scope):
        self.scopes.append(scope)
        rows = self.rows
        self.projects = {key: Project(label, sum(row["project_key"] == key for row in rows))
                         for key, label in PROJECTS.items()}
        return [row.copy() for row in rows if scope is None or row["project_key"] in scope]


def widgets(parent):
    for child in parent.winfo_children():
        yield child
        yield from widgets(child)


def labels(canvas):
    return " ".join(canvas.itemcget(item, "text") for item in canvas.find_all()
                    if canvas.type(item) == "text")


def click(canvas, x=.32, y=.5):
    assert canvas.winfo_ismapped(), "点击目标不可见"
    point = dict(x=round(canvas.winfo_width() * x), y=round(canvas.winfo_height() * y))
    canvas.event_generate("<ButtonPress-1>", **point)
    canvas.event_generate("<ButtonRelease-1>", **point)


def expect_card(card, state, n=None):
    assert card.winfo_ismapped(), f"没有显示{state}提醒"
    text = labels(card)
    assert state in text, (state, text)
    if n is not None:
        assert TITLES[n] in text, (TITLES[n], text)


def main():
    if sys.stdout and not sys.stdout.isatty():
        sys.stdout.reconfigure(encoding="utf8")
    monitor = FakeMonitor()
    opened, errors = [], []
    mainloop = tk.Tk.mainloop
    finished = False

    def fake_opener(tid):
        opened.append(tid)
        if len(opened) == 1:
            raise OSError("模拟跳转失败")
        return "模拟跳转成功"

    def run(root):
        def fail(_kind, value, _traceback):
            errors.append(value)
            root.destroy()

        root.report_callback_exception = fail
        deadline = time.monotonic() + 30

        def exercise():
            nonlocal finished
            controls = list(widgets(root))

            def button(name):
                return next(w for w in controls if isinstance(w, tk.Button) and w["text"] == name)

            def canvas_for(window, card=False):
                matches = [w for w in controls if isinstance(w, tk.Canvas)
                           and isinstance(w, pulse_ui.AlertCard) == card
                           and (w.winfo_toplevel() == root) == (window == "panel")]
                assert len(matches) == 1, (window, card, matches)
                return matches[0]

            def refresh(*rows):
                # Keep an out-of-scope approval present throughout the test.
                monitor.rows = rows + (session(6, "待审批"),)
                before = len(monitor.scopes)
                button("刷新").invoke()
                yield 400
                while len(monitor.scopes) == before:
                    yield 120
                # A slow poll can land just after the most recent Tk redraw.
                yield 150
                assert all(scope == SELECTED for scope in monitor.scopes)

            panel, pill = canvas_for("panel", True), canvas_for("pill", True)
            listing, mini = canvas_for("panel"), canvas_for("pill")
            privacy = next(w for w in controls if isinstance(w, tk.Checkbutton) and w["text"] == "隐私")
            while TITLES[1] not in labels(listing):
                yield 120
            assert TITLES[6] not in labels(listing)
            assert not panel.winfo_ismapped(), "历史结束会话不应弹出"
            old = dict(session(3, "待回复"), updated=time.time()-2*86400)
            yield from refresh(session(2, "运行中"), old)
            expect_card(panel, "待回复", 3)
            button("已选 2 个项目  ▾").invoke()
            picker = next(w for w in widgets(root) if isinstance(w, pulse_ui.ProjectPicker))
            picker.days.set("10000")
            assert str(picker.confirm["state"]) == "disabled"
            picker.days.set("1 天")
            picker.confirm.invoke()
            yield 250
            assert load_filters(preferences) == (SELECTED, 1)
            assert TITLES[3] not in labels(listing) and not panel.winfo_ismapped()
            assert button("全部  1").winfo_ismapped() and "待处理 0" in labels(mini)
            button("已选 2 个项目 · 近 1 天  ▾").invoke()
            picker = next(w for w in widgets(root) if isinstance(w, pulse_ui.ProjectPicker))
            assert picker.day_limit() == 1
            picker.days.set("不限")
            picker.confirm.invoke()
            yield 250
            expect_card(panel, "待回复", 3)
            yield from refresh(session(2, "运行中"))
            button("收起").invoke()
            yield 400
            assert mini.winfo_ismapped() and not pill.winfo_ismapped()
            automatic = session(5, "权限检查")
            yield from refresh(session(2, "运行中"), automatic)
            assert not pill.winfo_ismapped(), "自动权限检查不应弹出"

            # A card that appears at the bottom edge must stay above the taskbar.
            win = mini.winfo_toplevel()
            left, top, right, bottom = pulse_ui._work_area(win)
            win.geometry(f"+{right-win.winfo_width()-10}+{bottom-win.winfo_height()-1}")
            yield 200
            completed = session(2, "本轮结束")
            yield from refresh(completed, automatic)
            expect_card(pill, "本轮结束", 2)
            assert pill.winfo_rooty() + pill.winfo_height() <= bottom + 1
            click(pill, .92, .20)
            yield from refresh(completed, automatic)
            assert not pill.winfo_ismapped() and not opened, "关闭后重复快照不应再次弹出"

            question = session(3, "待回复")
            approval = session(4, "待审批")
            yield from refresh(completed, question, approval, automatic)
            expect_card(pill, "待审批", 4)
            assert "下一条" in labels(pill)
            click(pill, .84, .82)
            yield 160
            expect_card(pill, "待回复", 3)
            assert not opened, "下一条不应触发跳转"

            # Only the approval remains after the question has been answered.
            point = dict(x=pill.winfo_width()//3, y=pill.winfo_height()//2)
            pill.event_generate("<ButtonPress-1>", **point)
            yield from refresh(completed, session(3, "运行中"), approval, automatic)
            expect_card(pill, "待审批", 4)
            pill.event_generate("<ButtonRelease-1>", **point)
            assert not opened, "按住鼠标时卡片切换不得跳到新会话"
            click(mini)
            yield 400
            expect_card(panel, "待审批", 4)
            privacy.invoke()
            yield 160
            expect_card(panel, "待审批")
            for canvas in (panel, listing):
                assert TITLES[4] not in labels(canvas) and PROJECTS[ALPHA] not in labels(canvas)
            button("收起").invoke()
            yield 400
            expect_card(pill, "待审批")
            assert TITLES[4] not in labels(pill) and PROJECTS[ALPHA] not in labels(pill)

            click(pill)
            yield 400
            assert opened == [thread_id(4)], opened
            expect_card(pill, "待审批")
            assert "重试" in labels(pill)
            click(pill)
            yield 400
            assert opened == [thread_id(4), thread_id(4)], opened
            expect_card(pill, "待审批")
            assert "重试" not in labels(pill)
            yield from refresh(completed, approval)
            expect_card(pill, "待审批")
            yield from refresh(completed, session(4, "运行中"))
            assert not pill.winfo_ismapped(), "审批已解除仍有提醒"
            yield from refresh(completed, question)
            click(pill)
            yield from refresh(completed, question)
            expect_card(pill, "待回复")
            assert opened[-1] == thread_id(3)
            yield from refresh(completed, session(3, "运行中"))
            assert not pill.winfo_ismapped(), "问题已解除仍有提醒"

            yield from refresh(completed, session(5, "核实审批"))
            active_card = panel if root.winfo_ismapped() else pill
            expect_card(active_card, "核实审批")
            yield from refresh(completed)
            assert not panel.winfo_ismapped() and not pill.winfo_ismapped(), "请求消失后仍有提醒"
            assert len(opened) == 3
            finished = True

        steps = exercise()

        def step():
            if time.monotonic() > deadline:
                raise TimeoutError("等待合成快照或提醒窗口超时")
            try:
                delay = next(steps)
            except StopIteration:
                next(w for w in widgets(root) if isinstance(w, tk.Button) and w["text"] == "退出").invoke()
            else:
                root.after(delay, step)

        root.after(400, step)
        mainloop(root)

    with TemporaryDirectory() as folder, patch.object(tk.Tk, "mainloop", run):
        preferences = Path(folder) / "projects.json"
        save_selection(preferences, SELECTED)
        pulse_ui.run(monitor, fake_opener, preferences)
        if errors:
            raise errors[0]
        assert finished and load_selection(preferences) == SELECTED, "提醒测试提前结束或项目选择变化"
    print("合成提醒测试通过 · 历史静默、自动检查、优先级、切换和关闭、隐私、跳转重试及自动清除")


if __name__ == "__main__":
    main()
