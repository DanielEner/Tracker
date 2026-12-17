# Third-party software in Ultimate Tracker Overlord

Ultimate Tracker Overlord includes the following programs. Each has its own licence,
which is included in its folder under `tools\`.

| Program | Used for | Licence | Source |
|---|---|---|---|
| COLMAP 4.2.1 | Tracking (structure-from-motion), with GLOMAP built in | BSD 3-clause | https://github.com/colmap/colmap |
| FFmpeg (LGPL build by BtbN) | Video to image sequence | LGPL 2.1 or later | https://ffmpeg.org, https://github.com/BtbN/FFmpeg-Builds |
| Photogrammetry Importer (Sebastian Bullinger) | Builds the Blender scene | MIT | https://github.com/SBCV/Blender-Addon-Photogrammetry-Importer |
| tkinterdnd2 / tkdnd | Drag and drop | MIT / BSD | https://github.com/Eliav2/tkinterdnd2 |
| psutil | Shows that the tools are working | BSD 3-clause | https://github.com/giampaolo/psutil |
| Python and tkinter (via PyInstaller) | The app itself | PSF / Tcl/Tk licences | https://python.org |

The workflow (frames, SIFT features, sequential matching, mapper) is based on
polyfjord's script *batch_reconstruct.bat*:
https://gist.github.com/polyfjord/4ed7e8988bdb9674145f1c270440200d

Maya and Blender are not included. Blender is used if it is installed.
The Maya scene is written directly as a text file.
