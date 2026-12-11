# agent_handoff.ps1 - GitHub chief/worker label handoff with read-back.
# Default is DRY-RUN: prints the gh commands it would run. Pass -Apply to execute.
# Invariant: exactly one primary route (chief XOR worker); human only with chief.
param(
    [Parameter(Mandatory=$true)][int]$Issue,
    [Parameter(Mandatory=$true)][ValidateSet("chief","worker")][string]$To,
    [switch]$Apply,
    [switch]$HumanResolved   # required to drop `human` when handing to worker
)
$ErrorActionPreference = "Stop"

function Get-IssueLabels([int]$n) {
    $raw = gh issue view $n --json labels
    if ($LASTEXITCODE -ne 0) { throw "gh issue view #$n failed (auth/project access?) - NOT VERIFIED" }
    return ((($raw | ConvertFrom-Json).labels.name) -join ",")
}

$labels = Get-IssueLabels $Issue
Write-Host "issue #$Issue current labels: $labels"

$other = if ($To -eq "chief") { "worker" } else { "chief" }
if ($To -eq "worker" -and $labels -split "," -contains "human" -and -not $HumanResolved) {
    throw "worker+human is illegal: pass -HumanResolved only after the human gate is verified complete"
}

$cmd = @("issue","edit",$Issue,"--remove-label",$other,"--add-label",$To)
if ($To -eq "worker" -and $HumanResolved) { $cmd += @("--remove-label","human") }

if (-not $Apply) {
    Write-Host "DRY-RUN (add -Apply to execute): gh $($cmd -join ' ')"
    Write-Host "Then read back: gh issue view $Issue --json labels"
    exit 0
}

& gh @cmd
if ($LASTEXITCODE -ne 0) { throw "gh issue edit failed - reconcile from read-back, do not retry blindly" }
$after = Get-IssueLabels $Issue
Write-Host "read-back labels: $after"
if (($after -split "," -contains $To) -and -not ($after -split "," -contains $other)) {
    Write-Host "HANDOFF VERIFIED: #$Issue -> $To"
} else {
    Write-Host "RECONCILIATION REQUIRED: expected $To without $other, got: $after"
    exit 1
}
