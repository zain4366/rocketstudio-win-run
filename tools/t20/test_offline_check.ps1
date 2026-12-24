# test_offline_check.ps1 - the event loop of tools\offline_check.ps1 on made-up events: whose traffic counts as the app's when Windows
# gives a process number out again (T20, ADR-020 decision 15). No capture, no administrator, a second or two.
# Usage: powershell -ExecutionPolicy Bypass -File tools\t20\test_offline_check.ps1
param([string]$Script = (Join-Path (Split-Path -Parent $PSScriptRoot) 'offline_check.ps1'))
$ErrorActionPreference = 'Stop'
$t = [IO.File]::ReadAllText($Script).Replace("`r`n", "`n")
function Cut($a, $b) { $i = $t.IndexOf($a); if ($i -lt 0) { throw "missing $a" }; $j = $t.IndexOf($b, $i); $t.Substring($i, $j - $i) }
$helpers = (Cut 'function Is-Loopback' '$app = @{}') + (Cut 'function Label(' '# Named platform') + (Cut 'function Norm-Ip' '$exIps = ') + (Cut '$timeline = New-Object' '$evTotal = 0')
$init = Cut '$evTotal = 0' 'if ($etwOk -and'
$loop = Cut "    foreach (`$e in `$events) {`n        `$evTotal++" "`$extLeft = "
$loop = $loop.TrimEnd().Substring(0, $loop.TrimEnd().Length - 1)      # without the brace that closes the if
function Ev($prov, $id, $data, $procId) {
    $o = [pscustomobject]@{ ProviderName = "Microsoft-Windows-$prov"; Id = $id; ProcessId = $procId; TimeCreated = (Get-Date); Data = $data }
    $o | Add-Member ScriptMethod ToXml { '<Event><EventData>' + (($this.Data.GetEnumerator() | ForEach-Object { "<Data Name=""$($_.Key)"">$($_.Value)</Data>" }) -join '') + '</EventData></Event>' }; $o }
function Start-P($p, $parent, $img) { Ev 'Kernel-Process' 1 @{ ProcessID = $p; ParentProcessID = $parent; ImageName = "\Device\X\$img" } 4 }
function Stop-P($p) { Ev 'Kernel-Process' 2 @{ ProcessID = $p; ImageName = 'x' } 4 }
function Net($p, $to) { Ev 'Kernel-Network' 10 @{ PID = $p; daddr = $to; saddr = $(if ($to -like '127.*') { '127.0.0.1' } else { '192.168.1.5' }) } $p }
function Dns($p, $n) { Ev 'DNS-Client' 3006 @{ QueryName = $n } $p }
$out = '140.82.121.3'
$cases = [ordered]@{
  'T19s case: number goes to bash, bash starts git' = @(1, @((Start-P 100 50 'app.exe'), (Start-P 200 100 'msedgewebview2.exe'), (Net 200 '127.0.0.1'), (Stop-P 200), (Start-P 200 77 'bash.exe'), (Start-P 201 200 'git.exe'), (Net 200 $out), (Net 201 $out), (Dns 201 'github.com')), 0, 0)
  'app traffic before the process ends counts' = @(1, @((Start-P 200 100 'msedgewebview2.exe'), (Net 200 $out), (Stop-P 200), (Start-P 200 77 'bash.exe'), (Net 200 $out)), 1, 0)
  'late traffic after the end, number not reused, counts' = @(0, @((Start-P 200 100 'msedgewebview2.exe'), (Stop-P 200), (Net 200 $out)), 1, 0)
  'number reused by a new app process counts' = @(0, @((Start-P 200 100 'msedgewebview2.exe'), (Stop-P 200), (Start-P 200 100 'python.exe'), (Net 200 $out), (Dns 200 'example.com')), 1, 1)
  'number reused by a grandchild of the app counts' = @(0, @((Start-P 200 100 'python.exe'), (Start-P 300 200 'x.exe'), (Stop-P 300), (Start-P 300 200 'y.exe'), (Net 300 $out)), 1, 0)
  'same program name under another parent stays the app (in doubt)' = @(0, @((Start-P 200 100 'msedgewebview2.exe'), (Stop-P 200), (Start-P 200 77 'msedgewebview2.exe'), (Net 200 $out)), 1, 0)
  'no end seen: stays the app (in doubt)' = @(0, @((Start-P 200 100 'msedgewebview2.exe'), (Start-P 200 77 'bash.exe'), (Net 200 $out)), 1, 0)
  'root started by the tour, never ended, counts' = @(0, @((Start-P 100 50 'app.exe'), (Net 100 $out)), 1, 0)
  'reused twice: back to the app counts' = @(1, @((Start-P 200 100 'a.exe'), (Stop-P 200), (Start-P 200 77 'bash.exe'), (Net 200 $out), (Stop-P 200), (Start-P 200 100 'b.exe'), (Net 200 $out)), 1, 0)
}
$bad = 0
foreach ($k in $cases.Keys) {
  $want = $cases[$k]
  . ([scriptblock]::Create($helpers))
  $app = @{ 100 = 'app.exe' }; $role = @{}; $exIps = @{}; $exCount = @{}; $exList = @(); $startMs = $null
  function Match-Ex($a, $b) { $null }
  . ([scriptblock]::Create($init))
  $events = $want[1]
  . ([scriptblock]::Create($loop))
  $ok = $extApp -eq $want[2] -and $dnsApp -eq $want[3] -and $reused.Count -eq $want[0]; if (-not $ok) { $bad++ }
  "$(if ($ok) { 'ok  ' } else { 'BAD ' }) ${k}: $extApp events, $dnsApp queries, $($reused.Count) reused"
}
if ($bad) { Write-Host "test_offline_check: FAIL ($bad)"; exit 1 }
Write-Host "test_offline_check: PASS ($($cases.Count) cases)"; exit 0
