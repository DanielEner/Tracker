"""CI check on Windows: the app starts and "Add" opens the file dialog.

python packaging/gui_test.py dist/UltimateTrackerOverlord/UltimateTrackerOverlord.exe
"""

import os
import subprocess
import sys
import tempfile
import time

from pywinauto import Desktop

exe = sys.argv[1]
appdata = tempfile.mkdtemp()
env = dict(os.environ, COLMAP_TRACKER_TEST="add-dialog", APPDATA=appdata)
proc = subprocess.Popen([exe], env=env)

main_ok = dialog = None
titles = []
for _ in range(60):
    time.sleep(1)
    if proc.poll() is not None:
        print("The app exited with code", proc.returncode)
        break
    titles = [w.window_text() for w in Desktop(backend="win32").windows() if w.window_text()]
    main_ok = main_ok or any(t.startswith("Ultimate Tracker Overlord") for t in titles)
    dialog = next((w for w in Desktop(backend="win32").windows() if w.window_text() == "Choose videos"), None)
    if dialog:
        break

print("Top-level windows:", titles)
print("Main window:", "yes" if main_ok else "NO")
print("File dialog:", "yes" if dialog else "NO")
err = os.path.join(appdata, "Ultimate Tracker Overlord", "error.log")
if os.path.isfile(err):
    print("error.log:")
    print(open(err, encoding="utf-8").read())
if dialog:
    try:
        dialog.close()
    except Exception:
        pass
time.sleep(1)
proc.kill()
sys.exit(0 if (main_ok and dialog) else 1)
