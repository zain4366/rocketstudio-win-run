# run_T18.ps1 - T18 v0.1 hardening (Gate G2) on the laptop: one command that rebuilds and installs the app, re-measures what T18's
# changes made stale (T2, T6, T7 and every later task whose code hash T18's changes touch, T13-T17 page runs and captures included),
# measures everything verify_T18 needs (the five examples against their goldens in the engine and in the installed app; the
# validated flight; the validation page; About with every licence; the first launch after a fresh install; the page run with the
# keyboard-only walkthrough, UX-PF1 on every page and the rendered contrast in all four themes; the full offline capture of a tour of
# every page with an example solved and a PDF exported), verifies T18 and everything before it, and pushes what it measured even if
# a step failed (PLAN 11.0 rule 3).
#
# Run on this branch as rebased onto main after T17's merge (PR #9, 004c73e). From an ELEVATED PowerShell with Wi-Fi ON, on mains
# power, Power mode "Best performance", OpenRocket 24.12 installed (C:\Program Files\OpenRocket; T11 and T12 re-run their dev-only
# references), playwright-core under D:\flex (PLAYWRIGHT_CORE is set from it when not set). Close Edge and Chrome if you can:
#   cd D:\rocket\rocketstudio
#   git fetch origin; git checkout -B task/T18-v01-release origin/task/T18-v01-release   (the branch was force-pushed after the rebase)
#   powershell -ExecutionPolicy Bypass -File tools\run_T18.ps1 -Stage all
#
# What T18 made stale (and why it is measured again here):
#   T2, T5, T6, T7  the sidecar spec (examples, validation results, runtime-import stop, simplekml as source), the probe and the
#                   licence collection (UI, fonts, data, Rust crates), the NSIS warm-up hook, the version (0.1.0), the api (t18
#                   routes, server, warm-up), core-adjacent help modules and the UI (Home, Help, credibility, api.js, main.js,
#                   walkthrough.js, CSS): the app is built again, installed, launched, its e2e runs and offline captures repeated
#   T3, T8-T17      the api and UI are in every later code hash: engine, page runs, captures and reports again
#   T1, T4 are untouched (thermo and CFD files are not changed).
# Order: the stages that write the result files the validation page ships (T5 golden run, T3 measure, T11, T12 engine/compare, T14 and
# T15 engine) run before the build, so the installed app carries the numbers this run verifies (verify_T18 V2).
#
# Stages (-Stage all runs them in this order; every step runs even if an earlier one failed):
#   env        engine\requirements.txt and requirements-test.txt into D:\rocket\venv; the build venv refreshed (run_T2 -Stage venv)
#   valdata    golden run (results\T5\logs\golden_verify.json), run_T3 measure, run_T11 env..report, run_T12 env/reference/engine/
#              compare, run_T14 engine, run_T15 engine
#   t7         every stage of tools\run_T7.ps1 except verify and push (builds the sidecar, the shell and the installer; installs it)
#   t8 t9 t10  their engine/page/report stages (as run_T17)
#   t3         run_T3 offline (quiet machine first)
#   t12        run_T12 e2e, report
#   t13        run_T13 engine, bundle, e2e, report
#   t14 t15    e2e, capture, report
#   t16        run_T16 engine, e2e, capture, report
#   t17        run_T17 engine, fixtures, e2e, capture, report
#   tcbundle   tools\run_T18.py tcbundle: the ThrustCurve.org snapshot (MOT-07; with ThrustCurve.org's written permission, the
#              owner's C:\Users\Public\rocketstudio_T18_owner\thrustcurve_permission.txt) -> build\thrustcurve_bundle, results\T18\tcbundle.json;
#              every later installer build ships it (ROCKETSTUDIO_TC_BUNDLE=required)
#   goldens    tools\run_T18.py goldens: seeds examples\goldens\<id>.json once (never overwrites one)
#   upstream   tools\run_T18.py upstream: FR-T15-01, verify_T15 B1 measured with RocketPy PR #1196 (issue #1186) applied to a
#              temporary copy of the installed RocketPy; measurement only, never gated      -> results\T18\fr_t15_upstream.json
#   engine     tools\run_T18.py engine                                                         -> results\T18\engine.json
#   installer  tools\run_T18.py installer: the built installer's SHA-256, the bundle's file list -> results\T18\installer.json
#   e2e        the installed app over CDP: tools\t18\e2e_T18.cjs (Home, examples from Home vs goldens, validation page, credibility
#              landing, About, tutorials, Settings, keyboard-only walkthrough, every page's switch time, contrast in four themes,
#              the P1 sweep, screenshots)                                                        -> results\T18\ui
#   capture    Online data OFF; tools\offline_check.ps1 -Task T18 with tools\t18\tour_T18.ps1 (every page, an example solved, the
#              walkthrough path, a PDF; the WebView2 runtime version recorded)    -> results\T18\logs\offline\offline_check_app.json
#   firstrun   app data moved aside, the built installer into a fresh folder (its post-install warm-up runs), one self-test
#              launch (first after install), the fresh copy uninstalled, app data put back       -> results\T18\firstrun.json
#   report     metrics with the code hash; results\T18\summary.md (with the owner's steps); docs\offline.md's release check
#   verify     verify_T0 ... verify_T17, verify_T18, verify_all; accepts only the known failures FR-T15-01 (verify_T15 fails on
#              B1 alone) and FR-T17-01 (verify_T17 fails on S2 alone), verify_all on those two scripts alone
#                                                                                                -> results\T18\logs\known_failures.json
#   push       commit results, examples\goldens and the lock file; rebase; push
# -Stage t18 runs env, goldens, engine, installer, e2e, capture, firstrun, report, verify, then push: for a round in which only T18's own
# files changed. The owner's clean-account install and keyboard walkthrough (verify_T18 C1, I3, W1) are not part of this run: after it,
# follow results\T18\summary.md (tools\t18\owner_clean_install.ps1), then tools\run_T18.ps1 -Stage verify and -Stage push.
# Timed stages wait for a quiet CPU first and log the machine state in results\T18\logs\machine_state.jsonl.
# Logs: results\T18\logs\<stage>.log
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('all', 't18', 'env', 'tcbundle', 'valdata', 't7', 't8', 't9', 't10', 't3', 't12', 't13', 't14', 't15', 't16', 't17', 'goldens', 'engine', 'upstream', 'installer', 'firstrun', 'e2e', 'capture', 'report', 'verify', 'push')]
    [string]$Stage,
    [string]$Venv = 'D:\rocket\venv',
    [int]$Port = 9333,
    [string]$OpenRocketJar = '',
    [string]$Java = '',
    [string]$FreshDir = 'D:\rocket\install\T18-fresh'
)
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$out = Join-Path $repo 'results\T18'
$logDir = Join-Path $out 'logs'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$env:PYTHONIOENCODING = 'utf-8'
$env:MPLBACKEND = 'Agg'
$env:ROCKET_PYTHON = Join-Path $Venv 'Scripts\python.exe'
$env:ROCKET_T18_SOURCE = if ($env:GITHUB_ACTIONS -eq 'true') { 'github-windows' } else { 'laptop' }      # tools\measured_on.py
if ($OpenRocketJar) { $env:ROCKET_OR_JAR = $OpenRocketJar }
if ($Java) { $env:ROCKET_OR_JAVA = $Java }
$py = $env:ROCKET_PYTHON
if (-not $env:PLAYWRIGHT_CORE) {
    # playwright-core for the e2e page runs (the owner keeps it under D:\flex)
    $pwc = @('D:\flex\node_modules\playwright-core', 'D:\flex\playwright-core') | Where-Object { Test-Path $_ } | Select-Object -First 1
    if ($pwc) { $env:PLAYWRIGHT_CORE = $pwc }
}
$utf8 = New-Object System.Text.UTF8Encoding($false)
$branch = 'task/T18-v01-release'

function Fail([string]$msg) { throw "run_T18 ${Stage}: FAIL - $msg" }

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

function Py([string]$s, [string[]]$more = @()) { Run-Logged $s $py (@('-u', 'tools\run_T18.py', $s) + $more) }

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
    [IO.File]::WriteAllText((Join-Path $d 'online_data.json'), ('{"enabled": false, "changed_utc": "' + (Get-Date).ToUniversalTime().ToString('s') + 'Z", "by": "run_T18 ' + $why + '"}'), $utf8)
    Write-Host "Online data OFF ($why)"
}


function Stage-Env {
    Run-Logged 'pip_engine' $py @('-m', 'pip', 'install', '--disable-pip-version-check', '--require-virtualenv', '--only-binary=:all:',
        '-r', 'engine\requirements.txt')
    Run-Logged 'pip_test' $py @('-m', 'pip', 'install', '--disable-pip-version-check', '--require-virtualenv', '--only-binary=:all:',
        '-r', 'engine\requirements-test.txt')
    & $py -m pip freeze --all | Set-Content -Path (Join-Path $logDir 'pip_freeze_engine.txt') -Encoding UTF8
    # the build venv the sidecar is frozen from follows the requirements too (T17 laptop run 1: the shipped sidecar had no reportlab)
    PS-File 't2_venv' 'tools\run_T2.ps1' @('-Stage', 'venv')
    Py 'env'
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

function Stage-TcBundle {
    # MOT-07 (ADR-010 amendment 2): the ThrustCurve.org snapshot every later installer build ships (build\thrustcurve_bundle).
    # Before the earlier tasks' chains, because T7's build stage makes the first installer of the run.
    Py 'tcbundle'
    if (Test-Path (Join-Path $repo 'build\thrustcurve_bundle\BUNDLE.json')) {
        $env:ROCKETSTUDIO_TC_BUNDLE = 'required'      # the spec now stops if the snapshot goes missing or fails its check
        Write-Host 'tcbundle: every installer build of this run ships the ThrustCurve.org snapshot' -ForegroundColor Cyan
    }
}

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

function Installed-Exe([string]$dir) {
    Get-ChildItem $dir -Filter '*.exe' -ErrorAction SilentlyContinue | Where-Object { $_.Name -notmatch 'uninstall' } | Select-Object -First 1 -ExpandProperty FullName
}

function Resolve-Installer([string]$rel) {
    # results\T18\installer.json writes the product name as <APP_NAME> (verify_T0 C4); the name comes from shared\constants.json
    $name = (Get-Content (Join-Path $repo 'shared\constants.json') -Raw | ConvertFrom-Json).APP_NAME
    return (Join-Path $repo ($rel.Replace('<APP_NAME>', $name).Replace('/', '\')))
}

function Stage-FirstRun {
    # verify_T18 I1, I3: the first launch after a fresh install into a fresh folder, with the app's data folders absent before the
    # install (moved aside and put back afterwards), the installer's post-install warm-up included. Measured like T2's launches.
    $inst = Get-Content (Join-Path $out 'installer.json') -Raw | ConvertFrom-Json
    $setup = if ($inst.installer) { Resolve-Installer $inst.installer } else { $null }
    if (-not $setup -or -not (Test-Path $setup)) { Fail 'no built installer recorded (run the t7 and installer stages first)' }
    $raw = Join-Path $logDir 'firstrun'
    if (Test-Path $raw) { Remove-Item $raw -Recurse -Force }
    New-Item -ItemType Directory -Force -Path $raw | Out-Null
    $shellData = Join-Path $env:LOCALAPPDATA 'dev.rocketstudio.desktop'
    $userData = Join-Path $env:LOCALAPPDATA 'rocketstudio'
    $stamp = Get-Date -Format 'yyyyMMdd_HHmmss'
    $aside = @{}
    $old = Join-Path $FreshDir 'uninstall.exe'
    if (Test-Path $old) { Start-Process -FilePath $old -ArgumentList '/S' -Wait; Start-Sleep -Seconds 2 }
    if (Test-Path $FreshDir) { Remove-Item $FreshDir -Recurse -Force -ErrorAction SilentlyContinue }
    try {
        foreach ($d in @($shellData, $userData)) { if (Test-Path $d) { $a = "$d.T18aside_$stamp"; Move-Item $d $a; $aside[$d] = $a } }
        $absent = -not (Test-Path $shellData) -and -not (Test-Path $userData)
        $fresh = -not (Test-Path $FreshDir)
        Online-Off 'firstrun (fresh user data)'
        Remove-Item (Join-Path $userData 'online_data.json') -ErrorAction SilentlyContinue
        $t = [Diagnostics.Stopwatch]::StartNew()
        $p = Start-Process -FilePath $setup -ArgumentList @('/S', "/D=$FreshDir") -Wait -PassThru
        $installS = $t.Elapsed.TotalSeconds
        if ($p.ExitCode -ne 0) { Fail "installer exited with $($p.ExitCode)" }
        $exe = Installed-Exe $FreshDir
        if (-not $exe) { Fail "no app exe in $FreshDir" }
        Copy-Item (Join-Path $shellData 'logs\warmup.json') (Join-Path $raw 'warmup.json') -ErrorAction SilentlyContinue
        [IO.File]::WriteAllText((Join-Path $raw 'firstrun_meta.json'), ([ordered]@{ install_dir = $FreshDir; fresh_folder = $fresh; app_data_absent_before_install = $absent
            install_seconds = $installS; installer_sha256 = $inst.sha256; exe = $exe; date = (Get-Date -Format s) } | ConvertTo-Json), $utf8)
        try { Wait-Quiet 'firstrun launch' 300 10 10 } catch { Write-Host "machine state not read: $_" -ForegroundColor Yellow }
        PS-File 'firstrun_launch' 'tools\packaging\launch_T2.ps1' @('-Exe', $exe, '-Out', (Join-Path $raw 'launch.json'), '-AppLogDir', (Join-Path $shellData 'logs'), '-Run', '1', '-FirstAfterInstall')
    } finally {
        $exeF = Installed-Exe $FreshDir
        if ($exeF) { Get-Process -Name ([IO.Path]::GetFileNameWithoutExtension($exeF)) -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue }
        Start-Sleep -Seconds 2
        # the fresh copy goes again (the page runs use the t7 stage's install, which stays on disk)
        $un = Join-Path $FreshDir 'uninstall.exe'
        if (Test-Path $un) { Start-Process -FilePath $un -ArgumentList '/S' -Wait -ErrorAction SilentlyContinue }
        foreach ($d in $aside.Keys) {
            if (Test-Path $d) { Remove-Item $d -Recurse -Force -ErrorAction SilentlyContinue }
            Move-Item $aside[$d] $d
            Write-Host "app data put back: $d"
        }
    }
    Py 'firstrun' @($raw)
}

function Stage-E2E {
    # the installed app (built by the t7 stage) launched by the T6 launcher, driven over CDP; no network needed
    Online-Off 'before the page run'
    try { Wait-Quiet 't18 e2e' 300 10 10 } catch { Write-Host "machine state not read: $_" -ForegroundColor Yellow }
    Remove-Item (Join-Path $out 'ui') -Recurse -Force -ErrorAction SilentlyContinue
    PS-File 't18e2e' 'tools\run_T6.ps1' @('-Stage', 'e2e', '-Venv', $Venv, '-Port', "$Port", '-E2EScript', 'tools\t18\e2e_T18.cjs', '-E2EOutDir', 'results\T18')
}

function Default-Routes { @(Get-NetRoute -DestinationPrefix '0.0.0.0/0' -ErrorAction SilentlyContinue).Count }

function Stage-Capture {
    # verify_T18 N1: 0 network packets outside EX-01/EX-02 in a tour of every page (the shipped app, no remote-debugging port), Wi-Fi on
    if (-not (Is-Admin)) { Fail 'needs an elevated PowerShell (ETW capture)' }
    if ((Default-Routes) -eq 0) { Fail 'no default route: turn Wi-Fi on (the capture must see a working network)' }
    Online-Off 'before the capture'
    Remove-Item (Join-Path $logDir 'offline\offline_check_app.json') -Force -ErrorAction SilentlyContinue
    Remove-Item (Join-Path $logDir 'offline\tour_report.json') -Force -ErrorAction SilentlyContinue
    PS-File 'capture' 'tools\offline_check.ps1' @('-Task', 'T18', '-Tour', 'tools\t18\tour_T18.ps1')
}

# FR-T15-01: T15 merged to main with verify_T15 B1 FAILING as written (owner's instruction, 2026-11-18; STATUS "T15 merged to
# main with one known failure"). The checks are not changed or skipped: verify_T15 and verify_all still run in full and still
# print FAIL. This stage accepts exactly that failure and nothing else: verify_T15 must fail on B1 alone, and verify_all must
# fail on verify_T15 alone. Any other failing check, or a B1 that starts to pass, is reported (a passing B1 means the known
# failure is cleared: the entry and this list must be updated). Written to logs\known_failures.json.
# FR-T17-01: verify_T17 S2 (the owner's timed Simple-mode test, CERT-07) not recorded: the owner chose to accept it as a known
# failure (owner's decision, 2026-11-27; STATUS "T17: S2 accepted as a known failure"). S2 is not changed or skipped: it still
# fails until the owner records a time with tools\owner\timed_test_T17.ps1, and then this entry is removed.
$KnownFailures = @{ 'verify_T15' = @('B1'); 'verify_T17' = @('S2') }
$KnownIds = @{ 'verify_T15' = 'FR-T15-01'; 'verify_T17' = 'FR-T17-01' }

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

function Import-Owner {
    # the owner's clean-account files, when that account could not write to the repository (tools\t18\owner_clean_install.ps1)
    $pub = 'C:\Users\Public\rocketstudio_T18_owner'
    if (Test-Path (Join-Path $pub 'clean_install.json')) {
        $dst = Join-Path $out 'owner'
        New-Item -ItemType Directory -Force -Path $dst | Out-Null
        foreach ($f in @('clean_install.json', 'keyboard_walkthrough.json', 'keyboard_walkthrough.pdf')) {
            $src = Join-Path $pub $f
            if ((Test-Path $src) -and (-not (Test-Path (Join-Path $dst $f)) -or (Get-Item $src).LastWriteTime -gt (Get-Item (Join-Path $dst $f)).LastWriteTime)) {
                Copy-Item $src (Join-Path $dst $f) -Force; Write-Host "owner file imported: $f"
            }
        }
    }
    # the code hash, when the clean account could not run the engine venv's Python (the files keep everything else as written)
    foreach ($f in @('clean_install.json', 'keyboard_walkthrough.json')) {
        $p = Join-Path $out "owner\$f"
        if (Test-Path $p) {
            $j = Get-Content $p -Raw | ConvertFrom-Json
            if (-not $j.code_hash) { Write-Host "NOTE: $f has no code hash (the clean account could not compute it); verify_T18 C1 will say so" -ForegroundColor Yellow }
        }
    }
}

function Stage-Verify {
    Import-Owner
    $bad = @()
    $known = @()
    $keep = Join-Path $logDir 'pytest_by_verify'
    New-Item -ItemType Directory -Force -Path $keep | Out-Null
    # every earlier verify first (verify_T18 C1 reads their logs from this stage), verify_T18 last, then verify_all
    foreach ($v in @('verify_T0', 'verify_T1', 'verify_T2', 'verify_T3', 'verify_T5', 'verify_T6', 'verify_T7', 'verify_T8', 'verify_T9', 'verify_T10', 'verify_T11',
                     'verify_T12', 'verify_T13', 'verify_T14', 'verify_T15', 'verify_T16', 'verify_T17', 'verify_T18', 'verify_all')) {
        $t0 = Get-Date
        $failed = $false
        try { PS-File $v "tools\$v.ps1" @() } catch { $failed = $true; $err = "$_" }
        if ($failed) {
            if ($KnownFailures.ContainsKey($v)) {
                $got = Failed-Checks $v
                $want = @($KnownFailures[$v])
                if ($got -and (@(Compare-Object $got $want).Count -eq 0)) {
                    Write-Host "  $v`: FAIL on $($want -join ', ') alone: the known failure $($KnownIds[$v]) (accepted; every other check PASS)" -ForegroundColor Yellow
                    $known += [ordered]@{ script = $v; failed_checks = $got; accepted_as = $KnownIds[$v] }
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
            Write-Host "  $v`: PASS: the known failure $($KnownIds[$v]) no longer fails. Update STATUS and the known-failure list in run_T18.ps1" -ForegroundColor Yellow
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
    if (-not $online) { Fail 'push: GitHub not reachable after 5 min (Wi-Fi off?). Results are on disk; turn Wi-Fi on and run: tools\run_T18.ps1 -Stage push' }
    $paths = @('results', 'data/propellants/tables', 'engine/tests/golden', 'examples/goldens', 'docs/adr/ADR-008-chart-library.md', 'docs/offline.md', 'app/src-tauri/Cargo.lock') | Where-Object { Test-Path $_ }
    Say ("push: adding " + ($paths -join ', '))
    git add -- @paths
    if ($LASTEXITCODE -ne 0) { Fail "push: git add failed (exit $LASTEXITCODE)" }
    $staged = @(git diff --cached --name-only)
    Say "push: $($staged.Count) files staged"
    if ($staged.Count -gt 0) {
        git commit -q -m "T18: laptop results"
        if ($LASTEXITCODE -ne 0) { Fail "push: git commit failed (exit $LASTEXITCODE)" }
    }
    $dirty = @(git status --porcelain --untracked-files=no | ForEach-Object { $_.Substring(3).Trim('"') } | Where-Object { $_ })
    $aside = $null
    if ($dirty.Count -gt 0) {
        $aside = Join-Path $env:TEMP ("rs_T18_local_changes_" + (Get-Date -Format 'yyyyMMdd_HHmmss'))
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
        'goldens'   = { Py 'goldens' }
        'engine'    = { try { Wait-Quiet 't18 engine' 300 10 10 } catch { Write-Host "machine state not read: $_" -ForegroundColor Yellow }; Py 'engine' }
        'upstream'  = { Py 'upstream' }
        'installer' = { Py 'installer' }
        'e2e'       = { Stage-E2E }
        'capture'   = { Stage-Capture }
        'firstrun'  = { Stage-FirstRun }
        'report'    = { Py 'report' }
        'verify'    = { Stage-Verify }
    }
    if ($Stage -eq 'push') { Stage-Push }
    elseif ($Stage -notin @('all', 't18')) { & $steps[$Stage] }
    else {
        $sw = [Diagnostics.Stopwatch]::StartNew()
        if (-not (Is-Admin)) {
            Fail ('not elevated. Open PowerShell with "Run as administrator" (Start menu: right-click Windows PowerShell), ' +
                  'then run the same command again. The offline launches, captures, the fresh install and pytest temp folders need it; nothing was changed.')
        }
        $now = (git rev-parse --abbrev-ref HEAD)
        if ($now -ne $branch) { Fail "on branch $now; run: git fetch origin; git checkout $branch; git pull   (nothing was changed)" }
        Restore-Vendor
        try { Online-Off 'start of run_T18' } catch { Write-Host "online switch not reset: $_" -ForegroundColor Yellow }
        try { Machine-State 'start of run_T18' | Out-Null } catch { Write-Host "machine state not read: $_" -ForegroundColor Yellow }
        $br = @(Get-Process -Name 'msedge', 'chrome', 'firefox' -ErrorAction SilentlyContinue | Select-Object -ExpandProperty ProcessName -Unique)
        if ($br) { Write-Host ("NOTE: " + ($br -join ', ') + " running. Close the browsers if you can (the timing checks are sensitive to them); the run goes on.") -ForegroundColor Yellow }
        [IO.File]::AppendAllText((Join-Path $logDir 'machine_state.jsonl'), ([ordered]@{ when = 'browsers at the start of run_T18'; date = (Get-Date -Format s); browsers = @($br) } | ConvertTo-Json -Compress) + "`r`n")
        $failed = @()
        $times = [ordered]@{}
        $earlier = @('valdata', 't7', 't8', 't9', 't10', 't3', 't12', 't13', 't14', 't15', 't16', 't17')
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
        if ($failed) { Fail ("steps failed: " + ($failed -join ', ') + $(if ($failed -contains 'push') { ' (results are on disk, NOT pushed: run tools\run_T18.ps1 -Stage push)' } else { ' (results so far were pushed)' })) }
    }
    Write-Host "run_T18 ${Stage}: done" -ForegroundColor Green
} finally { Pop-Location }
