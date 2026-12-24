# tour_T17.ps1 - the scripted tour tools\offline_check.ps1 runs while capturing in T17 (verify_T17 N2: 0 network packets in
# the page run). Starts the installed app exactly as shipped (no remote-debugging port) with ROCKETSTUDIO_TOUR set and
# ROCKETSTUDIO_TOUR_KIND=t17: the UI builds the starter rocket with the bundled generic motor, flies it, then opens every new
# page (Reports with every report kind built and a PDF exported, the Simple flight wizard, Certification, the Flight Card with its
# PDF, Explorer > Design diff, Help with methods pages, glossary and About) for >= 60 s (app/ui/shell/js/tour.js t17Tour).
# Report: results\T17\logs\offline\tour_report.json
# Usage (called by offline_check.ps1): powershell -File tools\t17\tour_T17.ps1 -PidFile <json>
param([Parameter(Mandatory = $true)][string]$PidFile, [int]$TimeoutSec = 900)
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$inst = Join-Path $repo 'results\T2\logs\installer.json'
if (-not (Test-Path $inst)) { Write-Host 'tour_T17: FAIL (no installed app: tools\run_T2.ps1 -Stage installer)'; exit 2 }
$exe = (Get-Content $inst -Raw | ConvertFrom-Json).exe
$out = Join-Path $repo 'results\T17\logs\offline\tour_report.json'
New-Item -ItemType Directory -Force -Path (Split-Path $out) | Out-Null
if (Test-Path $out) { Remove-Item $out -Force }

function Proc-Type($p) {
    # WebView2 process role from its command line; the browser process has no --type (FR-T6-01).
    if ("$($p.CommandLine)" -match '--type=([\w-]+)') {
        $t = $Matches[1]
        if ("$($p.CommandLine)" -match '--utility-sub-type=([\w.]+)') { $t += ":" + $Matches[1] }
        return $t
    }
    if ($p.Name -eq 'msedgewebview2.exe') { return 'browser' }
    return ''
}
$ptypes = @{}
function Get-Tree([int]$root) {
    $all = @(Get-CimInstance Win32_Process -Property ProcessId, ParentProcessId, Name, CommandLine)
    $kids = @{}
    foreach ($p in $all) { $pp = [int]$p.ParentProcessId; if (-not $kids.ContainsKey($pp)) { $kids[$pp] = New-Object System.Collections.ArrayList }; [void]$kids[$pp].Add($p) }
    $res = @{}
    foreach ($p in $all) { if ([int]$p.ProcessId -eq $root) { $res[$root] = $p.Name } }
    $q = New-Object System.Collections.Queue; $q.Enqueue($root)
    while ($q.Count -gt 0) {
        $id = $q.Dequeue()
        if ($kids.ContainsKey($id)) { foreach ($c in $kids[$id]) { $cid = [int]$c.ProcessId; if (-not $res.ContainsKey($cid)) { $res[$cid] = $c.Name; $q.Enqueue($cid) } } }
    }
    foreach ($p in $all) { if ($res.ContainsKey([int]$p.ProcessId)) { $script:ptypes[[int]$p.ProcessId] = Proc-Type $p } }
    return $res
}
function Stop-App {
    $name = [IO.Path]::GetFileNameWithoutExtension($exe)
    Get-Process $name -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
    for ($k = 0; $k -lt 20; $k++) {
        $wv = @(Get-CimInstance Win32_Process -Filter "Name='msedgewebview2.exe'" -ErrorAction SilentlyContinue | Where-Object { "$($_.CommandLine)" -match 'dev\.rocketstudio\.desktop' })
        if (-not $wv) { break }
        if ($k -ge 5) { $wv | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue } }
        Start-Sleep -Milliseconds 500
    }
}

Stop-App
$tmp = Join-Path $env:TEMP ("rs_tour_{0}.json" -f (Get-Random))
Remove-Item Env:ROCKETSTUDIO_EXTRA_BROWSER_ARGS -ErrorAction SilentlyContinue
Remove-Item Env:ROCKETSTUDIO_UI_DIR -ErrorAction SilentlyContinue
$env:ROCKETSTUDIO_TOUR = $tmp
$env:ROCKETSTUDIO_TOUR_KIND = 't17'
$startMs = [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds()
$app = Start-Process -FilePath $exe -PassThru
Remove-Item Env:ROCKETSTUDIO_TOUR -ErrorAction SilentlyContinue
Remove-Item Env:ROCKETSTUDIO_TOUR_KIND -ErrorAction SilentlyContinue
Write-Host "tour_T17 (t17): app pid $($app.Id)"
$pids = @{}
$t0 = Get-Date
while (-not (Test-Path $tmp) -and ((Get-Date) - $t0).TotalSeconds -lt $TimeoutSec) {
    Start-Sleep -Seconds 1
    foreach ($kv in (Get-Tree $app.Id).GetEnumerator()) { $pids[[int]$kv.Key] = $kv.Value }
}
Start-Sleep -Seconds 2
foreach ($kv in (Get-Tree $app.Id).GetEnumerator()) { $pids[[int]$kv.Key] = $kv.Value }
$ok = Test-Path $tmp
if ($ok) {
    Copy-Item $tmp $out -Force
    Remove-Item $tmp -Force
}
Stop-Process -Id $app.Id -Force -ErrorAction SilentlyContinue
Start-Sleep -Seconds 3
Stop-App
$pl = [ordered]@{ root_pid = $app.Id; start_epoch_ms = $startMs; pids = @($pids.Keys | ForEach-Object { [ordered]@{ pid = $_; name = $pids[$_]; type = "$($ptypes[$_])" } }) }
[IO.File]::WriteAllText($PidFile, ($pl | ConvertTo-Json -Depth 4), (New-Object System.Text.UTF8Encoding($false)))
Write-Host ("tour_T17 (t17): report {0} after {1:N0} s, {2} app processes seen" -f $(if ($ok) { 'yes' } else { 'NO' }), ((Get-Date) - $t0).TotalSeconds, $pids.Count)
if (-not $ok) { exit 1 }
exit 0
