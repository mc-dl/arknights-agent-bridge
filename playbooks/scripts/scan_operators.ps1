param(
  [int]$StartIndex = 1,
  [int]$Count = 8,
  [string]$OutDir = "ops",
  [int]$WaitMs = 1300
)

$adb = if ($env:AK_ADB) { $env:AK_ADB } else { 'C:\Program Files\BlueStacks_nxt\HD-Adb.exe' }
$dev = if ($env:AK_DEVICE) { $env:AK_DEVICE } else { '127.0.0.1:5555' }
$shots = if ($env:AK_SHOTS) { $env:AK_SHOTS } else { Join-Path (Split-Path $PSScriptRoot -Parent) 'shots' }
$dir = Join-Path $shots $OutDir
if (-not (Test-Path $dir)) { New-Item -ItemType Directory -Path $dir -Force | Out-Null }

# grid: 8 columns x 2 rows on the operator list page
$xs = @(117, 357, 577, 797, 1017, 1237, 1457, 1677)
$ys = @(325, 765)
# operator list page screenshot size is ~2,841,791 bytes; use a narrow band
$listMin = 2820000
$listMax = 2870000

function Shot([string]$name) {
  $remote = '/sdcard/_so_' + [guid]::NewGuid().ToString('N') + '.png'
  & $adb -s $dev shell screencap -p $remote | Out-Null
  $local = Join-Path $dir ($name + '.png')
  & $adb -s $dev pull $remote $local 2>$null | Out-Null
  & $adb -s $dev shell rm -f $remote | Out-Null
  if (Test-Path $local) { return (Get-Item $local).Length } else { return 0 }
}
function TapIt([int]$x, [int]$y) { & $adb -s $dev shell input tap $x $y | Out-Null }
function GoBack { & $adb -s $dev shell input keyevent 4 | Out-Null }
function IsList([int]$len) { return ($len -ge $listMin -and $len -le $listMax) }

function EnsureList {
  for ($i = 0; $i -lt 3; $i++) {
    $l = Shot '_chk'
    if (IsList $l) { return $true }
    GoBack
    Start-Sleep -Milliseconds 900
  }
  return $false
}

$idx = $StartIndex - 1
$ok = 0
$fail = 0

for ($k = 0; $k -lt $Count; $k++) {
  if ($k -ge 16) { break }
  $col = $k % 8
  $row = [Math]::Floor($k / 8) % 2
  $x = $xs[$col]
  $y = $ys[$row]
  $idx = $idx + 1
  $name = '{0:d3}' -f $idx
  if (-not (EnsureList)) { $fail = $fail + 1; continue }
  TapIt $x $y
  Start-Sleep -Milliseconds $WaitMs
  $len = Shot $name
  if ($len -gt 2000000 -and -not (IsList $len)) { $ok = $ok + 1 } else { $fail = $fail + 1 }
  GoBack
  Start-Sleep -Milliseconds 1000
}

Write-Output ("done ok=" + $ok + " fail=" + $fail + " last=" + $idx + " dir=" + $dir)
