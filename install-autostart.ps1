$ErrorActionPreference = "Stop"
$baseDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$vbsPath = Join-Path $baseDir "start-daemon.vbs"
$startupDir = [Environment]::GetFolderPath("Startup")
$lnkPath = Join-Path $startupDir "ESP32-AI-Indicator.lnk"

$wsh = New-Object -ComObject WScript.Shell
$sc = $wsh.CreateShortcut($lnkPath)
$sc.TargetPath = "wscript.exe"
$sc.Arguments = "//nologo `"$vbsPath`""
$sc.WorkingDirectory = $baseDir
$sc.Description = "ESP32 Workbench + AI Agent LED Indicator Daemon"
$sc.Save()

Write-Host "Installed startup shortcut: $lnkPath"
