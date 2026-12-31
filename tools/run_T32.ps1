# run_T32.ps1 - version 1.0 on the laptop (ADR-036). The owner asked for the tests in the cloud or on GitHub Actions; the stages here repeat what those machines measured, and add what only the laptop has: its
# graphics unit, and the installer that carries the ThrustCurve.org motors (ADR-010: only the laptop's build holds them; GitHub's is made without).
#   env        versions                                                                                  -> results\T32\env.json
#   engine     tools\run_T32.py engine: every part, about 10 minutes                                     -> results\T32\engine.json
#   app        the installer of this code, built and installed into D:\rocket\install\T2 (run_T2's stages; about 20 minutes)
#   sizes      the help, the examples and the pages in the package, its size and its packages            -> results\T32\sizes.json
#   e2e        the page run in the installed app over CDP (run_T6's launcher), its five parts one after the other, each with a new user folder     -> results\T32\ui.json, ui\*.png
#   fps        its last part alone: typing, page switch and drawing on this computer's graphics          -> results\T32\laptop_speed.json
#   capture    every page with a packet capture; needs an elevated PowerShell                            -> results\T32\capture.json
#   report     metrics.json with the code hash; summary.md
#   verify     verify_T32
#   push       commit results\T32 and push
#   t32        env, engine, app, sizes, e2e, report, verify, push: a round without the capture
# The clean install needs a Windows account that never had the app: tools\t32\clean_install.ps1.
# The other tasks have scripts of their own. Close other programs before e2e and fps (timings).
# Usage (repo root):  powershell -ExecutionPolicy Bypass -File tools\run_T32.ps1 -Stage t32
# Logs: results\T32\logs\<stage>.log
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('env', 'engine', 'app', 'sizes', 'e2e', 'fps', 'capture', 'report', 'verify', 'push', 't32')]
    [string]$Stage,
    [string]$Venv = 'D:\rocket\venv',
    [string]$BuildVenv = 'D:\rocket\venv-t2',
    [string]$InstallDir = 'D:\rocket\install\T2',
    [int]$Port = 9333
)
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$out = Join-Path $repo 'results\T32'
$logDir = Join-Path $out 'logs'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$env:PYTHONIOENCODING = 'utf-8'
$env:MPLBACKEND = 'Agg'
$env:ROCKET_PYTHON = Join-Path $Venv 'Scripts\python.exe'
$env:ROCKET_T32_SOURCE = 'laptop'
$py = $env:ROCKET_PYTHON
$branch = 'task/T32-v10-release'
if (-not $env:PLAYWRIGHT_CORE) {
    $pwc = @('D:\flex\node_modules\playwright-core', 'D:\flex\playwright-core', 'D:\flex\foilstudio\node_modules\playwright-core') | Where-Object { Test-Path $_ } | Select-Object -First 1
    if ($pwc) { $env:PLAYWRIGHT_CORE = $pwc }
}

function Fail([string]$msg) { throw "run_T32 ${Stage}: FAIL - $msg" }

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

function Py([string]$s, [string[]]$more = @()) { Run-Logged "t32_$s" $py (@('-u', 'tools\run_T32.py', $s) + $more) }

function Stage-App {
    foreach ($s in @('venv', 'sidecar', 'tauri', 'installer')) { PS-File "app_$s" 'tools\run_T2.ps1' @('-Stage', $s, '-Venv', $Venv, '-VenvT2', $BuildVenv, '-InstallDir', $InstallDir) }
}

function Stage-Sizes {
    Run-Logged 't32_built' $py @('-u', 'tools\t32\built.py')
    Py 'sizes' @('results\T32\logs\built.json')
}

function Page-Run([string]$part) {
    Py 'e2edata'                                  # the project with something on every page (build\t32\e2e_inputs.json), made once for this code
    # a user folder of its own
    $user = Join-Path $env:TEMP ("rs_t32_user_{0}" -f (Get-Random))
    New-Item -ItemType Directory -Force -Path $user | Out-Null
    [IO.File]::WriteAllText((Join-Path $user 'online_data.json'), '{"enabled": false, "by": "run_T32"}')
    $old = $env:ROCKETSTUDIO_USER_DATA
    $env:ROCKETSTUDIO_USER_DATA = $user
    $env:ROCKET_T32_SHARE = $part
    try { PS-File "e2e_$part" 'tools\run_T6.ps1' @('-Stage', 'e2e', '-Venv', $Venv, '-Port', "$Port", '-E2EScript', 'tools\t32\e2e_T32.cjs', '-E2EOutDir', 'results\T32') }
    finally {
        Remove-Item Env:\ROCKET_T32_SHARE
        if ($old) { $env:ROCKETSTUDIO_USER_DATA = $old } else { Remove-Item Env:\ROCKETSTUDIO_USER_DATA }
        Remove-Item $user -Recurse -Force -ErrorAction SilentlyContinue
    }
}

function Stage-E2E {
    $bad = @()
    foreach ($p in @('a', 'b', 'c', 'd', 'e')) { try { Page-Run $p } catch { Write-Host "$_" -ForegroundColor Red; $bad += $p } }
    Py 'join' @(@('a', 'b', 'c', 'd', 'e') | ForEach-Object { "results\T32\parts\ui_$_.json" })
    if ($bad) { Fail "the page run found something in part $($bad -join ', ')" }
}

function Stage-Push {
    $now = (git rev-parse --abbrev-ref HEAD)
    if ($now -ne $branch) { Fail "push: on branch $now, not $branch" }
    git add -- results/T32
    if (@(git diff --cached --name-only).Count -gt 0) {
        git commit -q -m 'T32: laptop results'
        if ($LASTEXITCODE -ne 0) { Fail 'push: git commit failed' }
    }
    Run-Logged 'pull' 'git' @('pull', '--no-rebase', '--no-edit', 'origin', $branch)
    Run-Logged 'push' 'git' @('push', 'origin', "HEAD:$branch")
}

Push-Location $repo
try {
    if (-not (Test-Path $py)) { Fail "$py not found (engine venv; tools\setup_env.ps1)" }
    $steps = [ordered]@{
        'env' = { Py 'env' }; 'engine' = { Py 'engine' }
        'app' = { Stage-App }; 'sizes' = { Stage-Sizes }; 'e2e' = { Stage-E2E }
        'report' = { Py 'report' }; 'verify' = { PS-File 'verify_T32' 'tools\verify_T32.ps1' @() }; 'push' = { Stage-Push }
    }
    if ($Stage -eq 'fps') { Page-Run 'e'; Py 'laptop_speed' }
    elseif ($Stage -eq 'capture') { Py 'capture' }
    elseif ($Stage -ne 't32') { & $steps[$Stage] }
    else {
        $failed = @()
        foreach ($k in $steps.Keys) { try { & $steps[$k] } catch { Write-Host "$_" -ForegroundColor Red; $failed += $k } }
        if ($failed) { Fail ("steps failed: " + ($failed -join ', ')) }
    }
    Write-Host "run_T32 ${Stage}: done" -ForegroundColor Green
} finally { Pop-Location }
