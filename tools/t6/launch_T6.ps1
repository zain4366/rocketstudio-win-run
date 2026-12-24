# launch_T6.ps1 - start the installed app with a remote-debugging port, drive it with
# tools\t6\e2e_T6.cjs (Playwright over CDP into the WebView2 window), then kill the shell (the Job
# Object ends the sidecar and its workers). Used by tools\run_T6.ps1 (-Mode bench) and by
# tools\t6\tour_T6.ps1 (-Mode e2e, inside tools\offline_check.ps1's capture).
# Needs: results\T2\logs\installer.json (installed exe), $env:RS_T6_NODE (node.exe),
#        $env:PLAYWRIGHT_CORE (playwright-core folder).
# Usage: powershell -File tools\t6\launch_T6.ps1 -Mode e2e|bench [-PidFile <json>] [-Port 9333] [-ExtraArgs '...'] [-UiDir <dir>]
#        [-Script <e2e .cjs>] [-OutDir <results folder>]   (T7: tools\t7\e2e_T7.cjs -> results\T7)
param(
    [Parameter(Mandatory = $true)][ValidateSet('e2e', 'bench')][string]$Mode,
    [string]$PidFile = '',
    [int]$Port = 9333,
    [string]$ExtraArgs = '',
    [string]$UiDir = '',
    [int]$TimeoutMin = 30,
    [string]$Script = '',
    [string]$OutDir = ''
)
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$out = if ($OutDir) { $OutDir } else { Join-Path $repo 'results\T6' }
$logs = Join-Path $out 'logs'
New-Item -ItemType Directory -Force -Path $logs | Out-Null
$inst = Join-Path $repo 'results\T2\logs\installer.json'
if (-not (Test-Path $inst)) { Write-Host 'launch_T6: FAIL (no installed app: tools\run_T2.ps1 -Stage installer)'; exit 2 }
$exe = (Get-Content $inst -Raw | ConvertFrom-Json).exe
if (-not (Test-Path $exe)) { Write-Host "launch_T6: FAIL ($exe not found)"; exit 2 }
$node = $env:RS_T6_NODE
if (-not $node -or -not (Test-Path $node)) { Write-Host 'launch_T6: FAIL (RS_T6_NODE not set; run through tools\run_T6.ps1)'; exit 2 }

function Get-Tree([int]$root) {
    $all = @(Get-CimInstance Win32_Process -Property ProcessId, ParentProcessId, Name)
    $kids = @{}
    foreach ($p in $all) { $pp = [int]$p.ParentProcessId; if (-not $kids.ContainsKey($pp)) { $kids[$pp] = New-Object System.Collections.ArrayList }; [void]$kids[$pp].Add($p) }
    $res = @{}
    foreach ($p in $all) { if ([int]$p.ProcessId -eq $root) { $res[$root] = $p.Name } }
    $q = New-Object System.Collections.Queue; $q.Enqueue($root)
    while ($q.Count -gt 0) {
        $id = $q.Dequeue()
        if ($kids.ContainsKey($id)) { foreach ($c in $kids[$id]) { $cid = [int]$c.ProcessId; if (-not $res.ContainsKey($cid)) { $res[$cid] = $c.Name; $q.Enqueue($cid) } } }
    }
    return $res
}

# one app at a time: a WebView2 browser process left from an earlier launch shares the app's
# user-data folder, and a new window would join it and ignore the new debugging port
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
Start-Sleep -Seconds 1

$env:ROCKETSTUDIO_EXTRA_BROWSER_ARGS = ("--remote-debugging-port=$Port " + $ExtraArgs).Trim()
if ($UiDir) { $env:ROCKETSTUDIO_UI_DIR = $UiDir } else { Remove-Item Env:ROCKETSTUDIO_UI_DIR -ErrorAction SilentlyContinue }
$app = Start-Process -FilePath $exe -PassThru
Remove-Item Env:ROCKETSTUDIO_EXTRA_BROWSER_ARGS -ErrorAction SilentlyContinue
Remove-Item Env:ROCKETSTUDIO_UI_DIR -ErrorAction SilentlyContinue
Write-Host "launch_T6 ${Mode}: app pid $($app.Id), CDP port $Port"

$stdout = Join-Path $logs "node_$Mode.log"
$stderr = Join-Path $logs "node_${Mode}_err.log"
$e2e = if ($Script) { $Script } else { Join-Path $PSScriptRoot 'e2e_T6.cjs' }
# the installed app on the laptop, or on a GitHub Windows machine under that machine's own label (tools\measured_on.py)
$source = if ($env:GITHUB_ACTIONS -eq 'true') { 'github-windows-webview2' } else { 'webview2' }
$argv = @($e2e, '--cdp', "$Port", '--out', $out, '--source', $source)
if ($Mode -eq 'bench') { $argv += '--bench' }
$n = Start-Process -FilePath $node -ArgumentList $argv -PassThru -NoNewWindow -RedirectStandardOutput $stdout -RedirectStandardError $stderr
$null = $n.Handle      # keeps the process handle so ExitCode is available after exit (PowerShell 5.1)
$pids = @{}
$t0 = Get-Date
$seen = 0
while (-not $n.HasExited) {
    Start-Sleep -Seconds 1
    foreach ($kv in (Get-Tree $app.Id).GetEnumerator()) { $pids[[int]$kv.Key] = $kv.Value }
    if (Test-Path $stdout) {
        $lines = @(Get-Content $stdout -Encoding UTF8 -ErrorAction SilentlyContinue)
        for ($k = $seen; $k -lt $lines.Count; $k++) { Write-Host $lines[$k] }
        $seen = $lines.Count
    }
    if (((Get-Date) - $t0).TotalMinutes -gt $TimeoutMin) { Write-Host "launch_T6: node timed out after $TimeoutMin min" -ForegroundColor Yellow; Stop-Process -Id $n.Id -Force; break }
}
$n.WaitForExit()
$lines = @(Get-Content $stdout -Encoding UTF8 -ErrorAction SilentlyContinue)
for ($k = $seen; $k -lt $lines.Count; $k++) { Write-Host $lines[$k] }
if ((Test-Path $stderr) -and (Get-Item $stderr).Length -gt 0) { Get-Content $stderr -Encoding UTF8 | ForEach-Object { Write-Host $_ -ForegroundColor Yellow } }
$code = $n.ExitCode
foreach ($kv in (Get-Tree $app.Id).GetEnumerator()) { $pids[[int]$kv.Key] = $kv.Value }
Stop-Process -Id $app.Id -Force -ErrorAction SilentlyContinue
Start-Sleep -Seconds 3
Stop-App
if ($PidFile) {
    $pl = [ordered]@{ root_pid = $app.Id; pids = @($pids.Keys | ForEach-Object { [ordered]@{ pid = $_; name = $pids[$_] } }) }
    [IO.File]::WriteAllText($PidFile, ($pl | ConvertTo-Json -Depth 4), (New-Object System.Text.UTF8Encoding($false)))
}
Write-Host "launch_T6 ${Mode}: node exit $code, $($pids.Count) app processes seen"
exit $code
