# run_T21a.ps1 - T21a a propellant per grain segment and the core Mach alert on the laptop (ADR-026). The owner asked for the tests in the cloud or on
# GitHub Actions, and no check of T21a needs the laptop: the stages here repeat what the cloud and GitHub's machines measured.
#   env        versions                                                                                  -> results\T21a\env.json
#   engine     tools\run_T21a.py engine: every measured engine part, about two minutes                    -> results\T21a\engine.json
#   openmotor  dev-only: openMotor (T8's venv and pinned checkout) on five .ric files, then run_T21a.py openmotor
#                                                                                                        -> results\T21a\openmotor.json
#   app        the installer of this code, built and installed into D:\rocket\install\T2 (run_T2's stages; about 20 minutes). Needs an engine
#              venv and a build venv, as every task since T2
#   e2e        the page run in the installed app over CDP (run_T6's launcher), with a new user folder     -> results\T21a\ui.json, ui\*.png
#   report     metrics.json with the code hash; summary.md
#   verify     verify_T21a
#   push       commit results\T21a and push
#   t21a       env, engine, openmotor, app, e2e, report, verify, push: a full round of T21a's own checks
# The other tasks have scripts of their own. Close other programs before engine and e2e (timings).
# Usage (repo root):  powershell -ExecutionPolicy Bypass -File tools\run_T21a.ps1 -Stage t21a
# Logs: results\T21a\logs\<stage>.log
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('env', 'engine', 'openmotor', 'app', 'e2e', 'report', 'verify', 'push', 't21a')]
    [string]$Stage,
    [string]$Venv = 'D:\rocket\venv',
    [string]$BuildVenv = 'D:\rocket\venv-t2',
    [string]$InstallDir = 'D:\rocket\install\T2',
    [int]$Port = 9333,
    [string]$VenvOM = 'D:\rocket\venv-om',
    [string]$OpenMotorDir = 'D:\rocket\ref\openMotor'
)
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$out = Join-Path $repo 'results\T21a'
$logDir = Join-Path $out 'logs'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$env:PYTHONIOENCODING = 'utf-8'
$env:MPLBACKEND = 'Agg'
$env:ROCKET_PYTHON = Join-Path $Venv 'Scripts\python.exe'
$env:ROCKET_T21A_SOURCE = 'laptop'
$py = $env:ROCKET_PYTHON
$branch = 'task/T21a-solid-ext'
if (-not $env:PLAYWRIGHT_CORE) {
    $pwc = @('D:\flex\node_modules\playwright-core', 'D:\flex\playwright-core', 'D:\flex\foilstudio\node_modules\playwright-core') | Where-Object { Test-Path $_ } | Select-Object -First 1
    if ($pwc) { $env:PLAYWRIGHT_CORE = $pwc }
}

function Fail([string]$msg) { throw "run_T21a ${Stage}: FAIL - $msg" }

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

function Py([string]$s, [string[]]$more = @()) { Run-Logged "t21a_$s" $py (@('-u', 'tools\run_T21a.py', $s) + $more) }

function Stage-OpenMotor {
    # dev-only (PLAN 8.4): T8's openMotor venv and pinned checkout, made by run_T8 -Stage openmotor when missing; openMotor is GPL-3.0 and never bundled
    $pyOM = Join-Path $VenvOM 'Scripts\python.exe'
    if (-not (Test-Path $pyOM) -or -not (Test-Path (Join-Path $OpenMotorDir '.git'))) {
        PS-File 't8_openmotor' 'tools\run_T8.ps1' @('-Stage', 'openmotor', '-Venv', $Venv, '-VenvOM', $VenvOM, '-OpenMotorDir', $OpenMotorDir)
    }
    $files = @('bates_knsb.ric', 'finocyl_apcp.ric', 'moon_apcp.ric', 'bates_knsb_erosion.ric', 'finocyl_apcp_erosion.ric') | ForEach-Object { Join-Path $repo "engine\tests\data\ric\$_" }
    Run-Logged 'om_run' $pyOM (@('-u', (Join-Path $repo 'tools\t8\openmotor_run.py'), $OpenMotorDir, (Join-Path $logDir 'openmotor_raw.json')) + $files)
    Py 'openmotor'
}

function Stage-App {
    foreach ($s in @('venv', 'sidecar', 'tauri', 'installer')) { PS-File "app_$s" 'tools\run_T2.ps1' @('-Stage', $s, '-Venv', $Venv, '-VenvT2', $BuildVenv, '-InstallDir', $InstallDir) }
}

function Page-Run([string]$name) {
    Py 'e2edata'                                  # motors of one and more propellants, a result from before T21a (logs\e2e_inputs.json)
    # a user folder of its own
    $user = Join-Path $env:TEMP ("rs_t21a_user_{0}" -f (Get-Random))
    New-Item -ItemType Directory -Force -Path $user | Out-Null
    [IO.File]::WriteAllText((Join-Path $user 'online_data.json'), '{"enabled": false, "by": "run_T21a"}')
    $old = $env:ROCKETSTUDIO_USER_DATA
    $env:ROCKETSTUDIO_USER_DATA = $user
    try { PS-File $name 'tools\run_T6.ps1' @('-Stage', 'e2e', '-Venv', $Venv, '-Port', "$Port", '-E2EScript', 'tools\t21a\e2e_T21a.cjs', '-E2EOutDir', 'results\T21a') }
    finally {
        if ($old) { $env:ROCKETSTUDIO_USER_DATA = $old } else { Remove-Item Env:\ROCKETSTUDIO_USER_DATA }
        Remove-Item $user -Recurse -Force -ErrorAction SilentlyContinue
    }
}

function Stage-Push {
    $now = (git rev-parse --abbrev-ref HEAD)
    if ($now -ne $branch) { Fail "push: on branch $now, not $branch" }
    git add -- results/T21a
    if (@(git diff --cached --name-only).Count -gt 0) {
        git commit -q -m 'T21a: laptop results'
        if ($LASTEXITCODE -ne 0) { Fail 'push: git commit failed' }
    }
    Run-Logged 'pull' 'git' @('pull', '--no-rebase', '--no-edit', 'origin', $branch)
    Run-Logged 'push' 'git' @('push', 'origin', "HEAD:$branch")
}

Push-Location $repo
try {
    if (-not (Test-Path $py)) { Fail "$py not found (engine venv; tools\setup_env.ps1)" }
    $steps = [ordered]@{
        'env' = { Py 'env' }; 'engine' = { Py 'engine' }; 'openmotor' = { Stage-OpenMotor }; 'app' = { Stage-App }; 'e2e' = { Page-Run 'e2e' }
        'report' = { Py 'report' }; 'verify' = { PS-File 'verify_T21a' 'tools\verify_T21a.ps1' @() }; 'push' = { Stage-Push }
    }
    if ($Stage -ne 't21a') { & $steps[$Stage] }
    else {
        $failed = @()
        foreach ($k in $steps.Keys) { try { & $steps[$k] } catch { Write-Host "$_" -ForegroundColor Red; $failed += $k } }
        if ($failed) { Fail ("steps failed: " + ($failed -join ', ')) }
    }
    Write-Host "run_T21a ${Stage}: done" -ForegroundColor Green
} finally { Pop-Location }
