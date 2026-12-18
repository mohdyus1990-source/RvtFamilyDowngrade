# RvtFamilyDowngrade - one-step installer / updater for pyRevit.
# Usage (PowerShell):  irm https://raw.githubusercontent.com/mohdyus1990-source/RvtFamilyDowngrade/main/install.ps1 | iex
# Puts the add-in in %APPDATA%\pyRevit\Extensions, the folder pyRevit loads user extensions from.
$ErrorActionPreference = 'Stop'
$repo = 'mohdyus1990-source/RvtFamilyDowngrade'
$extRoot = Join-Path $env:APPDATA 'pyRevit\Extensions'
$dest = Join-Path $extRoot 'RvtFamilyDowngrade.extension'
$tmp = Join-Path $env:TEMP ('rfd_' + [guid]::NewGuid().ToString('N'))

Write-Host 'RvtFamilyDowngrade installer' -ForegroundColor Cyan

$pyrevit = (Get-Command pyrevit -ErrorAction SilentlyContinue) -or
           (Test-Path (Join-Path $env:APPDATA 'pyRevit-Master')) -or
           (Test-Path (Join-Path $env:ProgramFiles 'pyRevit-Master')) -or
           (Test-Path (Join-Path $env:APPDATA 'pyRevit'))
if (-not $pyrevit) {
    Write-Host 'pyRevit was not found. Install pyRevit first: https://github.com/pyrevitlabs/pyRevit/releases' -ForegroundColor Yellow
}

try {
    New-Item -ItemType Directory -Path $tmp -Force | Out-Null
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    Write-Host 'Downloading...'
    Invoke-WebRequest -Uri "https://github.com/$repo/archive/refs/heads/main.zip" -OutFile (Join-Path $tmp 'rfd.zip') -UseBasicParsing
    Expand-Archive -Path (Join-Path $tmp 'rfd.zip') -DestinationPath $tmp -Force
    $src = Get-ChildItem -Path $tmp -Directory | Where-Object { $_.Name -like 'RvtFamilyDowngrade-*' } | Select-Object -First 1
    if (-not $src) { throw 'Downloaded archive did not contain the add-in.' }
    New-Item -ItemType Directory -Path $extRoot -Force | Out-Null
    if (Test-Path $dest) {
        Write-Host 'Replacing the existing version...'
        Remove-Item -Path $dest -Recurse -Force
    }
    Move-Item -Path $src.FullName -Destination $dest
    Write-Host ''
    Write-Host "Installed to $dest" -ForegroundColor Green
    Write-Host 'Next: in Revit click pyRevit > Reload (or restart Revit). A RvtFamilyDowngrade tab appears.'
    Write-Host '  Revit 2025-2027: Export Family     Revit 2023-2024: Rebuild Family'
}
finally {
    if (Test-Path $tmp) { Remove-Item -Path $tmp -Recurse -Force -ErrorAction SilentlyContinue }
}
