# run_T23a.ps1 - T23a motor finder, ejection delay, logbook and go/no-go on the laptop (ADR-027). The owner asked for the tests in the cloud or on
# GitHub Actions, so nothing here is needed before the merge. The stages repeat here what the cloud and GitHub's machines measured:
#   env        versions                                                                                  -> results\T23a\env.json
#   engine     tools\run_T23a.py engine: every measured engine part, about five minutes                  -> results\T23a\engine.json
#   library    ranks the ThrustCurve.org snapshot of data\motors\thrustcurve with no connection          -> results\T23a\library.json (F3)
#   app        the installer of this code, built and installed into D:\rocket\install\T2 (run_T2's stages; about 20 minutes). Needs an engine
#              venv and a build venv, as every task since T2
#   e2e        the page run in the installed app over CDP (run_T6's launcher), in a data folder of its own  -> results\T23a\ui.json, ui\*.png
#   report     metrics.json with the code hash; summary.md
#   verify     verify_T23a
#   push       commit results\T23a and push
#   t23a       env, engine, library, app, e2e, report, verify, push: a full round of T23a's own checks
# Close other programs before e2e (timings).
# Usage (repo root):  powershell -ExecutionPolicy Bypass -File tools\run_T23a.ps1 -Stage t23a
# Logs: results\T23a\logs\<stage>.log
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('env', 'engine', 'library', 'app', 'e2e', 'report', 'verify', 'push', 't23a')]
    [string]$Stage,
    [string]$Venv = 'D:\rocket\venv',
    [string]$BuildVenv = 'D:\rocket\venv-t2',
    [string]$InstallDir = 'D:\rocket\install\T2',
    [int]$Port = 9333
)
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$out = Join-Path $repo 'results\T23a'
$logDir = Join-Path $out 'logs'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$env:PYTHONIOENCODING = 'utf-8'
$env:MPLBACKEND = 'Agg'
$env:ROCKET_PYTHON = Join-Path $Venv 'Scripts\python.exe'
$env:ROCKET_T23A_SOURCE = 'laptop'
$py = $env:ROCKET_PYTHON
$branch = 'task/T23a-flier-tools'
if (-not $env:PLAYWRIGHT_CORE) {
    $pwc = @('D:\flex\node_modules\playwright-core', 'D:\flex\playwright-core', 'D:\flex\foilstudio\node_modules\playwright-core') | Where-Object { Test-Path $_ } | Select-Object -First 1
    if ($pwc) { $env:PLAYWRIGHT_CORE = $pwc }
}

function Fail([string]$msg) { throw "run_T23a ${Stage}: FAIL - $msg" }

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

function Py([string]$s, [string[]]$more = @()) { Run-Logged "t23a_$s" $py (@('-u', 'tools\run_T23a.py', $s) + $more) }

function Stage-App {
    foreach ($s in @('venv', 'sidecar', 'tauri', 'installer')) { PS-File "app_$s" 'tools\run_T2.ps1' @('-Stage', $s, '-Venv', $Venv, '-VenvT2', $BuildVenv, '-InstallDir', $InstallDir) }
}

function Page-Run {
    # the run gets a data folder of its own: the made-up motors and the weather it needs, never yours
    $user = Join-Path $repo 'build\T23a_e2e\user'
    if (Test-Path $user) { Remove-Item -Recurse -Force $user }
    New-Item -ItemType Directory -Force -Path $user | Out-Null
    [IO.File]::WriteAllText((Join-Path $user 'online_data.json'), '{"enabled": false, "by": "run_T23a"}')
    $old = $env:ROCKETSTUDIO_USER_DATA
    $env:ROCKETSTUDIO_USER_DATA = $user
    try {
        Py 'e2edata'
        PS-File 'e2e' 'tools\run_T6.ps1' @('-Stage', 'e2e', '-Venv', $Venv, '-Port', "$Port", '-E2EScript', 'tools\t23a\e2e_T23a.cjs', '-E2EOutDir', 'results\T23a')
    } finally {
        if ($old) { $env:ROCKETSTUDIO_USER_DATA = $old } else { Remove-Item Env:\ROCKETSTUDIO_USER_DATA }
    }
}

function Stage-Push {
    $now = (git rev-parse --abbrev-ref HEAD)
    if ($now -ne $branch) { Fail "push: on branch $now, not $branch" }
    git add -- results/T23a
    if (@(git diff --cached --name-only).Count -gt 0) {
        git commit -q -m 'T23a: laptop results (MOT-05, MOT-06, FLT-23, FLT-24)'
        if ($LASTEXITCODE -ne 0) { Fail 'push: git commit failed' }
    }
    Run-Logged 'pull' 'git' @('pull', '--no-rebase', '--no-edit', 'origin', $branch)
    Run-Logged 'push' 'git' @('push', 'origin', "HEAD:$branch")
}

Push-Location $repo
try {
    if (-not (Test-Path $py)) { Fail "$py not found (engine venv; tools\setup_env.ps1)" }
    $steps = [ordered]@{
        'env' = { Py 'env' }; 'engine' = { Py 'engine' }; 'library' = { Py 'library' }; 'app' = { Stage-App }; 'e2e' = { Page-Run }
        'report' = { Py 'report' }; 'verify' = { PS-File 'verify_T23a' 'tools\verify_T23a.ps1' @() }; 'push' = { Stage-Push }
    }
    if ($Stage -ne 't23a') { & $steps[$Stage] }
    else {
        $failed = @()
        foreach ($k in $steps.Keys) { try { & $steps[$k] } catch { Write-Host "$_" -ForegroundColor Red; $failed += $k } }
        if ($failed) { Fail ("steps failed: " + ($failed -join ', ')) }
    }
    Write-Host "run_T23a ${Stage}: done" -ForegroundColor Green
} finally { Pop-Location }
