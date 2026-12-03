<#
.SYNOPSIS
  Install Fermi: venv + dependencies, Flow Launcher plugin link, start-at-login, then start it.

.PARAMETER Python
  Path to a Python 3.14+ interpreter. Defaults to `py -3.14`.
.PARAMETER NoAutostart
  Don't register the service to start at login.
.PARAMETER NoStart
  Don't start the service now.
#>
[CmdletBinding()]
param(
    [string]$Python = "",
    [switch]$NoAutostart,
    [switch]$NoStart
)
$ErrorActionPreference = 'Stop'

$Root        = Split-Path -Parent $PSScriptRoot
$Venv        = Join-Path $Root '.venv'
$VenvPy      = Join-Path $Venv 'Scripts\python.exe'
$VenvPyw     = Join-Path $Venv 'Scripts\pythonw.exe'
$DataDir     = Join-Path $env:LOCALAPPDATA 'Fermi'
$FlowDir     = Join-Path $env:APPDATA 'FlowLauncher'
$PluginSrc   = Join-Path $Root 'plugin'
$PluginLink  = Join-Path $FlowDir 'Plugins\Fermi'
$RunKey      = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run'
$RunName     = 'Fermi'
$OldDataDir  = Join-Path $env:LOCALAPPDATA 'FlowAssistant'

function Write-Step($msg) { Write-Host "==> $msg" -ForegroundColor Cyan }
function Write-Warn($msg) { Write-Host "  ! $msg" -ForegroundColor Yellow }
function Write-Utf8NoBom($path, $text) { [IO.File]::WriteAllText($path, $text, [Text.UTF8Encoding]::new($false)) }

function Stop-Service-IfRunning {
    # Match by command line: the venv's pythonw.exe is a launcher that starts the real interpreter as a child
    # with the same command line, and service.json may be missing or stale.
    $procs = @(Get-CimInstance Win32_Process -Filter "Name like 'python%'" |
        Where-Object { $_.CommandLine -like "*$Venv*" -and ($_.CommandLine -like '*-m fermi*' -or $_.CommandLine -like '*-m flow_assistant*') })
    if ($procs.Count) {
        Write-Step "Stopping running service (pid $($procs.ProcessId -join ', '))"
        $procs | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
        Start-Sleep -Milliseconds 500
    }
    Remove-Item (Join-Path $DataDir 'service.json') -ErrorAction SilentlyContinue
    Remove-Item (Join-Path $OldDataDir 'service.json') -ErrorAction SilentlyContinue
}

function Remove-OldInstall {
    # Before the rename to Fermi the project was called Flow Assistant. Move its data over and remove its
    # plugin link, start-at-login entry and toast registration. Safe to run when there is nothing to migrate.
    if ((Test-Path $OldDataDir) -and -not (Test-Path $DataDir)) {
        Write-Step "Moving $OldDataDir to $DataDir"
        Move-Item $OldDataDir $DataDir
    }
    $oldLink = Join-Path $FlowDir 'Plugins\FlowAssistant'
    if (Test-Path $oldLink) {
        $item = Get-Item $oldLink -Force
        if ($item.LinkType -in @('Junction', 'SymbolicLink')) { $item.Delete(); Write-Host "    Removed old plugin link $oldLink" }
    }
    # Flow keeps a plugin's settings (model, thinking) in a folder named after the plugin's Name.
    $oldSettings = Join-Path $FlowDir 'Settings\Plugins\Assistant'
    $newSettings = Join-Path $FlowDir 'Settings\Plugins\Fermi'
    if ((Test-Path $oldSettings) -and -not (Test-Path $newSettings)) { Copy-Item $oldSettings $newSettings -Recurse }
    Remove-ItemProperty -Path $RunKey -Name 'FlowAssistant' -ErrorAction SilentlyContinue
    Remove-Item 'HKCU:\Software\Classes\AppUserModelId\FlowAssistant.Service' -Recurse -ErrorAction SilentlyContinue
    if (Test-Path $VenvPy) { & $VenvPy -m pip uninstall --quiet --yes flow-assistant 2>$null | Out-Null }
}

# 1. Python ------------------------------------------------------------------------------
Write-Step "Finding Python 3.14+"
if (-not $Python) {
    if (-not (Get-Command py -ErrorAction SilentlyContinue)) { throw "The 'py' launcher wasn't found. Pass -Python <path to python.exe 3.14+>." }
    $Python = (& py -3.14 -c "import sys; print(sys.executable)" 2>$null)
    if (-not $Python) { throw "Python 3.14 not found via 'py -3.14'. Install it or pass -Python." }
}
$ver = & $Python -c "import sys; print('%d.%d' % sys.version_info[:2])"
if ([version]$ver -lt [version]'3.14') { throw "Python $ver at $Python is too old; 3.14+ is required." }
Write-Host "    $Python ($ver)"

# 2. venv + dependencies ---------------------------------------------------------------------
Stop-Service-IfRunning
Remove-OldInstall
if (-not (Test-Path $VenvPy)) {
    Write-Step "Creating venv at $Venv"
    & $Python -m venv $Venv
}
Write-Step "Installing dependencies"
& $VenvPy -m pip install --quiet --upgrade pip
& $VenvPy -m pip install --quiet -e "$Root[dev]"
if ($LASTEXITCODE -ne 0) { throw "pip install failed" }

# 3. Data dir + install.json (tells the plugin how to start the service) ---------------------
New-Item -ItemType Directory -Force -Path $DataDir | Out-Null
$install = @{ command = @($VenvPyw, '-m', 'fermi'); root = $Root } | ConvertTo-Json
Write-Utf8NoBom (Join-Path $DataDir 'install.json') $install

# 4. Flow Launcher plugin -------------------------------------------------------------------
Write-Step "Linking plugin into Flow Launcher"
$restartFlow = $false
if (-not (Test-Path (Join-Path $FlowDir 'Plugins'))) {
    Write-Warn "Flow Launcher plugins folder not found at $FlowDir\Plugins. Skipping plugin link."
} else {
    if (Test-Path $PluginLink) {
        $item = Get-Item $PluginLink -Force
        if ($item.LinkType -in @('Junction', 'SymbolicLink')) {
            if ($item.Target -ne $PluginSrc -and "$($item.Target)" -ne $PluginSrc) { $restartFlow = $true }
            $item.Delete()
        } else {
            throw "$PluginLink exists and is a real folder, not a link. Remove it and re-run."
        }
    } else {
        $restartFlow = $true
    }
    New-Item -ItemType Junction -Path $PluginLink -Target $PluginSrc | Out-Null
    Write-Host "    $PluginLink -> $PluginSrc"

    # Flow Launcher uses one Python for all Python plugins; ours needs 3.14+.
    $settingsFile = Join-Path $FlowDir 'Settings\Settings.json'
    if (Test-Path $settingsFile) {
        $flowPy = (Get-Content $settingsFile -Raw | ConvertFrom-Json).PluginSettings.PythonExecutablePath
        if (-not $flowPy) {
            Write-Warn "Flow Launcher has no Python configured; it would download Python 3.11, which is too old."
            Write-Warn "Set Flow Settings > General > Python path to a 3.14+ pythonw.exe (e.g. $Python -> pythonw.exe)."
        } else {
            $flowVer = & $flowPy.Replace('pythonw.exe', 'python.exe') -c "import sys; print('%d.%d' % sys.version_info[:2])" 2>$null
            if ($flowVer -and [version]$flowVer -lt [version]'3.14') {
                Write-Warn "Flow Launcher uses Python $flowVer ($flowPy). The plugin needs 3.14+; change it in Flow Settings > General > Python path."
            } else {
                Write-Host "    Flow Launcher Python: $flowPy ($flowVer)"
            }
        }
    }
}

# 5. Start at login ---------------------------------------------------------------------------
if ($NoAutostart) {
    Remove-ItemProperty -Path $RunKey -Name $RunName -ErrorAction SilentlyContinue
} else {
    Write-Step "Registering start at login (HKCU Run key)"
    Set-ItemProperty -Path $RunKey -Name $RunName -Value "`"$VenvPyw`" -m fermi"
}

# 6. Start ----------------------------------------------------------------------------------
if (-not $NoStart) {
    Write-Step "Starting the service"
    Start-Process -FilePath $VenvPyw -ArgumentList '-m', 'fermi' -WorkingDirectory $DataDir
    $svcFile = Join-Path $DataDir 'service.json'
    for ($i = 0; $i -lt 30 -and -not (Test-Path $svcFile); $i++) { Start-Sleep -Milliseconds 500 }
    if (Test-Path $svcFile) {
        & $VenvPy -m fermi status
    } else {
        Write-Warn "The service didn't start within 15 s. Check $DataDir\logs\assistant.log"
    }
}

Write-Host ""
Write-Host "Config: $DataDir\config.toml   Logs: $DataDir\logs" -ForegroundColor Green
if ($restartFlow -and (Get-Process 'Flow.Launcher' -ErrorAction SilentlyContinue)) {
    Write-Host "Restart Flow Launcher once so it loads the new plugin (right-click tray icon > Exit, then start it)." -ForegroundColor Yellow
}
Write-Host "Then type:  fermi set a timer for 1 minute" -ForegroundColor Green
