# check_names.ps1 - dev-only helper for docs/name_shortlist.md (T0, ADR-005).
# Checks .com/.app DNS, PyPI and npm for each candidate; writes results/T0/name_checks.csv.
# DNS answering does not prove a domain is for sale or unused; confirm at a registrar before G1.
# Usage: powershell -ExecutionPolicy Bypass -File tools\check_names.ps1
$ErrorActionPreference = 'Continue'
$repo = Split-Path -Parent $PSScriptRoot
$names = @('apsis', 'tailoff', 'burnbackstudio', 'burnback', 'ascentia', 'throatline', 'isentra')
$ua = @{ 'User-Agent' = 'name-check-script/0.1' }

function Test-Url([string]$url) {
    try { (Invoke-WebRequest -Uri $url -Headers $ua -UseBasicParsing -Method Get -TimeoutSec 15).StatusCode }
    catch { if ($_.Exception.Response) { [int]$_.Exception.Response.StatusCode } else { 'error' } }
}
function Test-Dns([string]$host_) {
    try { $null = Resolve-DnsName -Name $host_ -ErrorAction Stop -QuickTimeout; 'resolves' } catch { 'no-record' }
}

$rows = foreach ($n in $names) {
    [pscustomobject]@{
        name     = $n
        dot_com  = Test-Dns "$n.com"
        dot_app  = Test-Dns "$n.app"
        pypi     = Test-Url "https://pypi.org/pypi/$n/json"      # 200 = taken, 404 = free
        npm      = Test-Url "https://registry.npmjs.org/$n"      # 200 = taken, 404 = free
        checked  = (Get-Date -Format 'yyyy-MM-dd')
    }
}
$out = Join-Path $repo 'results\T0\name_checks.csv'
$rows | Export-Csv -Path $out -NoTypeInformation -Encoding UTF8
$rows | Format-Table -AutoSize
Write-Host "Written: $out"
