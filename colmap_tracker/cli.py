"""Command-line use (mostly for testing): python -m colmap_tracker.cli VIDEO... -o OUT"""

import argparse
import sys

from .pipeline import Job, Options, Pipeline


def main(argv=None):
    p = argparse.ArgumentParser(prog="colmap_tracker")
    p.add_argument("videos", nargs="+")
    p.add_argument("-o", "--output", required=True)
    p.add_argument("--cpu", action="store_true", help="do not use the GPU")
    p.add_argument("--max-image-size", type=int, default=4096)
    p.add_argument("--step", type=int, default=1, help="use every Nth frame")
    p.add_argument("--overlap", type=int, default=15)
    p.add_argument("--no-blender", action="store_true")
    p.add_argument("--blender", default="", help="path to blender.exe")
    p.add_argument("--no-maya", action="store_true")
    p.add_argument("--no-upright", action="store_true")
    p.add_argument("--no-ground", action="store_true", help="no ground plane / shadow catcher")
    p.add_argument("--mesh", action="store_true", help="also make a rough textured reference mesh")
    p.add_argument("--redo", action="store_true")
    p.add_argument("--mapper", choices=["glomap", "colmap"], default="glomap")
    p.add_argument("--start", type=int, default=None, help="first frame to use (1-based)")
    p.add_argument("--end", type=int, default=None, help="last frame to use")
    p.add_argument("--log", default="", help="also write the log to this file")
    a = p.parse_args(argv)
    # The Windows app has no console: print() would fail, so write to --log.
    out = sys.stdout
    logfh = open(a.log, "w", encoding="utf-8") if a.log else None
    opts = Options(output_dir=a.output, use_gpu=not a.cpu, max_image_size=a.max_image_size,
                   frame_step=a.step, overlap=a.overlap, make_blender=not a.no_blender,
                   blender_exe=a.blender, make_maya=not a.no_maya, upright=not a.no_upright, redo=a.redo, mapper=a.mapper,
                   make_ground=not a.no_ground, make_mesh=a.mesh)
    result = {}

    def emit(kind, **d):
        if kind == "log":
            for fh in (out, logfh):
                if fh:
                    fh.write(d["text"] + "\n")
                    fh.flush()
        elif kind == "finished":
            result.update(d)

    Pipeline(opts, emit).run([Job(v, a.start, a.end) for v in a.videos])
    return 0 if result.get("ok") and not result.get("failed") else 1


if __name__ == "__main__":
    sys.exit(main())
