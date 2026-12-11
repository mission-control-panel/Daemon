# Audit Fixes (TODO 1–28) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Implement every item in `TODO.md` (2026-12-11 audit backlog, items 1–28) without stopping: 8 must-fix, 10 should-fix, 2 nice-to-have, 8 smaller.

**Architecture:** Smallest-possible patches at the responsible layer, one task per TODO item, TDD (reproducing test first) for every behavioral fix. No new layers except the shared LLM response parser (Task 19) and the MCP Host middleware (Task 3), both replacing duplicated/dead code. Execution is native in one session on branch `task-18-audit-fixes`; commit per task staging only that task's files (+ its `TODO.md` checkbox flip).

**Tech Stack:** Python 3.14, PyQt6, pytest (offscreen Qt in tests via existing conftest fixtures), FastMCP/Starlette, pynput, watchdog (removed Task 17).

**Spec:** `TODO.md` (items 1–28, with file:lines, concrete cases, smallest fixes — read it first; this plan locks the decisions the TODO leaves open).

## Global Constraints

- Branch `task-18-audit-fixes`; never commit to `master`; no AI names in commit messages; squash-merge later by owner.
- Pre-commit gate: targeted tests per task; full suite `py -m pytest tests/ -v` green **and < 50s** before finishing (baseline today: 1022 passed, 2 skipped, 38.5s).
- Package boundaries `ui → autonomy → {llm, system}` (`tests/test_package_layout.py` must stay green); `py` is the Python launcher (Windows).
- No new config keys (strict config: a key without a template entry crashes boot). No new dependencies except `pytest-timeout` (Task 20).
- Never instantiate `PetWindow()` raw in tests — use `safe_pet_window` / `mock_background_workers` from `tests/conftest.py`.
- Emotions system-driven only (Task 4 restores this invariant).
- Touch only the files listed per task (+ its test file, + `TODO.md` checkbox, + generated docs where noted). Owner's dirty files `data/daemon_config.json` are never staged.
- Decisions locked by this plan: Task 17 **deletes** LSP/FS-watcher/IDE-bridge (never wired; FS-watch duplicates `EventStreamWorker.file_edited`); Task 10 **deletes** the prompt cache; Task 19 **merges** the two LLM parsers behind thin `_parse_response` wrappers (existing test API preserved).

## Review Focus

- Typing captured from a password field must never reach any prompt, history, or diary (Task 2 test pins the gate).
- A website origin (DNS-rebinding Host) must get 403 from every MCP route incl. `/sse`, `/metrics`, `/health`; loopback Host must pass unchanged (Task 3).
- User double-click while an autonomous reply is in flight must produce a response, not silence; after any error/discard path the pet must accept new queries (Task 1).
- Killing power mid-save of state/response-cache must recover the `.bak` contents, not defaults (Task 5).
- One malformed LLM JSON item (wrong types) must never throw in a Qt slot or lose the valid sibling items (Tasks 9, 19).

---

## File Structure

| Area | Files | Tasks |
|---|---|---|
| Dispatch/prompt/emotion UI | `src/ui/pet_window.py`, `src/llm/context_manager.py`, `src/autonomy/behavior_controller.py` | 1, 2, 4, 9, 10, 14, 19 |
| MCP + vision | `src/mcp_server.py`, `src/system/vision_controller.py` | 3, 7, 21, 25, 27 |
| Persistence caps | `src/persistence.py`, `src/autonomy/response_manager.py`, `src/memory.py`, `src/brain_schema.py`, `src/history.py` | 5, 6, 15 |
| LLM workers | `src/llm/ollama_worker.py`, `src/llm/ollama_manager.py`, `src/llm/response_parsing.py` (new), `src/llm/opencode_worker.py` | 8, 11, 19 |
| Memory search | `src/memory/embedding_engine.py`, `src/memory/rag_retriever.py`, `src/llm/interactive_fast_path.py`, `src/autonomy/response_pool.py` | 12, 22, 24 |
| System | `src/system/screen_reader.py`, `src/system/tts_worker.py`, `src/system/apm_worker.py`, `src/logging_setup.py`, `src/log_context.py`, `src/system/typing_buffer.py` | 2, 13, 18, 23, 28 |
| Packaging/config/settings | `daemon.spec`, `src/opencode_serve_manager.py`, `src/config.py`, `src/ui/settings_dialog.py`, `requirements.txt`, `.github/workflows/tests.yml` (new) | 16, 20, 25, 26 |
| Deletions | `src/system/lsp_client.py`, `src/system/fs_watcher.py`, `src/system/ide_bridge.py`, `extensions/vscode-daemon/`, their 4 test files, `docs/generated/agent-tables.md` (regen) | 17 |

Run commands below use `py`; Qt tests need no display (conftest handles offscreen).

### Task 1: Dispatch lifecycle — preempt clears orchestrator; pending flag never sticks (TODO 1)

**Files:** Modify `src/ui/pet_window.py:1047-1055, 2805-2860, 2937-2966`; Test: `tests/test_user_query_dispatch.py`

**Interfaces:** Consumes `LLMOrchestrator.clear(worker)` (`src/llm/orchestrator.py:84-92`, existing). Produces: `_dispatch_trigger` submits successfully after preempt; `_on_code_analysis_error(err)` clears `_autonomous_query_pending` + `_code_analysis_worker`.

- [ ] **Step 1: Write failing tests** — (a) fake worker running in orchestrator; PetWindow preempt path (`_dispatch_trigger` user branch with stub `__new__` window per existing test patterns) → second `submit` returns a worker, not `None`. (b) `_on_code_analysis_error("x")` → `_autonomous_query_pending is False`. (c) deferred discard with `_current_apm=999` → pending False.
- [ ] **Step 2: Run** `py -m pytest tests/test_user_query_dispatch.py -q` → FAIL (submit returns None / pending stuck).
- [ ] **Step 3: Implement** — in the preempt block after `abort()/quit()` add `self._llm_orchestrator.clear(old_worker)` before adding to zombies; replace coding-scan error lambda with named `_on_code_analysis_error`; in `_fire_deferred_trigger` discard/SLEEP branches and `_dispatch_trigger` orchestrator-`None` branch, clear `_autonomous_query_pending` when the dropped trigger was autonomous.
- [ ] **Step 4: Run** targeted file + `tests/test_llm_orchestrator.py` → PASS.
- [ ] **Step 5: Commit** `git add src/ui/pet_window.py tests/test_user_query_dispatch.py TODO.md && git commit -m "fix: user query no longer dropped on preempt; pending flag always clears"`

### Task 2: Typing buffer gate — secrets never enter prompts (TODO 2)

**Files:** Modify `src/ui/pet_window.py` (prompt-attach sites: `_on_input_submitted`, `_trigger_autonomous_query`, `_on_opencode_error` fallback, `_build_context_snapshot`); Test: `tests/test_typing_gate.py` (new)

**Interfaces:** Produces `PetWindow._prompt_typing() -> str`: returns `self._typing_buffer.get_context()` only if `self._ide_mode` or coding mode, else `""`. Local debounce reactions (`_on_typing_debounce` pool draw) unchanged — buffer itself untouched.

- [ ] **Step 1: Test** — stub window (`__new__` + `_typing_buffer` fake returning "SECRET", `_ide_mode=False`) → `_prompt_typing() == ""`; `_ide_mode=True` → contains SECRET.
- [ ] **Step 2: Run** → FAIL (no such method).
- [ ] **Step 3: Implement** `_prompt_typing()`; replace `typing_content=self._typing_buffer.get_context() ...` at the four prompt sites with `typing_content=self._prompt_typing()`.
- [ ] **Step 4: Run** targeted + `tests/test_typing_buffer.py tests/test_behavior_controller.py` → PASS.
- [ ] **Step 5: Commit** `fix: typing context only sent to LLM in IDE/coding mode`

### Task 3: MCP Host allowlist middleware (TODO 3)

**Files:** Modify `src/mcp_server.py:209-214` (`_create_fastmcp_app`); Test: `tests/test_mcp_host_guard.py` (new)

**Interfaces:** Produces module constant `_ALLOWED_HOSTS = {"127.0.0.1", "localhost", "::1", "testserver"}` (hostname part only) and Starlette middleware: `host.split(":")[0].lower() not in _ALLOWED_HOSTS` → `403`.

- [ ] **Step 1: Test** — build app via `_create_fastmcp_app(fake_thread)`, `TestClient(app.sse_app(), raise_server_exceptions=False)`: GET `/health` with `Host: evil.example` → 403; default loopback Host → 200.
- [ ] **Step 2: Run** → FAIL (200 for evil Host).
- [ ] **Step 3: Implement** pure-ASGI middleware wrapping `app.sse_app()` result in `run()` and in tests via same helper `_guarded_sse_app(app)`; apply in `MCPServerThread.run`.
- [ ] **Step 4: Run** targeted + `tests/test_mcp_server_fastmcp.py tests/test_mcp_server.py` → PASS.
- [ ] **Step 5: Commit** `fix: reject non-loopback Host headers on MCP server (DNS-rebinding guard)`

### Task 4: Emotions system-driven — animator applied in tick; LLM visual_state removed (TODO 4)

**Files:** Modify `src/autonomy/behavior_controller.py` (tick emotion block ~324-346), `src/ui/pet_window.py:2555-2569`, `src/llm/context_manager.py:197,240`, `src/constants.py:62-74` (STRUCTURED_SCHEMA); Test: `tests/test_behavior_controller.py`, `tests/test_context_manager.py` updates

**Interfaces:** Produces: `BehaviorController.tick` calls `self._animator.set_emotion(emotion)` only when computed emotion changes. Consumes existing `_evaluate_emotion() -> Emotion` + `EmotionAnimator.current_emotion`.

- [ ] **Step 1: Test** — controller with fake animator + window title mocked to Task Manager → after tick, `animator.current_emotion == Emotion.FEAR`; `_dispatch_structured({"dialogue":"hi","visual_state":"anger"})` leaves animator emotion unchanged.
- [ ] **Step 2: Run** → FAIL (animator never called; visual_state applied).
- [ ] **Step 3: Implement** emotion-apply in tick on change (keep EMOTION_SHIFTED publish); delete visual_state branches in dispatch/prompts/STRUCTURED_SCHEMA (`anyOf` → required `action`); update tests referencing visual_state (grep `tests/`).
- [ ] **Step 4: Run** targeted + full `tests/test_behavior_controller.py tests/test_context_manager.py tests/test_pet_window_unit.py` → PASS.
- [ ] **Step 5: Commit** `fix: emotions are system-driven again; LLM visual_state ignored`

### Task 5: Atomic saves — persistence + response cache use BrainStore order (TODO 5)

**Files:** Modify `src/persistence.py:13-42`, `src/autonomy/response_manager.py:120-165`; Test: `tests/test_persistence.py` (new), extend `tests/test_response_manager.py`

**Interfaces:** Produces: `save_state`/`_save` write `path.tmp.<pid>.<tid>` + fsync → `os.replace` → copy main to `.bak` (reuse pattern `BrainStore._update_bak`, `src/brain_store.py:79-117`); loaders fall back main→`.bak`→defaults.

- [ ] **Step 1: Test** — save state, delete main, `load_state()` returns saved values from `.bak`; simulate failure after replace (monkeypatch second copy to raise) → main still valid JSON new content.
- [ ] **Step 2: Run** → FAIL (defaults returned).
- [ ] **Step 3: Implement** per Interfaces in both files; keep public signatures.
- [ ] **Step 4: Run** targeted → PASS.
- [ ] **Step 5: Commit** `fix: state and response-cache saves are crash-safe with .bak fallback`

### Task 6: Memory eviction by insertion order (TODO 6)

**Files:** Modify `src/memory.py:72-75`; Test: `tests/test_memory.py`

- [ ] **Step 1: Test** — the audit reproduction: `zz_oldest` first, fill to 50, add `aaa_newest_key` → newest present, oldest gone.
- [ ] **Step 2: Run** → FAIL (newest absent).
- [ ] **Step 3: Implement** `oldest = list(self._facts.keys())[:len(self._facts) - _MAX_FACTS]`.
- [ ] **Step 4: Run** `tests/test_memory.py` → PASS.
- [ ] **Step 5: Commit** `fix: memory cap evicts oldest fact, not alphabetically-first`

### Task 7: MCP read/search limits enforced (TODO 7)

**Files:** Modify `src/mcp_server.py:1107-1186`; Test: `tests/test_mcp_server_fastmcp.py` (extend)

- [ ] **Step 1: Test** — temp file with 900 lines under project root (existing test fixtures pattern): `_handle_read_file(None, path, 1, 99999)` returns ≤502 lines; `_handle_search_codebase` with pattern `(a+)+$` returns literal-match results quickly and result count ≤200 on a many-match fixture.
- [ ] **Step 2: Run** → FAIL (900 lines / unbounded / slow regex).
- [ ] **Step 3: Implement** clamp `end_idx = min(end_idx, start_idx + MAX_READ_LINES)`; search: `pattern = re.compile(re.escape(search_term))`, stop after 200 hits.
- [ ] **Step 4: Run** targeted → PASS (update any test that relied on regex search).
- [ ] **Step 5: Commit** `fix: read_file 500-line cap enforced; codebase search is literal and capped`

### Task 8: Ollama retry appends instead of assigning messages[1] (TODO 8)

**Files:** Modify `src/llm/ollama_worker.py:117-124`; Test: `tests/test_ollama_worker.py` (extend)

- [ ] **Step 1: Test** — worker with `_chat_completion` stubbed: first return `"..."` (filtered garbage), second return valid JSON item → `response_ready` emitted once, no `error` signal; chat called twice.
- [ ] **Step 2: Run** → FAIL (`error == "IndexError"`).
- [ ] **Step 3: Implement** `messages.append({"role": "user", "content": self._prompt + "\n\nIMPORTANT: ...existing suffix..."})`.
- [ ] **Step 4: Run** targeted → PASS.
- [ ] **Step 5: Commit** `fix: Ollama garbage-reply retry appends a message instead of crashing`

### Task 9: Dispatch type-guards for LLM items (TODO 9)

**Files:** Modify `src/ui/pet_window.py:2498-2572`; Test: `tests/test_pet_window_unit.py` (extend)

- [ ] **Step 1: Test** — stub window: `_dispatch_structured({"dialogue": 123, "action": ["jump"], "thought": 5})` completes without exception; `{"dialogue": "ok", "action": "jump"}` dispatches normally.
- [ ] **Step 2: Run** → FAIL (TypeError).
- [ ] **Step 3: Implement** at entry: non-str `dialogue`→`""`, non-str `thought`→`""` (or `str()`), non-str `action`/`visual_state` item fields→`None`; guard `len()`/membership on sanitized values only.
- [ ] **Step 4: Run** targeted → PASS.
- [ ] **Step 5: Commit** `fix: malformed LLM item types no longer crash dispatch`

### Task 10: Delete prompt cache (TODO 10)

**Files:** Modify `src/llm/context_manager.py:99-114, 165-169, 209-213`; Test: `tests/test_context_manager.py`

- [ ] **Step 1: Test** — fake memory nickname Alice→Bob, same build args → second prompt contains "Bob" (audit reproduction).
- [ ] **Step 2: Run** → FAIL (still "Alice").
- [ ] **Step 3: Implement** remove `_cached_prompt/_cache_key/_build_cache_key` early-returns in `build_user_trigger`/`build_autonomous_trigger` (keep `_invalidate_cache` as no-op for compatibility or delete callers).
- [ ] **Step 4: Run** targeted → PASS (tests setting `_cached_prompt=None` still harmless).
- [ ] **Step 5: Commit** `fix: prompts always rebuild from current memory (cache deleted)`

### Task 11: Ollama manager — retry counter reset only on ready; no stacked timers (TODO 11)

**Files:** Modify `src/llm/ollama_manager.py:55-67, 187-223`; Test: `tests/test_ollama_manager.py` (extend)

**Interfaces:** Produces `self._stopping: bool` (init False; `start()`→False, `stop()`→True; `_on_process_finished` returns early when True). `_retries = 0` moves to `_mark_ready()`.

- [ ] **Step 1: Test** — fake QProcess finishing nonzero repeatedly: after 3 crash cycles `error_occurred` emitted and no 4th spawn; `_start_health_check` called twice leaves exactly one active timer (assert old timer stopped).
- [ ] **Step 2: Run** → FAIL (respawns forever).
- [ ] **Step 3: Implement** per Interfaces; `_spawn_serve` stops prior health timer and kills prior `_process` if still running before replacing.
- [ ] **Step 4: Run** targeted → PASS.
- [ ] **Step 5: Commit** `fix: ollama crash-retry is bounded; no respawn after stop`

### Task 12: Word-bag hash embedding + min_score default (TODO 12)

**Files:** Modify `src/memory/embedding_engine.py:78-87`, `src/memory/rag_retriever.py:21`; Test: `tests/test_embedding_engine.py`, `tests/test_rag_retriever.py`

- [ ] **Step 1: Test** — reordered query scores ≈ original (assert `cosine(embed("python programming"), embed("programming python")) > 0.9`); retriever with unrelated record only → `retrieve()` returns `[]` at new default.
- [ ] **Step 2: Run** → FAIL (position-keyed scores differ; zero-score admitted).
- [ ] **Step 3: Implement** `hashlib.sha256(word.encode()).digest()` per word (drop index); `min_score: float = 0.1`.
- [ ] **Step 4: Run** targeted → PASS (fix tests that relied on 0.0 admission).
- [ ] **Step 5: Commit** `fix: hash embeddings are word-based; retriever drops zero-score noise`

### Task 13: Screen reader — Value pattern 10002; cache keyed by window (TODO 13)

**Files:** Modify `src/system/screen_reader.py:69,151,164,220-296`; Test: `tests/test_screen_reader.py` (extend; check existing name)

**Interfaces:** Produces `_cached_uia_key: tuple[int, str] | None` = `(hwnd, title)`; `get_cached_uia()` returns text only when key matches current foreground; empty text never cached.

- [ ] **Step 1: Test** — mocked `GetCurrentPattern` records requested ids → all `10002`; prefetch with window A mocked, switch foreground mock to B → `get_foreground_text()` does not return A's text; empty UIA result → falls through to WM_GETTEXT path.
- [ ] **Step 2: Run** → FAIL (10018 seen; stale cross-window text).
- [ ] **Step 3: Implement** per Interfaces (foreground hwnd via existing `active_window` helpers).
- [ ] **Step 4: Run** targeted → PASS.
- [ ] **Step 5: Commit** `fix: screen reader uses Value pattern 10002 and per-window cache key`

### Task 14: Tick handlers log-and-return, never re-raise (TODO 14)

**Files:** Modify `src/ui/pet_window.py:643-645, 1544-1546, 2648-2652`; Test: `tests/test_master_tick.py` (extend if present, else `tests/test_pet_window_unit.py`)

- [ ] **Step 1: Test** — stub window whose `_behavior.tick` raises → `_master_tick()` returns normally (no exception propagates), twice in a row.
- [ ] **Step 2: Run** → FAIL (raises).
- [ ] **Step 3: Implement** delete `raise` in the three except blocks (keep `logger.critical(..., exc_info=True)`).
- [ ] **Step 4: Run** targeted → PASS.
- [ ] **Step 5: Commit** `fix: tick errors no longer crash-loop the behavior timer`

### Task 15: Length caps on stored text; bool rejected for numeric brain fields (TODO 15)

**Files:** Modify `src/brain_schema.py:95-151`, `src/memory.py:68-76`, `src/history.py:64-82`; Test: `tests/test_brain_schema.py`, `tests/test_memory.py`, `tests/test_history.py` (extend)

**Interfaces:** Caps: str fields truncate to 1500 chars; list fields keep first 20 items, each item `str(x)[:200]`; dict fields unchanged; `bool` never accepted for `int`/`float` (explicit `isinstance(value, bool)` reject before int check); `Memory.remember` truncates normalized value to 1500; `History.add_entry` truncates both texts to 4000.

- [ ] **Step 1: Test** — audit reproductions: 500×5000 list → applied list len ≤20, each ≤200; `{"screen_time_warn_sec": True}` → skipped; `remember(k, "x"*5000)` → stored len ≤1500.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement** per Interfaces.
- [ ] **Step 4: Run** targeted → PASS (fix tests expecting unbounded storage).
- [ ] **Step 5: Commit** `fix: cap stored text sizes; reject bool for numeric brain fields`

### Task 16: Packaging — bundle opencode config/skills/plugins; serve cwd (TODO 16)

**Files:** Modify `daemon.spec:8`, `src/opencode_serve_manager.py:281-290`; Test: `tests/test_opencode_serve_manager.py` (extend)

**Interfaces:** `ensure_opencode_serve_running(..., popen=...)` passes `cwd=str(_app_root())` where `_app_root()` = `Path(sys._MEIPASS)` if `getattr(sys,"frozen",False)` else repo root — only when `(root/".opencode"/"opencode.json").exists()`, else no `cwd` kwarg (keeps fake-popen tests exact).

- [ ] **Step 1: Test** — fake popen captures kwargs → `cwd` ends with repo root and contains `.opencode/opencode.json`.
- [ ] **Step 2: Run** → FAIL (no cwd kwarg).
- [ ] **Step 3: Implement** per Interfaces; spec datas += `('.opencode/opencode.json', '.opencode')`, `('.opencode/skills', '.opencode/skills')`, `('plugins', 'plugins')`.
- [ ] **Step 4: Run** targeted → PASS. Packaged rebuild + `scripts/smoke_packed.ps1`: attempt; record PASS/FAIL/NOT RUN in commit body (needs no running instance).
- [ ] **Step 5: Commit** `fix: packaged exe bundles opencode config/skills/plugins and spawns serve from app root`

### Task 17: Delete unwired LSP / FS-watcher / IDE-bridge (TODO 17)

**Files:** Delete `src/system/lsp_client.py`, `src/system/fs_watcher.py`, `src/system/ide_bridge.py`, `extensions/vscode-daemon/`, `tests/test_lsp_client.py`, `tests/test_fs_watcher.py`, `tests/test_ide_bridge.py`, `tests/test_mcp_lsp_tools.py`; Modify `src/mcp_server.py` (remove `_get_lsp_client` + 2 handlers + 2 tool registrations + FEATURE_TOOL_MAP lsp entries), `src/system/__init__.py` (exports), `requirements.txt` (drop `watchdog>=4.0.0`, `websockets>=12.0`), `docs/generated/agent-tables.md` (regen); Test: remaining suite

**Interfaces:** Produces: MCP tool count drops by 2 (lsp tools gone); `src.system` no longer exports `LSPClient`, `WorkspaceFileWatcher`, `IDEBridge`.

- [ ] **Step 1: Test** — grep-based guard in `tests/test_package_layout.py` style: assert modules unimportable/absent + `lsp_get_diagnostics` not in registered tool names (collect via `_create_fastmcp_app` introspection pattern used in `test_mcp_server_fastmcp.py`).
- [ ] **Step 2: Run** → FAIL (tools present).
- [ ] **Step 3: Implement** deletions/edits per Files; remove LSP references in `tests/test_mcp_server.py`; run `py scripts/generate_agent_docs.py`.
- [ ] **Step 4: Run** `tests/test_mcp_server.py tests/test_mcp_server_fastmcp.py tests/test_agent_docs.py tests/test_package_layout.py` → PASS.
- [ ] **Step 5: Commit** `chore: delete unwired LSP/FS-watcher/IDE-bridge subsystems and their deps`

### Task 18: Log cleanup covers rotated backups; redactor widened (TODO 18)

**Files:** Modify `src/logging_setup.py:15-24`, `src/log_context.py:52-56`; Test: `tests/test_logging_setup.py` (check name/extend), `tests/test_log_context.py` (extend)

- [ ] **Step 1: Test** — tmp log dir with `daemon_2020-01-01_00-00-00.log.1` old file → `_cleanup_old_logs` removes it; `redact_sensitive("token=abc123")` and `"Authorization: Token abc"` contain no `abc123`.
- [ ] **Step 2: Run** → FAIL (backup survives; secrets pass).
- [ ] **Step 3: Implement** cleanup matches files where name contains `.log` (base-name timestamp age decides); add `\btoken\s*[:=]\s*\S+` and any-scheme `authorization` alternative to `_SENSITIVE_VALUE`.
- [ ] **Step 4: Run** targeted → PASS.
- [ ] **Step 5: Commit** `fix: rotated log backups expire; log redactor covers token= and Authorization shapes`

### Task 19: One shared LLM parser; dead dispatch handlers deleted; backoff removed (TODO 19)

**Files:** Create `src/llm/response_parsing.py`; Modify `src/llm/opencode_worker.py:518-645`, `src/llm/ollama_worker.py:393-488,569-575`, `src/llm/response_contract.py` (delete file), `src/ui/pet_window.py:1973-1986,2460-2500,2723-2729`, `src/autonomy/behavior_controller.py:100,218-281` (backoff field/property); Test: `tests/test_response_parsing.py` (new), existing worker parser tests

**Interfaces:** Produces `parse_llm_response(raw: str, *, freeform_fallback: bool) -> list[dict] | None` (fence strip → direct JSON → bracket → object → JSONL → numbered-list [opencode] → freeform [ollama only, via existing `_normalize_item`]); `pop_brain_update(items: list[dict]) -> dict | None` (pops + returns first `brain_update`). Workers keep `_parse_response` thin wrappers + existing error-signal behavior. `normalize_response_items` deleted with its test file.

- [ ] **Step 1: Test** — table of raw strings (direct array, fenced, trailing-comma, JSONL, numbered list, garbage) × both fallback modes; `pop_brain_update` returns first only and removes all.
- [ ] **Step 2: Run** → FAIL (module missing).
- [ ] **Step 3: Implement** move/normalize per Interfaces; delete `_dispatch_multiplexed`, `_on_opencode_result`, `_on_structured_multiplexed` (zero callers, grep-verified), backoff `_current_interval` machinery in controller + pet_window else-branch (keep `on_output_displayed` delegation); fix tests asserting backoff values.
- [ ] **Step 4: Run** `tests/test_response_parsing.py tests/test_opencode_worker.py tests/test_ollama_worker.py tests/test_behavior_controller.py tests/test_pet_window_unit.py` → PASS.
- [ ] **Step 5: Commit** `refactor: single LLM response parser; delete dead dispatch handlers and backoff field`

### Task 20: pytest-timeout declared; Windows CI runs the suite (TODO 20)

**Files:** Modify `requirements.txt:50-51`; Create `.github/workflows/tests.yml`; Test: local suite run

- [ ] **Step 1: Test** (manual repro first): `py -m pytest --collect-only -q` passes locally today only because plugin is ambiently installed — document via `py -m pip show pytest-timeout` vs requirements grep = absent.
- [ ] **Step 2: Run** `py -c "import yaml" ` check unavailable → validate YAML by `py -m pip install pyyaml` NO — use python's built-in? Skip local YAML parse; keep workflow minimal mirroring `secret-scan.yml` style.
- [ ] **Step 3: Implement** add `pytest-timeout>=2.1.0` under Testing; workflow: `windows-latest`, `actions/setup-python@v5` with `3.14`, `pip install -r requirements.txt`, env `QT_QPA_PLATFORM: offscreen`, run `py -m pytest tests/ -q` on pull_request + push master. CI itself NOT RUN locally — record as such.
- [ ] **Step 4: Run** full suite locally → PASS <50s.
- [ ] **Step 5: Commit** `chore: declare pytest-timeout; CI runs full suite on Windows`

### Task 21: Vision click/region reject out-of-bounds instead of clamping (TODO 21)

**Files:** Modify `src/system/vision_controller.py:131-157,200-214`; Test: `tests/test_vision_controller.py` (extend/update clamp-expecting tests)

- [ ] **Step 1: Test** — `click_coordinate(99999, -500)` with fake bounds/providers → `success is False`, click provider never called; inverted region → `capture_screen` error result (no grab).
- [ ] **Step 2: Run** → FAIL (success True at clamped corner).
- [ ] **Step 3: Implement** click: bounds-check before clamp (keep clamp only for in-bounds ints); `_normalize_region`: partial overlap still clamped, fully-outside or inverted (`right<=left` after clamp) raises `ValueError` (already the len!=4 contract) — ensure `capture_screen` converts to error dict.
- [ ] **Step 4: Run** targeted → PASS (update tests asserting clamp-to-edge success).
- [ ] **Step 5: Commit** `fix: vision clicks/regions outside the screen are rejected, not clamped`

### Task 22: ThoughtPool preserves context_hash/thought (TODO 22)

**Files:** Modify `src/autonomy/response_pool.py:160-180` (`add_items`); Test: `tests/test_response_pool.py` (extend)

- [ ] **Step 1: Test** — `add_items([{"type":"idle_thought","dialogue":"x","context_hash":"stale-hash","thought":"t"}])` then draw with different current hash → item expired/not returned (existing spatial-TTL semantics).
- [ ] **Step 2: Run** → FAIL (hash dropped, item returned).
- [ ] **Step 3: Implement** copy `context_hash` and `thought` keys through the tagged dict in `add_items`.
- [ ] **Step 4: Run** targeted → PASS.
- [ ] **Step 5: Commit** `fix: thought pool keeps context_hash so stale items expire`

### Task 23: TTS stop safety + real pitch shift (TODO 23)

**Files:** Modify `src/system/tts_worker.py:111-117,191-196,238-263`; Test: `tests/test_tts_worker.py` (extend)

- [ ] **Step 1: Test** — `_apply_pitch_filter_wave` on generated wav with `_pitch=1.5` → returned rate `== int(orig*1.5)`; `stop()` while loop running (loop.is_running() True) does not raise and does not close a running loop.
- [ ] **Step 2: Run** → FAIL (orig rate returned; RuntimeError on close).
- [ ] **Step 3: Implement** wave path returns `pitched_rate`; pydub path returns new rate without resetting to orig; `stop()`: close loop only if `not loop.is_running()`.
- [ ] **Step 4: Run** targeted → PASS.
- [ ] **Step 5: Commit** `fix: TTS pitch shift actually shifts; stop() never closes a running loop`

### Task 24: Fast-path alias collision — exact pass first, user_ wins (TODO 24)

**Files:** Modify `src/llm/interactive_fast_path.py:82-104`; Test: `tests/test_interactive_fast_path.py` (extend)

- [ ] **Step 1: Test** — memory `{pet_name: "Kenny", user_name: "Rohan"}` (pet first): `"What is my name?"` → Rohan; `"What is the pet name?"` → Kenny.
- [ ] **Step 2: Run** → FAIL (dict order decides).
- [ ] **Step 3: Implement** two passes in `_memory_result`: pass 1 exact-key + full-parts aliases; pass 2 stripped aliases with `user_`-prefixed keys winning, ambiguous non-user matches → skip key. (Cached results ignore `_generation` — also store generation in `FastPathResult` lookup: regenerate when `cached` generation != current; simplest: clear cache in `resolve` when generation changed since store — store `(generation, result)` internally. Keep dataclass unchanged, internal dict value becomes tuple.)
- [ ] **Step 4: Run** targeted → PASS.
- [ ] **Step 5: Commit** `fix: fast-path name lookup prefers the user; cache respects generation`

### Task 25: MCP server reads host/port from config (TODO 25)

**Files:** Modify `src/mcp_server.py:168-197`; Test: `tests/test_mcp_server.py` (extend)

**Interfaces:** `MCPServerThread.run()` resolves `(host, port)` via `src.config.config_get("mcp.host")` / `config_get("mcp.port")` with `127.0.0.1`/`4097` fallbacks; used for both `FastMCP(...)` and uvicorn `Config`.

- [ ] **Step 1: Test** — monkeypatch `config_get` to return `("127.0.0.1", 4197)` → captured uvicorn Config port == 4197 (capture via stubbed `uvicorn.Server`).
- [ ] **Step 2: Run** → FAIL (4097 hardcoded).
- [ ] **Step 3: Implement** per Interfaces; `_create_fastmcp_app(server_thread)` gains optional `host=`/`port=` params defaulting to current constants (existing tests unaffected).
- [ ] **Step 4: Run** targeted → PASS.
- [ ] **Step 5: Commit** `fix: MCP server binds configured host/port instead of hardcoded 4097`

### Task 26: Settings — clearing API key deletes credential; voices load async (TODO 26)

**Files:** Modify `src/config.py:57-86,660-696`, `src/ui/settings_dialog.py:124-136,390-399`; Test: `tests/test_config_cache.py` or `tests/test_config.py` (existing names — extend), `tests/test_settings_dialog.py` if present

**Interfaces:** Produces `_delete_credential(target: str) -> None` (win32cred `CredDelete`, silent on missing). In `save_config`, when snapshot secret value is `""` and a credential exists → delete it. SettingsDialog gains `_voices_fetched = pyqtSignal(list)`; combo starts with Guy entry, rest populated on signal (background thread builds list via existing `_get_voices` body, engine `del`eted after read).

- [ ] **Step 1: Test** — monkeypatch `_credential_manager_value`→"old", `_delete_credential` recorder: `save_config` with `llm.api_key=""` → delete called once; with non-empty differing value → `_store_credential` called (existing behavior).
- [ ] **Step 2: Run** → FAIL (no delete).
- [ ] **Step 3: Implement** per Interfaces.
- [ ] **Step 4: Run** targeted config/settings tests → PASS.
- [ ] **Step 5: Commit** `fix: clearing the API key in Settings actually deletes the stored credential`

### Task 27: get_diary limit clamped (TODO 27)

**Files:** Modify `src/mcp_server.py:573-582`; Test: `tests/test_mcp_server.py` (extend)

- [ ] **Step 1: Test** — fake diary store with 10 entries: limit 0 → "No diary entries." or empty recent list (pick empty); limit −5 → same as 0; limit 3 → last 3.
- [ ] **Step 2: Run** → FAIL (0 → all 10).
- [ ] **Step 3: Implement** `limit = max(0, min(int(limit or 0), 200))`; `recent = entries[-limit:] if limit else []`.
- [ ] **Step 4: Run** targeted → PASS.
- [ ] **Step 5: Commit** `fix: get_diary limit 0/negative no longer returns everything`

### Task 28: APM deques hold a full minute at any realistic rate (TODO 28)

**Files:** Modify `src/system/apm_worker.py:24-26`; Test: `tests/test_apm_worker.py` (check name/extend)

- [ ] **Step 1: Test** — record 1500 key events within window (monkeypatch `time.monotonic` fixed) → `keystrokes_per_minute` reflects >600 (scale: count/(window/60)).
- [ ] **Step 2: Run** → FAIL (capped at 600-equivalent).
- [ ] **Step 3: Implement** `maxlen=APM_WINDOW_SECONDS * 60` for all three deques.
- [ ] **Step 4: Run** targeted + **full suite** `py -m pytest tests/ -v` → PASS and <50s. Flip remaining TODO boxes; append result to `memory/project-dev-memory.md`.
- [ ] **Step 5: Commit** `fix: APM counters no longer saturate at 600/min`

## Self-Review (done at write time)

- Spec coverage: TODO items 1–28 ↔ Tasks 1–28 one-to-one; "checked sound" list needs no task.
- Review Focus items map to Tasks 2, 3, 1, 5, 9/19 tests.
- Type consistency: `_parse_response` wrappers preserved (Task 19); `config_get` keys `mcp.host`/`mcp.port` match `FLAT_TO_NESTED` (`src/config.py:270-271`); `_prompt_typing` defined Task 2, used only there.
- Known NOT-RUN at plan end: packaged rebuild/smoke (Task 16, attempted, recorded), GitHub CI first run (Task 20), live GUI/TTS hardware.
