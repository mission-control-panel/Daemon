# smoke_packed.ps1 - smoke-test the packaged Daemon.exe.
# Exits 2 (BLOCKED) if an instance is already running: port 4097 health would
# answer from that instance, giving a false PASS. Stop the running app first.
param([string]$ExePath = "dist\Daemon\Daemon.exe")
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

$p = Start-Process $ExePath -ArgumentList "--no-opencode","--pet-id","agent-smoke" -PassThru
$ok = $false
for ($i = 0; $i -lt 20; $i++) {
    Start-Sleep -Seconds 1
    if ($p.HasExited) { break }
    try {
        $h = Invoke-RestMethod http://127.0.0.1:4097/health -TimeoutSec 2
        if ($h.status -eq "ok") { $ok = $true; break }
    } catch { }
}
if (-not $p.HasExited) { Stop-Process -Id $p.Id -Force }
if ($ok) { Write-Host "[PASS] packaged exe booted and /health ok"; exit 0 }
Write-Host "[FAIL] packaged exe did not become healthy (exited=$($p.HasExited) code=$($p.ExitCode))"
exit 1
