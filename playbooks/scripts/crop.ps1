#requires -Version 5.1
<#
  crop.ps1 — 截取并放大截图的一块区域，便于读小字/找图标
  例: .\crop.ps1 -In "$PWD\s1.png" -Out "$PWD\s1_top.png" -X 800 -Y 10 -W 1120 -H 90 -Zoom 2.0
  注意: -In/-Out 必须是绝对路径（System.Drawing 不解析相对路径）。
#>
param(
  [Parameter(Mandatory = $true)][string]$In,
  [Parameter(Mandatory = $true)][string]$Out,
  [int]$X = 0, [int]$Y = 0, [int]$W = 960, [int]$H = 540,
  [double]$Zoom = 1.0
)

Add-Type -AssemblyName System.Drawing

$src = [System.Drawing.Image]::FromFile($In)
$rect = New-Object System.Drawing.Rectangle $X, $Y, $W, $H
$crop = New-Object System.Drawing.Bitmap $W, $H
$g = [System.Drawing.Graphics]::FromImage($crop)
$g.DrawImage($src, (New-Object System.Drawing.Rectangle 0, 0, $W, $H), $rect, [System.Drawing.GraphicsUnit]::Pixel)
$g.Dispose()

$nw = [int]($W * $Zoom); $nh = [int]($H * $Zoom)
$big = New-Object System.Drawing.Bitmap $nw, $nh
$g2 = [System.Drawing.Graphics]::FromImage($big)
$g2.InterpolationMode = [System.Drawing.Drawing2D.InterpolationMode]::NearestNeighbor
$g2.PixelOffsetMode = [System.Drawing.Drawing2D.PixelOffsetMode]::Half
$g2.DrawImage($crop, 0, 0, $nw, $nh)
$g2.Dispose(); $crop.Dispose(); $src.Dispose()

$big.Save($Out, [System.Drawing.Imaging.ImageFormat]::Png)
$big.Dispose()
Write-Output "CROP $Out ${nw}x${nh}"
