"""Dark theme in the style of Adobe's video apps, built on ttk's "clam" theme."""

from __future__ import annotations

import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk

from . import tools

BG = "#1e1e1e"  # window
PANEL = "#252525"  # panels
PANEL_2 = "#2c2c2c"  # raised: tabs, list rows
FIELD = "#161616"  # inputs
BORDER = "#3a3a3a"
BUTTON = "#3a3a3a"
BUTTON_HOVER = "#474747"
TEXT = "#d6d6d6"
TEXT_DIM = "#8f8f8f"
TEXT_FAINT = "#6a6a6a"
ACCENT = "#2d8ceb"
ACCENT_HOVER = "#4b9ff0"
ACCENT_DARK = "#1f6fbf"
WARN = "#e8a33c"
ERROR = "#f0605a"
OK = "#5cc27a"
TRIM = "#e8a33c"  # trimmed range


def ui_font(size: int = 9, weight: str = "normal") -> tuple:
    family = "Segoe UI" if tools.IS_WINDOWS else "DejaVu Sans"
    return (family, size, weight)


def mono_font(size: int = 9) -> tuple:
    return ("Consolas", size) if tools.IS_WINDOWS else ("DejaVu Sans Mono", size)


def _box_image(root, fill: str, border: str, check: str | None, size: int = 16) -> tk.PhotoImage:
    """A checkbox indicator drawn pixel by pixel (ttk's own draws an X)."""
    img = tk.PhotoImage(master=root, width=size, height=size)
    rows = []
    tick = set()
    if check:
        pts = [(3, 8), (6, 11), (12, 4)]
        for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
            n = max(abs(x1 - x0), abs(y1 - y0)) * 4
            for k in range(n + 1):
                x = round(x0 + (x1 - x0) * k / n)
                y = round(y0 + (y1 - y0) * k / n)
                tick |= {(x, y), (x, y + 1), (x + 1, y)}
    for y in range(size):
        row = []
        for x in range(size):
            corner = (x in (0, size - 1)) and (y in (0, size - 1))
            if corner:
                row.append(PANEL)
            elif (x, y) in tick:
                row.append(check)
            elif x in (0, size - 1) or y in (0, size - 1):
                row.append(border)
            else:
                row.append(fill)
        rows.append("{" + " ".join(row) + "}")
    img.put(" ".join(rows), to=(0, 0))
    return img


def apply(root: tk.Tk):
    """Style every ttk widget, and the plain tk widgets through the option database."""
    for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont"):
        try:
            tkfont.nametofont(name).configure(family=ui_font()[0], size=9)
        except tk.TclError:
            pass
    root.configure(bg=BG)
    root.option_add("*Background", PANEL)
    root.option_add("*Foreground", TEXT)
    root.option_add("*selectBackground", ACCENT_DARK)
    root.option_add("*selectForeground", "#ffffff")
    root.option_add("*TCombobox*Listbox.background", PANEL_2)
    root.option_add("*TCombobox*Listbox.foreground", TEXT)
    root.option_add("*TCombobox*Listbox.selectBackground", ACCENT_DARK)
    root.option_add("*TCombobox*Listbox.selectForeground", "#ffffff")
    root.option_add("*TCombobox*Listbox.borderWidth", 0)

    s = ttk.Style(root)
    s.theme_use("clam")
    s.configure(".", background=PANEL, foreground=TEXT, fieldbackground=FIELD, bordercolor=BORDER,
                lightcolor=PANEL, darkcolor=PANEL, troughcolor=FIELD, focuscolor=PANEL,
                selectbackground=ACCENT_DARK, selectforeground="#ffffff", insertcolor=TEXT,
                font=ui_font(), arrowcolor=TEXT_DIM)
    s.map(".", foreground=[("disabled", TEXT_FAINT)])

    s.configure("TFrame", background=PANEL)
    s.configure("Bg.TFrame", background=BG)
    s.configure("Bar.TFrame", background=PANEL)
    s.configure("TLabel", background=PANEL, foreground=TEXT)
    s.configure("Bg.TLabel", background=BG)
    s.configure("Dim.TLabel", foreground=TEXT_DIM)
    s.configure("Faint.TLabel", foreground=TEXT_FAINT)
    s.configure("Head.TLabel", font=ui_font(10, "bold"), foreground="#eeeeee")
    s.configure("Section.TLabel", font=ui_font(8, "bold"), foreground=TEXT_DIM)
    s.configure("Title.TLabel", font=ui_font(11, "bold"), foreground="#f2f2f2", background=BG)
    s.configure("Version.TLabel", foreground=TEXT_FAINT, background=BG)
    s.configure("Status.TLabel", foreground=TEXT)
    s.configure("Warn.TLabel", foreground=WARN)
    s.configure("Error.TLabel", foreground=ERROR)
    s.configure("Ok.TLabel", foreground=OK)

    s.configure("TButton", background=BUTTON, foreground=TEXT, bordercolor=BUTTON, lightcolor=BUTTON,
                darkcolor=BUTTON, padding=(10, 4), relief="flat", focusthickness=0)
    s.map("TButton",
          background=[("disabled", PANEL_2), ("pressed", BORDER), ("active", BUTTON_HOVER)],
          bordercolor=[("disabled", PANEL_2), ("active", BUTTON_HOVER)],
          lightcolor=[("disabled", PANEL_2), ("active", BUTTON_HOVER)],
          darkcolor=[("disabled", PANEL_2), ("active", BUTTON_HOVER)])
    s.configure("Small.TButton", padding=(6, 2))
    s.configure("Icon.TButton", padding=(6, 1), font=ui_font(11, "bold"))
    s.configure("Accent.TButton", background=ACCENT, foreground="#ffffff", bordercolor=ACCENT,
                lightcolor=ACCENT, darkcolor=ACCENT, padding=(22, 8), font=ui_font(10, "bold"))
    s.map("Accent.TButton",
          background=[("disabled", PANEL_2), ("pressed", ACCENT_DARK), ("active", ACCENT_HOVER)],
          bordercolor=[("disabled", PANEL_2), ("active", ACCENT_HOVER)],
          lightcolor=[("disabled", PANEL_2), ("active", ACCENT_HOVER)],
          darkcolor=[("disabled", PANEL_2), ("active", ACCENT_HOVER)],
          foreground=[("disabled", TEXT_FAINT)])

    imgs = root._check_images = {
        "off": _box_image(root, FIELD, "#5a5a5a", None),
        "off_hover": _box_image(root, FIELD, ACCENT, None),
        "on": _box_image(root, ACCENT, ACCENT, "#ffffff"),
        "on_hover": _box_image(root, ACCENT_HOVER, ACCENT_HOVER, "#ffffff"),
        "off_dis": _box_image(root, PANEL_2, BORDER, None),
        "on_dis": _box_image(root, BORDER, BORDER, TEXT_FAINT),
    }
    try:
        s.element_create("Dark.Checkbutton.indicator", "image", imgs["off"],
                         ("disabled", "selected", imgs["on_dis"]), ("disabled", imgs["off_dis"]),
                         ("active", "selected", imgs["on_hover"]), ("selected", imgs["on"]),
                         ("active", imgs["off_hover"]), width=26, sticky="w")
    except tk.TclError:  # already created (a second window)
        pass
    s.layout("TCheckbutton", [("Checkbutton.padding", {"sticky": "nswe", "children": [
        ("Dark.Checkbutton.indicator", {"side": "left", "sticky": ""}),
        ("Checkbutton.label", {"side": "left", "sticky": "nswe"})]})])
    s.configure("TCheckbutton", background=PANEL, foreground=TEXT, padding=(0, 3))
    s.map("TCheckbutton", background=[("active", PANEL)], foreground=[("disabled", TEXT_FAINT)])

    for w in ("TEntry", "TCombobox", "TSpinbox"):
        s.configure(w, fieldbackground=FIELD, foreground=TEXT, bordercolor=BORDER, lightcolor=FIELD,
                    darkcolor=FIELD, background=BUTTON, arrowcolor=TEXT_DIM, padding=(6, 3), insertcolor=TEXT)
        s.map(w, bordercolor=[("focus", ACCENT)], lightcolor=[("focus", FIELD)],
              fieldbackground=[("disabled", PANEL_2), ("readonly", FIELD)],
              foreground=[("disabled", TEXT_FAINT)], background=[("active", BUTTON_HOVER)])
    s.map("TCombobox", selectbackground=[("readonly", FIELD)], selectforeground=[("readonly", TEXT)])

    s.configure("TNotebook", background=BG, bordercolor=BG, lightcolor=BG, darkcolor=BG,
                tabmargins=(0, 0, 0, 0), padding=0)
    s.configure("TNotebook.Tab", background=BG, foreground=TEXT_DIM, bordercolor=BG, lightcolor=BG,
                padding=(16, 7), font=ui_font(9, "bold"))
    s.map("TNotebook.Tab",
          background=[("selected", PANEL), ("active", "#262626")],
          foreground=[("selected", "#f2f2f2"), ("active", TEXT)],
          lightcolor=[("selected", ACCENT)],
          bordercolor=[("selected", PANEL)],
          expand=[("selected", (0, 0, 0, 0))])

    s.configure("Horizontal.TProgressbar", background=ACCENT, troughcolor=FIELD, bordercolor=FIELD,
                lightcolor=ACCENT, darkcolor=ACCENT, thickness=6)
    s.configure("Horizontal.TScale", background=BUTTON, troughcolor=FIELD, bordercolor=PANEL,
                lightcolor=BUTTON, darkcolor=BUTTON, sliderlength=14)
    s.map("Horizontal.TScale", background=[("active", ACCENT)])
    for o in ("Vertical", "Horizontal"):
        s.configure(f"{o}.TScrollbar", background=PANEL_2, troughcolor=PANEL, bordercolor=PANEL,
                    lightcolor=PANEL_2, darkcolor=PANEL_2, arrowcolor=TEXT_DIM, gripcount=0)
        s.map(f"{o}.TScrollbar", background=[("active", BUTTON_HOVER)])
    s.configure("TSeparator", background=BORDER)


def dark_title_bar(root: tk.Tk):
    """Ask Windows 10/11 for a dark title bar (ignored elsewhere)."""
    if not tools.IS_WINDOWS:
        return
    try:
        import ctypes

        root.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(root.winfo_id())
        value = ctypes.c_int(1)
        for attr in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE (new, old builds)
            if ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(value),
                                                         ctypes.sizeof(value)) == 0:
                break
    except Exception:
        pass
