# run_T19.ps1 - T19 hybrid motor engine on the laptop: one command that re-measures what T19's changes made stale and measures
# everything verify_T19 needs, verifies T19 and everything before it, and pushes what it measured even if a step failed
# (PLAN 11.0 rule 3). Built on run_T18.ps1's pattern; the T7-T18 stages are run_T18's own chain (unchanged scripts).
#
# Run only when no T18 check is running on this computer, on this branch rebased onto T18's last commit (main after its merge). From an
# ELEVATED PowerShell with Wi-Fi ON, on mains power, Power mode "Best performance", OpenRocket 24.12 installed (T11 and T12 re-run
# their dev-only references), playwright-core under D:\flex. Close Edge and Chrome if you can:
#   cd D:\rocket\rocketstudio
#   git fetch origin; git checkout task/T19-hybrid-engine; git pull
#   powershell -ExecutionPolicy Bypass -File tools\run_T19.ps1 -Stage all
#
# What T19 made stale: engine/requirements.txt (CoolProp), core/modules.py and core/golden.py (the hybrid provider and runners),
# api/server.py and api/t19.py, the sidecar spec, the probe and the licence collection (CoolProp, the grids, the law library):
# every earlier code hash that covers engine/requirements.txt, core or api, so the whole T18 chain is measured again, T18's own
# stages included. T1 and T4 are untouched.
#
# Stages (-Stage all runs them in this order; every step runs even if an earlier one failed):
#   env        engine\requirements.txt (CoolProp now) into D:\rocket\venv and the test requirements; the build venv refreshed
#              (run_T2 -Stage venv); PyPI's CoolProp versions listed; versions        -> results\T19\env.json
#   grids      tools\t19\make_grids.py: the hybrid CEA grids from our own engine         -> data\hybrid\grids\*.json
#   golden     tools\run_T19.py golden: the V-HYB cases, missing goldens seeded once      -> results\T19\golden.json
#   tcbundle   tools\run_T18.py tcbundle: the ThrustCurve.org snapshot every installer build ships since T18 (MOT-07; kept while
#              its check passes), so T19's build is never made without it
#   valdata t7 t8 t9 t10 t3 t12 t13 t14 t15 t16 t17   as run_T18 (run_T18.ps1's stage functions)
#   t18        run_T18.ps1 -Stage goldens, engine, installer, e2e, capture, firstrun, report
#   engine     tools\run_T19.py engine (quiet machine first)                               -> results\T19\engine.json
#   report     metrics with the code hash; results\T19\summary.md
#   verify     verify_T0 ... verify_T18, verify_T19, verify_all; accepts only the known failures in $KnownFailures
#   push       commit results, the grids and the goldens; rebase; push
# After -Stage all, verify_T18 C1 still asks for a clean install of THIS build (its code hash and installer SHA-256 are new): repeat
# the GitHub Actions clean install (.github\workflows\t18-clean-install.yml, ADR-018 decision 24), then -Stage verify and -Stage push.
# -Stage t19 runs env, grids, golden, engine, report, verify, then push: for a round in which only T19's own files changed.
# Logs: results\T19\logs\<stage>.log
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('all', 't19', 'env', 'grids', 'golden', 'tcbundle', 'valdata', 't7', 't8', 't9', 't10', 't3', 't12', 't13', 't14', 't15', 't16', 't17', 't18', 'engine', 'report', 'verify', 'push')]
    [string]$Stage,
    [string]$Venv = 'D:\rocket\venv',
    [int]$Port = 9333,
    [string]$OpenRocketJar = '',
    [string]$Java = '',
    [string]$FreshDir = 'D:\rocket\install\T18-fresh',
    [string]$BuildVenv = 'D:\rocket\venv-t2'
)
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$out = Join-Path $repo 'results\T19'
$logDir = Join-Path $out 'logs'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$env:PYTHONIOENCODING = 'utf-8'
$env:MPLBACKEND = 'Agg'
$env:ROCKET_PYTHON = Join-Path $Venv 'Scripts\python.exe'
$env:ROCKET_T19_SOURCE = 'laptop'
$env:ROCKET_T18_SOURCE = 'laptop'
$env:ROCKET_BUILD_PYTHON = Join-Path $BuildVenv 'Scripts\python.exe'
if ($OpenRocketJar) { $env:ROCKET_OR_JAR = $OpenRocketJar }
if ($Java) { $env:ROCKET_OR_JAVA = $Java }
$py = $env:ROCKET_PYTHON
if (-not $env:PLAYWRIGHT_CORE) {
    # playwright-core for the e2e page runs (the owner keeps it under D:\flex)
    $pwc = @('D:\flex\node_modules\playwright-core', 'D:\flex\playwright-core') | Where-Object { Test-Path $_ } | Select-Object -First 1
    if ($pwc) { $env:PLAYWRIGHT_CORE = $pwc }
}
$utf8 = New-Object System.Text.UTF8Encoding($false)
$branch = 'task/T19-hybrid-engine'

function Fail([string]$msg) { throw "run_T19 ${Stage}: FAIL - $msg" }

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

function Py([string]$s, [string[]]$more = @()) { Run-Logged "t19_$s" $py (@('-u', 'tools\run_T19.py', $s) + $more) }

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
    [IO.File]::WriteAllText((Join-Path $d 'online_data.json'), ('{"enabled": false, "changed_utc": "' + (Get-Date).ToUniversalTime().ToString('s') + 'Z", "by": "run_T19 ' + $why + '"}'), $utf8)
    Write-Host "Online data OFF ($why)"
}


function Stage-Env {
    Run-Logged 'pip_engine' $py @('-m', 'pip', 'install', '--disable-pip-version-check', '--require-virtualenv', '--only-binary=:all:',
        '-r', 'engine\requirements.txt')
    Run-Logged 'pip_test' $py @('-m', 'pip', 'install', '--disable-pip-version-check', '--require-virtualenv', '--only-binary=:all:',
        '-r', 'engine\requirements-test.txt')
    & $py -m pip freeze --all | Set-Content -Path (Join-Path $logDir 'pip_freeze_engine.txt') -Encoding UTF8
    # PyPI's CoolProp versions (the pin was read from the GitHub tag; this confirms the wheel exists and nothing newer is out)
    $old = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    & $py -m pip index versions CoolProp 2>&1 | Set-Content -Path (Join-Path $logDir 'pypi_coolprop_versions.txt') -Encoding UTF8
    $ErrorActionPreference = $old
    # the build venv the sidecar is frozen from follows the requirements too (T17 laptop run 1: the shipped sidecar had no reportlab)
    PS-File 't2_venv' 'tools\run_T2.ps1' @('-Stage', 'venv')
    Py 'env'
}

function Stage-Grids {
    # HYB-04 (ADR-019 decision 6): the hybrid thermochemistry grids from our own NASA CEA engine; the spec stops without them
    try { Wait-Quiet 't19 grids' 300 10 10 } catch { Write-Host "machine state not read: $_" -ForegroundColor Yellow }
    Run-Logged 't19_grids' $py @('-u', 'tools\t19\make_grids.py', '--source', 'laptop')
}

function Stage-TcBundle {
    # MOT-07 (ADR-010 amendment 2): T18 ships the ThrustCurve.org snapshot in every installer; a build of this run without it would
    # fail verify_T18 M2, so the spec is told to stop instead (as run_T18's tcbundle stage)
    Run-Logged 't18_tcbundle' $py @('-u', 'tools\run_T18.py', 'tcbundle')
    if (Test-Path (Join-Path $repo 'build\thrustcurve_bundle\BUNDLE.json')) {
        $env:ROCKETSTUDIO_TC_BUNDLE = 'required'
        Write-Host 'tcbundle: every installer build of this run ships the ThrustCurve.org snapshot' -ForegroundColor Cyan
    }
}

function Stage-T18 {
    # T18's own stages through its own script (its code hash covers core, api and the spec, all changed by T19)
    $bad = @()
    foreach ($s in @('goldens', 'engine', 'installer', 'e2e', 'capture', 'firstrun', 'report')) {
        try { PS-File "t18_$s" 'tools\run_T18.ps1' @('-Stage', $s, '-Venv', $Venv, '-Port', "$Port", '-FreshDir', $FreshDir) }
        catch { Write-Host "$_" -ForegroundColor Red; $bad += $s }
    }
    if ($bad) { Fail ("t18 stages failed: " + ($bad -join ', ')) }
}

function Stage-Chain([string]$tag, [string]$script, [string[]]$stages, [string[]]$quiet, [string[]]$extra) {
    $bad = @()
    foreach ($s in $stages) {
        if ($s -eq 't2measure') { try { Wait-Quiet "$tag $s" 300 10 10 } catch { Write-Host "machine state not read: $_" -ForegroundColor Yellow } }
        elseif ($s -in $quiet) { try { Wait-Quiet "$tag $s" 300 10 10 } catch { Write-Host "machine state not read: $_" -ForegroundColor Yellow } }
        try { PS-File "${tag}_$s" $script (@('-Stage', $s, '-Venv', $Venv) + $extra) }
        catch { Write-Host "$_" -ForegroundColor Red; $bad += $s }
    }
    if ($bad) { Fail ("$tag stages failed: " + ($bad -join ', ')) }
}

function Or-Args { $a = @(); if ($OpenRocketJar) { $a += @('-OpenRocketJar', $OpenRocketJar) }; if ($Java) { $a += @('-Java', $Java) }; return $a }

function Stage-ValData {
    # the result files the validation page ships (help/validation.py RESULT_FILES), measured before the build (verify_T18 V2)
    $bad = @()
    $gv = Join-Path $repo 'results\T5\logs'
    New-Item -ItemType Directory -Force -Path $gv | Out-Null
    $old = $env:PYTHONPATH; $env:PYTHONPATH = (Join-Path $repo 'engine')
    try { Run-Logged 'golden_run' $py @('-m', 'rocketstudio', 'golden', 'run', '--out', (Join-Path $gv 'golden_verify.json'), '--json') }
    catch { Write-Host "$_" -ForegroundColor Red; $bad += 'golden' } finally { $env:PYTHONPATH = $old }
    try { Wait-Quiet 't3 measure' 300 10 10 } catch { Write-Host "machine state not read: $_" -ForegroundColor Yellow }
    try { PS-File 't3_measure' 'tools\run_T3.ps1' @('-Stage', 'measure', '-Venv', $Venv) } catch { Write-Host "$_" -ForegroundColor Red; $bad += 't3 measure' }
    try { Stage-Chain 't11' 'tools\run_T11.ps1' @('env', 'reference', 'engine', 'compare', 'report') @() (Or-Args) } catch { Write-Host "$_" -ForegroundColor Red; $bad += 't11' }
    try { Stage-Chain 't12' 'tools\run_T12.ps1' @('env', 'reference', 'engine', 'compare') @('engine') (@('-Port', "$Port") + (Or-Args)) } catch { Write-Host "$_" -ForegroundColor Red; $bad += 't12 engine' }
    try { Stage-Chain 't14' 'tools\run_T14.ps1' @('engine') @('engine') @('-Port', "$Port") } catch { Write-Host "$_" -ForegroundColor Red; $bad += 't14 engine' }
    try { Stage-Chain 't15' 'tools\run_T15.ps1' @('engine') @('engine') @('-Port', "$Port") } catch { Write-Host "$_" -ForegroundColor Red; $bad += 't15 engine' }
    if ($bad) { Fail ("validation data stages failed: " + ($bad -join ', ')) }
}

function Stage-T7 { Stage-Chain 't7' 'tools\run_T7.ps1' @('env', 'tables', 'engine', 't5', 'build', 't2measure', 't2offline', 'bench', 'e2e', 't7e2e', 'capture', 't2report', 't6report', 'report') @('bench', 'e2e') @('-Port', "$Port") }
function Stage-T8 { Stage-Chain 't8' 'tools\run_T8.ps1' @('engine', 'report') @('engine') @('-Port', "$Port") }
function Stage-T9 { Stage-Chain 't9' 'tools\run_T9.ps1' @('engine', 'e2e', 'report') @('engine', 'e2e') @('-Port', "$Port") }
function Stage-T10 { Stage-Chain 't10' 'tools\run_T10.ps1' @('engine', 'installer', 'capture', 'e2e', 'report') @('engine') @('-Port', "$Port") }
function Stage-T3 { Stage-Chain 't3' 'tools\run_T3.ps1' @('offline') @() @() }
function Stage-T12 { Online-Off 'before the T12 page run'; Stage-Chain 't12' 'tools\run_T12.ps1' @('e2e', 'report') @('e2e') (@('-Port', "$Port") + (Or-Args)) }
function Stage-T13 { Stage-Chain 't13' 'tools\run_T13.ps1' @('engine', 'bundle', 'e2e', 'report') @('engine', 'e2e') (@('-Port', "$Port") + (Or-Args)) }
function Stage-T14 { Stage-Chain 't14' 'tools\run_T14.ps1' @('e2e', 'capture', 'report') @('e2e') @('-Port', "$Port") }
function Stage-T15 { Stage-Chain 't15' 'tools\run_T15.ps1' @('e2e', 'capture', 'report') @('e2e') @('-Port', "$Port") }
function Stage-T16 { Stage-Chain 't16' 'tools\run_T16.ps1' @('engine', 'e2e', 'capture', 'report') @('engine', 'e2e') @('-Port', "$Port") }
function Stage-T17 { Stage-Chain 't17' 'tools\run_T17.ps1' @('engine', 'fixtures', 'e2e', 'capture', 'report') @('engine', 'e2e') @('-Port', "$Port") }

# Known failures: exactly those T18 carries (FR-T15-01, FR-T17-01) and T19's own FR-T19-02. FR-T15-01: T15 merged to main with verify_T15 B1 FAILING as written (owner's instruction, 2026-11-18; STATUS "T15 merged to
# main with one known failure"). The checks are not changed or skipped: verify_T15 and verify_all still run in full and still
# print FAIL. This stage accepts exactly that failure and nothing else: verify_T15 must fail on B1 alone, and verify_all must
# fail on verify_T15 alone. Any other failing check, or a B1 that starts to pass, is reported (a passing B1 means the known
# failure is cleared: the entry and this list must be updated). Written to logs\known_failures.json.
# FR-T17-01: verify_T17 S2 (the owner's timed Simple-mode test, CERT-07) not recorded, accepted by the owner (2026-11-27); S2 still fails
# until a time is recorded with tools\owner\timed_test_T17.ps1, and then this entry is removed.
# FR-T19-02 (ADR-019; decision A 2026-11-27, owner delegated): verify_T19 fails on B1 (tank pressure vs Zilliac and Karabeyoglu test 1)
# and A1 (V-HYB-05 kept out of the golden harness while FR-T19-02 is open) alone; any other verify_T19 failure is reported.
$KnownFailures = @{ 'verify_T15' = @('B1'); 'verify_T17' = @('S2'); 'verify_T19' = @('A1', 'B1') }
$KnownIds = @{ 'verify_T15' = 'FR-T15-01'; 'verify_T17' = 'FR-T17-01'; 'verify_T19' = 'FR-T19-02' }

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
    # T18's owner files (clean install, keyboard walkthrough) are read by verify_T18 from results\T18\owner as G2 left them
    $bad = @()
    $known = @()
    $keep = Join-Path $logDir 'pytest_by_verify'
    New-Item -ItemType Directory -Force -Path $keep | Out-Null
    # every earlier verify first, verify_T18, verify_T19, then verify_all
    foreach ($v in @('verify_T0', 'verify_T1', 'verify_T2', 'verify_T3', 'verify_T5', 'verify_T6', 'verify_T7', 'verify_T8', 'verify_T9', 'verify_T10', 'verify_T11',
                     'verify_T12', 'verify_T13', 'verify_T14', 'verify_T15', 'verify_T16', 'verify_T17', 'verify_T18', 'verify_T19', 'verify_all')) {
        $t0 = Get-Date
        $failed = $false
        try { PS-File $v "tools\$v.ps1" @() } catch { $failed = $true; $err = "$_" }
        if ($failed) {
            if ($KnownFailures.ContainsKey($v)) {
                $got = Failed-Checks $v
                $want = @($KnownFailures[$v])
                if ($got -and (@(Compare-Object $got $want).Count -eq 0)) {
                    $fr = $KnownIds[$v]
                    Write-Host "  $v`: FAIL on $($want -join ', ') alone: the known failure $fr (accepted; every other check PASS)" -ForegroundColor Yellow
                    $known += [ordered]@{ script = $v; failed_checks = $got; accepted_as = $fr }
                } else { Write-Host "$err; failing checks: $($got -join ', ') (known: $($want -join ', '))" -ForegroundColor Red; $bad += $v }
            } elseif ($v -eq 'verify_all') {
                $got = Failed-Scripts
                $want = @($KnownFailures.Keys)
                $ok = $got -and (@(Compare-Object $got $want).Count -eq 0) -and (@($known | ForEach-Object { $_.script }).Count -eq $want.Count)
                if ($ok) {
                    $ids = (@($want | Sort-Object | ForEach-Object { $KnownIds[$_] }) -join ', ')
                    Write-Host "  verify_all: FAIL on $($want -join ', ') alone (the known failures $ids; every other script PASS)" -ForegroundColor Yellow
                    $known += [ordered]@{ script = 'verify_all'; failed_scripts = $got; accepted_as = $ids }
                } else { Write-Host "$err; failing scripts: $($got -join ', ') (known: $($want -join ', '))" -ForegroundColor Red; $bad += $v }
            } else { Write-Host $err -ForegroundColor Red; $bad += $v }
        } elseif ($KnownFailures.ContainsKey($v)) {
            Write-Host "  $v`: PASS: the known failure $($KnownIds[$v]) no longer fails. Update STATUS and the known-failure list in run_T19.ps1" -ForegroundColor Yellow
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
    if (-not $online) { Fail 'push: GitHub not reachable after 5 min (Wi-Fi off?). Results are on disk; turn Wi-Fi on and run: tools\run_T19.ps1 -Stage push' }
    $paths = @('results', 'data/hybrid/grids', 'data/propellants/tables', 'engine/tests/golden', 'examples/goldens', 'docs/adr/ADR-008-chart-library.md', 'docs/offline.md', 'app/src-tauri/Cargo.lock') | Where-Object { Test-Path $_ }
    Say ("push: adding " + ($paths -join ', '))
    git add -- @paths
    if ($LASTEXITCODE -ne 0) { Fail "push: git add failed (exit $LASTEXITCODE)" }
    $staged = @(git diff --cached --name-only)
    Say "push: $($staged.Count) files staged"
    if ($staged.Count -gt 0) {
        git commit -q -m "T19: laptop results (HYB-01..05, HYB-08, HYB-09)"
        if ($LASTEXITCODE -ne 0) { Fail "push: git commit failed (exit $LASTEXITCODE)" }
    }
    $dirty = @(git status --porcelain --untracked-files=no | ForEach-Object { $_.Substring(3).Trim('"') } | Where-Object { $_ })
    $aside = $null
    if ($dirty.Count -gt 0) {
        $aside = Join-Path $env:TEMP ("rs_T19_local_changes_" + (Get-Date -Format 'yyyyMMdd_HHmmss'))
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
        'env'       = { Stage-Env }
        'grids'     = { Stage-Grids }
        'golden'    = { Py 'golden' }
        'tcbundle'  = { Stage-TcBundle }
        'valdata'   = { Stage-ValData }
        't7'        = { Stage-T7 }
        't8'        = { Stage-T8 }
        't9'        = { Stage-T9 }
        't10'       = { Stage-T10 }
        't3'        = { Stage-T3 }
        't12'       = { Stage-T12 }
        't13'       = { Stage-T13 }
        't14'       = { Stage-T14 }
        't15'       = { Stage-T15 }
        't16'       = { Stage-T16 }
        't17'       = { Stage-T17 }
        't18'       = { Stage-T18 }
        'engine'    = { try { Wait-Quiet 't19 engine' 300 10 10 } catch { Write-Host "machine state not read: $_" -ForegroundColor Yellow }; Py 'engine' }
        'report'    = { Py 'report' }
        'verify'    = { Stage-Verify }
    }
    if ($Stage -eq 'push') { Stage-Push }
    elseif ($Stage -notin @('all', 't19')) { & $steps[$Stage] }
    else {
        $sw = [Diagnostics.Stopwatch]::StartNew()
        if (-not (Is-Admin)) {
            Fail ('not elevated. Open PowerShell with "Run as administrator" (Start menu: right-click Windows PowerShell), ' +
                  'then run the same command again. The offline launches, captures, the fresh install and pytest temp folders need it; nothing was changed.')
        }
        $now = (git rev-parse --abbrev-ref HEAD)
        if ($now -ne $branch) { Fail "on branch $now; run: git fetch origin; git checkout $branch; git pull   (nothing was changed)" }
        Restore-Vendor
        try { Online-Off 'start of run_T19' } catch { Write-Host "online switch not reset: $_" -ForegroundColor Yellow }
        try { Machine-State 'start of run_T19' | Out-Null } catch { Write-Host "machine state not read: $_" -ForegroundColor Yellow }
        $br = @(Get-Process -Name 'msedge', 'chrome', 'firefox' -ErrorAction SilentlyContinue | Select-Object -ExpandProperty ProcessName -Unique)
        if ($br) { Write-Host ("NOTE: " + ($br -join ', ') + " running. Close the browsers if you can (the timing checks are sensitive to them); the run goes on.") -ForegroundColor Yellow }
        [IO.File]::AppendAllText((Join-Path $logDir 'machine_state.jsonl'), ([ordered]@{ when = 'browsers at the start of run_T19'; date = (Get-Date -Format s); browsers = @($br) } | ConvertTo-Json -Compress) + "`r`n")
        $failed = @()
        $times = [ordered]@{}
        $earlier = @('tcbundle', 'valdata', 't7', 't8', 't9', 't10', 't3', 't12', 't13', 't14', 't15', 't16', 't17', 't18')
        $chain = @($steps.Keys | Where-Object { $Stage -eq 'all' -or $_ -notin $earlier })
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
        if ($failed) { Fail ("steps failed: " + ($failed -join ', ') + $(if ($failed -contains 'push') { ' (results are on disk, NOT pushed: run tools\run_T19.ps1 -Stage push)' } else { ' (results so far were pushed)' })) }
    }
    Write-Host "run_T19 ${Stage}: done" -ForegroundColor Green
} finally { Pop-Location }
