"""Locate the bundled tools (COLMAP, FFmpeg, the Blender add-on) and Blender."""

from __future__ import annotations

import glob
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

IS_WINDOWS = os.name == "nt"
EXE = ".exe" if IS_WINDOWS else ""
NO_WINDOW = 0x08000000 if IS_WINDOWS else 0  # CREATE_NO_WINDOW


def app_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def tools_dir() -> Path:
    env = os.environ.get("COLMAP_TRACKER_TOOLS")
    if env:
        return Path(env)
    for name in ("tools", "vendor"):
        p = app_dir() / name
        if p.is_dir():
            return p
    return app_dir() / "tools"


def resource_path(name: str) -> Path:
    """A file shipped inside the app (PyInstaller puts it in sys._MEIPASS)."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    p = base / name
    if not p.exists():
        p = Path(__file__).resolve().parent / name
    return p


def settings_path() -> Path:
    from . import APP_NAME

    base = Path(os.environ.get("APPDATA") or os.path.join(Path.home(), ".config"))
    p = base / APP_NAME / "settings.json"
    old = base / "COLMAP Tracker" / "settings.json"  # the app's name before 1.2.1
    if not p.exists() and old.is_file():
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(old.read_bytes())
        except OSError:
            return old
    return p


def load_settings() -> dict:
    try:
        return json.loads(settings_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_settings(data: dict) -> None:
    p = settings_path()
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


def _first_existing(patterns: list[str]) -> str | None:
    for pat in patterns:
        hits = sorted(glob.glob(pat, recursive=True))
        if hits:
            return hits[0]
    return None


# ------------------------------------------------------------ COLMAP


class Colmap:
    """A COLMAP build plus the environment it needs to run."""

    def __init__(self, exe: str, cuda: bool | None = None):
        self.exe = exe
        self.cuda = cuda
        self.env = os.environ.copy()
        bin_dir = Path(exe).parent
        root = bin_dir.parent if bin_dir.name.lower() == "bin" else bin_dir
        extra = [str(bin_dir), str(root / "lib"), str(root)]
        self.env["PATH"] = os.pathsep.join(extra + [self.env.get("PATH", "")])
        if (root / "lib").is_dir():
            self.env["QT_PLUGIN_PATH"] = str(root / "lib")
        self._help: dict[str, str] = {}

    def run_ok(self) -> bool:
        try:
            r = subprocess.run([self.exe, "help"], capture_output=True, env=self.env,
                               creationflags=NO_WINDOW, timeout=60)
            return r.returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            return False

    def help_text(self, command: str) -> str:
        if command not in self._help:
            try:
                r = subprocess.run([self.exe, command, "-h"], capture_output=True, env=self.env,
                                   creationflags=NO_WINDOW, timeout=60)
                self._help[command] = (r.stdout + r.stderr).decode("utf-8", "replace")
            except (OSError, subprocess.TimeoutExpired):
                self._help[command] = ""
        return self._help[command]

    def has_command(self, command: str) -> bool:
        if "__commands__" not in self._help:
            try:
                r = subprocess.run([self.exe, "help"], capture_output=True, env=self.env,
                                   creationflags=NO_WINDOW, timeout=60)
                self._help["__commands__"] = (r.stdout + r.stderr).decode("utf-8", "replace")
            except (OSError, subprocess.TimeoutExpired):
                self._help["__commands__"] = ""
        return re.search(rf"\b{re.escape(command)}\b", self._help["__commands__"]) is not None

    def quiet(self, command: str) -> list[str]:
        """Plain log lines on stderr (COLMAP 4 adds colours and log files by default)."""
        text = self.help_text(command)
        out = []
        if "--log_color" in text:
            out += ["--log_color", "0"]
        if "--log_target" in text:
            out += ["--log_target", "stderr"]
        return out

    def option(self, command: str, *names: str) -> str:
        """First option name the build knows (names changed between versions)."""
        text = self.help_text(command)
        for n in names:
            if f"--{n}" in text:
                return n
        return names[0]


def _find_build(name: str, label: str, log) -> Colmap | None:
    """A working build of colmap / glomap: CUDA first, then without CUDA."""
    base = tools_dir() / name
    candidates: list[tuple[str, bool | None]] = []
    for sub, cuda in (("cuda", True), ("nocuda", False), ("", None)):
        d = base / sub if sub else base
        exe = _first_existing([str(d / f"bin/{name}{EXE}"), str(d / f"{name}{EXE}"),
                               str(d / f"*/bin/{name}{EXE}"), str(d / f"*/{name}{EXE}")])
        if exe:
            candidates.append((exe, cuda))
    on_path = shutil.which(name)
    if on_path:
        candidates.append((on_path, None))
    for exe, cuda in candidates:
        c = Colmap(exe, cuda)
        if c.run_ok():
            return c
        log(f"   {label} in {exe} would not start, trying the next one.")
    return None


def find_colmap(log=print) -> Colmap | None:
    return _find_build("colmap", "COLMAP", log)


def find_glomap(log=print) -> Colmap | None:
    return _find_build("glomap", "GLOMAP", log)


# ------------------------------------------------------------ FFmpeg


def find_ffmpeg() -> tuple[str | None, str | None]:
    d = tools_dir() / "ffmpeg"
    ff = _first_existing([str(d / f"ffmpeg{EXE}"), str(d / f"bin/ffmpeg{EXE}"), str(d / f"**/ffmpeg{EXE}")])
    fp = _first_existing([str(d / f"ffprobe{EXE}"), str(d / f"bin/ffprobe{EXE}"), str(d / f"**/ffprobe{EXE}")])
    return ff or shutil.which("ffmpeg"), fp or shutil.which("ffprobe")


# ------------------------------------------------------------ Blender


def blender_addon_dir() -> Path | None:
    """Folder that contains the photogrammetry_importer package."""
    for p in (tools_dir() / "blender_addon", app_dir() / "vendor" / "blender_addon"):
        if (p / "photogrammetry_importer" / "__init__.py").is_file():
            return p
    return None


def _version_key(path: str) -> tuple:
    nums = re.findall(r"(\d+)\.(\d+)", path)
    return tuple(int(x) for x in nums[-1]) if nums else (0, 0)


def find_blender() -> str | None:
    """Best guess at an installed Blender (blender.exe, not the launcher)."""
    found: list[str] = []
    if IS_WINDOWS:
        try:
            import winreg

            for root, key in ((winreg.HKEY_CLASSES_ROOT, r"blendfile\shell\open\command"),
                              (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Classes\blendfile\shell\open\command")):
                try:
                    with winreg.OpenKey(root, key) as k:
                        cmd = winreg.QueryValue(k, None)
                    m = re.match(r'\s*"([^"]+)"|\s*(\S+)', cmd)
                    exe = m.group(1) or m.group(2)
                    cand = os.path.join(os.path.dirname(exe), "blender.exe")
                    if os.path.isfile(cand):
                        found.append(cand)
                except OSError:
                    pass
        except ImportError:
            pass
        for env in ("ProgramFiles", "ProgramFiles(x86)", "ProgramW6432"):
            base = os.environ.get(env)
            if base:
                found += glob.glob(os.path.join(base, "Blender Foundation", "*", "blender.exe"))
                found += glob.glob(os.path.join(base, "Steam", "steamapps", "common", "Blender", "blender.exe"))
    else:
        found += [p for p in (shutil.which("blender"),) if p]
        found += glob.glob("/Applications/Blender*.app/Contents/MacOS/Blender")
    found = [f for f in dict.fromkeys(found) if os.path.isfile(f)]
    if not found:
        return None
    return sorted(found, key=_version_key)[-1]


def blender_version(exe: str) -> str | None:
    try:
        r = subprocess.run([exe, "-b", "--factory-startup", "--version"], capture_output=True,
                           creationflags=NO_WINDOW, timeout=120)
        m = re.search(rb"Blender (\d+\.\d+(?:\.\d+)?)", r.stdout)
        return m.group(1).decode() if m else None
    except (OSError, subprocess.TimeoutExpired):
        return None
