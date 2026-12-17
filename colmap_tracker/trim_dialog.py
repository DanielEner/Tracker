"""Dialog for trimming a video to the frames that should be tracked."""

from __future__ import annotations

import os
import subprocess
import tempfile
import threading
import tkinter as tk
from tkinter import ttk

from . import tools
from .pipeline import Job, probe_video

PREVIEW_W, PREVIEW_H = 640, 360


def timecode(frame: int, fps: float) -> str:
    sec = (frame - 1) / fps if fps else 0.0
    m, s = divmod(sec, 60)
    return f"{int(m):02d}:{s:05.2f}"


class TrimDialog(tk.Toplevel):
    """Shows frames of the video; returns the chosen (start, end) in self.result."""

    def __init__(self, parent, job: Job, ffmpeg: str, ffprobe: str | None):
        super().__init__(parent)
        self.title(f"Trimma – {os.path.basename(job.video)}")
        self.transient(parent)
        self.resizable(False, False)
        self.job = job
        self.ffmpeg = ffmpeg
        self.result: tuple[int | None, int | None] | None = None
        self.fps, self.total = probe_video(ffprobe, job.video)
        self.total = max(1, self.total)
        self._tmp = tempfile.mkdtemp(prefix="colmap_tracker_")
        self._req = 0
        self._img = None

        self.cur = tk.IntVar(value=job.start or 1)
        self.start = tk.IntVar(value=job.start or 1)
        self.end = tk.IntVar(value=job.end or self.total)

        self._build()
        self._update_info()
        self.bind("<Left>", lambda e: self._step(-1))
        self.bind("<Right>", lambda e: self._step(1))
        self.bind("<Shift-Left>", lambda e: self._step(-10))
        self.bind("<Shift-Right>", lambda e: self._step(10))
        self.bind("i", lambda e: self._set_start())
        self.bind("o", lambda e: self._set_end())
        self.bind("<Return>", lambda e: self._ok())
        self.bind("<Escape>", lambda e: self._close())
        self.protocol("WM_DELETE_WINDOW", self._close)
        self._show(self.cur.get())
        self.grab_set()
        self.focus_set()

    def _build(self):
        f = ttk.Frame(self, padding=10)
        f.pack(fill="both", expand=True)

        self.canvas = tk.Label(f, width=PREVIEW_W, height=PREVIEW_H, bg="#111", fg="#aaa",
                               text="Laddar …", compound="center")
        self.canvas.grid(row=0, column=0, columnspan=3)
        # Reserve pixel size: a Label with an image measures in pixels.
        self.canvas.configure(image=tk.PhotoImage(width=PREVIEW_W, height=PREVIEW_H))

        self.marks = tk.Canvas(f, height=10, highlightthickness=0, bg=self.cget("bg"))
        self.marks.grid(row=1, column=0, columnspan=3, sticky="ew", pady=(8, 0))
        self.slider = ttk.Scale(f, from_=1, to=self.total, orient="horizontal",
                                command=self._on_slide)
        self.slider.grid(row=2, column=0, columnspan=3, sticky="ew")
        self.slider.set(self.cur.get())

        nav = ttk.Frame(f)
        nav.grid(row=3, column=0, columnspan=3, pady=(6, 0))
        ttk.Button(nav, text="⏮ Till start", command=lambda: self._go(self.start.get())).pack(side="left")
        ttk.Button(nav, text="◀ −1", width=5, command=lambda: self._step(-1)).pack(side="left", padx=(8, 2))
        self.pos_label = ttk.Label(nav, width=30, anchor="center")
        self.pos_label.pack(side="left", padx=4)
        ttk.Button(nav, text="+1 ▶", width=5, command=lambda: self._step(1)).pack(side="left", padx=(2, 8))
        ttk.Button(nav, text="Till slut ⏭", command=lambda: self._go(self.end.get())).pack(side="left")

        tr = ttk.LabelFrame(f, text="Trimning", padding=8)
        tr.grid(row=4, column=0, columnspan=3, sticky="ew", pady=(10, 0))
        ttk.Button(tr, text="[ Start här  (I)", command=self._set_start).grid(row=0, column=0)
        ttk.Label(tr, text="Start:").grid(row=0, column=1, padx=(16, 4))
        ttk.Spinbox(tr, from_=1, to=self.total, textvariable=self.start, width=7,
                    command=self._update_info).grid(row=0, column=2)
        ttk.Label(tr, text="Slut:").grid(row=0, column=3, padx=(16, 4))
        ttk.Spinbox(tr, from_=1, to=self.total, textvariable=self.end, width=7,
                    command=self._update_info).grid(row=0, column=4)
        ttk.Button(tr, text="Slut här  (O) ]", command=self._set_end).grid(row=0, column=5, padx=(16, 0))
        self.info = ttk.Label(tr, foreground="#444")
        self.info.grid(row=1, column=0, columnspan=6, pady=(8, 0))
        for v in (self.start, self.end):
            v.trace_add("write", lambda *_: self._update_info())

        btns = ttk.Frame(f)
        btns.grid(row=5, column=0, columnspan=3, sticky="ew", pady=(10, 0))
        ttk.Button(btns, text="Ingen trimning", command=self._reset).pack(side="left")
        ttk.Button(btns, text="Avbryt", command=self._close).pack(side="right")
        ttk.Button(btns, text="OK", command=self._ok).pack(side="right", padx=(0, 6))
        ttk.Label(f, text="Piltangenter: en bildruta  •  Skift+pil: tio  •  I / O: sätt start / slut",
                  foreground="#777").grid(row=6, column=0, columnspan=3, pady=(8, 0))

    # ------------------------------------------------------------ helpers

    def _ints(self) -> tuple[int, int]:
        try:
            s = int(self.start.get())
        except (tk.TclError, ValueError):
            s = 1
        try:
            e = int(self.end.get())
        except (tk.TclError, ValueError):
            e = self.total
        return max(1, min(s, self.total)), max(1, min(e, self.total))

    def _update_info(self):
        s, e = self._ints()
        if e < s:
            self.info.configure(text="Slut ligger före start.", foreground="#b00")
        else:
            n = e - s + 1
            sec = n / self.fps if self.fps else 0
            pct = 100 * n / self.total
            self.info.configure(
                text=f"{n} av {self.total} bildrutor ({sec:.1f} s, {pct:.0f} % av filmen) trackas.  "
                     f"Scenen får bildruta {s}–{e}, samma nummer som i filmen.",
                foreground="#444")
        self._draw_marks()

    def _draw_marks(self):
        c = self.marks
        c.delete("all")
        w = c.winfo_width() or PREVIEW_W
        s, e = self._ints()
        x0 = 8 + (w - 16) * (s - 1) / max(1, self.total - 1)
        x1 = 8 + (w - 16) * (e - 1) / max(1, self.total - 1)
        c.create_rectangle(8, 3, w - 8, 7, fill="#ccc", outline="")
        c.create_rectangle(x0, 1, max(x1, x0 + 2), 9, fill="#f0a020", outline="")

    def _on_slide(self, value):
        f = int(round(float(value)))
        if f != self.cur.get():
            self.cur.set(f)
            self._show(f)

    def _go(self, f: int):
        f = max(1, min(self.total, f))
        self.cur.set(f)
        self.slider.set(f)
        self._show(f)

    def _step(self, d: int):
        self._go(self.cur.get() + d)

    def _set_start(self):
        self.start.set(self.cur.get())
        if self._ints()[1] < self.cur.get():
            self.end.set(self.total)

    def _set_end(self):
        self.end.set(self.cur.get())
        if self._ints()[0] > self.cur.get():
            self.start.set(1)

    def _reset(self):
        self.start.set(1)
        self.end.set(self.total)

    # ------------------------------------------------------------ preview

    def _show(self, frame: int):
        self.pos_label.configure(text=f"Bildruta {frame} / {self.total}   ({timecode(frame, self.fps)})")
        self._req += 1
        req = self._req
        self.after(120, lambda: req == self._req and threading.Thread(
            target=self._render, args=(frame, req), daemon=True).start())

    def _render(self, frame: int, req: int):
        out = os.path.join(self._tmp, f"p{req % 4}.png")
        t = (frame - 1) / self.fps if self.fps else 0
        try:
            subprocess.run(
                [self.ffmpeg, "-v", "error", "-nostdin", "-y", "-ss", f"{t:.4f}", "-i", self.job.video,
                 "-frames:v", "1", "-vf",
                 f"scale={PREVIEW_W}:{PREVIEW_H}:force_original_aspect_ratio=decrease", out],
                capture_output=True, creationflags=tools.NO_WINDOW, timeout=30)
        except (OSError, subprocess.TimeoutExpired):
            return
        if req == self._req and os.path.isfile(out):
            self.after(0, lambda: self._display(out, req))

    def _display(self, path: str, req: int):
        if req != self._req:
            return
        try:
            self._img = tk.PhotoImage(file=path)
        except tk.TclError:
            return
        self.canvas.configure(image=self._img, text="")

    # ------------------------------------------------------------ close

    def _ok(self):
        s, e = self._ints()
        if e < s:
            return
        self.result = (s if s > 1 else None, e if e < self.total else None)
        self._close()

    def _close(self):
        self.grab_release()
        self.destroy()
        try:
            for name in os.listdir(self._tmp):
                os.remove(os.path.join(self._tmp, name))
            os.rmdir(self._tmp)
        except OSError:
            pass
