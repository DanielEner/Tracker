ULTIMATE TRACKER OVERLORD
=========================

Turns a video into a 3D-tracked camera in Maya and/or Blender.

1. Start UltimateTrackerOverlord.exe (keep the whole folder together, do not move the exe out of it).
2. Drop one or more videos into the window, or click "+ Add".
3. PREVIEW & TRIM: drag the orange edges in the timeline to track only part of a video.
4. SCENES: choose where to save, Maya and/or Blender, ground plane and reference mesh.
   Blender is found automatically if it is installed, otherwise choose blender.exe.
5. Press Start.

Each video gets a folder with:
  images\                       every frame (frame.000001.jpg ...)
  sparse\                       the COLMAP result
  <name>.ma                     Maya scene: animated camera, image plane, point cloud, ground plane
  <name>.blend                  Blender scene: animated camera, video as background, point cloud, shadow catcher
  <name>_mesh_maya.obj          reference mesh for Maya (if chosen), File > Import
  tracker.log                   the full log, useful when something goes wrong

In the scenes everything is named Ultimate_... (Maya) or Ultimate ... (Blender),
grouped under Ultimate_Scene / Ultimate Scene. The scale is arbitrary: scale that group
until something you know (a car, a door) has the right size.

Tips
- Footage with sideways movement and plenty of detail tracks best.
- Moving cars and people are mostly ignored, as long as most of the picture stands still.
- An Nvidia graphics card makes it much faster. Without one the CPU is used.
- Long videos: "Use every Nth frame" = 2 halves the time. The camera is interpolated in between.
- If a video is already tracked, only the scenes are rebuilt (fast), so you can e.g. add
  the mesh afterwards.
