"""The Ultimate Tracker Overlord window (tkinter, ships with Python)."""

from __future__ import annotations

import os
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
import traceback
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from . import APP_NAME, __version__, tools
from . import theme as T
from .pipeline import STEPS, VIDEO_EXTS, Job, Options, Pipeline
from .trim_panel import TrimPanel

MAPPERS = {"glomap": "GLOMAP (fast)", "colmap": "COLMAP (classic)"}

try:  # CPU use of the running tool, to show that it is working
    import psutil
except Exception:  # pragma: no cover
    psutil = None

try:  # drag and drop of files (tkdnd); the app still works without it
    from tkinterdnd2 import DND_FILES, TkinterDnD

    _BaseTk = TkinterDnD.Tk
except Exception:  # pragma: no cover
    DND_FILES = None
    _BaseTk = tk.Tk


def fmt_age(sec: int) -> str:
    if sec < 60:
        return f"{sec} s"
    if sec < 3600:
        return f"{sec // 60} min"
    return f"{sec // 3600} h {sec % 3600 // 60} min"


def error_log_path() -> Path:
    return tools.settings_path().parent / "error.log"


def write_error(text: str) -> Path:
    p = error_log_path()
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "a", encoding="utf-8") as fh:
            fh.write(text + "\n")
    except OSError:
        pass
    return p


def video_files_in(paths) -> list[str]:
    """Video files among paths; folders are searched (not recursively)."""
    out = []
    for p in paths:
        p = os.path.normpath(p)
        if os.path.isdir(p):
            out += sorted(os.path.join(p, f) for f in os.listdir(p)
                          if os.path.splitext(f)[1].lower() in VIDEO_EXTS)
        elif os.path.isfile(p):
            out.append(p)
    return out


def default_output_dir() -> str:
    docs = Path.home() / "Documents"
    return str((docs if docs.is_dir() else Path.home()) / APP_NAME)


def open_folder(path: str):
    if not os.path.isdir(path):
        return
    if tools.IS_WINDOWS:
        os.startfile(path)  # noqa: S606
    elif sys.platform == "darwin":
        subprocess.Popen(["open", path])
    else:
        subprocess.Popen(["xdg-open", path])


class App(_BaseTk):
    def __init__(self, files=()):
        super().__init__()
        self.title(f"{APP_NAME} {__version__}")
        self.geometry("1180x760")
        self.minsize(980, 640)
        icon = tools.resource_path("icon.png")
        if icon.is_file():
            try:
                self.iconphoto(True, tk.PhotoImage(file=str(icon)))
            except tk.TclError:
                pass
        T.apply(self)

        s = tools.load_settings()
        self.videos: list[Job] = []
        self.out_dir = tk.StringVar(value=s.get("output_dir") or default_output_dir())
        self.use_gpu = tk.BooleanVar(value=s.get("use_gpu", True))
        self.max_size = tk.StringVar(value=str(s.get("max_image_size", 4096)))
        self.step = tk.IntVar(value=s.get("frame_step", 1))
        self.overlap = tk.IntVar(value=s.get("overlap", 15))
        self.make_blender = tk.BooleanVar(value=s.get("make_blender", True))
        self.blender_exe = tk.StringVar(value=s.get("blender_exe", ""))
        self.make_maya = tk.BooleanVar(value=s.get("make_maya", True))
        self.upright = tk.BooleanVar(value=s.get("upright", True))
        self.make_ground = tk.BooleanVar(value=s.get("make_ground", True))
        self.make_mesh = tk.BooleanVar(value=s.get("make_mesh", False))
        self.redo = tk.BooleanVar(value=False)
        self.mapper = tk.StringVar(value=MAPPERS.get(s.get("mapper", "glomap"), MAPPERS["glomap"]))
        self._t0 = None
        self._status_text = ""
        self.last_dir = s.get("last_video_dir", str(Path.home()))
        self.ffmpeg, self.ffprobe = tools.find_ffmpeg()

        self.events: queue.Queue = queue.Queue()
        self.worker: threading.Thread | None = None
        self.pipeline: Pipeline | None = None

        self._build()
        self._enable_drop()
        if files:
            self._add_files(files)
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.bind_all("<Key>", self._on_key, add="+")
        self.after(100, self._poll)
        self.after(50, lambda: T.dark_title_bar(self))
        if not self.blender_exe.get():
            threading.Thread(target=self._detect_blender, daemon=True).start()
        if os.environ.get("COLMAP_TRACKER_TEST") == "add-dialog":  # used by the CI GUI test
            self.after(2000, self._add_videos)

    def report_callback_exception(self, exc, val, tb):
        """Show errors instead of failing silently (the app has no console)."""
        text = "".join(traceback.format_exception(exc, val, tb))
        path = write_error(text)
        try:
            self._append_log("✖ Error: " + text.strip().splitlines()[-1])
        except Exception:
            pass
        messagebox.showerror(APP_NAME, f"Something went wrong:\n\n{val}\n\nDetails: {path}", parent=self)

    # ------------------------------------------------------------ layout

    def _build(self):
        self.columnconfigure(1, weight=1)
        self.rowconfigure(1, weight=1)

        # Header
        head = ttk.Frame(self, style="Bg.TFrame", padding=(14, 8, 10, 6))
        head.grid(row=0, column=0, columnspan=2, sticky="ew")
        head.columnconfigure(2, weight=1)
        title = ttk.Frame(head, style="Bg.TFrame")
        title.grid(row=0, column=0, columnspan=2, sticky="w")
        icon = tools.resource_path("icon.png")
        if icon.is_file():
            try:
                self._head_icon = tk.PhotoImage(file=str(icon)).subsample(8)  # 256 -> 32 px
                ttk.Label(title, image=self._head_icon, style="Bg.TLabel").pack(side="left", padx=(0, 10))
            except tk.TclError:
                pass
        ttk.Label(title, text=APP_NAME, style="Title.TLabel").pack(side="left")
        ttk.Label(title, text=f"  {__version__}", style="Version.TLabel").pack(side="left", pady=(3, 0))
        ttk.Button(head, text="Open output folder", style="Small.TButton",
                   command=lambda: open_folder(self.out_dir.get())).grid(row=0, column=3, sticky="e")

        # Left: the videos
        left = ttk.Frame(self, padding=(12, 10, 12, 12), width=300)
        left.grid(row=1, column=0, sticky="nsew", padx=(6, 1), pady=(0, 1))
        left.grid_propagate(False)
        left.columnconfigure(0, weight=1)
        left.rowconfigure(1, weight=1)
        lh = ttk.Frame(left)
        lh.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        lh.columnconfigure(0, weight=1)
        ttk.Label(lh, text="VIDEOS", style="Section.TLabel").grid(row=0, column=0, sticky="w")
        self.btn_add = ttk.Button(lh, text="+  Add", style="Small.TButton", command=self._add_videos)
        self.btn_add.grid(row=0, column=1, sticky="e")

        lf = tk.Frame(left, bg=T.FIELD, highlightthickness=1, highlightbackground=T.BORDER)
        lf.grid(row=1, column=0, sticky="nsew")
        lf.columnconfigure(0, weight=1)
        lf.rowconfigure(0, weight=1)
        self.video_list = tk.Listbox(
            lf, selectmode="extended", activestyle="none", bg=T.FIELD, fg=T.TEXT, bd=0,
            highlightthickness=0, selectbackground=T.ACCENT_DARK, selectforeground="#ffffff",
            font=T.ui_font(10), exportselection=False)
        self.video_list.grid(row=0, column=0, sticky="nsew", padx=(6, 0), pady=6)
        sb = ttk.Scrollbar(lf, orient="vertical", command=self.video_list.yview)
        sb.grid(row=0, column=1, sticky="ns")
        self.video_list.configure(yscrollcommand=sb.set)
        self.video_list.bind("<<ListboxSelect>>", self._on_select)
        self.video_list.bind("<Delete>", lambda e: self._remove_videos())
        self.empty_hint = tk.Label(lf, text="Drop videos or folders here\nor click + Add",
                                   bg=T.FIELD, fg=T.TEXT_FAINT, font=T.ui_font(9), justify="center")
        self.empty_hint.bind("<Button-1>", lambda e: self._add_videos())

        lb = ttk.Frame(left)
        lb.grid(row=2, column=0, sticky="ew", pady=(8, 0))
        self.btn_remove = ttk.Button(lb, text="Remove", style="Small.TButton", command=self._remove_videos)
        self.btn_remove.pack(side="left")
        self.btn_clear = ttk.Button(lb, text="Clear", style="Small.TButton", command=self._clear_videos)
        self.btn_clear.pack(side="left", padx=(4, 0))
        self.count_label = ttk.Label(lb, text="", style="Faint.TLabel")
        self.count_label.pack(side="right")

        # Right: tabs
        self.tabs = ttk.Notebook(self)
        self.tabs.grid(row=1, column=1, sticky="nsew", padx=(0, 6), pady=(0, 1))
        self.trim = TrimPanel(self.tabs, self.ffmpeg, self.ffprobe, on_change=self._on_trim_change,
                              on_add=self._add_videos)
        self.tabs.add(self.trim, text="PREVIEW & TRIM")
        self.tabs.add(self._build_scenes(self.tabs), text="SCENES")
        self.tabs.add(self._build_advanced(self.tabs), text="ADVANCED")
        logf = ttk.Frame(self.tabs, padding=10)
        logf.columnconfigure(0, weight=1)
        logf.rowconfigure(0, weight=1)
        self.log = tk.Text(logf, state="disabled", wrap="word", bg=T.FIELD, fg=T.TEXT_DIM, bd=0,
                           highlightthickness=0, font=T.mono_font(9), padx=8, pady=6, insertbackground=T.TEXT)
        self.log.grid(row=0, column=0, sticky="nsew")
        lsb = ttk.Scrollbar(logf, orient="vertical", command=self.log.yview)
        lsb.grid(row=0, column=1, sticky="ns")
        self.log.configure(yscrollcommand=lsb.set)
        self.tabs.add(logf, text="LOG")

        # Bottom bar: start, progress, status
        bar = ttk.Frame(self, padding=(14, 10, 14, 12))
        bar.grid(row=2, column=0, columnspan=2, sticky="ew", padx=6, pady=(0, 6))
        bar.columnconfigure(1, weight=1)
        self.btn_start = ttk.Button(bar, text="▶   START", style="Accent.TButton", command=self._start)
        self.btn_start.grid(row=0, column=0, rowspan=3, sticky="nsw", padx=(0, 16))
        top = ttk.Frame(bar)
        top.grid(row=0, column=1, sticky="ew")
        top.columnconfigure(0, weight=1)
        self.status = ttk.Label(top, text="Add one or more videos and press Start.", style="Status.TLabel")
        self.status.grid(row=0, column=0, sticky="w")
        self.clock = ttk.Label(top, text="", font=T.mono_font(9), style="Dim.TLabel")
        self.clock.grid(row=0, column=1, sticky="e")
        self.bar = ttk.Progressbar(bar, mode="determinate", maximum=1000)
        self.bar.grid(row=1, column=1, sticky="ew", pady=(6, 4))
        self.activity = ttk.Label(bar, text="", style="Faint.TLabel")
        self.activity.grid(row=2, column=1, sticky="w")
        self.btn_cancel = ttk.Button(bar, text="Cancel", command=self._cancel, state="disabled")
        self.btn_cancel.grid(row=0, column=2, rowspan=3, sticky="nse", padx=(16, 0))

        self._toggle_blender()
        self._refresh_list()

    def _card(self, parent, title: str):
        f = ttk.Frame(parent)
        f.pack(fill="x", pady=(0, 18))
        f.columnconfigure(0, weight=1)
        ttk.Label(f, text=title.upper(), style="Section.TLabel").grid(row=0, column=0, sticky="w", pady=(0, 6))
        return f

    def _option(self, card, row: int, text: str, var, help_text: str = "", command=None):
        cb = ttk.Checkbutton(card, text=text, variable=var, command=command)
        cb.grid(row=row, column=0, sticky="w")
        if help_text:
            ttk.Label(card, text=help_text, style="Dim.TLabel", wraplength=720, justify="left").grid(
                row=row + 1, column=0, sticky="w", padx=(26, 0), pady=(0, 6))
        return cb

    def _build_scenes(self, parent):
        page = ttk.Frame(parent, padding=(20, 16))

        c = self._card(page, "Save results in")
        row = ttk.Frame(c)
        row.grid(row=1, column=0, sticky="ew")
        row.columnconfigure(0, weight=1)
        ttk.Entry(row, textvariable=self.out_dir).grid(row=0, column=0, sticky="ew")
        ttk.Button(row, text="Browse …", style="Small.TButton", command=self._pick_out).grid(row=0, column=1, padx=(6, 0))
        ttk.Label(c, text="Each video gets its own folder here, with frames, tracking and scenes.",
                  style="Dim.TLabel").grid(row=2, column=0, sticky="w", pady=(4, 0))

        c = self._card(page, "Scenes")
        self._option(c, 1, "Maya (.ma)", self.make_maya, "Maya does not need to be installed to write the file.")
        self._option(c, 3, "Blender (.blend)", self.make_blender, command=self._toggle_blender)
        bl = ttk.Frame(c)
        bl.grid(row=4, column=0, sticky="ew", padx=(26, 0), pady=(2, 8))
        bl.columnconfigure(0, weight=1)
        self.blender_entry = ttk.Entry(bl, textvariable=self.blender_exe)
        self.blender_entry.grid(row=0, column=0, sticky="ew")
        self.blender_btn = ttk.Button(bl, text="Choose blender.exe …", style="Small.TButton", command=self._pick_blender)
        self.blender_btn.grid(row=0, column=1, padx=(6, 0))

        c = self._card(page, "Helpers for the 3D work")
        self._option(c, 1, "Ground plane as shadow catcher", self.make_ground,
                     "Finds the ground in the point cloud, levels the scene with it and puts it at height 0. "
                     "In Maya it is a plane ready for e.g. aiShadowMatte, in Blender a shadow catcher (Cycles).")
        self._option(c, 3, "Rough textured reference mesh", self.make_mesh,
                     "A simple 3D shell of the location, textured from the frames, to find your way around. "
                     "Takes a little longer. In Maya, bring it in with File → Import (OBJ).")
        return page

    def _build_advanced(self, parent):
        page = ttk.Frame(parent, padding=(20, 16))

        c = self._card(page, "Processing")
        self._option(c, 1, "Use the graphics card (GPU)", self.use_gpu,
                     "Fastest with an Nvidia card. Falls back to the CPU automatically.")
        self._option(c, 3, "Level the scene automatically", self.upright,
                     "Turns the scene so up is up: by the ground plane if one is found, otherwise by the camera's movement.")
        grid = ttk.Frame(c)
        grid.grid(row=5, column=0, sticky="w", pady=(6, 0))

        def field(r, label, widget, help_text):
            ttk.Label(grid, text=label).grid(row=r, column=0, sticky="w", pady=4)
            widget.grid(row=r, column=1, sticky="w", padx=(12, 12), pady=4)
            ttk.Label(grid, text=help_text, style="Dim.TLabel").grid(row=r, column=2, sticky="w", pady=4)

        field(0, "Reconstruction", ttk.Combobox(grid, textvariable=self.mapper, width=18, state="readonly",
                                                values=list(MAPPERS.values())),
              "GLOMAP is fastest. COLMAP takes over if it fails.")
        field(1, "Max image size", ttk.Combobox(grid, textvariable=self.max_size, width=8, state="readonly",
                                                 values=["1600", "2400", "3200", "4096"]),
              "Lower is faster but less accurate.")
        field(2, "Use every Nth frame", ttk.Spinbox(grid, from_=1, to=10, textvariable=self.step, width=6),
              "Fewer frames to track. The camera is interpolated in between.")
        field(3, "Matching overlap", ttk.Spinbox(grid, from_=5, to=50, textvariable=self.overlap, width=6),
              "How many nearby frames each frame is compared with.")

        c = self._card(page, "If the video is already tracked")
        self._option(c, 1, "Track again", self.redo,
                     "Otherwise the finished tracking is reused and only the scenes are rebuilt (fast).")
        return page

    # ------------------------------------------------------------ videos

    def _refresh_list(self, select: int | None = None):
        keep = list(self.video_list.curselection())
        self.video_list.delete(0, "end")
        for j in self.videos:
            self.video_list.insert("end", self._label(j))
        for i in ([select] if select is not None else keep):
            if 0 <= i < len(self.videos):
                self.video_list.selection_set(i)
        if self.videos:
            self.empty_hint.place_forget()
        else:
            self.empty_hint.place(relx=0.5, rely=0.5, anchor="center")
        n = len(self.videos)
        self.count_label.configure(text="" if not n else f"{n} video" if n == 1 else f"{n} videos")

    @staticmethod
    def _label(job: Job) -> str:
        name = os.path.basename(job.video)
        if job.trimmed:
            return f"  {name}   ✂ {job.start or 1}–{job.end or 'slut'}"
        return f"  {name}"

    def _on_select(self, _event=None):
        sel = self.video_list.curselection()
        job = self.videos[sel[0]] if sel else None
        if job is not self.trim.job:
            self.trim.set_job(job)
        if job is not None:
            self.tabs.select(self.trim)

    def _on_trim_change(self, job: Job):
        i = self.videos.index(job)
        self.video_list.delete(i)
        self.video_list.insert(i, self._label(job))
        self.video_list.selection_set(i)

    def _on_key(self, event):
        w = event.widget
        if isinstance(w, (tk.Entry, ttk.Entry, ttk.Spinbox, ttk.Combobox, tk.Text)):
            return
        if str(self.tabs.select()) != str(self.trim):
            return
        if self.trim.handle_key(event):
            return "break"

    def _detect_blender(self):
        exe = tools.find_blender()
        if exe:
            self.after(0, lambda: self.blender_exe.get() or self.blender_exe.set(exe))

    def _toggle_blender(self):
        state = "normal" if self.make_blender.get() else "disabled"
        self.blender_entry.configure(state=state)
        self.blender_btn.configure(state=state)

    def _add_videos(self):
        if self.worker and self.worker.is_alive():
            return
        patterns = tuple(f"*{e}" for e in sorted(VIDEO_EXTS))
        if not tools.IS_WINDOWS:  # Windows ignores case anyway
            patterns += tuple(p.upper() for p in patterns)
        initial = self.last_dir if os.path.isdir(self.last_dir) else str(Path.home())
        files = filedialog.askopenfilenames(
            parent=self, title="Choose videos", initialdir=initial,
            filetypes=[("Videos", patterns), ("All files", "*.*")])
        if isinstance(files, str):  # some Tk builds return one string
            files = self.tk.splitlist(files)
        self._add_files(files)

    def _add_files(self, paths):
        added = 0
        first_new = len(self.videos)
        for f in video_files_in(paths):
            if f not in (j.video for j in self.videos):
                self.videos.append(Job(f))
                added += 1
        if paths:
            first = os.path.normpath(paths[0])
            self.last_dir = first if os.path.isdir(first) else os.path.dirname(first)
        if added:
            self.video_list.selection_clear(0, "end")
            self._refresh_list(select=first_new)
            self._on_select()
        return added

    def _enable_drop(self):
        if not DND_FILES:
            return
        for w in (self, self.video_list, self.empty_hint, self.trim.view):
            try:
                w.drop_target_register(DND_FILES)
                w.dnd_bind("<<Drop>>", self._on_drop)
            except Exception as e:  # tkdnd missing or broken: keep going without it
                write_error(f"Drag and drop unavailable: {e!r}")
                return

    def _on_drop(self, event):
        if self.worker and self.worker.is_alive():
            return event.action
        self._add_files(list(self.tk.splitlist(event.data)))
        return event.action

    def _remove_videos(self):
        if self.worker and self.worker.is_alive():
            return
        sel = self.video_list.curselection()
        for i in reversed(sel):
            del self.videos[i]
        self.video_list.selection_clear(0, "end")
        nxt = min(sel[0], len(self.videos) - 1) if sel and self.videos else None
        self._refresh_list(select=nxt)
        self._on_select()

    def _clear_videos(self):
        if self.worker and self.worker.is_alive():
            return
        self.videos.clear()
        self._refresh_list()
        self._on_select()

    def _pick_out(self):
        d = filedialog.askdirectory(parent=self, title="Save results in",
                                    initialdir=self.out_dir.get() or str(Path.home()))
        if d:
            self.out_dir.set(os.path.normpath(d))

    def _pick_blender(self):
        f = filedialog.askopenfilename(
            parent=self, title="Choose blender.exe",
            filetypes=[("Blender", "blender.exe" if tools.IS_WINDOWS else "*"), ("All files", "*.*")])
        if f:
            if os.path.basename(f).lower() == "blender-launcher.exe":
                alt = os.path.join(os.path.dirname(f), "blender.exe")
                f = alt if os.path.isfile(alt) else f
            self.blender_exe.set(os.path.normpath(f))

    # ------------------------------------------------------------ run

    def _read_options(self) -> Options:
        return Options(
            output_dir=self.out_dir.get().strip(),
            use_gpu=self.use_gpu.get(),
            max_image_size=int(self.max_size.get() or 4096),
            frame_step=max(1, int(self.step.get() or 1)),
            overlap=max(1, int(self.overlap.get() or 15)),
            make_blender=self.make_blender.get(),
            blender_exe=self.blender_exe.get().strip(),
            make_maya=self.make_maya.get(),
            upright=self.upright.get(),
            make_ground=self.make_ground.get(),
            make_mesh=self.make_mesh.get(),
            mapper=next((k for k, v in MAPPERS.items() if v == self.mapper.get()), "glomap"),
            redo=self.redo.get(),
        )

    def _save_settings(self):
        try:
            o = self._read_options()
        except (tk.TclError, ValueError):
            return
        tools.save_settings({
            "output_dir": o.output_dir, "use_gpu": o.use_gpu, "max_image_size": o.max_image_size,
            "frame_step": o.frame_step, "overlap": o.overlap, "make_blender": o.make_blender,
            "blender_exe": o.blender_exe, "make_maya": o.make_maya, "upright": o.upright, "mapper": o.mapper,
            "make_ground": o.make_ground, "make_mesh": o.make_mesh, "last_video_dir": self.last_dir,
        })

    def _start(self):
        if not self.videos:
            messagebox.showinfo(APP_NAME, "Add at least one video first.", parent=self)
            return
        try:
            opts = self._read_options()
        except (tk.TclError, ValueError):
            self.tabs.select(2)
            messagebox.showerror(APP_NAME, "Check the settings: a value is not a number.",
                                 parent=self)
            return
        if not opts.output_dir:
            self.tabs.select(1)
            messagebox.showinfo(APP_NAME, "Choose a folder to save the results in.", parent=self)
            return
        if not (opts.make_blender or opts.make_maya):
            self.tabs.select(1)
            messagebox.showinfo(APP_NAME, "Choose at least one scene to build (Maya or Blender).", parent=self)
            return
        missing = [j.video for j in self.videos if not os.path.isfile(j.video)]
        if missing:
            messagebox.showerror(APP_NAME, "The video no longer exists:\n" + "\n".join(missing), parent=self)
            return
        self._save_settings()
        self._clear_log()
        self._set_running(True)
        self._t0 = time.monotonic()
        self.pipeline = Pipeline(opts, lambda kind, **d: self.events.put((kind, d)))
        jobs = [Job(j.video, j.start, j.end) for j in self.videos]
        self.worker = threading.Thread(target=self.pipeline.run, args=(jobs,), daemon=True)
        self.worker.start()

    def _cancel(self):
        if self.pipeline:
            self._status_text = "Cancelling …"
            self.status.configure(text=self._status_text)
            self.pipeline.cancel()

    def _on_close(self):
        if self.worker and self.worker.is_alive():
            if not messagebox.askyesno(APP_NAME, "A job is running. Cancel it and close?", parent=self):
                return
            self.pipeline.cancel()
        self._save_settings()
        self.trim.cleanup()
        self.destroy()

    def _set_running(self, running: bool):
        state = "disabled" if running else "normal"
        for w in (self.btn_start, self.btn_add, self.btn_remove, self.btn_clear):
            w.configure(state=state)
        self.trim.locked = running
        self.btn_cancel.configure(state="normal" if running else "disabled")
        self.status.configure(style="Status.TLabel")
        if not running:
            self.bar.stop()
            self.bar.configure(mode="determinate")

    # ------------------------------------------------------------ events

    def _clear_log(self):
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")

    def _append_log(self, text: str):
        self.log.configure(state="normal")
        self.log.insert("end", text + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def _poll(self):
        try:
            while True:
                kind, d = self.events.get_nowait()
                getattr(self, f"_on_{kind}")(**d)
        except queue.Empty:
            pass
        self._update_activity()
        if self._t0 is not None:
            sec = int(time.monotonic() - self._t0)
            h, rem = divmod(sec, 3600)
            self.clock.configure(text=f"⏱ {h}:{rem // 60:02d}:{rem % 60:02d}" if h else f"⏱ {rem // 60}:{rem % 60:02d}")
        self.after(100, self._poll)

    def _update_activity(self):
        """Once a second: CPU use of the running tool and its latest message."""
        now = time.monotonic()
        if now - getattr(self, "_act_t", 0) < 1.0:
            return
        self._act_t = now
        p = self.pipeline
        if not (self.worker and self.worker.is_alive() and p):
            self.activity.configure(text="")
            return
        pid = p.current_pid()
        cpu = None
        if pid and psutil:
            try:
                if getattr(self, "_ps", None) is None or self._ps.pid != pid:
                    self._ps = psutil.Process(pid)
                    self._ps.cpu_percent(None)  # first call only starts the measurement
                else:
                    cpu = self._ps.cpu_percent(None) / (psutil.cpu_count() or 1)
            except Exception:
                self._ps = None
        quiet = int(time.time() - p.last_line_time) if p.last_line_time else 0
        parts = []
        if cpu is not None:
            parts.append(f"● Working – CPU {cpu:.0f} %" if cpu >= 2 else f"CPU {cpu:.0f} %")
        if p.last_line:
            line = p.last_line if len(p.last_line) <= 70 else p.last_line[:67] + "…"
            parts.append(f"latest: \"{line}\" ({fmt_age(quiet)} ago)")
        text = "   ·   ".join(parts)
        warn = cpu is not None and cpu < 2 and quiet > 300
        if warn:
            text = (f"⚠ Nothing has happened for {fmt_age(quiet)} and the CPU is idle. "
                    "It may be stuck: press Cancel and try again.")
        self.activity.configure(text=text, style="Warn.TLabel" if warn else "Faint.TLabel")

    def _on_log(self, text):
        self._append_log(text)

    def _on_status(self, video, total, step, steps, name, text):
        self._step = (video, total, step, steps)
        prefix = f"Video {video} of {total}  ·  " if total > 1 else ""
        self._status_text = f"{prefix}{name}  ·  step {step + 1} of {steps}: {text}"
        self.status.configure(text=self._status_text)
        self._on_progress(0.0)

    def _on_progress(self, value):
        video, total, step, steps = getattr(self, "_step", (1, 1, 0, len(STEPS)))
        if value is None:
            if str(self.bar.cget("mode")) != "indeterminate":
                self.bar.configure(mode="indeterminate")
                self.bar.start(15)
            return
        if str(self.bar.cget("mode")) != "determinate":
            self.bar.stop()
            self.bar.configure(mode="determinate")
        done = ((video - 1) * steps + step + max(0.0, min(1.0, value))) / (total * steps)
        self.bar["value"] = done * 1000

    def _on_finished(self, ok, failed, cancelled):
        self._set_running(False)
        self._t0 = None
        self._status_text = ""
        if cancelled:
            self.status.configure(text="Cancelled.", style="Warn.TLabel")
            return
        self.bar["value"] = 1000 if ok else 0
        if failed:
            self.status.configure(text=f"Done: {len(ok)} succeeded, {len(failed)} failed.", style="Error.TLabel")
            messagebox.showwarning(APP_NAME,
                                   f"{len(ok)} video(s) done, {len(failed)} failed.\n"
                                   "See the Log tab for details.", parent=self)
        else:
            self.status.configure(text=f"✔  Done! {len(ok)} video(s) tracked.", style="Ok.TLabel")
            self.bell()
            if messagebox.askyesno(APP_NAME, "Done! Open the output folder?", parent=self):
                open_folder(self.out_dir.get())


def main():
    if "--cli" in sys.argv:
        from .cli import main as cli_main

        sys.argv.remove("--cli")
        sys.exit(cli_main())
    if tools.IS_WINDOWS:
        try:  # sharp text on high-DPI screens
            import ctypes

            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass
    files = [a for a in sys.argv[1:] if not a.startswith("-")]  # e.g. a film dropped on the exe
    try:
        App(files).mainloop()
    except Exception:
        path = write_error(traceback.format_exc())
        try:
            r = tk.Tk()
            r.withdraw()
            messagebox.showerror(APP_NAME, f"The app could not start.\nDetails: {path}")
        except Exception:
            pass
        raise


if __name__ == "__main__":
    main()
