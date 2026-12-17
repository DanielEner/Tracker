"""The COLMAP Tracker window (tkinter, ships with Python)."""

from __future__ import annotations

import os
import queue
import subprocess
import sys
import threading
import tkinter as tk
import traceback
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from tkinter.scrolledtext import ScrolledText

from . import __version__, tools
from .pipeline import STEPS, VIDEO_EXTS, Job, Options, Pipeline
from .trim_dialog import TrimDialog

PAD = 8
MAPPERS = {"glomap": "GLOMAP (snabb)", "colmap": "COLMAP (klassisk)"}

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
    return str((docs if docs.is_dir() else Path.home()) / "COLMAP Tracker")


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
        self.title(f"COLMAP Tracker {__version__}")
        self.minsize(760, 640)
        icon = tools.resource_path("icon.png")
        if icon.is_file():
            try:
                self.iconphoto(True, tk.PhotoImage(file=str(icon)))
            except tk.TclError:
                pass
        try:
            ttk.Style(self).theme_use("vista" if tools.IS_WINDOWS else "clam")
        except tk.TclError:
            pass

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
        self.redo = tk.BooleanVar(value=False)
        self.mapper = tk.StringVar(value=MAPPERS.get(s.get("mapper", "glomap"), MAPPERS["glomap"]))
        self._t0 = None
        self._status_text = ""
        self.last_dir = s.get("last_video_dir", str(Path.home()))

        self.events: queue.Queue = queue.Queue()
        self.worker: threading.Thread | None = None
        self.pipeline: Pipeline | None = None

        self._build()
        self._enable_drop()
        if files:
            self._add_files(files)
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(100, self._poll)
        if not self.blender_exe.get():
            threading.Thread(target=self._detect_blender, daemon=True).start()
        if os.environ.get("COLMAP_TRACKER_TEST") == "add-dialog":  # used by the CI GUI test
            self.after(2000, self._add_videos)

    def report_callback_exception(self, exc, val, tb):
        """Show errors instead of failing silently (the app has no console)."""
        text = "".join(traceback.format_exception(exc, val, tb))
        path = write_error(text)
        try:
            self._append_log("✖ Fel: " + text.strip().splitlines()[-1])
        except Exception:
            pass
        messagebox.showerror("COLMAP Tracker", f"Något gick fel:\n\n{val}\n\nDetaljer: {path}", parent=self)

    # ------------------------------------------------------------ layout

    def _build(self):
        root = ttk.Frame(self, padding=PAD)
        root.pack(fill="both", expand=True)
        root.columnconfigure(0, weight=1)
        root.rowconfigure(4, weight=1)

        # Videos
        vf = ttk.LabelFrame(root, text="Filmer  (dra och släpp filmer hit)" if DND_FILES else "Filmer",
                            padding=PAD)
        vf.grid(row=0, column=0, sticky="nsew")
        vf.columnconfigure(0, weight=1)
        self.video_list = tk.Listbox(vf, height=5, selectmode="extended", activestyle="none")
        self.video_list.grid(row=0, column=0, rowspan=4, sticky="nsew")
        self.video_list.bind("<Double-Button-1>", lambda e: self._trim())
        sb = ttk.Scrollbar(vf, orient="vertical", command=self.video_list.yview)
        sb.grid(row=0, column=1, rowspan=4, sticky="ns")
        self.video_list.configure(yscrollcommand=sb.set)
        self.btn_add = ttk.Button(vf, text="Lägg till filmer …", command=self._add_videos)
        self.btn_add.grid(row=0, column=2, sticky="ew", padx=(PAD, 0))
        self.btn_trim = ttk.Button(vf, text="Trimma …", command=self._trim)
        self.btn_trim.grid(row=1, column=2, sticky="ew", padx=(PAD, 0), pady=(4, 0))
        self.btn_remove = ttk.Button(vf, text="Ta bort valda", command=self._remove_videos)
        self.btn_remove.grid(row=2, column=2, sticky="ew", padx=(PAD, 0), pady=4)
        self.btn_clear = ttk.Button(vf, text="Töm listan", command=self._clear_videos)
        self.btn_clear.grid(row=3, column=2, sticky="new", padx=(PAD, 0))

        # Output
        of = ttk.LabelFrame(root, text="Spara resultatet i", padding=PAD)
        of.grid(row=1, column=0, sticky="ew", pady=(PAD, 0))
        of.columnconfigure(0, weight=1)
        ttk.Entry(of, textvariable=self.out_dir).grid(row=0, column=0, sticky="ew")
        ttk.Button(of, text="Bläddra …", command=self._pick_out).grid(row=0, column=1, padx=(PAD, 0))
        ttk.Button(of, text="Öppna mappen", command=lambda: open_folder(self.out_dir.get())).grid(
            row=0, column=2, padx=(4, 0))

        # Settings
        sf = ttk.LabelFrame(root, text="Inställningar", padding=PAD)
        sf.grid(row=2, column=0, sticky="ew", pady=(PAD, 0))
        sf.columnconfigure(1, weight=1)

        r = 0
        ttk.Checkbutton(sf, text="Skapa Blender-scen (.blend)", variable=self.make_blender,
                        command=self._toggle_blender).grid(row=r, column=0, sticky="w")
        bl = ttk.Frame(sf)
        bl.grid(row=r, column=1, sticky="ew", padx=(PAD, 0))
        bl.columnconfigure(0, weight=1)
        self.blender_entry = ttk.Entry(bl, textvariable=self.blender_exe)
        self.blender_entry.grid(row=0, column=0, sticky="ew")
        self.blender_btn = ttk.Button(bl, text="Välj blender.exe …", command=self._pick_blender)
        self.blender_btn.grid(row=0, column=1, padx=(4, 0))
        r += 1
        ttk.Checkbutton(sf, text="Skapa Maya-scen (.ma)", variable=self.make_maya).grid(
            row=r, column=0, sticky="w", pady=(4, 0))
        ttk.Label(sf, text="Maya behöver inte vara installerat för att skapa filen.",
                  foreground="#666").grid(row=r, column=1, sticky="w", padx=(PAD, 0), pady=(4, 0))
        r += 1
        ttk.Separator(sf).grid(row=r, column=0, columnspan=2, sticky="ew", pady=PAD)
        r += 1
        ttk.Checkbutton(sf, text="Använd grafikkortet (GPU)", variable=self.use_gpu).grid(row=r, column=0, sticky="w")
        ttk.Label(sf, text="Snabbast med Nvidia-kort. Faller tillbaka på processorn om det inte går.",
                  foreground="#666").grid(row=r, column=1, sticky="w", padx=(PAD, 0))
        r += 1
        ttk.Checkbutton(sf, text="Räta upp scenen automatiskt", variable=self.upright).grid(
            row=r, column=0, sticky="w", pady=(4, 0))
        ttk.Label(sf, text="Vänder scenen så att golvet blir golv (av: COLMAP:s egen orientering).",
                  foreground="#666").grid(row=r, column=1, sticky="w", padx=(PAD, 0), pady=(4, 0))
        r += 1

        adv = ttk.Frame(sf)
        adv.grid(row=r, column=0, columnspan=2, sticky="w", pady=(PAD, 0))
        ttk.Label(adv, text="Max bildstorlek:").pack(side="left")
        ttk.Combobox(adv, textvariable=self.max_size, width=6, state="readonly",
                     values=["1600", "2400", "3200", "4096"]).pack(side="left", padx=(4, 16))
        ttk.Label(adv, text="Använd var").pack(side="left")
        ttk.Spinbox(adv, from_=1, to=10, textvariable=self.step, width=3).pack(side="left", padx=4)
        ttk.Label(adv, text=":e bildruta").pack(side="left", padx=(0, 16))
        ttk.Label(adv, text="Matchningsöverlapp:").pack(side="left")
        ttk.Spinbox(adv, from_=5, to=50, textvariable=self.overlap, width=3).pack(side="left", padx=4)
        r += 1
        mp = ttk.Frame(sf)
        mp.grid(row=r, column=0, columnspan=2, sticky="w", pady=(PAD, 0))
        ttk.Label(mp, text="Rekonstruktion:").pack(side="left")
        ttk.Combobox(mp, textvariable=self.mapper, width=18, state="readonly",
                     values=list(MAPPERS.values())).pack(side="left", padx=(4, 8))
        ttk.Label(mp, text="Snabbast. COLMAP tar över om GLOMAP misslyckas.",
                  foreground="#666").pack(side="left")
        r += 1
        ttk.Checkbutton(sf, text="Gör om trackingen även för filmer som redan är klara",
                        variable=self.redo).grid(row=r, column=0, columnspan=2, sticky="w", pady=(4, 0))

        # Run
        rf = ttk.Frame(root)
        rf.grid(row=3, column=0, sticky="ew", pady=(PAD, 0))
        rf.columnconfigure(1, weight=1)
        self.btn_start = ttk.Button(rf, text="▶  Starta", command=self._start)
        self.btn_start.grid(row=0, column=0, rowspan=2, sticky="ns", ipadx=12)
        self.status = ttk.Label(rf, text="Lägg till en eller flera filmer och tryck Starta.")
        self.status.grid(row=0, column=1, sticky="w", padx=PAD)
        self.bar = ttk.Progressbar(rf, mode="determinate", maximum=1000)
        self.bar.grid(row=1, column=1, sticky="ew", padx=PAD)
        self.btn_cancel = ttk.Button(rf, text="Avbryt", command=self._cancel, state="disabled")
        self.btn_cancel.grid(row=0, column=2, rowspan=2, sticky="ns")
        self.activity = ttk.Label(rf, text="", foreground="#555")
        self.activity.grid(row=2, column=1, sticky="w", padx=PAD, pady=(2, 0))

        # Log
        lf = ttk.LabelFrame(root, text="Logg", padding=4)
        lf.grid(row=4, column=0, sticky="nsew", pady=(PAD, 0))
        self.log = ScrolledText(lf, height=12, state="disabled", wrap="word",
                                font=("Consolas", 9) if tools.IS_WINDOWS else ("Monospace", 9))
        self.log.pack(fill="both", expand=True)

        self._toggle_blender()

    # ------------------------------------------------------------ actions

    def _detect_blender(self):
        exe = tools.find_blender()
        if exe:
            self.after(0, lambda: self.blender_exe.get() or self.blender_exe.set(exe))

    def _toggle_blender(self):
        state = "normal" if self.make_blender.get() else "disabled"
        self.blender_entry.configure(state=state)
        self.blender_btn.configure(state=state)

    def _add_videos(self):
        patterns = tuple(f"*{e}" for e in sorted(VIDEO_EXTS))
        if not tools.IS_WINDOWS:  # Windows ignores case anyway
            patterns += tuple(p.upper() for p in patterns)
        initial = self.last_dir if os.path.isdir(self.last_dir) else str(Path.home())
        files = filedialog.askopenfilenames(
            parent=self, title="Välj filmer", initialdir=initial,
            filetypes=[("Filmer", patterns), ("Alla filer", "*.*")])
        if isinstance(files, str):  # some Tk builds return one string
            files = self.tk.splitlist(files)
        self._add_files(files)

    def _add_files(self, paths):
        added = 0
        for f in video_files_in(paths):
            if f not in (j.video for j in self.videos):
                self.videos.append(Job(f))
                self.video_list.insert("end", self._label(self.videos[-1]))
                added += 1
        if paths:
            first = os.path.normpath(paths[0])
            self.last_dir = first if os.path.isdir(first) else os.path.dirname(first)
        return added

    def _enable_drop(self):
        if not DND_FILES:
            return
        for w in (self, self.video_list):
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

    @staticmethod
    def _label(job: Job) -> str:
        if job.trimmed:
            return f"{job.video}    ✂ bildruta {job.start or 1}–{job.end or 'slut'}"
        return job.video

    def _trim(self):
        sel = self.video_list.curselection()
        if not sel:
            if len(self.videos) == 1:
                sel = (0,)
            else:
                messagebox.showinfo("COLMAP Tracker", "Markera filmen du vill trimma.")
                return
        i = sel[0]
        job = self.videos[i]
        if not os.path.isfile(job.video):
            messagebox.showerror("COLMAP Tracker", f"Filmen finns inte:\n{job.video}")
            return
        ffmpeg, ffprobe = tools.find_ffmpeg()
        if not ffmpeg:
            messagebox.showerror("COLMAP Tracker", "Hittar inte ffmpeg, kan inte visa filmen.")
            return
        dlg = TrimDialog(self, job, ffmpeg, ffprobe)
        self.wait_window(dlg)
        if dlg.result is not None:
            job.start, job.end = dlg.result
            self.video_list.delete(i)
            self.video_list.insert(i, self._label(job))
            self.video_list.selection_set(i)

    def _remove_videos(self):
        for i in reversed(self.video_list.curselection()):
            self.video_list.delete(i)
            del self.videos[i]

    def _clear_videos(self):
        self.video_list.delete(0, "end")
        self.videos.clear()

    def _pick_out(self):
        d = filedialog.askdirectory(title="Spara resultatet i", initialdir=self.out_dir.get() or str(Path.home()))
        if d:
            self.out_dir.set(os.path.normpath(d))

    def _pick_blender(self):
        f = filedialog.askopenfilename(
            title="Välj blender.exe",
            filetypes=[("Blender", "blender.exe" if tools.IS_WINDOWS else "*"), ("Alla filer", "*.*")])
        if f:
            if os.path.basename(f).lower() == "blender-launcher.exe":
                alt = os.path.join(os.path.dirname(f), "blender.exe")
                f = alt if os.path.isfile(alt) else f
            self.blender_exe.set(os.path.normpath(f))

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
            "last_video_dir": self.last_dir,
        })

    def _start(self):
        if not self.videos:
            messagebox.showinfo("COLMAP Tracker", "Lägg till minst en film först.")
            return
        try:
            opts = self._read_options()
        except (tk.TclError, ValueError):
            messagebox.showerror("COLMAP Tracker", "Kontrollera inställningarna, något värde är inte ett tal.")
            return
        if not opts.output_dir:
            messagebox.showinfo("COLMAP Tracker", "Välj en mapp att spara resultatet i.")
            return
        if not (opts.make_blender or opts.make_maya):
            messagebox.showinfo("COLMAP Tracker", "Välj minst en scen att skapa (Blender eller Maya).")
            return
        missing = [j.video for j in self.videos if not os.path.isfile(j.video)]
        if missing:
            messagebox.showerror("COLMAP Tracker", "Filmen finns inte längre:\n" + "\n".join(missing))
            return
        self._save_settings()
        self._clear_log()
        self._set_running(True)
        import time

        self._t0 = time.monotonic()
        self.pipeline = Pipeline(opts, lambda kind, **d: self.events.put((kind, d)))
        self.worker = threading.Thread(target=self.pipeline.run, args=([Job(j.video, j.start, j.end) for j in self.videos],), daemon=True)
        self.worker.start()

    def _cancel(self):
        if self.pipeline:
            self.status.configure(text="Avbryter …")
            self.pipeline.cancel()

    def _on_close(self):
        if self.worker and self.worker.is_alive():
            if not messagebox.askyesno("COLMAP Tracker", "Ett jobb körs. Vill du avbryta det och stänga?"):
                return
            self.pipeline.cancel()
        self._save_settings()
        self.destroy()

    def _set_running(self, running: bool):
        state = "disabled" if running else "normal"
        for w in (self.btn_start, self.btn_add, self.btn_trim, self.btn_remove, self.btn_clear):
            w.configure(state=state)
        self.btn_cancel.configure(state="normal" if running else "disabled")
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
        if self._t0 is not None and self._status_text:
            import time

            sec = int(time.monotonic() - self._t0)
            h, rem = divmod(sec, 3600)
            clock = f"{h}:{rem // 60:02d}:{rem % 60:02d}" if h else f"{rem // 60}:{rem % 60:02d}"
            self.status.configure(text=f"{self._status_text}   ⏱ {clock}")
        self.after(100, self._poll)

    def _update_activity(self):
        """Once a second: CPU use of the running tool and its latest message."""
        import time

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
            parts.append(f"Arbetar – processorn {cpu:.0f} %" if cpu >= 2 else f"Processorn {cpu:.0f} %")
        if p.last_line:
            line = p.last_line if len(p.last_line) <= 70 else p.last_line[:67] + "…"
            parts.append(f"senast: \"{line}\" ({fmt_age(quiet)} sedan)")
        text = "   ·   ".join(parts)
        warn = cpu is not None and cpu < 2 and quiet > 300
        if warn:
            text = f"⚠ Inget har hänt på {fmt_age(quiet)} och processorn vilar. Det kan ha fastnat: tryck Avbryt och försök igen."
        self.activity.configure(text=text, foreground="#b00" if warn else "#555")

    def _on_log(self, text):
        self._append_log(text)

    def _on_status(self, video, total, step, steps, name, text):
        self._step = (video, total, step, steps)
        self._status_text = f"Film {video} av {total}: {name}  –  steg {step + 1} av {steps}: {text}"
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
            self.status.configure(text="Avbrutet.")
            return
        self.bar["value"] = 1000 if ok else 0
        if failed:
            self.status.configure(text=f"Klar: {len(ok)} lyckades, {len(failed)} misslyckades.")
            messagebox.showwarning("COLMAP Tracker",
                                   f"{len(ok)} film(er) klara, {len(failed)} misslyckades.\nSe loggen för detaljer.")
        else:
            self.status.configure(text=f"Klar! {len(ok)} film(er) trackade.")
            self.bell()
            if messagebox.askyesno("COLMAP Tracker", "Klart! Vill du öppna mappen med resultatet?"):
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
            messagebox.showerror("COLMAP Tracker", f"Appen kunde inte starta.\nDetaljer: {path}")
        except Exception:
            pass
        raise


if __name__ == "__main__":
    main()
