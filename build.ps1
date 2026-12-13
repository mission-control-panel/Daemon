# build.ps1 — delegates to daemon.spec (canonical PyInstaller spec).
# Spec bundles datas: assets/ (incl. daemon_config_template.json, required at
# runtime by src/config.py) and src/.
Write-Host "Building Daemon executable..."

# Stage FFmpeg into bin/ (gitignored) so the packaged exe needs no system
# ffmpeg for TTS mp3 decode. Prefers the static essentials build (single
# exe); falls back to copying ffmpeg + sibling DLLs from PATH
# (shared builds are ~220MB -- only used when download is unavailable).
# The download is pinned to a versioned Gyan zip + SHA256 (verified against
# the upstream .sha256 for ffmpeg-9.1-essentials_build.zip); a mismatch or a
# failed staging throws instead of silently shipping a build without ffmpeg.
$binDir = Join-Path $PSScriptRoot 'bin'
# Restage when bin/ holds a shared-DLL copy (avcodec*.dll present, ~220MB):
# a lone static ffmpeg.exe is the only acceptable staged state.
$needsStage = (-not (Test-Path (Join-Path $binDir 'ffmpeg.exe'))) -or
              (Get-ChildItem $binDir -Filter 'avcodec*.dll' -ErrorAction SilentlyContinue)
if ($needsStage) {
    if (Test-Path $binDir) { Remove-Item $binDir -Recurse -Force }
    New-Item -ItemType Directory -Force $binDir | Out-Null
    $ffmpegVersion = '9.1'
    $ffmpegUrl = "https://www.gyan.dev/ffmpeg/builds/packages/ffmpeg-$ffmpegVersion-essentials_build.zip"
    $ffmpegSha256 = 'b9bbbb3acece000cbeec994f856649354e52c773807841e78908374b24d658fd'
    $staged = $false
    $downloaded = $false
    # gyan.dev intermittently returns 503 under CI load (release run
    # 49126816110); retry transient download failures before falling back.
    $zip = Join-Path $env:TEMP "ffmpeg-$ffmpegVersion-essentials_build.zip"
    for ($attempt = 1; $attempt -le 3 -and -not $downloaded; $attempt++) {
        try {
            Invoke-WebRequest -Uri $ffmpegUrl -OutFile $zip -UseBasicParsing
            $downloaded = $true
        } catch {
            Write-Host "ffmpeg download attempt $attempt failed ($($_.Exception.Message))"
            if ($attempt -lt 3) { Start-Sleep -Seconds (15 * $attempt) }
        }
    }
    if (-not $downloaded) {
        Write-Host "ffmpeg download failed after 3 attempts; trying PATH copy."
    }
    # Verify outside the try: a SHA256 mismatch must throw, never fall
    # through to PATH staging (only download failures may fall back).
    if ($downloaded) {
        $actualSha = (Get-FileHash $zip -Algorithm SHA256).Hash.ToLower()
        if ($actualSha -ne $ffmpegSha256) {
            throw "ffmpeg-$ffmpegVersion zip SHA256 mismatch: got $actualSha, expected $ffmpegSha256"
        }
        $extract = Join-Path $env:TEMP "ffmpeg-$ffmpegVersion-essentials-extract"
        Expand-Archive -Force $zip $extract
        $ff = Get-ChildItem $extract -Recurse -Filter ffmpeg.exe | Select-Object -First 1
        if ($ff) { Copy-Item $ff.FullName $binDir -Force; $staged = $true }
    }
    if (-not $staged) {
        $ffmpeg = Get-Command ffmpeg -ErrorAction SilentlyContinue
        if ($ffmpeg) {
            Copy-Item $ffmpeg.Source $binDir -Force
            Get-ChildItem (Split-Path $ffmpeg.Source) -Filter *.dll | Copy-Item -Destination $binDir -Force
            Write-Host "Staged ffmpeg (+DLLs) from PATH into bin/"
        } else {
            throw "ffmpeg staging failed: download/PATH both unavailable; refusing to build a packaged exe without bundled ffmpeg."
        }
    } else {
        Write-Host "Staged static ffmpeg into bin/"
    }
}

py -m PyInstaller --noconfirm daemon.spec
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed with exit code $LASTEXITCODE" }
Write-Host "Build complete! Executable is in dist/Daemon/."
