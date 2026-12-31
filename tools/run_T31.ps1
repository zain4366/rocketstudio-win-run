# run_T31.ps1 - T31 Explorer, launch replay, video and the playback of a sudden start on the laptop (ADR-034). The owner asked for the tests in the cloud or on GitHub Actions, and no check of T31 needs the
# laptop: the committed results are what the cloud and GitHub's machines measured.
#   env        versions                                                                                  -> results\T31\env.json
#   engine     tools\run_T31.py engine: every part, about 10 minutes on four cores                       -> results\T31\engine.json
#   app        the installer of this code, built and installed into D:\rocket\install\T2 (run_T2's stages; about 20 minutes). Needs an engine
#              venv and a build venv, as every task since T2
#   sizes      the replay, the Explorer and the video writer in the packaged program, its size, its packages -> results\T31\sizes.json
#   e2e        the page run in the installed app over CDP (run_T6's launcher): one group of its sections after the other, each with a new user
#              folder, then the videos read by PyAV (pip install av into the engine venv; never shipped)  -> results\T31\ui.json, videos.json, webcodecs.json, ui\*.png
#   report     metrics.json with the code hash; summary.md
#   verify     verify_T31
#   push       commit results\T31 and push
#   t31        env, engine, app, sizes, e2e, report, verify, push: a full round of T31's own checks
# The other tasks have scripts of their own. Close other programs before e2e (timings).
# Usage (repo root):  powershell -ExecutionPolicy Bypass -File tools\run_T31.ps1 -Stage t31
# Logs: results\T31\logs\<stage>.log
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('env', 'engine', 'app', 'sizes', 'e2e', 'report', 'verify', 'push', 't31')]
    [string]$Stage,
    [string]$Venv = 'D:\rocket\venv',
    [string]$BuildVenv = 'D:\rocket\venv-t2',
    [string]$InstallDir = 'D:\rocket\install\T2',
    [int]$Port = 9333
)
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$out = Join-Path $repo 'results\T31'
$logDir = Join-Path $out 'logs'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$env:PYTHONIOENCODING = 'utf-8'
$env:MPLBACKEND = 'Agg'
$env:ROCKET_PYTHON = Join-Path $Venv 'Scripts\python.exe'
$env:ROCKET_T31_SOURCE = 'laptop'
$py = $env:ROCKET_PYTHON
$branch = 'task/T31-explorer-replay'
if (-not $env:PLAYWRIGHT_CORE) {
    $pwc = @('D:\flex\node_modules\playwright-core', 'D:\flex\playwright-core', 'D:\flex\foilstudio\node_modules\playwright-core') | Where-Object { Test-Path $_ } | Select-Object -First 1
    if ($pwc) { $env:PLAYWRIGHT_CORE = $pwc }
}

function Fail([string]$msg) { throw "run_T31 ${Stage}: FAIL - $msg" }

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

function Py([string]$s, [string[]]$more = @()) { Run-Logged "t31_$s" $py (@('-u', 'tools\run_T31.py', $s) + $more) }

function Stage-App {
    foreach ($s in @('venv', 'sidecar', 'tauri', 'installer')) { PS-File "app_$s" 'tools\run_T2.ps1' @('-Stage', $s, '-Venv', $Venv, '-VenvT2', $BuildVenv, '-InstallDir', $InstallDir) }
}

function Stage-Sizes {
    Run-Logged 't31_built' $py @('-u', 'tools\t31\built.py')
    Py 'sizes' @('results\T31\logs\built.json')
}

function Page-Run([string]$name) {
    Py 'e2edata'                                  # the code the answers belong to (logs\e2e_inputs.json)
    $groups = @(& $py '-c' 'import sys; sys.path.insert(0, "tools"); import run_T31; print("\n".join(f"{g} {s}" for g, s in run_T31.GROUPS.items()))')
    foreach ($g in $groups) {
        $what, $sections = $g.Trim() -split ' '
        # a user folder of its own: every group begins with an empty history of runs
        $user = Join-Path $env:TEMP ("rs_t31_user_{0}" -f (Get-Random))
        New-Item -ItemType Directory -Force -Path $user | Out-Null
        [IO.File]::WriteAllText((Join-Path $user 'online_data.json'), '{"enabled": false, "by": "run_T31"}')
        $old = $env:ROCKETSTUDIO_USER_DATA
        $env:ROCKETSTUDIO_USER_DATA = $user; $env:ROCKET_T31_SECTIONS = $sections; $env:ROCKET_T31_UI = "logs/ui_$what.json"
        try { PS-File "${name}_$what" 'tools\run_T6.ps1' @('-Stage', 'e2e', '-Venv', $Venv, '-Port', "$Port", '-E2EScript', 'tools\t31\e2e_T31.cjs', '-E2EOutDir', 'results\T31') }
        finally {
            Remove-Item Env:\ROCKET_T31_SECTIONS, Env:\ROCKET_T31_UI
            if ($old) { $env:ROCKETSTUDIO_USER_DATA = $old } else { Remove-Item Env:\ROCKETSTUDIO_USER_DATA }
            Remove-Item $user -Recurse -Force -ErrorAction SilentlyContinue
        }
    }
    foreach ($s in @('join', 'videos', 'webcodecs')) { Py $s }
}

function Stage-Push {
    $now = (git rev-parse --abbrev-ref HEAD)
    if ($now -ne $branch) { Fail "push: on branch $now, not $branch" }
    git add -- results/T31
    if (@(git diff --cached --name-only).Count -gt 0) {
        git commit -q -m 'T31: laptop results'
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
        'report' = { Py 'report' }; 'verify' = { PS-File 'verify_T31' 'tools\verify_T31.ps1' @() }; 'push' = { Stage-Push }
    }
    if ($Stage -ne 't31') { & $steps[$Stage] }
    else {
        $failed = @()
        foreach ($k in $steps.Keys) { try { & $steps[$k] } catch { Write-Host "$_" -ForegroundColor Red; $failed += $k } }
        if ($failed) { Fail ("steps failed: " + ($failed -join ', ')) }
    }
    Write-Host "run_T31 ${Stage}: done" -ForegroundColor Green
} finally { Pop-Location }
