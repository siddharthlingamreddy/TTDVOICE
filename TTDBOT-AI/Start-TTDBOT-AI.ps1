param(
    [int]$Port = 47821,
    [switch]$Compact,
    [switch]$WebOnly,
    [switch]$NoWindow
)

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$py = Join-Path $env:LOCALAPPDATA "Python\bin\python.exe"
if (-not (Test-Path $py)) {
    $cmd = Get-Command python -ErrorAction SilentlyContinue
    if ($cmd) { $py = $cmd.Source }
    else { throw "Python 3.11+ not found." }
}

$argsList = @("desktop\launch_desktop.py", "--port", "$Port")
if ($Compact) { $argsList += "--compact" }
if ($WebOnly) { $argsList += "--web-only" }
if ($NoWindow) { $argsList += "--no-window" }

Write-Host "Starting TTDBOT-AI Desktop Companion..." -ForegroundColor Yellow
& $py @argsList
