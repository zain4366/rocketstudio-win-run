# run_T27.ps1 - T27 liquid engine pages and the nozzle as a solid on the laptop (ADR-030). The owner asked for the tests in the cloud or on GitHub Actions, and no check of
# T27 needs the laptop: the stages here repeat what the cloud and GitHub's machines measured.
#   env        versions                                                                                  -> results\T27\env.json
#   engine     tools\run_T27.py engine: every measured engine part, about two minutes                    -> results\T27\engine.json
#   freecad    FreeCAD reads the STEP files (-FreeCAD <FreeCADCmd.exe>; only where FreeCAD is installed)   -> results\T27\freecad.json
#   app        the installer of this code, built and installed into D:\rocket\install\T2 (run_T2's stages; about 20 minutes). Needs an engine
#              venv and a build venv, as every task since T2
#   e2e        the page run in the installed app over CDP (run_T6's launcher), with a new user folder     -> results\T27\ui.json, ui\*.png
#   report     metrics.json with the code hash; summary.md
#   verify     verify_T27
#   push       commit results\T27 and push
#   t27        env, engine, freecad, app, e2e, report, verify, push: a full round of T27's own checks
# The other tasks have scripts of their own. Close other programs before e2e (timings).
# Usage (repo root):  powershell -ExecutionPolicy Bypass -File tools\run_T27.ps1 -Stage t27
# Logs: results\T27\logs\<stage>.log
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('env', 'engine', 'freecad', 'app', 'e2e', 'report', 'verify', 'push', 't27')]
    [string]$Stage,
    [string]$Venv = 'D:\rocket\venv',
    [string]$BuildVenv = 'D:\rocket\venv-t2',
    [string]$InstallDir = 'D:\rocket\install\T2',
    [string]$FreeCAD = '',
    [int]$Port = 9333
)
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$out = Join-Path $repo 'results\T27'
$logDir = Join-Path $out 'logs'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$env:PYTHONIOENCODING = 'utf-8'
$env:MPLBACKEND = 'Agg'
$env:ROCKET_PYTHON = Join-Path $Venv 'Scripts\python.exe'
$env:ROCKET_T27_SOURCE = 'laptop'
$py = $env:ROCKET_PYTHON
$branch = 'task/T27-liquid-ui-noz'
if (-not $env:PLAYWRIGHT_CORE) {
    $pwc = @('D:\flex\node_modules\playwright-core', 'D:\flex\playwright-core', 'D:\flex\foilstudio\node_modules\playwright-core') | Where-Object { Test-Path $_ } | Select-Object -First 1
    if ($pwc) { $env:PLAYWRIGHT_CORE = $pwc }
}

function Fail([string]$msg) { throw "run_T27 ${Stage}: FAIL - $msg" }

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

function Py([string]$s, [string[]]$more = @()) { Run-Logged "t27_$s" $py (@('-u', 'tools\run_T27.py', $s) + $more) }

function Stage-App {
    foreach ($s in @('venv', 'sidecar', 'tauri', 'installer')) { PS-File "app_$s" 'tools\run_T2.ps1' @('-Stage', $s, '-Venv', $Venv, '-VenvT2', $BuildVenv, '-InstallDir', $InstallDir) }
}

function Page-Run([string]$name) {
    Py 'e2edata'                                  # the code this page run belongs to (logs\e2e_inputs.json)
    # a user folder of its own
    $user = Join-Path $env:TEMP ("rs_t27_user_{0}" -f (Get-Random))
    New-Item -ItemType Directory -Force -Path $user | Out-Null
    [IO.File]::WriteAllText((Join-Path $user 'online_data.json'), '{"enabled": false, "by": "run_T27"}')
    $old = $env:ROCKETSTUDIO_USER_DATA
    $env:ROCKETSTUDIO_USER_DATA = $user
    try { PS-File $name 'tools\run_T6.ps1' @('-Stage', 'e2e', '-Venv', $Venv, '-Port', "$Port", '-E2EScript', 'tools\t27\e2e_T27.cjs', '-E2EOutDir', 'results\T27') }
    finally {
        if ($old) { $env:ROCKETSTUDIO_USER_DATA = $old } else { Remove-Item Env:\ROCKETSTUDIO_USER_DATA }
        Remove-Item $user -Recurse -Force -ErrorAction SilentlyContinue
    }
}

function Stage-Push {
    $now = (git rev-parse --abbrev-ref HEAD)
    if ($now -ne $branch) { Fail "push: on branch $now, not $branch" }
    git add -- results/T27
    if (@(git diff --cached --name-only).Count -gt 0) {
        git commit -q -m 'T27: laptop results'
        if ($LASTEXITCODE -ne 0) { Fail 'push: git commit failed' }
    }
    Run-Logged 'pull' 'git' @('pull', '--no-rebase', '--no-edit', 'origin', $branch)
    Run-Logged 'push' 'git' @('push', 'origin', "HEAD:$branch")
}

Push-Location $repo
try {
    if (-not (Test-Path $py)) { Fail "$py not found (engine venv; tools\setup_env.ps1)" }
    $steps = [ordered]@{
        'env' = { Py 'env' }; 'engine' = { Py 'engine' }; 'freecad' = { if ($FreeCAD) { Py 'freecad' @($FreeCAD) } else { Write-Host 'freecad: no program named; the cloud run read the files' } }
        'app' = { Stage-App }; 'e2e' = { Page-Run 'e2e' }
        'report' = { Py 'report' }; 'verify' = { PS-File 'verify_T27' 'tools\verify_T27.ps1' @() }; 'push' = { Stage-Push }
    }
    if ($Stage -ne 't27') { & $steps[$Stage] }
    else {
        $failed = @()
        foreach ($k in $steps.Keys) { try { & $steps[$k] } catch { Write-Host "$_" -ForegroundColor Red; $failed += $k } }
        if ($failed) { Fail ("steps failed: " + ($failed -join ', ')) }
    }
    Write-Host "run_T27 ${Stage}: done" -ForegroundColor Green
} finally { Pop-Location }
