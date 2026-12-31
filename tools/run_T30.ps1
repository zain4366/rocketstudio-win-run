# run_T30.ps1 - T30 optimiser, engine optimiser and exact gradients on the laptop (ADR-033). The owner asked for the tests in the cloud or on GitHub Actions, and no check of T30 needs the laptop: the stages here repeat
# what the cloud and GitHub's machines measured.
#   env        versions                                                                                  -> results\T30\env.json
#   engine     tools\run_T30.py engine: every part, about 15 minutes on four cores                       -> results\T30\engine.json
#   app        the installer of this code, built and installed into D:\rocket\install\T2 (run_T2's stages; about 20 minutes). Needs an engine
#              venv and a build venv, as every task since T2
#   sizes      a study of each kind in the packaged program, its size and its packages                   -> results\T30\sizes.json
#   e2e        the page run in the installed app over CDP (run_T6's launcher), with a new user folder    -> results\T30\ui.json, ui\*.png
#   report     metrics.json with the code hash; summary.md
#   verify     verify_T30
#   push       commit results\T30 and push
#   t30        env, engine, app, sizes, e2e, report, verify, push: a full round of T30's own checks
# The other tasks have scripts of their own. Close other programs before e2e (timings).
# Usage (repo root):  powershell -ExecutionPolicy Bypass -File tools\run_T30.ps1 -Stage t30
# Logs: results\T30\logs\<stage>.log
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('env', 'engine', 'app', 'sizes', 'e2e', 'report', 'verify', 'push', 't30')]
    [string]$Stage,
    [string]$Venv = 'D:\rocket\venv',
    [string]$BuildVenv = 'D:\rocket\venv-t2',
    [string]$InstallDir = 'D:\rocket\install\T2',
    [int]$Port = 9333
)
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$out = Join-Path $repo 'results\T30'
$logDir = Join-Path $out 'logs'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$env:PYTHONIOENCODING = 'utf-8'
$env:MPLBACKEND = 'Agg'
$env:ROCKET_PYTHON = Join-Path $Venv 'Scripts\python.exe'
$env:ROCKET_T30_SOURCE = 'laptop'
$py = $env:ROCKET_PYTHON
$branch = 'task/T30-optimiser'
if (-not $env:PLAYWRIGHT_CORE) {
    $pwc = @('D:\flex\node_modules\playwright-core', 'D:\flex\playwright-core', 'D:\flex\foilstudio\node_modules\playwright-core') | Where-Object { Test-Path $_ } | Select-Object -First 1
    if ($pwc) { $env:PLAYWRIGHT_CORE = $pwc }
}

function Fail([string]$msg) { throw "run_T30 ${Stage}: FAIL - $msg" }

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

function Py([string]$s, [string[]]$more = @()) { Run-Logged "t30_$s" $py (@('-u', 'tools\run_T30.py', $s) + $more) }

function Stage-App {
    foreach ($s in @('venv', 'sidecar', 'tauri', 'installer')) { PS-File "app_$s" 'tools\run_T2.ps1' @('-Stage', $s, '-Venv', $Venv, '-VenvT2', $BuildVenv, '-InstallDir', $InstallDir) }
}

function Stage-Sizes {
    Run-Logged 't30_built' $py @('-u', 'tools\t30\built.py')
    Py 'sizes' @('results\T30\logs\built.json')
}

function Page-Run([string]$name) {
    Py 'e2edata'                                  # projects with finished studies and the code they belong to (logs\e2e_inputs.json)
    # a user folder of its own
    $user = Join-Path $env:TEMP ("rs_t30_user_{0}" -f (Get-Random))
    New-Item -ItemType Directory -Force -Path $user | Out-Null
    [IO.File]::WriteAllText((Join-Path $user 'online_data.json'), '{"enabled": false, "by": "run_T30"}')
    $old = $env:ROCKETSTUDIO_USER_DATA
    $env:ROCKETSTUDIO_USER_DATA = $user
    try { PS-File $name 'tools\run_T6.ps1' @('-Stage', 'e2e', '-Venv', $Venv, '-Port', "$Port", '-E2EScript', 'tools\t30\e2e_T30.cjs', '-E2EOutDir', 'results\T30') }
    finally {
        if ($old) { $env:ROCKETSTUDIO_USER_DATA = $old } else { Remove-Item Env:\ROCKETSTUDIO_USER_DATA }
        Remove-Item $user -Recurse -Force -ErrorAction SilentlyContinue
    }
}

function Stage-Push {
    $now = (git rev-parse --abbrev-ref HEAD)
    if ($now -ne $branch) { Fail "push: on branch $now, not $branch" }
    git add -- results/T30
    if (@(git diff --cached --name-only).Count -gt 0) {
        git commit -q -m 'T30: laptop results'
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
        'app' = { Stage-App }; 'sizes' = { Stage-Sizes }; 'e2e' = { Page-Run 'e2e' }
        'report' = { Py 'report' }; 'verify' = { PS-File 'verify_T30' 'tools\verify_T30.ps1' @() }; 'push' = { Stage-Push }
    }
    if ($Stage -ne 't30') { & $steps[$Stage] }
    else {
        $failed = @()
        foreach ($k in $steps.Keys) { try { & $steps[$k] } catch { Write-Host "$_" -ForegroundColor Red; $failed += $k } }
        if ($failed) { Fail ("steps failed: " + ($failed -join ', ')) }
    }
    Write-Host "run_T30 ${Stage}: done" -ForegroundColor Green
} finally { Pop-Location }
