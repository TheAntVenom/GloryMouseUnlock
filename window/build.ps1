# Builds the desktop window with the C# compiler that comes with Windows, so nothing has to be installed.
#   powershell -ExecutionPolicy Bypass -File window\build.ps1 -Out release\GloryMouseUnlock\GloryMouseUnlock.exe
param([Parameter(Mandatory)][string]$Out, [string[]]$More = @())  # -More: extra compiler options
$ErrorActionPreference = "Stop"
$net = "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319"
$libraries = "PresentationFramework", "PresentationCore", "WindowsBase", "UIAutomationProvider", "UIAutomationTypes" | ForEach-Object { "/r:$net\WPF\$_.dll" }
$files = "icon.ico", "mouse.png", "Styles.xaml" | ForEach-Object { "/resource:$PSScriptRoot\$_,$_" }
$sources = Get-ChildItem $PSScriptRoot\*.cs | ForEach-Object FullName
& "$net\csc.exe" /nologo /target:winexe /platform:anycpu /optimize+ /warn:4 /codepage:65001 "/out:$Out" "/win32icon:$PSScriptRoot\icon.ico" `
    $libraries $files /r:System.Xaml.dll /r:System.Web.Extensions.dll /r:System.Windows.Forms.dll /r:System.Drawing.dll $More $sources
if ($LASTEXITCODE) { throw "the window didn't build" }
