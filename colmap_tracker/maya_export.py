"""Write a COLMAP reconstruction as a Maya ASCII scene (.ma).

Maya does not need to be installed: the file is plain text. The scene has
  * an animated camera with the solved focal length,
  * the frame sequence as an image plane on that camera,
  * the sparse point cloud as a mesh of small triangles,
  * the ground plane (if one was found), for shadows,
all under one group, "Ultimate_Scene", so it is easy to scale or move.
"""

from __future__ import annotations

import math
import os

from .colmap_model import GroundPlane, Model, continuous_eulers, ground_corners, matmul, matvec, scene_transform

# Film back used for the camera: 36 mm wide (full frame). Only the ratio
# focal length / film width matters for the solve to line up.
FILM_WIDTH_MM = 36.0
MM_PER_INCH = 25.4

_NAMED_RATES = {15: "game", 24: "film", 25: "pal", 30: "ntsc", 48: "show", 50: "palf", 60: "ntscf"}
_FRACTIONAL_RATES = {23.976: "23.976fps", 29.97: "29.97fps", 47.952: "47.952fps", 59.94: "59.94fps"}
_INTEGER_RATES = [2, 3, 4, 5, 6, 8, 10, 12, 16, 20, 40, 75, 80, 100, 120, 125, 150, 200, 240, 250, 300]


def maya_time_unit(fps: float) -> tuple[str, float]:
    """Maya time unit for a frame rate, and the rate it stands for."""
    for rate, name in _FRACTIONAL_RATES.items():
        if abs(fps - rate) < 0.01:
            return name, rate
    candidates = {**{r: n for r, n in _NAMED_RATES.items()}, **{r: f"{r}fps" for r in _INTEGER_RATES}}
    best = min(candidates, key=lambda r: abs(r - fps))
    return candidates[best], float(best)


def _f(v: float) -> str:
    return f"{v:.6g}"


def _maya_path(p: str) -> str:
    return os.path.abspath(p).replace("\\", "/")


def _anim_curve(lines: list[str], name: str, kind: str, keys: list[tuple[int, float]], target: str):
    lines.append(f'createNode {kind} -n "{name}";')
    lines.append('\tsetAttr ".tan" 2;')  # new keys: linear
    lines.append('\tsetAttr ".wgt" no;')
    n = len(keys)
    flat = " ".join(f"{fr} {_f(v)}" for fr, v in keys)
    lines.append(f'\tsetAttr -s {n} ".ktv[0:{n - 1}]" {flat};')
    lines.append(f'connectAttr "{name}.o" "{target}";')


def write_maya_scene(
    model: Model,
    out_path: str,
    image_dir: str,
    first_image_name: str,
    fps: float,
    first_frame: int,
    last_frame: int,
    upright: bool = True,
    log=print,
    ground: GroundPlane | None = None,
) -> str:
    images = model.images
    if not images:
        raise ValueError("The model has no camera poses.")
    cam = model.cameras[images[0].camera_id]
    w, h = cam.width, cam.height

    world, offset = scene_transform(images, "Y", upright, ground)

    def to_scene(p):
        q = matvec(world, p)
        return (q[0] + offset[0], q[1] + offset[1], q[2] + offset[2])

    frames = [im.frame for im in images]
    positions = [to_scene(im.center()) for im in images]
    mid = positions[len(positions) // 2]
    dists = sorted(math.dist(to_scene(p), mid) for p, _ in model.points) or [10.0]
    plane_depth = min(max(20.0 * dists[len(dists) // 2], 100.0), 50000.0)
    rotations = continuous_eulers([matmul(world, im.cam_to_world_cg()) for im in images])
    focals_mm = [model.cameras[im.camera_id].fx * FILM_WIDTH_MM / model.cameras[im.camera_id].width for im in images]

    unit, unit_rate = maya_time_unit(fps)
    if abs(unit_rate - fps) > 0.01:
        log(f"   Maya has no exact {fps:.3f} fps, the scene uses {unit_rate:g} fps.")
    first_frame = min(first_frame, frames[0])
    last_frame = max(last_frame, frames[-1])

    hap = FILM_WIDTH_MM / MM_PER_INCH
    vap = hap * h / w

    L: list[str] = []
    L.append("//Maya ASCII 2018 scene")
    L.append(f"//Name: {os.path.basename(out_path)}")
    L.append("//Created by Ultimate Tracker Overlord")
    L.append('requires maya "2018";')
    L.append(f"currentUnit -l centimeter -a degree -t {unit};")
    L.append('fileInfo "application" "maya";')
    L.append('fileInfo "codeset" "UTF-8";')

    L.append('createNode transform -n "Ultimate_Scene";')

    # ---- camera
    L.append('createNode transform -n "Ultimate_Camera" -p "Ultimate_Scene";')
    L.append('\tsetAttr ".ro" 0;')
    L.append('createNode camera -n "Ultimate_CameraShape" -p "Ultimate_Camera";')
    L.append('\tsetAttr -k off ".v";')
    L.append('\tsetAttr ".rnd" yes;')
    L.append(f'\tsetAttr ".cap" -type "double2" {_f(hap)} {_f(vap)} ;')
    L.append('\tsetAttr ".ff" 1;')  # film fit: horizontal
    L.append(f'\tsetAttr ".fl" {_f(focals_mm[0])};')
    L.append('\tsetAttr ".ncp" 0.01;')
    L.append('\tsetAttr ".fcp" 100000;')
    L.append('\tsetAttr ".coi" 5;')
    L.append('\tsetAttr ".imn" -type "string" "Ultimate_Camera";')
    L.append('\tsetAttr ".den" -type "string" "Ultimate_Camera_depth";')
    L.append('\tsetAttr ".man" -type "string" "Ultimate_Camera_mask";')
    L.append('\tsetAttr ".dr" yes;')  # display resolution gate

    # ---- image plane with the frame sequence
    L.append('createNode transform -n "Ultimate_ImagePlane" -p "Ultimate_CameraShape";')
    L.append('createNode imagePlane -n "Ultimate_ImagePlaneShape" -p "Ultimate_ImagePlane";')
    L.append('\tsetAttr -k off ".v";')
    L.append(f'\tsetAttr ".imn" -type "string" "{_maya_path(os.path.join(image_dir, first_image_name))}";')
    L.append('\tsetAttr ".ufe" yes;')
    L.append(f'\tsetAttr ".cov" -type "short2" {w} {h} ;')
    # Behind everything in the scene, but well inside the far clip plane.
    L.append(f'\tsetAttr ".d" {_f(plane_depth)};')
    L.append('connectAttr "Ultimate_ImagePlaneShape.msg" "Ultimate_CameraShape.ip" -na;')
    L.append('createNode expression -n "Ultimate_ImagePlaneFrame";')
    L.append('\tsetAttr -k on ".nds";')
    L.append('\tsetAttr ".ixp" -type "string" ".O[0]=frame";')
    L.append('connectAttr ":time1.o" "Ultimate_ImagePlaneFrame.tim";')
    L.append('connectAttr "Ultimate_ImagePlaneFrame.out[0]" "Ultimate_ImagePlaneShape.fe";')

    # ---- animation
    for axis, idx in (("X", 0), ("Y", 1), ("Z", 2)):
        _anim_curve(L, f"Ultimate_Camera_translate{axis}", "animCurveTL",
                    list(zip(frames, (p[idx] for p in positions))), f"Ultimate_Camera.t{axis.lower()}")
    for axis, idx in (("X", 0), ("Y", 1), ("Z", 2)):
        _anim_curve(L, f"Ultimate_Camera_rotate{axis}", "animCurveTA",
                    list(zip(frames, (r[idx] for r in rotations))), f"Ultimate_Camera.r{axis.lower()}")
    if max(focals_mm) - min(focals_mm) > 1e-4:
        _anim_curve(L, "Ultimate_Camera_focalLength", "animCurveTU",
                    list(zip(frames, focals_mm)), "Ultimate_CameraShape.fl")

    # ---- point cloud: one small triangle per point
    pts = [to_scene(p) for p, _ in model.points]
    if pts:
        dists = sorted(math.dist(p, positions[len(positions) // 2]) for p in pts)
        size = max(dists[len(dists) // 2] * 0.004, 1e-6)
        verts: list[str] = []
        edges: list[str] = []
        faces: list[str] = []
        for i, (x, y, z) in enumerate(pts):
            verts += [f"{_f(x)} {_f(y)} {_f(z)}",
                      f"{_f(x + size)} {_f(y)} {_f(z)}",
                      f"{_f(x)} {_f(y + size)} {_f(z)}"]
            v = 3 * i
            edges += [f"{v} {v + 1} 0", f"{v + 1} {v + 2} 0", f"{v + 2} {v} 0"]
            faces.append(f"f 3 {v} {v + 1} {v + 2}")
        nv, nf = len(verts), len(faces)
        L.append('createNode transform -n "Ultimate_PointCloud" -p "Ultimate_Scene";')
        L.append('createNode mesh -n "Ultimate_PointCloudShape" -p "Ultimate_PointCloud";')
        L.append('\tsetAttr -k off ".v";')
        L.append('\tsetAttr ".vir" yes;')
        L.append('\tsetAttr ".vif" yes;')
        L.append(f'\tsetAttr -s {nv} ".vt[0:{nv - 1}]" {" ".join(verts)};')
        L.append(f'\tsetAttr -s {nv} ".ed[0:{nv - 1}]" {" ".join(edges)};')
        L.append(f'\tsetAttr -s {nf} -ch {nv} ".fc[0:{nf - 1}]" -type "polyFaces" {" ".join(faces)};')
        L.append('connectAttr "Ultimate_PointCloudShape.iog" ":initialShadingGroup.dsm" -na;')

    # ---- ground plane: a flat square at the detected ground
    if ground is not None:
        corners = [to_scene(c) for c in ground_corners(ground, world[0])]
        L.append('createNode transform -n "Ultimate_ShadowCatcher" -p "Ultimate_Scene";')
        L.append('createNode mesh -n "Ultimate_ShadowCatcherShape" -p "Ultimate_ShadowCatcher";')
        L.append('\tsetAttr -k off ".v";')
        L.append('\tsetAttr ".vir" yes;')
        L.append('\tsetAttr ".vif" yes;')
        L.append('\tsetAttr ".uvst[0].uvsn" -type "string" "map1";')
        L.append('\tsetAttr -s 4 ".uvst[0].uvsp[0:3]" -type "float2" 0 0 1 0 1 1 0 1;')
        L.append('\tsetAttr ".cuvs" -type "string" "map1";')
        L.append('\tsetAttr -s 4 ".vt[0:3]" ' + " ".join(f"{_f(x)} {_f(y)} {_f(z)}" for x, y, z in corners) + ";")
        L.append('\tsetAttr -s 4 ".ed[0:3]" 0 1 0 1 2 0 2 3 0 3 0 0;')
        L.append('\tsetAttr -ch 4 ".fc[0]" -type "polyFaces" f 4 0 1 2 3 mu 0 4 0 1 2 3;')
        L.append('connectAttr "Ultimate_ShadowCatcherShape.iog" ":initialShadingGroup.dsm" -na;')

    # ---- render resolution and playback range
    L.append("select -ne :defaultResolution;")
    L.append(f'\tsetAttr ".w" {w};')
    L.append(f'\tsetAttr ".h" {h};')
    L.append('\tsetAttr ".pa" 1;')
    L.append(f'\tsetAttr ".dar" {_f(w / h)};')
    L.append('createNode script -n "sceneConfigurationScriptNode";')
    L.append(f'\tsetAttr ".b" -type "string" "playbackOptions -min {first_frame} -max {last_frame} -ast {first_frame} -aet {last_frame} ";')
    L.append('\tsetAttr ".st" 6;')
    L.append(f"// End of {os.path.basename(out_path)}")

    with open(out_path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\n".join(L) + "\n")
    return out_path
