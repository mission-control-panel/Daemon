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

---

## 2026-12-19 - Iteration 5: System Control Tiers — consent collapse 9→2

**Task:** Finish the system-control-tiers work (branch `task-82-stabilize-audit-observe`): finish the two-tier consent model (`allow_elevated` / `allow_dangerous`, fail-closed defaults), fix all fallout.

**What was done:**
- `CONSENT_TOOL_MAP` in `src/mcp_server.py`: added `get_browser_context` as `allow_dangerous` (was missing → ungated).
- Scrubbed all remaining references to retired keys (`allow_memory_read`, `allow_intrusive_animations`, `allow_audio_disruptions`, `allow_browser_redirection`, `allow_clipboard_hijacking`, `allow_mouse_interference`, `allow_keyboard_injection`, `allow_window_management`, `allow_log_level_change`) from src/tests/skills; gates now read only the two new keys.
- Tests retargeted: `test_mcp_server_fastmcp.py`, `test_mcp_server.py`, `test_query_memory_mcp.py`, `test_pet_window_tool_routing.py`, `test_screen_reader_cache.py`, `test_config.py` (consent fixture), plus renamed `test_template_defaults_allow_memory_read_false` → `test_template_defaults_allow_elevated_false`.
- `agent-skills/add-mcp-tool/SKILL.md` updated to 2-tier model; synced to `.claude/.opencode/~/.hermes` skill dirs (sync-agent-skills.sh has CRLF bug on Windows — copy done manually).
- `docs/generated/agent-tables.md` regenerated (`scripts/generate_agent_docs.py`); `data/codebase_map.json` regenerated (gitignored); `graphify update .` run (4779 nodes).
- TODO.md: re-verified the 2026-07-10 audit items against current code — H1–H4 and M1/M4/M5/M6/M7/M8 are already fixed in tree (handler names passed to `_is_tool_allowed`, consent wired at MCP construction, `_gcd_expiry_timestamp` direct set, `tick()` no longer re-raises, roast debounce timestamp set, `_finalize_quit` guarded, diary limit clamped). Only M2 (reminder `future.result(timeout=2.0)` blocks SSE thread) remains open, M3 partial (abort closes stream; POST path unverified).
- `.claude/skills/` created (sync target was missing; script would have failed there too).

**Verification:** full suite **1225 passed, 9 skipped, 37.49s** (< 50s gate). `tests/test_agent_docs.py` green after regenerating tables.

**Notes:**
- `get_screen_context` is deliberately NOT in CONSENT_TOOL_MAP — gated via FEATURE_TOOL_MAP (`desktop_interaction`, defaults on).
- `sync-agent-skills.sh` has CRLF line endings broken for `set -euo pipefail` under Git Bash — needs LF conversion or a rewrite.
- Not committed/pushed yet — pending user go-ahead.

---
