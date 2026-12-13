# build.ps1 — delegates to daemon.spec (canonical PyInstaller spec).
# Spec bundles datas: assets/ (incl. daemon_config_template.json, required at
# runtime by src/config.py) and src/.
Write-Host "Building Daemon executable..."

# Stage FFmpeg into bin/ (gitignored) so the packaged exe needs no system
# ffmpeg for TTS mp3 decode. Prefers the static essentials build (single
# ~31MB exe); falls back to copying ffmpeg + sibling DLLs from PATH
# (shared builds are ~220MB -- only used when download is unavailable).
$binDir = Join-Path $PSScriptRoot 'bin'
if (-not (Test-Path (Join-Path $binDir 'ffmpeg.exe'))) {
    New-Item -ItemType Directory -Force $binDir | Out-Null
    $staged = $false
    try {
        $zip = Join-Path $env:TEMP 'ffmpeg-essentials.zip'
        Invoke-WebRequest -Uri 'https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip' -OutFile $zip -UseBasicParsing
        $extract = Join-Path $env:TEMP 'ffmpeg-essentials-extract'
        Expand-Archive -Force $zip $extract
        $ff = Get-ChildItem $extract -Recurse -Filter ffmpeg.exe | Select-Object -First 1
        if ($ff) { Copy-Item $ff.FullName $binDir -Force; $staged = $true }
    } catch {
        Write-Host "ffmpeg download failed ($($_.Exception.Message)); trying PATH copy."
    }
    if (-not $staged) {
        $ffmpeg = Get-Command ffmpeg -ErrorAction SilentlyContinue
        if ($ffmpeg) {
            Copy-Item $ffmpeg.Source $binDir -Force
            Get-ChildItem (Split-Path $ffmpeg.Source) -Filter *.dll | Copy-Item -Destination $binDir -Force
            Write-Host "Staged ffmpeg (+DLLs) from PATH into bin/"
        } else {
            Write-Host "WARNING: ffmpeg not staged; packaged build will rely on system ffmpeg."
        }
    } else {
        Write-Host "Staged static ffmpeg into bin/"
    }
}

py -m PyInstaller --noconfirm daemon.spec
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed with exit code $LASTEXITCODE" }
Write-Host "Build complete! Executable is in dist/Daemon/."
