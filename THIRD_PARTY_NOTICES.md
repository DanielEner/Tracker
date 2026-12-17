# Tredjepartsprogram i COLMAP Tracker

COLMAP Tracker innehåller följande program. Var och en har sin egen licens,
som följer med i respektive mapp under `tools\`.

| Program | Används till | Licens | Källa |
|---|---|---|---|
| COLMAP 3.12.3 | Tracking (structure-from-motion) | BSD 3-clause | https://github.com/colmap/colmap |
| GLOMAP 1.1.0 | Snabb global rekonstruktion (steg 4) | BSD 3-clause | https://github.com/colmap/glomap |
| FFmpeg (LGPL-bygge från BtbN) | Film till bildsekvens | LGPL 2.1 eller senare | https://ffmpeg.org, https://github.com/BtbN/FFmpeg-Builds |
| Photogrammetry Importer (Sebastian Bullinger) | Bygger Blender-scenen | MIT | https://github.com/SBCV/Blender-Addon-Photogrammetry-Importer |
| Python och tkinter (via PyInstaller) | Själva appen | PSF / Tcl/Tk-licenser | https://python.org |

Arbetsflödet (bildrutor, SIFT-punkter, sekventiell matchning, mapper)
bygger på polyfjords skript *batch_reconstruct.bat*:
https://gist.github.com/polyfjord/4ed7e8988bdb9674145f1c270440200d

Blender och Maya ingår inte. Blender används om det finns installerat.
Maya-scenen skrivs direkt som en textfil.
