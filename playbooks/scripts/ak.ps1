#requires -Version 5.1
# ak.ps1 - BlueStacks + Arknights adb helper (1920x1080)
# usage:
#   .\ak.ps1 shot s1
#   .\ak.ps1 tap 1440 845
#   .\ak.ps1 act 1440 845 s2 2500
#   .\ak.ps1 swipe 400 900 400 400
#   .\ak.ps1 hold 800 500 1200
#   .\ak.ps1 back
#   .\ak.ps1 info
#   .\ak.ps1 start
param(
  [Parameter(Position = 0)][string]$Cmd = 'info',
  [Parameter(Position = 1)][string]$A1,
  [Parameter(Position = 2)][string]$A2,
  [Parameter(Position = 3)][string]$A3,
  [Parameter(Position = 4)][string]$A4
)

$ErrorActionPreference = 'Continue'

$Script:Adb = if ($env:AK_ADB) { $env:AK_ADB } else { 'C:\Program Files\BlueStacks_nxt\HD-Adb.exe' }
if (-not (Test-Path $Script:Adb)) { $Script:Adb = 'adb.exe' }
$Script:Dev = if ($env:AK_DEVICE) { $env:AK_DEVICE } else { '127.0.0.1:5555' }
$Script:Out = if ($env:AK_SHOTS) { $env:AK_SHOTS } else { Join-Path (Split-Path $PSScriptRoot -Parent) 'shots' }
if (-not (Test-Path $Script:Out)) { New-Item -ItemType Directory -Path $Script:Out -Force | Out-Null }

function Invoke-Adb {
  param([string[]]$AdbArgs)
  return (& $Script:Adb -s $Script:Dev @AdbArgs 2>&1)
}

function Shot {
  param([string]$Name)
  $remote = '/sdcard/_ak_' + [guid]::NewGuid().ToString('N') + '.png'
  Invoke-Adb @('shell', 'screencap', '-p', $remote) | Out-Null
  $local = Join-Path $Script:Out ($Name + '.png')
  Invoke-Adb @('pull', $remote, $local) | Out-Null
  Invoke-Adb @('shell', 'rm', '-f', $remote) | Out-Null
  if (-not (Test-Path $local)) { Write-Output "SHOT FAILED $local"; return 0 }
  Write-Output "SHOT $local"
  return (Get-Item $local).Length
}

function TapIt([int]$x, [int]$y) {
  Invoke-Adb @('shell', 'input', 'tap', $x, $y) | Out-Null
  Write-Output "TAP $x $y"
}

switch ($Cmd.ToLower()) {
  'start' {
    Write-Output "adb      : $Script:Adb"
    Write-Output "device   : $Script:Dev"
    Write-Output "shots dir: $Script:Out"
    Invoke-Adb @('devices')
  }
  'info' {
    Invoke-Adb @('shell', 'wm', 'size')
    Invoke-Adb @('shell', 'wm', 'density')
    Invoke-Adb @('shell', 'dumpsys', 'window') | Select-String 'mCurrentFocus'
  }
  'shot' { Shot $A1 | Out-Null }
  'tap' { TapIt ([int]$A1) ([int]$A2) }
  'act' {
    TapIt ([int]$A1) ([int]$A2)
    if ($A3) {
      Start-Sleep -Milliseconds ([int]$A4)
      Shot $A3 | Out-Null
    }
  }
  'swipe' {
    Invoke-Adb @('shell', 'input', 'swipe', [int]$A1, [int]$A2, [int]$A3, [int]$A4, 500) | Out-Null
    Write-Output "SWIPE $A1,$A2 -> $A3,$A4 500ms"
  }
  'hold' {
    Invoke-Adb @('shell', 'input', 'swipe', [int]$A1, [int]$A2, [int]$A1, [int]$A2, [int]$A3) | Out-Null
    Write-Output "HOLD $A1 $A2 $A3 ms"
  }
  'back' {
    Invoke-Adb @('shell', 'input', 'keyevent', '4') | Out-Null
    Write-Output 'BACK'
  }
  'key' {
    Invoke-Adb @('shell', 'input', 'keyevent', $A1) | Out-Null
    Write-Output "KEY $A1"
  }
  'text' {
    Invoke-Adb @('shell', 'input', 'text', $A1) | Out-Null
    Write-Output "TEXT $A1"
  }
  'connect' { & $Script:Adb connect $Script:Dev }
  default {
    Write-Output "unknown command: $Cmd"
    Write-Output "usage: ak.ps1 shot NAME | tap X Y | act X Y NAME MS | swipe X1 Y1 X2 Y2 | hold X Y MS | back | key CODE | text STR | info | start | connect"
  }
}
