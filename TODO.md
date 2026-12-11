# TODO — Audit Backlog

Source: full-repo audit 2026-12-11 (read-only, ponytail-audit). Work these after the current goal. Numbering matches the audit report so items can be referenced by number ("fix 2 and 5").

## Resolution 2026-12-11 — branch task-15-todo-fixes (SDD, 16 tasks, each independently reviewed)

All items below implemented on this branch (task-15-todo-fixes) and landed via its squash PR. Partials were scoped to their verified remainders (see progress ledger in git history): item 3 escaping added to all builders (helpers pre-existed unused); item 7 ordering/diary gaps closed (crash flush pre-existed); item 11 OTEL/deps removed, live helpers kept; item 13 only the 5 unreferenced scripts deleted (build.ps1 + kernel-metadata.json kept per R5); item 14c only the 3 leaking TTS paths fixed (playback already cleaned). Deferred minors from per-task reviews are recorded in the SDD ledger.

## Must fix

- [x] **0. Settings dialog does not open** — **RESOLVED 2026-12-11**
  Root cause was the pre-PR44 `current_mode()` TypeError (the property was called as a method in `_open_settings`, crashing Settings on open; fixed in PR #44, commit `90e93cc`). Verified live afterwards: the post-fix instance logged `Capability settings updated by user` at 11:07:51 (`logs/daemon_2026-12-11_11-05-52.log:197`) — Settings opened and saved. No code change needed here; kept as the record.
- [x] **1. Brain file saves can corrupt or lose data** (`src/brain_store.py:55-75`, `src/write_coalescer.py:50-66`)
  No lock; shared `.tmp` name across threads; old file moved to `.bak` before new write lands; save errors swallowed while dirty flag clears anyway. Fix: per-instance lock, snapshot under lock, unique tmp, fsync, replace main then copy to `.bak`, clear dirty only on verified save.
- [x] **2. MCP server unauthenticated; mutating tools ungated** (`src/mcp_server.py:169-172,432`)
  Loopback only, no token/origin check. `set_log_level` and `set_reminder` not in consent map; `_is_tool_allowed` fails open when config is None. Fix: gate both tools, default-deny when config missing; consider per-boot bearer token.
- [x] **3. Prompt injection via unescaped screen/typing/memory text** (`src/llm/context_manager.py:65-67,117-133,156-161,199-203`)
  Raw user/screen/memory text interpolated into prompts. Fix: escape + truncate all dynamic fields via existing helpers; strip newlines from fact keys/values.
- [x] **4. Path checks escape via sibling prefix / junctions** (`src/utils/security.py:10-25`, `src/mcp_server.py:84-89`)
  `startswith(root)` without separator boundary; MCP path check never resolves symlinks. Fix: `commonpath == root` on resolved paths in both helpers.
- [x] **5. Daemon kills whatever owns port 4096 at boot** (`src/opencode_serve_manager.py:111-139`)
  Force-kills the listening PID without verifying it is opencode. Fix: verify image name is opencode before killing, or only kill tracked `_SERVE_PID`.
- [x] **6. `query_memory` type=history always errors** (`src/mcp_server.py:661-667`)
  Calls `backend.get_entries()` which `History` doesn't define; keyword filter also uses wrong key. Fix: use `get_all()` and map `user_input`/`daemon_response` to content.
- [x] **7. Shutdown flush ordering; diary not saved at exit** (`src/ui/pet_window.py:929-1002`, `daemon.py:367-388`)
  Workers abort after flush (can mutate after), finally block saves memory/history but not diary, crash hook doesn't flush despite README. Fix: stop workers first, flush last, add diary save in finally, flush in crash hook.

## Should fix

- [x] **8. Shared-state races** (`src/brain_store.py:9-18`, `src/history.py`, `src/memory.py:54`, `src/config.py`)
  Singleton keyed by raw path string (two spellings = two instances, one file); History/Diary unlocked; `config_get` unlocked vs clear/rebuild window. Fix: lock + resolved-path key; lock mutations; update config keys in place.
- [x] **9. Dead dialogs file + History compat layer** (`src/system_dialogs.json`, `src/history.py:92-166`)
  Nothing loads the JSON (seeds hardcoded in `response_manager.py:36-80`); `_turns/add/get/set/query/all_entries` are tests-only. Fix: delete file + compat block (keep `count()`), repoint tests.
- [x] **10. Fifteen legacy wrapper modules are tests-only** (`src/pet_window.py` et al., ~140 lines)
  Only 3 of 18 root re-export wrappers have production importers. Fix: delete the 15, repoint tests to `src.ui.*`/`src.system.*`/`src.llm.*`/`src.autonomy.*`.
- [x] **11. Observability dead weight** (`src/observability.py` OTEL block + test-only helpers; `requirements.txt`)
  Tracing never enabled in production; `aiohttp` imported nowhere; OTEL packages unused at runtime. Fix: delete OTEL block + unused helpers (`record_emotion_shift`, `update_*` with no prod callers), drop `aiohttp` + 4× `opentelemetry-*` deps.
- [x] **12. Legacy braced paths + v1 migration** — **DONE in task-8** (paths formatted, data copied to `daemon_brain_kenny.json`, migration code + legacy files deleted after restart proof). Kept here as the record.
- [x] **13. Repo-root clutter** (`analyze_entries.py`, `make_alpaca*.py`, `check_*.py`, `test_output*.txt`, `kernel-metadata.json`, `build.ps1`)
  Tracked one-offs and duplicate build script. Fix: move to `scripts/` or delete; gitignore generated `thoughts*.json` names (LLM keeps recreating them in cwd).
- [x] **14. Unguarded regex + unbounded actions** (`src/mcp_server.py:716-718,1030-1056`; `src/system/tts_worker.py` temp leaks)
  `search_codebase` compiles caller regex raw; blackmail captures never rotate; TTS temps leak on cancel/exception paths. Fix: `re.error` guard + caps, capture rotation, temp tracking with `finally` cleanup.

## Nice to have

- [x] **15. Chat command parsing edges** (`src/ui/pet_window.py:1834-1864`)
  `!forgetfully…` deletes a fact; `!remember : v` creates empty-key facts. Fix: regex word boundary + reject empty key/value.
- [x] **16. `read_file` cache serves stale content** (10s cache keyed by raw path, `src/mcp_server.py`)
  Fix: key by (path, mtime, size).
- [x] **17. Codebase AST map regenerated every boot** (`daemon.py` boot → `scripts/generate_ast_map.py`)
  Fix: skip when no source file is newer than the map.
- [x] **18. Inline-tools forwarding path dead by default** (`src/llm/opencode_worker.py` `_forward_tools`, `src/llm/mcp_client.py`)
  Config default off, key absent from template, opencode runs MCP tools itself. Fix: delete forwarding path; keep `MCPExecutionBudget` (used by Ollama worker) as the only shared piece.

## Not in this list (checked, sound)

- BrainStore tmp+replace+`.bak` fallback on corrupt main; `save_config` lock/snapshot/atomic (PR #41); consent default-deny when config present; loopback binds; argv-list subprocesses everywhere; diary dedup/compaction; ThoughtPool draw/prune bounds.
