# agent_status.ps1 - one-shot live status for AI agents (read-only).
# Reports PASS / FAIL / NOT VERIFIED per check; exit 1 if any core check FAILs.
$ErrorActionPreference = "Continue"
$fail = 0
function Report($name, $ok, $detail) {
    if ($ok) { Write-Host "[PASS] $name - $detail" }
    else { Write-Host "[FAIL] $name - $detail"; $script:fail = 1 }
}
function TcpOk($port) {
    $c = New-Object System.Net.Sockets.TcpClient
    try {
        $t = $c.BeginConnect("127.0.0.1", $port, $null, $null)
        if (-not $t.AsyncWaitHandle.WaitOne(1000)) { return $false }
        $c.EndConnect($t); return $true
    } catch { return $false } finally { $c.Close() }
}

$branch = (git branch --show-current)
Report "git branch" ($branch -ne "") "$branch"
$dirty = (git status --porcelain | Measure-Object).Count
Write-Host "[INFO] dirty working-tree entries: $dirty (not counted as failure)"

Report "MCP :4097 tcp" (TcpOk 4097) "port 4097"
try {
    $h = Invoke-RestMethod http://127.0.0.1:4097/health -TimeoutSec 3
    Report "MCP /health" ($h.status -eq "ok") ($h | ConvertTo-Json -Compress)
} catch { Report "MCP /health" $false $_.Exception.Message }
Write-Host "[INFO] opencode serve :4096 tcp reachable: $(TcpOk 4096)"

Report "config exists" (Test-Path data/daemon_config.json) "data/daemon_config.json"
$agentsLines = (Get-Content AGENTS.md).Count
Report "AGENTS slim" ($agentsLines -lt 200) "AGENTS.md lines=$agentsLines (archive holds the rest)"

& py scripts/generate_agent_docs.py --check | ForEach-Object { Write-Host "[INFO] generated-drift: $_" }
if ($LASTEXITCODE -ne 0) { $fail = 1; Write-Host "[FAIL] generated-drift - regenerate: py scripts/generate_agent_docs.py" }
else { Write-Host "[PASS] generated-drift - docs/generated/agent-tables.md up to date" }

Write-Host "exit=$fail"
exit $fail
