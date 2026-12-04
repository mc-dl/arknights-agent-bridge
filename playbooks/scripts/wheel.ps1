param([int]$Notches = 3, [int]$X = 960, [int]$Y = 500)

Add-Type -AssemblyName System.Windows.Forms

$sig = @"
using System;
using System.Runtime.InteropServices;
public class Win32Wheel {
  [DllImport("user32.dll")] public static extern IntPtr FindWindow(string cls, string win);
  [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr hWnd);
  [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr hWnd, out RECT r);
  [DllImport("user32.dll")] public static extern bool SetCursorPos(int X, int Y);
  [DllImport("user32.dll")] public static extern void mouse_event(uint f, int dx, int dy, int d, IntPtr e);
  [StructLayout(LayoutKind.Sequential)] public struct RECT { public int Left, Top, Right, Bottom; }
}
"@
Add-Type -TypeDefinition $sig

$w = [Win32Wheel]::FindWindow($null, "BlueStacks App Player")
if ($w -eq [IntPtr]::Zero) { $w = [Win32Wheel]::FindWindow($null, "BlueStacks") }
if ($w -eq [IntPtr]::Zero) {
  $p = Get-Process HD-Player -ErrorAction SilentlyContinue
  if ($p) { $w = $p.MainWindowHandle }
}
if ($w -eq [IntPtr]::Zero) { Write-Output "window not found"; exit 1 }

[Win32Wheel]::SetForegroundWindow($w) | Out-Null
Start-Sleep -Milliseconds 400

$r = New-Object Win32Wheel+RECT
[Win32Wheel]::GetWindowRect($w, [ref]$r) | Out-Null
$cx = [int](($r.Left + $r.Right) / 2)
$cy = [int](($r.Top + $r.Bottom) / 2)
[Win32Wheel]::SetCursorPos($cx, $cy) | Out-Null
Start-Sleep -Milliseconds 300

$delta = -120 * $Notches
[Win32Wheel]::mouse_event(0x0800, 0, 0, $delta, [IntPtr]::Zero)
Start-Sleep -Milliseconds 600
Write-Output ("wheel sent at " + $cx + "," + $cy + " notches=" + $Notches)
