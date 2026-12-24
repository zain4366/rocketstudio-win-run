# run_T7.ps1 - T7 Propellants on the laptop: one command that rebuilds the app, measures everything
# the T7 checks need (NASA CEA numbers, the page in the installed app, the offline capture),
# re-measures what T7's code changes made stale (T5, T2, T6), verifies, and pushes what it measured
# even if a step failed (PLAN 11.0 rule 3).
#
# Run from an ELEVATED PowerShell with Wi-Fi ON:
#   cd D:\rocket\rocketstudio
#   git fetch origin; git checkout task/T7-propellants; git pull
#   powershell -ExecutionPolicy Bypass -File tools\run_T7.ps1 -Stage all
#
# Stages (-Stage all runs them in this order; every step runs even if an earlier one failed):
#   env        versions                                          -> results\T7\env.json, results\T6\env.json
#   tables     embedded tables from NASA CEA for every library record  -> data\propellants\tables
#   engine     library solve, optimum O/F, KNSB/KNDX, fallback chain, pool vs serial, cancel timing
#                                                                 -> results\T7\engine.json
#   t5         tools\run_T5.ps1 env, golden, cli, report (propellants code is inside the T5 hash)
#   build      tools\run_T6.ps1 -Stage build (sidecar with the T7 routes and data, shell, installer)
#   t2measure  5 self-test launches with the network adapters off (turned back on afterwards)
#   t2offline  ETW capture of the T2 tour, Wi-Fi on
#   bench      chart benchmark in WebView2 (unchanged code; keeps results\T6 complete for this build)
#   e2e        T6 e2e run of the installed app over CDP                 -> results\T6\ui
#   t7e2e      Propellants page run of the installed app over CDP: screenshots (Point, Sweeps,
#              Library in Dark and Light), sweep job progress and cancel -> results\T7\ui
#   capture    the app as shipped tours itself (with a propellant solve and sweep) under ETW
#   t2report, t6report, report   metrics with the new code hashes; results\T7\summary.md
#   verify     verify_T7, verify_T6, verify_T2, verify_T5, verify_all
#   push       commit results and tables, pull --rebase, push the branch
# Logs: results\T7\logs\<stage>.log
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('all', 'env', 'tables', 'engine', 't5', 'build', 't2measure', 't2offline', 'bench', 'e2e', 't7e2e', 'capture',
                 't2report', 't6report', 'report', 'verify', 'push')]
    [string]$Stage,
    [string]$Venv = 'D:\rocket\venv',
    [int]$Port = 9333
)
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$out = Join-Path $repo 'results\T7'
$logDir = Join-Path $out 'logs'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$env:PYTHONIOENCODING = 'utf-8'
$env:ROCKET_PYTHON = Join-Path $Venv 'Scripts\python.exe'
$py = $env:ROCKET_PYTHON
$utf8 = New-Object System.Text.UTF8Encoding($false)
$branch = 'task/T7-propellants'

function Fail([string]$msg) { throw "run_T7 ${Stage}: FAIL - $msg" }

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

function T6([string]$s, [string[]]$more = @()) { PS-File "t6_$s" 'tools\run_T6.ps1' (@('-Stage', $s, '-Venv', $Venv, '-Port', "$Port") + $more) }

function Py([string]$s) { Run-Logged $s $py @('-u', 'tools\run_T7.py', $s) }

function Is-Admin { ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator) }

function Restore-Vendor {
    # pinned vendor bytes (verify_T6 V1): files checked out with CRLF would not match the manifest
    $v = Join-Path $repo 'app\ui\shell\vendor'
    Get-ChildItem $v -Recurse -File | Where-Object { $_.Name -ne 'manifest.json' } | Remove-Item -Force
    git checkout -- app/ui/shell/vendor
    if ($LASTEXITCODE -ne 0) { Fail 'git checkout of app/ui/shell/vendor failed' }
}

function Stage-T5 {
    $bad = @()
    foreach ($s in @('env', 'golden', 'cli', 'report')) {
        try { PS-File "t5_$s" 'tools\run_T5.ps1' @('-Stage', $s, '-Venv', $Venv) } catch { Write-Host "$_" -ForegroundColor Red; $bad += $s }
    }
    if ($bad) { Fail ("T5 stages failed: " + ($bad -join ', ')) }
}

function Stage-T7E2E {
    # old screenshots and results must not stand in for this build's
    Remove-Item (Join-Path $out 'ui') -Recurse -Force -ErrorAction SilentlyContinue
    PS-File 't7e2e' 'tools\run_T6.ps1' @('-Stage', 'e2e', '-Venv', $Venv, '-Port', "$Port", '-E2EScript', 'tools\t7\e2e_T7.cjs', '-E2EOutDir', 'results\T7')
}

function Stage-Verify {
    $bad = @()
    foreach ($v in @('verify_T7', 'verify_T6', 'verify_T2', 'verify_T5', 'verify_all')) {
        try { PS-File $v "tools\$v.ps1" @() } catch { Write-Host "$_" -ForegroundColor Red; $bad += $v }
        Copy-Item (Join-Path $logDir "$v.log") (Join-Path $logDir "$v.txt") -Force -ErrorAction SilentlyContinue
    }
    if ($bad) { Fail ("failed: " + ($bad -join ', ')) }
}

function Stage-Push {
    # raw captures stay local (.gitignore); their JSON summaries are committed
    git add results/T7 results/T6 results/T5 results/T2 data/propellants/tables engine/tests/golden docs/adr/ADR-008-chart-library.md
    if (Test-Path 'app\src-tauri\Cargo.lock') { git add app/src-tauri/Cargo.lock }
    git commit -m "T7: laptop results"
    git pull --rebase --autostash origin $branch
    git push origin HEAD
    if ($LASTEXITCODE -ne 0) { Fail 'git push failed' }
}

Push-Location $repo
try {
    if (-not (Test-Path $py)) { Fail "$py not found (engine venv; tools\setup_env.ps1)" }
    $steps = [ordered]@{
        'env'       = { T6 'env'; Py 'env' }
        'tables'    = { Py 'tables' }
        'engine'    = { Py 'engine' }
        't5'        = { Stage-T5 }
        'build'     = { T6 'build' }
        't2measure' = { T6 't2measure' }
        't2offline' = { T6 't2offline' }
        'bench'     = { T6 'bench' }
        'e2e'       = { T6 'e2e' }
        't7e2e'     = { Stage-T7E2E }
        'capture'   = { T6 'capture' }
        't2report'  = { T6 't2report' }
        't6report'  = { T6 'report' }
        'report'    = { Py 'report' }
        'verify'    = { Stage-Verify }
    }
    if ($Stage -eq 'push') { Stage-Push }
    elseif ($Stage -ne 'all') { & $steps[$Stage] }
    else {
        $sw = [Diagnostics.Stopwatch]::StartNew()
        if (-not (Is-Admin)) {
            Fail ('not elevated. Open PowerShell with "Run as administrator" (Start menu: right-click Windows PowerShell), ' +
                  'then run the same command again. The offline launches and both captures need it; nothing was changed.')
        }
        $now = (git rev-parse --abbrev-ref HEAD)
        if ($now -ne $branch) { Fail "on branch $now; run: git fetch origin; git checkout $branch; git pull   (nothing was changed)" }
        Restore-Vendor
        $failed = @()
        $times = [ordered]@{}
        foreach ($k in $steps.Keys) {
            $t = [Diagnostics.Stopwatch]::StartNew()
            try { & $steps[$k] } catch { Write-Host "$_" -ForegroundColor Red; $failed += $k }
            $times[$k] = [math]::Round($t.Elapsed.TotalMinutes, 2)
            Write-Host ("-- {0}: {1:N1} min{2}" -f $k, $t.Elapsed.TotalMinutes, $(if ($failed -contains $k) { ' (FAILED)' } else { '' }))
        }
        [IO.File]::WriteAllText((Join-Path $logDir 'all.json'), ([ordered]@{ failed = $failed; minutes = $sw.Elapsed.TotalMinutes; stage_minutes = $times
            date = (Get-Date -Format s); admin = (Is-Admin); branch = $now; commit = (git rev-parse --short HEAD) } | ConvertTo-Json -Depth 3), $utf8)
        for ($k = 0; $k -lt 120 -and @(Get-NetRoute -DestinationPrefix '0.0.0.0/0' -ErrorAction SilentlyContinue).Count -eq 0; $k++) { Start-Sleep -Seconds 1 }
        Stage-Push
        Write-Host ("all stages took {0:N1} min" -f $sw.Elapsed.TotalMinutes)
        if ($failed) { Fail ("steps failed: " + ($failed -join ', ') + " (results so far were pushed)") }
    }
    Write-Host "run_T7 ${Stage}: done" -ForegroundColor Green
} finally { Pop-Location }
