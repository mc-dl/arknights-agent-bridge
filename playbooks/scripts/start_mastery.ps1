param(
  [int]$Skill = 3,          # 1/2/3 -> which skill's chevron to tap
  [switch]$DryRun,          # only screenshot, no taps
  [switch]$SkipAssist       # skip assist confirm step
)

$adb = "C:\Program Files\BlueStacks_nxt\HD-Adb.exe"
$dev = "127.0.0.1:5555"
$shots = Join-Path (Split-Path $PSScriptRoot -Parent) 'shots'
if (-not (Test-Path $shots)) { New-Item -ItemType Directory -Path $shots -Force | Out-Null }

function Shot([string]$name) {
  & $adb -s $dev shell screencap -p /sdcard/_m.png | Out-Null
  & $adb -s $dev pull /sdcard/_m.png (Join-Path $shots "$name.png") 2>$null | Out-Null
  $f = Join-Path $shots "$name.png"
  if (Test-Path $f) { return (Get-Item $f).Length } else { return 0 }
}
function TapIt([int]$x, [int]$y) { & $adb -s $dev shell input tap $x $y | Out-Null }
function GoBack { & $adb -s $dev shell input keyevent 4 | Out-Null }

# ---- chevron y for each skill (1920x1080, current UI) ----
$chevY = @{ 1 = 350; 2 = 668; 3 = 985 }
$chevX = 612
$y = $chevY[$Skill]
if (-not $y) { Write-Output "bad -Skill (1/2/3)"; exit 1 }

Write-Output "=== step 0: state ==="
$len = Shot "m3_00_state"
Write-Output "size=$len"

if ($DryRun) { Write-Output "DryRun: stop"; exit 0 }

# ---- step 1: open base ----
TapIt 1450 860
Start-Sleep -Milliseconds 4000
$len = Shot "m3_01_base"
Write-Output "base=$len"

# ---- step 2: tap training room (position depends on canvas; try common spots) ----
# try right side first (default view), then mid
$roomSpots = @(@(1300, 630), @(1580, 630), @(1865, 730), @(1122, 778))
$entered = $false
foreach ($s in $roomSpots) {
  TapIt $s[0] $s[1]
  Start-Sleep -Milliseconds 2400
  $l = Shot "m3_02_room"
  if ($l -gt 500000 -and $l -lt 1000000) { $entered = $true; Write-Output "room via $($s[0]),$($s[1]) size=$l"; break }
  GoBack
  Start-Sleep -Milliseconds 1200
}
if (-not $entered) { Write-Output "FAILED: cannot enter training room"; exit 2 }

# ---- step 3: tap free slot ----
TapIt 390 880
Start-Sleep -Milliseconds 2600
$len = Shot "m3_03_skill"
Write-Output "skill page=$len"

# ---- step 4: tap chevron of chosen skill ----
TapIt $chevX $y
Start-Sleep -Milliseconds 2600
$len = Shot "m3_04_assist"
Write-Output "after chevron=$len"

# ---- step 5: assist confirm ----
if (-not $SkipAssist) {
  TapIt 1600 940
  Start-Sleep -Milliseconds 2200
  $len = Shot "m3_05_confirm"
  Write-Output "confirm page=$len"
}

# ---- step 6: final confirm ----
Write-Output "=== NOW CHECK m3_05_confirm.png: skill name / mastery rank / materials ==="
Write-Output "If all correct, run: adb shell input tap 1722 840"
Write-Output "(script stops here on purpose - final confirm is irreversible)"
