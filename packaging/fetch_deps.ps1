# Downloads the tools the app ships with into vendor\ (run on Windows, needs gh CLI
# logged in or GH_TOKEN set):
#   vendor\colmap\cuda     COLMAP for Nvidia GPUs
#   vendor\colmap\nocuda   COLMAP without CUDA (fallback)
#   vendor\glomap\cuda   GLOMAP 1.1.0 for Nvidia GPUs (and nocuda fallback)
#   vendor\ffmpeg          ffmpeg.exe + ffprobe.exe (LGPL build)
#   vendor\blender_addon   Photogrammetry Importer (Blender add-on)
param(
    [string]$ColmapVersion = "3.12.3",
    [string]$GlomapVersion = "1.1.0",
    [string]$AddonCommit = "665d460ed2d2239d8876b69bff3013067b58ac46"
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$vendor = Join-Path $root "vendor"
$dl = Join-Path $root "build\downloads"
New-Item -ItemType Directory -Force -Path $vendor, $dl | Out-Null

function Expand-To($zip, $dest) {
    if (Test-Path $dest) { Remove-Item -Recurse -Force $dest }
    New-Item -ItemType Directory -Force -Path $dest | Out-Null
    & 7z x $zip "-o$dest" -y | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "Could not unpack $zip" }
}

# ---------------- COLMAP
Write-Host "COLMAP $ColmapVersion assets:"
gh release view $ColmapVersion -R colmap/colmap --json assets -q ".assets[].name"
gh release download $ColmapVersion -R colmap/colmap -p "*windows*cuda*.zip" -D $dl --clobber
if ($LASTEXITCODE -ne 0) { throw "COLMAP download failed" }
foreach ($zip in Get-ChildItem $dl -Filter "*windows*cuda*.zip") {
    $kind = if ($zip.Name -match "nocuda") { "nocuda" } else { "cuda" }
    Write-Host "  $($zip.Name) -> colmap\$kind"
    Expand-To $zip.FullName (Join-Path $vendor "colmap\$kind")
}
foreach ($kind in "cuda", "nocuda") {
    $exe = Get-ChildItem (Join-Path $vendor "colmap\$kind") -Recurse -Filter colmap.exe | Select-Object -First 1
    if (-not $exe) { throw "colmap.exe missing in colmap\$kind" }
    Write-Host "  $kind -> $($exe.FullName)"
}

# ---------------- GLOMAP (global reconstruction, much faster than COLMAP's mapper)
foreach ($kind in "cuda", "nocuda") {
    $name = "glomap-x64-windows-$kind.zip"
    gh release download $GlomapVersion -R colmap/glomap -p $name -D $dl --clobber
    if ($LASTEXITCODE -ne 0) { throw "GLOMAP download failed: $name" }
    Expand-To (Join-Path $dl $name) (Join-Path $vendor "glomap\$kind")
    $exe = Get-ChildItem (Join-Path $vendor "glomap\$kind") -Recurse -Filter glomap.exe | Select-Object -First 1
    if (-not $exe) { throw "glomap.exe missing in glomap\$kind" }
    Write-Host "  glomap $kind -> $($exe.FullName)"
}
$glomapSrc = Join-Path $dl "glomap-src"
if (Test-Path $glomapSrc) { Remove-Item -Recurse -Force $glomapSrc }
git clone -q --depth 1 --branch $GlomapVersion https://github.com/colmap/glomap.git $glomapSrc
Copy-Item (Join-Path $glomapSrc "LICENSE") (Join-Path $vendor "glomap\LICENSE")

# ---------------- FFmpeg (BtbN builds, LGPL variant)
gh release download latest -R BtbN/FFmpeg-Builds -p "ffmpeg-master-latest-win64-lgpl.zip" -D $dl --clobber
if ($LASTEXITCODE -ne 0) { throw "FFmpeg download failed" }
$tmp = Join-Path $dl "ffmpeg"
Expand-To (Join-Path $dl "ffmpeg-master-latest-win64-lgpl.zip") $tmp
$ff = Join-Path $vendor "ffmpeg"
if (Test-Path $ff) { Remove-Item -Recurse -Force $ff }
New-Item -ItemType Directory -Force -Path $ff | Out-Null
$bin = Get-ChildItem $tmp -Recurse -Filter ffmpeg.exe | Select-Object -First 1
Copy-Item (Join-Path $bin.DirectoryName "ffmpeg.exe"), (Join-Path $bin.DirectoryName "ffprobe.exe") $ff
Get-ChildItem $tmp -Recurse -Filter "LICENSE*" | Select-Object -First 1 | Copy-Item -Destination (Join-Path $ff "LICENSE.txt")

# ---------------- Blender add-on
$addonSrc = Join-Path $dl "addon"
if (Test-Path $addonSrc) { Remove-Item -Recurse -Force $addonSrc }
git clone -q https://github.com/SBCV/Blender-Addon-Photogrammetry-Importer.git $addonSrc
git -C $addonSrc checkout -q $AddonCommit
$addon = Join-Path $vendor "blender_addon"
if (Test-Path $addon) { Remove-Item -Recurse -Force $addon }
New-Item -ItemType Directory -Force -Path $addon | Out-Null
Copy-Item -Recurse (Join-Path $addonSrc "photogrammetry_importer") $addon
Copy-Item (Join-Path $addonSrc "LICENSE") (Join-Path $addon "LICENSE")

Write-Host "Done. vendor\ contains:"
Get-ChildItem $vendor | ForEach-Object { Write-Host "  $($_.Name)" }
