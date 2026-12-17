"""Render a short test video with a known camera move (for development only).

Run with a Python that has the `bpy` module (pip install bpy):

    python dev/make_test_video.py OUT_DIR [--frames 72] [--width 960] [--height 540]

Writes OUT_DIR/frames/####.png. Encode to a video with ffmpeg afterwards.
The scene is a textured floor with textured boxes, so feature matching has
plenty to work with. The camera dollies sideways while panning slightly.
"""

import argparse
import math
import os
import sys

import bpy


def textured_material(name, scale, color_a, color_b):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nt = mat.node_tree
    bsdf = nt.nodes["Principled BSDF"]
    noise = nt.nodes.new("ShaderNodeTexVoronoi")
    noise.inputs["Scale"].default_value = scale
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].color = color_a
    ramp.color_ramp.elements[1].color = color_b
    nt.links.new(noise.outputs["Distance"], ramp.inputs["Fac"])
    noise2 = nt.nodes.new("ShaderNodeTexNoise")
    noise2.inputs["Scale"].default_value = scale * 3
    mix = nt.nodes.new("ShaderNodeMix")
    mix.data_type = "RGBA"
    mix.inputs["Factor"].default_value = 0.35
    nt.links.new(ramp.outputs["Color"], mix.inputs["A"])
    nt.links.new(noise2.outputs["Color"], mix.inputs["B"])
    nt.links.new(mix.outputs["Result"], bsdf.inputs["Base Color"])
    return mat


def main():
    p = argparse.ArgumentParser()
    p.add_argument("out")
    p.add_argument("--frames", type=int, default=72)
    p.add_argument("--width", type=int, default=960)
    p.add_argument("--height", type=int, default=540)
    a = p.parse_args(sys.argv[1:])

    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene

    bpy.ops.mesh.primitive_plane_add(size=30)
    bpy.context.object.data.materials.append(
        textured_material("floor", 9.0, (0.02, 0.02, 0.03, 1), (0.95, 0.9, 0.75, 1))
    )
    boxes = [(-3, 4, 1.0), (0, 6, 1.5), (3, 3, 0.7), (-1, 1.5, 0.5), (2, 8, 2.0), (-4, 8, 1.2)]
    for i, (x, y, s) in enumerate(boxes):
        bpy.ops.mesh.primitive_cube_add(size=s * 2, location=(x, y, s))
        bpy.context.object.rotation_euler[2] = i * 0.4
        bpy.context.object.data.materials.append(
            textured_material(f"box{i}", 6.0 + i, (0.2, 0.05 * i, 0.3, 1), (1, 0.9, 0.2 + 0.1 * i, 1))
        )

    world = bpy.data.worlds.new("w")
    world.use_nodes = True
    world.node_tree.nodes["Background"].inputs["Strength"].default_value = 1.0
    scene.world = world
    bpy.ops.object.light_add(type="SUN", rotation=(0.6, 0.2, 0.5))
    bpy.context.object.data.energy = 3.0

    bpy.ops.object.camera_add()
    cam = bpy.context.object
    cam.data.lens = 28
    scene.camera = cam
    n = a.frames
    for f in range(n):
        t = f / (n - 1)
        cam.location = (-4 + 8 * t, -6, 2.2 + 0.4 * math.sin(t * math.pi))
        cam.rotation_euler = (math.radians(78), 0, math.radians(-12 + 24 * t))
        cam.keyframe_insert("location", frame=f + 1)
        cam.keyframe_insert("rotation_euler", frame=f + 1)

    scene.frame_start, scene.frame_end = 1, n
    scene.render.engine = "CYCLES"
    scene.cycles.samples = 16
    scene.cycles.use_denoising = False
    scene.render.resolution_x, scene.render.resolution_y = a.width, a.height
    scene.render.image_settings.file_format = "PNG"
    scene.render.filepath = os.path.join(os.path.abspath(a.out), "frames", "")
    bpy.ops.render.render(animation=True)


if __name__ == "__main__":
    main()
