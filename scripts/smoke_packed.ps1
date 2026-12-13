# smoke_packed.ps1 - smoke-test the packaged Daemon.exe.
# Exits 2 (BLOCKED) if an instance is already running: port 4097 health would
# answer from that instance, giving a false PASS. Stop the running app first.
param([string]$ExePath = "dist\Daemon\Daemon.exe", [int]$TimeoutSec = 60)
$ErrorActionPreference = "Continue"

if (-not (Test-Path $ExePath)) { Write-Host "[FAIL] exe not found: $ExePath - run build.ps1 first"; exit 1 }
# Retry: a single slow poll must not fall through and false-PASS against the
# already-running instance's /health.
$alreadyUp = $false
foreach ($try in 1..3) {
    try {
        $null = Invoke-RestMethod http://127.0.0.1:4097/health -TimeoutSec 3
        $alreadyUp = $true; break
    } catch { Start-Sleep -Seconds 1 }
}
if ($alreadyUp) {
    Write-Host "[BLOCKED] an instance already answers on :4097 - stop it, then re-run smoke"
    exit 2
}

$outLog = Join-Path $env:TEMP "daemon-smoke-stdout.log"
$errLog = Join-Path $env:TEMP "daemon-smoke-stderr.log"
$p = Start-Process $ExePath -ArgumentList "--no-opencode","--pet-id","agent-smoke" -PassThru -RedirectStandardOutput $outLog -RedirectStandardError $errLog
$ok = $false
$deadline = (Get-Date).AddSeconds($TimeoutSec)
while ((Get-Date) -lt $deadline) {
    Start-Sleep -Seconds 2
    if ($p.HasExited) { break }
    try {
        $h = Invoke-RestMethod http://127.0.0.1:4097/health -TimeoutSec 2
        if ($h.status -eq "ok") { $ok = $true; break }
    } catch { }
}
if (-not $p.HasExited) { Stop-Process -Id $p.Id -Force; Start-Sleep -Seconds 1 }
if ($ok) { Write-Host "[PASS] packaged exe booted and /health ok"; exit 0 }
Write-Host "[FAIL] packaged exe did not become healthy within ${TimeoutSec}s (exited=$($p.HasExited) code=$($p.ExitCode))"
foreach ($log in @($errLog, $outLog)) {
    if (Test-Path $log) { Write-Host "--- tail of $log ---"; Get-Content $log -Tail 15 }
}
exit 1
