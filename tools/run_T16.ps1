# run_T16.ps1 - T16 Monte Carlo on the laptop: one command that rebuilds and installs the app, re-measures what T16's code changes
# made stale (T13's, T14's and T15's page runs included), measures everything verify_T16 needs (engine: bit-identical repeats over
# pool sizes, ellipse coverage, the RocketPy MonteCarlo cross-check, the 1,000-run wall time, cancel/resume, stale, byte identity;
# the Monte Carlo page in the installed app; the offline capture of the page run), verifies T16 and everything before it, and
# pushes what it measured even if a step failed (PLAN 11.0 rule 3).
#
# Run only after T15 has merged to main and this branch has been rebased onto it. From an ELEVATED PowerShell with Wi-Fi ON, on
# mains power, Power mode "Best performance", OpenRocket 24.12 installed (C:\Program Files\OpenRocket; T11 and T12 re-run their
# dev-only references). playwright-core under D:\flex (PLAYWRIGHT_CORE is set from it when not set). Close Edge and Chrome if you
# can:
#   cd D:\rocket\rocketstudio
#   git fetch origin; git checkout task/T16-monte-carlo; git pull
#   powershell -ExecutionPolicy Bypass -File tools\run_T16.ps1 -Stage all
#
# What T16 made stale (and why it is measured again here):
#   T2, T5, T6, T7  core (module registry: mc's provider and dependencies), api (server: /v1/mc/ routes, the mc pool and its
#                   shutdown; ui_routes: the mc job; worker: mc ops; t15: the ceiling's Monte Carlo line), the UI (Monte Carlo
#                   page, flight_draw, Flight page KPI sigma, nav, main, tour, CSS): the app is built again, installed, launched,
#                   its e2e runs and the offline captures are repeated (t7 stage: every stage of run_T7 except verify and push)
#   T8, T9, T10     the api and UI in their code hashes: engine, page runs and reports again
#   T3              rocketstudio.flight changed (project_adapter dispersions, module summaries, series, checks, environment):
#                   run_T3 measure, offline (its numbers must not move: neutral dispersions leave every flight bit-identical)
#   T11, T12        their code hashes cover rocketstudio.flight / core: run again
#   T13             api/core/UI in its hash: engine, bundle, e2e, report (its page run must stay PASS)
#   T14             environment (site field boundary, read-time keys), core, api, UI: engine, e2e, capture, report
#   T15             flight (adapter, module, series, checks, environment), api (t15), UI (Flight page, flight_draw): engine,
#                   e2e, capture, report (its 0-packet capture and its page run must stay PASS)
#   T1, T4 are untouched (thermo and CFD files are not changed).
#
# Stages (-Stage all runs them in this order; every step runs even if an earlier one failed):
#   env        engine\requirements.txt into D:\rocket\venv (no new pins); versions -> results\T16\env.json
#   t7         every stage of tools\run_T7.ps1 except verify and push (builds and installs the app)
#   t8         tools\run_T8.ps1 -Stage engine, report
#   t9         tools\run_T9.ps1 -Stage engine, e2e, report
#   t10        tools\run_T10.ps1 -Stage engine, installer, capture, e2e, report
#   t3         tools\run_T3.ps1 -Stage measure, offline (quiet machine first)
#   t11        tools\run_T11.ps1 -Stage env, reference, engine, compare, report
#   t12        tools\run_T12.ps1 -Stage env, reference, engine, compare, e2e, report
#   t13        tools\run_T13.ps1 -Stage engine, bundle, e2e, report
#   t14        tools\run_T14.ps1 -Stage engine, e2e, capture, report
#   t15        tools\run_T15.ps1 -Stage engine, e2e, capture, report
#   engine     tools\run_T16.py engine: ellipse coverage on 100k points, bit-identical repeats (serial and pools of 1, 2 and the
#              physical cores), the 1,000-run wall time, cancel keeps runs and resume = uninterrupted, the watchdog, the
#              RocketPy MonteCarlo cross-check (tolerances written before the run, its plotting never called), stale,
#              byte identity, carry-overs, outputs, KPI sigma, network attempts             -> results\T16\engine.json
#   e2e        the installed app over CDP: tools\t16\e2e_T16.cjs (stochastic table, run with live points, cancel and resume,
#              landing map and ellipses, field drawn on the map, histograms, convergence, Flight page sigma, screenshots)
#                                                                                       -> results\T16\ui
#   capture    Online data OFF; tools\offline_check.ps1 -Task T16 with tools\t16\tour_T16.ps1 (the shipped app runs a 60-run Monte
#              Carlo in its worker pool and opens every tab) -> results\T16\logs\offline\offline_check_app.json
#   report     metrics with the code hash; results\T16\summary.md
#   verify     verify_T16, verify_T15 ... verify_T1, verify_all; accepts only the known failure FR-T15-01 (verify_T15 fails on
#              B1 alone, verify_all on verify_T15 alone) -> results\T16\logs\known_failures.json
#   push       commit results (and docs/adr/ADR-008-chart-library.md, which run_T6's report rewrites), rebase, push
# -Stage t16 runs env, engine, e2e, capture, report, verify, then push: for a round in which only T16's own files changed.
# -Stage t2 runs T2's offline launches again (run_T7 t2measure, t2report, t6report), then verify and push.
# Timed stages wait for a quiet CPU first and log the machine state in results\T16\logs\machine_state.jsonl.
# Logs: results\T16\logs\<stage>.log
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('all', 't16', 't2', 'env', 't7', 't8', 't9', 't10', 't3', 't11', 't12', 't13', 't14', 't15', 'engine', 'e2e', 'capture', 'report', 'verify', 'push')]
    [string]$Stage,
    [string]$Venv = 'D:\rocket\venv',
    [int]$Port = 9333,
    [string]$OpenRocketJar = '',
    [string]$Java = ''
)
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$out = Join-Path $repo 'results\T16'
$logDir = Join-Path $out 'logs'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$env:PYTHONIOENCODING = 'utf-8'
$env:MPLBACKEND = 'Agg'
$env:ROCKET_PYTHON = Join-Path $Venv 'Scripts\python.exe'
$env:ROCKET_T16_SOURCE = 'laptop'
if ($OpenRocketJar) { $env:ROCKET_OR_JAR = $OpenRocketJar }
if ($Java) { $env:ROCKET_OR_JAVA = $Java }
$py = $env:ROCKET_PYTHON
if (-not $env:PLAYWRIGHT_CORE) {
    # playwright-core for the e2e page runs (the owner keeps it under D:\flex)
    $pwc = @('D:\flex\node_modules\playwright-core', 'D:\flex\playwright-core') | Where-Object { Test-Path $_ } | Select-Object -First 1
    if ($pwc) { $env:PLAYWRIGHT_CORE = $pwc }
}
$utf8 = New-Object System.Text.UTF8Encoding($false)
$branch = 'task/T16-monte-carlo'

function Fail([string]$msg) { throw "run_T16 ${Stage}: FAIL - $msg" }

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

function Restore-Vendor {
    $v = Join-Path $repo 'app\ui\shell\vendor'
    Get-ChildItem $v -Recurse -File | Where-Object { $_.Name -ne 'manifest.json' } | Remove-Item -Force
    git checkout -- app/ui/shell/vendor
    if ($LASTEXITCODE -ne 0) { Fail 'git checkout of app/ui/shell/vendor failed' }
}

function Py([string]$s, [string[]]$more = @()) { Run-Logged $s $py (@('-u', 'tools\run_T16.py', $s) + $more) }

function Machine-State([string]$when) {
    # Power source, power mode and CPU load next to the timed measurements (as run_T12)
    $bat = @(Get-CimInstance Win32_Battery -ErrorAction SilentlyContinue)
    $ac = if ($bat.Count -eq 0) { 'no battery' } elseif ($bat[0].BatteryStatus -eq 2) { 'AC' } else { "battery (status $($bat[0].BatteryStatus), $($bat[0].EstimatedChargeRemaining) %)" }
    $cpu = @(Get-CimInstance Win32_Processor -ErrorAction SilentlyContinue)
    $load = ($cpu | Measure-Object -Property LoadPercentage -Average).Average
    $mhz = ($cpu | Select-Object -First 1).CurrentClockSpeed
    $max = ($cpu | Select-Object -First 1).MaxClockSpeed
    $a = @{}; Get-Process -ErrorAction SilentlyContinue | ForEach-Object { try { $a[$_.Id] = $_.TotalProcessorTime.TotalSeconds } catch {} }
    Start-Sleep -Seconds 5
    $top = @(Get-Process -ErrorAction SilentlyContinue | ForEach-Object {
        try { if ($a.ContainsKey($_.Id)) { [pscustomobject]@{ name = $_.ProcessName; pid = $_.Id; cpu_s = [math]::Round($_.TotalProcessorTime.TotalSeconds - $a[$_.Id], 2) } } } catch {}
    } | Where-Object { $_.name -ne 'Idle' -and $_.cpu_s -gt 0.05 } | Sort-Object cpu_s -Descending | Select-Object -First 8)
    $ov = (Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Control\Power\User\PowerSchemes' -ErrorAction SilentlyContinue).ActiveOverlayAcPowerScheme
    $modes = @{ 'ded574b5-45a0-4f42-8737-46345c09c238' = 'best performance'; '961cc777-2547-4f9d-8174-7d86181b8a7a' = 'best power efficiency'; '00000000-0000-0000-0000-000000000000' = 'balanced' }
    $mode = if ($ov -and $modes.ContainsKey("$ov")) { $modes["$ov"] } elseif ($ov) { "overlay $ov" } else { 'balanced (no overlay set)' }
    $topText = ($top | ForEach-Object { "$($_.name) $($_.cpu_s) s" }) -join ', '
    $row = [ordered]@{ when = $when; date = (Get-Date -Format s); power = $ac; power_mode = $mode; cpu_load_pct = $load; clock_MHz = $mhz; max_clock_MHz = $max;
                       top_cpu_5s = $top; logical_cpus = [Environment]::ProcessorCount }
    [IO.File]::AppendAllText((Join-Path $logDir 'machine_state.jsonl'), ($row | ConvertTo-Json -Compress) + "`r`n")
    Write-Host "machine: $when, power $ac, mode $mode, CPU $load % at $mhz/$max MHz; busiest over 5 s: $topText" -ForegroundColor Cyan
    if ($row.power_mode -ne 'best performance') { Write-Host "NOTE: power mode is $($row.power_mode); the timing checks want Settings > System > Power > Power mode: Best performance." -ForegroundColor Yellow }
    if ($ac -like 'battery*') { Write-Host 'NOTE: on battery; plug the charger in (timing checks).' -ForegroundColor Yellow }
    return $row
}

function Cpu-Load {
    try { return [math]::Round((Get-Counter '\Processor(_Total)\% Processor Time' -SampleInterval 1 -MaxSamples 1 -ErrorAction Stop).CounterSamples[0].CookedValue, 1) }
    catch { Start-Sleep -Seconds 1; return (Get-CimInstance Win32_Processor -ErrorAction SilentlyContinue | Measure-Object -Property LoadPercentage -Average).Average }
}

function Wait-Quiet([string]$before, [int]$maxS = 120, [double]$below = 15, [int]$needS = 5) {
    $sw = [Diagnostics.Stopwatch]::StartNew()
    $quiet = 0
    $last = $null
    while ($sw.Elapsed.TotalSeconds -lt $maxS -and $quiet -lt $needS) {
        $last = Cpu-Load
        if ($null -ne $last -and $last -lt $below) { $quiet++ } else { $quiet = 0 }
    }
    $settled = if ($quiet -ge $needS) { "settled below $below %" } else { "did NOT settle below $below % (last $last %)" }
    Machine-State ("before $before, waited {0:N0} s, {1}" -f $sw.Elapsed.TotalSeconds, $settled) | Out-Null
}

function App-Data { Join-Path $env:LOCALAPPDATA 'rocketstudio' }

function Online-Off([string]$why) {
    $d = App-Data
    New-Item -ItemType Directory -Force -Path $d | Out-Null
    [IO.File]::WriteAllText((Join-Path $d 'online_data.json'), ('{"enabled": false, "changed_utc": "' + (Get-Date).ToUniversalTime().ToString('s') + 'Z", "by": "run_T16 ' + $why + '"}'), $utf8)
    Write-Host "Online data OFF ($why)"
}

function Stage-Env {
    Run-Logged 'pip_engine' $py @('-m', 'pip', 'install', '--disable-pip-version-check', '--require-virtualenv', '--only-binary=:all:',
        '-r', 'engine\requirements.txt')
    & $py -m pip freeze --all | Set-Content -Path (Join-Path $logDir 'pip_freeze_engine.txt') -Encoding UTF8
    Py 'env'
}

function Stage-Chain([string]$tag, [string]$script, [string[]]$stages, [string[]]$quiet, [string[]]$extra) {
    $bad = @()
    foreach ($s in $stages) {
        if ($s -eq 't2measure') { try { Wait-Quiet "$tag $s" 300 10 10 } catch { Write-Host "machine state not read: $_" -ForegroundColor Yellow } }
        elseif ($s -in $quiet) { try { Wait-Quiet "$tag $s" } catch { Write-Host "machine state not read: $_" -ForegroundColor Yellow } }
        try { PS-File "${tag}_$s" $script (@('-Stage', $s, '-Venv', $Venv) + $extra) }
        catch { Write-Host "$_" -ForegroundColor Red; $bad += $s }
    }
    if ($bad) { Fail ("$tag stages failed: " + ($bad -join ', ')) }
}

function Or-Args { $a = @(); if ($OpenRocketJar) { $a += @('-OpenRocketJar', $OpenRocketJar) }; if ($Java) { $a += @('-Java', $Java) }; return $a }

function Stage-T7 { Stage-Chain 't7' 'tools\run_T7.ps1' @('env', 'tables', 'engine', 't5', 'build', 't2measure', 't2offline', 'bench', 'e2e', 't7e2e', 'capture', 't2report', 't6report', 'report') @('bench', 'e2e') @('-Port', "$Port") }
# T2's offline launches again (verify_T2 K5a), with run_T6's fixed adapter switch-off, then T2's and T6's reports (run_T6.ps1
# is in T6's code hash). -Stage t2 runs this, then verify and push; not part of -Stage all (t7 already measures T2)
function Stage-T2 { Stage-Chain 't2' 'tools\run_T7.ps1' @('t2measure', 't2report', 't6report') @() @('-Port', "$Port") }
function Stage-T8 { Stage-Chain 't8' 'tools\run_T8.ps1' @('engine', 'report') @('engine') @('-Port', "$Port") }
function Stage-T9 { Stage-Chain 't9' 'tools\run_T9.ps1' @('engine', 'e2e', 'report') @('engine', 'e2e') @('-Port', "$Port") }
function Stage-T10 { Stage-Chain 't10' 'tools\run_T10.ps1' @('engine', 'installer', 'capture', 'e2e', 'report') @('engine') @('-Port', "$Port") }
function Stage-T3 {
    # the 3-DOF and RocketPy timings in the set and timing stages want a quiet machine (as run_T12's t3 stage)
    try { Wait-Quiet 't3 measure' 300 10 10 } catch { Write-Host "machine state not read: $_" -ForegroundColor Yellow }
    $bad = @()
    foreach ($s in @('measure', 'offline')) {
        try { PS-File "t3_$s" 'tools\run_T3.ps1' @('-Stage', $s, '-Venv', $Venv) } catch { Write-Host "$_" -ForegroundColor Red; $bad += $s }
    }
    if ($bad) { Fail ("T3 stages failed: " + ($bad -join ', ')) }
}
function Stage-T11 { Stage-Chain 't11' 'tools\run_T11.ps1' @('env', 'reference', 'engine', 'compare', 'report') @() (Or-Args) }
function Stage-T12 { Online-Off 'before the T12 page run'; Stage-Chain 't12' 'tools\run_T12.ps1' @('env', 'reference', 'engine', 'compare', 'e2e', 'report') @('engine', 'e2e') (@('-Port', "$Port") + (Or-Args)) }

function Stage-T13 {
    # run_T13's own stages (it sets ROCKET_T13_SOURCE itself); its page run wants a quiet machine
    $bad = @()
    foreach ($s in @('engine', 'bundle', 'e2e', 'report')) {
        if ($s -in @('engine', 'e2e')) { try { Wait-Quiet "t13 $s" 300 10 10 } catch { Write-Host "machine state not read: $_" -ForegroundColor Yellow } }
        try { PS-File "t13_$s" 'tools\run_T13.ps1' (@('-Stage', $s, '-Venv', $Venv, '-Port', "$Port") + (Or-Args)) } catch { Write-Host "$_" -ForegroundColor Red; $bad += $s }
    }
    if ($bad) { Fail ("T13 stages failed: " + ($bad -join ', ')) }
}

function Stage-T14 {
    # T14's own stages (run_T14 sets ROCKET_T14_SOURCE itself): its engine numbers, its page run and its 0-packet capture must stay PASS
    $bad = @()
    foreach ($s in @('engine', 'e2e', 'capture', 'report')) {
        if ($s -in @('engine', 'e2e')) { try { Wait-Quiet "t14 $s" 300 10 10 } catch { Write-Host "machine state not read: $_" -ForegroundColor Yellow } }
        try { PS-File "t14_$s" 'tools\run_T14.ps1' @('-Stage', $s, '-Venv', $Venv, '-Port', "$Port") } catch { Write-Host "$_" -ForegroundColor Red; $bad += $s }
    }
    if ($bad) { Fail ("T14 stages failed: " + ($bad -join ', ')) }
}

function Stage-T15 {
    # T15's own stages (run_T15 sets ROCKET_T15_SOURCE itself): its engine numbers (RocketPy flights bit-identical with neutral
    # dispersions), its page run and its 0-packet capture must stay PASS
    $bad = @()
    foreach ($s in @('engine', 'e2e', 'capture', 'report')) {
        if ($s -in @('engine', 'e2e')) { try { Wait-Quiet "t15 $s" 300 10 10 } catch { Write-Host "machine state not read: $_" -ForegroundColor Yellow } }
        try { PS-File "t15_$s" 'tools\run_T15.ps1' @('-Stage', $s, '-Venv', $Venv, '-Port', "$Port") } catch { Write-Host "$_" -ForegroundColor Red; $bad += $s }
    }
    if ($bad) { Fail ("T15 stages failed: " + ($bad -join ', ')) }
}

function Stage-E2E {
    # the installed app (built by the t7 stage) launched by the T6 launcher, driven over CDP; no network needed
    Online-Off 'before the page run'
    try { Wait-Quiet 't16 e2e' 300 10 10 } catch { Write-Host "machine state not read: $_" -ForegroundColor Yellow }
    PS-File 't16e2e' 'tools\run_T6.ps1' @('-Stage', 'e2e', '-Venv', $Venv, '-Port', "$Port", '-E2EScript', 'tools\t16\e2e_T16.cjs', '-E2EOutDir', 'results\T16')
}

function Default-Routes { @(Get-NetRoute -DestinationPrefix '0.0.0.0/0' -ErrorAction SilentlyContinue).Count }

function Stage-Capture {
    # verify_T16 N2: 0 network packets in the page run (the shipped app, no remote-debugging port), Wi-Fi on
    if (-not (Is-Admin)) { Fail 'needs an elevated PowerShell (ETW capture)' }
    if ((Default-Routes) -eq 0) { Fail 'no default route: turn Wi-Fi on (the capture must see a working network)' }
    Online-Off 'before the capture'
    Remove-Item (Join-Path $logDir 'offline\offline_check_app.json') -Force -ErrorAction SilentlyContinue
    Remove-Item (Join-Path $logDir 'offline\tour_report.json') -Force -ErrorAction SilentlyContinue
    PS-File 'capture' 'tools\offline_check.ps1' @('-Task', 'T16', '-Tour', 'tools\t16\tour_T16.ps1')
}

# FR-T15-01: T15 merged to main with verify_T15 B1 FAILING as written (owner's instruction, 2026-11-18; STATUS "T15 merged to
# main with one known failure"). The checks are not changed or skipped: verify_T15 and verify_all still run in full and still
# print FAIL. This stage accepts exactly that failure and nothing else: verify_T15 must fail on B1 alone, and verify_all must
# fail on verify_T15 alone. Any other failing check, or a B1 that starts to pass, is reported (a passing B1 means the known
# failure is cleared: the entry and this list must be updated). Written to logs\known_failures.json.
$KnownFailures = @{ 'verify_T15' = @('B1') }

function Failed-Checks([string]$v) {
    $f = Join-Path $logDir "$v.log"
    if (-not (Test-Path $f)) { return $null }
    @(Select-String -Path $f -Pattern '^\[FAIL\]\s+(\S+)' | ForEach-Object { $_.Matches[0].Groups[1].Value } | Sort-Object -Unique)
}

function Failed-Scripts {
    $f = Join-Path $logDir 'verify_all.log'
    if (-not (Test-Path $f)) { return $null }
    @(Select-String -Path $f -Pattern '^\s*(verify_T\d+)\.ps1\s+FAIL' | ForEach-Object { $_.Matches[0].Groups[1].Value } | Sort-Object -Unique)
}

function Stage-Verify {
    $bad = @()
    $known = @()
    $keep = Join-Path $logDir 'pytest_by_verify'
    New-Item -ItemType Directory -Force -Path $keep | Out-Null
    foreach ($v in @('verify_T16', 'verify_T15', 'verify_T14', 'verify_T13', 'verify_T12', 'verify_T11', 'verify_T10', 'verify_T9', 'verify_T8', 'verify_T7', 'verify_T6', 'verify_T5',
                     'verify_T3', 'verify_T2', 'verify_T1', 'verify_all')) {
        $t0 = Get-Date
        $failed = $false
        try { PS-File $v "tools\$v.ps1" @() } catch { $failed = $true; $err = "$_" }
        if ($failed) {
            if ($KnownFailures.ContainsKey($v)) {
                $got = Failed-Checks $v
                $want = @($KnownFailures[$v])
                if ($got -and (@(Compare-Object $got $want).Count -eq 0)) {
                    Write-Host "  $v`: FAIL on $($want -join ', ') alone: the known failure FR-T15-01 (accepted; every other check PASS)" -ForegroundColor Yellow
                    $known += [ordered]@{ script = $v; failed_checks = $got; accepted_as = 'FR-T15-01' }
                } else { Write-Host "$err; failing checks: $($got -join ', ') (known: $($want -join ', '))" -ForegroundColor Red; $bad += $v }
            } elseif ($v -eq 'verify_all') {
                $got = Failed-Scripts
                $want = @($KnownFailures.Keys)
                $ok = $got -and (@(Compare-Object $got $want).Count -eq 0) -and (@($known | ForEach-Object { $_.script }).Count -eq $want.Count)
                if ($ok) {
                    Write-Host "  verify_all: FAIL on $($want -join ', ') alone (the known failure FR-T15-01; every other script PASS)" -ForegroundColor Yellow
                    $known += [ordered]@{ script = 'verify_all'; failed_scripts = $got; accepted_as = 'FR-T15-01' }
                } else { Write-Host "$err; failing scripts: $($got -join ', ') (known: $($want -join ', '))" -ForegroundColor Red; $bad += $v }
            } else { Write-Host $err -ForegroundColor Red; $bad += $v }
        } elseif ($KnownFailures.ContainsKey($v)) {
            Write-Host "  $v`: PASS: the known failure FR-T15-01 no longer fails. Update STATUS and the known-failure list in run_T16.ps1" -ForegroundColor Yellow
            $known += [ordered]@{ script = $v; failed_checks = @(); accepted_as = 'cleared' }
        }
        Copy-Item (Join-Path $logDir "$v.log") (Join-Path $logDir "$v.txt") -Force -ErrorAction SilentlyContinue
        foreach ($f in @(Get-ChildItem (Join-Path $repo 'results') -Recurse -File -Filter 'pytest*.txt' -ErrorAction SilentlyContinue |
                         Where-Object { $_.LastWriteTime -ge $t0 -and $_.FullName -notlike "$keep*" })) {
            $name = ($f.FullName.Substring($repo.Length + 1) -replace '^results\\', '' -replace '\\logs\\', '_' -replace '\\', '_')
            Copy-Item $f.FullName (Join-Path $keep "${v}__$name") -Force
            $tail = (Get-Content $f.FullName -Tail 1)
            if ($tail -match 'failed|error') { Write-Host "  $v`: $name ends '$tail' (kept as logs\pytest_by_verify\${v}__$name)" -ForegroundColor Yellow }
        }
    }
    [IO.File]::WriteAllText((Join-Path $logDir 'known_failures.json'),
        (ConvertTo-Json -Depth 5 ([ordered]@{ written = (Get-Date).ToString('s'); known = $known; other_failures = $bad })))
    if ($bad) { Fail ("failed: " + ($bad -join ', ')) }
}

function Stage-Push {
    # as run_T12: exit codes and the ls-remote comparison decide success; tracked local changes are kept aside, never stashed
    $ErrorActionPreference = 'Continue'
    $log = Join-Path $logDir 'push.log'
    function Say([string]$m) { Write-Host $m; [IO.File]::AppendAllText($log, $m + "`r`n") }
    [IO.File]::WriteAllText($log, '')
    $now = (git rev-parse --abbrev-ref HEAD)
    if ($now -ne $branch) { Fail "push: on branch $now, not $branch" }
    Get-NetAdapter -Physical -ErrorAction SilentlyContinue | Where-Object { $_.Status -eq 'Disabled' } | ForEach-Object {
        Say "push: enabling network adapter $($_.Name)"; Enable-NetAdapter -Name $_.Name -Confirm:$false -ErrorAction SilentlyContinue }
    $online = $false
    for ($k = 0; $k -lt 300; $k++) {
        if (@(Get-NetRoute -DestinationPrefix '0.0.0.0/0' -ErrorAction SilentlyContinue).Count -gt 0) {
            git ls-remote --heads origin $branch *> $null
            if ($LASTEXITCODE -eq 0) { $online = $true; break }
        }
        Start-Sleep -Seconds 1
    }
    if (-not $online) { Fail 'push: GitHub not reachable after 5 min (Wi-Fi off?). Results are on disk; turn Wi-Fi on and run: tools\run_T16.ps1 -Stage push' }
    $paths = @('results', 'data/propellants/tables', 'engine/tests/golden', 'docs/adr/ADR-008-chart-library.md', 'app/src-tauri/Cargo.lock') | Where-Object { Test-Path $_ }
    Say ("push: adding " + ($paths -join ', '))
    git add -- @paths
    if ($LASTEXITCODE -ne 0) { Fail "push: git add failed (exit $LASTEXITCODE)" }
    $staged = @(git diff --cached --name-only)
    Say "push: $($staged.Count) files staged"
    if ($staged.Count -gt 0) {
        git commit -q -m "T16: laptop results"
        if ($LASTEXITCODE -ne 0) { Fail "push: git commit failed (exit $LASTEXITCODE)" }
    }
    $dirty = @(git status --porcelain --untracked-files=no | ForEach-Object { $_.Substring(3).Trim('"') } | Where-Object { $_ })
    $aside = $null
    if ($dirty.Count -gt 0) {
        $aside = Join-Path $env:TEMP ("rs_T16_local_changes_" + (Get-Date -Format 'yyyyMMdd_HHmmss'))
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
    if (-not $ok) { Fail "push: git push failed 3 times (see $log)" }
    $remote = ((git ls-remote --heads origin $branch) -split '\s+')[0]
    $local = (git rev-parse HEAD)
    if ($remote -ne $local) { Fail "push: the remote branch is at $remote, not $local" }
    Say "push: done, $ahead commit(s), remote at $($local.Substring(0, 7))"
}

Push-Location $repo
try {
    if (-not (Test-Path $py)) { Fail "$py not found (engine venv; tools\setup_env.ps1)" }
    $steps = [ordered]@{
        'env'     = { Stage-Env }
        't7'      = { Stage-T7 }
        't8'      = { Stage-T8 }
        't9'      = { Stage-T9 }
        't10'     = { Stage-T10 }
        't3'      = { Stage-T3 }
        't11'     = { Stage-T11 }
        't12'     = { Stage-T12 }
        't13'     = { Stage-T13 }
        't14'     = { Stage-T14 }
        't15'     = { Stage-T15 }
        't2'      = { Stage-T2 }
        'engine'  = { try { Wait-Quiet 't16 engine' 300 10 10 } catch { Write-Host "machine state not read: $_" -ForegroundColor Yellow }; Py 'engine' }
        'e2e'     = { Stage-E2E }
        'capture' = { Stage-Capture }
        'report'  = { Py 'report' }
        'verify'  = { Stage-Verify }
    }
    if ($Stage -eq 'push') { Stage-Push }
    elseif ($Stage -notin @('all', 't16', 't2')) { & $steps[$Stage] }
    else {
        $sw = [Diagnostics.Stopwatch]::StartNew()
        if (-not (Is-Admin)) {
            Fail ('not elevated. Open PowerShell with "Run as administrator" (Start menu: right-click Windows PowerShell), ' +
                  'then run the same command again. The T7/T2 offline launches, captures and pytest temp folders need it; nothing was changed.')
        }
        $now = (git rev-parse --abbrev-ref HEAD)
        if ($now -ne $branch) { Fail "on branch $now; run: git fetch origin; git checkout $branch; git pull   (nothing was changed)" }
        Restore-Vendor
        try { Online-Off 'start of run_T16' } catch { Write-Host "online switch not reset: $_" -ForegroundColor Yellow }
        try { Machine-State 'start of run_T16' | Out-Null } catch { Write-Host "machine state not read: $_" -ForegroundColor Yellow }
        # browsers compete with the app's WebView2 for the start-up timing (verify_T2 K1: T13 round 1 measured 2.25 s and
        # round 2 1.69 s with Edge and Chrome running, 1.08 s in the T12 run without them); a note, not a stop. The names are
        # logged with the machine state so the K1 number can be read against them
        $br = @(Get-Process -Name 'msedge', 'chrome', 'firefox' -ErrorAction SilentlyContinue | Select-Object -ExpandProperty ProcessName -Unique)
        if ($br) { Write-Host ("NOTE: " + ($br -join ', ') + " running. Close the browsers if you can (the timing checks, verify_T2 K1 above all, are sensitive to them); the run goes on.") -ForegroundColor Yellow }
        [IO.File]::AppendAllText((Join-Path $logDir 'machine_state.jsonl'), ([ordered]@{ when = 'browsers at the start of run_T16'; date = (Get-Date -Format s); browsers = @($br) } | ConvertTo-Json -Compress) + "`r`n")
        $failed = @()
        $times = [ordered]@{}
        $chain = if ($Stage -eq 't2') { @('t2', 'verify') }
                 else { @($steps.Keys | Where-Object { $_ -ne 't2' -and ($Stage -eq 'all' -or $_ -notin @('t7', 't8', 't9', 't10', 't3', 't11', 't12', 't13', 't14', 't15')) }) }
        foreach ($k in $chain) {
            $t = [Diagnostics.Stopwatch]::StartNew()
            try { & $steps[$k] } catch { Write-Host "$_" -ForegroundColor Red; $failed += $k }
            $times[$k] = [math]::Round($t.Elapsed.TotalMinutes, 2)
            Write-Host ("-- {0}: {1:N1} min{2}" -f $k, $t.Elapsed.TotalMinutes, $(if ($failed -contains $k) { ' (FAILED)' } else { '' }))
        }
        [IO.File]::WriteAllText((Join-Path $logDir 'all.json'), ([ordered]@{ failed = $failed; minutes = $sw.Elapsed.TotalMinutes; stage_minutes = $times
            date = (Get-Date -Format s); admin = (Is-Admin); branch = $now; commit = (git rev-parse --short HEAD) } | ConvertTo-Json -Depth 3), $utf8)
        try { Stage-Push } catch { Write-Host "$_" -ForegroundColor Red; $failed += 'push' }
        Write-Host ("all stages took {0:N1} min" -f $sw.Elapsed.TotalMinutes)
        if ($failed) { Fail ("steps failed: " + ($failed -join ', ') + $(if ($failed -contains 'push') { ' (results are on disk, NOT pushed: run tools\run_T16.ps1 -Stage push)' } else { ' (results so far were pushed)' })) }
    }
    Write-Host "run_T16 ${Stage}: done" -ForegroundColor Green
} finally { Pop-Location }
