# Builds the release folder: the desktop app, the command-line program and the Stream Deck plugin.
#   powershell -ExecutionPolicy Bypass -File build.ps1
# Needs: Python 3.10+ with a .venv (pip install -r requirements-dev.txt) and Node 20+ (for the plugin).
param([string]$Dest = "release")  # e.g. -Dest tmp\release builds beside a copy that's in use
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$py = ".\.venv\Scripts\python.exe"
$out = "$Dest\GloryMouseUnlock"

Remove-Item -Recurse -Force build -ErrorAction SilentlyContinue
if (Test-Path $Dest) { Remove-Item -Recurse -Force $Dest }  # stops here if the app or Stream Deck is using it
$common = @("--noconfirm", "--onefile", "--distpath", $out, "--workpath", "build", "--specpath", "build",
            "--exclude-module", "capstone", "--add-data", "$PSScriptRoot\creator.html;.", "--log-level", "WARN")
& $py -m PyInstaller @common --console --name gmu o2mini.py
& $py -m PyInstaller @common --windowed --name GloryMouseUnlock gui.py

Push-Location streamdeck
if (-not (Test-Path node_modules)) { npm ci }
node build.mjs --release
npx streamdeck pack com.antvenom.o2mini.sdPlugin --output dist --force
Pop-Location
Copy-Item streamdeck\dist\com.antvenom.o2mini.streamDeckPlugin $Dest\GloryMouseUnlock.streamDeckPlugin

Compress-Archive -Path $out -DestinationPath $Dest\GloryMouseUnlock-windows.zip -Force
Get-ChildItem $Dest -File | ForEach-Object { "{0}  {1}" -f (Get-FileHash $_.FullName).Hash, $_.Name } |
    Set-Content -Encoding ascii $Dest\SHA256SUMS.txt
Get-Content $Dest\SHA256SUMS.txt
