# run_T32a.ps1 - the improvements before T33 on the laptop (ADR-037). The owner asked for the tests in the cloud; the stages here repeat them, and add what only the laptop has: the installer with the
# ThrustCurve.org motors (ADR-010) and its graphics unit.
#   engine     tools\run_T32a.py: every part but signing and mac, which use Linux tools (osslsigncode, clang) -> results\T32a\engine.json. The .ork part needs OpenRocket 24.12's jar: $env:ROCKET_OR_JAR
#   app        the installer of this code, built and installed into D:\rocket\install\T2 (run_T2's stages; about 20 minutes)
#   e2e        the page run (tools\t32a\page.py): the development engine and this computer's Chromium        -> results\T32a\ui.json, ui\*.png
#   verify     verify_T32a
#   push       commit results\T32a and push
# Usage (repo root):  powershell -ExecutionPolicy Bypass -File tools\run_T32a.ps1 -Stage engine
# Logs: results\T32a\logs\<stage>.log
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('engine', 'app', 'e2e', 'verify', 'push')]
    [string]$Stage,
    [string]$Venv = 'D:\rocket\venv',
    [string]$BuildVenv = 'D:\rocket\venv-t2',
    [string]$InstallDir = 'D:\rocket\install\T2'
)
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$out = Join-Path $repo 'results\T32a'
$logDir = Join-Path $out 'logs'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$env:PYTHONIOENCODING = 'utf-8'
$env:MPLBACKEND = 'Agg'
$env:ROCKET_PYTHON = Join-Path $Venv 'Scripts\python.exe'
$env:ROCKET_T32A_SOURCE = 'laptop'
$py = $env:ROCKET_PYTHON
$branch = (git -C $repo rev-parse --abbrev-ref HEAD)
if (-not $env:PLAYWRIGHT_CORE) {
    $pwc = @('D:\flex\node_modules\playwright-core', 'D:\flex\playwright-core', 'D:\flex\foilstudio\node_modules\playwright-core') | Where-Object { Test-Path $_ } | Select-Object -First 1
    if ($pwc) { $env:PLAYWRIGHT_CORE = $pwc }
}

function Fail([string]$msg) { throw "run_T32a ${Stage}: FAIL - $msg" }

function Run-Logged([string]$name, [string]$file, [string[]]$argv) {
    $log = Join-Path $logDir "$name.log"
    Write-Host "== $name ==  ($file $($argv -join ' '))" -ForegroundColor Cyan
    $old = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    [IO.File]::WriteAllText($log, '')
    & $file @argv 2>&1 | ForEach-Object { $line = "$_"; Write-Host $line; [IO.File]::AppendAllText($log, $line + "`r`n") }
    $code = $LASTEXITCODE
    $ErrorActionPreference = $old
    if ($code -ne 0) { Fail "$name exited with $code (log: $log)" }
}

function PS-File([string]$name, [string]$script, [string[]]$more) {
    Run-Logged $name 'powershell' (@('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', (Join-Path $repo $script)) + $more)
}

$parts = @('drag', 'own_engines', 'rocketpy', 'burn_rates', 'bench', 'plugins', 'tank', 'turbulence', 'igniter', 'ork', 'unchanged', 'api')

function Stage-App {
    foreach ($s in @('venv', 'sidecar', 'tauri', 'installer')) { PS-File "app_$s" 'tools\run_T2.ps1' @('-Stage', $s, '-Venv', $Venv, '-VenvT2', $BuildVenv, '-InstallDir', $InstallDir) }
}

function Stage-Push {
    if ($branch -eq 'main') { Fail 'push: on branch main; results go to a task branch' }
    git add -- results/T32a
    if (@(git diff --cached --name-only).Count -gt 0) {
        git commit -q -m 'T32a: laptop results'
        if ($LASTEXITCODE -ne 0) { Fail 'push: git commit failed' }
    }
    Run-Logged 'pull' 'git' @('pull', '--no-rebase', '--no-edit', 'origin', $branch)
    Run-Logged 'push' 'git' @('push', 'origin', "HEAD:$branch")
}

Push-Location $repo
try {
    if (-not (Test-Path $py)) { Fail "$py not found (engine venv; tools\setup_env.ps1)" }
    switch ($Stage) {
        'engine' { Run-Logged 't32a_engine' $py (@('-u', 'tools\run_T32a.py') + $parts) }
        'app' { Stage-App }
        'e2e' { Run-Logged 't32a_e2e' $py @('-u', 'tools\t32a\page.py') }
        'verify' { PS-File 'verify_T32a' 'tools\verify_T32a.ps1' @() }
        'push' { Stage-Push }
    }
    Write-Host "run_T32a ${Stage}: done" -ForegroundColor Green
} finally { Pop-Location }
