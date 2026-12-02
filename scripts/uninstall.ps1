<#
.SYNOPSIS
  Remove Flow Assistant: stop the service, remove start-at-login, the plugin link and the toast registration.

.PARAMETER RemoveData
  Also delete %LOCALAPPDATA%\FlowAssistant (config, scheduled items, logs).
.PARAMETER RemoveVenv
  Also delete the project's .venv.
#>
[CmdletBinding()]
param([switch]$RemoveData, [switch]$RemoveVenv)
$ErrorActionPreference = 'Stop'

$Root       = Split-Path -Parent $PSScriptRoot
$DataDir    = Join-Path $env:LOCALAPPDATA 'FlowAssistant'
$PluginLink = Join-Path $env:APPDATA 'FlowLauncher\Plugins\FlowAssistant'

$svcFile = Join-Path $DataDir 'service.json'
$Venv = Join-Path $Root '.venv'
$procs = @(Get-CimInstance Win32_Process -Filter "Name like 'python%'" |
    Where-Object { $_.CommandLine -like "*$Venv*" -and $_.CommandLine -like '*-m flow_assistant*' })
if ($procs.Count) {
    $procs | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
    Write-Host "Stopped service (pid $($procs.ProcessId -join ', '))"
} else { Write-Host "Service not running" }
if (Test-Path $svcFile) {
    Remove-Item $svcFile -ErrorAction SilentlyContinue
}

Remove-ItemProperty -Path 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run' -Name 'FlowAssistant' -ErrorAction SilentlyContinue
Write-Host "Removed start at login"

if (Test-Path $PluginLink) {
    $item = Get-Item $PluginLink -Force
    if ($item.LinkType -in @('Junction', 'SymbolicLink')) {
        $item.Delete()
        Write-Host "Removed plugin link (restart Flow Launcher to unload it)"
    } else {
        Write-Host "$PluginLink is a real folder, not our link; left it alone" -ForegroundColor Yellow
    }
}

Remove-Item 'HKCU:\Software\Classes\AppUserModelId\FlowAssistant.Service' -Recurse -ErrorAction SilentlyContinue
Write-Host "Removed toast registration"

if ($RemoveData -and (Test-Path $DataDir)) {
    Remove-Item $DataDir -Recurse -Force
    Write-Host "Deleted $DataDir"
}
if ($RemoveVenv -and (Test-Path (Join-Path $Root '.venv'))) {
    Remove-Item (Join-Path $Root '.venv') -Recurse -Force
    Write-Host "Deleted .venv"
}
