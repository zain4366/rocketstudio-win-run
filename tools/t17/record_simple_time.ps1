# record_simple_time.ps1 - the owner records the timed Simple-mode test (CERT-07, verify_T17 S2). Only the owner runs this, after
# timing themself in the INSTALLED app (from the Start menu), with a stopwatch:
#   start the stopwatch when the app's window shows; New project > "Fly a commercial or generic motor (Simple)", or Fly day >
#   Simple flight wizard; build the rocket from a kit (or import an .ork file of your own); check stability; pick a motor; size the
#   parachute; fly; export the flight card PDF. Stop the stopwatch when the PDF is saved.
# Then, in the repository folder:
#   powershell -ExecutionPolicy Bypass -File tools\t17\record_simple_time.ps1 -Minutes 6 -Seconds 40 -Start kit -Pdf "C:\Users\you\Documents\Flight card.pdf"
#   powershell -ExecutionPolicy Bypass -File tools\run_T17.ps1 -Stage push
# Writes results\T17\simple_mode_timed_test.json (source "owner", the code hash of the build you timed) and copies the PDF to
# results\T17\owner\. verify_T17 S2 accepts this file only: total <= 600 s, a flight card PDF, the code hash of the measured code.
param(
    [Parameter(Mandatory = $true)][ValidateRange(0, 120)][int]$Minutes,
    [Parameter(Mandatory = $true)][ValidateRange(0, 59)][int]$Seconds,
    [Parameter(Mandatory = $true)][ValidateSet('kit', 'ork')][string]$Start,
    [Parameter(Mandatory = $true)][string]$Pdf,
    [string]$Venv = 'D:\rocket\venv'
)
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$out = Join-Path $repo 'results\T17'
$py = Join-Path $Venv 'Scripts\python.exe'
if (-not (Test-Path $Pdf)) { throw "record_simple_time: $Pdf not found (the flight card PDF you exported at the end of the test)" }
if (-not (Test-Path $py)) { throw "record_simple_time: $py not found (engine venv)" }
$ownerDir = Join-Path $out 'owner'
New-Item -ItemType Directory -Force -Path $ownerDir | Out-Null
$name = 'simple_mode_flight_card.pdf'
Copy-Item $Pdf (Join-Path $ownerDir $name) -Force
$sha = (Get-FileHash -Algorithm SHA256 (Join-Path $ownerDir $name)).Hash.ToLower()
Push-Location $repo
try { $hash = (& $py 'tools\run_T17.py' 'code-hash' | Select-Object -Last 1).Trim() } finally { Pop-Location }
if ($hash -notmatch '^[0-9a-f]{64}$') { throw "record_simple_time: code hash not read ($hash)" }
$rec = [ordered]@{
    source = 'owner'; recorded_by = 'owner'; minutes = $Minutes; seconds = $Seconds; total_s = $Minutes * 60 + $Seconds; start = $Start
    date = (Get-Date -Format s); code_hash = $hash; pdf = [ordered]@{ file = "owner/$name"; sha256 = $sha }
}
$utf8 = New-Object System.Text.UTF8Encoding($false)
[IO.File]::WriteAllText((Join-Path $out 'simple_mode_timed_test.json'), ($rec | ConvertTo-Json -Depth 3), $utf8)
Write-Host ("record_simple_time: {0} min {1} s from {2} recorded in results\T17\simple_mode_timed_test.json; now run: tools\run_T17.ps1 -Stage push" -f $Minutes, $Seconds, $Start) -ForegroundColor Green
