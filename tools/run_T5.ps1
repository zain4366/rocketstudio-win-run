# run_T5.ps1 - T5 core foundation on the laptop: versions, golden harness with real NASA CEA,
# CLI cache check, report, verify_T5 + verify_all, push.
# Usage (repo root):  powershell -ExecutionPolicy Bypass -File tools\run_T5.ps1 -Stage <name>
#
# Stages, in order (-Stage all runs them all, a few minutes; every step runs even if an earlier
# one failed, and whatever was measured is committed and pushed at the end - PLAN 11.0 rule 3):
#   env     versions + pip freeze                         -> results\T5\env.json
#   golden  python -m rocketstudio golden run --seed-missing  -> results\T5\golden.json
#           (seeds engine\tests\golden for the RP-1311 cases on the first run)
#   cli     python -m rocketstudio solve thermo x3 (cache hit, --no-cache) -> results\T5\cli.json
#   report  results\T5\metrics.json, summary_tables.md
#   verify  tools\verify_T5.ps1, then tools\verify_all.ps1 (logs\verify_T5.txt, logs\verify_all.txt)
#   push    commit results\T5 and engine\tests\golden, pull --rebase, push the branch
# Logs: results\T5\logs\<stage>.log
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('all', 'env', 'golden', 'cli', 'report', 'verify', 'push')]
    [string]$Stage,
    [string]$Venv = 'D:\rocket\venv'
)
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$logDir = Join-Path $repo 'results\T5\logs'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$env:PYTHONIOENCODING = 'utf-8'
$env:MPLBACKEND = 'Agg'
$env:ROCKET_PYTHON = Join-Path $Venv 'Scripts\python.exe'
$py = $env:ROCKET_PYTHON
$utf8 = New-Object System.Text.UTF8Encoding($false)
$branch = 'task/T5-core'

function Fail([string]$msg) { throw "run_T5 ${Stage}: FAIL - $msg" }

function Run-Logged([string]$name, [string]$file, [string[]]$argv) {
    $log = Join-Path $logDir "$name.log"
    Write-Host "== $name ==  ($file $($argv -join ' '))"
    $old = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    [IO.File]::WriteAllText($log, '')
    & $file @argv 2>&1 | ForEach-Object { $line = "$_"; Write-Host $line; [IO.File]::AppendAllText($log, $line + "`r`n") }
    $code = $LASTEXITCODE
    $ErrorActionPreference = $old
    if ($code -ne 0) { Fail "$name exited with $code (log: $log)" }
}

function Stage-Verify {
    $bad = @()
    try { Run-Logged 'verify_T5' 'powershell' @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', (Join-Path $repo 'tools\verify_T5.ps1')) } catch { Write-Host "$_" -ForegroundColor Red; $bad += 'verify_T5' }
    try { Run-Logged 'verify_all' 'powershell' @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', (Join-Path $repo 'tools\verify_all.ps1')) } catch { Write-Host "$_" -ForegroundColor Red; $bad += 'verify_all' }
    Copy-Item (Join-Path $logDir 'verify_T5.log') (Join-Path $logDir 'verify_T5.txt') -Force -ErrorAction SilentlyContinue
    Copy-Item (Join-Path $logDir 'verify_all.log') (Join-Path $logDir 'verify_all.txt') -Force -ErrorAction SilentlyContinue
    if ($bad) { Fail ("failed: " + ($bad -join ', ')) }
}

function Stage-Push {
    git add results/T5 engine/tests/golden
    git commit -m "T5: laptop results"
    git pull --rebase --autostash origin $branch
    git push origin HEAD
    if ($LASTEXITCODE -ne 0) { Fail 'git push failed' }
}

Push-Location $repo
try {
    if (-not (Test-Path $py)) { Fail "$py not found (engine venv; tools\setup_env.ps1)" }
    switch ($Stage) {
        { $_ -in @('env', 'golden', 'cli', 'report') } { Run-Logged $Stage $py @('-u', 'tools\run_T5.py', $Stage) }
        'verify' { Stage-Verify }
        'push' { Stage-Push }
        'all' {
            $sw = [Diagnostics.Stopwatch]::StartNew()
            $failed = @()
            foreach ($s in @('env', 'golden', 'cli', 'report')) {
                try { Run-Logged $s $py @('-u', 'tools\run_T5.py', $s) } catch { Write-Host "$_" -ForegroundColor Red; $failed += $s }
            }
            try { Stage-Verify } catch { Write-Host "$_" -ForegroundColor Red; $failed += 'verify' }
            [IO.File]::WriteAllText((Join-Path $logDir 'all.json'), (@{ failed = $failed; minutes = $sw.Elapsed.TotalMinutes; date = (Get-Date -Format s); branch = (git rev-parse --abbrev-ref HEAD); commit = (git rev-parse --short HEAD) } | ConvertTo-Json), $utf8)
            Stage-Push
            Write-Host ("all stages took {0:N1} min" -f $sw.Elapsed.TotalMinutes)
            if ($failed) { Fail ("steps failed: " + ($failed -join ', ') + " (results so far were pushed)") }
        }
    }
    Write-Host "run_T5 ${Stage}: done" -ForegroundColor Green
} catch {
    Write-Host "$_" -ForegroundColor Red
    exit 1
} finally {
    Pop-Location
}
