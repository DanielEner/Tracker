"""Preview and trim the selected video, inside the main window.

A frame preview (rendered by ffmpeg) above a timeline with the trimmed range,
a playhead and draggable in/out handles. Changes apply to the Job at once."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import threading
import tkinter as tk
from tkinter import ttk

from . import theme as T
from . import tools
from .pipeline import Job, probe_video

MAX_W, MAX_H = 1280, 720
TL_H = 46  # timeline height
TL_PAD = 12  # left/right margin of the timeline track


def timecode(frame: int, fps: float) -> str:
    sec = (frame - 1) / fps if fps else 0.0
    m, s = divmod(sec, 60)
    return f"{int(m):02d}:{s:05.2f}"


class TrimPanel(ttk.Frame):
    def __init__(self, parent, ffmpeg: str | None, ffprobe: str | None, on_change=None, on_add=None):
        super().__init__(parent, padding=(14, 12))
        self.ffmpeg, self.ffprobe = ffmpeg, ffprobe
        self.on_change = on_change or (lambda job: None)
        self.on_add = on_add
        self.job: Job | None = None
        self.locked = False  # while a job runs: look, but do not change the trim
        self.fps, self.total = 24.0, 1
        self.cur = 1
        self._tmp = tempfile.mkdtemp(prefix="colmap_tracker_")
        self._req = 0
        self._img = None
        self._drag = None
        self._size = (640, 360)
        self._info_cache: dict[str, tuple[float, int]] = {}
        self._build()
        self.set_job(None)

    # ------------------------------------------------------------ layout

    def _build(self):
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)

        head = ttk.Frame(self)
        head.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        head.columnconfigure(0, weight=1)
        self.title = ttk.Label(head, text="", style="Head.TLabel")
        self.title.grid(row=0, column=0, sticky="w")
        self.meta = ttk.Label(head, text="", style="Dim.TLabel")
        self.meta.grid(row=0, column=1, sticky="e")

        self.view = tk.Canvas(self, bg="#0e0e0e", highlightthickness=0, bd=0, width=640, height=360)
        self.view.grid(row=1, column=0, sticky="nsew")
        self.view.bind("<Configure>", self._on_resize)
        self.view.bind("<Button-1>", lambda e: self.job is None and self.on_add and self.on_add())

        self.timeline = tk.Canvas(self, height=TL_H, bg=T.PANEL, highlightthickness=0, bd=0, cursor="hand2")
        self.timeline.grid(row=2, column=0, sticky="ew", pady=(10, 0))
        self.timeline.bind("<Configure>", lambda e: self._draw_timeline())
        self.timeline.bind("<Button-1>", self._tl_press)
        self.timeline.bind("<B1-Motion>", self._tl_drag)
        self.timeline.bind("<ButtonRelease-1>", lambda e: setattr(self, "_drag", None))
        self.timeline.bind("<Motion>", self._tl_hover)

        ctl = ttk.Frame(self)
        ctl.grid(row=3, column=0, sticky="ew", pady=(8, 0))
        ctl.columnconfigure(3, weight=1)
        self.buttons = []

        def btn(parent, text, cmd, style="Small.TButton", **kw):
            b = ttk.Button(parent, text=text, command=cmd, style=style, **kw)
            self.buttons.append(b)
            return b

        nav = ttk.Frame(ctl)
        nav.grid(row=0, column=0, sticky="w")
        btn(nav, "⏮", lambda: self.go(self._range()[0]), width=3).pack(side="left")
        btn(nav, "◀", lambda: self.step(-1), width=3).pack(side="left", padx=(4, 0))
        btn(nav, "▶", lambda: self.step(1), width=3).pack(side="left", padx=(4, 0))
        btn(nav, "⏭", lambda: self.go(self._range()[1]), width=3).pack(side="left", padx=(4, 0))
        self.pos = ttk.Label(ctl, text="", font=T.mono_font(10), width=26)
        self.pos.grid(row=0, column=1, sticky="w", padx=(14, 0))

        tr = ttk.Frame(ctl)
        tr.grid(row=0, column=4, sticky="e")
        btn(tr, "[  Start här  (I)", self.set_in).pack(side="left")
        btn(tr, "Slut här  (O)  ]", self.set_out).pack(side="left", padx=(4, 0))
        btn(tr, "Ingen trimning", self.reset).pack(side="left", padx=(10, 0))

        self.info = ttk.Label(self, text="", style="Dim.TLabel")
        self.info.grid(row=4, column=0, sticky="w", pady=(8, 0))
        self.keys = ttk.Label(self, style="Faint.TLabel",
                              text="Klicka eller dra i tidslinjen  •  dra de orange kanterna för att trimma  •  "
                                   "← →: en bildruta  •  Skift: tio  •  I / O: start / slut")
        self.keys.grid(row=5, column=0, sticky="w", pady=(2, 0))

    # ------------------------------------------------------------ job

    def set_job(self, job: Job | None):
        self.job = job
        self._req += 1
        state = "normal" if job else "disabled"
        for b in self.buttons:
            b.configure(state=state)
        if job is None:
            self.title.configure(text="Ingen film vald")
            self.meta.configure(text="")
            self.pos.configure(text="")
            self.info.configure(text="")
            self._img = None
            self._draw_view()
            self._draw_timeline()
            return
        self.title.configure(text=os.path.basename(job.video))
        self._img = None
        self._draw_view()
        if job.video not in self._info_cache:
            self._info_cache[job.video] = probe_video(self.ffprobe, job.video) if os.path.isfile(job.video) else (24.0, 1)
        self.fps, self.total = self._info_cache[job.video]
        self.total = max(1, self.total)
        dur = self.total / self.fps if self.fps else 0
        self.meta.configure(text=f"{self.total} bildrutor  ·  {self.fps:.3g} fps  ·  {timecode(self.total + 1, self.fps)}"
                            if dur else "")
        self.cur = job.start or 1
        self._update_info()
        self._show(self.cur)

    def _range(self) -> tuple[int, int]:
        j = self.job
        if not j:
            return 1, 1
        s = max(1, min(j.start or 1, self.total))
        e = max(1, min(j.end or self.total, self.total))
        return s, e

    def _set_range(self, s: int, e: int):
        if self.locked:
            return
        s = max(1, min(s, self.total))
        e = max(1, min(e, self.total))
        if e < s:
            s, e = e, s
        self.job.start = s if s > 1 else None
        self.job.end = e if e < self.total else None
        self._update_info()
        self.on_change(self.job)

    # ------------------------------------------------------------ actions

    def go(self, f: int):
        if not self.job:
            return
        f = max(1, min(self.total, f))
        if f != self.cur:
            self.cur = f
            self._show(f)

    def step(self, d: int):
        self.go(self.cur + d)

    def set_in(self):
        if self.job:
            s, e = self._range()
            self._set_range(self.cur, e if e >= self.cur else self.total)

    def set_out(self):
        if self.job:
            s, e = self._range()
            self._set_range(s if s <= self.cur else 1, self.cur)

    def reset(self):
        if self.job:
            self._set_range(1, self.total)

    def handle_key(self, event) -> bool:
        """Keyboard shortcuts, forwarded by the window while this tab is shown."""
        if not self.job:
            return False
        big = 10 if event.state & 0x1 else 1
        k = event.keysym
        if k == "Left":
            self.step(-big)
        elif k == "Right":
            self.step(big)
        elif k in ("i", "I"):
            self.set_in()
        elif k in ("o", "O"):
            self.set_out()
        elif k == "Home":
            self.go(1)
        elif k == "End":
            self.go(self.total)
        else:
            return False
        return True

    def _update_info(self):
        s, e = self._range()
        n = e - s + 1
        sec = n / self.fps if self.fps else 0
        if s == 1 and e == self.total:
            self.info.configure(text=f"Hela filmen trackas: {n} bildrutor ({sec:.1f} s).", style="Dim.TLabel")
        else:
            self.info.configure(
                text=f"✂  Bildruta {s}–{e} trackas: {n} av {self.total} ({sec:.1f} s, {100 * n / self.total:.0f} %). "
                     f"Scenen behåller filmens bildrutenummer.", style="Warn.TLabel")
        self._draw_timeline()

    # ------------------------------------------------------------ timeline

    def _x(self, f: float) -> float:
        w = max(self.timeline.winfo_width(), 2 * TL_PAD + 10)
        return TL_PAD + (w - 2 * TL_PAD) * (f - 1) / max(1, self.total - 1)

    def _frame_at(self, x: float) -> int:
        w = max(self.timeline.winfo_width(), 2 * TL_PAD + 10)
        t = (x - TL_PAD) / (w - 2 * TL_PAD)
        return int(round(1 + max(0.0, min(1.0, t)) * (self.total - 1)))

    def _draw_timeline(self):
        c = self.timeline
        c.delete("all")
        w = c.winfo_width()
        if w < 20:
            return
        y0, y1 = 16, TL_H - 6  # the track
        c.create_rectangle(TL_PAD, y0, w - TL_PAD, y1, fill=T.FIELD, outline=T.BORDER)
        if not self.job:
            return
        # ticks: roughly every 60 px, on whole seconds when possible
        secs = self.total / self.fps if self.fps else self.total
        step = next((s for s in (0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600)
                     if (w - 2 * TL_PAD) * s / max(secs, 1e-6) >= 60), 600)
        t = 0.0
        while t <= secs + 1e-6:
            x = self._x(1 + t * self.fps)
            c.create_line(x, 9, x, y0, fill=T.TEXT_FAINT)
            c.create_text(x + 3, 2, text=timecode(int(1 + t * self.fps), self.fps)[:-3] if step >= 1
                          else f"{t:.1f}s", anchor="nw", fill=T.TEXT_FAINT, font=T.ui_font(7))
            t += step
        s, e = self._range()
        xs, xe = self._x(s), self._x(e)
        c.create_rectangle(xs, y0 + 1, max(xe, xs + 2), y1 - 1, fill="#4a3a1e", outline="")
        c.create_rectangle(xs, y0 + 1, max(xe, xs + 2), y0 + 4, fill=T.TRIM, outline="")
        for x, d in ((xs, 1), (xe, -1)):  # in/out handles: brackets
            c.create_rectangle(x - (4 if d < 0 else 0), y0 - 2, x + (4 if d > 0 else 0), y1 + 2, fill=T.TRIM, outline="")
        xc = self._x(self.cur)
        c.create_line(xc, 8, xc, TL_H, fill=T.ACCENT, width=2)
        c.create_polygon(xc - 5, 8, xc + 5, 8, xc, 14, fill=T.ACCENT, outline="")

    def _tl_hit(self, x) -> str | None:
        if not self.job:
            return None
        s, e = self._range()
        if abs(x - self._x(s)) <= 6:
            return "in"
        if abs(x - self._x(e)) <= 6:
            return "out"
        return None

    def _tl_hover(self, e):
        self.timeline.configure(cursor="sb_h_double_arrow" if self._tl_hit(e.x) else "hand2")

    def _tl_press(self, e):
        if not self.job:
            return
        self._drag = self._tl_hit(e.x) or "head"
        self._tl_drag(e)

    def _tl_drag(self, e):
        if not self.job or not self._drag:
            return
        f = self._frame_at(e.x)
        s, en = self._range()
        if self._drag == "in":
            self._set_range(min(f, en), en)
        elif self._drag == "out":
            self._set_range(s, max(f, s))
        self.go(f)
        self._draw_timeline()

    # ------------------------------------------------------------ preview

    def _on_resize(self, e):
        w, h = e.width, e.height
        if w < 20 or h < 20:
            return
        self._size = (min(w, MAX_W), min(h, MAX_H))
        self._draw_view()
        if self.job:
            self._show(self.cur, delay=250)

    def _draw_view(self):
        c = self.view
        c.delete("all")
        w, h = c.winfo_width(), c.winfo_height()
        if self._img is not None and self.job:
            c.create_image(w // 2, h // 2, image=self._img)
            return
        if not self.job:
            c.create_rectangle(24, 24, w - 24, h - 24, outline=T.BORDER, dash=(6, 4), width=2)
            c.create_text(w // 2, h // 2 - 14, text="Dra och släpp filmer här", fill=T.TEXT,
                          font=T.ui_font(14, "bold"))
            c.create_text(w // 2, h // 2 + 16, text="eller klicka för att välja filer", fill=T.TEXT_DIM,
                          font=T.ui_font(10))
        else:
            c.create_text(w // 2, h // 2, text="Laddar …", fill=T.TEXT_DIM, font=T.ui_font(10))

    def _show(self, frame: int, delay: int = 60):
        self.pos.configure(text=f"{timecode(frame, self.fps)}   ·   {frame} / {self.total}")
        self._draw_timeline()
        if not self.ffmpeg:
            return
        self._req += 1
        req = self._req
        self.after(delay, lambda: req == self._req and threading.Thread(
            target=self._render, args=(self.job.video, frame, req, self._size), daemon=True).start())

    def _render(self, video: str, frame: int, req: int, size):
        out = os.path.join(self._tmp, f"p{req % 4}.png")
        t = (frame - 1) / self.fps if self.fps else 0
        w, h = size
        try:
            subprocess.run(
                [self.ffmpeg, "-v", "error", "-nostdin", "-y", "-ss", f"{t:.4f}", "-i", video,
                 "-frames:v", "1", "-vf", f"scale={w}:{h}:force_original_aspect_ratio=decrease", out],
                capture_output=True, creationflags=tools.NO_WINDOW, timeout=30)
        except (OSError, subprocess.TimeoutExpired):
            return
        if req == self._req and os.path.isfile(out):
            try:
                self.after(0, lambda: self._display(out, req))
            except RuntimeError:  # window closed
                pass

    def _display(self, path: str, req: int):
        if req != self._req:
            return
        try:
            self._img = tk.PhotoImage(file=path)
        except tk.TclError:
            return
        self._draw_view()

    def cleanup(self):
        shutil.rmtree(self._tmp, ignore_errors=True)
