# run_T10.ps1 - T10 Motor Library and ThrustCurve download on the laptop: one command that re-measures what
# T10's code changes made stale, measures everything verify_T10 needs (engine numbers, the real download
# from the Download button with Online data ON for that stage only, the page in the installed app over
# CDP, two network captures), verifies T10 and everything before it, and pushes what it measured even if
# a step failed (PLAN 11.0 rule 3).
#
# Run from an ELEVATED PowerShell with Wi-Fi ON, on mains power, Power mode "Best performance":
#   cd D:\rocket\rocketstudio
#   git fetch origin; git checkout task/T10-motor-library; git pull
#   powershell -ExecutionPolicy Bypass -File tools\run_T10.ps1 -Stage all
#
# What T10 made stale (and why it is measured again here):
#   T2, T6  the UI (Motor Library page, Settings > Online data, tour), the sidecar (t10 routes, spec with
#           data/motors) and tools\offline_check.ps1 (-Tag) changed: the app is built again, launched,
#           its e2e runs and the offline captures are repeated (t7 stage, as in run_T9)
#   T5, T7  core (module registry: motor_library solver and dependency), api and io changed
#   T8      io (lenient RASP reading, .rse reader) and solid (class letter from rocketstudio.units) changed
#   T9      the UI and engine code its hash covers changed: engine, page run and report again
#   T1, T3, T4 are untouched (thermo, flight, requirements.txt and the T4 files are not changed).
#
# -Stage t10 runs the same chain from 'engine' on (no env, t7, t8, t9), then push: for a round in which only
# files of T10's own code hash changed (round 5: tools\run_T10.py only), so T1 to T9 stay current; verify
# still runs every verify script and fails on any stale result.
# Stages (-Stage all runs them in this order; every step runs even if an earlier one failed):
#   env        engine\requirements.txt into D:\rocket\venv (no new pins in T10: urllib is the standard library)
#   t7         every stage of tools\run_T7.ps1 except verify and push (builds and installs the app)
#   t8         tools\run_T8.ps1 -Stage engine, openmotor, report
#   t9         tools\run_T9.ps1 -Stage engine, e2e, report
#   engine     tools\run_T10.py engine: fuzz, network refusals, API use (fixture), generic motors, solved
#              motor, configurations, classes, cancel of the three job kinds   -> results\T10\engine.json
#   installer  tools\run_T10.py installer: the installed app holds no ThrustCurve file  -> installer.json
#   capture    Online data OFF; offline_check -Task T10 with tools\t10\tour_T10.ps1 (every page; the
#              Download route must answer ONLINE_OFF)   -> logs\offline\offline_check_app.json, tour_report.json
#   download   Wi-Fi on; offline_check -Task T10 -Tag download with tools\t10\tour_T10_download.ps1: the app
#              turns Online data ON with its switch, presses Download ThrustCurve database, waits, turns
#              it OFF (the capture records what was sent)   -> offline_check_download.json, download_report.json
#   library    tools\run_T10.py library: 50 downloaded files parsed and compared, licence per file -> library.json
#   e2e        the installed app over CDP: tools\t10\e2e_T10.cjs (Online data stays OFF)  -> results\T10\ui
#   report     metrics with the code hash; results\T10\summary.md
#   verify     verify_T10, verify_T9, verify_T8, verify_T7, verify_T6, verify_T5, verify_T3, verify_T2, verify_T1, verify_all
#   push       commit results and golden files, rebase on the remote branch (no autostash), push
# Timed stages wait for a quiet CPU first and log the machine state in results\T10\logs\machine_state.jsonl.
# Online data is switched OFF (online_data.json in the app's data folder) before every capture and after
# the download stage, whatever the tour did.
# Logs: results\T10\logs\<stage>.log
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('all', 't10', 'env', 't7', 't8', 't9', 'engine', 'installer', 'capture', 'download', 'library', 'e2e', 'report', 'verify', 'push')]
    [string]$Stage,
    [string]$Venv = 'D:\rocket\venv',
    [int]$Port = 9333
)
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$out = Join-Path $repo 'results\T10'
$logDir = Join-Path $out 'logs'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$env:PYTHONIOENCODING = 'utf-8'
$env:ROCKET_PYTHON = Join-Path $Venv 'Scripts\python.exe'
$env:ROCKET_T10_SOURCE = 'laptop'
$env:ROCKET_T9_SOURCE = 'laptop'
$env:ROCKET_REQUIRE_SKFMM = '1'
$py = $env:ROCKET_PYTHON
$utf8 = New-Object System.Text.UTF8Encoding($false)
$branch = 'task/T10-motor-library'

function Fail([string]$msg) { throw "run_T10 ${Stage}: FAIL - $msg" }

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

function Base-Python {
    # the Python the engine venv was made from (pyvenv.cfg "home"), so venv-om uses the same one
    $cfg = Join-Path $Venv 'pyvenv.cfg'
    if (-not (Test-Path $cfg)) { Fail "$cfg not found (engine venv; tools\setup_env.ps1)" }
    $home_ = ((Get-Content $cfg | Where-Object { $_ -match '^\s*home\s*=' }) -replace '^\s*home\s*=\s*', '').Trim()
    $exe = Join-Path $home_ 'python.exe'
    if (-not (Test-Path $exe)) { Fail "base Python $exe not found" }
    return $exe
}

function Restore-Vendor {
    $v = Join-Path $repo 'app\ui\shell\vendor'
    Get-ChildItem $v -Recurse -File | Where-Object { $_.Name -ne 'manifest.json' } | Remove-Item -Force
    git checkout -- app/ui/shell/vendor
    if ($LASTEXITCODE -ne 0) { Fail 'git checkout of app/ui/shell/vendor failed' }
}

function Machine-State([string]$when) {
    # Power source, power plan and CPU load next to the T2 launch timings (verify_T2 K1). Round 2:
    # every part of the launch (sidecar, WebView2 window, page parse) was 1.5-2x slower than in the
    # T6 round on unchanged shell code, which points at the machine rather than the app.
    $bat = @(Get-CimInstance Win32_Battery -ErrorAction SilentlyContinue)
    $ac = if ($bat.Count -eq 0) { 'no battery' } elseif ($bat[0].BatteryStatus -eq 2) { 'AC' } else { "battery (status $($bat[0].BatteryStatus), $($bat[0].EstimatedChargeRemaining) %)" }
    $plan = ((powercfg /getactivescheme) 2>$null | Out-String).Trim()
    $cpu = @(Get-CimInstance Win32_Processor -ErrorAction SilentlyContinue)
    $load = ($cpu | Measure-Object -Property LoadPercentage -Average).Average
    $mhz = ($cpu | Select-Object -First 1).CurrentClockSpeed
    $max = ($cpu | Select-Object -First 1).MaxClockSpeed
    # Round 3: 23-29 % CPU load never settled in 120 s. Name the processes using it (CPU seconds
    # over 5 s, all cores; 100 % of one core = 5 s), so the log says what was running.
    $a = @{}; Get-Process -ErrorAction SilentlyContinue | ForEach-Object { try { $a[$_.Id] = $_.TotalProcessorTime.TotalSeconds } catch {} }
    Start-Sleep -Seconds 5
    $top = @(Get-Process -ErrorAction SilentlyContinue | ForEach-Object {
        try { if ($a.ContainsKey($_.Id)) { [pscustomobject]@{ name = $_.ProcessName; pid = $_.Id; cpu_s = [math]::Round($_.TotalProcessorTime.TotalSeconds - $a[$_.Id], 2) } } } catch {}
    } | Where-Object { $_.name -ne 'Idle' -and $_.cpu_s -gt 0.05 } | Sort-Object cpu_s -Descending | Select-Object -First 8)
    # Windows 10/11 power mode slider (an overlay on the Balanced plan): registry, AC value
    $ov = (Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Control\Power\User\PowerSchemes' -ErrorAction SilentlyContinue).ActiveOverlayAcPowerScheme
    $modes = @{ 'ded574b5-45a0-4f42-8737-46345c09c238' = 'best performance'; '961cc777-2547-4f9d-8174-7d86181b8a7a' = 'best power efficiency'; '00000000-0000-0000-0000-000000000000' = 'balanced' }
    $mode = if ($ov -and $modes.ContainsKey("$ov")) { $modes["$ov"] } elseif ($ov) { "overlay $ov" } else { 'balanced (no overlay set)' }
    $topText = ($top | ForEach-Object { "$($_.name) $($_.cpu_s) s" }) -join ', '
    $row = [ordered]@{ when = $when; date = (Get-Date -Format s); power = $ac; plan = $plan; power_mode = $mode; cpu_load_pct = $load; clock_MHz = $mhz; max_clock_MHz = $max;
                       top_cpu_5s = $top; logical_cpus = [Environment]::ProcessorCount }
    $line = ($row | ConvertTo-Json -Compress)
    [IO.File]::AppendAllText((Join-Path $logDir 'machine_state.jsonl'), $line + "`r`n")
    Write-Host "machine: $when, power $ac, mode $mode, CPU $load % at $mhz/$max MHz; busiest over 5 s: $topText" -ForegroundColor Cyan
    if ($row.power_mode -ne 'best performance') { Write-Host "NOTE: power mode is $($row.power_mode). The timing checks (verify_T2 K1/K2, verify_T3 F8, cancel times) were met on this laptop before; set Settings > System > Power > Power mode: Best performance." -ForegroundColor Yellow }
    if ($ac -like 'battery*') { Write-Host 'NOTE: on battery. The T2 launch timings (verify_T2 K1) are measured on mains power; plug the charger in.' -ForegroundColor Yellow }
    return $row
}

function Cpu-Load {
    # Total CPU % from the performance counter (PDH); WMI only as a fallback: polling WMI every
    # second keeps WmiPrvSE busy (round 4 listed it among the busiest processes).
    try { return [math]::Round((Get-Counter '\Processor(_Total)\% Processor Time' -SampleInterval 1 -MaxSamples 1 -ErrorAction Stop).CounterSamples[0].CookedValue, 1) }
    catch { Start-Sleep -Seconds 1; return (Get-CimInstance Win32_Processor -ErrorAction SilentlyContinue | Measure-Object -Property LoadPercentage -Average).Average }
}

function Wait-Quiet([string]$before, [int]$maxS = 120, [double]$below = 15, [int]$needS = 5) {
    # Timed measurements (T2 launches, T3 3-DOF and RocketPy timings) should not share the CPU
    # with background work: wait until the load stays below $below % for $needS s, at most
    # $maxS s. The wait and the load are logged in machine_state.jsonl; nothing is skipped.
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

function Py([string]$s) { Run-Logged $s $py @('-u', 'tools\run_T10.py', $s) }

function Stage-Env {
    Run-Logged 'pip_engine' $py @('-m', 'pip', 'install', '--disable-pip-version-check', '--require-virtualenv', '--only-binary=:all:',
        '-r', 'engine\requirements.txt')
    & $py -m pip freeze --all | Set-Content -Path (Join-Path $logDir 'pip_freeze_engine.txt') -Encoding UTF8
    Py 'env'
}

function Stage-T7 {
    $bad = @()
    foreach ($s in @('env', 'tables', 'engine', 't5', 'build', 't2measure', 't2offline', 'bench', 'e2e', 't7e2e', 'capture',
                     't2report', 't6report', 'report')) {
        # Round 1: two of five T2 launches were slow (shell visible 2.19 s and 1.55 s; T9 round: 1.04-1.18 s)
        # right after the build and install, with unchanged first-paint code (cloud A/B: same paint time).
        # The launches now wait longer for a quieter machine (as the e2e does): below 10 % for 10 s.
        if ($s -eq 't2measure') { try { Wait-Quiet "t7 $s" 300 10 10 } catch { Write-Host "machine state not read: $_" -ForegroundColor Yellow } }
        elseif ($s -in @('bench', 'e2e')) { try { Wait-Quiet "t7 $s" } catch { Write-Host "machine state not read: $_" -ForegroundColor Yellow } }
        try { PS-File "t7_$s" 'tools\run_T7.ps1' @('-Stage', $s, '-Venv', $Venv, '-Port', "$Port") }
        catch { Write-Host "$_" -ForegroundColor Red; $bad += $s }
    }
    if ($bad) { Fail ("T7 stages failed: " + ($bad -join ', ')) }
}

function Stage-T8 {
    $bad = @()
    foreach ($s in @('engine', 'openmotor', 'report')) {
        if ($s -eq 'engine') { try { Wait-Quiet 't8 engine' } catch { Write-Host "machine state not read: $_" -ForegroundColor Yellow } }
        try { PS-File "t8_$s" 'tools\run_T8.ps1' @('-Stage', $s, '-Venv', $Venv, '-Port', "$Port") }
        catch { Write-Host "$_" -ForegroundColor Red; $bad += $s }
    }
    if ($bad) { Fail ("T8 stages failed: " + ($bad -join ', ')) }
}

function Stage-T9 {
    $bad = @()
    foreach ($s in @('engine', 'e2e', 'report')) {
        if ($s -in @('engine', 'e2e')) { try { Wait-Quiet "t9 $s" } catch { Write-Host "machine state not read: $_" -ForegroundColor Yellow } }
        try { PS-File "t9_$s" 'tools\run_T9.ps1' @('-Stage', $s, '-Venv', $Venv, '-Port', "$Port") }
        catch { Write-Host "$_" -ForegroundColor Red; $bad += $s }
    }
    if ($bad) { Fail ("T9 stages failed: " + ($bad -join ', ')) }
}

function Stage-Engine {
    try { Wait-Quiet 't10 engine' } catch { Write-Host "machine state not read: $_" -ForegroundColor Yellow }
    Py 'engine'
}

function App-Data { Join-Path $env:LOCALAPPDATA 'rocketstudio' }

function Online-Off([string]$why) {
    # SET-06 master switch OFF in the installed app's data folder (core.appinfo.user_data_dir): the file
    # the app reads; anything but "enabled": true is OFF
    $d = App-Data
    New-Item -ItemType Directory -Force -Path $d | Out-Null
    [IO.File]::WriteAllText((Join-Path $d 'online_data.json'), ('{"enabled": false, "changed_utc": "' + (Get-Date).ToUniversalTime().ToString('s') + 'Z", "by": "run_T10 ' + $why + '"}'), $utf8)
    Write-Host "Online data OFF ($why)"
}

function Default-Routes { @(Get-NetRoute -DestinationPrefix '0.0.0.0/0' -ErrorAction SilentlyContinue).Count }

function Stage-Capture {
    if (-not (Is-Admin)) { Fail 'needs an elevated PowerShell (ETW capture)' }
    if ((Default-Routes) -eq 0) { Fail 'no default route: turn Wi-Fi on (the capture must see a working network)' }
    Online-Off 'before the capture'
    Remove-Item (Join-Path $logDir 'offline\offline_check_app.json') -Force -ErrorAction SilentlyContinue
    Remove-Item (Join-Path $logDir 'offline\tour_report.json') -Force -ErrorAction SilentlyContinue
    PS-File 'capture' 'tools\offline_check.ps1' @('-Task', 'T10', '-Tour', 'tools\t10\tour_T10.ps1')
}

function Stage-Download {
    if (-not (Is-Admin)) { Fail 'needs an elevated PowerShell (ETW capture)' }
    if ((Default-Routes) -eq 0) { Fail 'no default route: the download needs Wi-Fi on' }
    Online-Off 'before the download stage (the tour turns it on with its switch)'
    Remove-Item (Join-Path $logDir 'offline\offline_check_download.json') -Force -ErrorAction SilentlyContinue
    Remove-Item (Join-Path $logDir 'offline\download_report.json') -Force -ErrorAction SilentlyContinue
    try {
        # this capture is a record of what a download sends, not the offline proof: its exit code is not the result
        try { PS-File 'download' 'tools\offline_check.ps1' @('-Task', 'T10', '-Tag', 'download', '-Tour', 'tools\t10\tour_T10_download.ps1') }
        catch { Write-Host "download capture: $_ (expected: the app sent traffic; verify_T10 O2 judges the record)" -ForegroundColor Yellow }
    } finally { Online-Off 'after the download stage' }
    $rep = Join-Path $logDir 'offline\download_report.json'
    if (-not (Test-Path $rep)) { Fail 'no download report (results\T10\logs\offline\download_report.json)' }
    $d = (Get-Content $rep -Raw | ConvertFrom-Json).download
    if (-not $d -or $d.state -ne 'done') { Fail "the download ended $(if ($d) { $d.state } else { 'without a job' })" }
    # Round 1 ended "done" with 0 files (the API ignored our search); the job now fails then, and so does this stage
    if (-not ($d.files -gt 0)) { Fail "the download stored $($d.files) files" }
    Write-Host ("download: {0} files from {1} requests" -f $d.files, $d.requests)
}

function Stage-E2E {
    # the installed app (built by the t7 stage) launched by the T6 launcher, driven over CDP
    Online-Off 'before the page run'
    try { Wait-Quiet 't10 e2e' 300 10 10 } catch { Write-Host "machine state not read: $_" -ForegroundColor Yellow }
    PS-File 't10e2e' 'tools\run_T6.ps1' @('-Stage', 'e2e', '-Venv', $Venv, '-Port', "$Port", '-E2EScript', 'tools\t10\e2e_T10.cjs', '-E2EOutDir', 'results\T10')
}

function Stage-Verify {
    $bad = @()
    # Round 1: a unit test failed once in verify_T8 and once more in verify_T5, then passed in
    # verify_all, which overwrote the logs. Every pytest log a verify script writes is now kept per run.
    $keep = Join-Path $logDir 'pytest_by_verify'
    New-Item -ItemType Directory -Force -Path $keep | Out-Null
    foreach ($v in @('verify_T10', 'verify_T9', 'verify_T8', 'verify_T7', 'verify_T6', 'verify_T5', 'verify_T3', 'verify_T2', 'verify_T1', 'verify_all')) {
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
    # Each step says what went wrong; -Stage push can be run on its own after a measurement run.
    # git writes progress ("To https://github.com/...") to stderr. In Windows PowerShell 5.1 that
    # stderr, redirected under ErrorActionPreference 'Stop', became a terminating error after the
    # push had already landed (T6 round 2). Exit codes and the ls-remote comparison decide success.
    # T9 carry-over (c): the rebase's automatic stash could not be re-applied on every T9 laptop run
    # (local edits to log files that a later stage rewrote). Now: every result folder is committed;
    # any other tracked file with local changes is listed, copied aside, restored from HEAD for the
    # rebase, and its local content put back afterwards (it stays a local change, never stashed).
    $ErrorActionPreference = 'Continue'
    $log = Join-Path $logDir 'push.log'
    function Say([string]$m) { Write-Host $m; [IO.File]::AppendAllText($log, $m + "`r`n") }
    [IO.File]::WriteAllText($log, '')
    $now = (git rev-parse --abbrev-ref HEAD)
    if ($now -ne $branch) { Fail "push: on branch $now, not $branch" }
    # the T7/T2 offline stages turn the network adapters off; make sure they are back on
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
    if (-not $online) { Fail 'push: GitHub not reachable after 5 min (Wi-Fi off?). Results are on disk; turn Wi-Fi on and run: tools\run_T10.ps1 -Stage push' }
    $paths = @('results', 'data/propellants/tables', 'engine/tests/golden', 'docs/adr/ADR-008-chart-library.md', 'app/src-tauri/Cargo.lock') | Where-Object { Test-Path $_ }
    Say ("push: adding " + ($paths -join ', '))
    git add -- @paths
    if ($LASTEXITCODE -ne 0) { Fail "push: git add failed (exit $LASTEXITCODE)" }
    $staged = @(git diff --cached --name-only)
    Say "push: $($staged.Count) files staged"
    if ($staged.Count -gt 0) {
        git commit -q -m "T10: laptop results"
        if ($LASTEXITCODE -ne 0) { Fail "push: git commit failed (exit $LASTEXITCODE)" }
    }
    # tracked files still changed locally (not results): keep them aside, never in a stash
    $dirty = @(git status --porcelain --untracked-files=no | ForEach-Object { $_.Substring(3).Trim('"') } | Where-Object { $_ })
    $aside = $null
    if ($dirty.Count -gt 0) {
        $aside = Join-Path $env:TEMP ("rs_T10_local_changes_" + (Get-Date -Format 'yyyyMMdd_HHmmss'))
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
        't7'        = { Stage-T7 }
        't8'        = { Stage-T8 }
        't9'        = { Stage-T9 }
        'engine'    = { Stage-Engine }
        'installer' = { Py 'installer' }
        'capture'   = { Stage-Capture }
        'download'  = { Stage-Download }
        'library'   = { Py 'library' }
        'e2e'       = { Stage-E2E }
        'report'    = { Py 'report' }
        'verify'    = { Stage-Verify }
    }
    if ($Stage -eq 'push') { Stage-Push }
    elseif ($Stage -notin @('all', 't10')) { & $steps[$Stage] }
    else {
        $sw = [Diagnostics.Stopwatch]::StartNew()
        if (-not (Is-Admin)) {
            Fail ('not elevated. Open PowerShell with "Run as administrator" (Start menu: right-click Windows PowerShell), ' +
                  'then run the same command again. The T7/T2 offline launches and captures need it; nothing was changed.')
        }
        $now = (git rev-parse --abbrev-ref HEAD)
        if ($now -ne $branch) { Fail "on branch $now; run: git fetch origin; git checkout $branch; git pull   (nothing was changed)" }
        Restore-Vendor
        try { Online-Off 'start of run_T10' } catch { Write-Host "online switch not reset: $_" -ForegroundColor Yellow }
        try { Machine-State 'start of run_T10' | Out-Null } catch { Write-Host "machine state not read: $_" -ForegroundColor Yellow }
        $failed = @()
        $times = [ordered]@{}
        $chain = @($steps.Keys | Where-Object { $Stage -eq 'all' -or $_ -notin @('env', 't7', 't8', 't9') })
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
        if ($failed) { Fail ("steps failed: " + ($failed -join ', ') + $(if ($failed -contains 'push') { ' (results are on disk, NOT pushed: run tools\run_T10.ps1 -Stage push)' } else { ' (results so far were pushed)' })) }
    }
    Write-Host "run_T10 ${Stage}: done" -ForegroundColor Green
} finally { Pop-Location }
