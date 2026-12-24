# run_T21.ps1 - T21 Monte Carlo advanced and throat erosion on the laptop: one command that re-measures what T21's changes made stale
# and measures everything verify_T21 needs, verifies T21 and everything before it, and pushes what it measured even if a step failed
# (PLAN 11.0 rule 3). Built on run_T20.ps1's pattern; the T7-T20 stages are run_T20's own (unchanged script, called stage by stage).
#
# Run only when no T18, T19 or T20 check is running on this computer, on this branch rebased onto T20's last commit (main after its merge). From an
# ELEVATED PowerShell with Wi-Fi ON, on mains power, Power mode "Best performance", OpenRocket 24.12 installed (T11 and T12 re-run
# their dev-only references), playwright-core under D:\flex, the T8 openMotor venv (D:\rocket\venv-om, made by run_T8 -Stage
# openmotor if missing). Close Edge and Chrome if you can. Run it in the folder whose checked-out branch is task/T21-mc-advanced:
#   cd D:\rocket\rocketstudio
#   git fetch origin; git checkout task/T21-mc-advanced; git pull
#   powershell -ExecutionPolicy Bypass -File tools\run_T21.ps1 -Stage all
#
# What T21 made stale: core/modules.py and core/pipeline.py (the Monte Carlo's motor-row dependency, inputs read by a solver),
# the mc package (sampling, runner, module), solid ballistics/motor/module/ric (throat erosion), the testdata package and api/t20.py
# (the erosion fit), api/t16.py and api/server.py (routes), the UI (Monte Carlo, Solid Motor, Test Data pages, nav), two .ric test
# files: every earlier code hash that covers core, api, solid, mc, testdata, the UI or the test data, so the whole T20 chain is
# measured again.
#
# Stages (-Stage all runs them in this order; every step runs even if an earlier one failed):
#   env        engine\requirements.txt into D:\rocket\venv and the test requirements; the build venv refreshed (run_T2 -Stage venv);
#              versions                                                                       -> results\T21\env.json
#   grids golden valdata t7 t8 t9 t10 t3 t12 t13 t14 t15 t16 t17 t18 t19   as run_T20 (run_T20.ps1 -Stage <name>); after golden:
#   golden21   run_T21.py golden: V-SOL-12 in the golden harness, its golden seeded once (run_T8's golden part runs every V-SOL
#              case, verify_T8 A1)                                                              -> results\T21\golden.json
#   tcbundle   run_T20.ps1 -Stage tcbundle: the ThrustCurve.org snapshot every installer build ships since T18 (MOT-07) and
#              verify_T20 R3 reads (TST-09); kept while its check passes
#   t20        run_T20.ps1 -Stage engine, e2e, report: T20's own measurements on this code      -> results\T20
#   engine     tools\run_T21.py engine (quiet machine first; Z1/D1 compare with the code before T21 in a git worktree)
#                                                                                              -> results\T21\engine.json
#   openmotor  dev-only: openMotor (T8's venv and pinned checkout) on the erosion .ric files, then run_T21.py openmotor
#                                                                                              -> results\T21\openmotor.json
#   e2e        run_T21.py e2edata (synthetic inputs), then tools\t21\e2e_T21.cjs on the installed app over CDP (run_T6 launcher)
#                                                                                              -> results\T21\ui.json, ui\*.png
#   report     metrics with the code hash; results\T21\summary.md
#   verify     verify_T0 ... verify_T20, verify_T21, verify_all; accepts only the known failures in $KnownFailures
#   push       commit results, the grids and the goldens; rebase; push
# -Stage t21 runs env, golden21, tcbundle, engine, openmotor, e2e, report, verify, then push: for a round in which only T21's own files
# changed.
# Logs: results\T21\logs\<stage>.log
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('all', 't21', 'env', 'grids', 'golden', 'golden21', 'tcbundle', 'valdata', 't7', 't8', 't9', 't10', 't3', 't12', 't13', 't14', 't15', 't16', 't17', 't18', 't19', 't20', 'engine', 'openmotor', 'e2e', 'report', 'verify', 'push')]
    [string]$Stage,
    [string]$Venv = 'D:\rocket\venv',
    [int]$Port = 9333,
    [string]$OpenRocketJar = '',
    [string]$Java = '',
    [string]$FreshDir = 'D:\rocket\install\T18-fresh',
    [string]$BuildVenv = 'D:\rocket\venv-t2',
    [string]$VenvOM = 'D:\rocket\venv-om',
    [string]$OpenMotorDir = 'D:\rocket\ref\openMotor'
)
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$out = Join-Path $repo 'results\T21'
$logDir = Join-Path $out 'logs'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$env:PYTHONIOENCODING = 'utf-8'
$env:MPLBACKEND = 'Agg'
$env:ROCKET_PYTHON = Join-Path $Venv 'Scripts\python.exe'
$env:ROCKET_T21_SOURCE = 'laptop'
$env:ROCKET_T20_SOURCE = 'laptop'
$env:ROCKET_T19_SOURCE = 'laptop'
$env:ROCKET_T18_SOURCE = 'laptop'
$env:ROCKET_BUILD_PYTHON = Join-Path $BuildVenv 'Scripts\python.exe'
if ($OpenRocketJar) { $env:ROCKET_OR_JAR = $OpenRocketJar }
if ($Java) { $env:ROCKET_OR_JAVA = $Java }
$py = $env:ROCKET_PYTHON
if (-not $env:PLAYWRIGHT_CORE) {
    # playwright-core for the e2e page runs (the owner keeps it under D:\flex)
    $pwc = @('D:\flex\node_modules\playwright-core', 'D:\flex\playwright-core', 'D:\flex\foilstudio\node_modules\playwright-core') | Where-Object { Test-Path $_ } | Select-Object -First 1
    if ($pwc) { $env:PLAYWRIGHT_CORE = $pwc }
}
$utf8 = New-Object System.Text.UTF8Encoding($false)
$branch = 'task/T21-mc-advanced'

function Fail([string]$msg) { throw "run_T21 ${Stage}: FAIL - $msg" }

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

function Py([string]$s, [string[]]$more = @()) { Run-Logged "t21_$s" $py (@('-u', 'tools\run_T21.py', $s) + $more) }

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
    [IO.File]::WriteAllText((Join-Path $d 'online_data.json'), ('{"enabled": false, "changed_utc": "' + (Get-Date).ToUniversalTime().ToString('s') + 'Z", "by": "run_T21 ' + $why + '"}'), $utf8)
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

function T20-Stage([string]$s) {
    # run_T20's own stage (unchanged script); its branch check applies to -Stage all only
    PS-File "t20_$s" 'tools\run_T20.ps1' @('-Stage', $s, '-Venv', $Venv, '-Port', "$Port", '-FreshDir', $FreshDir, '-BuildVenv', $BuildVenv)
}

function Stage-TcBundle {
    # MOT-07: run_T20's tcbundle stage runs in its own process, so the switch that stops an installer build without the snapshot is set
    # here again: every later stage of this run is a child of this process and inherits it
    T20-Stage 'tcbundle'
    if (Test-Path (Join-Path $repo 'build\thrustcurve_bundle\BUNDLE.json')) {
        $env:ROCKETSTUDIO_TC_BUNDLE = 'required'
        Write-Host 'tcbundle: every installer build of this run ships the ThrustCurve.org snapshot' -ForegroundColor Cyan
    }
}

function Stage-T20Own {
    $bad = @()
    foreach ($s in @('engine', 'e2e', 'report')) { try { T20-Stage $s } catch { Write-Host "$_" -ForegroundColor Red; $bad += $s } }
    if ($bad) { Fail ("t20 stages failed: " + ($bad -join ', ')) }
}

function Stage-OpenMotor {
    # dev-only (PLAN 8.4): T8's openMotor venv and pinned checkout, made by run_T8 -Stage openmotor when missing; openMotor is
    # GPL-3.0 and never bundled. tools\t8\openmotor_run.py (unchanged) runs it on the two erosion motors.
    $pyOM = Join-Path $VenvOM 'Scripts\python.exe'
    if (-not (Test-Path $pyOM) -or -not (Test-Path (Join-Path $OpenMotorDir '.git'))) {
        PS-File 't8_openmotor' 'tools\run_T8.ps1' @('-Stage', 'openmotor', '-Venv', $Venv, '-VenvOM', $VenvOM, '-OpenMotorDir', $OpenMotorDir)
    }
    $files = @('bates_knsb_erosion.ric', 'finocyl_apcp_erosion.ric') | ForEach-Object { Join-Path $repo "engine\tests\data\ric\$_" }
    Run-Logged 'om_run' $pyOM (@('-u', (Join-Path $repo 'tools\t8\openmotor_run.py'), $OpenMotorDir, (Join-Path $logDir 'openmotor_raw.json')) + $files)
    Py 'openmotor'
}

function Stage-E2E {
    # the installed app (built and installed by the t7 and t18 stages from this tree) launched by the T6 launcher, driven over CDP
    Online-Off 'before the T21 page run'
    try { Wait-Quiet 't21 e2e' 300 10 10 } catch { Write-Host "machine state not read: $_" -ForegroundColor Yellow }
    Remove-Item (Join-Path $out 'ui') -Recurse -Force -ErrorAction SilentlyContinue
    Py 'e2edata'                  # the synthetic static fire and throat diameters the page run is given (logs\e2e_inputs.json)
    PS-File 't21e2e' 'tools\run_T6.ps1' @('-Stage', 'e2e', '-Venv', $Venv, '-Port', "$Port", '-E2EScript', 'tools\t21\e2e_T21.cjs', '-E2EOutDir', 'results\T21')
}

# Known failures: exactly what run_T20.ps1 accepts on T20's latest commit (T21 prompt; ADR-021 decision 12; FR-T17-01 added with the
# rebase of 2026-12-23). FR-T15-01: T15 merged to main with verify_T15 B1 FAILING as written (owner's instruction, 2026-11-18; STATUS "T15 merged to
# main with one known failure"). T21 adds none: any other failing verify_T20 check, or any failing verify_T21 check, is reported. The checks are not changed or skipped: verify_T15 and verify_all still run in full and still
# print FAIL. This stage accepts exactly that failure and nothing else: verify_T15 must fail on B1 alone, and verify_all must
# fail on verify_T15 alone. Any other failing check, or a B1 that starts to pass, is reported (a passing B1 means the known
# failure is cleared: the entry and this list must be updated). Written to logs\known_failures.json.
# FR-T19-02 (ADR-019; decision A 2026-11-27, owner delegated): verify_T19 fails on B1 (tank pressure vs Zilliac and Karabeyoglu test 1)
# and A1 (V-HYB-05 kept out of the golden harness while FR-T19-02 is open) alone; any other verify_T19 failure is reported.
# FR-T20-01 (ADR-020; decision C 2026-12-04, owner delegated): verify_T20 fails on R1 alone (no same-firing static-fire source),
# as run_T20.ps1 accepts it since T20 session 1b.
# FR-T17-01: verify_T17 S2 (the owner's timed Simple-mode test, CERT-07) not recorded, accepted by the owner (2026-11-27); S2 still fails
# until a time is recorded with tools\owner\timed_test_T17.ps1, and then this entry is removed.
$KnownFailures = @{ 'verify_T15' = @('B1'); 'verify_T17' = @('S2'); 'verify_T19' = @('A1', 'B1'); 'verify_T20' = @('R1') }
$KnownIds = @{ 'verify_T15' = 'FR-T15-01'; 'verify_T17' = 'FR-T17-01'; 'verify_T19' = 'FR-T19-02'; 'verify_T20' = 'FR-T20-01' }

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
    # every earlier verify first, verify_T19, verify_T20, then verify_all
    foreach ($v in @('verify_T0', 'verify_T1', 'verify_T2', 'verify_T3', 'verify_T5', 'verify_T6', 'verify_T7', 'verify_T8', 'verify_T9', 'verify_T10', 'verify_T11',
                     'verify_T12', 'verify_T13', 'verify_T14', 'verify_T15', 'verify_T16', 'verify_T17', 'verify_T18', 'verify_T19', 'verify_T20', 'verify_T21', 'verify_all')) {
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
            Write-Host "  $v`: PASS: the known failure $($KnownIds[$v]) no longer fails. Update STATUS and the known-failure list in run_T21.ps1" -ForegroundColor Yellow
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
    if (-not $online) { Fail 'push: GitHub not reachable after 5 min (Wi-Fi off?). Results are on disk; turn Wi-Fi on and run: tools\run_T21.ps1 -Stage push' }
    $paths = @('results', 'data/hybrid/grids', 'data/propellants/tables', 'engine/tests/golden', 'examples/goldens', 'docs/adr/ADR-008-chart-library.md', 'docs/offline.md', 'app/src-tauri/Cargo.lock') | Where-Object { Test-Path $_ }
    Say ("push: adding " + ($paths -join ', '))
    git add -- @paths
    if ($LASTEXITCODE -ne 0) { Fail "push: git add failed (exit $LASTEXITCODE)" }
    $staged = @(git diff --cached --name-only)
    Say "push: $($staged.Count) files staged"
    if ($staged.Count -gt 0) {
        git commit -q -m "T21: laptop results (MC-04, MC-06, MC-07, MC-09, SOL-12, TST-08, UX-MC4)"
        if ($LASTEXITCODE -ne 0) { Fail "push: git commit failed (exit $LASTEXITCODE)" }
    }
    $dirty = @(git status --porcelain --untracked-files=no | ForEach-Object { $_.Substring(3).Trim('"') } | Where-Object { $_ })
    $aside = $null
    if ($dirty.Count -gt 0) {
        $aside = Join-Path $env:TEMP ("rs_T21_local_changes_" + (Get-Date -Format 'yyyyMMdd_HHmmss'))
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
        'grids'     = { T20-Stage 'grids' }
        'golden'    = { T20-Stage 'golden' }
        'golden21'  = { Py 'golden' }                    # V-SOL-12's golden seeded before t8's golden part runs every V-SOL case
        'tcbundle'  = { Stage-TcBundle }
        'valdata'   = { T20-Stage 'valdata' }
        't7'        = { T20-Stage 't7' }
        't8'        = { T20-Stage 't8' }
        't9'        = { T20-Stage 't9' }
        't10'       = { T20-Stage 't10' }
        't3'        = { T20-Stage 't3' }
        't12'       = { T20-Stage 't12' }
        't13'       = { T20-Stage 't13' }
        't14'       = { T20-Stage 't14' }
        't15'       = { T20-Stage 't15' }
        't16'       = { T20-Stage 't16' }
        't17'       = { T20-Stage 't17' }
        't18'       = { T20-Stage 't18' }
        't19'       = { T20-Stage 't19' }
        't20'       = { Stage-T20Own }
        'engine'    = { try { Wait-Quiet 't21 engine' 300 10 10 } catch { Write-Host "machine state not read: $_" -ForegroundColor Yellow }; Py 'engine' }
        'openmotor' = { Stage-OpenMotor }
        'e2e'       = { Stage-E2E }
        'report'    = { Py 'report' }
        'verify'    = { Stage-Verify }
    }
    if ($Stage -eq 'push') { Stage-Push }
    elseif ($Stage -notin @('all', 't21')) { & $steps[$Stage] }
    else {
        $sw = [Diagnostics.Stopwatch]::StartNew()
        if (-not (Is-Admin)) {
            Fail ('not elevated. Open PowerShell with "Run as administrator" (Start menu: right-click Windows PowerShell), ' +
                  'then run the same command again. The offline launches, captures, the fresh install and pytest temp folders need it; nothing was changed.')
        }
        $now = (git rev-parse --abbrev-ref HEAD)
        if ($now -ne $branch) { Fail "on branch $now; run: git fetch origin; git checkout $branch; git pull   (nothing was changed)" }
        Restore-Vendor
        try { Online-Off 'start of run_T21' } catch { Write-Host "online switch not reset: $_" -ForegroundColor Yellow }
        try { Machine-State 'start of run_T21' | Out-Null } catch { Write-Host "machine state not read: $_" -ForegroundColor Yellow }
        $br = @(Get-Process -Name 'msedge', 'chrome', 'firefox' -ErrorAction SilentlyContinue | Select-Object -ExpandProperty ProcessName -Unique)
        if ($br) { Write-Host ("NOTE: " + ($br -join ', ') + " running. Close the browsers if you can (the timing checks are sensitive to them); the run goes on.") -ForegroundColor Yellow }
        [IO.File]::AppendAllText((Join-Path $logDir 'machine_state.jsonl'), ([ordered]@{ when = 'browsers at the start of run_T21'; date = (Get-Date -Format s); browsers = @($br) } | ConvertTo-Json -Compress) + "`r`n")
        $failed = @()
        $times = [ordered]@{}
        $earlier = @('grids', 'golden', 'valdata', 't7', 't8', 't9', 't10', 't3', 't12', 't13', 't14', 't15', 't16', 't17', 't18', 't19', 't20')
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
        if ($failed) { Fail ("steps failed: " + ($failed -join ', ') + $(if ($failed -contains 'push') { ' (results are on disk, NOT pushed: run tools\run_T21.ps1 -Stage push)' } else { ' (results so far were pushed)' })) }
    }
    Write-Host "run_T21 ${Stage}: done" -ForegroundColor Green
} finally { Pop-Location }
