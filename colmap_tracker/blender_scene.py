"""Runs inside Blender (blender -b --python blender_scene.py -- ARGS).

Imports a COLMAP model with the Photogrammetry Importer add-on (by Sebastian
Bullinger, MIT licence) and saves a .blend with an animated camera, the
frame sequence as camera background and the sparse point cloud.

Not imported by the app itself: it needs Blender's bpy module.
"""

import argparse
import os
import sys
import traceback

import bpy  # first: the bpy module build only finds addon_utils after this
import addon_utils
from mathutils import Matrix

ADDON = "photogrammetry_importer"


def parse_args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    p = argparse.ArgumentParser()
    p.add_argument("--model", required=True, help="folder with cameras/images/points3D")
    p.add_argument("--images", required=True, help="folder with every extracted frame")
    p.add_argument("--out", required=True, help=".blend file to write")
    p.add_argument("--addon-parent", required=True, help="folder that holds the add-on package")
    p.add_argument("--fps", type=int, default=24)
    p.add_argument("--fps-base", type=float, default=1.0)
    p.add_argument("--first", type=int, default=1, help="frame number of the first image")
    p.add_argument("--last", type=int, default=0, help="frame number of the last image")
    p.add_argument("--matrix", default="", help="9 numbers, row-major rotation for the whole scene")
    return p.parse_args(argv)


def enable_addon(parent):
    if parent not in sys.path:
        sys.path.insert(0, parent)
    mod = addon_utils.enable(ADDON, default_set=True, persistent=True)
    if mod is None or not hasattr(bpy.ops.import_scene, "colmap_model"):
        raise RuntimeError("Kunde inte aktivera Photogrammetry Importer i Blender.")


def fcurves_of(id_data):
    ad = getattr(id_data, "animation_data", None)
    if not ad or not ad.action:
        return []
    act = ad.action
    try:
        return list(act.fcurves)  # Blender < 5
    except AttributeError:
        from bpy_extras import anim_utils

        bag = anim_utils.action_get_channelbag_for_slot(act, ad.action_slot)
        return list(bag.fcurves) if bag else []


def shift_animation(objects, offset):
    """Move every key by offset frames (the add-on starts its keys at 1)."""
    seen = set()
    for obj in objects:
        for id_data in (obj, obj.data):
            if id_data is None or id_data.as_pointer() in seen:
                continue
            seen.add(id_data.as_pointer())
            for fc in fcurves_of(id_data):
                for kp in fc.keyframe_points:
                    kp.co.x += offset
                    kp.handle_left.x += offset
                    kp.handle_right.x += offset
                fc.update()


def main():
    a = parse_args()

    # Empty scene (factory start-up has a cube, a light and a camera).
    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj, do_unlink=True)

    enable_addon(a.addon_parent)

    result = bpy.ops.import_scene.colmap_model(
        directory=os.path.join(os.path.abspath(a.model), ""),
        image_dp=os.path.abspath(a.images),
        suppress_distortion_warnings=True,
        # One animated camera instead of one camera object per frame.
        import_cameras=False,
        add_camera_motion_as_animation=True,
        animation_frame_source="ORIGINAL",
        consider_missing_cameras_during_animation=True,
        add_animated_camera_background_images=True,
        adjust_render_settings=True,
        # Points as a real object that is saved with the file.
        import_points=True,
        draw_points_with_gpu=False,
        add_points_to_point_cloud_handle=False,
        add_points_as_mesh_oject=True,
    )
    if "FINISHED" not in result:
        raise RuntimeError(f"Importen misslyckades: {result}")

    scene = bpy.context.scene
    anim_cam = next((o for o in bpy.data.objects if o.type == "CAMERA"), None)
    if anim_cam is None:
        raise RuntimeError("Ingen animerad kamera skapades.")
    anim_cam.name = "COLMAP Camera"
    scene.camera = anim_cam

    # Group everything under one empty, turned upright.
    root = bpy.data.objects.new("COLMAP Scene", None)
    root.empty_display_type = "ARROWS"
    coll = anim_cam.users_collection[0]
    coll.objects.link(root)
    if a.matrix:
        v = [float(x) for x in a.matrix.split(",")]
        root.matrix_world = Matrix((v[0:3], v[3:6], v[6:9])).to_4x4()
    for obj in list(coll.all_objects):
        if obj is not root and obj.parent is None:
            obj.parent = root
            obj.matrix_parent_inverse = Matrix.Identity(4)

    # Keep the frame numbers of the original video: frame N shows frame.N.jpg.
    offset = a.first - 1
    if offset:
        shift_animation(list(coll.all_objects), offset)
        for bg in anim_cam.data.background_images:
            if bg.clip:
                bg.clip.frame_start = a.first
    scene.frame_start = a.first
    if a.last >= a.first:
        scene.frame_end = a.last
    scene.render.fps = a.fps
    scene.render.fps_base = a.fps_base
    scene.frame_set(1)

    out = os.path.abspath(a.out)
    bpy.ops.wm.save_as_mainfile(filepath=out)
    bpy.ops.file.make_paths_relative()
    bpy.ops.wm.save_as_mainfile(filepath=out)
    print(f"COLMAP_TRACKER_SAVED {out}")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        traceback.print_exc()
        sys.exit(1)
