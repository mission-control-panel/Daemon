# Iteration 3: Hermeticized LLM Worker Tests

**Summary:**
- Full test suite wall-time was breaching the documented `<50s` pre-commit gate (~53s → **40.91s** with default `--timeout=30`, **37.33s** with `-o timeout=0`).
- Root cause: LLM worker tests doing real I/O:
  - `OllamaWorker` tests with `is_autonomous=True` dialed the live MCP port 4097 (~2s/test).
  - `OpencodeWorker` tests spawned real SSE threads and blocked on `_stream_ready.wait(timeout=2)`.

**Fixes:**
1. `tests/test_ollama_worker.py`: autouse fixture stubs `build_client()` to return a mock with `get_tool_schema()` returning `None`, forcing offline fallback tool schema.
2. `tests/test_opencode_worker.py`: `streaming=False` in 6 pure-mock tests.
3. `tests/test_opencode_worker_stateless.py`: `streaming=False` in 2 stateless tests.

**Verification:**
- Full suite: **40.91s** (was ~53s), 1217 passed, 9 skipped.
- Ollama tool-call tests: 2.55s → 0.01s each.
- OpenCode stateless tests: 2.04s → <0.01s each.
- No coverage lost — mocks still exercised, just hermetically.

**Files changed:**
- `tests/test_ollama_worker.py`: Added autouse `_offline_mcp` fixture.
- `tests/test_opencode_worker.py`: Added `streaming=False` to 6 tests.
- `tests/test_opencode_worker_stateless.py`: Added `streaming=False` to 2 tests.

**Commit:**
`8e099bb perf: hermeticize slow LLM worker tests (iteration 3)`

**PR:**
[#81](https://github.com/mission-control-panel/Daemon/pull/81) — PR body updated to reflect clean results.

**Next:**
- Merge PR #81 to `master` (CI: CLEAN, MERGEABLE).
- Append iteration-4 ledger entry to `memory/project-dev-memory.md`.

--- 

## 2026-12-19 - Iteration 4: Next Steps

**Discovery:**
- Live GUI feel (boredom power_up frequency) — needs human monitoring.
- No autonomous validation for this iteration.
- 15 open chief-labeled GitHub issues (#23–37) await Chief work.

**Action:**
- Begin iteration 4 by discovering the next improvement target.
- Start with the live GUI feel (boredom power_up frequency) as the first autonomous task.
---