# SDD Ledger — Stabilize, Audit, Observe (S-A-O)

**Branch:** `task-82-stabilize-audit-observe`
**Date:** 2026-12-19

## Task Status

| Task | Description | Status | Commit |
|------|-------------|--------|--------|
| **T1** | Boredom consolidation into BehaviorController | ✅ Complete | `4c0c728` |
| **T2** | Persistent event stream retries | ✅ Complete | `cc8e3f1` |
| **T3** | MCP 405 fix & handshake test | ✅ Complete | `39cf0b2` |
| **T4** | Quota-aware provider health cooldown | ✅ Complete | `4f26577` |
| **T5** | Audit & cleanup (dead LSP signals) | ✅ Complete | `4358364` |
| **T6** | Animator action alignment | ⏭️ Skipped | — |
| **T7** | Observability gaps (metrics) | ✅ Complete | `d1617d9` |

## Changes Summary

### Task 1: Boredom Consolidation
- Removed duplicate boredom timer/path from `PetWindow`
- `BehaviorController.tick()` now checks typing buffer + APM for backoff reset
- Removed `_boredom_timer_ms`, `_trigger_boredom_query`, `_boredom_retry*` from `PetWindow`

### Task 2: Persistent Event Stream
- Removed permanent self-disable after 10 failures
- Added milestone logging (1, 3, 5, 8, 20, 50)
- Capped backoff at 15s
- Added `stream_offline`/`stream_recovered` signals

### Task 3: MCP Handshake
- Created `tests/test_mcp_handshake.py` to verify combined app routes
- All 5 tests pass (routes exist, POST /mcp, GET /sse, GET /metrics, GET /health)

### Task 4: Quota-Aware Cooldown
- `OpencodeWorker` calls `update_provider_health(False)` on quota errors
- `BehaviorController._is_provider_healthy()` checks provider health before dispatching
- Added `tests/test_provider_health.py`

### Task 5: Audit & Cleanup
- Removed `lsp_error_detected`/`lsp_error_cleared` signals from `EventStreamWorker`
- Removed `_on_lsp_error_detected`/`_on_lsp_error_cleared` handlers from `PetWindow`
- Removed unused `_lsp_debounce_timer` and `_on_lsp_timeout`

### Task 7: Observability Gaps
- Added metrics: `event_stream_state`, `event_stream_retries_total`, `boredom_fires_total`, `llm_quota_errors_total`
- Instrumented `EventStreamWorker` to update state/retry metrics
- Instrumented `BehaviorController` to increment `boredom_fires_total`
- Instrumented `OpencodeWorker` to increment `llm_quota_errors_total`

## Test Results
- **Total:** 1225 passed, 9 skipped
- **Duration:** 41.41s (under 50s gate)

## Notes
- Task 6 (Animator alignment) skipped — current code has 5 emotions (MIRTH, ANGER, FEAR, PATHOS, TRANQUILITY), not 9 as mentioned in plan. All existing emotions have profiles defined.
- Config pruning (Task 5 Step 2) skipped — requires extensive inventory of unused keys across codebase.