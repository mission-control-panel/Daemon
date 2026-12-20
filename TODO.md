# TODO — Audit Backlog (2026-12-13)

Source: full-repo A–Z audit 2026-12-13 (`docs/audit-2026-12-13.md`; suite at audit time: 1100 passed, 2 skipped, 39.4s). Previous backlog (audit items 1–28) all resolved via PR #54 — kept in git history, not here. Numbering matches the audit report so items can be referenced ("fix 2 and 5"). Work in number order unless told otherwise.

## Must fix

- [x] **1. Force Sleep toggle doesn't keep the pet asleep** (`src/ui/pet_window.py:2391-2395`, `src/pet_fsm.py:150-154`) — `_forced_sleep` never reaches the FSM; next tick exits SLEEP→IDLE when idle <300s. Fix: `forced_sleep` in FSMContext + early SLEEP return; reset idle on uncheck. Test `_on_sleep_toggle`.
- [x] **2. Jump/dash/float accumulate offsets and fling the pet** (`src/ui/pet_window.py:3096-3116`) — `+=` per 33ms tick sums to ≈−617px (jump) / ≈+578px (dash). Fix: origin-relative absolute offsets. Test `_apply_action_positions`.
- [x] **3. Pet Size never reaches the painter; squash transforms dead** (`src/ui/pet_renderer.py:34,93`) — `ctx.scale` unused in drawing while hit-rects multiply by it; `_state_transform` early-returns for all 11 states. Fix: pet_scale-only ctx.scale into `painter.scale`, drop DPR from rects (reuse `_pet_width/_pet_height`), resurrect-or-delete squash blocks + plumbing.
- [x] **4. Packaged build silently ships incomplete** (`build.ps1`, `daemon.spec:4-7`, `.opencode/opencode.json:18-19`) — ffmpeg staging failure only warns and spec silently omits `bin/`; bundled config references `.opencode/plugins/graphify.js` not in spec datas. Fix: pin ffmpeg + SHA256 and throw on staging failure; assert `bin/ffmpeg.exe` in release.yml; bundle `.opencode/plugins` or drop the plugin line.
- [x] **5. Thought-log rotation can drop the reply being dispatched** (`src/ui/pet_window.py:3140-3158`) — text-mode `seek(25000)` + `readline()` raises `UnicodeDecodeError` (not caught `OSError`) mid-multibyte char. Fix: binary rotation (cut after first `\n`). Test with multibyte char at cut.
- [x] **6. Tagged releases bypass tests and smoke** (`.github/workflows/release.yml`, `tests.yml`) — test job never triggers on tags; `smoke_packed.ps1` in no workflow. Fix: test+smoke jobs in release.yml gated by `needs:`.
- [x] **7. MCP read tools ungated inside repo root** (`src/mcp_server.py:65,482-492,588-609,1118-1129`) — `.json` reads + memory/diary tools have no consent check; prompt injection via screen text can reach config/brain files in source layout. Fix: deny config/brain/diary paths by name; memory reads behind default-false consent. (Live JSON currently key-free — defense in depth.)
- [x] **8. MCP negative limit dumps store; git subprocesses unbounded** (`src/mcp_server.py:761,709-726`) — clamp `limit` to [0,50], cap `get_memory`, `timeout=10` on git calls. Tests for negative limit + timeout.
- [x] **9. UIA element walk unbounded** (`src/system/uia_navigator.py:258-283,352-377`) — iterative walk with ~5,000-node / ~12-depth budget; patterns only for matched element; catch `RecursionError` class. Test with deep fake tree.
- [x] **10. Config save not crash-safe** (`src/config.py:701-704`) — fixed tmp name, no fsync, no `.bak`, load has no fallback. Reuse `persistence.py` atomic-write + `.bak` fallback on decode error.
- [x] **11. Coalescer flush writes whole brain up to 3×** (`src/write_coalescer.py:52-86`) — shared BrainStore saved once per flush after in-memory diary migrate/prune.
- [x] **12. SSE streaming dies on >1s gaps; non-ASCII mojibake** (`src/llm/opencode_worker.py:411`, `src/llm/__init__.py:39,50`) — read timeout `(2,30)`; replace `unicode_escape` decode with `json.loads` fallback. Tests with fake slow stream + `café ☕`.
- [x] **13. MCP schema failure cached forever** (`src/llm/mcp_client.py:234-267`) — timestamp empty cache, retry after ~30s; update the pinning test.
- [x] **14. Installer reuses stale exe** (`installer/build-installer.ps1:7-11`) — always run `build.ps1` (drop Test-Path guard); strengthen test beyond substring.
- [x] **15. PERIMETER never transitions to SLEEP** (`src/pet_fsm.py:144-154`) — sleep check before perimeter-stay return. FSM test: PERIMETER + idle≥300 → SLEEP.
- [x] **16. Wipe-memory leaves RAG/fast-path serving wiped facts** (`pet_window.py` `_on_wipe_memory`) — call `_refresh_rag_records()` after clears; extend wipe test to assert absence.
- [x] **17. Health check runs once 3s after boot** (`pet_window.py:412-416`) — repeat every 10s, probe timeout ~0.5s (off UI thread ideally).
- [x] **18. Ghost-summary failure = 15s invisible hang on quit** (`pet_window.py` `_force_quit_app`/`_trigger_ghost_summarization`) — connect `error_occurred` to completion path.
- [x] **19. Behavior tick UIA read every 1s while idle** (`src/autonomy/behavior_controller.py:299,394-405,578,630,694-700`) — pass fetched window title through; gate signature recompute behind 30s cooldown.
- [x] **20. Typing buffer not cleared on window switch** (`src/system/typing_buffer.py:67-96`) — clear when foreground hwnd changes (residual after IDE-mode prompt gate). Test window-switch clear.

## Must fix — Security audit items (2026-07-10)

Verified against current code 2026-12-19 — most already fixed (folded into the tiered-consent rework):

- [x] **H1. MCP consent bypass for OS-control / screen-read tools** — handlers now pass tool names (`get_screen_context`, `get_browser_context`, `execute_os_action`) to `_is_tool_allowed`, not consent-key strings. Fixed (verified 2026-12-19).
- [x] **H2. The three tools aren't in CONSENT_TOOL_MAP at all** — `execute_os_action` and `get_browser_context` are now in `CONSENT_TOOL_MAP`; `get_screen_context` is deliberately gated via `FEATURE_TOOL_MAP` (`desktop_interaction`), not consent. Fixed (verified 2026-12-19).
- [x] **H3. `_set_gcd()` AttributeError soft-locks the pet** — `_trigger_code_review_roast` now sets `self._gcd_expiry_timestamp = time.time() + 8.0` directly. Fixed (verified 2026-12-19).
- [x] **H4. Consent config ignored until Settings dialog is opened** — MCP server setup assigns `_config = self._config.get("consent", {})` at construction, not only in Settings save path. Fixed (verified 2026-12-19).

## Should fix

(M-items re-verified 2026-12-19; M-items marked done are verified against current code.)

- [x] **M1. `set_log_level` ROOT-logger mutation** — now `logging.getLogger("src").setLevel(...)` (namespaced); covered by `test_scopes_to_app_namespace_not_root`. Fixed.
- [ ] **M2. Reminder handlers block the MCP SSE thread** (`src/mcp_server.py`) — `_handle_reminder_request` still does `data["future"].result(timeout=2.0)`; blocks the SSE thread up to 2s per call. Fix: async callback / `QMetaObject.invokeMethod` queued connection. OPEN.
- [ ] **M3. `abort()` can't interrupt an in-flight HTTP POST** (`src/llm/opencode_worker.py`) — partially addressed: `abort()` now closes the tracked stream response. Verify remaining blocking POST path before closing. PARTIALLY ADDRESSED.
- [x] **M4. `tick()` re-raise crashing the behavior loop** — `behavior_controller.tick` now logs and returns instead of re-raising. Fixed (verified 2026-12-19).
- [x] **M5. Roasts bypass the 15s global debounce** — both `_trigger_screen_time_roast` and `_trigger_code_review_roast` now set `_last_autonomous_fire_time`. Fixed (verified 2026-12-19).
- [x] **M6. `config_get` defaults + unknown-file path** — `load_unknown_file` no longer exists; `config_get` takes an explicit `default=None`. Stale audit item. Fixed/moot (verified 2026-12-19).
- [x] **M7. Ghost-summary shutdown race** — `_finalize_quit` is double-call-guarded (`_quit_finalized`) and stops the in-flight summary worker. Fixed (verified 2026-12-19).
- [x] **M8. `get_diary` limit ignored** — handler now clamps `limit` to [0, 200]; tool schema no longer promises 1000. Fixed (verified 2026-12-19).

## Smaller leftovers

- [ ] Diary dedup O(n·L) under `brain.lock` + no content cap (`diary_store.py`) — cap length, snapshot dedup outside lock.
- [ ] TTS queue unbounded + ffmpeg no timeout + `SND_SYNC` uninterruptible (`tts_worker.py`) — `maxsize=3` drop-oldest, `timeout=30`.
- [ ] Screen-hash shared by behavior tick + MCP tool (`screen_reader.py`) — separate per-consumer hashes or atomic tuple cache.
- [ ] Auto-updater hardening (`auto_updater.py`) — pin asset-name prefix, size cap, verify release `digest` when present, wrap payload parsing fail-soft.
- [ ] 30fps full-screen repaint + per-paint bubble rewrap + critical-rate tick logging (`pet_window.py`, `pet_renderer.py`) — partial `update(rect)`, wrap cache, log-once-per-second.
- [ ] Delete dead dependency `pydub` (import fails on Python 3.14, verified) + test-only surfaces (`EmotionAnimator.get_transform` stub, XML builders, Ollama no-op helpers) with their tests.
- [ ] Delete dead fixture `mock_background_workers`; wire or delete orphan `scripts/test_secret_*.py`; drop/apply unused `slow`/`unit` markers.
- [ ] `git rm --cached data/daemon_config.json` (tracked despite gitignore; conftest restore-fixture exists because of it).
- [ ] README regeneration pass (file map/counts/deps drift: "1190 lines" vs 3454, unused `openai`, stray rows in fences).
- [ ] Split `pet_window.py` (3,454 lines) by job when next touched — no big-bang refactor.

## Upgrades / features (separate approval)

- **U1.** `mcp` 2.x spike: migrate off pinned `<2.0.0` + monkeypatched `sse_app()` Host guard (`mcp_server.py:234-261`), gated by MCP test suite + live Host probe.
- **U2.** Multi-monitor roaming: window sized to union of screens, refreshed on `screensChanged`.
- **U3.** Installer/release completeness: Inno PATH check for `opencode` CLI prerequisite; attach installer `.exe` as release asset (updater already prefers `.exe`).

## Not in this list (checked, sound)

Lock ordering Memory/History/DiaryStore vs BrainStore; atomic persistence pattern in `persistence.py`/`brain_store.py`; loopback binds + Host guard; consent default-deny for intrusive tools; async probes in Settings; 1100 tests green in 39.4s at audit time; packaged smoke PASS on current build.