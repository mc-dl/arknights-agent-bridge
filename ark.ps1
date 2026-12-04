# Unified launcher; works from any working directory.
$ErrorActionPreference = 'Stop'
$python = Join-Path $PSScriptRoot '.venv/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $python)) { throw 'Missing .venv. See docs/unified-windows.md.' }
$env:PYTHONUTF8 = '1'
if ($args.Count -eq 0) {
    & $python -m arkbridge.unified --help
} else {
    & $python -m arkbridge.unified @args
}
exit $LASTEXITCODE
