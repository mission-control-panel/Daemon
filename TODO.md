# TODO — Audit Backlog

Source: second full-repo audit 2026-12-11 (read-only, ponytail-audit; suite re-verified same day: 1022 passed, 2 skipped, 38.5s). Numbering matches that report so items can be referenced by number ("fix 2 and 5"). Work in number order unless told otherwise.

Previous backlog (items 0–18) all resolved and landed via PR #51/#52/#53 — kept out of this file; see git history / `memory/project-dev-memory.md`.

## Must fix

- [x] **1. Busy pet drops your question; autonomy can stick on "thinking" forever** (`src/ui/pet_window.py:2805-2860, 1047-1055, 2937-2966`)
  Preempt aborts the old worker but never clears it in `LLMOrchestrator`, so `submit()` returns `None` and the user prompt is lost (bubble "..." 60s). Same flag: coding-scan error handler only logs (`_autonomous_query_pending` stays true forever, blocking all scans/autonomy); deferred trigger discarded for APM>80 also never clears it. Fix: `submit(preempt=True)` owns cancellation; set pending only on real start; clear on error + deferred-discard/SLEEP paths.
- [x] **2. Everything typed — passwords included — goes to the cloud LLM** (`src/system/typing_buffer.py:67-95`, `src/ui/pet_window.py:1934-1944, 3146-3156`)
  Global key capture from every window; last 300 chars attached to chat/autonomous prompts with no password-field or app exclusion. Type a banking password, chat within 60s → secret leaves the machine. Fix: attach typing only for editor/IDE foreground (or drop `typing_content` by default); redact secret-shaped text.
- [x] **3. MCP server trusts any caller, incl. DNS-rebinding websites** (`src/mcp_server.py:168-214, 551-666`)
  Loopback bind but no Host/Origin/auth check (grep: zero). A rebound visited site can call ungated tools (`read_file`, `get_memory`, `get_diary`, `query_memory`, `get_recent_git_diff`, `get_activity_metrics`, …) and any consent-gated tool the user enabled. Fix: reject requests whose Host is not `127.0.0.1:4097`/`localhost:4097` in the FastMCP app.
- [x] **4. Emotions run backwards: LLM sets them, pet's engine ignored** (`src/ui/pet_window.py:2563-2569`, `src/llm/context_manager.py:197,240`, `src/autonomy/behavior_controller.py:70`)
  `BehaviorController` computes emotions and publishes an event with no production subscriber; its `_animator` is never used. Meanwhile `_dispatch_structured` applies LLM `visual_state` directly via `set_emotion` — breaks the system-driven-only invariant (prompts even ask for `visual_state`). Fix: call `animator.set_emotion` on change inside the behavior tick; delete `visual_state` handling + prompt fields (keep `action`).
- [x] **5. Two save paths can erase data in a crash gap; `.bak` never read** (`src/persistence.py:13-42`, `src/autonomy/response_manager.py:144-165`)
  Both move main→`.bak` before writing tmp; crash/disk-full between leaves no main file and loaders never fall back to `.bak` (mood/screen-time reset, pool empty). `BrainStore.save()` (`src/brain_store.py:129-166`) already does it right. Fix: tmp+fsync → replace main → copy `.bak`; load falls back to `.bak`.
- [x] **6. Memory cap deletes the newest fact** (`src/memory.py:68-76`)
  Eviction is `sorted(keys)[:overflow]` (alphabetical), not age. Verified: newest key `aaa_newest_key` deleted instantly at cap while oldest `zz_oldest` survived. Fix: evict `list(self._facts)[:overflow]` (insertion order).
- [x] **7. MCP file tools ignore their own limits** (`src/mcp_server.py:1107-1186`)
  `read_file` 500-line cap bypassed when `end_line` given (verified: 3,375 lines returned; cap only appends a note). `search_codebase`: raw caller regex, walks all `src/`+`tests/`, no result cap/timeout — `(a+)+$`-style pattern hangs the MCP thread. Fix: clamp slice to 500 lines; cap results (~200); literal term via `re.escape`.
- [x] **8. Ollama retry crashes with IndexError instead of retrying** (`src/llm/ollama_worker.py:97-124`)
  Retry writes `messages[1] = …` but no-tools path leaves `messages` at length 1. Verified live: garbage `"..."` reply → error signal `"IndexError"`, second chat never sent. Fix: `messages.append(...)` (or replace `messages[-1]`); add the reproducing stub test.

## Should fix

- [x] **9. LLM reply with wrong JSON types crashes the UI slot** (`src/ui/pet_window.py:2498-2572`, `src/llm/opencode_worker.py:518-636`, `src/llm/response_contract.py:11-45`)
  OpenCode parser returns raw dicts; dispatch does `len(dialogue)` / `action in …` unchecked (`{"dialogue":123}`, `{"action":["jump"]}` → TypeError, verified). `response_contract` is prod-dead and also rejects legit `thought` field. Fix: type-coerce/drop at dispatch entry; wire or delete the contract.
- [x] **10. Prompt cache serves stale name/facts** (`src/llm/context_manager.py:107-114, 161-203`)
  Cache key excludes memory content; user-trigger idle is always 0.0, so same question + empty typing hits forever. Verified: nickname Alice→Bob still prompts "Alice". Tests mask it by clearing `_cached_prompt` manually. Fix: include persona-facts hash in key, or delete cache.
- [x] **11. Dead Ollama serve respawns every 5s forever** (`src/llm/ollama_manager.py:187-223`)
  `_start_health_check` resets `_retries=0` on every spawn, defeating the `<3` cap in `_retry_or_error`; old QTimer/`_process` never stopped on respawn; no stopping guard on queued `finished`. Case: serve exits instantly (port busy) → infinite spawn loop. Fix: reset retries only on ready; stop prior timer/process; guard finish handler when stopping.
- [x] **12. Memory search ranks by word position; zero-score records admitted** (`src/memory/embedding_engine.py:78-87`, `src/memory/rag_retriever.py:21,54-58`)
  Hash embedding uses `f"{index}:{word}"` — same word, different position, unrelated bucket (verified: reordered query 0.316→0.119). `min_score=0.0` admits noise/ties into prompts. Fix: hash word only; pass a real `min_score` at `PetWindow` construction.
- [x] **13. Screen context: wrong UIA pattern constant + cache keyed by time, not window** (`src/system/screen_reader.py:69,151,164,220-296`)
  Requests pattern `10018` (LegacyIAccessible) instead of Value `10002` (see `uia_navigator.py:17`) → browser URL/value text never fires. 5s cache has no window key and caches `""`, masking the WM_GETTEXT fallback and mixing old-window text with new-window URL. Fix: `10002` ×3; key cache by `(hwnd, title)`; don't cache `""`.
- [x] **14. Tick handlers re-raise — one transient error repeats every tick** (`src/ui/pet_window.py:643-645, 1544-1546, 2648-2652`)
  `_master_tick`, `_tick`, autonomous handler `raise` after logging critical. QTimer keeps firing (33ms/1s) → crash-hook flush + exception storm, autonomy dead until restart. (Old audit M4, still unfixed.) Fix: delete the three `raise`s; log and return.
- [x] **15. Stored text has no size caps; bool accepted as int** (`src/brain_schema.py:95-151`, `src/memory.py:68-76`, `src/ui/pet_window.py:2570,3308-3320`)
  Verified: `brain_update` accepts 500×5000-char list (~2.5 MB, rewritten every flush) and `True` for `screen_time_warn_sec` (bool is int subclass → stored `"True"`, breaks warn compare at `pet_window.py:667`). Pasted user text also stored verbatim in history. Fix: cap str ≤1500, list ≤20×200 in `apply_brain_update`/`remember`; reject bool for int/float.
- [x] **16. Packaged exe boots without persona/tools/plugins** (`daemon.spec:8`, `src/opencode_serve_manager.py:281-290`, `src/plugin_manager.py:59-61`)
  Spec datas = `assets/` + `src/` + `brain_schema.json` only. Serve spawn inherits launch cwd; from a shortcut it never finds `.opencode/opencode.json` (daemon_fsm MCP :4097) or `skills/kenny/SKILL.md`; plugins fall back to `cwd/plugins`. Smoke test proved boot+health only. Fix: bundle `.opencode/opencode.json`, `.opencode/skills`, `plugins/`; spawn serve with bundled-root cwd.
- [x] **17. LSP / FS-watcher / IDE bridge built and tested, never wired** (`src/mcp_server.py:920-948`, `extensions/vscode-daemon/extension.js:8`)
  Whole-tree grep: `LSPClient(`, `WorkspaceFileWatcher(`, `IDEBridge(` instantiated only in tests; `_lsp_client` never assigned → LSP tools always "not configured"; VS Code extension connects to :4098 where nobody listens. Fix: wire all three at boot under feature flags, or delete modules + extension + tools + tests.
- [x] **18. Logs grow forever; secret scrubber misses common shapes** (`src/logging_setup.py:15-24`, `src/log_context.py:47-56,126-132`)
  Cleanup matches `*.log` only; RotatingFileHandler backups (`.log.1`–`.5`, ~60 MB/boot set) never match → unbounded `logs/` despite 7-day cleanup. Redactor misses bare `token=…` and `Authorization: Token …` (regex covers `bearer|basic` + named keys only). Fix: match `daemon_*.log*` by base-timestamp age; widen `_SENSITIVE_VALUE`.

## Nice to have

- [x] **19. Dead + duplicated worker plumbing** (`src/ui/pet_window.py:2460-2486, 1973-1986`, `src/llm/opencode_worker.py:518-636` vs `src/llm/ollama_worker.py:393-488`, `src/autonomy/behavior_controller.py:245-281`)
  Zero production callers (grep): `_dispatch_multiplexed` (body also references undefined `timing`/`is_autonomous` → NameError if called), `_on_opencode_result` (reads never-set `_user_input`). Two near-copy 5-strategy parsers with different fallback policy. Engagement backoff `_current_interval` multiplied per silent output but read only by a test-only property — tick uses constants. Fix: delete dead handlers; one shared parser (contract fixed to keep `thought`); delete or wire backoff.
- [x] **20. Fresh clone can't run tests; CI never runs them** (`pytest.ini:18-21`, `requirements.txt:50-51`, `.github/workflows/governance.yml:21-33`)
  `--timeout=30` needs `pytest-timeout` (present locally 2.4.0, undeclared) → clean-venv pytest dies on unrecognized args. CI runs only governance policy tests + secret scan. Fix: add `pytest-timeout` to requirements; add Windows CI job (`QT_QPA_PLATFORM=offscreen`, full suite).

## Smaller (audit leftovers, approved 2026-12-11)

- [x] **21. Vision click silently clamps to screen edge/corner** (`src/system/vision_controller.py:145-146,209-213`)
  Out-of-bounds/inverted input clamped to 1px edge and reported `success:true`; hallucinated `99999,-500` can click a corner control. `dpi_scale` hardcoded 1.0. Fix: reject out-of-bounds/inverted; report success only when click landed as asked.
- [x] **22. ThoughtPool strips `context_hash`, killing stale-context expiry** (`src/autonomy/response_pool.py:168-175,84-95`)
  `add_items` rebuilds dicts without `context_hash`/`thought`, so spatial TTL never fires for refill items. Tests inject `_items` directly, masking ingest. Fix: preserve both fields; add_items→draw stale test.
- [x] **23. TTS stop/cancel unreliable; fallback pitch is identity** (`src/system/tts_worker.py:111-117,238-263,274-281`)
  Loop closed from main thread during `run_until_complete`; `winsound SND_SYNC` ignores mute/cancel until utterance ends; `_apply_pitch_filter_wave` returns `orig_rate`. Fix: close loop on worker thread; pollable playback honoring cancel; return pitched rate.
- [x] **24. Fast-path name alias collision can answer with the pet's name** (`src/llm/interactive_fast_path.py:82-95,56-60`)
  Stripping `{user,pet,mission}` aliases `pet_name`/`user_name` both to `{name}`; dict order decides. `_generation` written but never checked — invalidation depends on callers remembering `invalidate()`. Fix: exact-key pass before alias pass; drop `pet` strip.
- [x] **25. MCP host/port config ignored — hardcoded 4097** (`src/mcp_server.py:182-214`)
  Both FastMCP app and uvicorn Config hardcode `127.0.0.1:4097` despite `mcp.host`/`mcp.port` config (client at `src/llm/mcp_client.py:257-261` does read config; daemon probe also hardcodes). Changing port silently breaks Ollama-tool and serve discovery. Fix: read config in `MCPServerThread.run()` (one source).
- [x] **26. Settings cannot clear a saved API key; voice list blocks UI thread** (`src/ui/settings_dialog.py:390-399`, `src/config.py:57-60`)
  Clearing the key field stores nothing (`_store_credential` no-ops on empty) and the Credential Manager copy resurrects it next boot. `_get_voices()` calls `pyttsx3.init()` synchronously in dialog construction. Fix: delete credential on empty save; load voices lazily/async with a cached engine.
- [x] **27. `get_diary` limit 0/negative returns wrong slice** (`src/mcp_server.py:573-590`)
  `entries[-limit:]`: limit 0 → all entries, limit −5 → drops first 5. Fix: clamp `limit = max(0, min(limit, 200))` and slice `entries[-limit:] if limit else []`.
- [x] **28. APM saturates at 600/min; snapshot can spuriously read 0** (`src/system/apm_worker.py:24-26,35-42,90-92`)
  Deques `maxlen = 60s×10` cap counted APM at 600 regardless of actual rate; `_per_minute` returns 0 on concurrent-mutation RuntimeError. Fix: per-second bucket ring (60 counters) under lock, or raise maxlen ~1800.

## Not in this list (checked, sound)

- BrainStore tmp+fsync+replace+`.bak` order (the model for item 5); config save lock/snapshot/atomic; consent default-deny when config present; loopback binds; argv-list subprocesses; serve-kill image verification (`opencode.exe` exact); prompt escaping in builders; diary dedup/compaction; ThoughtPool draw/prune bounds; full suite green in 38.5s (< 50s gate).
