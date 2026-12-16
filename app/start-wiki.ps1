$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) {
    $python = 'python'
    if (-not (Get-Command python -ErrorAction SilentlyContinue)) {
        & py -3 tools\launch.py @args
        exit $LASTEXITCODE
    }
}
& $python tools\launch.py @args
exit $LASTEXITCODE
