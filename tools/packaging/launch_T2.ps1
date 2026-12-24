# launch_T2.ps1 - one measured launch of the installed app in self-test mode (T2, ADR-007).
# Starts the exe with ROCKETSTUDIO_SELFTEST set (the UI then presses both buttons by itself and
# the sidecar writes a report), waits for the report, records the process tree and its memory,
# kills the shell the hard way (TerminateProcess) and checks 3 s later that no sidecar or engine
# worker is left (Job Object proof, verify_T2 K7).
# Writes <Out> (launch JSON) plus <Out stem>_report.json, _shell_timing.json and _logs\ beside it.
# Usage: powershell -ExecutionPolicy Bypass -File tools\packaging\launch_T2.ps1 -Exe <installed exe> -Out <json> -AppLogDir <dir> [-Run n] [-FirstAfterInstall] [-PidLog <json>] [-TrackPids]
param(
    [Parameter(Mandatory = $true)][string]$Exe,
    [Parameter(Mandatory = $true)][string]$Out,
    [Parameter(Mandatory = $true)][string]$AppLogDir,
    [int]$Run = 1,
    [switch]$FirstAfterInstall,
    [int]$TimeoutSec = 180,
    [string]$PidLog = '',
    [switch]$TrackPids
)
$ErrorActionPreference = 'Stop'
$outDir = Split-Path -Parent $Out
$stem = [IO.Path]::GetFileNameWithoutExtension($Out)
New-Item -ItemType Directory -Force -Path $outDir | Out-Null

function Now-Ms { [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds() }

function Proc-Type($p) {
    # WebView2 process role from its command line (--type=renderer, gpu-process, utility ...);
    # the browser process has no --type. Used to attribute capture events (FR-T6-01).
    if ("$($p.CommandLine)" -match '--type=([\w-]+)') {
        $t = $Matches[1]
        if ("$($p.CommandLine)" -match '--utility-sub-type=([\w.]+)') { $t += ":" + $Matches[1] }
        return $t
    }
    if ($p.Name -eq 'msedgewebview2.exe') { return 'browser' }
    return ''
}

function Get-Tree([int]$root) {
    # Every process whose parent chain reaches $root (WebView2 processes included).
    $all = @(Get-CimInstance Win32_Process -Property ProcessId, ParentProcessId, Name, WorkingSetSize, PrivatePageCount, CommandLine)
    $kids = @{}
    foreach ($p in $all) {
        $pp = [int]$p.ParentProcessId
        if (-not $kids.ContainsKey($pp)) { $kids[$pp] = New-Object System.Collections.ArrayList }
        [void]$kids[$pp].Add($p)
    }
    $byId = @{}
    foreach ($p in $all) { $byId[[int]$p.ProcessId] = $p }
    $result = New-Object System.Collections.ArrayList
    $queue = New-Object System.Collections.Queue
    if ($byId.ContainsKey($root)) { [void]$result.Add($byId[$root]) }
    $queue.Enqueue($root)
    $seen = @{ $root = $true }
    while ($queue.Count -gt 0) {
        $id = $queue.Dequeue()
        if ($kids.ContainsKey($id)) {
            foreach ($c in $kids[$id]) {
                $cid = [int]$c.ProcessId
                if (-not $seen.ContainsKey($cid)) { $seen[$cid] = $true; [void]$result.Add($c); $queue.Enqueue($cid) }
            }
        }
    }
    return , $result
}

# Fresh app logs for this launch
if (Test-Path $AppLogDir) { Get-ChildItem $AppLogDir -File -ErrorAction SilentlyContinue | Remove-Item -Force -ErrorAction SilentlyContinue }

# Default routes on connected interfaces only: Windows keeps listing a disconnected adapter's
# default route (T2 session 2: Wi-Fi 'Disconnected' but its 0.0.0.0/0 route still present).
$routesListed = @(Get-NetRoute -DestinationPrefix '0.0.0.0/0', '::/0' -ErrorAction SilentlyContinue).Count
$routes = @(Get-NetRoute -DestinationPrefix '0.0.0.0/0', '::/0' -PolicyStore ActiveStore -ErrorAction SilentlyContinue | Where-Object { (Get-NetIPInterface -InterfaceIndex $_.ifIndex -AddressFamily $_.AddressFamily -ErrorAction SilentlyContinue).ConnectionState -eq 'Connected' }).Count
$report = Join-Path $env:TEMP ("rs_selftest_{0}_{1}.json" -f $Run, (Get-Random))
if (Test-Path $report) { Remove-Item $report -Force }
$env:ROCKETSTUDIO_SELFTEST = $report
$t0 = Now-Ms
$proc = Start-Process -FilePath $Exe -PassThru
Remove-Item Env:ROCKETSTUDIO_SELFTEST
$rootPid = $proc.Id

$pids = @{ $rootPid = (Split-Path -Leaf $Exe) }
$ptypes = @{}
$lastTrack = 0
$timedOut = $false
while (-not (Test-Path $report)) {
    if (((Now-Ms) - $t0) -gt ($TimeoutSec * 1000)) { $timedOut = $true; break }
    if ($proc.HasExited) { break }
    if ($TrackPids -and (((Now-Ms) - $lastTrack) -gt 1000)) {
        foreach ($p in (Get-Tree $rootPid)) { $pids[[int]$p.ProcessId] = $p.Name; $ptypes[[int]$p.ProcessId] = Proc-Type $p }
        $lastTrack = Now-Ms
    }
    Start-Sleep -Milliseconds 100
}
$tReport = Now-Ms

# Memory after both runs, process tree
$tree = Get-Tree $rootPid
foreach ($p in $tree) { $pids[[int]$p.ProcessId] = $p.Name; $ptypes[[int]$p.ProcessId] = Proc-Type $p }
$appWs = 0; $totWs = 0; $appPriv = 0; $totPriv = 0
$treeOut = @()
foreach ($p in $tree) {
    $ws = [double]$p.WorkingSetSize; $pv = [double]$p.PrivatePageCount
    $totWs += $ws; $totPriv += $pv
    if ($p.Name -ne 'msedgewebview2.exe') { $appWs += $ws; $appPriv += $pv }
    $treeOut += [ordered]@{ pid = [int]$p.ProcessId; parent = [int]$p.ParentProcessId; name = $p.Name; working_set_bytes = $ws; private_bytes = $pv }
}

# Sidecar and worker PIDs from the report (they must all die with the shell)
$sidecarPids = @($tree | Where-Object { $_.Name -eq 'rocketstudio-sidecar.exe' } | ForEach-Object { [int]$_.ProcessId })
$webviewPids = @($tree | Where-Object { $_.Name -eq 'msedgewebview2.exe' } | ForEach-Object { [int]$_.ProcessId })

# Kill the shell like a crash would (TerminateProcess), then wait 3 s
$tKill = Now-Ms
Stop-Process -Id $rootPid -Force -ErrorAction SilentlyContinue
Start-Sleep -Seconds 3
$left = @(Get-CimInstance Win32_Process -Filter "Name='rocketstudio-sidecar.exe'" | ForEach-Object { [int]$_.ProcessId })
$orphans = $left    # every sidecar or engine worker process still alive
$webLeft = 0
if ($webviewPids.Count -gt 0) { $webLeft = @(Get-Process -Id $webviewPids -ErrorAction SilentlyContinue).Count }
# Clean up anything left, so the next launch starts clean (the count above is what is reported)
foreach ($o in $orphans) { Stop-Process -Id $o -Force -ErrorAction SilentlyContinue }

$copied = $null
if (Test-Path $report) {
    $copied = "${stem}_report.json"
    Copy-Item $report (Join-Path $outDir $copied) -Force
    Remove-Item $report -Force -ErrorAction SilentlyContinue
}
$shellTiming = $null
$st = Join-Path $AppLogDir 'shell_timing.json'
if (Test-Path $st) { $shellTiming = Get-Content $st -Raw | ConvertFrom-Json }
$logCopy = Join-Path $outDir "${stem}_logs"
New-Item -ItemType Directory -Force -Path $logCopy | Out-Null
Get-ChildItem $AppLogDir -File -ErrorAction SilentlyContinue | Copy-Item -Destination $logCopy -Force

$result = [ordered]@{
    run = $Run; first_after_install = [bool]$FirstAfterInstall; exe = $Exe
    launch_epoch_ms = $t0; report_epoch_ms = $tReport; kill_epoch_ms = $tKill
    timed_out = $timedOut; shell_exited_early = [bool]($proc.HasExited -and -not $copied)
    network = [ordered]@{ default_routes = $routes; default_routes_listed = $routesListed }
    report_file = $copied; shell_timing = $shellTiming
    ram = [ordered]@{ app_working_set_bytes = $appWs; total_working_set_bytes = $totWs; app_private_bytes = $appPriv; total_private_bytes = $totPriv; processes = $tree.Count }
    tree = $treeOut
    sidecar_pids = $sidecarPids
    orphans_after_kill = $orphans.Count; orphan_pids = @($orphans); orphan_names = @($orphans | ForEach-Object { 'rocketstudio-sidecar.exe' })
    webview_left = $webLeft
}
$json = $result | ConvertTo-Json -Depth 6
[IO.File]::WriteAllText($Out, $json, (New-Object System.Text.UTF8Encoding($false)))
if ($PidLog) {
    $pl = [ordered]@{ root_pid = $rootPid; pids = @($pids.Keys | ForEach-Object { [ordered]@{ pid = $_; name = $pids[$_]; type = "$($ptypes[$_])" } }); start_epoch_ms = $t0; end_epoch_ms = $tKill }
    [IO.File]::WriteAllText($PidLog, ($pl | ConvertTo-Json -Depth 4), (New-Object System.Text.UTF8Encoding($false)))
}
Write-Host ("run {0}: report {1}, default routes {2}, {3} processes, orphans after kill {4}" -f $Run, $(if ($copied) { 'yes' } else { 'NO' }), $routes, $tree.Count, $orphans.Count)
if (-not $copied) { exit 1 }
exit 0
