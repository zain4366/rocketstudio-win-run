# verify_all.ps1 - run every tools\verify_T<n>.ps1 present, in task order (PLAN 11.0 rule 6).
# Prints one line per task and "verify_all: PASS" only if every script exits 0.
# Usage (repo root):  powershell -ExecutionPolicy Bypass -File tools\verify_all.ps1
$ErrorActionPreference = 'Continue'
$scripts = Get-ChildItem -Path $PSScriptRoot -Filter 'verify_T*.ps1' |
    Where-Object { $_.BaseName -match '^verify_T\d+a?$' } |
    Sort-Object { [int]($_.BaseName -replace '\D', '') }, BaseName          # T21a, T23a and T24a after T21, T23 and T24

if (-not $scripts) { Write-Host 'verify_all: FAIL (no verify_T<n>.ps1 found)'; exit 1 }

$results = foreach ($s in $scripts) {
    Write-Host "---- $($s.Name) ----"
    $sw = [Diagnostics.Stopwatch]::StartNew()
    # Send the child's output to the console so it is not collected into $results as stray strings.
    & powershell -NoProfile -ExecutionPolicy Bypass -File $s.FullName | Out-Host
    $code = $LASTEXITCODE
    $sw.Stop()
    [pscustomobject]@{ Script = $s.Name; Result = $(if ($code -eq 0) { 'PASS' } else { "FAIL ($code)" }); Seconds = [math]::Round($sw.Elapsed.TotalSeconds, 1) }
}
$results | Format-Table -AutoSize
if ($results | Where-Object { $_.Result -ne 'PASS' }) { Write-Host 'verify_all: FAIL'; exit 1 }
Write-Host 'verify_all: PASS'
exit 0
