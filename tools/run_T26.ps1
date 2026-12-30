# run_T26.ps1 - T26 the liquid engine engine on the laptop (ADR-029). The owner asked for the tests in the cloud or on GitHub Actions, and no check of T26
# needs the laptop: the stages here repeat what the cloud and GitHub's machines measured. There is no page run: the liquid pages are T27.
#   env        versions                                                                                  -> results\T26\env.json
#   engine     tools\run_T26.py engine: every measured part, about three minutes                         -> results\T26\engine.json
#   report     metrics.json with the code hash; summary.md
#   verify     verify_T26
#   push       commit results\T26 and push
#   t26        env, engine, report, verify, push
# Usage (repo root):  powershell -ExecutionPolicy Bypass -File tools\run_T26.ps1 -Stage t26
# Logs: results\T26\logs\<stage>.log
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('env', 'engine', 'report', 'verify', 'push', 't26')]
    [string]$Stage,
    [string]$Venv = 'D:\rocket\venv'
)
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$out = Join-Path $repo 'results\T26'
$logDir = Join-Path $out 'logs'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$env:PYTHONIOENCODING = 'utf-8'
$env:MPLBACKEND = 'Agg'
$env:ROCKET_PYTHON = Join-Path $Venv 'Scripts\python.exe'
$env:ROCKET_T26_SOURCE = 'laptop'
$py = $env:ROCKET_PYTHON
$branch = 'task/T26-liquid-engine'

function Fail([string]$msg) { throw "run_T26 ${Stage}: FAIL - $msg" }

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

function Py([string]$s, [string[]]$more = @()) { Run-Logged "t26_$s" $py (@('-u', 'tools\run_T26.py', $s) + $more) }

function Stage-Push {
    $now = (git rev-parse --abbrev-ref HEAD)
    if ($now -ne $branch) { Fail "push: on branch $now, not $branch" }
    git add -- results/T26
    if (@(git diff --cached --name-only).Count -gt 0) {
        git commit -q -m 'T26: laptop results'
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
        'report' = { Py 'report' }; 'verify' = { PS-File 'verify_T26' 'tools\verify_T26.ps1' @() }; 'push' = { Stage-Push }
    }
    if ($Stage -ne 't26') { & $steps[$Stage] }
    else {
        $failed = @()
        foreach ($k in $steps.Keys) { try { & $steps[$k] } catch { Write-Host "$_" -ForegroundColor Red; $failed += $k } }
        if ($failed) { Fail ("steps failed: " + ($failed -join ', ')) }
    }
    Write-Host "run_T26 ${Stage}: done" -ForegroundColor Green
} finally { Pop-Location }
