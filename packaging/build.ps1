# Builds the Windows app into dist\UltimateTrackerOverlord and dist\UltimateTrackerOverlord-win64.zip.
#   powershell -ExecutionPolicy Bypass -File packaging\build.ps1
# Run packaging\fetch_deps.ps1 first (once).
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

python -m pip install --upgrade pyinstaller tkinterdnd2 psutil
python -m PyInstaller --noconfirm --clean --distpath dist --workpath build\pyinstaller packaging\UltimateTrackerOverlord.spec
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }

$app = Join-Path $root "dist\UltimateTrackerOverlord"
$tools = Join-Path $app "tools"
if (Test-Path $tools) { Remove-Item -Recurse -Force $tools }
Copy-Item -Recurse (Join-Path $root "vendor") $tools
Copy-Item (Join-Path $root "THIRD_PARTY_NOTICES.md") $app
Copy-Item (Join-Path $root "README.txt") $app

$zip = Join-Path $root "dist\UltimateTrackerOverlord-win64.zip"
if (Test-Path $zip) { Remove-Item $zip }
& 7z a -tzip -mx=5 $zip $app | Out-Null
if ($LASTEXITCODE -ne 0) { throw "Zip failed" }
Write-Host ("Built {0} ({1:N0} MB)" -f $zip, ((Get-Item $zip).Length / 1MB))
