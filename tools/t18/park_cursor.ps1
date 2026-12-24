# park_cursor.ps1 - put the mouse cursor where no window of the app is (verify_T18 W1, SH-09).
#
# A keyboard-only walkthrough counts every pointer event the app's window receives, pointerover and pointerenter included. A
# cursor resting over the window gets such events without being moved: the webview fires them when the content under it
# changes (T18 laptop run 1: 17 pointerover and 85 pointerenter, no move, press or click, during the automated walkthrough).
# The walkthrough is therefore done with the cursor away from the window, as a keyboard user's mouse is; nothing is left out
# of the count.
#
# Candidates, in order: the taskbar strip of each screen (the screen's bounds outside its working area; a normal or
# maximized window never covers it), then each screen's four corners. The first one outside every visible top-level window
# of -ProcessName is used. With -OnlyIfInside the cursor is moved only when it is over a window of the app now.
# Writes one JSON line: parked, x, y, before, inside_before, windows, reason.
param(
    [string]$ProcessName = '',
    [switch]$OnlyIfInside
)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Windows.Forms
if (-not ('RsCursor' -as [type])) {
    Add-Type @"
using System;
using System.Collections.Generic;
using System.Runtime.InteropServices;
public static class RsCursor {
    [StructLayout(LayoutKind.Sequential)] public struct RECT { public int L, T, R, B; }
    [StructLayout(LayoutKind.Sequential)] public struct POINT { public int X, Y; }
    public delegate bool EnumProc(IntPtr h, IntPtr l);
    [DllImport("user32.dll")] static extern bool EnumWindows(EnumProc f, IntPtr l);
    [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr h);
    [DllImport("user32.dll")] static extern bool IsIconic(IntPtr h);
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
    [DllImport("user32.dll")] static extern bool GetWindowRect(IntPtr h, out RECT r);
    [DllImport("user32.dll")] public static extern bool SetCursorPos(int x, int y);
    [DllImport("user32.dll")] public static extern bool GetCursorPos(out POINT p);
    public static List<RECT> Windows(uint[] pids) {
        var set = new HashSet<uint>(pids);
        var o = new List<RECT>();
        EnumWindows((h, l) => {
            uint p;
            GetWindowThreadProcessId(h, out p);
            RECT r;
            if (set.Contains(p) && IsWindowVisible(h) && !IsIconic(h) && GetWindowRect(h, out r) && r.R > r.L && r.B > r.T) o.Add(r);
            return true;
        }, IntPtr.Zero);
        return o;
    }
}
"@
}

$pids = @()
if ($ProcessName) { $pids = @(Get-Process -Name $ProcessName -ErrorAction SilentlyContinue | ForEach-Object { [uint32]$_.Id }) }
$rects = if ($pids.Count) { @([RsCursor]::Windows([uint32[]]$pids)) } else { @() }
function Inside([int]$x, [int]$y) {
    foreach ($r in $rects) { if ($x -ge $r.L -and $x -lt $r.R -and $y -ge $r.T -and $y -lt $r.B) { return $true } }
    return $false
}

$p = New-Object RsCursor+POINT
[void][RsCursor]::GetCursorPos([ref]$p)
$before = @{ x = $p.X; y = $p.Y }
$insideBefore = Inside $p.X $p.Y
$out = [ordered]@{ parked = $false; x = $p.X; y = $p.Y; before = $before; inside_before = $insideBefore; process = $ProcessName;
    windows = @($rects | ForEach-Object { @{ left = $_.L; top = $_.T; right = $_.R; bottom = $_.B } }); reason = '' }

if ($OnlyIfInside -and -not $insideBefore) {
    $out.parked = $true
    $out.reason = 'the cursor is already away from the app window; not moved'
    $out | ConvertTo-Json -Compress -Depth 5
    exit 0
}

$cands = New-Object System.Collections.Generic.List[object]
foreach ($s in [System.Windows.Forms.Screen]::AllScreens) {
    $b = $s.Bounds; $w = $s.WorkingArea
    # the taskbar strip: inside the bounds, outside the working area (bottom, top, left or right)
    if ($w.Bottom -lt $b.Bottom) { $cands.Add(@{ x = [int]($b.Left + $b.Width * 0.5); y = [int](($w.Bottom + $b.Bottom) / 2); where = 'taskbar (bottom)' }) }
    if ($w.Top -gt $b.Top) { $cands.Add(@{ x = [int]($b.Left + $b.Width * 0.5); y = [int](($b.Top + $w.Top) / 2); where = 'taskbar (top)' }) }
    if ($w.Left -gt $b.Left) { $cands.Add(@{ x = [int](($b.Left + $w.Left) / 2); y = [int]($b.Top + $b.Height * 0.5); where = 'taskbar (left)' }) }
    if ($w.Right -lt $b.Right) { $cands.Add(@{ x = [int](($w.Right + $b.Right) / 2); y = [int]($b.Top + $b.Height * 0.5); where = 'taskbar (right)' }) }
}
foreach ($s in [System.Windows.Forms.Screen]::AllScreens) {
    $b = $s.Bounds
    $cands.Add(@{ x = [int]$b.Left; y = [int]$b.Top; where = 'screen corner' })
    $cands.Add(@{ x = [int]($b.Right - 1); y = [int]$b.Top; where = 'screen corner' })
    $cands.Add(@{ x = [int]$b.Left; y = [int]($b.Bottom - 1); where = 'screen corner' })
    $cands.Add(@{ x = [int]($b.Right - 1); y = [int]($b.Bottom - 1); where = 'screen corner' })
}
$pick = $null
foreach ($c in $cands) { if (-not (Inside $c.x $c.y)) { $pick = $c; break } }
if ($null -eq $pick) {
    $out.reason = 'every candidate point is under a window of the app (full screen on every screen?); cursor not moved'
    $out | ConvertTo-Json -Compress -Depth 5
    exit 1
}
[void][RsCursor]::SetCursorPos($pick.x, $pick.y)
Start-Sleep -Milliseconds 150
[void][RsCursor]::GetCursorPos([ref]$p)
$out.x = $p.X; $out.y = $p.Y
$out.parked = -not (Inside $p.X $p.Y)
$out.reason = "moved to the $($pick.where)"
$out | ConvertTo-Json -Compress -Depth 5
exit 0
