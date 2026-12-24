# run_T11.ps1 - T11 Rocket model and imports on the laptop: one command that runs the OpenRocket 24.12 reference
# (dev-only, PLAN 3 F3), measures everything verify_T11 needs, verifies T11 and everything before it, and pushes
# what it measured even if a step failed (PLAN 11.0 rule 3).
#
# Run from an ELEVATED PowerShell with Wi-Fi ON (round 1: earlier tasks' elevated runs own pytest's temp folder, so
# verify_T8..T11 could not clean it from a normal shell):
#   cd D:\rocket\rocketstudio
#   git fetch origin; git checkout task/T11-rocket-model; git pull
#   powershell -ExecutionPolicy Bypass -File tools\run_T11.ps1 -Stage all
#
# Needs OpenRocket 24.12 (the reference reads its example files from its own jar and runs it with Java >= 17, normally
# the runtime its Windows installer puts beside the jar). It is found through Windows' list of installed programs,
# Program Files, AppData, and any OpenRocket*.jar in Downloads, Desktop, Documents, D:\ and D:\rocket. Elsewhere:
#   ... tools\run_T11.ps1 -Stage all -OpenRocketJar "C:\path\to\OpenRocket-24.12.jar" [-Java "C:\path\to\java.exe"]
#
# What T11 made stale: nothing of T0 to T10. T11 adds rocketstudio.design, data/parts, data/materials.json and tools;
# it changes no file in any earlier task's code hash (core, io, api, cli, UI, sidecar spec are untouched; the design
# module joins the registry, the CLI and the installer in T13). verify still runs every verify script.
#
# Stages (-Stage all runs them in this order; every step runs even if an earlier one failed):
#   env        versions; finds OpenRocket's jar and Java                       -> results\T11\env.json
#   reference  tools\or_reference (OpenRocket 24.12) over every example        -> results\T11\or_reference.json
#   engine     tools\run_T11.py engine: analytic, shapes, fins, fuzz, coverage, imports, presets, materials,
#              overrides, inertia, warnings, project                           -> results\T11\engine.json, ork_coverage.md
#   compare    CERT-05 mass and CG vs OpenRocket                               -> results\T11\cert05.json
#   report     metrics with the code hash; results\T11\summary.md
#   verify     verify_T11, verify_T10 ... verify_T0, verify_all
# -Stage t11 runs env, reference, engine, compare, report, then verify_T11 only (verify11), then push: for a round in which
# no file of an earlier task changed (round 2: T0 to T10 all PASS as of round 1b, 7d0442a). The final round runs -Stage all.
#   push       commit results, rebase on the remote branch (no autostash), push
# Logs: results\T11\logs\<stage>.log
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('all', 't11', 'env', 'reference', 'engine', 'compare', 'report', 'verify', 'verify11', 'push')]
    [string]$Stage,
    [string]$Venv = 'D:\rocket\venv',
    [string]$OpenRocketJar = '',
    [string]$Java = ''
)
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$out = Join-Path $repo 'results\T11'
$logDir = Join-Path $out 'logs'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$env:PYTHONIOENCODING = 'utf-8'
$env:ROCKET_PYTHON = Join-Path $Venv 'Scripts\python.exe'
$env:ROCKET_T11_SOURCE = 'laptop'
if ($OpenRocketJar) { $env:ROCKET_OR_JAR = $OpenRocketJar }
if ($Java) { $env:ROCKET_OR_JAVA = $Java }
$py = $env:ROCKET_PYTHON
$utf8 = New-Object System.Text.UTF8Encoding($false)
$branch = 'task/T11-rocket-model'

function Fail([string]$msg) { throw "run_T11 ${Stage}: FAIL - $msg" }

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

function Is-Admin { ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator) }

function Py-Stage([string]$name) {
    if (-not (Test-Path $py)) { Fail "$py not found (engine venv; tools\setup_env.ps1)" }
    Run-Logged $name $py @('-I', (Join-Path $repo 'tools\run_T11.py'), $name)
}

function Stage-Verify {
    $bad = @()
    $keep = Join-Path $logDir 'pytest_by_verify'
    New-Item -ItemType Directory -Force -Path $keep | Out-Null
    foreach ($v in @('verify_T11', 'verify_T10', 'verify_T9', 'verify_T8', 'verify_T7', 'verify_T6', 'verify_T5', 'verify_T3', 'verify_T2', 'verify_T1', 'verify_all')) {
        $t0 = Get-Date
        try { PS-File $v "tools\$v.ps1" @() } catch { Write-Host "$_" -ForegroundColor Red; $bad += $v }
        Copy-Item (Join-Path $logDir "$v.log") (Join-Path $logDir "$v.txt") -Force -ErrorAction SilentlyContinue
        foreach ($f in @(Get-ChildItem (Join-Path $repo 'results') -Recurse -File -Filter 'pytest*.txt' -ErrorAction SilentlyContinue |
                         Where-Object { $_.LastWriteTime -ge $t0 -and $_.FullName -notlike "$keep*" })) {
            $name = ($f.FullName.Substring($repo.Length + 1) -replace '^results\\', '' -replace '\\logs\\', '_' -replace '\\', '_')
            Copy-Item $f.FullName (Join-Path $keep "${v}__$name") -Force
        }
    }
    if ($bad) { Fail ("failed: " + ($bad -join ', ')) }
}

function Stage-Push {
    # As run_T10 (T9 carry-over c): results are committed; other tracked files with local changes are copied aside,
    # restored for the rebase and put back afterwards (never stashed). Exit codes decide success, not stderr text.
    $ErrorActionPreference = 'Continue'
    $log = Join-Path $logDir 'push.log'
    function Say([string]$m) { Write-Host $m; [IO.File]::AppendAllText($log, $m + "`r`n") }
    [IO.File]::WriteAllText($log, '')
    $now = (git rev-parse --abbrev-ref HEAD)
    if ($now -ne $branch) { Fail "push: on branch $now, not $branch" }
    git ls-remote --heads origin $branch *> $null
    if ($LASTEXITCODE -ne 0) { Fail 'push: GitHub not reachable (Wi-Fi off?). Results are on disk; run: tools\run_T11.ps1 -Stage push' }
    git add -- results
    if ($LASTEXITCODE -ne 0) { Fail "push: git add failed (exit $LASTEXITCODE)" }
    $staged = @(git diff --cached --name-only)
    Say "push: $($staged.Count) files staged"
    if ($staged.Count -gt 0) {
        git commit -q -m "T11: laptop results"
        if ($LASTEXITCODE -ne 0) { Fail "push: git commit failed (exit $LASTEXITCODE)" }
    }
    $dirty = @(git status --porcelain --untracked-files=no | ForEach-Object { $_.Substring(3).Trim('"') } | Where-Object { $_ })
    $aside = $null
    if ($dirty.Count -gt 0) {
        $aside = Join-Path $env:TEMP ("rs_T11_local_changes_" + (Get-Date -Format 'yyyyMMdd_HHmmss'))
        Say ("push: $($dirty.Count) tracked files with local changes, kept as local changes (copies in $aside): " + ($dirty -join ', '))
        foreach ($f in $dirty) {
            $dst = Join-Path $aside $f
            New-Item -ItemType Directory -Force -Path (Split-Path $dst) | Out-Null
            if (Test-Path $f) { Copy-Item $f $dst -Force }
        }
        git checkout -- @dirty 2>&1 | ForEach-Object { Say "$_" }
    }
    try {
        git fetch -q origin $branch 2>&1 | ForEach-Object { Say "$_" }
        if ($LASTEXITCODE -ne 0) { Fail "push: git fetch failed (exit $LASTEXITCODE, see $log)" }
        git rebase "origin/$branch" 2>&1 | ForEach-Object { Say "$_" }
        if ($LASTEXITCODE -ne 0) { git rebase --abort 2>&1 | Out-Null; Fail 'push: rebase on the remote branch failed (conflict); nothing was pushed, local commit kept' }
    } finally {
        if ($aside) {
            foreach ($f in $dirty) { $src = Join-Path $aside $f; if (Test-Path $src) { Copy-Item $src $f -Force } }
            Say "push: local changes put back ($($dirty.Count) files)"
        }
    }
    $ahead = [int](git rev-list --count "origin/$branch..HEAD")
    if ($ahead -eq 0) { Fail 'push: nothing to push (no measured results were found under results)' }
    $ok = $false
    for ($k = 1; $k -le 3 -and -not $ok; $k++) {
        git push origin "HEAD:$branch" 2>&1 | ForEach-Object { Say "$_" }
        $ok = ($LASTEXITCODE -eq 0)
        if (-not $ok) { Say "push: attempt $k failed"; Start-Sleep -Seconds 10 }
    }
    if (-not $ok) { Fail 'push: git push failed 3 times (see results\T11\logs\push.log)' }
    Say "push: pushed $ahead commit(s) to $branch"
}

Push-Location $repo
try {
    $steps = [ordered]@{
        'env'       = { Py-Stage 'env' }
        'reference' = { Py-Stage 'reference' }
        'engine'    = { Py-Stage 'engine' }
        'compare'   = { Py-Stage 'compare' }
        'report'    = { Py-Stage 'report' }
        'verify'    = { Stage-Verify }
        'verify11'  = { PS-File 'verify_T11' 'tools\verify_T11.ps1' @() }
    }
    if ($Stage -eq 'push') { Stage-Push }
    elseif ($Stage -notin @('all', 't11')) { & $steps[$Stage] }
    else {
        $sw = [Diagnostics.Stopwatch]::StartNew()
        if (-not (Is-Admin)) {
            Fail ('not elevated. Open PowerShell with "Run as administrator" and run the same command again: the earlier ' +
                  "tasks' elevated runs own pytest's temp folder, so the verify scripts cannot clean it otherwise. Nothing was changed.")
        }
        $now = (git rev-parse --abbrev-ref HEAD)
        if ($now -ne $branch) { Fail "on branch $now; run: git fetch origin; git checkout $branch; git pull   (nothing was changed)" }
        $failed = @()
        $times = [ordered]@{}
        $chain = @($steps.Keys | Where-Object { if ($Stage -eq 'all') { $_ -ne 'verify11' } else { $_ -ne 'verify' } })
        foreach ($k in $chain) {
            $t = [Diagnostics.Stopwatch]::StartNew()
            try { & $steps[$k] } catch { Write-Host "$_" -ForegroundColor Red; $failed += $k }
            $times[$k] = [math]::Round($t.Elapsed.TotalMinutes, 2)
            Write-Host ("-- {0}: {1:N1} min{2}" -f $k, $t.Elapsed.TotalMinutes, $(if ($failed -contains $k) { ' (FAILED)' } else { '' }))
        }
        [IO.File]::WriteAllText((Join-Path $logDir 'all.json'), ([ordered]@{ failed = $failed; minutes = $sw.Elapsed.TotalMinutes; stage_minutes = $times
            date = (Get-Date -Format s); branch = $now; commit = (git rev-parse --short HEAD) } | ConvertTo-Json -Depth 3), $utf8)
        try { Stage-Push } catch { Write-Host "$_" -ForegroundColor Red; $failed += 'push' }
        Write-Host ("all stages took {0:N1} min" -f $sw.Elapsed.TotalMinutes)
        if ($failed) { Fail ("steps failed: " + ($failed -join ', ') + $(if ($failed -contains 'push') { ' (results are on disk, NOT pushed: run tools\run_T11.ps1 -Stage push)' } else { ' (results so far were pushed)' })) }
    }
    Write-Host "run_T11 ${Stage}: done" -ForegroundColor Green
} finally { Pop-Location }
