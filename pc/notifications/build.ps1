param(
    [string]$Python = 'python',
    [Parameter(Mandatory = $true)]
    [string]$MakeAppx
)

$ErrorActionPreference = 'Stop'
$makeAppxPath = (Resolve-Path -LiteralPath $MakeAppx).Path
Push-Location (Split-Path -Parent $PSScriptRoot)
try {
    $stage = 'build/notification-package'
    $package = 'dist/VibeBoardNotifications.msix'
    New-Item -ItemType Directory -Path "$stage/Assets", 'dist' -Force | Out-Null
    & $Python -m PyInstaller --noconfirm --onefile --windowed --name VibeBoardNotifications --distpath $stage --workpath build/notification-work --specpath build notification_listener.py
    if ($LASTEXITCODE -ne 0) { throw 'Failed to build notification listener executable' }
    Copy-Item -LiteralPath 'notifications/AppxManifest.xml' -Destination "$stage/AppxManifest.xml" -Force
    @'
from pathlib import Path
from PIL import Image

image = Image.open("assets/app.png").convert("RGBA")
output = Path("build/notification-package/Assets")
for name, size in (("Logo150", 150), ("Logo44", 44), ("StoreLogo", 50)):
    image.resize((size, size), Image.Resampling.LANCZOS).save(output / f"{name}.png")
'@ | & $Python -
    if ($LASTEXITCODE -ne 0) { throw 'Failed to build package assets' }
    & $makeAppxPath pack /d $stage /p $package /o
    if ($LASTEXITCODE -ne 0) { throw 'MSIX packaging failed' }
} finally {
    Pop-Location
}
