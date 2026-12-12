@echo off
rem Moves your Stream Deck buttons from the old GloryMouseUnlock plugin to the new one, keeping their settings.
rem Only needed if you used a plugin version before 1.0.0.7, when its ID was com.antvenom.o2mini: Stream Deck ties
rem buttons to that ID.
rem
rem 1. Install the new plugin. 2. Quit Stream Deck (tray icon, Quit). 3. Double-click this file.
rem
rem It backs up your Stream Deck profiles first, then removes the old plugin. It doesn't use the internet or need
rem administrator rights. Everything it does is below.
setlocal
set "SELF=%~f0"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$t = [IO.File]::ReadAllText($env:SELF); & ([scriptblock]::Create($t.Substring($t.LastIndexOf('#' + 'SCRIPT'))))" %*
echo.
if not defined NOPAUSE pause
exit /b

#SCRIPT
param(
  [string]$StreamDeck = "$env:APPDATA\Elgato\StreamDeck",
  [string]$BackupTo = "$env:APPDATA\GloryMouseUnlock\stream-deck-backup"
)
$ErrorActionPreference = "Stop"
trap { Write-Host ""; Write-Host "Something went wrong: $_" -ForegroundColor Red; if ($backup) { Write-Host "Your originals are in: $backup" }; exit 1 }
function Stop-Here($why) { Write-Host $why -ForegroundColor Yellow; exit 1 }
$old, $new = "com.antvenom.o2mini", "com.antvenom.glorymouseunlock"

if (Get-Process StreamDeck -ErrorAction SilentlyContinue) { Stop-Here "Quit Stream Deck first (right-click its tray icon, then Quit), then run this again. Nothing was changed." }
if (-not (Test-Path "$StreamDeck\Plugins\$new.sdPlugin\manifest.json")) { Stop-Here "Install the new GloryMouseUnlock plugin first, then quit Stream Deck and run this again. Nothing was changed." }

$folders = @(Get-ChildItem $StreamDeck -Directory -Filter "Profiles*")
$utf8 = New-Object System.Text.UTF8Encoding $false
$pattern = '"' + [regex]::Escape($old) + '(?=[".])'
$changes = @()
foreach ($f in $folders) {
  foreach ($file in Get-ChildItem $f.FullName -Recurse -File -Filter "manifest.json") {
    $text = [IO.File]::ReadAllText($file.FullName, $utf8)
    if ($text -match $pattern) {
      $buttons = [regex]::Matches($text, '"' + [regex]::Escape($old) + '\.').Count
      $changes += [pscustomobject]@{ Path = $file.FullName; Text = ($text -replace $pattern, "`"$new"); Buttons = $buttons }
    }
  }
}
$oldPlugin = "$StreamDeck\Plugins\$old.sdPlugin"
if (-not $changes -and -not (Test-Path $oldPlugin)) { "Nothing to move: no buttons use the old plugin."; return }

$backup = Join-Path $BackupTo (Get-Date -Format "yyyy-MM-dd HH-mm-ss")
New-Item -ItemType Directory -Force $backup | Out-Null
foreach ($f in $folders) { Copy-Item $f.FullName $backup -Recurse }
foreach ($c in $changes) { [IO.File]::WriteAllText($c.Path, $c.Text, $utf8) }
if (Test-Path $oldPlugin) {
  Copy-Item $oldPlugin $backup -Recurse
  Remove-Item $oldPlugin -Recurse -Force
}

"Moved $(($changes | Measure-Object Buttons -Sum).Sum) buttons to the new plugin. You can open Stream Deck now."
"Backup: $backup"
"To undo: quit Stream Deck, then copy the Profiles folder and the old plugin from the backup to where they were in $StreamDeck"
