# run_T13.ps1 - T13 Rocket Designer on the laptop: one command that rebuilds and installs the app, re-measures what
# T13's code changes made stale, measures everything verify_T13 needs (engine, built bundle, the Designer page in the
# installed app), verifies T13 and everything before it, and pushes what it measured even if a step failed
# (PLAN 11.0 rule 3).
#
# Run from an ELEVATED PowerShell with Wi-Fi ON, on mains power, Power mode "Best performance", OpenRocket 24.12
# installed (C:\Program Files\OpenRocket; T11 and T12 re-run their dev-only references):
#   cd D:\rocket\rocketstudio
#   git fetch origin; git checkout task/T13-designer-ui; git pull
#   powershell -ExecutionPolicy Bypass -File tools\run_T13.ps1 -Stage all
#
# What T13 made stale (and why it is measured again here):
#   T2, T5, T6, T7  core (module registry, PROVIDERS), api (session undo, routes), cli, the sidecar spec (data/parts,
#                   materials.json) and the UI (Designer, wizard, nav, main): the app is built again, installed,
#                   launched, its e2e runs and the offline captures are repeated (t7 stage: every stage of run_T7
#                   except verify and push; it runs run_T5's golden, cli and report too)
#   T8, T9, T10     the api and UI in their code hashes: engine, page runs and reports again
#   T11             rocketstudio.design changed (inputs, edit, scene, live, mounts, module): run_T11 again
#   T12             design and aero (geometry._chords vectorised, bit-identical; module provider): run_T12's stages
#   T3              its code hash covers rocketstudio.aero and rocketstudio.design (the set's pitch term, T12), so the
#                   T13 changes there make results\T3 stale; verify_T12 G1 reads T3's set: run_T3 measure, offline
#                   (round 1 missed this: verify_T3 F11 and verify_T12 G1 failed on the stale T3 results)
#   T1, T4 are untouched (thermo and CFD files are not changed).
#
# Stages (-Stage all runs them in this order; every step runs even if an earlier one failed):
#   env        engine\requirements.txt into D:\rocket\venv (no new pins in T13); versions  -> results\T13\env.json
#   t7         every stage of tools\run_T7.ps1 except verify and push (builds and installs the app)
#   t8         tools\run_T8.ps1 -Stage engine, report
#   t9         tools\run_T9.ps1 -Stage engine, e2e, report
#   t10        tools\run_T10.ps1 -Stage engine, installer, capture, e2e, report
#   t3         tools\run_T3.ps1 -Stage measure, offline (the 10-rocket set with the pitch term; quiet machine first)
#   t11        tools\run_T11.ps1 -Stage env, reference, engine, compare, report
#   t12        tools\run_T12.ps1 -Stage env, reference, engine, compare, e2e, report
#   engine     tools\run_T13.py engine: live numbers vs the engine, quick mode, scene to scale, edits, undo files,
#              carry-overs (providers, pipeline, CLI, routes, mounts, .ork motors)    -> results\T13\engine.json
#   bundle     the built sidecar holds the parts snapshot, its licence and materials.json -> results\T13\bundle.json
#   e2e        the installed app over CDP: tools\t13\e2e_T13.cjs (QA-04, fps, undo, keyboard, screenshots)
#                                                                                     -> results\T13\ui
#   report     metrics with the code hash; results\T13\summary.md
#   verify     verify_T13, verify_T12 ... verify_T1, verify_all
#   push       commit results (and docs/adr/ADR-008-chart-library.md, which run_T6's report rewrites), rebase, push
# -Stage t13 runs env, engine, bundle, e2e, report, verify, then push: for a round in which only T13's own files
# changed (the earlier tasks current); verify still runs every verify script and fails on any stale result.
# Timed stages wait for a quiet CPU first and log the machine state in results\T13\logs\machine_state.jsonl.
# Logs: results\T13\logs\<stage>.log
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('all', 't13', 'env', 't7', 't8', 't9', 't10', 't3', 't11', 't12', 'engine', 'bundle', 'e2e', 'report', 'verify', 'push')]
    [string]$Stage,
    [string]$Venv = 'D:\rocket\venv',
    [int]$Port = 9333,
    [string]$OpenRocketJar = '',
    [string]$Java = ''
)
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$out = Join-Path $repo 'results\T13'
$logDir = Join-Path $out 'logs'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$env:PYTHONIOENCODING = 'utf-8'
$env:MPLBACKEND = 'Agg'
$env:ROCKET_PYTHON = Join-Path $Venv 'Scripts\python.exe'
$env:ROCKET_T13_SOURCE = 'laptop'
if ($OpenRocketJar) { $env:ROCKET_OR_JAR = $OpenRocketJar }
if ($Java) { $env:ROCKET_OR_JAVA = $Java }
$py = $env:ROCKET_PYTHON
$utf8 = New-Object System.Text.UTF8Encoding($false)
$branch = 'task/T13-designer-ui'

function Fail([string]$msg) { throw "run_T13 ${Stage}: FAIL - $msg" }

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

function Py([string]$s, [string[]]$more = @()) { Run-Logged $s $py (@('-u', 'tools\run_T13.py', $s) + $more) }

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
    [IO.File]::WriteAllText((Join-Path $d 'online_data.json'), ('{"enabled": false, "changed_utc": "' + (Get-Date).ToUniversalTime().ToString('s') + 'Z", "by": "run_T13 ' + $why + '"}'), $utf8)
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

function Stage-E2E {
    # the installed app (built by the t7 stage) launched by the T6 launcher, driven over CDP; no network needed
    Online-Off 'before the page run'
    try { Wait-Quiet 't13 e2e' 300 10 10 } catch { Write-Host "machine state not read: $_" -ForegroundColor Yellow }
    PS-File 't13e2e' 'tools\run_T6.ps1' @('-Stage', 'e2e', '-Venv', $Venv, '-Port', "$Port", '-E2EScript', 'tools\t13\e2e_T13.cjs', '-E2EOutDir', 'results\T13')
}

function Stage-Verify {
    $bad = @()
    $keep = Join-Path $logDir 'pytest_by_verify'
    New-Item -ItemType Directory -Force -Path $keep | Out-Null
    foreach ($v in @('verify_T13', 'verify_T12', 'verify_T11', 'verify_T10', 'verify_T9', 'verify_T8', 'verify_T7', 'verify_T6', 'verify_T5',
                     'verify_T3', 'verify_T2', 'verify_T1', 'verify_all')) {
        $t0 = Get-Date
        try { PS-File $v "tools\$v.ps1" @() } catch { Write-Host "$_" -ForegroundColor Red; $bad += $v }
        Copy-Item (Join-Path $logDir "$v.log") (Join-Path $logDir "$v.txt") -Force -ErrorAction SilentlyContinue
        foreach ($f in @(Get-ChildItem (Join-Path $repo 'results') -Recurse -File -Filter 'pytest*.txt' -ErrorAction SilentlyContinue |
                         Where-Object { $_.LastWriteTime -ge $t0 -and $_.FullName -notlike "$keep*" })) {
            $name = ($f.FullName.Substring($repo.Length + 1) -replace '^results\\', '' -replace '\\logs\\', '_' -replace '\\', '_')
            Copy-Item $f.FullName (Join-Path $keep "${v}__$name") -Force
            $tail = (Get-Content $f.FullName -Tail 1)
            if ($tail -match 'failed|error') { Write-Host "  $v`: $name ends '$tail' (kept as logs\pytest_by_verify\${v}__$name)" -ForegroundColor Yellow }
        }
    }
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
    if (-not $online) { Fail 'push: GitHub not reachable after 5 min (Wi-Fi off?). Results are on disk; turn Wi-Fi on and run: tools\run_T13.ps1 -Stage push' }
    $paths = @('results', 'data/propellants/tables', 'engine/tests/golden', 'docs/adr/ADR-008-chart-library.md', 'app/src-tauri/Cargo.lock') | Where-Object { Test-Path $_ }
    Say ("push: adding " + ($paths -join ', '))
    git add -- @paths
    if ($LASTEXITCODE -ne 0) { Fail "push: git add failed (exit $LASTEXITCODE)" }
    $staged = @(git diff --cached --name-only)
    Say "push: $($staged.Count) files staged"
    if ($staged.Count -gt 0) {
        git commit -q -m "T13: laptop results"
        if ($LASTEXITCODE -ne 0) { Fail "push: git commit failed (exit $LASTEXITCODE)" }
    }
    $dirty = @(git status --porcelain --untracked-files=no | ForEach-Object { $_.Substring(3).Trim('"') } | Where-Object { $_ })
    $aside = $null
    if ($dirty.Count -gt 0) {
        $aside = Join-Path $env:TEMP ("rs_T13_local_changes_" + (Get-Date -Format 'yyyyMMdd_HHmmss'))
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
        'env'    = { Stage-Env }
        't7'     = { Stage-T7 }
        't8'     = { Stage-T8 }
        't9'     = { Stage-T9 }
        't10'    = { Stage-T10 }
        't3'     = { Stage-T3 }
        't11'    = { Stage-T11 }
        't12'    = { Stage-T12 }
        'engine' = { try { Wait-Quiet 't13 engine' } catch { Write-Host "machine state not read: $_" -ForegroundColor Yellow }; Py 'engine' }
        'bundle' = { Py 'bundle' }
        'e2e'    = { Stage-E2E }
        'report' = { Py 'report' }
        'verify' = { Stage-Verify }
    }
    if ($Stage -eq 'push') { Stage-Push }
    elseif ($Stage -notin @('all', 't13')) { & $steps[$Stage] }
    else {
        $sw = [Diagnostics.Stopwatch]::StartNew()
        if (-not (Is-Admin)) {
            Fail ('not elevated. Open PowerShell with "Run as administrator" (Start menu: right-click Windows PowerShell), ' +
                  'then run the same command again. The T7/T2 offline launches, captures and pytest temp folders need it; nothing was changed.')
        }
        $now = (git rev-parse --abbrev-ref HEAD)
        if ($now -ne $branch) { Fail "on branch $now; run: git fetch origin; git checkout $branch; git pull   (nothing was changed)" }
        Restore-Vendor
        try { Online-Off 'start of run_T13' } catch { Write-Host "online switch not reset: $_" -ForegroundColor Yellow }
        try { Machine-State 'start of run_T13' | Out-Null } catch { Write-Host "machine state not read: $_" -ForegroundColor Yellow }
        # browsers compete with the app's WebView2 for the start-up timing (verify_T2 K1: round 1 measured 2.25 s with
        # Edge and Chrome busy, 1.08 s in the T12 run without them); a note, not a stop
        $br = @(Get-Process -Name 'msedge', 'chrome', 'firefox' -ErrorAction SilentlyContinue | Select-Object -ExpandProperty ProcessName -Unique)
        if ($br) { Write-Host ("NOTE: " + ($br -join ', ') + " running. Close the browsers if you can (the timing checks, verify_T2 K1 above all, are sensitive to them); the run goes on.") -ForegroundColor Yellow }
        $failed = @()
        $times = [ordered]@{}
        $chain = @($steps.Keys | Where-Object { $Stage -eq 'all' -or $_ -notin @('t7', 't8', 't9', 't10', 't3', 't11', 't12') })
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
        if ($failed) { Fail ("steps failed: " + ($failed -join ', ') + $(if ($failed -contains 'push') { ' (results are on disk, NOT pushed: run tools\run_T13.ps1 -Stage push)' } else { ' (results so far were pushed)' })) }
    }
    Write-Host "run_T13 ${Stage}: done" -ForegroundColor Green
} finally { Pop-Location }
