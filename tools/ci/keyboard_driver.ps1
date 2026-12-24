# keyboard_driver.ps1 - does the T18 keyboard-only walkthrough on a GitHub Actions machine (ADR-018 decision 24). It starts beside
# tools\t18\owner_clean_install.ps1, waits for the app's own recorder to begin (the script's walkthrough_raw.json), and then sends
# operating-system keystrokes to the app window, following the steps the script prints. It sends no pointer input and does not
# touch the app's page or its record: the app's recorder decides which steps were done. The focused control is read through
# Windows UI Automation. Exit 0: 5 of 5 steps. Always closes the app, so that the owner's script ends.
param([Parameter(Mandatory = $true)][string]$Record, [Parameter(Mandatory = $true)][string]$ShotDir, [int]$StartTimeoutSec = 1500)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Windows.Forms, System.Drawing, UIAutomationClient, UIAutomationTypes
Add-Type -Namespace Front -Name User32 -MemberDefinition @'
[DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
[DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr hWnd);
[DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr hWnd, int cmd);
[DllImport("user32.dll")] public static extern bool SystemParametersInfo(uint action, uint param, IntPtr value, uint flags);
'@
New-Item -ItemType Directory -Force -Path $ShotDir | Out-Null
$shell = New-Object -ComObject WScript.Shell
function Log([string]$m) { Write-Output ("{0} {1}" -f (Get-Date -Format 'HH:mm:ss'), $m) }
function Shot([string]$n) {
    try {
        $b = [System.Windows.Forms.SystemInformation]::VirtualScreen
        $bmp = New-Object System.Drawing.Bitmap $b.Width, $b.Height
        $g = [System.Drawing.Graphics]::FromImage($bmp); $g.CopyFromScreen($b.Left, $b.Top, 0, 0, $bmp.Size); $g.Dispose()
        $bmp.Save((Join-Path $ShotDir "$n.png"), [System.Drawing.Imaging.ImageFormat]::Png); $bmp.Dispose()
    } catch { Log "no screenshot $n ($_)" }
}
function Steps { try { @((Get-Content $Record -Raw | ConvertFrom-Json).steps_done) } catch { @() } }
function Wait-Step([string]$s, [int]$sec) {
    $t = [Diagnostics.Stopwatch]::StartNew()
    while ($t.Elapsed.TotalSeconds -lt $sec) { if ((Steps) -contains $s) { Log "step done: $s ($([int]$t.Elapsed.TotalSeconds) s)"; return }; Start-Sleep -Milliseconds 400 }
    throw "step $s not done after $sec s (done: $((Steps) -join ', '))"
}
function Focused { try { [System.Windows.Automation.AutomationElement]::FocusedElement.Current } catch { $null } }
function Keys([string]$k, [int]$ms = 300) { [System.Windows.Forms.SendKeys]::SendWait($k); Start-Sleep -Milliseconds $ms }
# Windows lets a program in the background only flash its taskbar button instead of coming to the front, and AppActivate says True all the
# same. After clear_screen.ps1 the desktop is in front, so the app's window is brought forward here and Windows is asked which one is.
function To-Front($p) {
    $h = $p.MainWindowHandle
    [void][Front.User32]::SystemParametersInfo(0x2001, 0, [IntPtr]::Zero, 0)      # SPI_SETFOREGROUNDLOCKTIMEOUT: no waiting time
    for ($n = 1; $n -le 10; $n++) {
        if ([Front.User32]::GetForegroundWindow() -eq $h) { Log "the app's window is in front (try $n)"; return }
        if ($n % 2) { [void]$shell.AppActivate($p.Id); [void][Front.User32]::SetForegroundWindow($h) }
        else { [void][Front.User32]::ShowWindow($h, 6); Start-Sleep -Milliseconds 500; [void][Front.User32]::ShowWindow($h, 9) }      # minimise, restore
        Start-Sleep -Seconds 1
    }
    throw "the app's window did not come to the front"
}
function Palette([string]$text) { Keys '^k' 900; Keys $text 900; Keys '{ENTER}' 2500 }

$t = [Diagnostics.Stopwatch]::StartNew()
while (-not (Test-Path $Record)) { if ($t.Elapsed.TotalSeconds -gt $StartTimeoutSec) { Log 'the recorder never started'; Shot 'no-recorder'; exit 2 }; Start-Sleep -Milliseconds 500 }
$proc = $null; $code = 1
try {
    Start-Sleep -Seconds 6
    $proc = Get-Process -Name 'rocketstudio' | Where-Object { $_.MainWindowHandle -ne 0 } | Select-Object -First 1
    if (-not $proc) { throw 'no app window' }
    To-Front $proc
    Start-Sleep -Seconds 1
    Shot '0-home'
    $found = $false
    for ($i = 0; $i -lt 300; $i++) {
        $f = Focused
        if ($i -lt 40) { Log "tab $i focus: [$($f.AutomationId)] $($f.Name)" }
        if ($f -and $f.AutomationId -eq 'home-ex-knsb-dual-deploy') { $found = $true; Log "card focused after $i Tab presses"; break }
        Keys '{TAB}' 120
    }
    if (-not $found) { throw 'the KNSB example card never got the focus' }
    Shot '1-card'
    Keys '{ENTER}'; Wait-Step 'open_example' 60; Start-Sleep -Seconds 3
    Keys '^{ENTER}'; Wait-Step 'solve_motor' 300; Shot '2-motor'
    Palette 'Rocket Designer'; Wait-Step 'design' 60; Shot '3-design'
    Palette 'Go to Flight'; Keys '^{ENTER}'; Wait-Step 'flight' 300; Shot '4-flight'
    Palette 'Reports'; Keys '^{ENTER}'; Wait-Step 'pdf' 180; Shot '5-pdf'
    $code = 0
} catch { Log "STOPPED: $_"; Shot 'stopped' }
Start-Sleep -Seconds 2
if ($proc -and -not $proc.HasExited) {
    if ($code -eq 0) { Keys '%{F4}' 5000 }
    if (-not $proc.HasExited) { Log 'closing the window'; [void]$proc.CloseMainWindow(); if (-not $proc.WaitForExit(10000)) { $proc.Kill() } }
}
Log "walkthrough: $((Steps).Count) of 5 steps"
exit $code
