$startupDir = [Environment]::GetFolderPath("Startup")
$lnkPath = Join-Path $startupDir "ESP32-AI-Indicator.lnk"
if (Test-Path $lnkPath) {
  Remove-Item -Force $lnkPath
  Write-Host "Removed startup shortcut: $lnkPath"
} else {
  Write-Host "Startup shortcut not found: $lnkPath"
}
