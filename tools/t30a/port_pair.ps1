# port_pair.ps1 - two virtual serial ports that are joined like the two ends of a cable (com0com 3.0.0.0, signed), for verify_T30a J2 on a Windows machine of GitHub's. For a test machine only: it installs a
# driver, needs administrator rights and trusts the driver's publisher. The laptop does not need it.
# Usage: powershell -ExecutionPolicy Bypass -File tools\t30a\port_pair.ps1 [-Work <folder>]
# Prints and writes to <Work>\pair.txt the two names, the board's end first: COM21,COM20 (tools/run_T30a.py reads them from $env:ROCKET_PORT_PAIR). Exit 1 when the ports are not there.
param([string]$Work = (Join-Path $env:TEMP 'port_pair'), [string]$Near = 'COM20', [string]$Far = 'COM21')
$ErrorActionPreference = 'Stop'
$url = 'https://downloads.sourceforge.net/project/com0com/com0com/3.0.0.0/com0com-3.0.0.0-i386-and-x64-signed.zip'
$sha = '6E5D4359865277430D4AE88C73FB7E648A0ED8E81AEA5002478179CFCB0BB0E1'
New-Item -ItemType Directory -Force -Path $Work | Out-Null
$zip = Join-Path $Work 'com0com.zip'
for ($i = 1; $i -le 4 -and -not (Test-Path $zip); $i++) {
    & curl.exe -sSfL --retry 3 -o "$zip.part" $url
    if ($LASTEXITCODE -eq 0) { Move-Item "$zip.part" $zip } else { Start-Sleep -Seconds (5 * $i) }
}
if (-not (Test-Path $zip)) { Write-Host 'port_pair: the download failed'; exit 1 }
if ((Get-FileHash $zip).Hash -ne $sha) { Write-Host 'port_pair: the download is another file than the pinned one'; exit 1 }
Expand-Archive $zip (Join-Path $Work 'x') -Force
$exe = Get-ChildItem (Join-Path $Work 'x') -Recurse -Filter '*x64*.exe' | Select-Object -First 1
$store = New-Object System.Security.Cryptography.X509Certificates.X509Store 'TrustedPublisher', 'LocalMachine'
$store.Open('ReadWrite')
$store.Add((Get-AuthenticodeSignature $exe.FullName).SignerCertificate)
# the installer's own first pair is not wanted; its last window may stay open, so it is closed after a minute
$env:CNC_INSTALL_CNCA0_CNCB0_PORTS = 'NO'; $env:CNC_INSTALL_COMX_COMX_PORTS = 'NO'
$p = Start-Process $exe.FullName -ArgumentList '/S' -PassThru
if (-not $p.WaitForExit(60000)) { $p.Kill() }
$dir = Join-Path ${env:ProgramFiles(x86)} 'com0com'
if (-not (Test-Path (Join-Path $dir 'setupc.exe'))) { Write-Host 'port_pair: com0com is not installed'; exit 1 }
foreach ($f in 'com0com.cat', 'com0com.sys') { $s = Get-AuthenticodeSignature (Join-Path $dir $f); if ($s.SignerCertificate) { $store.Add($s.SignerCertificate) } }
$store.Close()
$log = Join-Path $Work 'setupc.txt'
$q = Start-Process (Join-Path $dir 'setupc.exe') -WorkingDirectory $dir -ArgumentList '--output', $log, '--silent', 'install', "PortName=$Near", "PortName=$Far" -PassThru
if (-not $q.WaitForExit(90000)) { $q.Kill() }
if (Test-Path $log) { Get-Content $log | Select-Object -Last 8 }
for ($i = 0; $i -lt 20; $i++) {                                                # Windows needs a moment to show them
    try { foreach ($n in $Near, $Far) { $t = New-Object System.IO.Ports.SerialPort $n, 115200; $t.Open(); $t.Close() }; [IO.File]::WriteAllText((Join-Path $Work 'pair.txt'), "$Far,$Near"); Write-Host "port_pair: $Far,$Near"; exit 0 }
    catch { Start-Sleep -Seconds 1 }
}
Write-Host "port_pair: $Near and $Far cannot be opened: $($_.Exception.Message)"
exit 1
