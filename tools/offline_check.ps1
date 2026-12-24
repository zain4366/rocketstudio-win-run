# offline_check.ps1 - prove the app sends nothing off this machine (ADR-003, PLAN 4.3). Completed in T2.
#
# Two captures run while a scripted tour uses the app:
#   1. pktmon (whole machine): every packet; Windows and other software are online too, so this
#      count is context, not the check.
#   2. ETW (Microsoft-Windows-Kernel-Network, -Kernel-Process, -DNS-Client): every TCP/UDP event
#      and DNS query with the process that made it, plus every process start with its parent.
# The app's processes = the tour's root PID (the shell), every process ETW saw it start, directly
# or indirectly (sidecar, engine workers, WebView2), and every PID the tour saw in its tree.
# A process number that Windows gives to another program after the app's process ended is no longer the app's (T20): only when the
# capture saw that process end, the new one has another image name and its parent is not an app process. In doubt it stays the app's.
# PASS = 0 app network events with a non-loopback address, 0 app DNS queries for non-local names
# (named platform exceptions in shared/offline_exceptions.json aside, reported separately; ADR-003
# amendment 1), and the positive control: the capture did see the app's own loopback traffic (UI <-> sidecar),
# so a zero cannot come from a capture that saw nothing.
#
# Requires an elevated PowerShell (pktmon and ETW sessions need admin) and, for a meaningful
# result, a working internet connection (Wi-Fi on).
# Usage: powershell -ExecutionPolicy Bypass -File tools\offline_check.ps1 -Task T2 -Tour tools\packaging\tour_T2.ps1
#        powershell -ExecutionPolicy Bypass -File tools\offline_check.ps1 -Task T2 -Seconds 60 -Baseline
# The tour script is called with -PidFile <json> and must write {root_pid, pids: [{pid, name, type}],
# start_epoch_ms}; type is the WebView2 role (browser = no --type), needed for an exception to apply.
param(
    [string]$Task = 'T0',
    [int]$Seconds = 60,
    [string]$Tour = '',
    [switch]$Baseline,
    # T10: a name for a capture that is a record rather than the offline proof (the download stage with
    # Online data ON writes offline_check_download.json); the pass rule is unchanged
    [string]$Tag = ''
)
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$outDir = Join-Path $repo "results\$Task\logs\offline"
New-Item -ItemType Directory -Force -Path $outDir | Out-Null
$tag = if ($Baseline) { 'baseline' } elseif ($Tag) { $Tag } else { 'app' }
$etl = Join-Path $outDir "capture_$tag.etl"
$txt = Join-Path $outDir "capture_$tag.txt"
$etw = Join-Path $outDir "etw_$tag.etl"
$pidFile = Join-Path $outDir "tour_pids.json"
$json = Join-Path $outDir "offline_check_$tag.json"
$session = 'rs_offline_check'

$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) { Write-Host 'offline_check: FAIL (run from an elevated PowerShell; pktmon and ETW need admin)'; exit 1 }
if (-not $Baseline -and -not $Tour) { Write-Host 'offline_check: FAIL (-Tour <script> is required unless -Baseline)'; exit 1 }

$routes = @(Get-NetRoute -DestinationPrefix '0.0.0.0/0', '::/0' -PolicyStore ActiveStore -ErrorAction SilentlyContinue | Where-Object { (Get-NetIPInterface -InterfaceIndex $_.ifIndex -AddressFamily $_.AddressFamily -ErrorAction SilentlyContinue).ConnectionState -eq 'Connected' }).Count
if ($routes -eq 0) { Write-Host 'offline_check: WARNING no default route: turn Wi-Fi on, or the check proves little' -ForegroundColor Yellow }
foreach ($f in @($etl, $txt, $etw, $pidFile)) { if (Test-Path $f) { Remove-Item $f -Force } }

# --- start captures ----------------------------------------------------------------------------
# Up to 3 tries: a session left by an earlier capture can take a moment to go (T18 run 2: T14's capture failed to start
# once); each try stops it, removes its output file and logs logman's own message. All 3 failing still fails the check.
$etwOk = $false
$etwErr = @()
for ($try = 1; $try -le 3 -and -not $etwOk; $try++) {
    & logman stop $session -ets 2>$null | Out-Null
    if ($try -gt 1) { Start-Sleep -Seconds 3 }
    if (Test-Path $etw) { Remove-Item $etw -Force -ErrorAction SilentlyContinue }
    $o = & logman start $session -ets -o $etw -bs 1024 -nb 64 512 -p 'Microsoft-Windows-Kernel-Network' 0xffffffffffffffff 0xff 2>&1
    if ($LASTEXITCODE -ne 0) { $etwErr += "try ${try} start: $(($o | Out-String).Trim())"; continue }
    $o = & logman update trace $session -ets -p 'Microsoft-Windows-Kernel-Process' 0x10 0xff 2>&1
    if ($LASTEXITCODE -ne 0) { $etwErr += "try ${try} Kernel-Process: $(($o | Out-String).Trim())"; continue }
    $o = & logman update trace $session -ets -p 'Microsoft-Windows-DNS-Client' 0xffffffffffffffff 0xff 2>&1
    if ($LASTEXITCODE -ne 0) { $etwErr += "try ${try} DNS-Client: $(($o | Out-String).Trim())"; continue }
    $etwOk = $true
}
if ($etwErr.Count) { Write-Host "ETW: $($etwErr -join ' | ')" }
pktmon filter remove | Out-Null
pktmon start --capture --pkt-size 128 --file-name $etl | Out-Null
$tourExit = $null
try {
    if ($Tour -and -not $Baseline) {
        Write-Host "Running tour: $Tour"
        & powershell -NoProfile -ExecutionPolicy Bypass -File $Tour -PidFile $pidFile
        $tourExit = $LASTEXITCODE
    } else {
        Write-Host "Capturing for $Seconds s ($tag)"
        Start-Sleep -Seconds $Seconds
    }
} finally {
    pktmon stop | Out-Null
    & logman stop $session -ets | Out-Null
}

# --- pktmon: whole machine (context) -----------------------------------------------------------
pktmon etl2txt $etl --out $txt | Out-Null
$loop4 = '^127\.'
$pairs = Select-String -Path $txt -Pattern '(\d{1,3}(?:\.\d{1,3}){3})(?:\.\d+)?\s*>\s*(\d{1,3}(?:\.\d{1,3}){3})' -AllMatches |
    ForEach-Object { $_.Matches } | ForEach-Object { [pscustomobject]@{ src = $_.Groups[1].Value; dst = $_.Groups[2].Value } }
$external = @($pairs | Where-Object { $_.src -notmatch $loop4 -or $_.dst -notmatch $loop4 })

# --- ETW: per process --------------------------------------------------------------------------
function Is-Loopback([string]$a) {
    if (-not $a) { return $false }
    return ($a -match '^127\.') -or ($a -eq '::1') -or ($a -eq '0:0:0:0:0:0:0:1') -or ($a -match '^::ffff:127\.')
}
function To-Ip($v) {
    # Rendered addresses are usually text; an IPv4 address may come as a number (network order).
    $s = "$v"
    if ($s -match '^\d+$') { $b = [BitConverter]::GetBytes([uint32]$s); return ('{0}.{1}.{2}.{3}' -f $b[0], $b[1], $b[2], $b[3]) }
    return $s
}
$app = @{}
$role = @{}     # WebView2 role per PID as the tour recorded it (browser, renderer, utility:...)
$rootPid = $null
$startMs = $null
if (Test-Path $pidFile) {
    $pf = Get-Content $pidFile -Raw | ConvertFrom-Json
    $rootPid = [int]$pf.root_pid
    if ($pf.start_epoch_ms) { $startMs = [double]$pf.start_epoch_ms }
    foreach ($p in $pf.pids) {
        $app[[int]$p.pid] = "$($p.name)"
        if ($p.type) { $role[[int]$p.pid] = "$($p.type)" }
    }
}
function Label([int]$id) { if ($role.ContainsKey($id)) { "$($app[$id]) $($role[$id])" } else { "$($app[$id])" } }

# Named platform exceptions (shared/offline_exceptions.json; ADR-003 amendment 1, FR-T6-01 C).
# An event is excepted only when the process image name AND its recorded WebView2 role match an
# entry, and it is either that entry's DNS query or a connection to an address that query returned
# to the same process. A process with no recorded role, any other host, and any address not
# returned by the excepted query still count against the check.
$exFile = Join-Path $repo 'shared\offline_exceptions.json'
$exList = @()
if (Test-Path $exFile) { $exList = @((Get-Content $exFile -Raw | ConvertFrom-Json).exceptions) }
function Match-Ex([int]$id, [string]$hostName) {
    foreach ($x in $exList) {
        if ($app[$id] -ne $x.process) { continue }
        if (-not $role.ContainsKey($id) -or $role[$id] -ne $x.role) { continue }
        if ($hostName -and $hostName -ne $x.host) { continue }
        return $x
    }
    return $null
}
function Norm-Ip([string]$a) { $a = $a.Trim().ToLowerInvariant(); if ($a.StartsWith('::ffff:')) { $a = $a.Substring(7) }; return $a }
$exIps = @{}    # "<pid>|<ip>" -> exception id, from DNS completions (event 3008) of excepted queries
$exCount = @{}  # exception id -> @{events; dns}

# Every external event with its time after the app started (FR-T6-01 diagnostics), first 80.
$timeline = New-Object System.Collections.ArrayList
function Add-Timeline($e, [string]$kind, [string]$what, $exId) {
    if ($timeline.Count -ge 80) { return }
    $ms = ([DateTimeOffset]$e.TimeCreated).ToUnixTimeMilliseconds()
    $t = if ($startMs) { [math]::Round(($ms - $startMs) / 1000.0, 2) } else { $null }
    [void]$timeline.Add([ordered]@{ t_s = $t; epoch_ms = $ms; kind = $kind; what = $what; excepted = $exId })
}
function Count-Ex([string]$id, [string]$k) {
    if (-not $exCount.ContainsKey($id)) { $exCount[$id] = @{ events = 0; dns = 0 } }
    $exCount[$id][$k]++
}
$evTotal = 0; $netTotal = 0; $loopApp = 0; $extApp = 0; $dnsApp = 0; $extEx = 0; $dnsEx = 0
$remote = @{}; $dnsNames = @{}; $procStarts = 0
$ended = @{}; $reused = New-Object System.Collections.ArrayList
if ($etwOk -and (Test-Path $etw)) {
    $events = @(Get-WinEvent -Path $etw -Oldest -ErrorAction SilentlyContinue)
    # Pass 1: addresses that excepted DNS queries returned, per process.
    if ($exList.Count -gt 0) {
        foreach ($e in $events) {
            if ($e.ProviderName -ne 'Microsoft-Windows-DNS-Client' -or $e.Id -ne 3008) { continue }
            $id = [int]$e.ProcessId
            if (-not $app.ContainsKey($id)) { continue }
            $x = [xml]$e.ToXml(); $d = @{}
            foreach ($n in $x.Event.EventData.Data) { $d[$n.Name] = $n.'#text' }
            $q = "$($d['QueryName'])".TrimEnd('.').ToLowerInvariant()
            $ex = Match-Ex $id $q
            if (-not $ex) { continue }
            foreach ($tok in ("$($d['QueryResults'])" -split ';')) {
                $tok = $tok.Trim()
                if ($tok -match '^(?:::ffff:)?(\d{1,3}(?:\.\d{1,3}){3})$' -or $tok -match '^([0-9a-fA-F:]+:[0-9a-fA-F:]*)$') {
                    $exIps["$id|$(Norm-Ip $Matches[1])"] = "$($ex.id)"
                }
            }
        }
    }
    foreach ($e in $events) {
        $evTotal++
        $prov = $e.ProviderName
        if ($prov -eq 'Microsoft-Windows-Kernel-Process') {
            if ($e.Id -ne 1 -and $e.Id -ne 2) { continue }
            $x = [xml]$e.ToXml(); $d = @{}
            foreach ($n in $x.Event.EventData.Data) { $d[$n.Name] = $n.'#text' }
            $child = [int]$d['ProcessID']
            if ($e.Id -eq 2) { if ($app.ContainsKey($child)) { $ended[$child] = $true }; continue }
            $procStarts++
            $parent = [int]$d['ParentProcessID']; $image = Split-Path -Leaf "$($d['ImageName'])"
            if ($ended[$child] -and -not $app.ContainsKey($parent) -and $image -ne $app[$child]) {
                [void]$reused.Add([ordered]@{ pid = $child; was = (Label $child); now = $image; epoch_ms = ([DateTimeOffset]$e.TimeCreated).ToUnixTimeMilliseconds() })
                $app.Remove($child); $role.Remove($child)
            }
            $ended.Remove($child)
            if ($app.ContainsKey($parent) -and -not $app.ContainsKey($child)) { $app[$child] = (Split-Path -Leaf "$($d['ImageName'])") }
        } elseif ($prov -eq 'Microsoft-Windows-Kernel-Network') {
            $netTotal++
            $x = [xml]$e.ToXml(); $d = @{}
            foreach ($n in $x.Event.EventData.Data) { $d[$n.Name] = $n.'#text' }
            if (-not $d.ContainsKey('PID')) { continue }
            $evPid = [int]$d['PID']
            if (-not $app.ContainsKey($evPid)) { continue }
            $da = To-Ip $d['daddr']; $sa = To-Ip $d['saddr']
            if ((Is-Loopback $da) -and (Is-Loopback $sa)) { $loopApp++ }
            else {
                $extApp++
                $r = if (Is-Loopback $da) { $sa } else { $da }
                $exId = $exIps["$evPid|$(Norm-Ip $r)"]
                if ($exId) { $extEx++; Count-Ex $exId 'events' }
                $key = "$r (pid $evPid $(Label $evPid))" + $(if ($exId) { " [$exId]" } else { '' })
                if ($remote.ContainsKey($key)) { $remote[$key]++ } else { $remote[$key] = 1 }
                Add-Timeline $e "net id $($e.Id)" $key $exId
            }
        } elseif ($prov -eq 'Microsoft-Windows-DNS-Client') {
            if ($e.Id -ne 3006) { continue }
            $id = [int]$e.ProcessId
            if (-not $app.ContainsKey($id)) { continue }
            $x = [xml]$e.ToXml(); $d = @{}
            foreach ($n in $x.Event.EventData.Data) { $d[$n.Name] = $n.'#text' }
            $q = "$($d['QueryName'])".TrimEnd('.').ToLowerInvariant()
            if ($q -eq 'localhost' -or $q.EndsWith('.localhost') -or $q -eq '127.0.0.1') { continue }
            $dnsApp++
            $ex = Match-Ex $id $q
            $exId = if ($ex) { "$($ex.id)" } else { $null }
            if ($exId) { $dnsEx++; Count-Ex $exId 'dns' }
            $qk = "$q (pid $id $(Label $id))" + $(if ($exId) { " [$exId]" } else { '' })
            if ($dnsNames.ContainsKey($qk)) { $dnsNames[$qk]++ } else { $dnsNames[$qk] = 1 }
            Add-Timeline $e 'dns' $qk $exId
        }
    }
}
$extLeft = $extApp - $extEx; $dnsLeft = $dnsApp - $dnsEx

$result = [ordered]@{
    task = $Task; mode = $tag; date = (Get-Date -Format s); seconds = $Seconds; tour = $Tour; tour_exit = $tourExit
    network = [ordered]@{ default_routes = $routes }
    packets_total = @($pairs).Count
    packets_non_loopback = $external.Count
    etw_ok = $etwOk; etw_start_errors = @($etwErr); etw_events_total = $evTotal; etw_network_events_total = $netTotal; etw_process_starts = $procStarts
    root_pid = $rootPid
    app_pids = @($app.Keys | Sort-Object | ForEach-Object { [ordered]@{ pid = $_; name = $app[$_] } })
    app_pids_reused_by_others = @($reused)
    app_events_loopback = $loopApp
    app_events_non_loopback = $extApp
    app_remote_addresses = @($remote.Keys | ForEach-Object { [ordered]@{ address = $_; events = $remote[$_] } })
    app_dns_queries_non_local = $dnsApp
    app_dns_names = @($dnsNames.Keys | ForEach-Object { [ordered]@{ name = $_; queries = $dnsNames[$_] } })
    app_events_excepted = $extEx
    app_dns_excepted = $dnsEx
    app_events_not_excepted = $extLeft
    app_dns_not_excepted = $dnsLeft
    exceptions_file = 'shared/offline_exceptions.json'
    exceptions_applied = @($exCount.Keys | ForEach-Object { [ordered]@{ id = $_; events = $exCount[$_].events; dns = $exCount[$_].dns } })
    app_start_epoch_ms = $startMs
    app_external_timeline = @($timeline)
    method = 'ETW Kernel-Network/Kernel-Process/DNS-Client per process; pktmon whole machine as context'
}
[IO.File]::WriteAllText($json, ($result | ConvertTo-Json -Depth 5), (New-Object System.Text.UTF8Encoding($false)))
Write-Host ("Whole machine (pktmon): {0} non-loopback packets of {1}" -f $external.Count, @($pairs).Count)
Write-Host ("App ({0} processes): {1} non-loopback events, {2} non-local DNS queries, {3} loopback events (control)" -f $app.Count, $extApp, $dnsApp, $loopApp)
if ($extEx -or $dnsEx) { Write-Host ("  of which named exceptions (shared/offline_exceptions.json): {0} events, {1} DNS queries; left: {2} events, {3} DNS queries" -f $extEx, $dnsEx, $extLeft, $dnsLeft) }
foreach ($r in $reused) { Write-Host "  process number $($r.pid) of the ended $($r.was) went to $($r.now): from then on not counted as the app" }
Write-Host "Details: $json"
if ($Baseline) { Write-Host 'offline_check: baseline recorded'; exit 0 }
if (-not $etwOk) { Write-Host "offline_check: FAIL (ETW session could not start after 3 tries: $($etwErr -join ' | '))"; exit 1 }
if ($loopApp -eq 0) { Write-Host 'offline_check: FAIL (capture saw none of the app''s loopback traffic; attribution unproven)'; exit 1 }
if ($extLeft -eq 0 -and $dnsLeft -eq 0) {
    if ($extEx -or $dnsEx) { Write-Host 'offline_check: PASS (only named exceptions)' } else { Write-Host 'offline_check: PASS' }
    exit 0
}
Write-Host 'offline_check: FAIL (the app sent traffic off this machine; see app_remote_addresses / app_dns_names)'
exit 1
