# ensure_game.ps1 — 确保《明日方舟》在 BlueStacks 前台；不在就启动、过标题、登录到主页。
# 用法: .\ensure_game.ps1            （返回 'home' / 'failed'）
param([int]$TimeoutSec = 120)

$ErrorActionPreference = 'Stop'
$adb = "C:\Program Files\BlueStacks_nxt\HD-Adb.exe"
$dev = "127.0.0.1:5555"
$shots = Join-Path (Split-Path $PSScriptRoot -Parent) 'shots'

function Focus {
  $f = & $adb -s $dev shell dumpsys window 2>$null | Select-String 'mCurrentFocus'
  if ($f -match 'arknights') { return 'game' } else { return 'other' }
}

function Shot([string]$name) {
  if (-not (Test-Path $shots)) { New-Item -ItemType Directory -Path $shots -Force | Out-Null }
  & $adb -s $dev shell screencap -p /sdcard/_eg.png | Out-Null
  & $adb -s $dev pull /sdcard/_eg.png (Join-Path $shots "$name.png") 2>$null | Out-Null
  return (Get-Item (Join-Path $shots "$name.png")).Length
}

function Tap([int]$x, [int]$y) { & $adb -s $dev shell input tap $x $y | Out-Null }

& $adb connect $dev | Out-Null
$deadline = (Get-Date).AddSeconds($TimeoutSec)
$state = 'start'

while ((Get-Date) -lt $deadline) {
  $len = Shot 'eg'
  switch ($state) {
    'start' {
      if ((Focus) -eq 'game') {
        if ($len -gt 2000000) { Write-Output 'home'; exit 0 }   # 主页/详情页都很大
        # 可能是标题页/登录页/加载页
        $state = 'inside'
      } else {
        & $adb -s $dev shell monkey -p com.hypergryph.arknights -c android.intent.category.LAUNCHER 1 2>$null | Out-Null
        Start-Sleep -Milliseconds 900
      }
    }
    'inside' {
      if ($len -lt 400000) {
        # 标题页(约 0.4MB) 或 黑屏：点 START
        Tap 960 990
        Start-Sleep -Milliseconds 900
      } elseif ($len -gt 500000 -and $len -lt 900000) {
        # 登录页(约 0.54MB)：点「开始唤醒」
        Tap 960 760
        Start-Sleep -Milliseconds 900
      } elseif ($len -gt 2000000) {
        Write-Output 'home'; exit 0
      }
      Start-Sleep -Milliseconds 900
    }
  }
  Start-Sleep -Milliseconds 900
}
Write-Output 'failed'
exit 1
