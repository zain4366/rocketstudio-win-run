# run_T28.ps1 - T28 flow field solver and Flowfield Studio on the laptop (ADR-031). The owner asked for the tests in the cloud or on GitHub Actions, and no check of
# T28 needs the laptop: the stages here repeat what the cloud and GitHub's machines measured, and say how fast this computer's own graphics card is.
#   env        versions                                                                                  -> results\T28\env.json
#   engine     tools\run_T28.py engine: every part without a graphics card, about two minutes            -> results\T28\engine.json
#   flow       tools\run_T28.py flow: the known flows, nozzles, plumes and engines on the graphics card (-Dawn <folder with the npm package "webgpu">: npm install webgpu)
#                                                                                                         -> results\T28\flow.json
#   vtk        VTK reads the exported file (-VtkPython <python.exe with vtk, or ParaView's pvpython.exe>) -> results\T28\vtk.json
#   app        the installer of this code, built and installed into D:\rocket\install\T2 (run_T2's stages; about 20 minutes). Needs an engine
#              venv and a build venv, as every task since T2
#   e2e        the page run in the installed app over CDP (run_T6's launcher), with a new user folder; needs -Dawn for its finished flow field
#                                                                                                         -> results\T28\ui.json, ui\*.png
#   report     metrics.json with the code hash; summary.md
#   verify     verify_T28
#   push       commit results\T28 and push
#   t28        env, engine, flow, vtk, app, e2e, report, verify, push: a full round of T28's own checks
# The other tasks have scripts of their own. Close other programs before e2e (timings).
# Usage (repo root):  powershell -ExecutionPolicy Bypass -File tools\run_T28.ps1 -Stage t28 -Dawn D:\rocket\dawn -VtkPython D:\rocket\venv-vtk\Scripts\python.exe
# Logs: results\T28\logs\<stage>.log
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('env', 'engine', 'flow', 'vtk', 'app', 'e2e', 'report', 'verify', 'push', 't28')]
    [string]$Stage,
    [string]$Venv = 'D:\rocket\venv',
    [string]$BuildVenv = 'D:\rocket\venv-t2',
    [string]$InstallDir = 'D:\rocket\install\T2',
    [string]$Dawn = '',
    [string]$VtkPython = '',
    [int]$Port = 9333
)
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$out = Join-Path $repo 'results\T28'
$logDir = Join-Path $out 'logs'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$env:PYTHONIOENCODING = 'utf-8'
$env:MPLBACKEND = 'Agg'
$env:ROCKET_PYTHON = Join-Path $Venv 'Scripts\python.exe'
$env:ROCKET_T28_SOURCE = 'laptop'
$py = $env:ROCKET_PYTHON
$branch = 'task/T28-cfd'
if ($Dawn) { $env:DAWN_NODE = $Dawn }
if (-not $env:PLAYWRIGHT_CORE) {
    $pwc = @('D:\flex\node_modules\playwright-core', 'D:\flex\playwright-core', 'D:\flex\foilstudio\node_modules\playwright-core') | Where-Object { Test-Path $_ } | Select-Object -First 1
    if ($pwc) { $env:PLAYWRIGHT_CORE = $pwc }
}

function Fail([string]$msg) { throw "run_T28 ${Stage}: FAIL - $msg" }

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

function Py([string]$s, [string[]]$more = @()) { Run-Logged "t28_$s" $py (@('-u', 'tools\run_T28.py', $s) + $more) }

function Stage-App {
    foreach ($s in @('venv', 'sidecar', 'tauri', 'installer')) { PS-File "app_$s" 'tools\run_T2.ps1' @('-Stage', $s, '-Venv', $Venv, '-VenvT2', $BuildVenv, '-InstallDir', $InstallDir) }
}

function Page-Run([string]$name) {
    Py 'e2edata'                                  # a finished flow field and the code it belongs to (logs\e2e_inputs.json)
    # a user folder of its own
    $user = Join-Path $env:TEMP ("rs_t28_user_{0}" -f (Get-Random))
    New-Item -ItemType Directory -Force -Path $user | Out-Null
    [IO.File]::WriteAllText((Join-Path $user 'online_data.json'), '{"enabled": false, "by": "run_T28"}')
    $old = $env:ROCKETSTUDIO_USER_DATA
    $env:ROCKETSTUDIO_USER_DATA = $user
    try { PS-File $name 'tools\run_T6.ps1' @('-Stage', 'e2e', '-Venv', $Venv, '-Port', "$Port", '-E2EScript', 'tools\t28\e2e_T28.cjs', '-E2EOutDir', 'results\T28') }
    finally {
        if ($old) { $env:ROCKETSTUDIO_USER_DATA = $old } else { Remove-Item Env:\ROCKETSTUDIO_USER_DATA }
        Remove-Item $user -Recurse -Force -ErrorAction SilentlyContinue
    }
}

function Stage-Push {
    $now = (git rev-parse --abbrev-ref HEAD)
    if ($now -ne $branch) { Fail "push: on branch $now, not $branch" }
    git add -- results/T28
    if (@(git diff --cached --name-only).Count -gt 0) {
        git commit -q -m 'T28: laptop results'
        if ($LASTEXITCODE -ne 0) { Fail 'push: git commit failed' }
    }
    Run-Logged 'pull' 'git' @('pull', '--no-rebase', '--no-edit', 'origin', $branch)
    Run-Logged 'push' 'git' @('push', 'origin', "HEAD:$branch")
}

Push-Location $repo
try {
    if (-not (Test-Path $py)) { Fail "$py not found (engine venv; tools\setup_env.ps1)" }
    $steps = [ordered]@{
        'env' = { Py 'env' }; 'engine' = { Py 'engine' }; 'flow' = { if ($Dawn) { Py 'flow' } else { Write-Host 'flow: no -Dawn folder named; the cloud run measured the flows' } }
        'vtk' = { if ($VtkPython) { Py 'vtk' @($VtkPython) } else { Write-Host 'vtk: no -VtkPython named; the cloud run read the file' } }
        'app' = { Stage-App }; 'e2e' = { Page-Run 'e2e' }
        'report' = { Py 'report' }; 'verify' = { PS-File 'verify_T28' 'tools\verify_T28.ps1' @() }; 'push' = { Stage-Push }
    }
    if ($Stage -ne 't28') { & $steps[$Stage] }
    else {
        $failed = @()
        foreach ($k in $steps.Keys) { try { & $steps[$k] } catch { Write-Host "$_" -ForegroundColor Red; $failed += $k } }
        if ($failed) { Fail ("steps failed: " + ($failed -join ', ')) }
    }
    Write-Host "run_T28 ${Stage}: done" -ForegroundColor Green
} finally { Pop-Location }
