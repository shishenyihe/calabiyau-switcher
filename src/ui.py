"""Shared desktop palette, bundled assets and keyboard-accessible modal dialogs."""
from __future__ import annotations

import sys
import tkinter as tk
from pathlib import Path
from tkinter import ttk

BG = "#F4F6FA"
SURFACE = "#FFFFFF"
TEXT = "#172033"
MUTED = "#667085"
BLUE = "#2563EB"
SELECTED = "#EAF1FF"
BORDER = "#E2E7F0"
STATUS_COLORS = {"info": MUTED, "ok": "#0B6B3A", "warn": "#8A5A00", "error": "#B00020"}


def asset_path(relative: str) -> Path:
    base = Path(sys._MEIPASS) if getattr(sys, "frozen", False) else Path(__file__).resolve().parents[1]
    return base / "assets" / relative


def attach_tooltip(widget, get_text):
    """Expose full long names without allowing them to displace the action bar."""
    pending = [None]
    popup = [None]

    def hide(event=None):
        if pending[0] is not None:
            widget.after_cancel(pending[0])
            pending[0] = None
        if popup[0] is not None:
            popup[0].destroy()
            popup[0] = None

    def show():
        pending[0] = None
        text = get_text()
        if not text or not widget.winfo_exists():
            return
        tip = tk.Toplevel(widget)
        popup[0] = tip
        tip.overrideredirect(True)
        tk.Label(tip, text=text, background=SURFACE, foreground=TEXT, relief="solid",
                 borderwidth=1, padx=12, pady=8, wraplength=500, justify="left").pack()
        tip.update_idletasks()
        x = min(widget.winfo_rootx(), widget.winfo_screenwidth() - tip.winfo_reqwidth())
        y = min(widget.winfo_rooty() + widget.winfo_height(), widget.winfo_screenheight() - tip.winfo_reqheight())
        tip.geometry(f"+{max(0, x)}+{max(0, y)}")

    def enter(event):
        hide()
        pending[0] = widget.after(600, show)

    widget.bind("<Enter>", enter, add="+")
    for event in ("<Leave>", "<ButtonPress>", "<Destroy>"):
        widget.bind(event, hide, add="+")


class DesktopLayout:
    """Presentation shared by the app's action handlers and fixture previews."""

    def _configure_style(self):
        style = ttk.Style(self.root)
        style.theme_use("clam")
        font = ("Microsoft YaHei UI", 10)
        style.configure(".", font=font, background=BG, foreground=TEXT)
        for name, background in (("TFrame", BG), ("Surface.TFrame", SURFACE)):
            style.configure(name, background=background)
        for name, bg, fg in (("TLabel", BG, TEXT), ("Muted.TLabel", BG, MUTED),
                             ("Surface.TLabel", SURFACE, TEXT), ("SurfaceMuted.TLabel", SURFACE, MUTED)):
            style.configure(name, background=bg, foreground=fg)
        style.configure("Title.TLabel", font=("Microsoft YaHei UI", 18, "bold"))
        style.configure("Section.TLabel", background=SURFACE, font=("Microsoft YaHei UI", 11, "bold"))
        style.configure("DialogTitle.TLabel", background=SURFACE, font=("Microsoft YaHei UI", 14, "bold"))
        style.configure("Error.TLabel", background=SURFACE, foreground=STATUS_COLORS["error"])
        style.configure("TButton", padding=(self.u(12), self.u(8)), background=SURFACE,
                        foreground=TEXT, bordercolor=BORDER, lightcolor=SURFACE,
                        darkcolor=SURFACE, focuscolor=BLUE, focusthickness=1, borderwidth=1)
        style.map("TButton", background=[("disabled", BG), ("pressed", SELECTED), ("active", "#F0F4FB")],
                  foreground=[("disabled", "#9AA3B2")], bordercolor=[("focus", BLUE), ("active", "#BDCBE3")])
        style.configure("Primary.TButton", background=BLUE, foreground=SURFACE, bordercolor=BLUE,
                        lightcolor=BLUE, darkcolor=BLUE, focuscolor=SURFACE)
        style.map("Primary.TButton", background=[("disabled", "#D7E2F6"), ("pressed", "#1E40AF"), ("active", "#1D4ED8")],
                  foreground=[("disabled", "#7888A4")], bordercolor=[("focus", "#172033"), ("disabled", "#D7E2F6")])
        style.configure("Danger.TButton", foreground=STATUS_COLORS["error"])
        style.configure("Treeview", background=SURFACE, fieldbackground=SURFACE, foreground=TEXT,
                        font=font, rowheight=self.u(40), borderwidth=0, lightcolor=SURFACE, darkcolor=SURFACE)
        style.map("Treeview", background=[("selected", SELECTED)], foreground=[("selected", TEXT)],
                  bordercolor=[("focus", BLUE)])
        style.configure("Treeview.Heading", background="#F8FAFD", foreground=MUTED,
                        font=("Microsoft YaHei UI", 9), padding=(self.u(12), self.u(10)), relief="flat", borderwidth=0)
        style.map("Treeview.Heading", background=[("active", SELECTED)])
        style.configure("Vertical.TScrollbar", background="#CFD7E5", troughcolor=SURFACE,
                        borderwidth=0, arrowsize=self.u(12))
        style.configure("TEntry", fieldbackground=SURFACE, foreground=TEXT, padding=self.u(7))
        style.map("TEntry", bordercolor=[("focus", BLUE)])

    def _image(self, name, white=False):
        size = min((20, 24, 30), key=lambda value: abs(value - self.u(20)))
        key = f"{name}{'-white' if white else ''}-{size}"
        if key not in self._images:
            self._images[key] = tk.PhotoImage(master=self.root, file=str(asset_path(f"icons/{key}.png")))
        return self._images[key]

    def _button(self, parent, text, icon, command, style="TButton"):
        return ttk.Button(parent, text=text, image=self._image(icon, style == "Primary.TButton"),
                          compound="left", command=command, style=style, width=0)

    def _build(self):
        u = self.u
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(3, weight=1)
        header = ttk.Frame(self.root, padding=(u(24), u(20), u(24), u(12)))
        header.grid(row=0, column=0, sticky="ew")
        size = 64 if self.scale > 1.15 else 48
        self._images["brand"] = tk.PhotoImage(master=self.root, file=str(asset_path(f"app-{size}.png")))
        ttk.Label(header, image=self._images["brand"]).pack(side="left", padx=(0, u(12)))
        titles = ttk.Frame(header)
        titles.pack(side="left", fill="x", expand=True)
        ttk.Label(titles, text="卡拉比丘", style="Title.TLabel").pack(anchor="w")
        ttk.Label(titles, text="账户切换器  /  本机登录档案", style="Muted.TLabel").pack(anchor="w")
        self.btn_help = self._button(header, "使用说明", "help", self.on_help)
        self.btn_help.pack(side="right")
        self.btn_release = ttk.Button(header, text="查看新版 ↗", command=self.on_release, width=0)
        self.btn_release.pack(side="right", padx=u(8))
        self.btn_clear = ttk.Button(header, text="清理回滚备份", command=self.on_clear_rollback, width=0)
        self.btn_clear.pack(side="right")

        status = tk.Frame(self.root, background=SURFACE, highlightbackground=BORDER,
                          highlightthickness=1, padx=u(16), pady=u(12))
        status.grid(row=1, column=0, sticky="ew", padx=u(24))
        self.current_var = tk.StringVar()
        self.match_label = tk.Label(status, textvariable=self.current_var, background=SURFACE,
                                   foreground=TEXT, font=("Microsoft YaHei UI", 11, "bold"), anchor="w", justify="left")
        self.match_label.pack(fill="x")
        attach_tooltip(self.match_label, lambda: getattr(self, "_current_full_name", ""))
        self.match_hint_var = tk.StringVar()
        self.match_hint_label = ttk.Label(status, textvariable=self.match_hint_var, style="SurfaceMuted.TLabel",
                                         wraplength=u(790), justify="left")
        self.match_hint_label.pack(anchor="w", pady=(u(4), 0))
        path_row = ttk.Frame(self.root)
        path_row.grid(row=2, column=0, sticky="ew", padx=u(24), pady=(u(10), u(12)))
        self.path_var = tk.StringVar()
        self.path_label = ttk.Label(path_row, textvariable=self.path_var, style="Muted.TLabel",
                                    wraplength=u(620), justify="left")
        self.path_label.pack(side="left", fill="x", expand=True)
        self.btn_change_dir = self._button(path_row, "更改目录", "folder", self.on_change_dir)
        self.btn_change_dir.pack(side="right", padx=(u(12), 0))

        surface = tk.Frame(self.root, background=SURFACE, highlightbackground=BORDER, highlightthickness=1)
        surface.grid(row=3, column=0, sticky="nsew", padx=u(24))
        surface.columnconfigure(0, weight=1)
        surface.rowconfigure(1, weight=1)
        toolbar = ttk.Frame(surface, style="Surface.TFrame", padding=(u(16), u(12)))
        toolbar.grid(row=0, column=0, sticky="ew")
        ttk.Label(toolbar, text="登录档案", style="Section.TLabel").pack(side="left")
        self.count_var = tk.StringVar()
        ttk.Label(toolbar, textvariable=self.count_var, style="SurfaceMuted.TLabel").pack(side="left", padx=u(10))
        self.btn_refresh = self._button(toolbar, "刷新", "refresh", self._refresh_now)
        self.btn_refresh.pack(side="right")
        self.btn_replace = self._button(toolbar, "替换选中登录态", "save", self.on_replace_selected)
        self.btn_replace.pack(side="right", padx=(0, u(8)))
        self.btn_save = self._button(toolbar, "保存当前登录态", "save", self.on_save)
        self.btn_save.pack(side="right", padx=(u(8), u(8)))
        table = ttk.Frame(surface, style="Surface.TFrame")
        table.grid(row=1, column=0, sticky="nsew")
        columns = (("name", "档案名称", 350), ("saved_at", "保存时间", 190), ("state", "文件匹配", 150))
        self.tree = ttk.Treeview(table, columns=[column[0] for column in columns],
                                 show="headings", selectmode="browse", height=7)
        for key, title, width in columns:
            self.tree.heading(key, text=title, anchor="w", command=lambda column=key: self._on_sort(column))
            self.tree.column(key, width=u(width), minwidth=u(110), stretch=(key == "name"), anchor="w")
        self.tree.tag_configure("current", background="#F3F7FF")
        self.tree.tag_configure("empty", foreground=MUTED)
        self.tree.tag_configure("unavailable", foreground=STATUS_COLORS["warn"])
        scroll = ttk.Scrollbar(table, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        self.selected_var = tk.StringVar()
        self.selection_label = ttk.Label(surface, textvariable=self.selected_var,
                                         style="SurfaceMuted.TLabel", padding=(u(16), u(8)),
                                         wraplength=u(780), justify="left")
        self.selection_label.grid(row=2, column=0, sticky="ew")
        attach_tooltip(self.selection_label, lambda: getattr(self, "_selected_full_name", ""))

        actions = ttk.Frame(self.root)
        actions.grid(row=4, column=0, sticky="ew", padx=u(24), pady=(u(14), u(4)))
        self.btn_switch_launch = self._button(actions, "切换并启动", "play", lambda: self.on_switch(launch=True), "Primary.TButton")
        self.btn_switch = self._button(actions, "仅切换", "switch", lambda: self.on_switch(launch=False))
        self.btn_switch_launch.pack(side="left")
        self.btn_switch.pack(side="left", padx=u(8))
        self.btn_stop = self._button(actions, "结束游戏", "stop", self.on_stop)
        self.btn_stop.pack(side="right")
        self.btn_delete = self._button(actions, "删除", "delete", self.on_delete, "Danger.TButton")
        self.btn_delete.pack(side="right", padx=u(8))
        self.btn_rename = self._button(actions, "重命名", "rename", self.on_rename)
        self.btn_rename.pack(side="right")
        footer = ttk.Frame(self.root)
        footer.grid(row=5, column=0, sticky="ew", padx=u(24), pady=(u(6), u(14)))
        self.status_var = tk.StringVar(value="就绪")
        self.status_label = tk.Label(footer, textvariable=self.status_var, anchor="w", justify="left", background=BG, foreground=MUTED)
        self.status_label.pack(side="left", fill="x", expand=True)
        ttk.Label(footer, text="双击切换并启动  ·  F5 刷新", style="Muted.TLabel",
                  font=("Microsoft YaHei UI", 9)).pack(side="right", padx=(u(8), 0))

        self.tree.bind("<Double-1>", self._on_activate)
        self.tree.bind("<Button-3>", self._on_context_menu)
        self.tree.bind("<Return>", self._on_return)
        self.tree.bind("<<TreeviewSelect>>", lambda event: self._sync_buttons())
        self.root.bind("<Configure>", self._on_root_configure)


class ThemedDialogs:
    def __init__(self, root: tk.Tk, scale: float = 1.0):
        self.root = root
        self.scale = scale

    def askstring(self, title, message, *, initialvalue="", parent=None):
        return self._show(title, message, "input", initialvalue)

    def askyesno(self, title, message, *, parent=None):
        return bool(self._show(title, message, "confirm"))

    def showinfo(self, title, message, *, parent=None):
        self._show(title, message, "info")

    def showerror(self, title, message, *, parent=None):
        self._show(title, message, "error")

    def _show(self, title, message, kind, initialvalue=""):
        u = lambda value: round(value * self.scale)
        dialog = tk.Toplevel(self.root)
        dialog.withdraw()
        dialog.title(title)
        dialog.transient(self.root)
        dialog.configure(background=SURFACE)
        dialog.resizable(False, False)
        # Keep a reference: Tk otherwise drops PhotoImages while a modal is open.
        if hasattr(self.root, "_app_icon"):
            dialog.iconphoto(False, self.root._app_icon)
        result = [None]
        body = ttk.Frame(dialog, style="Surface.TFrame", padding=u(24))
        body.pack(fill="both", expand=True)
        ttk.Label(body, text=title, style="DialogTitle.TLabel").pack(anchor="w", pady=(0, u(12)))
        ttk.Label(
            body, text=message, wraplength=u(430), justify="left",
            style="Error.TLabel" if kind == "error" else "Surface.TLabel",
        ).pack(anchor="w", fill="x")
        entry = None
        if kind == "input":
            value = tk.StringVar(value=initialvalue)
            entry = ttk.Entry(body, textvariable=value, width=36)
            entry.pack(fill="x", pady=(u(18), 0))
            entry.selection_range(0, "end")
        actions = ttk.Frame(body, style="Surface.TFrame")
        actions.pack(fill="x", pady=(u(24), 0))

        def finish(accepted):
            result[0] = (value.get() if accepted else None) if kind == "input" else accepted
            dialog.destroy()

        accept = ttk.Button(
            actions, text="确定" if kind != "confirm" else "继续",
            style="Primary.TButton", command=lambda: finish(True),
        )
        accept.pack(side="right")
        cancel = None
        if kind in ("input", "confirm"):
            cancel = ttk.Button(actions, text="取消", command=lambda: finish(False))
            cancel.pack(side="right", padx=(0, u(8)))
        dialog.protocol("WM_DELETE_WINDOW", lambda: finish(False))
        dialog.bind("<Escape>", lambda event: finish(False))
        # Respect the focused button; Enter on Cancel must not accept a deletion.
        def on_return(event):
            focused = dialog.focus_get()
            if isinstance(focused, ttk.Button):
                focused.invoke()
            else:
                finish(True)
            return "break"
        dialog.bind("<Return>", on_return)
        dialog.update_idletasks()
        width, height = max(dialog.winfo_reqwidth(), u(480)), dialog.winfo_reqheight()
        x = self.root.winfo_rootx() + (self.root.winfo_width() - width) // 2
        y = self.root.winfo_rooty() + (self.root.winfo_height() - height) // 2
        x = max(0, min(x, dialog.winfo_screenwidth() - width))
        y = max(0, min(y, dialog.winfo_screenheight() - height))
        dialog.geometry(f"{width}x{height}+{x}+{y}")
        dialog.deiconify()
        dialog.grab_set()
        (entry or cancel or accept).focus_set()
        self.root.wait_window(dialog)
        return result[0]
