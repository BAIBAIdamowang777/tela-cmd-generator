# -*- coding: utf-8 -*-
"""
Tela 命令生成器
只做两件事：读取模型/提示词文件列表，生成可粘贴的 tela 命令文本。
不会运行 tela，不会写入 D:\\tela、~/.tela、ComfyUI 模型目录，不会修改任何环境变量。
配置文件保存在本脚本旁边的 tela_cmd_config.json。
"""
import json
import os
import sys
import time

# ---- 高 DPI 感知：必须在创建 Tk 之前设置，否则 4K 屏上窗口会被系统拉伸发糊 ----
DPI_SCALE = 1.0
if sys.platform == "win32":
    try:
        import ctypes
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)  # PER_MONITOR_DPI_AWARE
        except Exception:
            ctypes.windll.user32.SetProcessDPIAware()
        try:
            _hdc = ctypes.windll.user32.GetDC(0)
            _dpi = ctypes.windll.gdi32.GetDeviceCaps(_hdc, 88)  # LOGPIXELSX
            ctypes.windll.user32.ReleaseDC(0, _hdc)
            DPI_SCALE = max(1.0, _dpi / 96.0)
        except Exception:
            DPI_SCALE = 1.0
    except Exception:
        DPI_SCALE = 1.0

import tkinter as tk
import tkinter.font as tkfont
from tkinter import filedialog, messagebox, simpledialog, ttk

APP_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(APP_DIR, "tela_cmd_config.json")


def px(n):
    """把 96dpi 基准像素换算成当前屏幕的实际像素。"""
    return int(round(n * DPI_SCALE))


SAMPLERS = ["euler", "lcm", "piflow", "res_multistep", "res_2s", "er_sde",
            "euler_ancestral", "dpmpp_2m", "dpmpp_2m_sde", "dpmpp_3m_sde"]
DIT_QUANT = ["int8", "bf16", "w4a4", "w4a8", "nvfp4", "nvfp4a8"]
VAE_DEC_QUANT = ["fp16", "int8", "int8:bf16", "int4", "(不写)"]
AUDIO = ["forced", "generate", "none"]
ONOFF = ["on", "off"]
PREVIEW = ["off", "on", "auto"]
FUSE = ["fold", "branch", "ref", "(不写)"]
SIZE_RATIOS = ["16:9", "9:16", "3:4"]
SIZE_ROWS = ["480P", "768P", "1080P", "1440P"]
# 宽高都必须是 32 的倍数（H3 要求）。第四行 1440P 约 2.8-3.7 MP，仅供测试。
SIZE_TABLE = [
    ["864x480", "480x864", "480x640"],
    ["1344x768", "768x1344", "768x1024"],
    ["1920x1088", "1088x1920", "1088x1440"],
    ["2560x1440", "1440x2560", "1440x1920"],
]
# H3 合法视频帧数是 17k+5（k>=0），24fps：5,22,39,56,73,90,107,124 ... 最大 651
FRAME_STEP = 17
FRAME_BASE = 5
FRAME_MIN = 5
FRAME_MAX = 651
FPS_FIXED = 24
REF_SIZES = ["(不写)", ":max", ":match", "0.23mp", "0.5mp", "0.92mp", "1.5mp", "2mp", "3mp"]
MODES = [("ref2va", "参考生视频"), ("fl2va", "首帧 / 首尾帧"),
         ("upscale", "视频放大"), ("image", "文生图")]

C_BG = "#1e1e1e"
C_PANEL = "#252526"
C_FG = "#e6e6e6"
C_MUTED = "#9a9a9a"
C_ACCENT = "#4a9eff"
C_ENTRY = "#2d2d2d"
C_BORDER = "#3c3c3c"
C_WARN = "#e0a030"
C_ERR = "#f07575"
C_OK = "#5dcaa5"

DEFAULT_PATHS = {
    # 首次启动的猜测值。程序只读取这些目录的文件列表，不写入其中任何内容。
    # 用界面右上角「路径设置」改成你自己的位置，或设环境变量 TELA_DIR / COMFYUI_MODELS。
    "tela_dir": os.environ.get("TELA_DIR", r"D:\tela"),
    "models_root": os.environ.get("COMFYUI_MODELS", ""),
    "output_dir": os.path.join(os.path.expanduser("~"), "Desktop"),
    "fps": 24,
}


def quote(s):
    s = (s or "").strip()
    return '"%s"' % s if s else ""


def snap_frames(n):
    """把任意帧数向上吸附到最近的合法值 17k+5（范围 5..651）。"""
    try:
        n = int(round(float(n)))
    except (TypeError, ValueError):
        return None
    if n <= FRAME_MIN:
        return FRAME_MIN
    if n >= FRAME_MAX:
        return FRAME_MAX
    k = (n - FRAME_BASE + FRAME_STEP - 1) // FRAME_STEP
    return FRAME_BASE + k * FRAME_STEP


def valid_frames():
    return [FRAME_BASE + k * FRAME_STEP
            for k in range(0, (FRAME_MAX - FRAME_BASE) // FRAME_STEP + 1)]


def fmt_time(ts):
    try:
        return time.strftime("%Y-%m-%d %H:%M", time.localtime(ts))
    except Exception:
        return ""


class FilePicker(ttk.Frame):
    """折叠式下拉选择器。

    平时只显示当前选中项（灰底，跟其他输入框一致），点开后浮层一次显示全部
    文件名 + 修改时间，点选某一项即收起。浮层画在主窗口内部，不会被别的窗口挡住。
    """

    def __init__(self, parent, variable, height=8, on_pick=None, **kw):
        super().__init__(parent, style="Panel.TFrame", **kw)
        self.var = variable
        self.on_pick = on_pick
        self.rows = []
        self.popup = None
        self._opened_at = 0.0
        self._maxrows = height
        self._font = tkfont.Font(family="Consolas", size=10)
        self.columnconfigure(0, weight=1)

        self.bar = tk.Frame(self, bg=C_ENTRY, highlightthickness=1,
                            highlightbackground=C_BORDER, highlightcolor=C_ACCENT,
                            bd=0, cursor="hand2")
        self.bar.grid(row=0, column=0, sticky="ew")
        self.bar.columnconfigure(0, weight=1)
        self.txt = tk.Label(self.bar, text="", bg=C_ENTRY, fg=C_FG,
                            anchor="w", font=("Consolas", 10), padx=px(10), pady=px(6))
        self.txt.grid(row=0, column=0, sticky="ew")
        self.arrow = tk.Label(self.bar, text="\u25be", bg=C_ENTRY, fg=C_MUTED,
                              font=("Microsoft YaHei UI", 10), padx=px(10))
        self.arrow.grid(row=0, column=1)
        for w in (self.bar, self.txt, self.arrow):
            w.bind("<Button-1>", self._toggle)
            w.bind("<Enter>", lambda e: self._hover(True))
            w.bind("<Leave>", lambda e: self._hover(False))

        self.hint = ttk.Label(self, text="", style="Muted.TLabel", anchor="w")
        self.hint.grid(row=1, column=0, sticky="ew", pady=(3, 0))

        self.var.trace_add("write", lambda *a: self._sync_display())
        self.bind("<Configure>", lambda e: self._sync_display())

    # ---------- 折叠态显示 ----------
    def _hover(self, on):
        bg = "#383838" if on else C_ENTRY
        for w in (self.bar, self.txt, self.arrow):
            w.configure(bg=bg)
        self.bar.configure(highlightbackground=C_ACCENT if on else C_BORDER)
        self.arrow.configure(fg=C_FG if on else C_MUTED)

    def _shorten(self, s, maxpx):
        if self._font.measure(s) <= maxpx:
            return s
        lo, hi = 0, len(s)
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if self._font.measure(s[:mid] + "\u2026") <= maxpx:
                lo = mid
            else:
                hi = mid - 1
        return s[:lo] + "\u2026"

    def _sync_display(self):
        val = self.var.get()
        if not val:
            self.txt.configure(text="（未选择）")
            return
        # 布局完成前 winfo_width 还是 1，这时按父容器宽度估一个值，避免截成几个字
        w = self.txt.winfo_width()
        if w <= 1:
            w = self.master.winfo_width()
        if w <= 1:
            w = px(520)
        avail = max(px(120), w - px(28))
        self.txt.configure(text=self._shorten(val, avail))
        # 布局完成后宽度会变，延后再算一次
        if w <= 1:
            self.after(60, self._sync_display)

    # ---------- 浮层 ----------
    def _toggle(self, _e=None):
        if self.popup is not None and self.popup.winfo_exists():
            self._close_popup()
        else:
            self._open_popup()

    def _open_popup(self):
        if not self.rows:
            return
        self._close_popup()
        self.update_idletasks()
        root = self.winfo_toplevel()
        labels = ["%s    %s" % (n, fmt_time(mt)) for n, mt in self.rows]
        need = max(self._font.measure(x) for x in labels) + px(48)
        line = self._font.metrics("linespace") + px(4)
        rw = root.winfo_width()
        rh = root.winfo_height()
        if rw <= 1 or rh <= 1:
            return
        # 一次显示全部行，不分页、不用滚轮。只有在真的放不下整个窗口时才出现滚动条
        by = self.bar.winfo_rooty() - root.winfo_rooty()
        below = rh - (by + self.bar.winfo_height()) - px(8)
        above = by - px(8)
        room = max(below, above)
        h_full = len(labels) * line + px(30)
        nrows = len(labels)
        if h_full > room:
            nrows = max(3, int((room - px(30)) // line))
            h_full = nrows * line + px(30)
        h = h_full
        w = max(min(need, rw - px(20)), min(need, self.bar.winfo_width()))
        # 坐标相对主窗口，浮层直接画在主窗口里，不会被别的窗口挡住
        bx = self.bar.winfo_rootx() - root.winfo_rootx()
        x = max(0, min(bx, rw - w - px(6)))
        y = by + self.bar.winfo_height()
        if y + h > rh - px(6):
            y = max(0, by - h)

        pop = tk.Frame(root, bg=C_BORDER, bd=0, highlightthickness=1,
                       highlightbackground=C_BORDER)
        pop.place(x=x, y=y, width=w, height=h)
        pop.lift()
        self.popup = pop
        self._opened_at = time.time()

        wrap = tk.Frame(pop, bg=C_ENTRY)
        wrap.pack(fill="both", expand=True, padx=1, pady=1)
        wrap.rowconfigure(0, weight=1)
        wrap.columnconfigure(0, weight=1)
        lb = tk.Listbox(wrap, height=nrows, activestyle="none",
                        exportselection=False,
                        bg=C_ENTRY, fg=C_FG, selectbackground=C_ACCENT,
                        selectforeground="#ffffff", highlightthickness=0, bd=0,
                        font=("Consolas", 10))
        ys = ttk.Scrollbar(wrap, orient="vertical", command=lb.yview)
        xs = ttk.Scrollbar(wrap, orient="horizontal", command=lb.xview)
        lb.configure(yscrollcommand=ys.set, xscrollcommand=xs.set)
        lb.grid(row=0, column=0, sticky="nsew")
        ys.grid(row=0, column=1, sticky="ns")
        xs.grid(row=1, column=0, sticky="ew")
        for lab in labels:
            lb.insert("end", lab)
        cur = self.var.get()
        for i, (name, _mt) in enumerate(self.rows):
            if name == cur:
                lb.selection_set(i)
                lb.see(i)
                break
        lb.bind("<<ListboxSelect>>", lambda e: self._pick(lb))
        lb.bind("<MouseWheel>",
                lambda e: lb.yview_scroll(-1 if e.delta > 0 else 1, "units"))
        pop.bind("<Escape>", lambda e: self._close_popup())
        lb.focus_set()

    def contains_point(self, xr, yr):
        """浮层是否包含该屏幕坐标。"""
        if self.popup is None:
            return False
        try:
            if not self.popup.winfo_exists():
                return False
            x = self.popup.winfo_rootx()
            y = self.popup.winfo_rooty()
            w = self.popup.winfo_width()
            h = self.popup.winfo_height()
            if w <= 1 or h <= 1:
                return True
            return x <= xr <= x + w and y <= yr <= y + h
        except Exception:
            return False

    def close_if_outside(self, xr, yr):
        """点击落在浮层外就收起。"""
        if self.popup is None:
            return
        if time.time() - self._opened_at < 0.3:
            return
        if not self.contains_point(xr, yr):
            self._close_popup()

    def _pick(self, lb):
        if time.time() - self._opened_at < 0.15:
            return
        sel = lb.curselection()
        if not sel:
            return
        idx = sel[0]
        if 0 <= idx < len(self.rows):
            self.var.set(self.rows[idx][0])
            if self.on_pick:
                self.on_pick(self.rows[idx][0])
        self._close_popup()

    def _close_popup(self):
        if self.popup is None:
            return
        try:
            if self.popup.winfo_exists():
                self.popup.destroy()
        except Exception:
            pass
        self.popup = None

    # ---------- 数据 ----------
    def set_items(self, items):
        """items: [(name, mtime)]，已按 mtime 倒序排好。"""
        cur = self.var.get()
        self.rows = list(items)
        names = [n for n, _ in self.rows]
        if cur not in names and self.rows:
            self.var.set(self.rows[0][0])
        self.hint.configure(text="共 %d 个文件 · 按修改时间倒序（新的在上）· 点击展开全部"
                            % len(self.rows))
        self._sync_display()
        if self.popup is not None and self.popup.winfo_exists():
            self._open_popup()

    def names(self):
        return [r[0] for r in self.rows]


class App:
    def __init__(self):
        self.root = tk.Tk()
        self.root.title("Tela 命令生成器")
        self.root.minsize(px(1240), px(900))
        self.root.geometry("%dx%d" % (px(1280), px(960)))
        self._user_resized = False
        self.root.configure(bg=C_BG)
        self.cfg = self.load_config()
        self.paths = dict(DEFAULT_PATHS)
        self.paths.update(self.cfg.get("paths", {}))
        self.presets = self.cfg.get("presets", {})
        self.mode_states = self.cfg.get("mode_states", {})
        if not isinstance(self.mode_states, dict):
            self.mode_states = {}
        self._restoring = False
        self.refs = []
        self.vars = {}
        self.pickers = {}
        self.style_setup()
        self.build_ui()
        self.rescan()
        self.apply_mode()
        self.refresh()

    def _fit_window(self, force=False):
        """按内容实际所需尺寸设定窗口大小和最小值，保证内容永远不被切掉。

        最小值 = 内容所需尺寸，所以窗口再小也缩不到切掉内容。
        窗口被用户拉大后不主动缩回去，只在内容放不下时撑大。
        """
        try:
            self.root.update_idletasks()
            kids = self.root.winfo_children()
            if not kids:
                return
            main = kids[0]
            need_w = main.winfo_reqwidth() + px(10)
            need_h = main.winfo_reqheight() + px(10)
            sw = self.root.winfo_screenwidth()
            sh = self.root.winfo_screenheight()
            max_w = sw - px(40)
            max_h = sh - px(90)
            w = max(px(900), min(need_w, max_w))
            h = max(px(600), min(need_h, max_h))
            self.root.minsize(w, h)
            cur_w = self.root.winfo_width()
            cur_h = self.root.winfo_height()
            if force or cur_w < w or cur_h < h:
                self.root.geometry("%dx%d" % (w, h))
        except Exception:
            pass

    def load_config(self):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            return {}
        if not isinstance(data, dict):
            return {}
        # 迁移旧格式：老版只有一份全局 "last"，新版按模式分开存 mode_states
        legacy = data.pop("last", None)
        ms = data.get("mode_states")
        if not isinstance(ms, dict):
            ms = {}
        if isinstance(legacy, dict) and legacy.get("mode"):
            m = legacy.get("mode")
            if m not in ms:
                ms[m] = legacy
            if not data.get("last_mode"):
                data["last_mode"] = m
        data["mode_states"] = ms
        return data

    def save_config(self):
        self.stash_mode()
        data = {"paths": self.paths, "presets": self.presets,
                "mode_states": self.mode_states,
                "last_mode": self.mode.get()}
        try:
            with open(CONFIG_PATH, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            return True
        except Exception as e:
            messagebox.showerror("保存失败", str(e))
            return False

    def style_setup(self):
        st = ttk.Style()
        st.theme_use("clam")
        base = ("Microsoft YaHei UI", 10)
        st.configure(".", background=C_BG, foreground=C_FG, fieldbackground=C_ENTRY,
                     bordercolor=C_BORDER, lightcolor=C_BORDER, darkcolor=C_BORDER,
                     font=base)
        st.configure("TFrame", background=C_BG)
        st.configure("Panel.TFrame", background=C_PANEL)
        st.configure("TLabel", background=C_BG, foreground=C_FG, font=base)
        st.configure("Panel.TLabel", background=C_PANEL, foreground=C_FG, font=base)
        st.configure("Muted.TLabel", background=C_PANEL, foreground=C_MUTED,
                     font=("Microsoft YaHei UI", 9))
        st.configure("Head.TLabel", background=C_BG, foreground=C_FG,
                     font=("Microsoft YaHei UI", 13, "bold"))
        st.configure("TEntry", fieldbackground=C_ENTRY, foreground=C_FG,
                     insertcolor=C_FG, borderwidth=1)
        st.configure("TCombobox", fieldbackground=C_ENTRY, foreground=C_FG,
                     background=C_ENTRY, arrowcolor=C_FG, borderwidth=1)
        # readonly 状态下 clam 主题默认用浅灰底（#dcdad5），配上浅色字就看不清，
        # 这里把 readonly / focus / active 全部压回深色
        st.map("TCombobox",
               fieldbackground=[("readonly", C_ENTRY), ("readonly", "focus", C_ENTRY),
                                ("readonly", "hover", C_ENTRY), ("disabled", C_BORDER)],
               foreground=[("readonly", C_FG), ("readonly", "focus", C_FG),
                           ("readonly", "hover", C_FG), ("disabled", C_MUTED)],
               background=[("active", C_BORDER), ("pressed", C_BORDER),
                           ("readonly", C_ENTRY)],
               bordercolor=[("focus", C_ACCENT), ("hover", C_ACCENT)],
               arrowcolor=[("disabled", C_MUTED), ("active", C_ACCENT)])
        st.configure("TCheckbutton", background=C_PANEL, foreground=C_FG, font=base,
                     indicatorbackground=C_ENTRY, indicatorforeground=C_FG)
        st.map("TCheckbutton",
               background=[("active", C_PANEL), ("pressed", C_PANEL),
                           ("disabled", C_PANEL)],
               foreground=[("active", C_ACCENT), ("pressed", C_ACCENT),
                           ("disabled", C_MUTED)],
               indicatorbackground=[("active", C_ENTRY), ("pressed", C_ENTRY),
                                    ("selected", C_ENTRY)],
               indicatorforeground=[("active", C_ACCENT), ("selected", C_ACCENT)])
        st.configure("TRadiobutton", background=C_PANEL, foreground=C_FG, font=base,
                     indicatorbackground=C_ENTRY, indicatorforeground=C_FG)
        st.map("TRadiobutton",
               background=[("active", C_PANEL), ("pressed", C_PANEL)],
               foreground=[("active", C_ACCENT), ("pressed", C_ACCENT)],
               indicatorbackground=[("active", C_ENTRY), ("selected", C_ENTRY)],
               indicatorforeground=[("active", C_ACCENT), ("selected", C_ACCENT)])
        st.configure("TButton", background=C_ENTRY, foreground=C_FG, borderwidth=1)
        st.map("TButton", background=[("active", C_BORDER)],
               foreground=[("active", C_FG)])
        st.configure("Accent.TButton", background=C_ACCENT, foreground="#ffffff")
        st.map("Accent.TButton", background=[("active", "#3a8ae6")])
        st.configure("Mode.TButton", background=C_ENTRY, foreground=C_FG, padding=(14, 5))
        st.configure("ModeOn.TButton", background=C_ACCENT, foreground="#ffffff", padding=(14, 5))
        st.configure("TLabelframe", background=C_PANEL, bordercolor=C_BORDER)
        st.configure("TLabelframe.Label", background=C_PANEL, foreground=C_MUTED,
                     font=("Microsoft YaHei UI", 9))
        self.root.option_add("*TCombobox*Listbox.background", C_ENTRY)
        self.root.option_add("*TCombobox*Listbox.foreground", C_FG)
        self.root.option_add("*TCombobox*Listbox.selectBackground", C_ACCENT)
        self.root.option_add("*TCombobox*Listbox.selectForeground", "#ffffff")
        self.root.option_add("*TCombobox*Listbox.highlightBackground", C_BORDER)
        self.root.option_add("*TCombobox*Listbox.highlightColor", C_ACCENT)

    def var(self, key, default=""):
        v = tk.StringVar(value=default)
        v.trace_add("write", lambda *a: self.refresh())
        self.vars[key] = v
        return v

    def bvar(self, key, default=False):
        v = tk.BooleanVar(value=default)
        v.trace_add("write", lambda *a: self.refresh())
        self.vars[key] = v
        return v

    def mini(self, parent, r, c, label, key, default):
        f = ttk.Frame(parent, style="Panel.TFrame")
        f.grid(row=r, column=c, sticky="ew", padx=4)
        ttk.Label(f, text=label, style="Muted.TLabel").pack(anchor="w")
        e = ttk.Entry(f, textvariable=self.var(key, default))
        e.pack(fill="x")
        setattr(self, "e_" + key, e)
        return e

    def mini_combo(self, parent, r, c, label, key, values, default, span=1):
        """只允许从下拉列表里选，不能手打（这些参数都是固定枚举值）。"""
        f = ttk.Frame(parent, style="Panel.TFrame")
        f.grid(row=r, column=c, sticky="ew", padx=4, columnspan=span)
        ttk.Label(f, text=label, style="Muted.TLabel").pack(anchor="w")
        cb = ttk.Combobox(f, textvariable=self.var(key, default), values=values,
                          state="readonly")
        cb.pack(fill="x")
        setattr(self, "e_" + key, cb)
        return cb

    def add_picker(self, parent, row, label, key, height=5):
        ttk.Label(parent, text=label, style="Panel.TLabel").grid(
            row=row, column=0, sticky="nw", padx=(0, 10), pady=4)
        fp = FilePicker(parent, self.var(key, ""), height=height)
        fp.grid(row=row, column=1, sticky="ew", pady=4)
        self.pickers[key] = fp
        return fp

    def build_ui(self):
        r = self.root
        main = ttk.Frame(r, padding=px(14))
        main.pack(fill="both", expand=True)
        main.columnconfigure(0, weight=1)
        main.rowconfigure(1, weight=1)

        head = ttk.Frame(main)
        head.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        ttk.Label(head, text="Tela 命令生成器", style="Head.TLabel").pack(side="left")
        mframe = ttk.Frame(head)
        mframe.pack(side="left", padx=18)
        self.mode_btns = {}
        self.mode = tk.StringVar(value="ref2va")
        for key, label in MODES:
            b = ttk.Button(mframe, text=label, style="Mode.TButton",
                           command=lambda k=key: self.set_mode(k))
            b.pack(side="left", padx=3)
            self.mode_btns[key] = b
        right = ttk.Frame(head)
        right.pack(side="right")
        ttk.Label(right, text="方案").pack(side="left", padx=(0, 5))
        self.preset_var = tk.StringVar()
        self.preset_cb = ttk.Combobox(right, textvariable=self.preset_var, width=18,
                                      state="readonly")
        self.preset_cb.pack(side="left", padx=3)
        ttk.Button(right, text="载入", command=self.load_preset).pack(side="left", padx=3)
        ttk.Button(right, text="另存", command=self.save_preset).pack(side="left", padx=3)
        ttk.Button(right, text="删除", command=self.del_preset).pack(side="left", padx=3)
        ttk.Button(right, text="路径设置", command=self.path_dialog).pack(side="left", padx=(12, 0))

        body = ttk.Frame(main)
        body.grid(row=1, column=0, sticky="nsew")
        self.body = body
        body.columnconfigure(0, weight=3)
        body.columnconfigure(1, weight=2)

        left = ttk.Labelframe(body, text="模型与 LoRA", padding=px(12))
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        left.columnconfigure(1, weight=1)
        self.add_picker(left, 0, "主模型\ncheckpoint", "checkpoint", height=5)
        self.add_picker(left, 1, "LoRA", "lora", height=7)
        sub = ttk.Frame(left, style="Panel.TFrame")
        sub.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        for i in range(4):
            sub.columnconfigure(i, weight=1)
        self.mini(sub, 0, 0, "强度", "lora_strength", "1.0")
        self.mini_combo(sub, 0, 1, "融合方式", "lora_fuse", FUSE, "fold")
        self.mini_combo(sub, 0, 2, "量化 DiT（主模型）", "quant_dit", DIT_QUANT, "int8")
        self.mini_combo(sub, 0, 3, "量化 VAE 视频解码", "quant_vaedec", VAE_DEC_QUANT, "fp16")
        ttk.Checkbutton(
            sub,
            text="不用 LoRA（会显式写入 --lora none，避免套用 presets\\default.txt 的默认 LoRA）",
            variable=self.bvar("no_lora", False)
        ).grid(row=1, column=0, columnspan=4, sticky="w", padx=4, pady=(8, 0))

        rightp = ttk.Labelframe(body, text="采样与开关", padding=px(12))
        rightp.grid(row=0, column=1, sticky="nsew")
        rightp.columnconfigure(0, weight=1)
        s1 = ttk.Frame(rightp, style="Panel.TFrame")
        s1.grid(row=0, column=0, sticky="ew")
        for i in range(4):
            s1.columnconfigure(i, weight=1)
        self.mini_combo(s1, 0, 0, "采样器", "sampler", SAMPLERS, "euler")
        self.mini(s1, 0, 1, "步数", "steps", "8")
        self.mini(s1, 0, 2, "CFG", "cfg", "1.0")
        self.mini(s1, 0, 3, "种子（-1 随机）", "seed", "-1")
        s2 = ttk.Frame(rightp, style="Panel.TFrame")
        s2.grid(row=1, column=0, sticky="ew", pady=(10, 0))
        for i in range(3):
            s2.columnconfigure(i, weight=1)
        ttk.Checkbutton(s2, text="写 shift", variable=self.bvar("use_shift", True)
                        ).grid(row=0, column=0, sticky="w", pady=(16, 0), padx=4)
        self.mini(s2, 0, 1, "shift 视频", "shift_v", "12")
        self.mini(s2, 0, 2, "shift 音频", "shift_a", "3")
        s3 = ttk.Frame(rightp, style="Panel.TFrame")
        s3.grid(row=2, column=0, sticky="ew", pady=(10, 0))
        for i in range(3):
            s3.columnconfigure(i, weight=1)
        self.mini_combo(s3, 0, 0, "Spark 加速", "spark", ONOFF, "off")
        self.mini_combo(s3, 0, 1, "预览", "preview", PREVIEW, "off")
        self.mini_combo(s3, 0, 2, "音频", "audio", AUDIO, "forced")
        ttk.Label(s3, text="音频：forced = 原样复制参考视频音轨；generate = 模型合成音频；"
                          "none = 静音。给 2 个以上视频参考时 tela 会自动切到 generate。",
                  style="Muted.TLabel", wraplength=px(430), justify="left"
                  ).grid(row=1, column=0, columnspan=3, sticky="w", padx=4, pady=(4, 0))
        s4 = ttk.Frame(rightp, style="Panel.TFrame")
        s4.grid(row=3, column=0, sticky="ew", pady=(10, 0))
        for i in range(4):
            s4.columnconfigure(i, weight=1)
        self.mini(s4, 0, 0, "宽", "width", "480")
        self.mini(s4, 0, 1, "高", "height", "864")
        self.mini(s4, 0, 2, "秒数（自动算帧）", "seconds", "3.0")
        self.mini(s4, 0, 3, "帧数（自动向上吸附）", "frames", "73")
        self._syncing = False
        self.vars["seconds"].trace_add("write", lambda *a: self.on_seconds_change())
        self.vars["frames"].trace_add("write", lambda *a: self.on_frames_change())
        self.secs_label = ttk.Label(s4, text="", style="Muted.TLabel", justify="left")
        self.secs_label.grid(row=1, column=0, columnspan=4, sticky="w", padx=4, pady=(4, 0))
        pb = ttk.Frame(rightp, style="Panel.TFrame")
        pb.grid(row=4, column=0, sticky="ew", pady=(10, 0))
        ttk.Label(pb, text="尺寸预设（点一下填入宽高）", style="Muted.TLabel"
                  ).pack(anchor="w", padx=4)
        grid = ttk.Frame(pb, style="Panel.TFrame")
        grid.pack(fill="x", padx=2, pady=(3, 0))
        for c, ratio in enumerate(SIZE_RATIOS):
            ttk.Label(grid, text=ratio, style="Muted.TLabel", anchor="center"
                      ).grid(row=0, column=c + 1, sticky="ew", padx=2, pady=(0, 2))
        ttk.Label(grid, text="", style="Muted.TLabel").grid(row=0, column=0)
        for r, plabel in enumerate(SIZE_ROWS):
            ttk.Label(grid, text=plabel, style="Muted.TLabel", anchor="e"
                      ).grid(row=r + 1, column=0, sticky="e", padx=(0, 6), pady=2)
            for c in range(len(SIZE_RATIOS)):
                wh = SIZE_TABLE[r][c]
                b = ttk.Button(grid, text=plabel, width=9,
                               command=lambda x=wh: self.set_size(x))
                b.grid(row=r + 1, column=c + 1, padx=2, pady=2, sticky="ew")
                b.bind("<Enter>", lambda e, w=wh, p=plabel, rt=SIZE_RATIOS[c]:
                       self.size_hint.configure(
                           text="%s · %s → %s×%s（%.2f MP）" % (
                               p, rt, w.split("x")[0], w.split("x")[1],
                               int(w.split("x")[0]) * int(w.split("x")[1]) / 1e6)))
                b.bind("<Leave>", lambda e: self.size_hint.configure(
                    text="H3 的宽高必须是 32 的倍数。第四行 1440P 约 3.7 MP，仅供测试。"))
        grid.columnconfigure(0, weight=0)
        for c in range(len(SIZE_RATIOS)):
            grid.columnconfigure(c + 1, weight=1)
        self.size_hint = ttk.Label(pb, text="H3 的宽高必须是 32 的倍数。第四行 1440P 约 3.7 MP，仅供测试。",
                                   style="Muted.TLabel", wraplength=px(430), justify="left")
        self.size_hint.pack(anchor="w", padx=4, pady=(4, 0))

        self.inp = ttk.Labelframe(main, text="输入素材", padding=px(12))
        self.inp.grid(row=2, column=0, sticky="ew", pady=(12, 0))
        self.inp.columnconfigure(0, weight=1)
        self.build_input()

        po = ttk.Labelframe(main, text="提示词与输出", padding=px(12))
        po.grid(row=3, column=0, sticky="ew", pady=(12, 0))
        self.po = po
        po.columnconfigure(1, weight=1)
        ttk.Label(po, text="提示词", style="Panel.TLabel").grid(
            row=0, column=0, sticky="nw", padx=(0, 10), pady=4)
        pr = ttk.Frame(po, style="Panel.TFrame")
        pr.grid(row=0, column=1, sticky="ew")
        pr.columnconfigure(0, weight=1)
        rad = ttk.Frame(pr, style="Panel.TFrame")
        rad.grid(row=0, column=0, sticky="w")
        ttk.Radiobutton(rad, text="用文件", value="file",
                        variable=self.var("prompt_mode", "file"),
                        command=self.apply_prompt_mode).pack(side="left")
        ttk.Radiobutton(rad, text="直接输入文本", value="inline",
                        variable=self.vars["prompt_mode"],
                        command=self.apply_prompt_mode).pack(side="left", padx=(16, 0))
        self.prompt_file_wrap = ttk.Frame(pr, style="Panel.TFrame")
        self.prompt_file_wrap.grid(row=1, column=0, sticky="ew", pady=(6, 0))
        self.prompt_file_wrap.columnconfigure(0, weight=1)
        self.prompt_picker = FilePicker(self.prompt_file_wrap, self.var("prompt", ""), height=4)
        self.prompt_picker.grid(row=0, column=0, sticky="ew")
        self.pickers["prompt"] = self.prompt_picker
        self.prompt_inline_wrap = ttk.Frame(pr, style="Panel.TFrame")
        self.prompt_inline_wrap.grid(row=1, column=0, sticky="ew", pady=(6, 0))
        self.prompt_inline_wrap.columnconfigure(0, weight=1)
        self.prompt_text = tk.Text(
            self.prompt_inline_wrap, height=5, wrap="word", bg=C_ENTRY, fg=C_FG,
            insertbackground=C_FG, relief="flat", font=("Microsoft YaHei UI", 10),
            padx=8, pady=6)
        self.prompt_text.grid(row=0, column=0, sticky="ew")
        savebar = ttk.Frame(self.prompt_inline_wrap, style="Panel.TFrame")
        savebar.grid(row=1, column=0, sticky="ew", pady=(6, 0))
        savebar.columnconfigure(1, weight=1)
        ttk.Label(savebar, text="整段提示词粘在这里，会作为 --prompt \"...\" 写入命令。",
                  style="Muted.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Button(savebar, text="保存为提示词文件…",
                   command=self.save_prompt_as_file
                   ).grid(row=0, column=2, sticky="e", padx=(10, 0))
        self.prompt_text.bind("<KeyRelease>", lambda e: self.refresh())
        self.prompt_text.bind("<<Paste>>", lambda e: self.root.after(50, self.refresh))

        ttk.Label(po, text="输出目录", style="Panel.TLabel").grid(
            row=1, column=0, sticky="w", padx=(0, 10), pady=(10, 0))
        ttk.Entry(po, textvariable=self.var("out_dir", self.paths["output_dir"])
                  ).grid(row=1, column=1, sticky="ew", pady=(10, 0))
        ttk.Button(po, text="浏览", command=self.pick_outdir).grid(
            row=1, column=2, padx=6, pady=(10, 0))
        ttk.Label(po, text="输出文件名", style="Panel.TLabel").grid(
            row=2, column=0, sticky="w", padx=(0, 10), pady=(8, 0))
        ttk.Entry(po, textvariable=self.var("out_name", "out.mp4")
                  ).grid(row=2, column=1, sticky="ew", pady=(8, 0))
        ttk.Label(po, text="留空则交给 tela 自动命名", style="Muted.TLabel"
                  ).grid(row=2, column=2, sticky="w", padx=6, pady=(8, 0))

        upo = ttk.Labelframe(main, text="输出（视频放大）", padding=px(12))
        upo.grid(row=3, column=0, sticky="ew", pady=(12, 0))
        upo.columnconfigure(1, weight=1)
        self.upo = upo
        ttk.Label(upo, text="输出目录", style="Panel.TLabel").grid(
            row=0, column=0, sticky="w", padx=(0, 10), pady=4)
        ttk.Entry(upo, textvariable=self.vars["out_dir"]).grid(
            row=0, column=1, sticky="ew", pady=4)
        ttk.Button(upo, text="浏览", command=self.pick_outdir).grid(
            row=0, column=2, padx=6, pady=4)
        ttk.Label(upo, text="输出文件名", style="Panel.TLabel").grid(
            row=1, column=0, sticky="w", padx=(0, 10), pady=4)
        ttk.Entry(upo, textvariable=self.vars["out_name"]).grid(
            row=1, column=1, sticky="ew", pady=4)
        ttk.Label(upo, text="留空则交给 tela 自动命名", style="Muted.TLabel"
                  ).grid(row=1, column=2, sticky="w", padx=6, pady=4)

        cmd = ttk.Labelframe(main, text="生成的命令（复制后到 D:\\tela 目录下粘贴执行）",
                             padding=px(12))
        cmd.grid(row=4, column=0, sticky="ew", pady=(12, 0))
        cmd.columnconfigure(0, weight=1)
        self.cmd_text = tk.Text(cmd, height=5, wrap="word", bg=C_ENTRY, fg=C_FG,
                                insertbackground=C_FG, relief="flat",
                                font=("Consolas", 10), padx=10, pady=8)
        self.cmd_text.grid(row=0, column=0, sticky="ew")
        sb = ttk.Scrollbar(cmd, command=self.cmd_text.yview)
        sb.grid(row=0, column=1, sticky="ns")
        self.cmd_text.configure(yscrollcommand=sb.set)
        bar = ttk.Frame(cmd, style="Panel.TFrame")
        bar.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(10, 0))
        self.warn_label = ttk.Label(bar, text="", style="Panel.TLabel", wraplength=px(900))
        self.warn_label.pack(side="left")
        ttk.Button(bar, text="复制命令", style="Accent.TButton",
                   command=self.copy_cmd).pack(side="right")
        ttk.Button(bar, text="刷新列表", command=self.rescan).pack(side="right", padx=8)

        self.upo.grid_remove()
        self.root.bind("<Button-1>", self._global_click, add="+")
        self.status = ttk.Label(main, text="", style="Muted.TLabel")
        self.status.grid(row=5, column=0, sticky="w", pady=(8, 0))
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.apply_prompt_mode()

    def build_input(self):
        p = self.inp
        self.f_ref = ttk.Frame(p, style="Panel.TFrame")
        self.f_ref.grid(row=0, column=0, sticky="ew")
        self.f_ref.columnconfigure(0, weight=1)
        ttk.Label(self.f_ref,
                  text="第 1 个视频 = <Video 1>，第 2 个视频 = <Video 2>；"
                       "第 1 张图 = <Picture 1>，第 2 张图 = <Picture 2>。"
                       "图片和视频各自独立编号，先放哪个都行。",
                  style="Muted.TLabel", wraplength=px(1150), justify="left"
                  ).grid(row=0, column=0, sticky="w", pady=(0, 8))
        self.ref_list = ttk.Frame(self.f_ref, style="Panel.TFrame")
        self.ref_list.grid(row=1, column=0, sticky="ew")
        ttk.Button(self.f_ref, text="+ 添加参考素材（视频或图片）",
                   command=self.add_ref).grid(row=2, column=0, sticky="w", pady=(10, 0))
        ttk.Label(self.f_ref,
                  text="尺寸留空时的默认行为：图片 = :match（缩到输出尺寸的像素面积）；视频 = 0.23mp。"
                       "写具体 mp 值会进一步缩小以省显存，只缩小不放大。"
                       "右侧尺寸框可以直接打字输入任意正小数（如 0.35mp、1.2mp），不限于下拉里的档位。",
                  style="Muted.TLabel", wraplength=px(1150), justify="left"
                  ).grid(row=3, column=0, sticky="w", pady=(6, 0))

        self.f_ff = ttk.Frame(p, style="Panel.TFrame")
        self.f_ff.grid(row=0, column=0, sticky="ew")
        self.f_ff.columnconfigure(1, weight=1)
        ttk.Label(self.f_ff, text="首帧图片", style="Panel.TLabel").grid(
            row=0, column=0, padx=(0, 10), pady=4)
        ttk.Entry(self.f_ff, textvariable=self.var("first_frame", "")).grid(
            row=0, column=1, sticky="ew", pady=4)
        ttk.Button(self.f_ff, text="浏览", command=self.pick_first_frame).grid(
            row=0, column=2, padx=6, pady=4)
        ttk.Label(self.f_ff, text="尾帧图片（可留空）", style="Panel.TLabel").grid(
            row=1, column=0, padx=(0, 10), pady=4)
        ttk.Entry(self.f_ff, textvariable=self.var("last_frame", "")).grid(
            row=1, column=1, sticky="ew", pady=4)
        ttk.Button(self.f_ff, text="浏览", command=self.pick_last_frame).grid(
            row=1, column=2, padx=6, pady=4)
        ttk.Label(self.f_ff,
                  text="只填首帧 = 普通图生视频。首尾都填 = 首尾帧生视频（tela 固定第 0 帧和最后一帧）。"
                       "首尾填同一张图 = 循环视频。图片会按输出宽高比居中裁剪，--frames 必须 ≥ 5。",
                  style="Muted.TLabel", wraplength=px(1150), justify="left"
                  ).grid(row=2, column=0, columnspan=3, sticky="w", pady=(6, 0))

        self.f_up = ttk.Frame(p, style="Panel.TFrame")
        self.f_up.grid(row=0, column=0, sticky="ew")
        self.f_up.columnconfigure(1, weight=1)
        ttk.Label(self.f_up, text="输入视频", style="Panel.TLabel").grid(
            row=0, column=0, padx=(0, 10), pady=4)
        ttk.Entry(self.f_up, textvariable=self.var("up_in", "")).grid(
            row=0, column=1, sticky="ew", pady=4)
        ttk.Button(self.f_up, text="浏览", command=self.pick_up_in).grid(
            row=0, column=2, padx=6, pady=4)
        ttk.Label(self.f_up, text="放大模型", style="Panel.TLabel").grid(
            row=1, column=0, sticky="nw", padx=(0, 10), pady=4)
        self.up_model_picker = FilePicker(self.f_up, self.var("up_model", ""), height=4)
        self.up_model_picker.grid(row=1, column=1, sticky="ew", pady=4)
        self.pickers["up_model"] = self.up_model_picker
        ttk.Label(self.f_up, text="配套 VAE", style="Panel.TLabel").grid(
            row=2, column=0, sticky="nw", padx=(0, 10), pady=4)
        self.up_vae_picker = FilePicker(self.f_up, self.var("up_vae", ""), height=4)
        self.up_vae_picker.grid(row=2, column=1, sticky="ew", pady=4)
        self.pickers["up_vae"] = self.up_vae_picker
        opt = ttk.Frame(self.f_up, style="Panel.TFrame")
        opt.grid(row=3, column=0, columnspan=3, sticky="ew", pady=(8, 0))
        for i in range(2):
            opt.columnconfigure(i, weight=1)
        self.mini_combo(opt, 0, 0, "倍数", "up_scale", ["2", "4", "1.5"], "2")
        self.mini(opt, 0, 1, "附加参数（可留空，例 :detail=0.5:interval=2）", "up_extra", "")
        ttk.Label(self.f_up,
                  text="独立放大模式：不需要主模型、LoRA、提示词、宽高、帧数、音频。"
                       "帧率和音频从输入视频原样保留，输出尺寸 = 输入尺寸 × 倍数。"
                       "附加参数可用：SeedVR2 的 :color-fix=lab|wavelet|adain|off、:batch=、:overlap=、"
                       ":tile=、:noise=、:seed=；RelayVSR 的 :detail=0..1、:interval=。",
                  style="Muted.TLabel", wraplength=px(1150), justify="left"
                  ).grid(row=4, column=0, columnspan=3, sticky="w", pady=(8, 0))

        self.f_img = ttk.Frame(p, style="Panel.TFrame")
        self.f_img.grid(row=0, column=0, sticky="ew")
        ttk.Label(self.f_img,
                  text="文生图不需要输入素材。宽高填 WxH，H3 需 32 的倍数，Ideogram 需 16 的倍数。",
                  style="Muted.TLabel").pack(anchor="w")

    def add_ref(self, path="", size="(不写)"):
        row = ttk.Frame(self.ref_list, style="Panel.TFrame")
        row.pack(fill="x", pady=3)
        pv = tk.StringVar(value=path)
        sv = tk.StringVar(value=size)
        pv.trace_add("write", lambda *a: self.refresh())
        sv.trace_add("write", lambda *a: self.refresh())
        ttk.Label(row, text="%d" % (len(self.refs) + 1), style="Muted.TLabel", width=3
                  ).pack(side="left")
        ttk.Entry(row, textvariable=pv).pack(side="left", fill="x", expand=True, padx=(0, 6))
        ttk.Button(row, text="浏览", width=7,
                   command=lambda v=pv: self.pick_ref(v)).pack(side="left", padx=3)
        ttk.Combobox(row, textvariable=sv, values=REF_SIZES, width=12).pack(side="left", padx=3)
        ttk.Button(row, text="删除", width=6,
                   command=lambda: self.del_ref(row)).pack(side="left", padx=(3, 0))
        self.refs.append({"frame": row, "path": pv, "size": sv})
        self.refresh()

    def del_ref(self, row):
        self.refs = [x for x in self.refs if x["frame"] is not row]
        row.destroy()
        self.refresh()

    def pick_ref(self, v):
        p = filedialog.askopenfilename(
            title="选择参考素材",
            filetypes=[("视频/图片", "*.mp4 *.mov *.mkv *.png *.jpg *.jpeg *.webp"),
                       ("所有文件", "*.*")])
        if p:
            v.set(os.path.normpath(p))

    def pick_first_frame(self):
        p = filedialog.askopenfilename(
            title="选择首帧图片",
            filetypes=[("图片", "*.png *.jpg *.jpeg *.webp"), ("所有文件", "*.*")])
        if p:
            self.vars["first_frame"].set(os.path.normpath(p))

    def pick_last_frame(self):
        p = filedialog.askopenfilename(
            title="选择尾帧图片",
            filetypes=[("图片", "*.png *.jpg *.jpeg *.webp"), ("所有文件", "*.*")])
        if p:
            self.vars["last_frame"].set(os.path.normpath(p))

    def pick_up_in(self):
        p = filedialog.askopenfilename(
            title="选择要放大的视频",
            filetypes=[("视频", "*.mp4 *.mov *.mkv"), ("所有文件", "*.*")])
        if p:
            self.vars["up_in"].set(os.path.normpath(p))

    def pick_outdir(self):
        p = filedialog.askdirectory(title="选择输出目录")
        if p:
            self.vars["out_dir"].set(os.path.normpath(p))

    def set_size(self, s):
        w, h = s.split("x")
        self.vars["width"].set(w)
        self.vars["height"].set(h)

    def on_seconds_change(self):
        if getattr(self, "_syncing", False):
            return
        raw = self.g("seconds")
        if not raw:
            return
        try:
            sec = float(raw)
        except ValueError:
            return
        want = sec * FPS_FIXED
        snapped = snap_frames(want)
        if snapped is None:
            return
        self._syncing = True
        try:
            self.vars["frames"].set(str(snapped))
        finally:
            self._syncing = False
        self.refresh()

    def on_frames_change(self):
        if getattr(self, "_syncing", False):
            return
        raw = self.g("frames")
        if not raw:
            return
        try:
            int(raw)
        except ValueError:
            return
        snapped = snap_frames(raw)
        if snapped is None or str(snapped) == raw:
            return
        self._syncing = True
        try:
            self.vars["frames"].set(str(snapped))
        finally:
            self._syncing = False
        self.refresh()

    @staticmethod
    def write_prompt_file(pdir, raw_name, text, parent=None):
        """把 text 写成 pdir 下的 .txt。返回 (是否成功, 最终文件名)。"""
        name = (raw_name or "").strip()
        if not name:
            return False, "没填名字"
        for ch in '\\/:*?"<>|':
            name = name.replace(ch, "_")
        if not name.lower().endswith(".txt"):
            name += ".txt"
        full = os.path.join(pdir, name)
        if os.path.exists(full):
            if not messagebox.askyesno(
                    "文件已存在", "「%s」已存在，覆盖它吗？" % name, parent=parent):
                return False, "已取消"
        try:
            with open(full, "w", encoding="utf-8", newline="\n") as fp:
                fp.write(text)
        except Exception as ex:
            messagebox.showerror("保存失败", str(ex), parent=parent)
            return False, str(ex)
        return True, name

    def save_prompt_as_file(self):
        """把「直接输入」框里的提示词存成 prompts 目录下的新 .txt，然后自动选用它。"""
        text = self.prompt_inline_text()
        if not text:
            messagebox.showwarning("没有内容", "先在上面的框里粘贴提示词，再点保存。")
            return
        pdir = os.path.join(self.paths["tela_dir"], "prompts")
        if not os.path.isdir(pdir):
            messagebox.showerror(
                "找不到提示词目录",
                "目录不存在：\n%s\n\n点右上角「路径设置」检查 tela 目录是否正确。" % pdir)
            return

        dlg = tk.Toplevel(self.root)
        dlg.title("保存为提示词文件")
        dlg.configure(bg=C_BG)
        dlg.transient(self.root)
        dlg.grab_set()
        f = ttk.Frame(dlg, padding=px(16))
        f.pack(fill="both", expand=True)
        f.columnconfigure(1, weight=1)
        ttk.Label(f, text="文件名").grid(row=0, column=0, sticky="w", padx=(0, 10), pady=4)
        nv = tk.StringVar()
        e = ttk.Entry(f, textvariable=nv, width=42)
        e.grid(row=0, column=1, sticky="ew", pady=4)
        ttk.Label(f, text="不用写 .txt，会自动补上。保存后自动选用这个文件。",
                  style="Muted.TLabel").grid(row=1, column=0, columnspan=2,
                                             sticky="w", pady=(2, 0))
        ttk.Label(f, text="目标目录：%s" % pdir, style="Muted.TLabel",
                  wraplength=px(520)).grid(row=2, column=0, columnspan=2,
                                           sticky="w", pady=(6, 0))

        def ok():
            name = nv.get().strip()
            if not name:
                messagebox.showwarning("没填名字", "给这个提示词起个名字。", parent=dlg)
                return
            okk, info = self.write_prompt_file(pdir, name, text, parent=dlg)
            if not okk:
                return
            dlg.destroy()
            self.rescan()
            self.vars["prompt"].set(info)
            self.vars["prompt_mode"].set("file")
            self.apply_prompt_mode()
            self.refresh()
            self.status.configure(text="已保存并选用：%s" % info, foreground=C_OK)

        b = ttk.Frame(f)
        b.grid(row=3, column=0, columnspan=2, sticky="e", pady=(14, 0))
        ttk.Button(b, text="取消", command=dlg.destroy).pack(side="right", padx=5)
        ttk.Button(b, text="保存", style="Accent.TButton", command=ok).pack(side="right")
        e.focus_set()
        dlg.bind("<Return>", lambda _e: ok())
        dlg.bind("<Escape>", lambda _e: dlg.destroy())

    def _global_click(self, e):
        try:
            xr, yr = e.x_root, e.y_root
        except Exception:
            return
        for fp in self.pickers.values():
            fp.close_if_outside(xr, yr)

    def set_mode(self, k):
        if k == self.mode.get():
            return
        self._pending_fit = True
        # 切换前把当前模式的状态存起来，切过去后恢复那个模式自己的上次状态
        self.stash_mode()
        self.mode.set(k)
        self.apply_mode()
        saved = self.mode_states.get(k)
        if saved:
            self.apply_state(saved)
            self.apply_mode()
            self.apply_prompt_mode()
            self.refresh()
        elif k == "ref2va" and not self.refs:
            self.add_ref()
        if getattr(self, "_pending_fit", False):
            self._pending_fit = False
            self.root.after(80, self._fit_window)

    def apply_mode(self):
        m = self.mode.get()
        for k, b in self.mode_btns.items():
            b.configure(style="ModeOn.TButton" if k == m else "Mode.TButton")
        for f in (self.f_ref, self.f_ff, self.f_up, self.f_img):
            f.grid_remove()
        {"ref2va": self.f_ref, "fl2va": self.f_ff,
         "upscale": self.f_up, "image": self.f_img}[m].grid()
        # 独立放大不需要主模型/LoRA/采样参数，也不需要提示词
        if m == "upscale":
            self.body.grid_remove()
            self.po.grid_remove()
            self.upo.grid()
        else:
            self.body.grid()
            self.po.grid()
            self.upo.grid_remove()
        if m == "image" and self.vars["out_name"].get().lower().endswith(".mp4"):
            self.vars["out_name"].set("out.png")
        elif m != "image" and self.vars["out_name"].get().lower().endswith(".png"):
            self.vars["out_name"].set("out.mp4")
        # 首帧/首尾帧模式没有音轨可复制，forced 会报错，自动切到 generate
        if m == "fl2va" and self.g("audio") == "forced":
            self.vars["audio"].set("generate")
        self.refresh()

    def apply_prompt_mode(self):
        inline = self.g("prompt_mode") == "inline"
        if inline:
            self.prompt_file_wrap.grid_remove()
            self.prompt_inline_wrap.grid()
        else:
            self.prompt_inline_wrap.grid_remove()
            self.prompt_file_wrap.grid()
        self.refresh()

    def scan_dir(self, d, exts=(".safetensors",), recursive=False):
        out = []
        if not os.path.isdir(d):
            return out
        try:
            if recursive:
                for base, _, files in os.walk(d):
                    for f in files:
                        if f.lower().endswith(exts):
                            full = os.path.join(base, f)
                            try:
                                mt = os.path.getmtime(full)
                            except OSError:
                                mt = 0
                            out.append((os.path.relpath(full, d), mt))
            else:
                for f in os.listdir(d):
                    if f.lower().endswith(exts):
                        full = os.path.join(d, f)
                        try:
                            mt = os.path.getmtime(full)
                        except OSError:
                            mt = 0
                        out.append((f, mt))
        except Exception:
            return out
        out.sort(key=lambda x: (-x[1], x[0].lower()))
        return out

    def rescan(self):
        root = self.paths["models_root"]
        td = self.paths["tela_dir"]
        ck = self.scan_dir(os.path.join(root, "diffusion_models"))
        lr = self.scan_dir(os.path.join(root, "loras"), recursive=True)
        vae = self.scan_dir(os.path.join(root, "vae"))
        pr = self.scan_dir(os.path.join(td, "prompts"), exts=(".txt",))
        up_ck = [x for x in ck if "seedvr2" in x[0].lower() or "relayvsr" in x[0].lower()]
        up_vae = [x for x in vae if "seedvr2" in x[0].lower() or "relayvsr" in x[0].lower()]
        if not self.g("checkpoint") and ck:
            pref = [x for x in ck if "ref2va" in x[0].lower()]
            self.vars["checkpoint"].set((pref or ck)[0][0])
        if not self.g("lora") and lr:
            pref = [x for x in lr if "ref2v_turbo_8step" in x[0].lower()]
            self.vars["lora"].set((pref or lr)[0][0])
        if not self.g("prompt") and pr:
            pref = [x for x in pr if "ref2v_swap" in x[0].lower()]
            self.vars["prompt"].set((pref or pr)[0][0])
        self.pickers["checkpoint"].set_items(ck)
        self.pickers["lora"].set_items(lr)
        self.pickers["prompt"].set_items(pr)
        self.pickers["up_model"].set_items(up_ck or ck)
        self.pickers["up_vae"].set_items(up_vae or vae)
        if not self.g("up_model") and (up_ck or ck):
            self.vars["up_model"].set((up_ck or ck)[0][0])
        if not self.g("up_vae") and (up_vae or vae):
            self.vars["up_vae"].set((up_vae or vae)[0][0])
        missing = []
        if not os.path.isdir(root):
            missing.append("模型根目录")
        if not os.path.isdir(td):
            missing.append("tela 目录")
        self.status.configure(
            text="已扫描：模型 %d 个 · LoRA %d 个 · VAE %d 个 · 提示词 %d 个 · 屏幕缩放 %.0f%%%s" % (
                len(ck), len(lr), len(vae), len(pr), DPI_SCALE * 100,
                ("　｜　找不到：" + "、".join(missing) + "（点「路径设置」修正）") if missing else ""),
            foreground=C_ERR if missing else C_MUTED)
        self.refresh()

    def g(self, k):
        v = self.vars.get(k)
        return v.get().strip() if v is not None else ""

    def b(self, k):
        v = self.vars.get(k)
        return bool(v.get()) if v is not None else False

    def prompt_inline_text(self):
        try:
            return self.prompt_text.get("1.0", "end-1c").strip()
        except Exception:
            return ""

    def build(self):
        m = self.mode.get()
        p = [r".\bin\tela.exe", "render"]
        warn, err = [], []
        self._exists = None

        if m == "upscale":
            inp = self.g("up_in")
            if not inp:
                err.append("未选择输入视频")
            else:
                p += ["-i", quote(inp)]
            up = self.g("up_model")
            if not up:
                err.append("未选择放大模型")
            else:
                s = up + ":x" + (self.g("up_scale") or "2")
                if self.g("up_vae"):
                    s += ":vae=" + self.g("up_vae")
                s += self.g("up_extra")
                p += ["--upscaler", s]
            p += self.out_part()
            return " ".join(x for x in p if x), warn, err

        ck = self.g("checkpoint")
        if not ck:
            err.append("未选择主模型")
        else:
            p += ["--checkpoint", ck]
        if self.g("quant_dit"):
            p += ["--quant", "dit=" + self.g("quant_dit")]
        if m != "image" and self.g("quant_vaedec") and self.g("quant_vaedec") != "(不写)":
            p += ["--quant", "vae-video-dec=" + self.g("quant_vaedec")]

        if m == "image":
            p += ["--image-vae", "auto"]
        elif self.b("no_lora"):
            p += ["--lora", "none"]
        else:
            lr = self.g("lora")
            if not lr:
                warn.append("未选 LoRA（tela 会套用 presets\\default.txt 里的默认 LoRA）")
            else:
                s = lr + ":" + (self.g("lora_strength") or "1.0")
                if self.g("lora_fuse") and self.g("lora_fuse") != "(不写)":
                    s += ":" + self.g("lora_fuse")
                p += ["--lora", s]

        if m != "image":
            if self.g("sampler"):
                p += ["--sampler", self.g("sampler")]
            if self.g("steps"):
                p += ["--steps", self.g("steps")]
            if self.g("cfg"):
                p += ["--cfg", self.g("cfg")]
            if self.b("use_shift") and self.g("shift_v"):
                sh = self.g("shift_v")
                if self.g("shift_a"):
                    sh += "/" + self.g("shift_a")
                p += ["--shift", sh]
        if self.g("seed"):
            p += ["--seed", self.g("seed")]

        if m == "ref2va":
            if not self.refs:
                err.append("未添加参考素材")
            has_video_ref = False
            for x in self.refs:
                path = x["path"].get().strip()
                if not path:
                    continue
                size = x["size"].get().strip()
                full = path
                if size and size != "(不写)":
                    full = path + size if size.startswith(":") else path + ":" + size
                p += ["--ref", quote(full)]
                if not os.path.exists(path):
                    warn.append("参考素材不存在：%s" % path)
                if path.lower().endswith((".mp4", ".mov", ".mkv", ".webm", ".avi")):
                    has_video_ref = True
            if self.g("audio") == "forced" and not has_video_ref:
                err.append("--audio forced 需要参考里有视频（它原样复制视频音轨）。"
                           "只有图片时请改成 generate 或 none")
            if self.g("audio") == "forced" and len(
                    [x for x in self.refs if x["path"].get().strip()]) > 1:
                vids = [x for x in self.refs if x["path"].get().strip().lower().endswith(
                    (".mp4", ".mov", ".mkv", ".webm", ".avi"))]
                if len(vids) > 1:
                    warn.append("给了 %d 个视频参考，tela 会自动切到 --audio generate" % len(vids))
        elif m == "fl2va":
            ff = self.g("first_frame")
            lf = self.g("last_frame")
            if not ff:
                err.append("未选择首帧图片")
            else:
                p += ["--first-frame", quote(ff)]
                if not os.path.exists(ff):
                    warn.append("首帧图片不存在：%s" % ff)
            if lf:
                p += ["--last-frame", quote(lf)]
                if not os.path.exists(lf):
                    warn.append("尾帧图片不存在：%s" % lf)
                if ff and os.path.normcase(lf) == os.path.normcase(ff):
                    warn.append("首尾是同一张图，tela 会生成循环视频")
            if self.g("audio") == "forced":
                err.append("--audio forced 需要有可复制的音轨（参考视频）。"
                           "首帧/首尾帧模式没有音轨，请改成 generate 或 none")
            try:
                if int(self.g("frames") or 0) < 5:
                    err.append("首帧/首尾帧模式要求 --frames ≥ 5")
            except ValueError:
                err.append("帧数不是数字")

        w, h = self.g("width"), self.g("height")
        if not (w and h):
            err.append("未填宽高")
        else:
            p += ["--size", "%sx%s" % (w, h)]
            if m != "image":
                try:
                    if int(w) % 32 or int(h) % 32:
                        warn.append("宽高不是 32 的倍数，H3 可能报错")
                except ValueError:
                    pass
        if m != "image":
            fr = self.g("frames")
            if not fr:
                err.append("未填帧数")
            else:
                snapped = snap_frames(fr)
                if snapped is None:
                    err.append("帧数不是数字")
                else:
                    if str(snapped) != fr:
                        warn.append("帧数 %s 不是合法值（17k+5），已向上吸附到 %d" % (fr, snapped))
                    p += ["--frames", str(snapped)]
            if self.g("audio"):
                p += ["--audio", self.g("audio")]
        if self.g("spark"):
            p += ["--spark", self.g("spark")]
        if self.g("preview"):
            p += ["--preview", self.g("preview")]

        if self.g("prompt_mode") == "inline":
            pt = self.prompt_inline_text()
            if not pt:
                err.append("未填提示词文本")
            else:
                p += ["--prompt", quote(pt)]
        else:
            pf = self.g("prompt")
            if not pf:
                err.append("未选提示词文件")
            else:
                rel = "@prompts\\" + pf
                p += ["--prompt", quote(rel) if " " in rel else rel]
                full = os.path.join(self.paths["tela_dir"], "prompts", pf)
                if not os.path.exists(full):
                    warn.append("提示词文件不存在：%s" % full)

        p += self.out_part()
        if self.g("preview") == "off":
            warn.append("预览已关闭，运行时看不到进度画面")
        return " ".join(x for x in p if x), warn, err

    def out_part(self):
        d = self.g("out_dir")
        n = self.g("out_name")
        ext = ".png" if self.mode.get() == "image" else ".mp4"
        if n and not os.path.splitext(n)[1]:
            n += ext
        full = os.path.join(d, n) if n else d
        if n and os.path.exists(full):
            self._exists = full
        return ["-o", quote(full)]

    def refresh(self):
        try:
            cmd, warn, err = self.build()
        except Exception as e:
            cmd, warn, err = "", [], ["生成失败：%s" % e]
        if getattr(self, "_exists", None):
            warn.append("输出文件已存在，tela 会自动加 _00001 后缀：%s" % self._exists)
        self.cmd_text.configure(state="normal")
        self.cmd_text.delete("1.0", "end")
        self.cmd_text.insert("1.0", cmd)
        self.cmd_text.configure(state="disabled")
        msgs = []
        if err:
            msgs.append("必须修正：" + "；".join(err))
        if warn:
            msgs.append("提示：" + "；".join(warn))
        self.warn_label.configure(
            text="　".join(msgs) if msgs else "参数完整，可以复制",
            foreground=C_ERR if err else (C_WARN if warn else C_OK))
        try:
            fr = int(self.g("frames") or 0)
        except ValueError:
            fr = 0
        if fr:
            snapped = snap_frames(fr)
            if snapped is not None and snapped != fr:
                self.secs_label.configure(
                    text="输入 %d 帧不是合法值，合法帧数是 17k+5，已自动向上吸附到 %d 帧（%.2f 秒）"
                         % (fr, snapped, snapped / FPS_FIXED),
                    foreground=C_WARN)
            else:
                self.secs_label.configure(
                    text="%d 帧 = %.2f 秒 @ %dfps（合法帧数 17k+5，间隔 17）"
                         % (fr, fr / FPS_FIXED, FPS_FIXED),
                    foreground=C_MUTED)
        else:
            self.secs_label.configure(text="", foreground=C_MUTED)

    def copy_cmd(self):
        cmd, _, err = self.build()
        if err:
            messagebox.showwarning("参数不完整", "；".join(err))
            return
        self.root.clipboard_clear()
        self.root.clipboard_append(cmd)
        self.root.update()
        self.status.configure(text="已复制到剪贴板", foreground=C_OK)

    def collect(self):
        d = {k: v.get() for k, v in self.vars.items()}
        d["mode"] = self.mode.get()
        d["refs"] = [[x["path"].get(), x["size"].get()] for x in self.refs]
        d["prompt_inline"] = self.prompt_inline_text()
        return d

    def stash_mode(self):
        """把当前模式的界面状态存进 mode_states。"""
        try:
            self.mode_states[self.mode.get()] = self.collect()
        except Exception:
            pass

    def apply_state(self, d):
        self._restoring = True
        try:
            for k, v in self.vars.items():
                if k in d:
                    try:
                        v.set(d[k])
                    except Exception:
                        pass
            for x in list(self.refs):
                x["frame"].destroy()
            self.refs = []
            for path, size in d.get("refs", []):
                self.add_ref(path, size)
            self.prompt_text.delete("1.0", "end")
            if d.get("prompt_inline"):
                self.prompt_text.insert("1.0", d["prompt_inline"])
        finally:
            self._restoring = False

    def refresh_preset_list(self):
        self.preset_cb["values"] = sorted(self.presets.keys())

    def save_preset(self):
        name = self.preset_var.get().strip()
        if not name:
            name = simpledialog.askstring("另存方案", "方案名称：", parent=self.root)
        if not name:
            return
        self.presets[name] = self.collect()
        self.refresh_preset_list()
        self.preset_var.set(name)
        if self.save_config():
            self.status.configure(text="方案已保存：%s" % name, foreground=C_OK)

    def load_preset(self):
        name = self.preset_var.get()
        if name not in self.presets:
            messagebox.showinfo("载入方案", "先在下拉框里选一个方案")
            return
        d = self.presets[name]
        self.apply_state(d)
        self.mode.set(d.get("mode", self.mode.get()))
        self.apply_mode()
        self.apply_prompt_mode()
        self.refresh()
        self.status.configure(text="已载入方案：%s" % name, foreground=C_OK)

    def del_preset(self):
        name = self.preset_var.get()
        if name not in self.presets:
            return
        if not messagebox.askyesno("删除方案", "确定删除「%s」？" % name):
            return
        self.presets.pop(name)
        self.preset_var.set("")
        self.refresh_preset_list()
        self.save_config()

    def path_dialog(self):
        dlg = tk.Toplevel(self.root)
        dlg.title("路径设置")
        dlg.configure(bg=C_BG)
        dlg.transient(self.root)
        f = ttk.Frame(dlg, padding=px(16))
        f.pack(fill="both", expand=True)
        f.columnconfigure(1, weight=1)
        tmp = {}
        rows = [("tela_dir", "tela 目录"), ("models_root", "模型根目录（COMFYUI_MODELS）"),
                ("output_dir", "默认输出目录"), ("fps", "帧率（只用于显示秒数）")]
        for i, (k, label) in enumerate(rows):
            ttk.Label(f, text=label).grid(row=i, column=0, sticky="w", padx=(0, 10), pady=5)
            v = tk.StringVar(value=str(self.paths.get(k, "")))
            tmp[k] = v
            ttk.Entry(f, textvariable=v, width=58).grid(row=i, column=1, sticky="ew", pady=5)
        ttk.Label(f, text="这些路径只用于读取文件列表和拼命令，不会写入或修改其中任何内容。",
                  style="Muted.TLabel").grid(row=len(rows), column=0, columnspan=2,
                                             sticky="w", pady=(10, 0))

        def ok():
            for k, v in tmp.items():
                val = v.get().strip()
                self.paths[k] = int(val) if k == "fps" and val.isdigit() else val
            self.vars["out_dir"].set(self.paths["output_dir"])
            self.save_config()
            self.rescan()
            dlg.destroy()

        b = ttk.Frame(f)
        b.grid(row=len(rows) + 1, column=0, columnspan=2, sticky="e", pady=(14, 0))
        ttk.Button(b, text="取消", command=dlg.destroy).pack(side="right", padx=5)
        ttk.Button(b, text="确定", style="Accent.TButton", command=ok).pack(side="right")

    def on_close(self):
        self.save_config()
        self.root.destroy()

    def run(self):
        self.refresh_preset_list()
        last_mode = self.cfg.get("last_mode", "ref2va")
        if last_mode not in [k for k, _ in MODES]:
            last_mode = "ref2va"
        self.mode.set(last_mode)
        self.apply_mode()
        saved = self.mode_states.get(last_mode)
        if saved:
            try:
                self.apply_state(saved)
                self.apply_mode()
                self.apply_prompt_mode()
                self.refresh()
            except Exception:
                pass
        if last_mode == "ref2va" and not self.refs:
            self.add_ref()
        self._fit_window(force=True)
        self.root.after(150, self._fit_window)
        self.root.bind("<Configure>", self._on_root_configure, add="+")
        self.root.mainloop()

    def _on_root_configure(self, e):
        # 窗口尺寸变化时重新量一次内容，保证切换模式后也不被切
        if getattr(self, "_fit_pending", False):
            return
        self._fit_pending = True
        self.root.after(200, self._fit_later)

    def _fit_later(self):
        self._fit_pending = False
        self._fit_window()


def selftest():
    app = App()
    app.mode.set("ref2va")
    app.apply_mode()
    for k, v in [("checkpoint", "minimax_h3_ref2va_pruned_int8_convrot.safetensors"),
                 ("quant_dit", "int8"), ("quant_vaedec", "fp16"),
                 ("lora", "minimax_h3_ref2v_turbo_8step_v1.1_768p_comfyui_bf16.safetensors"),
                 ("lora_strength", "1.0"), ("lora_fuse", "fold"), ("sampler", "euler"),
                 ("steps", "8"), ("cfg", "1.0"), ("use_shift", True), ("shift_v", "12"),
                 ("shift_a", "3"), ("seed", "-1"), ("spark", "off"), ("preview", "off"),
                 ("audio", "forced"), ("width", "480"), ("height", "864"), ("frames", "73"),
                 ("prompt_mode", "file"), ("prompt", "ref2v_swap.txt"),
                 ("out_name", "ref2v_swap_lora4_3s.mp4")]:
        app.vars[k].set(v)
    for x in list(app.refs):
        x["frame"].destroy()
    app.refs = []
    app.add_ref(r"C:\path\to\guide.mp4", "0.23mp")
    app.add_ref(r"C:\path\to\reference.png", "0.92mp")
    cmd, warn, err = app.build()
    print("REF2VA:\n%s\nwarn=%s\nerr=%s" % (cmd, warn, err))
    app.vars["no_lora"].set(True)
    print("\nNO-LORA:\n%s" % app.build()[0])
    app.vars["no_lora"].set(False)
    app.set_mode("fl2va")
    app.vars["first_frame"].set(r"C:\path\to\A_wide.png")
    print("\nFL2VA (audio 自动切 generate):\n%s" % app.build()[0])
    app.vars["last_frame"].set(r"C:\path\to\B_wide.png")
    print("\nFIRST+LAST:\n%s" % app.build()[0])
    app.vars["audio"].set("forced")
    print("forced err:", app.build()[2])
    app.vars["audio"].set("generate")
    app.vars["last_frame"].set("")
    app.vars["frames"].set("3")
    print("frames=3 -> 吸附到:", app.g("frames"), "err:", app.build()[2])
    app.vars["frames"].set("73")
    app.set_mode("upscale")
    app.vars["up_in"].set(r"C:\path\to\i2v_2mp_8s.mp4")
    print("\nUPSCALE:\n%s" % app.build()[0])
    print("upscale body hidden:", not bool(app.body.winfo_manager()))
    print("upscale po hidden:", not bool(app.po.winfo_manager()))
    print("upscale upo shown:", bool(app.upo.winfo_manager()))
    app.set_mode("image")
    app.vars["out_name"].set("h3_image_test.png")
    print("\nIMAGE:\n%s" % app.build()[0])
    app.set_mode("ref2va")
    print("ref2va body shown:", bool(app.body.winfo_manager()))
    print("ref2va upo hidden:", not bool(app.upo.winfo_manager()))
    app.vars["prompt_mode"].set("inline")
    app.apply_prompt_mode()
    app.prompt_text.insert("1.0", "a cat sits on a chair, cinematic lighting")
    print("\nINLINE PROMPT:\n%s" % app.build()[0])
    print("\nDPI_SCALE=%.2f" % DPI_SCALE)
    app.root.destroy()


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
    else:
        App().run()
