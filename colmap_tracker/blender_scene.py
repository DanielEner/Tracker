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
from mathutils import Matrix, Vector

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
    p.add_argument("--matrix", default="", help="9 or 12 numbers: row-major rotation (+ offset) for the whole scene")
    p.add_argument("--ground", default="", help="12 numbers: the ground square's corners (COLMAP coordinates)")
    p.add_argument("--mesh", default="", help="OBJ in COLMAP coordinates to add as a reference mesh")
    return p.parse_args(argv)


def enable_addon(parent):
    if parent not in sys.path:
        sys.path.insert(0, parent)
    mod = addon_utils.enable(ADDON, default_set=True, persistent=True)
    if mod is None or not hasattr(bpy.ops.import_scene, "colmap_model"):
        raise RuntimeError("Could not enable Photogrammetry Importer in Blender.")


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


def read_points(model_dir):
    coords, colors = [], []
    path = os.path.join(model_dir, "points3D.txt")
    if not os.path.isfile(path):
        return coords, colors
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            p = line.split()
            if len(p) < 7 or p[0].startswith("#"):
                continue
            coords.append((float(p[1]), float(p[2]), float(p[3])))
            colors.append((int(p[4]) / 255.0, int(p[5]) / 255.0, int(p[6]) / 255.0))
    return coords, colors


def srgb_to_linear(c):
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def point_material():
    mat = bpy.data.materials.new("Ultimate Point Cloud")
    mat.use_nodes = True
    nt = mat.node_tree
    for n in list(nt.nodes):
        nt.nodes.remove(n)
    attr = nt.nodes.new("ShaderNodeAttribute")
    attr.attribute_name = "point_color"
    emit = nt.nodes.new("ShaderNodeEmission")
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    nt.links.new(attr.outputs["Color"], emit.inputs["Color"])
    nt.links.new(emit.outputs["Emission"], out.inputs["Surface"])
    attr.location, emit.location, out.location = (-400, 0), (-150, 0), (100, 0)
    return mat


def points_node_group(radius, material):
    ng = bpy.data.node_groups.new("Ultimate Point Cloud", "GeometryNodeTree")
    if hasattr(ng, "interface"):  # Blender 4.0+
        ng.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
        ng.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    else:
        ng.inputs.new("NodeSocketGeometry", "Geometry")
        ng.outputs.new("NodeSocketGeometry", "Geometry")
    gin = ng.nodes.new("NodeGroupInput")
    gout = ng.nodes.new("NodeGroupOutput")
    to_points = ng.nodes.new("GeometryNodeMeshToPoints")
    to_points.inputs["Radius"].default_value = radius
    set_mat = ng.nodes.new("GeometryNodeSetMaterial")
    set_mat.inputs["Material"].default_value = material
    ng.links.new(gin.outputs[0], to_points.inputs["Mesh"])
    ng.links.new(to_points.outputs["Points"], set_mat.inputs["Geometry"])
    ng.links.new(set_mat.outputs["Geometry"], gout.inputs[0])
    gin.location, to_points.location, set_mat.location, gout.location = (-500, 0), (-250, 0), (0, 0), (250, 0)
    return ng


def add_point_cloud(model_dir, collection, camera):
    coords, colors = read_points(model_dir)
    if not coords:
        return None
    mesh = bpy.data.meshes.new("Ultimate Point Cloud")
    mesh.from_pydata(coords, [], [])
    attr = mesh.attributes.new(name="point_color", type="FLOAT_COLOR", domain="POINT")
    flat = []
    for r, g, b in colors:
        flat += [srgb_to_linear(r), srgb_to_linear(g), srgb_to_linear(b), 1.0]
    attr.data.foreach_set("color", flat)
    mesh.update()
    obj = bpy.data.objects.new("Ultimate Point Cloud", mesh)
    collection.objects.link(obj)
    # Point size from the typical distance between the camera and the points.
    cam_pos = camera.matrix_world.translation
    dists = sorted((Vector(c) - cam_pos).length for c in coords)
    radius = max(dists[len(dists) // 2] * 0.002, 1e-6)
    mod = obj.modifiers.new("Points", "NODES")
    mod.node_group = points_node_group(radius, point_material())
    return obj


def add_ground(corners, collection):
    """The ground as a shadow catcher: renders only the shadows cast on it (Cycles)."""
    me = bpy.data.meshes.new("Ultimate Shadow Catcher")
    me.from_pydata(corners, [], [(0, 1, 2, 3)])
    me.update()
    uv = me.uv_layers.new(name="UVMap")
    for li, co in zip(me.polygons[0].loop_indices, ((0, 0), (1, 0), (1, 1), (0, 1))):
        uv.data[li].uv = co
    mat = bpy.data.materials.new("Ultimate Shadow Catcher")
    mat.diffuse_color = (0.5, 0.5, 0.5, 0.35)  # see-through in the viewport
    me.materials.append(mat)
    obj = bpy.data.objects.new("Ultimate Shadow Catcher", me)
    collection.objects.link(obj)
    obj.is_shadow_catcher = True
    obj.show_transparent = True
    return obj


def add_mesh(path, collection):
    before = set(bpy.data.objects)
    bpy.ops.wm.obj_import(filepath=path, forward_axis="Y", up_axis="Z")  # keep the coordinates as they are
    new = [o for o in bpy.data.objects if o not in before]
    for obj in new:
        obj.name = "Ultimate Mesh"
        for c in list(obj.users_collection):
            c.objects.unlink(obj)
        collection.objects.link(obj)
    return new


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
        # The point cloud is made below: the add-on's version breaks in Blender 5.3.
        import_points=False,
    )
    if "FINISHED" not in result:
        raise RuntimeError(f"Importen misslyckades: {result}")

    scene = bpy.context.scene
    anim_cam = next((o for o in bpy.data.objects if o.type == "CAMERA"), None)
    if anim_cam is None:
        raise RuntimeError("Ingen animerad kamera skapades.")
    anim_cam.name = "Ultimate Camera"
    anim_cam.data.name = "Ultimate Camera"
    scene.camera = anim_cam
    scene.frame_set(1)
    coll = anim_cam.users_collection[0]
    if coll is not scene.collection:
        coll.name = "Ultimate Tracker Overlord"
    add_point_cloud(os.path.abspath(a.model), coll, anim_cam)
    if a.ground:
        g = [float(x) for x in a.ground.split(",")]
        add_ground([tuple(g[i:i + 3]) for i in range(0, 12, 3)], coll)
        scene.render.engine = "CYCLES"  # shadow catchers are a Cycles feature
        scene.render.film_transparent = True
    if a.mesh:
        try:
            add_mesh(os.path.abspath(a.mesh), coll)
        except Exception as e:  # the mesh is an extra: never fail the scene for it
            print(f"Warning: could not add the mesh: {e}")

    # Group everything under one empty, turned upright.
    root = bpy.data.objects.new("Ultimate Scene", None)
    root.empty_display_type = "ARROWS"
    coll.objects.link(root)
    if a.matrix:
        v = [float(x) for x in a.matrix.split(",")]
        m = Matrix((v[0:3], v[3:6], v[6:9])).to_4x4()
        if len(v) >= 12:
            m.translation = Vector(v[9:12])
        root.matrix_world = m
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
    bpy.context.preferences.filepaths.save_version = 0  # no .blend1 backups
    bpy.ops.wm.save_as_mainfile(filepath=out)
    bpy.ops.file.make_paths_relative()
    bpy.ops.wm.save_as_mainfile(filepath=out)
    print(f"UTO_SAVED {out}")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        traceback.print_exc()
        sys.exit(1)
