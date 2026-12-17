# PyInstaller spec: builds dist\UltimateTrackerOverlord\UltimateTrackerOverlord.exe (one folder).
# The tools in vendor\ are copied next to it as tools\ by build.ps1.
from pathlib import Path

root = Path(SPECPATH).parent

a = Analysis(
    [str(root / "run_app.py")],
    pathex=[str(root)],
    datas=[
        (str(root / "colmap_tracker" / "blender_scene.py"), "."),
        (str(root / "colmap_tracker" / "icon.png"), "."),
    ],
    excludes=["numpy", "bpy"],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="UltimateTrackerOverlord",
    console=False,
    icon=str(root / "packaging" / "icon.ico"),
)
coll = COLLECT(exe, a.binaries, a.datas, name="UltimateTrackerOverlord")
