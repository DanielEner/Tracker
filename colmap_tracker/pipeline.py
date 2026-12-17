"""The tracking pipeline: video -> frames -> COLMAP -> Blender / Maya scenes.

Follows polyfjord's batch_reconstruct.bat (frame extraction, SIFT features,
sequential matching, mapper) and adds the scene export at the end.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

from . import ply, tools
from .colmap_model import count_images, find_ground_plane, ground_corners, read_images, read_model, scene_transform
from .maya_export import write_maya_scene

VIDEO_EXTS = {".mp4", ".mov", ".m4v", ".avi", ".mkv", ".mxf", ".webm", ".mts", ".m2ts", ".wmv", ".mpg", ".mpeg"}
FRAME_PATTERN = "frame.%06d.jpg"
GLOG_PREFIX = re.compile(r"^[IWEF]\d{8} [\d:.]+\s+\d+ [^\]]+\] ")
STEPS = ["Extracting frames", "Finding features", "Matching", "Solving the camera", "Building scenes"]


@dataclass
class Options:
    output_dir: str
    use_gpu: bool = True
    max_image_size: int = 4096
    frame_step: int = 1
    overlap: int = 15
    make_blender: bool = True
    blender_exe: str = ""
    make_maya: bool = True
    upright: bool = True
    redo: bool = False
    mapper: str = "glomap"  # "glomap" (global, fast) or "colmap" (incremental)
    make_ground: bool = True  # ground plane as a shadow catcher
    make_mesh: bool = False  # rough textured mesh from the sparse points (COLMAP 4)
    mesh_images: int = 80  # frames used to texture the mesh


@dataclass
class Job:
    """One video, optionally trimmed to frames start..end (1-based, inclusive)."""

    video: str
    start: int | None = None
    end: int | None = None

    @property
    def trimmed(self) -> bool:
        return bool((self.start and self.start > 1) or self.end)

    def trim_key(self) -> str:
        return f"{self.start or 1}-{self.end or 'end'}"


class Cancelled(Exception):
    pass


class StepFailed(Exception):
    pass


def probe_video(ffprobe: str | None, video: str) -> tuple[float, int]:
    """Frame rate and (approximate) frame count of a video."""
    if not ffprobe:
        return 24.0, 0
    try:
        r = subprocess.run(
            [ffprobe, "-v", "error", "-select_streams", "v:0", "-show_entries",
             "stream=avg_frame_rate,r_frame_rate,nb_frames:format=duration", "-of", "default=nw=1", video],
            capture_output=True, creationflags=tools.NO_WINDOW, timeout=120,
        )
        info = dict(line.split("=", 1) for line in r.stdout.decode("utf-8", "replace").splitlines() if "=" in line)
    except (OSError, subprocess.TimeoutExpired):
        return 24.0, 0

    def rate(s):
        try:
            f = Fraction(s)
            return float(f) if 0 < f < 1000 else None
        except (ValueError, ZeroDivisionError):
            return None

    fps = rate(info.get("avg_frame_rate", "")) or rate(info.get("r_frame_rate", "")) or 24.0
    try:
        frames = int(info.get("nb_frames", "0"))
    except ValueError:
        frames = 0
    if frames <= 0:
        try:
            frames = int(float(info.get("duration", "0")) * fps)
        except ValueError:
            frames = 0
    return fps, frames


def blender_fps(fps: float) -> tuple[int, float]:
    """Blender stores a frame rate as fps / fps_base (29.97 = 30 / 1.001)."""
    ntsc = round(fps * 1.001)
    if abs(ntsc / 1.001 - fps) < 0.005 and abs(round(fps) - fps) > 0.005:
        return ntsc, 1.001
    whole = max(1, round(fps))
    return whole, whole / fps


class Pipeline:
    def __init__(self, opts: Options, emit):
        self.o = opts
        self.emit = emit
        self._cancel = threading.Event()
        self._proc: subprocess.Popen | None = None
        # Read by the window to show that work is going on.
        self.last_line = ""
        self.last_line_time = 0.0
        self._logfile = None

    # ------------------------------------------------------------ helpers

    def log(self, text: str):
        self.emit("log", text=text)
        if self._logfile:
            self._logfile.write(text + "\n")
            self._logfile.flush()

    def current_pid(self) -> int | None:
        p = self._proc
        return p.pid if p and p.poll() is None else None

    def cancel(self):
        self._cancel.set()
        p = self._proc
        if p and p.poll() is None:
            try:
                p.kill()
            except OSError:
                pass

    def _check(self):
        if self._cancel.is_set():
            raise Cancelled()

    def _run(self, cmd: list[str], cwd: str | None = None, env=None, on_line=None, show=None) -> int:
        """Run a tool, write everything to the log file, show selected lines."""
        self._check()
        if self._logfile:
            self._logfile.write("> " + " ".join(f'"{c}"' if " " in c else c for c in cmd) + "\n")
        self.last_line, self.last_line_time = "", time.time()
        self._proc = subprocess.Popen(
            cmd, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL, creationflags=tools.NO_WINDOW,
        )
        tail: list[str] = []
        for raw in iter(self._proc.stdout.readline, b""):
            line = raw.decode("utf-8", "replace").rstrip()
            if not line:
                continue
            if self._logfile:
                self._logfile.write(line + "\n")
            tail = (tail + [line])[-25:]
            self.last_line = GLOG_PREFIX.sub("", line).strip()
            self.last_line_time = time.time()
            if on_line:
                on_line(line)
            if show and show(line):
                self.emit("log", text="      " + GLOG_PREFIX.sub("", line)[-200:])
        code = self._proc.wait()
        self._proc = None
        if self._logfile:
            self._logfile.flush()
        self._check()
        if code != 0:
            self.emit("log", text="      Last lines from the tool:")
            for t in tail[-8:]:
                self.emit("log", text="        " + GLOG_PREFIX.sub("", t)[-200:])
        return code

    def _status(self, n: int, total: int, step: int, name: str, text: str = ""):
        self.emit("status", video=n, total=total, step=step, steps=len(STEPS), name=name, text=text or STEPS[step])

    def _progress(self, frac: float | None):
        self.emit("progress", value=frac)

    # ------------------------------------------------------------ run

    def run(self, jobs: list):
        jobs = [j if isinstance(j, Job) else Job(j) for j in jobs]
        videos = [j.video for j in jobs]
        ok, failed = [], []
        try:
            self.log("Looking for tools …")
            self.ffmpeg, self.ffprobe = tools.find_ffmpeg()
            if not self.ffmpeg:
                raise StepFailed("FFmpeg not found.")
            self.colmap = tools.find_colmap(self.log)
            if not self.colmap:
                raise StepFailed("No working COLMAP found.")
            kind = {True: " (CUDA)", False: " (no CUDA)", None: ""}[self.colmap.cuda]
            self.log(f"   COLMAP{kind}: {self.colmap.exe}")
            self.log(f"   FFmpeg: {self.ffmpeg}")
            self.glomap = None  # (tool, command, gpu option names) for global reconstruction
            if self.o.mapper == "glomap":
                if self.colmap.has_command("global_mapper"):  # COLMAP 4: GLOMAP is built in
                    self.glomap = (self.colmap, "global_mapper",
                                   ["GlobalMapper.gp_use_gpu", "GlobalMapper.ba_ceres_use_gpu"])
                    self.log("   Global reconstruction: COLMAP global_mapper (GLOMAP)")
                else:
                    g = tools.find_glomap(self.log)
                    if g:
                        self.glomap = (g, "mapper", ["GlobalPositioning.use_gpu", "BundleAdjustment.use_gpu"])
                        self.log(f"   GLOMAP: {g.exe}")
                    else:
                        self.log("   GLOMAP not found, using COLMAP's incremental mapper instead.")
            if self.o.make_blender:
                self._prepare_blender()
            os.makedirs(self.o.output_dir, exist_ok=True)

            names = self._scene_names(videos)
            for i, (job, name) in enumerate(zip(jobs, names), start=1):
                video = job.video
                self._check()
                self.log("")
                trim = f"  (frames {job.start or 1}–{job.end or 'end'})" if job.trimmed else ""
                self.log(f"[{i}/{len(videos)}] {os.path.basename(video)}{trim}")
                try:
                    results = self._process(job, name, i, len(videos))
                    ok.append((video, results))
                except StepFailed as e:
                    self.log(f"   ✖ {e}")
                    failed.append((video, str(e)))
                finally:
                    if self._logfile:
                        self._logfile.close()
                        self._logfile = None
        except Cancelled:
            self.log("")
            self.log("Cancelled.")
            self.emit("finished", ok=ok, failed=failed, cancelled=True)
            return
        except StepFailed as e:
            self.log(f"✖ {e}")
            failed.append(("", str(e)))
        except Exception as e:  # keep the window alive on unexpected errors
            import traceback

            self.log("✖ Unexpected error: " + "".join(traceback.format_exception_only(type(e), e)).strip())
            self.log(traceback.format_exc())
            failed.append(("", str(e)))
        self.emit("finished", ok=ok, failed=failed, cancelled=False)

    def _scene_names(self, videos: list[str]) -> list[str]:
        names, seen = [], {}
        for v in videos:
            base = re.sub(r'[<>:"/\\|?*]', "_", Path(v).stem).strip() or "video"
            n = seen.get(base.lower(), 0)
            seen[base.lower()] = n + 1
            names.append(base if n == 0 else f"{base}_{n + 1}")
        return names

    def _prepare_blender(self):
        exe = self.o.blender_exe or tools.find_blender()
        if not exe or not os.path.isfile(exe):
            raise StepFailed("Blender not found. Choose blender.exe on the Scenes tab, "
                             "or untick the Blender scene.")
        self.blender = exe
        self.addon_dir = tools.blender_addon_dir()
        if not self.addon_dir:
            raise StepFailed("The Blender add-on (Photogrammetry Importer) is missing from the app.")
        ver = tools.blender_version(exe)
        self.log(f"   Blender {ver or '(unknown version)'}: {exe}")

    # ------------------------------------------------------------ one video

    def _process(self, job: Job, name: str, n: int, total: int) -> list[str]:
        video = job.video
        scene = Path(self.o.output_dir) / name
        images = scene / "images"
        sparse = scene / "sparse"
        db = scene / "database.db"
        trim_file = scene / "trim.txt"
        old_trim = trim_file.read_text(encoding="utf-8").strip() if trim_file.is_file() else "1-end"

        model_dir = None if self.o.redo else self._best_model(sparse)
        if model_dir and old_trim != job.trim_key():
            self.log("   The trim has changed, tracking again.")
            model_dir = None
        if model_dir and len(list(images.glob("frame.*.jpg"))) > 0:
            self.log("   ↻ Already tracked, only rebuilding the scenes.")
            scene.mkdir(parents=True, exist_ok=True)
            self._logfile = open(scene / "tracker.log", "a", encoding="utf-8")
        else:
            for p in (images, sparse):
                shutil.rmtree(p, ignore_errors=True)
            for p in (db, scene / "image_list.txt", trim_file):
                if p.exists():
                    p.unlink()
            images.mkdir(parents=True, exist_ok=True)
            sparse.mkdir(parents=True, exist_ok=True)
            self._logfile = open(scene / "tracker.log", "w", encoding="utf-8")
            self._logfile.write(f"Video: {video}\n")
            self._extract_frames(job, images, n, total)
            trim_file.write_text(job.trim_key() + "\n", encoding="utf-8")
            self._colmap(scene, n, total)
            model_dir = self._best_model(sparse)
            if not model_dir:
                raise StepFailed("COLMAP could not solve the camera. Try footage with more "
                                 "sideways movement and more detail in the picture.")

        return self._export(video, name, scene, images, model_dir, n, total)

    def _extract_frames(self, job: Job, images: Path, n: int, total: int):
        video = job.video
        self._status(n, total, 0, Path(video).name)
        fps, nframes = probe_video(self.ffprobe, video)
        start = max(1, job.start or 1)
        end = job.end
        if end and nframes:
            end = min(end, nframes)
        trim_args: list[str] = []
        if job.trimmed:
            # Exact frames by decode index; files keep the original frame numbers.
            last = f"{end - 1}" if end else "1e9"
            trim_args = ["-vf", f"select=between(n\\,{start - 1}\\,{last})"]
            if end:
                trim_args += ["-frames:v", str(end - start + 1)]
            nframes = (end or nframes) - start + 1 if (end or nframes) else 0
            self.log(f"   [1/5] Extracting frames {start}–{end or 'end'} ({fps:.3f} fps) …")
        else:
            self.log(f"   [1/5] Extracting frames ({fps:.3f} fps, about {nframes} frames) …")
        self._progress(0.0 if nframes else None)

        def on_line(line):
            if line.startswith("frame=") and nframes:
                try:
                    self._progress(min(1.0, int(line[6:]) / nframes))
                except ValueError:
                    pass

        code = self._run(
            [self.ffmpeg, "-hide_banner", "-nostdin", "-loglevel", "error", "-progress", "pipe:1", "-nostats",
             "-i", video, *trim_args, "-fps_mode", "passthrough", "-qscale:v", "2",
             "-start_number", str(start), str(images / FRAME_PATTERN)],
            on_line=on_line, show=lambda l: "error" in l.lower(),
        )
        count = len(list(images.glob("frame.*.jpg")))
        if code != 0 or count == 0:
            raise StepFailed("FFmpeg could not extract any frames.")
        self.log(f"      ✔ {count} frames")

    def _colmap(self, scene: Path, n: int, total: int):
        c = self.colmap
        cwd = str(scene)  # relative paths keep COLMAP away from non-ASCII folder names
        frames = sorted(p.name for p in (scene / "images").glob("frame.*.jpg"))
        step = max(1, self.o.frame_step)
        used = frames[::step]
        if frames and used[-1] != frames[-1]:
            used.append(frames[-1])
        (scene / "image_list.txt").write_text("\n".join(used) + "\n", encoding="utf-8")
        nimg = len(used)
        if step > 1:
            self.log(f"      Using 1 frame in {step} ({nimg} frames).")

        counter = re.compile(r"\[(\d+)/(\d+)")

        def count_progress(line):
            m = counter.search(line)
            if m and int(m.group(2)):
                self._progress(int(m.group(1)) / int(m.group(2)))

        important = re.compile(r"\berror\b|exception", re.I)
        show = important.search

        # ---- 2) features
        self._status(n, total, 1, scene.name)
        self._progress(0.0)
        gpu = self.o.use_gpu
        for attempt in (1, 2):
            self.log(f"   [2/5] Finding features in the frames ({'GPU' if gpu else 'CPU'}) …")
            cmd = [c.exe, "feature_extractor", *c.quiet("feature_extractor"),
                   "--database_path", "database.db",
                   "--image_path", "images",
                   "--image_list_path", "image_list.txt",
                   "--ImageReader.single_camera", "1",
                   f"--{c.option('feature_extractor', 'SiftExtraction.use_gpu', 'FeatureExtraction.use_gpu')}",
                   "1" if gpu else "0",
                   f"--{c.option('feature_extractor', 'SiftExtraction.max_image_size', 'FeatureExtraction.max_image_size')}",
                   str(self.o.max_image_size)]
            code = self._run(cmd, cwd=cwd, env=c.env, on_line=count_progress, show=show)
            if code == 0:
                break
            if gpu and attempt == 1:
                self.log("      The GPU did not work, using the CPU instead (slower).")
                gpu = False
                if (scene / "database.db").exists():
                    (scene / "database.db").unlink()
                continue
            raise StepFailed("COLMAP feature_extractor failed.")

        # ---- 3) matching
        self._status(n, total, 2, scene.name)
        self._progress(0.0)
        self.log("   [3/5] Matching features between frames …")
        cmd = [c.exe, "sequential_matcher", *c.quiet("sequential_matcher"),
               "--database_path", "database.db",
               "--SequentialMatching.overlap", str(self.o.overlap),
               f"--{c.option('sequential_matcher', 'SiftMatching.use_gpu', 'FeatureMatching.use_gpu')}",
               "1" if gpu else "0"]
        if self._run(cmd, cwd=cwd, env=c.env, on_line=count_progress, show=show) != 0:
            raise StepFailed("COLMAP sequential_matcher failed.")

        # ---- 4) mapper
        self._status(n, total, 3, scene.name)
        done = self.glomap is not None and self._glomap(scene, gpu, n, total, show)
        if not done:
            self._status(n, total, 3, scene.name)
            self._progress(0.0)
            self.log("   [4/5] Solving the camera (COLMAP, can take long for long shots) …")
            registered = re.compile(r"Registering image #\d+ \((\d+)\)")

            def mapper_progress(line):
                m = registered.search(line)
                if m:
                    k = int(m.group(1))
                    self._progress(min(1.0, k / max(1, nimg)))
                    self._status(n, total, 3, scene.name, f"{STEPS[3]} – {k} of {nimg} frames done")

            cmd = [c.exe, "mapper", *c.quiet("mapper"),
                   "--database_path", "database.db",
                   "--image_path", "images",
                   "--output_path", "sparse"]
            if self._run(cmd, cwd=cwd, env=c.env, on_line=mapper_progress, show=show) != 0:
                raise StepFailed("COLMAP mapper failed.")

        self._convert_models(scene)

        best = self._best_model(scene / "sparse")
        if best:
            got = count_images(str(best))
            self.log(f"      ✔ {got} of {nimg} frames tracked")
            if got < 0.8 * nimg:
                self.log("      ⚠ Some frames could not be tracked. The camera is interpolated there, "
                         "check the result.")

    def _glomap(self, scene: Path, gpu: bool, n: int, total: int, show) -> bool:
        """Global reconstruction with GLOMAP. False: use COLMAP's mapper instead."""
        g, command, gpu_flags = self.glomap
        stages = {
            "preprocessing": "preparing",
            "view graph calibration": "calibrating",
            "relative pose estimation": "relative poses",
            "rotation averaging": "rotations",
            "track establishment": "tracks",
            "global positioning": "positions",
            "bundle adjustment": "refining",
            "iterative bundle adjustment": "refining",
            "retriangulation": "retriangulating",
            "iterative retriangulation and refinement": "retriangulating",
            "postprocessing": "finishing",
        }
        order = list(dict.fromkeys(stages.values()))
        running = re.compile(r"Running (.+?)(?: \.\.\.)?\s*=*\s*$")

        def on_line(line):
            m = running.search(line)
            if m and m.group(1) in stages:
                i = order.index(stages[m.group(1)])
                self._progress(i / len(order))
                self._status(n, total, 3, scene.name, f"{STEPS[3]} (GLOMAP: {stages[m.group(1)]})")

        attempts = [gpu, False] if (g.cuda is not False and gpu) else [False]
        for use_gpu in attempts:
            self.log(f"   [4/5] Solving the camera (GLOMAP{', GPU' if use_gpu else ''}) …")
            self._progress(0.0)
            sparse = scene / "sparse"
            shutil.rmtree(sparse, ignore_errors=True)
            sparse.mkdir()
            cmd = [g.exe, command, *g.quiet(command),
                   "--database_path", "database.db",
                   "--image_path", "images",
                   "--output_path", "sparse"]
            if g.cuda is not False:
                flag = "1" if use_gpu else "0"
                for name in gpu_flags:
                    if f"--{name}" in g.help_text(command):
                        cmd += [f"--{name}", flag]
            code = self._run(cmd, cwd=str(scene), env=g.env, on_line=on_line, show=show)
            if code == 0 and self._best_model(sparse) is None:
                self._convert_models(scene)
            if code == 0 and self._has_model(sparse):
                return True
            if use_gpu:
                self.log("      GLOMAP on the GPU failed, trying without.")
        self.log("      GLOMAP failed, using COLMAP's incremental mapper instead (slower).")
        shutil.rmtree(scene / "sparse", ignore_errors=True)
        (scene / "sparse").mkdir()
        return False

    @staticmethod
    def _has_model(sparse: Path) -> bool:
        return any(sub.is_dir() and sub.name.isdigit() and
                   ((sub / "images.bin").is_file() or (sub / "images.txt").is_file())
                   for sub in sparse.iterdir()) if sparse.is_dir() else False

    def _convert_models(self, scene: Path):
        c = self.colmap
        for sub in sorted((scene / "sparse").iterdir()):
            if sub.is_dir() and sub.name.isdigit() and not (sub / "images.txt").is_file():
                self._run([c.exe, "model_converter", *c.quiet("model_converter"), "--input_path", str(Path("sparse") / sub.name),
                           "--output_path", str(Path("sparse") / sub.name), "--output_type", "TXT"],
                          cwd=str(scene), env=c.env)

    @staticmethod
    def _best_model(sparse: Path) -> Path | None:
        best, best_n = None, 0
        if not sparse.is_dir():
            return None
        for sub in sparse.iterdir():
            if sub.is_dir() and sub.name.isdigit():
                n = count_images(str(sub))
                if n > best_n:
                    best, best_n = sub, n
        return best

    # ------------------------------------------------------------ scenes

    def _make_mesh(self, scene: Path, model_dir: Path, n: int, total: int) -> Path | None:
        """Rough textured mesh: Delaunay mesh of the sparse points, textured from the frames.

        Returns the textured PLY (texture.png next to it), or None. Never fatal."""
        c = self.colmap
        needed = ("image_deleter", "image_undistorter", "delaunay_mesher", "mesh_texturer")
        if not all(c.has_command(cmd) for cmd in needed):
            self.log("      The mesh needs COLMAP 4, skipping it.")
            return None
        self._status(n, total, 4, scene.name, "Building the mesh")
        self.log("      Building a textured mesh …")
        out = scene / "mesh"
        work = out / "work"
        shutil.rmtree(out, ignore_errors=True)
        work.mkdir(parents=True)
        rel_model = os.path.relpath(model_dir, scene)
        names = [im.name for im in read_images(str(model_dir / "images.txt"))]
        k = max(1, self.o.mesh_images)
        keep = {names[round(i * (len(names) - 1) / max(1, k - 1))] for i in range(min(k, len(names)))}
        drop = [nm for nm in names if nm not in keep]
        cwd = str(scene)
        steps = []
        if drop:
            (work / "delete.txt").write_text("\n".join(drop) + "\n", encoding="utf-8")
            (work / "model").mkdir()
            steps.append(["image_deleter", "--input_path", rel_model, "--output_path", "mesh/work/model",
                          "--image_names_path", "mesh/work/delete.txt"])
            tex_model = "mesh/work/model"
        else:
            tex_model = rel_model
        steps += [
            ["image_undistorter", "--image_path", "images", "--input_path", tex_model,
             "--output_path", "mesh/work/dense", "--max_image_size", "2000"],
            ["delaunay_mesher", "--input_path", rel_model, "--input_type", "sparse",
             "--output_path", "mesh/work/mesh.ply"],
            ["mesh_texturer", "--workspace_path", "mesh/work/dense", "--input_path", "mesh/work/mesh.ply",
             "--output_path", "mesh"],
        ]
        for i, step in enumerate(steps):
            self._progress(i / len(steps))
            if self._run([c.exe, step[0], *c.quiet(step[0]), *step[1:]], cwd=cwd, env=c.env) != 0:
                self.log(f"      ⚠ Could not build the mesh ({step[0]} failed), continuing without it.")
                shutil.rmtree(out, ignore_errors=True)
                return None
        shutil.rmtree(work, ignore_errors=True)
        ply = out / "mesh.ply"
        if not ply.is_file():
            self.log("      ⚠ Could not build the mesh, continuing without it.")
            return None
        self.log(f"      ✔ Mesh: {ply}")
        return ply

    def _export(self, video, name, scene: Path, images: Path, model_dir: Path, n, total) -> list[str]:
        self._status(n, total, 4, scene.name)
        self._progress(None)
        self.log("   [5/5] Building scenes …")
        fps, _ = probe_video(self.ffprobe, video) if os.path.isfile(video) else (24.0, 0)
        frame_files = sorted(images.glob("frame.*.jpg"))
        frame_nums = [int(p.name.split(".")[1]) for p in frame_files]
        first, last = (min(frame_nums), max(frame_nums)) if frame_nums else (1, 1)
        model = read_model(str(model_dir))
        out: list[str] = []
        errors: list[str] = []
        mesh = self._make_mesh(scene, model_dir, n, total) if self.o.make_mesh else None
        self._status(n, total, 4, scene.name)
        self._progress(None)
        ground = None
        if self.o.make_ground:
            ground = find_ground_plane(model)
            if ground:
                self.log(f"      ✔ Ground plane found ({ground.inliers} points)")
            else:
                self.log("      No clear ground plane found, building the scene without one.")
        mesh_verts = None
        if mesh:
            try:
                mesh_verts = ply.read_textured_ply(str(mesh))
            except Exception as e:
                self.log(f"      ⚠ Could not read the mesh: {e}")
        texture = mesh.parent / "texture.png" if mesh else None
        texture = str(texture) if texture and texture.is_file() else None

        if self.o.make_maya:
            try:
                path = write_maya_scene(model, str(scene / f"{name}.ma"), str(images), frame_files[0].name,
                                        fps, first, last, upright=self.o.upright, log=self.log, ground=ground)
                self.log(f"      ✔ Maya: {path}")
                out.append(path)
                if mesh_verts:
                    rot, off = scene_transform(model.images, "Y", self.o.upright, ground)
                    obj = scene / f"{name}_mesh_maya.obj"
                    ply.write_obj(str(obj), *mesh_verts, texture, transform=rot, offset=off)
                    self.log(f"      ✔ Mesh for Maya (File → Import): {obj}")
            except Exception as e:
                errors.append(f"Maya scene: {e}")
                self.log(f"      ✖ The Maya scene failed: {e}")

        if self.o.make_blender:
            self._check()
            rot, off = scene_transform(model.images, "Z", self.o.upright, ground)
            matrix = ",".join(f"{v:.9g}" for v in [*rot[0], *rot[1], *rot[2], *off])
            bfps, bbase = blender_fps(fps)
            path = scene / f"{name}.blend"
            script = str(tools.resource_path("blender_scene.py"))
            cmd = [self.blender, "-b", "--factory-startup", "--python-exit-code", "1", "--python", script, "--",
                   "--model", str(model_dir), "--images", str(images), "--out", str(path),
                   "--addon-parent", str(self.addon_dir), "--fps", str(bfps), "--fps-base", f"{bbase:.9g}",
                   "--first", str(first), "--last", str(last)]
            cmd.append(f"--matrix={matrix}")  # "=": the value may start with a minus sign
            if ground:
                cmd.append("--ground=" + ",".join(f"{v:.9g}" for c in ground_corners(ground, rot[0]) for v in c))
            if mesh_verts:
                obj = scene / "mesh" / "mesh_colmap.obj"
                ply.write_obj(str(obj), *mesh_verts, texture)
                cmd += ["--mesh", str(obj)]
            t0 = time.time()
            code = self._run(cmd, show=lambda l: "Error" in l or "Traceback" in l)
            if code == 0 and path.is_file():
                self.log(f"      ✔ Blender: {path}  ({time.time() - t0:.0f} s)")
                out.append(str(path))
            else:
                errors.append("Blender scene")
                self.log("      ✖ The Blender scene failed (see tracker.log in the scene folder).")

        if errors and not out:
            raise StepFailed("No scenes could be built: " + ", ".join(errors))
        self._progress(1.0)
        self.log(f"   ✔ Done: {scene}")
        return out
