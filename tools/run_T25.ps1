# run_T25.ps1 - T25 Workspace and v0.5 on the laptop (ADR-025). The owner asked for the tests in the cloud or on GitHub Actions, and no check of
# T25 needs the laptop: the stages here repeat what the cloud and GitHub's machines measured.
#   env        versions                                                                                  -> results\T25\env.json
#   engine     tools\run_T25.py engine: every measured engine part, about two minutes                    -> results\T25\engine.json
#   app        the installer of this code, built and installed into D:\rocket\install\T2 (run_T2's stages; about 20 minutes). Needs an engine
#              venv and a build venv, as every task since T2
#   e2e        the page run in the installed app over CDP (run_T6's launcher), with a new user folder     -> results\T25\ui.json, ui\*.png
#   capture    the installed app with a plugin that tries to connect and the agent server on, network recorded; needs an administrator
#              PowerShell and a network                                                                  -> results\T25\capture.json
#   report     metrics.json with the code hash; summary.md
#   verify     verify_T25
#   push       commit results\T25 and push
#   t25        env, engine, app, e2e, capture, report, verify, push: a full round of T25's own checks
# The engine venv also needs engine\requirements-notebook.txt (pandas; not part of the app).
# Everything before T24 is measured by run_T23.ps1, T24 by run_T24.ps1. Close other programs before e2e (timings).
# Usage (repo root):  powershell -ExecutionPolicy Bypass -File tools\run_T25.ps1 -Stage t25
# Logs: results\T25\logs\<stage>.log
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('env', 'engine', 'app', 'e2e', 'capture', 'report', 'verify', 'push', 't25')]
    [string]$Stage,
    [string]$Venv = 'D:\rocket\venv',
    [string]$BuildVenv = 'D:\rocket\venv-t2',
    [string]$InstallDir = 'D:\rocket\install\T2',
    [int]$Port = 9333
)
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$out = Join-Path $repo 'results\T25'
$logDir = Join-Path $out 'logs'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$env:PYTHONIOENCODING = 'utf-8'
$env:MPLBACKEND = 'Agg'
$env:ROCKET_PYTHON = Join-Path $Venv 'Scripts\python.exe'
$env:ROCKET_T25_SOURCE = 'laptop'
$py = $env:ROCKET_PYTHON
$branch = 'task/T25-workspace-v05'
if (-not $env:PLAYWRIGHT_CORE) {
    $pwc = @('D:\flex\node_modules\playwright-core', 'D:\flex\playwright-core', 'D:\flex\foilstudio\node_modules\playwright-core') | Where-Object { Test-Path $_ } | Select-Object -First 1
    if ($pwc) { $env:PLAYWRIGHT_CORE = $pwc }
}

function Fail([string]$msg) { throw "run_T25 ${Stage}: FAIL - $msg" }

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

function Py([string]$s, [string[]]$more = @()) { Run-Logged "t25_$s" $py (@('-u', 'tools\run_T25.py', $s) + $more) }

function Stage-App {
    foreach ($s in @('venv', 'sidecar', 'tauri', 'installer')) { PS-File "app_$s" 'tools\run_T2.ps1' @('-Stage', $s, '-Venv', $Venv, '-VenvT2', $BuildVenv, '-InstallDir', $InstallDir) }
}

function Page-Run([string]$name) {
    Py 'e2edata'                                  # the copy of a killed app, a rocket and a static fire (logs\e2e_inputs.json)
    # a user folder of its own: the run copies plugins, trusts them and changes every setting
    $user = Join-Path $env:TEMP ("rs_t25_user_{0}" -f (Get-Random))
    New-Item -ItemType Directory -Force -Path $user | Out-Null
    [IO.File]::WriteAllText((Join-Path $user 'online_data.json'), '{"enabled": false, "by": "run_T25"}')
    $old = $env:ROCKETSTUDIO_USER_DATA
    $env:ROCKETSTUDIO_USER_DATA = $user
    try { PS-File $name 'tools\run_T6.ps1' @('-Stage', 'e2e', '-Venv', $Venv, '-Port', "$Port", '-E2EScript', 'tools\t25\e2e_T25.cjs', '-E2EOutDir', 'results\T25') }
    finally {
        if ($old) { $env:ROCKETSTUDIO_USER_DATA = $old } else { Remove-Item Env:\ROCKETSTUDIO_USER_DATA }
        Remove-Item $user -Recurse -Force -ErrorAction SilentlyContinue
    }
}

function Stage-Push {
    $now = (git rev-parse --abbrev-ref HEAD)
    if ($now -ne $branch) { Fail "push: on branch $now, not $branch" }
    git add -- results/T25
    if (@(git diff --cached --name-only).Count -gt 0) {
        git commit -q -m 'T25: laptop results'
        if ($LASTEXITCODE -ne 0) { Fail 'push: git commit failed' }
    }
    Run-Logged 'pull' 'git' @('pull', '--no-rebase', '--no-edit', 'origin', $branch)
    Run-Logged 'push' 'git' @('push', 'origin', "HEAD:$branch")
}

Push-Location $repo
try {
    if (-not (Test-Path $py)) { Fail "$py not found (engine venv; tools\setup_env.ps1)" }
    $steps = [ordered]@{
        'env' = { Py 'env' }; 'engine' = { Py 'engine' }; 'app' = { Stage-App }; 'e2e' = { Page-Run 'e2e' }; 'capture' = { Py 'capture' }
        'report' = { Py 'report' }; 'verify' = { PS-File 'verify_T25' 'tools\verify_T25.ps1' @() }; 'push' = { Stage-Push }
    }
    if ($Stage -ne 't25') { & $steps[$Stage] }
    else {
        $failed = @()
        foreach ($k in $steps.Keys) { try { & $steps[$k] } catch { Write-Host "$_" -ForegroundColor Red; $failed += $k } }
        if ($failed) { Fail ("steps failed: " + ($failed -join ', ')) }
    }
    Write-Host "run_T25 ${Stage}: done" -ForegroundColor Green
} finally { Pop-Location }
