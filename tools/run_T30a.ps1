# run_T30a.ps1 - T30a flight computer test bench on the laptop (ADR-035). The owner asked for the tests in the cloud or on GitHub Actions, and no check of T30a needs the laptop: the stages here repeat what the cloud
# and GitHub's machines measured. What only the owner can do is a test with a real board: docs/flight_computer_bench.md.
#   env        versions                                                                                  -> results\T30a\env.json
#   engine     tools\run_T30a.py engine: every part, about 15 minutes, in real time. J2 (the serial port) needs a pair of ports, $env:ROCKET_PORT_PAIR = 'COM21,COM20' (tools\t30a\port_pair.ps1), and the
#              MAVLink part an environment with pymavlink 2.4.50, $env:ROCKET_PYMAVLINK; without them those parts fail and the others are kept      -> results\T30a\engine.json
#   app        the installer of this code, built and installed into D:\rocket\install\T2 (run_T2's stages; about 20 minutes)
#   sizes      a test in the packaged program, its size and its packages                                 -> results\T30a\sizes.json
#   e2e        the page run in the installed app over CDP (run_T6's launcher), with a new user folder    -> results\T30a\ui.json, ui\*.png
#   capture    every page and a test in the loop-back with a packet capture; needs an elevated PowerShell -> results\T30a\capture.json
#   report     metrics.json with the code hash; summary.md
#   verify     verify_T30a
#   push       commit results\T30a and push
#   t30a       env, engine, app, sizes, e2e, report, verify, push: a round without the capture
# The other tasks have scripts of their own. Close other programs before engine and e2e (timings).
# Usage (repo root):  powershell -ExecutionPolicy Bypass -File tools\run_T30a.ps1 -Stage t30a
# Logs: results\T30a\logs\<stage>.log
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('env', 'engine', 'app', 'sizes', 'e2e', 'capture', 'report', 'verify', 'push', 't30a')]
    [string]$Stage,
    [string]$Venv = 'D:\rocket\venv',
    [string]$BuildVenv = 'D:\rocket\venv-t2',
    [string]$InstallDir = 'D:\rocket\install\T2',
    [int]$Port = 9333
)
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$out = Join-Path $repo 'results\T30a'
$logDir = Join-Path $out 'logs'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$env:PYTHONIOENCODING = 'utf-8'
$env:MPLBACKEND = 'Agg'
$env:ROCKET_PYTHON = Join-Path $Venv 'Scripts\python.exe'
$env:ROCKET_T30A_SOURCE = 'laptop'
$py = $env:ROCKET_PYTHON
$branch = 'task/T30a-hil-bench'
if (-not $env:PLAYWRIGHT_CORE) {
    $pwc = @('D:\flex\node_modules\playwright-core', 'D:\flex\playwright-core', 'D:\flex\foilstudio\node_modules\playwright-core') | Where-Object { Test-Path $_ } | Select-Object -First 1
    if ($pwc) { $env:PLAYWRIGHT_CORE = $pwc }
}

function Fail([string]$msg) { throw "run_T30a ${Stage}: FAIL - $msg" }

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

function Py([string]$s, [string[]]$more = @()) { Run-Logged "t30a_$s" $py (@('-u', 'tools\run_T30a.py', $s) + $more) }

function Stage-App {
    foreach ($s in @('venv', 'sidecar', 'tauri', 'installer')) { PS-File "app_$s" 'tools\run_T2.ps1' @('-Stage', $s, '-Venv', $Venv, '-VenvT2', $BuildVenv, '-InstallDir', $InstallDir) }
}

function Stage-Sizes {
    Run-Logged 't30a_built' (Join-Path $BuildVenv 'Scripts\python.exe') @('-u', 'tools\t30a\built.py')
    Py 'sizes' @('results\T30a\logs\built.json')
}

function Page-Run([string]$name) {
    Py 'e2edata'                                  # a project with a flight, one with a kept test, and the code they belong to (logs\e2e_inputs.json)
    # a user folder of its own
    $user = Join-Path $env:TEMP ("rs_t30a_user_{0}" -f (Get-Random))
    New-Item -ItemType Directory -Force -Path $user | Out-Null
    [IO.File]::WriteAllText((Join-Path $user 'online_data.json'), '{"enabled": false, "by": "run_T30a"}')
    $old = $env:ROCKETSTUDIO_USER_DATA
    $env:ROCKETSTUDIO_USER_DATA = $user
    try { PS-File $name 'tools\run_T6.ps1' @('-Stage', 'e2e', '-Venv', $Venv, '-Port', "$Port", '-E2EScript', 'tools\t30a\e2e_T30a.cjs', '-E2EOutDir', 'results\T30a') }
    finally {
        if ($old) { $env:ROCKETSTUDIO_USER_DATA = $old } else { Remove-Item Env:\ROCKETSTUDIO_USER_DATA }
        Remove-Item $user -Recurse -Force -ErrorAction SilentlyContinue
    }
}

function Stage-Push {
    $now = (git rev-parse --abbrev-ref HEAD)
    if ($now -ne $branch) { Fail "push: on branch $now, not $branch" }
    git add -- results/T30a
    if (@(git diff --cached --name-only).Count -gt 0) {
        git commit -q -m 'T30a: laptop results'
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
        'app' = { Stage-App }; 'sizes' = { Stage-Sizes }; 'e2e' = { Page-Run 'e2e' }; 'capture' = { Py 'capture' }
        'report' = { Py 'report' }; 'verify' = { PS-File 'verify_T30a' 'tools\verify_T30a.ps1' @() }; 'push' = { Stage-Push }
    }
    if ($Stage -ne 't30a') { & $steps[$Stage] }
    else {
        $failed = @()
        foreach ($k in $steps.Keys | Where-Object { $_ -ne 'capture' }) { try { & $steps[$k] } catch { Write-Host "$_" -ForegroundColor Red; $failed += $k } }
        if ($failed) { Fail ("steps failed: " + ($failed -join ', ')) }
    }
    Write-Host "run_T30a ${Stage}: done" -ForegroundColor Green
} finally { Pop-Location }
