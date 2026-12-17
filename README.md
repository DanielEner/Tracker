# Ultimate Tracker Overlord

A Windows app that turns a video into a 3D-tracked camera, without running any scripts.

**Video → image sequence → COLMAP tracking → ready-made Maya and/or Blender scene**

The workflow is based on polyfjord's
[batch_reconstruct.bat](https://gist.github.com/polyfjord/4ed7e8988bdb9674145f1c270440200d).
The Blender scene is built with the
[Photogrammetry Importer](https://github.com/SBCV/Blender-Addon-Photogrammetry-Importer) add-on.

## Download

* **Release:** under *Releases* on the right (`UltimateTrackerOverlord-win64.zip`).
* **Latest build:** the *Actions* tab → latest run → *Artifacts* → `UltimateTrackerOverlord-win64`.

Unzip anywhere and start `UltimateTrackerOverlord.exe`. Nothing needs to be installed.
COLMAP (with GLOMAP built in) and FFmpeg are included. Blender is used if it is installed (3.2 or later).
Maya is not needed to write the Maya scene.

## Use

1. **Drop** videos (or a whole folder) into the window, or click **+ Add**.
2. **Preview & trim**: drag the orange edges in the timeline (or press **I** / **O**)
   to track only that part. The frames keep their numbers from the video, so the scene lines up with the original.
3. **Scenes**: where to save, Maya and/or Blender, ground plane and reference mesh.
4. **Start.** Progress, a clock and what the tool is doing right now are shown at the bottom. The full log is on the **Log** tab.

Each video gets its own folder:

| File / folder | Contents |
|---|---|
| `images\frame.000001.jpg …` | the frames |
| `sparse\0\` | the COLMAP model (bin + txt) |
| `<video>.ma` | animated camera, image plane with the frame sequence, point cloud, ground plane |
| `<video>.blend` | animated camera, the video as camera background, point cloud, ground plane as shadow catcher |
| `<video>_mesh_maya.obj` | reference mesh for Maya (if chosen), File → Import |
| `mesh\` | the reference mesh's texture etc. (if chosen) |
| `tracker.log` | the full log |

In the scenes everything is called `Ultimate_…` (Maya) or `Ultimate …` (Blender), grouped under
`Ultimate_Scene` / `Ultimate Scene`. The scale is arbitrary: scale that group until something you know has the right size.

### Scenes

| Setting | Meaning |
|---|---|
| Ground plane as shadow catcher | Finds the ground in the point cloud (the largest roughly level surface below the camera), levels the scene with it and puts it at height 0, centred on the origin. In Maya it is a plane ready for e.g. aiShadowMatte; in Blender a shadow catcher (Cycles, transparent background). |
| Rough textured reference mesh | A simple shell of the location built from the point cloud and textured from the frames. Good for finding your way around, but rough. Takes a little longer. |

### Advanced

| Setting | Meaning |
|---|---|
| Use the graphics card | Much faster with an Nvidia card. Falls back to the CPU automatically. |
| Level the scene automatically | Turns the scene so up is up (Y in Maya, Z in Blender): by the ground plane if one is found, otherwise by the camera's movement. |
| Reconstruction | **GLOMAP** (default, built into COLMAP 4) solves the whole camera path at once and is often 10–100 times faster than **COLMAP**'s classic mapper, which adds one frame at a time. If GLOMAP fails, the classic mapper takes over. |
| Max image size | Lower = faster but less accurate. 4096 is the same as in polyfjord's script. |
| Use every Nth frame | Tracks fewer frames. The camera is interpolated in between. |
| Matching overlap | How many nearby frames each frame is matched with (15 as in the original script). |
| Track again | Otherwise finished tracking is reused and only the scenes are rebuilt. |

## Building

The app is built on GitHub (`.github/workflows/build.yml`) on every push to `main`,
which also tests the finished app on a short clip. Publishing a release with a tag like `v1.2.1` attaches the zip.

Locally on Windows (needs Python 3.12, 7-Zip, git and the GitHub CLI):

```powershell
powershell -ExecutionPolicy Bypass -File packaging\fetch_deps.ps1
powershell -ExecutionPolicy Bypass -File packaging\build.ps1
```

During development, run `python run_app.py`, or from the command line:

```
python -m colmap_tracker.cli video.mp4 -o outdir [--start 120 --end 300] [--cpu] [--no-blender] [--no-maya] [--no-ground] [--mesh]
```

## Licences

See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
