"""Local Tk panel for Puppy. The optional approval lab has its own event stream."""

import queue
from pathlib import Path
import threading
import time
import tkinter as tk
from tkinter import font, ttk
from pulse_alerts import AlertQueue, event_key
from pulse_display import BLUE, group as _group, run_lab as _run_lab
from pulse_projects import load_scope, matches_time, recent_rows, save_selection, selection_path, updated_seconds
from pulse_rpc import sync_observer
from pulse_sources import DEFAULT_SOURCES, PROVIDERS, save_sources


BG, INK, MUTED = "#f3f4f7", "#181a21", "#636976"
FACE = "Microsoft YaHei UI"
TABS = ("全部", "待处理", "运行中", "已结束")


def _client(row):
    provider = row.get("provider", "Codex")
    if provider == "Claude Code" and row.get("source") in ("桌面版", "VS Code", "终端"):
        return "Claude " + row["source"]
    return provider


def _age(updated):
    stamp = updated_seconds(updated)
    if not stamp:
        return "更新时间未知"
    seconds = max(0, int(time.time() - stamp))
    if seconds < 60:
        return "刚刚"
    if seconds < 3600:
        return f"{seconds // 60} 分钟前"
    if seconds < 86400:
        return f"{seconds // 3600} 小时前"
    return f"{seconds // 86400} 天前"


def _clip(value, face, width):
    value = " ".join(str(value or "").split())[:250]
    if face.measure(value) <= width:
        return value
    lo, hi = 0, len(value)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if face.measure(value[:mid] + "…") <= width:
            lo = mid
        else:
            hi = mid - 1
    return value[:lo] + "…"


def _work_area(window):
    """Account for the taskbar and monitors with negative desktop coordinates."""
    import ctypes
    from ctypes import wintypes as wt

    class Info(ctypes.Structure):
        _fields_ = [("size", wt.DWORD), ("monitor", wt.RECT), ("work", wt.RECT),
                    ("flags", wt.DWORD)]

    if hasattr(ctypes, "windll"):
        user = ctypes.WinDLL("user32")
        user.MonitorFromWindow.argtypes = [wt.HWND, wt.DWORD]
        user.MonitorFromWindow.restype = wt.HANDLE
        user.GetMonitorInfoW.argtypes = [wt.HANDLE, ctypes.POINTER(Info)]
        info = Info(ctypes.sizeof(Info))
        monitor = user.MonitorFromWindow(window.winfo_id(), 2)
        if monitor and user.GetMonitorInfoW(monitor, ctypes.byref(info)):
            area = info.work
            return area.left, area.top, area.right, area.bottom
    return 0, 0, window.winfo_screenwidth(), window.winfo_screenheight()


class AlertCard(tk.Canvas):
    """One clickable notification. It lives inside the panel or the existing pill."""

    def __init__(self, parent, px, small, bold, action, *, compact=False):
        self.px, self.small, self.bold = px, small, bold
        self.compact = compact
        self.action = action
        self.data = self.pressed = self.animation = None
        self.full_height = px(86)
        super().__init__(parent, bg="#ff00ff" if compact else BG, cursor="hand2",
                         highlightthickness=0, width=px(232), height=self.full_height)
        self.bind("<Configure>", lambda _: self.paint())
        self.bind("<ButtonPress-1>", self.press)
        self.bind("<ButtonRelease-1>", self.release)

    def show(self, data, **packing):
        old = self.data
        self.data = data
        if not data:
            if not old:
                return
            if self.animation:
                self.after_cancel(self.animation)
                self.animation = None
            self.pressed = None
            self.delete("all")
            self.pack_forget()
            return
        if not old:
            self.pack(**packing)
        if old == data:
            return
        if self.animation:
            self.after_cancel(self.animation)
        # Only the floating card changes height. The panel's list stays still on refresh.
        self.started = time.monotonic()
        self.reveal = self.compact and not old
        if not self.reveal:
            self.configure(height=self.full_height)
        self.tick()

    def tick(self):
        elapsed = time.monotonic() - self.started
        if self.reveal:
            fraction = 1 - (1 - min(1, elapsed / .19)) ** 3
            self.configure(height=max(1, round(self.full_height * fraction)))
            self.reveal = fraction < 1
        self.paint()
        self.animation = self.after(20, self.tick) if elapsed < .65 else None

    def paint(self):
        if not self.data:
            return
        key, status, project, title, position, total, failed = self.data
        px, w, h = self.px, self.winfo_width(), self.full_height
        if w < px(100):
            return
        self.delete("all")
        dark = self.compact
        ink, muted = ("#f9faff", "#bac0ce") if dark else (INK, MUTED)
        accent = {"待回复": ("#cfafff", "#7135b5"), "本轮结束": ("#73e1b2", "#087553"),
                  "失败": ("#ff9996", "#b32c34"), "已中断": ("#b8c9e9", "#566789")
                  }.get(status, ("#ffc16a", "#984c00"))[0 if dark else 1]
        radius = px(18 if dark else 13)
        self.create_polygon(0,radius, 0,0, radius,0, w-radius,0, w,0, w,radius,
                            w,h-radius, w,h, w-radius,h, radius,h, 0,h, 0,h-radius,
                            smooth=True, splinesteps=24, fill="#20232b" if dark else "white")
        # A single soft pulse draws attention without repeatedly flashing.
        t = min(1, (time.monotonic() - self.started) / .64)
        r = px(4 + 3 * (1 - abs(2*t - 1)))
        x, y = px(17), px(18)
        self.create_oval(x-r, y-r, x+r, y+r, fill=accent, outline="")
        self.create_text(px(29), y, text=status, anchor="w", fill=accent, font=self.bold)
        start = px(39) + self.bold.measure(status)
        self.create_text(start, y, text=_clip(project, self.small, w-start-px(38)),
                         anchor="w", fill=muted, font=self.small)
        self.create_text(w-px(18), y, text="×", fill=muted, font=("Segoe UI", 14))
        self.create_text(px(14), px(43), text=_clip(title, self.bold, w-px(28)), anchor="w",
                         fill=ink, font=self.bold)
        hint = "打开失败 · 重试" if failed else ("打开主窗口  ›" if key[0].startswith(("dsh:", "antigravity:")) else "打开会话  ›")
        self.create_text(px(14), px(68), text=hint, anchor="w", font=self.small,
                         fill=("#ff9996" if dark else "#b32c34") if failed else muted)
        if total > 1:
            self.create_text(w-px(14), px(68), text=f"{position}/{total}   下一条",
                             anchor="e", fill="#93bfff" if dark else BLUE, font=self.small)

    def hit(self, event):
        if not self.data or not (0 <= event.x < self.winfo_width() and
                                 0 <= event.y < self.winfo_height()):
            return None
        right = self.winfo_width() - event.x
        if right <= self.px(37) and event.y <= self.px(34):
            return self.data[0], "dismiss"
        if self.data[5] > 1 and right <= self.px(104) and event.y >= self.px(54):
            return self.data[0], "next"
        return self.data[0], "open"

    def press(self, event):
        self.pressed = self.hit(event)

    def release(self, event):
        pressed, self.pressed = self.pressed, None
        # A higher priority event may have arrived while the mouse was down.
        if pressed and pressed == self.hit(event):
            self.action(*pressed)


class ProjectPicker(tk.Frame):
    """A draft stays local to this view, even while the monitor is refreshing."""

    def __init__(self, root, projects, selected, hidden, apply, cancel, px, face, button, max_days, keep_active):
        super().__init__(root, bg="white", highlightthickness=1, highlightbackground="#dce0e9")
        self.projects = projects
        self.apply = apply
        self.all = tk.BooleanVar(self, value=selected is None)
        self.choices = {}
        top = tk.Frame(self, bg="white")
        top.pack(fill="x", padx=px(9), pady=px(7))
        self.every = tk.Checkbutton(top, text="全部项目", font=face, variable=self.all,
                                    bg="white", fg=INK, activebackground="white",
                                    command=self.choose_all, cursor="hand2")
        self.every.pack(side="left")
        tk.Label(top, text="含新项目", bg="white", fg=MUTED, font=face).pack(side="left")
        for text, action in (("清空", lambda: self.set_current(False)),
                             ("全选当前", lambda: self.set_current(True))):
            control = button(top, text, action)
            control.configure(bg="white")
            control.pack(side="right")

        period = tk.Frame(self, bg="white")
        period.pack(fill="x", padx=px(12), pady=(0, px(10)))
        tk.Label(period, text="最后更新", bg="white", fg=INK, font=face).pack(side="left")
        self.days = tk.StringVar(self, value=f"{max_days} 天" if max_days else "不限")
        ttk.Combobox(period, textvariable=self.days, width=8, font=face,
                     values=("不限", "1 天", "3 天", "7 天", "30 天")).pack(side="left", padx=px(10))
        self.keep_active = tk.BooleanVar(self, value=keep_active)
        tk.Checkbutton(period, text="始终显示待处理和运行中", variable=self.keep_active,
                       bg="white", activebackground="white", fg=INK, font=face).pack(side="left")
        self.days.trace_add("write", lambda *_: self.render())

        foot = tk.Frame(self, bg=BG)
        foot.pack(side="bottom", fill="x")
        self.confirm = button(foot, "应用", self.submit)
        self.confirm.configure(bg=BLUE, fg="white", activebackground="#104ca0",
                               activeforeground="white", disabledforeground=MUTED, padx=px(16))
        self.confirm.pack(side="right", padx=px(10), pady=px(9))
        button(foot, "取消", cancel).pack(side="right")
        self.info = tk.Label(foot, font=face, fg=MUTED, bg=BG, anchor="w", justify="left",
                             wraplength=px(220))
        self.info.pack(side="left", fill="x", padx=px(12))
        tk.Frame(self, bg="#e6e9ef", height=1).pack(fill="x")
        scroll = ttk.Scrollbar(self)
        scroll.pack(side="right", fill="y")
        view = tk.Canvas(self, bg="white", highlightthickness=0, yscrollcommand=scroll.set,
                         yscrollincrement=px(18))
        view.pack(fill="both", expand=True)
        scroll.configure(command=view.yview)
        listing = tk.Frame(view, bg="white")
        slot = view.create_window(0, 0, anchor="nw", window=listing)
        listing.bind("<Configure>", lambda e: view.configure(scrollregion=view.bbox("all")))
        view.bind("<Configure>", lambda e: view.itemconfigure(slot, width=e.width))

        def wheel(event):
            view.yview_scroll(-int(event.delta / 120) * 3, "units")
            return "break"

        view.bind("<MouseWheel>", wheel)
        listing.bind("<MouseWheel>", wheel)
        # A temporarily empty or archived project must not silently disappear on Apply.
        saved = selected or frozenset()
        keys = list(projects) + sorted(saved.difference(projects))
        for i, key in enumerate(keys, 1):
            project = projects.get(key)
            name = f"项目 {i}" if hidden else (project.label if project else f"暂无会话的项目 {i}")
            if project and project.hint and not hidden:
                name += "  ·  " + project.hint
            state = tk.BooleanVar(self, value=key in saved)
            row = tk.Frame(listing, bg="white")
            row.pack(fill="x", padx=px(5), pady=1)
            count = tk.Label(row, text=f"共 {project.count if project else 0} 条", bg="white",
                             fg=MUTED, font=face, cursor="hand2", padx=px(11))
            count.pack(side="right", fill="y")
            check = tk.Checkbutton(row, text=name, font=face, variable=state, bg="white",
                                   activebackground="#eaf2ff", selectcolor="white", anchor="w",
                                   fg=INK, justify="left", wraplength=px(275), padx=px(6),
                                   pady=px(7), cursor="hand2", command=self.choose_one)
            check.pack(fill="x")
            count.bind("<Button-1>", lambda e, item=check: item.invoke())
            for widget in (check, count, row):
                widget.bind("<MouseWheel>", wheel)
            self.choices[key] = (state, check, count)
        self.render()

    def destroy(self):
        # Child widgets point back to this Frame. Release the Tcl variables here on
        # the UI thread instead of leaving their finalizers to a polling-thread GC.
        super().destroy()
        self.choices.clear()
        self.all = self.days = self.keep_active = self.every = self.confirm = self.info = self.apply = None

    def choose_all(self):
        if self.all.get():
            for state, _, _ in self.choices.values():
                state.set(False)
        self.render()

    def set_current(self, enabled):
        self.all.set(False)
        for key, (state, _, _) in self.choices.items():
            state.set(enabled and key in self.projects)
        self.render()

    def choose_one(self):
        self.all.set(False)
        self.render()

    def selection(self):
        if self.all.get():
            return None
        return frozenset(k for k, (state, _, _) in self.choices.items() if state.get())

    def day_limit(self):
        value = self.days.get().strip()
        if value == "不限":
            return 0
        number = value.removesuffix("天").rstrip()
        if len(number) <= 4 and number.isdecimal() and int(number) > 0:
            return int(number)
        return None

    def render(self):
        selected = self.selection()
        for state, check, count in self.choices.values():
            color = "#eaf2ff" if state.get() else "white"
            check.configure(bg=color, fg=BLUE if state.get() else INK)
            count.configure(bg=color)
        if selected is None:
            info = "勾选项目可自定义监控范围"
        elif selected:
            total = sum(p.count for k, p in self.projects.items() if k in selected)
            info = f"已选 {len(selected)} 个项目 · 共 {total} 条会话"
        else:
            info = "请至少选择一个项目"
        enabled = selected is None or bool(selected)
        if self.day_limit() is None:
            info, enabled = "请选择不限或输入 1–9999 天", False
        self.info.configure(text=info, fg=MUTED)
        self.confirm.configure(state="normal" if enabled else "disabled",
                               bg=BLUE if enabled else "#e1e5ed")

    def submit(self):
        selection = self.selection()
        days = self.day_limit()
        if days is not None and (selection is None or selection):
            try:
                self.apply(selection, days, self.keep_active.get())
            except (OSError, ValueError):
                self.info.configure(text="保存失败，请检查设置目录权限", fg="#b32030")


def run(monitor, opener, preferences=None, *, on_ready=None):
    preferences = preferences or selection_path()
    try:
        selected, max_days, keep_active = load_scope(preferences)
    except (ValueError, OSError):
        selected = frozenset()  # Pause until the user explicitly chooses a scope.
        max_days = 0
        keep_active = False
    root = tk.Tk()
    sources = getattr(monitor, "sources", DEFAULT_SOURCES)
    root.title("Puppy · 会话浮窗")
    icon = Path(__file__).with_name("desktop") / "Puppy.ico"
    if icon.is_file():
        try:
            root.iconbitmap(default=str(icon))
        except tk.TclError:
            pass
    root.configure(bg=BG)
    root.attributes("-topmost", True)
    scale = root.winfo_fpixels("1i") / 96

    def px(n):
        return round(n * scale)

    width, height = px(454), min(px(588), int(root.winfo_screenheight() * .82))
    root.geometry(f"{width}x{height}+{max(0, root.winfo_screenwidth()-width-px(38))}+{px(58)}")
    root.minsize(px(420), px(300))
    title_face = font.Font(family=FACE, size=10, weight="bold")
    small = font.Font(family=FACE, size=9)
    row_height = px(80)
    sessions, visible, projects = [], [], {}
    chooser = None
    tab, holding, pressed, error = 0, False, None, ""
    privacy = tk.BooleanVar(value=False)
    message = tk.StringVar(value="正在读取本机会话…")
    refresh, stop = threading.Event(), threading.Event()
    results = queue.Queue()
    lab_events = queue.Queue()
    lab_thread = None
    next_update = None

    def close():
        stop.set()
        refresh.set()
        if next_update is not None:
            root.after_cancel(next_update)
        if dismiss_feedback is not None:
            root.after_cancel(dismiss_feedback)
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", close)
    header = tk.Frame(root, bg=BG)
    header.pack(fill="x", padx=px(14), pady=px(11))
    tk.Label(header, text="Puppy", bg=BG, fg=INK, font=("Segoe UI", 17, "bold")).pack(side="left")

    def button(parent, label, command):
        return tk.Button(parent, text=label, command=command, bg=BG, fg=BLUE, font=small,
                         relief="flat", borderwidth=0, activebackground="#e2e6ee",
                         cursor="hand2", padx=px(7), pady=px(5))

    button(header, "收起", lambda: collapse()).pack(side="right")
    button(header, "刷新", refresh.set).pack(side="right")
    button(header, "来源", lambda: choose_sources()).pack(side="right")
    picker = button(header, "全部项目  ▾", lambda: toggle_picker())
    picker.configure(bg="white", fg=INK, padx=px(12), state="disabled")
    picker.pack(side="right", padx=px(6))
    body = tk.Frame(root, bg=BG)
    body.pack(fill="both", expand=True)
    bar = tk.Frame(body, bg="#e6e9ef")
    bar.pack(fill="x", padx=px(15), pady=(0, px(10)))
    tabs = []
    for i, text in enumerate(TABS):
        item = button(bar, text, lambda index=i: select(index))
        item.grid(row=0, column=i, sticky="ew", padx=2, pady=2)
        bar.columnconfigure(i, weight=1, uniform="tabs")
        tabs.append(item)

    foot = tk.Frame(body, bg=BG)
    foot.pack(side="bottom", fill="x", padx=px(13), pady=(px(3), px(9)))
    lab_label = tk.Label(foot, text="核实审批是线索，待审批是已确认请求。实验只用模拟模型。", font=small,
                         fg=MUTED, bg=BG, anchor="w", wraplength=px(388), justify="left")
    lab_label.pack(side="bottom", fill="x")
    feedback = tk.Label(foot, font=small, fg=MUTED, bg=BG, anchor="w",
                        wraplength=px(388), justify="left")
    dismiss_feedback = None

    def show_lab(text, color):
        lab_label.configure(text="隔离实验 · 本机模拟模型 · " + text, fg=color)

    def start_lab():
        nonlocal lab_thread
        if lab_thread is not None:
            return
        lab_button.configure(state="disabled", text="验证中…")
        show_lab("启动中…", BLUE)
        # Allow the fixture to finish cleaning up even if the panel is closed.
        lab_thread = threading.Thread(target=_run_lab, args=(lab_events,), daemon=False)
        try:
            lab_thread.start()
        except RuntimeError:
            lab_thread = None
            lab_button.configure(state="normal", text="验证审批")
            show_lab("启动失败，命令未执行", "#b32030")

    button(foot, "退出", close).pack(side="right")
    tk.Checkbutton(foot, text="隐私", variable=privacy, command=lambda: draw(),
                   bg=BG, fg=MUTED, font=small, activebackground=BG).pack(side="right")
    lab_button = button(foot, "验证审批", start_lab)
    lab_button.pack(side="right")
    tk.Label(foot, textvariable=message, font=small, fg=MUTED, bg=BG, anchor="w",
             wraplength=px(215), justify="left").pack(fill="x", expand=True)
    container = tk.Frame(body, bg=BG)
    container.pack(fill="both", expand=True, padx=(px(14), px(4)))
    scroll = ttk.Scrollbar(container)
    scroll.pack(side="right", fill="y")
    canvas = tk.Canvas(container, bg=BG, highlightthickness=0, yscrollcommand=scroll.set,
                       yscrollincrement=px(20), cursor="hand2")
    canvas.pack(fill="both", expand=True)
    scroll.configure(command=canvas.yview)

    pill = tk.Toplevel(root)
    pill.withdraw()
    pill.configure(bg="#ff00ff")
    pill.overrideredirect(True)
    pill.attributes("-topmost", True, "-transparentcolor", "#ff00ff")
    mini = tk.Canvas(pill, width=px(232), height=px(42), highlightthickness=0,
                     bg="#ff00ff", cursor="hand2")
    mini.pack()
    mini.create_line(px(21), px(21), px(211), px(21), width=px(41),
                     fill="#191b21", capstyle="round")
    counters = [mini.create_text(px(43 + i*73), px(21), font=small, fill=color)
                for i, color in enumerate(("#ffc16a", "#87bfff", "#83ddb0"))]
    drag = []
    alerts = AlertQueue()
    browsing = failed_alert = None

    def show_alert():
        nonlocal browsing, failed_alert
        items = recent_rows(alerts.items, max_days, keep_active)
        data = None
        if items:
            index = next((i for i, row in enumerate(items) if event_key(row) == browsing), 0)
            row = items[index]
            key = event_key(row)
            if browsing != key:
                browsing = None
            if failed_alert != key:
                failed_alert = None
            project = row["project"]
            title = row["title"] or row["id"][-8:]
            if privacy.get():
                project, title = "隐私模式", "会话 " + row["id"][-6:]
            project = _client(row) + " · " + project
            data = (key, row["status"], project, title, index+1, len(items), failed_alert == key)
        else:
            browsing = failed_alert = None
        banner.show(data, before=bar, fill="x", padx=px(15), pady=(0, px(9)))
        floating.show(data, pady=(px(6), 0))

    def handle_alert(key, command):
        nonlocal browsing, failed_alert
        items = recent_rows(alerts.items, max_days, keep_active)
        index = next((i for i, row in enumerate(items) if event_key(row) == key), None)
        if index is None:
            return
        row = items[index]
        if selected is not None and row["project_key"] not in selected:
            return
        if command == "next":
            browsing = event_key(items[(index + 1) % len(items)])
        elif command == "dismiss":
            alerts.dismiss(row["id"])
        else:
            try:
                opener(row["id"])
            except Exception:
                failed_alert = key
                refresh.set()
            else:
                failed_alert = None
                if row.get("provider") not in ("DSH", "Antigravity"):
                    alerts.launched(row["id"])
        show_alert()

    banner = AlertCard(body, px, small, title_face, handle_alert)
    floating = AlertCard(pill, px, small, title_face, handle_alert, compact=True)

    def keep_visible(event=None):
        if not pill.winfo_ismapped() or (drag and drag[4]):
            return
        x, y = pill.winfo_x(), pill.winfo_y()
        left, top, right, bottom = _work_area(pill)
        new_x = max(left, min(x, right - px(232)))
        new_y = max(top, min(y, bottom - px(134 if floating.data else 42)))
        if (x, y) != (new_x, new_y):
            pill.geometry(f"+{new_x}+{new_y}")

    pill.bind("<Map>", keep_visible)

    def label_picker():
        if selected is None:
            text = "全部项目"
        elif selected:
            text = f"已选 {len(selected)} 个项目"
        else:
            text = "重新选择项目"
        if max_days:
            text += f" · 近 {max_days} 天"
        picker.configure(text=text + ("  ▴" if chooser is not None else "  ▾"))

    def choose_sources():
        cancel_picker()
        dialog = tk.Toplevel(root)
        dialog.title("会话来源")
        dialog.transient(root)
        dialog.geometry(f"+{root.winfo_x()+px(32)}+{root.winfo_y()+px(60)}")
        draft = {name: tk.BooleanVar(value=name in sources) for name in PROVIDERS}
        for name, value in draft.items():
            label = name + " · 仅打开主窗口" if name in ("DSH", "Antigravity") else name
            tk.Checkbutton(dialog, text=label, variable=value, font=small).pack(anchor="w", padx=16, pady=6)
        info = tk.Label(dialog, text="至少选择一个来源，沿用项目和时间筛选", font=small)
        info.pack(padx=14)

        def apply():
            nonlocal sources, projects
            try:
                sources = save_sources(preferences, [k for k, v in draft.items() if v.get()])
            except (ValueError, OSError):
                info.configure(text="未保存，请检查选择和设置目录权限", fg="#b32030")
                return
            dialog.destroy()
            sessions.clear()
            projects = {}
            alerts.restrict_sources(sources)
            picker.configure(state="disabled")
            message.set("正在更新会话来源…")
            select(0)
            refresh.set()

        button(dialog, "应用", apply).pack(pady=10)
        dialog.grab_set()

    def cancel_picker():
        nonlocal chooser
        if chooser is not None:
            chooser.destroy()
            chooser = None
            body.pack(fill="both", expand=True)
            label_picker()
            picker.focus_set()

    def accept_picker(scope, days, protect):
        nonlocal selected, max_days, keep_active
        save_selection(preferences, scope, days, protect)
        selected, max_days, keep_active = scope, days, protect
        alerts.restrict(scope)
        cancel_picker()
        if scope is not None:
            sessions[:] = [s for s in sessions if s["project_key"] in scope]
        message.set("正在更新所选项目…")
        feedback.pack_forget()
        select(0)
        refresh.set()

    def toggle_picker():
        nonlocal chooser
        if chooser is not None:
            return cancel_picker()
        chooser = ProjectPicker(root, projects, selected, privacy.get(), accept_picker,
                                cancel_picker, px, small, button, max_days, keep_active)
        body.pack_forget()
        chooser.pack(fill="both", expand=True, padx=px(14), pady=(0, px(14)))
        label_picker()
        chooser.every.focus_set()

    def collapse():
        cancel_picker()
        x, y = root.winfo_x(), root.winfo_y()
        pill.geometry(f"+{x}+{y}")
        root.withdraw()
        pill.deiconify()
        pill.lift()

    def start_drag(e):
        drag[:] = [e.x_root, e.y_root, pill.winfo_x(), pill.winfo_y(), False]

    def move(e):
        dx, dy = e.x_root - drag[0], e.y_root - drag[1]
        if abs(dx) + abs(dy) > px(4):
            drag[4] = True
        if drag[4]:
            pill.geometry(f"+{drag[2]+dx}+{drag[3]+dy}")

    def expand(e):
        if drag and drag[4]:
            drag.clear()
            keep_visible()
            return
        x, y = pill.winfo_x(), pill.winfo_y()
        left, top, right, bottom = _work_area(pill)
        x = max(left, min(x, right-root.winfo_width()))
        y = max(top, min(y, bottom-root.winfo_height()-px(40)))
        pill.withdraw()
        root.geometry(f"+{x}+{y}")
        root.deiconify()
        root.lift()

    mini.bind("<ButtonPress-1>", start_drag)
    mini.bind("<B1-Motion>", move)
    mini.bind("<ButtonRelease-1>", expand)
    mini.bind("<Button-3>", lambda e: close())
    root.bind("<Escape>", lambda e: cancel_picker() if chooser is not None else collapse())

    def select(index):
        nonlocal tab
        tab = index
        canvas.yview_moveto(0)
        draw()

    def draw():
        if holding:
            return
        show_alert()
        hidden = privacy.get()
        label_picker()
        rows = recent_rows(sessions, max_days, keep_active)
        labels = {k: f"项目 {i}" if hidden else p.label for i, (k, p) in enumerate(projects.items(), 1)}
        for i, item in enumerate(tabs):
            count = sum(not i or _group(s) == i for s in rows)
            item.configure(text=f"{TABS[i]}  {count}", fg=INK if i == tab else MUTED,
                           bg="white" if i == tab else "#e6e9ef")
        for i, cid in enumerate(counters, 1):
            count = sum(_group(s) == i for s in rows)
            label = f"{TABS[i]} {count if count <= 99 else '99+'}"
            mini.itemconfigure(cid, text=("同步异常" if i == 2 else "") if error else label)
        visible[:] = [s for s in rows if not tab or _group(s) == tab]
        canvas.delete("all")
        w = canvas.winfo_width()
        canvas.configure(scrollregion=(0, 0, w, len(visible)*row_height))
        if not visible:
            empty = "没有匹配的会话"
            if selected == frozenset():
                empty = "无法读取项目设置，请重新选择监控项目"
            elif max_days and not rows:
                empty = f"最近 {max_days} 天没有更新的会话，可在顶部更改范围"
            elif selected and not sessions:
                empty = "所选项目暂无会话，可在顶部更改范围"
            canvas.create_text(w//2, px(50), text=empty, font=small, fill=MUTED)
        for idx, row in enumerate(visible):
            y = idx * row_height
            color = {"失败": "#c33636", "待审批": "#9b5100", "待回复": "#7c46bd",
                     "核实审批":"#965800", "权限检查":"#486ab0",
                     "运行中": BLUE, "重连中": BLUE, "本轮结束": "#10805a"}.get(row["status"], MUTED)
            canvas.create_rectangle(0, y, w, y+px(74), fill="white", outline="")
            canvas.create_oval(px(11), y+px(15), px(19), y+px(23), fill=color, outline="")
            title = "会话 " + row["id"][-6:] if hidden else row["title"] or row["id"][-8:]
            project = labels[row["project_key"]]
            meta = f"{_client(row)}   ·   {project}   ·   {_age(row['updated'])}"
            evidence = "会话信息已隐藏" if hidden else f"{row['source']}  ·  {row['evidence']}"
            for offset, value, face, fg, limit in (
                    (19, title, title_face, INK, w-px(129)),
                    (40, meta, small, MUTED, w-px(48)),
                    (59, evidence, small, MUTED, w-px(48))):
                canvas.create_text(px(29), y+px(offset), text=_clip(value, face, limit),
                                   anchor="w", font=face, fill=fg)
            canvas.create_text(w-px(13), y+px(19), text=row["status"] + "  ›", fill=color,
                               anchor="e", font=title_face if _group(row) in (1, 2) else small)

    def hit(e):
        idx = int(canvas.canvasy(e.y) // row_height)
        inside = 0 <= e.x < canvas.winfo_width() and 0 <= e.y < canvas.winfo_height()
        if inside and 0 <= idx < len(visible) and canvas.canvasy(e.y) % row_height < px(74):
            if matches_time(visible[idx], max_days, keep_active, time.time()):
                return visible[idx]["id"]

    def press(e):
        nonlocal pressed, holding
        pressed, holding = hit(e), True

    def release(e):
        nonlocal holding, dismiss_feedback
        holding = False
        if pressed and pressed == hit(e):
            try:
                feedback.configure(text=opener(pressed), fg=MUTED)
                if not pressed.startswith(("dsh:", "antigravity:")):
                    alerts.launched(pressed)
            except Exception as exc:
                feedback.configure(text="跳转失败" if privacy.get() else f"跳转失败 · {str(exc)[:72]}",
                                   fg="#b32030")
            feedback.pack(side="bottom", fill="x", before=lab_label)
            if dismiss_feedback is not None:
                root.after_cancel(dismiss_feedback)
            dismiss_feedback = root.after(4500, feedback.pack_forget)
        draw()

    canvas.bind("<ButtonPress-1>", press)
    canvas.bind("<ButtonRelease-1>", release)
    canvas.bind("<Configure>", lambda e: draw())
    canvas.bind("<MouseWheel>", lambda e: canvas.yview_scroll(-int(e.delta/120)*3, "units"))

    def poll():
        while not stop.is_set():
            refresh.clear()
            scope = selected, sources
            try:
                if scope[1] != getattr(monitor, "sources", DEFAULT_SOURCES):
                    monitor.sources = scope[1]
                    sync_observer(monitor)
                rows = monitor.snapshot(scope[0])
                results.put((scope, rows, monitor.projects, "", time.strftime("%H:%M:%S"), monitor.notice))
            except Exception as exc:
                results.put((scope, None, None, type(exc).__name__, "", ""))
            refresh.wait(1.5)

    def update():
        nonlocal error, lab_thread, projects, next_update, browsing
        while not lab_events.empty():
            text, color, finished = lab_events.get_nowait()
            show_lab(text, color)
            if finished:
                lab_thread.join()
                lab_thread = None
                lab_button.configure(state="normal", text="验证审批")
        while not results.empty():
            scope, rows, inventory, issue, stamp, status = results.get_nowait()
            if scope != (selected, sources):
                continue  # An in-flight poll from before Apply must not replace the new scope.
            error = issue
            if error:
                message.set(f"同步异常 · {error}，保留上次结果")
            else:
                projects = inventory
                picker.configure(state="normal")
                sessions[:] = rows
                # Track hidden requests too, so widening the range cannot revive dismissed alerts.
                before = {event_key(item) for item in recent_rows(alerts.items, max_days, keep_active)}
                alerts.update(rows, selected)
                if any(event_key(item) not in before for item in recent_rows(alerts.items, max_days, keep_active)):
                    browsing = None
                message.set(f"{stamp} 更新 · {status}")
            draw()
        next_update = root.after(120, update)

    worker = threading.Thread(target=poll, daemon=True)
    worker.start()
    update()
    try:
        if on_ready:
            root.after_idle(lambda: on_ready(root, floating, collapse, close))
        root.mainloop()
    finally:
        stop.set()
        refresh.set()
        worker.join(timeout=1)
