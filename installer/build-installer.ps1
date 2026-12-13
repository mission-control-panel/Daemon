# build-installer.ps1 - build dist/Daemon (via build.ps1) then compile
# installer\daemon_setup.iss with Inno Setup's ISCC into dist-installer\.
# Requires Inno Setup 6: winget install --id JRSoftware.InnoSetup -e
$ErrorActionPreference = 'Stop'

$root = Split-Path $PSScriptRoot -Parent
if (-not (Test-Path (Join-Path $root 'dist\Daemon\Daemon.exe'))) {
    Write-Host "dist\Daemon\Daemon.exe missing - running build.ps1 first..."
    & powershell -ExecutionPolicy Bypass -File (Join-Path $root 'build.ps1')
    if ($LASTEXITCODE -ne 0) { throw "build.ps1 failed" }
}

$iscc = (Get-Command ISCC -ErrorAction SilentlyContinue).Source
if (-not $iscc) {
    foreach ($candidate in @(
        (Join-Path $env:LOCALAPPDATA 'Programs\Inno Setup 6\ISCC.exe'),
        'C:\Program Files (x86)\Inno Setup 6\ISCC.exe',
        'C:\Program Files\Inno Setup 6\ISCC.exe'
    )) {
        if (Test-Path $candidate) { $iscc = $candidate; break }
    }
}
if (-not $iscc) {
    throw "ISCC.exe not found. Install Inno Setup 6: winget install --id JRSoftware.InnoSetup -e"
}

Write-Host "Compiling installer with $iscc ..."
& $iscc (Join-Path $PSScriptRoot 'daemon_setup.iss')
if ($LASTEXITCODE -ne 0) { throw "ISCC failed with exit code $LASTEXITCODE" }
Write-Host "Installer ready in dist-installer\"
