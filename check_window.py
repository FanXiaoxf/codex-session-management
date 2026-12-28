"""Integration smoke test for our Tk widgets, with a stub URI opener. No Codex UI input."""
import gc
import sys
import time
import tkinter as tk
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from pulse import Monitor
from pulse_projects import load_selection
import pulse_ui


def main():
    if not sys.stdout.isatty():
        sys.stdout.reconfigure(encoding="utf8")
    mainloop = tk.Tk.mainloop
    clicks = []
    monitor = Monitor()
    rows = monitor.snapshot()
    count = len(rows)
    if not count:
        raise ValueError("需要本机至少一条会话")
    results = []
    errors = []
    projects = monitor.projects
    selected = frozenset(sorted(projects, key=lambda k: -projects[k].count)[:2])
    expected = [r for r in rows if r["project_key"] in selected]

    def click(tid):
        clicks.append(tid)
        return "跳转回调验证"

    def widgets(parent):
        for child in parent.winfo_children():
            yield child
            yield from widgets(child)

    def run(root):
        end = time.monotonic()+52
        controls = list(widgets(root))
        def fail(exc_type, exc_value, traceback):
            errors.append(exc_value)
            root.destroy()
        root.report_callback_exception = fail
        def button(name):
            return next(x for x in widgets(root) if isinstance(x,tk.Button) and x["text"]==name)
        def picker():
            return next(x for x in widgets(root) if isinstance(x,pulse_ui.ProjectPicker))
        canvas = next(x for x in controls if isinstance(x,tk.Canvas) and x.winfo_toplevel() == root)
        mini = next(x for x in controls if isinstance(x,tk.Canvas) and x.winfo_toplevel() != root)
        switch = next(x for x in controls if isinstance(x,tk.Checkbutton))
        switch.invoke()

        def choose():
            if time.monotonic()>end:
                raise TimeoutError("项目目录加载超时")
            if not any(isinstance(x, tk.Button) and x["text"] == f"全部  {count}" for x in controls):
                return root.after(150, choose)
            button("全部项目  ▾").invoke()
            panel = picker()
            assert len(panel.choices)==len(projects)
            assert panel.selection() is None
            assert all(item["text"].startswith("项目 ") for _, item, _ in panel.choices.values())
            button("全选当前").invoke()
            assert panel.selection()==frozenset(projects)
            button("清空").invoke()
            assert str(panel.confirm["state"])=="disabled"
            for key in selected:
                panel.choices[key][1].invoke()
            assert panel.selection()==selected
            button("取消").invoke()
            assert not preferences.exists()
            button("全部项目  ▾").invoke()
            assert picker().selection() is None
            for key in selected:
                picker().choices[key][1].invoke()
            button("刷新").invoke()
            root.after(450,apply_projects)

        def apply_projects():
            panel = picker()
            assert panel.selection()==selected and panel.confirm.winfo_ismapped()
            assert panel.info.winfo_ismapped()
            assert panel.confirm.winfo_x() + panel.confirm.winfo_width() <= panel.winfo_width()
            panel.confirm.invoke()
            assert load_selection(preferences)==selected
            root.after(450,check)

        def check():
            if time.monotonic()>end:
                raise TimeoutError("窗口未能按时加载或验证审批")
            if not results:
                if not any(isinstance(x,tk.Button) and x["text"]==f"全部  {len(expected)}" for x in controls):
                    return root.after(200,check)
                assert canvas.winfo_width()>160 and root.winfo_ismapped()
                assert button("验证审批").winfo_ismapped()
                assert button(f"已选 {len(selected)} 个项目  ▾").winfo_ismapped()
                texts = [canvas.itemcget(i, "text") for i in canvas.find_all() if canvas.type(i)=="text"]
                assert {s for s in texts if s.startswith("会话 ")}=={"会话 "+r["id"][-6:] for r in expected}
                canvas.event_generate("<ButtonPress-1>", x=30,y=25)
                canvas.event_generate("<ButtonRelease-1>", x=30,y=25)
                assert len(clicks)==1 and clicks[0] in {r["id"] for r in expected}
                button("收起").invoke()
                return root.after(450, check_mini)
            notes = [x["text"] for x in controls if isinstance(x,tk.Label)]
            if any("通过 · 已拒绝" in x for x in notes):
                results.append("隔离实验按钮通过")
                return button("退出").invoke()
            if any("失败 ·" in x for x in notes):
                raise AssertionError("审批按钮返回失败")
            root.after(250,check)
        def check_mini():
            assert mini.winfo_ismapped()
            labels = [mini.itemcget(i, "text") for i in mini.find_all() if mini.type(i)=="text"]
            for i, name in enumerate(pulse_ui.TABS[1:],1):
                n = sum(pulse_ui._group(r)==i for r in expected)
                assert f"{name} {n}" in labels
                button(f"{name}  {n}")
            print("全量项目",len(projects),"所选项目",len(selected),"匹配会话",len(expected),labels)
            mini.event_generate("<ButtonPress-1>",x=25,y=20)
            mini.event_generate("<ButtonRelease-1>",x=25,y=20)
            root.after(450,check_main)
        def check_main():
            assert root.winfo_ismapped()
            button("退出").invoke()

        def after_restart():
            if time.monotonic()>end:
                raise TimeoutError("没有从临时配置恢复项目选择")
            if not any(isinstance(x,tk.Button) and x["text"]==f"全部  {len(expected)}" for x in controls):
                return root.after(150, after_restart)
            button(f"已选 {len(selected)} 个项目  ▾").invoke()
            assert picker().selection()==selected and len(picker().choices)==len(projects)
            picker().every.invoke()
            picker().confirm.invoke()
            assert load_selection(preferences) is None
            root.after(500, check_restored)

        def check_restored():
            assert button(f"全部  {count}").winfo_ismapped()
            results.append("多选、取消、刷新、隐私、真实会话、跳转回调、胶囊计数、重启恢复与切回全部通过")
            button("验证审批").invoke()
            root.after(400,check)
        root.after(500,after_restart if preferences.exists() else choose)
        mainloop(root)

    with TemporaryDirectory() as folder, patch.object(tk.Tk, "mainloop", run):
        preferences = Path(folder)/"selection.json"
        pulse_ui.run(monitor,click,preferences)
        if not errors:
            assert load_selection(preferences)==selected
            # Dispose of the previous test interpreter on its owning UI thread.
            gc.collect()
            pulse_ui.run(Monitor(),click,preferences)
    if errors:
        raise errors[0]
    print(count,results)
    if len(results)!=2:
        raise RuntimeError("检查提前结束")


if __name__=="__main__":
    main()
