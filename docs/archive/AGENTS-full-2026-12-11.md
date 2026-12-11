# Current GitHub Chief/Worker development governance ΓÇö Daemon (2026-11-09)

> **Workflow precedence:** This GitHub development-issue tracking and agent-routing section supersedes conflicting earlier *development workflow* instructions below. **Product architecture, safety, testing, provider/creative workflows, source files and project-specific approvals remain fully binding.** Preserve Windows PyQt desktop companion, Graphify, existing skill definitions, memory/project-dev-memory.md, safety and test rules. Internal product Opencode workers are unrelated to GitHub development dispatch.

- GitHub repository Issues plus an authorized GitHub Projects v2 board are intended as the live development task queue. **Project membership/Status/Priority are NOT VERIFIED or configured by this PR**; never infer `Ready`, `In Progress` or `Done` from Issue labels or a migrated file.
- Primary issue route is exactly one of `chief` or `worker`; `human` can coexist only with `chief`. The non-routing `metadata-bootstrap` flag applies only to `worker` and allows **GitHub metadata setup only**, never product implementation.
- On first handoff Chief posts `GITHUB METADATA SETUP` with approved Project, fields, milestone/dependencies and verification status. If Chief cannot access Projects, use `METADATA BOOTSTRAP HANDOFF` to a separately owner-invoked Worker, then read-back and return to Chief before any separate `worker + Ready` implementation assignment.
- **No automatic AI agent dispatch:** no label/Project event, Actions workflow or issue comment triggers a Chief/Worker model. The human starts or schedules agents manually. These restrictions do not alter the product runtime's own internal worker behavior.
- The portable full protocol is `docs/GITHUB_AGENT_GOVERNANCE.md` and takes precedence over obsolete work-tracker/dispatcher instructions below; keep all other product-specific instructions intact.
- Default branch: `master`. Do not reconfigure repository settings, branch protections, credentials or live Projects in this code-only migration.

---

## Preserved Daemon project-specific agent instructions

# Daemon Desktop Pet ΓÇö Agent Instructions

**This file replaces CLAUDE.md and GEMINI.md.** Both AI agents use this single file.

---

## Agentic Development Defaults

- Start every new agent session in **Caveman Full** without waiting for user instruction.
- Use **Ponytail** as first-priority workflow when available in the current agent environment.
- These defaults apply to development tasks unless the user explicitly changes the mode or workflow.

---

## START HERE ΓÇö Project Dev Memory

**Before doing anything**, read `memory/project-dev-memory.md`. It has:
- What's already built (with commit hashes)
- What to do next
- Known pitfalls already encountered
- Recommendations from prior sessions

After completing any task, update `memory/project-dev-memory.md` with the task result.

---

## Codebase Exploration (Graphify)

**Before making cross-module changes** or when you need to understand architecture:
1. Run `graphify query "<question>"` to map dependencies and trace data flows
2. Use `graphify path "<A>" "<B>"` for relationship analysis
3. Use `graphify explain "<concept>"` for focused concept exploration
4. Fall back to `graphify-out/GRAPH_REPORT.md` only for broad architecture review

**Skip graphify only if** the task is about stale/incorrect graph output, or you explicitly know the answer. After modifying code, run `graphify update .` to keep the graph current.

---

## Project

Transparent always-on-top Windows desktop companion built with PyQt6. Named **Daemon**. Reacts to system activity (APM, active window, typing), provides floating interface to the `opencode` multi-agent CLI, and maintains persistent memory locally (fully offline ΓÇö no accounts, no cloud sync).

**Working directory:** `C:\Users\ponna\Project\Daemon`
**Git root:** `C:\Users\ponna\Project\Daemon`
**Python:** use `py` (not `python` or `python3`) ΓÇö Windows py launcher
**Tests:** `py -m pytest tests/ -v`
**Stack:** Python 3.14, PyQt6, pynput, ctypes (Win32), requests, comtypes, Pillow, pyttsx3
**Test count:** 919 passed, 2 skipped across 98 test files (per `memory/project-dev-memory.md`, 2026-12-11)

## Package Architecture (Phase 1 ΓÇö completed 2026-06-23)

Canonical package layout with strict boundary guards (enforced by `tests/test_package_layout.py`):

```
src/
Γö£ΓöÇΓöÇ system/       # OS-level: active_window, apm, click_through, screen_reader, tts, typing
Γöé   ΓööΓöÇΓöÇ fs_watcher, lsp_client, uia_navigator, vision_controller
Γö£ΓöÇΓöÇ llm/          # LLM integration: context_manager, opencode_worker, sessions
Γö£ΓöÇΓöÇ autonomy/     # Autonomous behavior: behavior_controller, response_manager, response_pool, reactions
Γö£ΓöÇΓöÇ ui/           # Visual layer: pet_window, pet_renderer, context_menu, dialogs
Γö£ΓöÇΓöÇ (root)        # Remaining modules (memory, history, fsm, events, etc.)
```

**Canonical import direction:** `ui ΓåÆ autonomy ΓåÆ {llm, system}`. No reverse imports.
- `system` must NOT import `ui` or `llm`
- `llm` must NOT import `ui`
- `autonomy` must NOT import `ui`
- `ui` is the topmost layer; it can import anything

**Stale wrappers:** Root-level modules that were moved into packages now re-export via lazy `__getattr__`. Prefer importing from the domain package (`src.ui.PetWindow`) over the legacy wrapper (`src.pet_window.PetWindow`) in new code.

---

## Testing Rules

1. **Never manually instantiate `PetWindow()` in tests:** `PetWindow` starts multiple `QTimer` instances and background workers. Manually instantiating it without proper teardown leads to massive Qt event loop pollution, socket binding errors (for `MCPServer`), and 15s+ hangs per test during garbage collection (`QObject::~QObject: Timers cannot be stopped from another thread`).
2. **Use the `safe_pet_window` fixture:** Always use the `safe_pet_window` fixture from `conftest.py` if you need a `PetWindow` instance. It automatically mocks UI dependencies and performs strict teardown of all timers.
3. **Use `mock_background_workers`:** For tests testing logic outside the background threads, always combine or rely on `mock_background_workers` to prevent real `FastMCP`, `APMWorker`, and `TTSWorker` threads from spinning up.
4. **Test Performance & Optimization:** Always prioritize writing fast tests and optimizing existing ones. Tests must clean up all their resources (timers, threads, network bindings) to avoid state leakage and teardown delays. The total suite runtime should remain under 50 seconds. Actively remove redundant tests and check coverage (`pytest --cov`) when modifying test files.

---

## Git Workflow (REQUIRED)

```
git checkout -b task-<N>-<slug>   # feature branch
# implement + commit on branch
git checkout master
git merge --squash task-<N>-<slug>
git commit -m "feat: ..."
git branch -D task-<N>-<slug>
```

Never commit directly to master. Never include AI assistant names in commit messages.

### Strict Pre-Commit Verification

Before every `git commit`, the following must be verified:

1. **Run the full test suite:** `py -m pytest tests/ -v`
2. **Verify runtime stays under 50 seconds:** Total test execution must remain under 50s (indicating clean Qt teardown with no zombie timers/threads). If it exceeds 50s, investigate component cleanup before committing.
3. **Resolve all failures locally:** No blind or speculative commits allowed. All test failures must be fixed and re-verified before staging.

---

## End-to-End Architecture

### Boot Sequence (`daemon.py ΓåÆ PetWindow.__init__`)

```
daemon.py main()
  Γö£ΓöÇ _ensure_ffmpeg_on_path()          # Finds WinGet ffmpeg, adds to PATH
  Γö£ΓöÇ load_config()                     # data/daemon_config.json ΓåÆ nested dict
  Γöé   ΓööΓöÇ setattr(constants, key, val)  # Patches constants module at runtime
  Γö£ΓöÇ argparse (--debug, --verbose, --no-opencode, --pet-id)
  Γö£ΓöÇ _acquire_lock(pet_id)             # PID-based single-instance guard
  Γö£ΓöÇ setup_logging(log_dir, debug, json_output)  # RotatingFileHandler, CorrelationIdDefault, structlog
  Γö£ΓöÇ init_observability()            # Prometheus metrics registry + DaemonMetrics
  Γö£ΓöÇ generate_codebase_map()         # AST ΓåÆ data/codebase_map.json
  Γö£ΓöÇ SetConsoleCtrlHandler()           # Win32 signal swallowing
  Γö£ΓöÇ ensure_opencode_serve_running()   # Kill-respawn opencode serve on :4096
  Γö£ΓöÇ load_state()                      # data/.daemon_state.json ΓåÆ {mood, interactions, ...}
  Γö£ΓöÇ QApplication()
  ΓööΓöÇ PetWindow(opencode_enabled, initial_state, pet_id)
      Γö£ΓöÇ _setup_window()               # Frameless | TopMost | Tool, full-screen
      Γö£ΓöÇ Config ΓåÆ _pet_scale, _pet_opacity, _pet_speed_multiplier, _chattiness
      Γö£ΓöÇ PetFSM + PetRenderer + EmotionAnimator
      Γö£ΓöÇ PetContextMenu (6 signals)
      Γö£ΓöÇ APMWorker.start()             # pynput keyboard+mouse ΓåÆ rolling 60s APM
      Γö£ΓöÇ TypingBuffer.start()          # pynput keystroke capture ΓåÆ 500-char ring buffer
      Γö£ΓöÇ TTSWorker.start()             # edge_tts ΓåÆ pydub pitch shift ΓåÆ winsound
      Γö£ΓöÇ FSMActionBridge + MCPServer    # JSON-RPC 2.0 on :4097
      Γö£ΓöÇ Memory + History + DiaryStore  # Local JSON stores with .bak recovery
      Γö£ΓöÇ WriteCoalescer.start()         # 8s QTimer for batched flushes
      Γö£ΓöÇ ContextManager + AutonomousResponseManager
      Γö£ΓöÇ _fsm_timer (33ms)  ΓåÆ _tick()          # Physics, animation, FSM
      Γö£ΓöÇ _behavior_timer (1s) ΓåÆ _master_tick()  # Autonomous behavior tree
      Γö£ΓöÇ _health_timer (10s) ΓåÆ health check     # opencode serve TCP check
      Γö£ΓöÇ QTimer.singleShot(500) ΓåÆ _on_boot_complete()  # seed local brain + refresh RAG
      ΓööΓöÇ MCPServer.start()
```

### Shutdown Sequence (`_force_quit_app`)

```
1.  _force_quit = True
2.  MCPServer.stop()
3.  Stop _fsm_timer + _behavior_timer
4.  ResponseManager.stop()
5.  WriteCoalescer.stop() + flush()
6.  Abort + quit all refill workers
7.  Abort + quit active opencode worker
8.  Close opencode session (HTTP DELETE)
9.  TypingBuffer.stop()
10. TTSWorker.stop()
11. APMWorker.stop()
12. Tray.hide()
13. ThoughtLogDialog.close()
14. _cleanup_uia() (COM cleanup)
15. QApplication.quit()

daemon.py finally block:
16. Release PID lock
17. Save history + memory locally
18. stop_opencode_serve()
19. save_state({mood, interactions, runtime_seconds, ...})
```

---

## Core Loop ΓÇö Two Timers

### _tick() ΓÇö 33ms (FSM_TICK_MS)
Physics, animation, FSM state machine, bubble countdown.

```
1. Bubble countdown ΓåÆ clear if expired, pop queue
2. Boredom countdown timer check
3. Build FSMContext from current state
4. PetFSM.update(dt_ms, ctx) ΓåÆ next PetState
5. Handle state transitions
6. _apply_physics() ΓÇö gravity, throw, ground detection
7. _tick_perimeter() ΓÇö counter-clockwise screen patrol
8. EmotionAnimator.update() ΓÇö particle/overlay updates
9. self.update() ΓåÆ triggers paintEvent ΓåÆ PetRenderer.render()
```

### _master_tick() ΓÇö 1000ms (BEHAVIOR_TICK_MS)
Autonomous behavior priority tree. The brain of the pet.

```
1. SLEEP guard ΓåÆ return if sleeping
2. Track window switches for WONDER emotion
3. Every EMOTION_TICK_SEC: _evaluate_emotion() ΓåÆ animator
4. Accumulate chat/joke timers
5. GCD gate ΓåÆ return if speech bubble active
6. Compute dynamic thresholds from chattiness

Priority tree:
  P1: APM > 80 ΓåÆ TOTAL SILENCE
  P2: Chat timer ΓëÑ threshold AND context changed ΓåÆ _trigger_chat()
  P3: Joke timer ΓëÑ threshold AND APM < 20 ΓåÆ _trigger_joke()
  P4: Idle ΓëÑ 60s AND APM == 0 ΓåÆ boredom with exp backoff ΓåÆ _trigger_boredom_fsm()
```

---

## Data Flow Pipelines

### User Query Pipeline
```
Double-click pet ΓåÆ QLineEdit ΓåÆ Enter
  ΓåÆ _on_input_submitted()
    Γö£ΓöÇ !commands: !remember, !forget, !memories, !history (local)
    ΓööΓöÇ Normal text:
       ΓåÆ FSM ΓåÆ THINKING
       ΓåÆ ContextManager.build_user_trigger(mode, input, apm, idle, typing, screen)
       ΓåÆ OpencodeWorker(prompt, session_id, schema=STRUCTURED_SCHEMA)
         ΓåÆ POST /session/{id}/message (opencode serve :4096)
         ΓåÆ JSON parse chain: direct ΓåÆ fence strip ΓåÆ regex ΓåÆ fallback
       ΓåÆ _on_response_ready(items)
         ΓåÆ _dispatch_structured(item[0]) ΓåÆ show bubble + TTS + history
         ΓåÆ surplus items ΓåÆ ThoughtPool cache
```

### Autonomous Query Pipeline
```
_master_tick() P2/P3/P4 fires
  ΓåÆ _should_fire_autonomous() guard checks:
     - _autonomous_query_pending? bubble active? SLEEP? brain disconnected?
  ΓåÆ Try ThoughtPool draw (typing_reaction / idle_thought / observation)
  ΓåÆ Cache hit ΓåÆ _dispatch_structured() directly (no API call)
  ΓåÆ Cache miss ΓåÆ ContextManager.build_autonomous_trigger()
     ΓåÆ OpencodeWorker (is_autonomous=True)
     ΓåÆ _on_response_ready() ΓåÆ dispatch + cache surplus
```

### Pool Refill Pipeline (Two-Stage Agentic)
```
ThoughtPool.remaining() < threshold
  ΓåÆ refill_needed signal
  ΓåÆ _on_refill_needed()
    ΓåÆ Stage 1: Investigation prompt (NO schema, MCP tools available)
       ΓåÆ LLM calls MCP tools (read_file, search_codebase, read_clipboard)
    ΓåÆ Stage 2: Mixed-bag prompt + Stage 1 results (WITH schema)
       ΓåÆ LLM generates 5 typed items (typing_reaction, observation, intel_roast, idle_thought)
  ΓåÆ _on_refill_result() ΓåÆ ThoughtPool.on_refill_result()
```

### Memory Pipeline (local-only, no sign-in)
```
Boot:
  Memory + History + DiaryStore load from local JSON files
  ΓåÆ PetWindow._seed_local_brain(): DEFAULT_BRAIN defaults filled into
    local Memory for fields not yet set (existing facts untouched)
  ΓåÆ RAG index rebuilt from local memory + diary records

Runtime:
  WriteCoalescer (8s QTimer) flushes dirty flags:
    memory ΓåÆ Memory._save()
    history ΓåÆ History._save()
    diary ΓåÆ DiaryStore._write_atomic()
  brain_update (LLM) ΓåÆ apply_brain_update() ΓåÆ local Memory.remember()

Quit:
  WriteCoalescer.flush() + Memory.save() + History.save() (all local)
```

### Correlation ID Pipeline
```
User Input / Autonomous Trigger
  ΓåÆ set_correlation_id()           # ContextVar assignment
    Γö£ΓöÇ _on_input_submitted()       # User typing
    ΓööΓöÇ _trigger_chat() / _trigger_joke()  # Autonomous triggers
       Γåô
  Logger calls (any thread)
    ΓåÆ CorrelationIdDefault.format()  # Reads contextvar, sets record.correlation_id
    ΓåÆ logging.Formatter._fmt % record.__dict__  # [cid=<uuid>] injected
       Γåô
  Log line written:
    [2026-06-16 12:50:29] [INFO   ] [pet_window] [cid=abc123] _on_apm_updated: 45

  Structlog path (json_output=true):
    ΓåÆ add_correlation_id processor reads contextvar
    ΓåÆ JSONRenderer: {"cid": "abc123", "event": "hello", ...}
```

### Metrics Pipeline
```
Boot:
  daemon.py ΓåÆ init_observability()
    ΓåÆ init_metrics() ΓåÆ DaemonMetrics singleton (_metrics)

Runtime:
  Real code paths call helper functions:
    ΓåÆ record_fsm_transition(from_state, to_state)  # pet_window.py
    ΓåÆ update_apm(apm)                              # pet_window.py
    ΓåÆ record_mcp_tool_call(name, success, duration) # mcp_server.py
    ΓåÆ record_autonomous_trigger(mode, fired)        # behavior_controller.py
    ΓåÆ update_memory_facts(count)                    # memory_manager.py
       Γåô
  Decorators collect latency histograms, counters, gauges
       Γåô
  GET /metrics (mcp_server.py)
    ΓåÆ prometheus_client.generate_latest()
    ΓåÆ Returns text/plain Prometheus exposition format
    ΓåÆ JSON fallback: {jsonrpc, result, metrics: {...}}
```

### MCP Tool Pipeline
```
opencode serve ΓåÆ JSON-RPC 2.0 POST /message ΓåÆ MCPHandler
  ΓåÆ tools/call ΓåÆ _is_tool_allowed(name, consent_config)
    ΓåÆ Blocked ΓåÆ -32001 error
    ΓåÆ Allowed ΓåÆ dispatch to handler:
       FSM tools ΓåÆ fsm_bridge.emit_request(action) ΓåÆ Qt signal ΓåÆ PetWindow._on_mcp_fsm_action()
       Toast ΓåÆ fsm_bridge.emit_toast(title, msg) ΓåÆ Qt signal ΓåÆ tray.showMessage()
       Read tools ΓåÆ direct execution in handler thread
```

### TTS Pipeline
```
_show_bubble(text) ΓåÆ TTSWorker.enqueue(text)
  ΓåÆ queue.Queue ΓåÆ worker thread:
    ΓåÆ edge_tts (async, .mp3) OR pyttsx3 (sync, .wav) fallback
    ΓåÆ pydub pitch shift (1.15x) OR wave stdlib fallback
    ΓåÆ winsound.PlaySound (SND_FILENAME | SND_SYNC)
```

---

## FSM States (15) ΓÇö Priority Order (1=highest)

| # | State | Priority | Trigger | Duration | Visual |
|---|-------|----------|---------|----------|--------|
| 1 | DRAGGED | ΓÇö | mousePressEvent | Until release | sx=1.0, sy=0.9, ┬▒5┬░ tilt |
| 2 | FALLING | ΓÇö | Drop/throw/FEAR macro | Until ground | sy=1.15, rotation=f(velocity) |
| 3 | CHASE | P3 | Cursor < 120px | Until cursor > 250px + 500ms | 10┬░ lean, speed lines |
| 4 | HYPER | P4 | APM > 150 for 3s | Until 10s cooldown | 4-color flash cycle (8Hz) |
| 5 | THINKING | P5 | query_pending=True | Until response | #7B9EC7, cascading dots |
| 6 | CELEBRATE | P6 | build_success | 3000ms | Golden star sparkles |
| 7 | DEVASTATED | P7 | build_fail / brain disconnect | 5000ms | Grayscale + red overlay |
| 8 | SHAKING | P8 | triggered_action | 2000ms | Orange, horizontal sine |
| 9 | BOUNCING | P9 | triggered_action | 3000ms | Vertical bounce |
| 10 | SPINNING | P10 | triggered_action | 1500ms | Yellow, full rotation |
| 11 | AUTONOMOUS_THINKING | P11 | autonomous pending | Until response | Muted purple #9B7EC8 |
| 12 | LOOK_AWAY | P12 | triggered_action | 4000ms | Pupils face away from cursor |
| 13 | PERIMETER | P13 | idle 10-30s (sticky) | Until interrupted | 8-way edge patrol, CCW |
| 14 | SLEEP | P14 | idle ΓëÑ 300s | Until activity | 80% alpha, animated Zzz |
| 15 | IDLE | P15 | Default | ΓÇö | Gentle breathing animation |

**Rules:**
- THINKING overrides CHASE/HYPER (user-initiated query takes precedence)
- CELEBRATE/DEVASTATED interrupted only by DRAGGED/FALLING/THINKING
- PERIMETER is sticky ΓÇö once entered, stays until higher priority triggers
- Duration-based states (SHAKE/BOUNCE/SPIN/LOOK_AWAY) auto-exit via state_elapsed_ms
- CHASE has hysteresis: enter at 120px, exit at 250px + 500ms min dwell

---

## Emotion Engine (9 Emotions)

Evaluated every 5s by `_evaluate_emotion()`. Pure visual overlay ΓÇö never writes pet_x/pet_y.

| Priority | Emotion | Trigger | Body Color | Transform |
|----------|---------|---------|------------|-----------|
| 1 | FEAR | Task Manager in window title | #6B5B95 | Stretched tall (1.3, 0.7) ΓåÆ FALLING macro |
| 2 | DISGUST | reddit/4chan in window title | Hue-shift -30┬░ | Squished (0.8, 1.0) |
| 3 | WONDER | ΓëÑ3 window switches in 5s | White (#FFF) | Shrink 1.5ΓåÆ1.0 (800ms) |
| 4 | ANGER | Risky keyword matched | #E74C3C | Jitter ┬▒0.02, ┬▒2┬░ |
| 5 | DEVOTION | APM > 60 | #FF69B4 | (1, 1, 0) |
| 6 | PATHOS | idle ΓëÑ 120s AND APM == 0 | Grayscale | Slightly flat (1.0, 0.9) |
| 7 | TRANQUILITY | 0 < APM Γëñ 60 AND "code" in title | 80% alpha | Slow breathe |
| 8 | MIRTH | Default | Base color | Gentle bounce |

Single-fire emotions auto-decay to MIRTH: HEROISM (1s), WONDER (0.8s), DISGUST (3s).

**Phase 46 ΓÇö EmotionProfile Registry (Juice):**
All 9 emotions are now declared as `EmotionProfile` dataclasses in `EMOTION_PROFILES` registry (replaces procedural if/elif chains). Each profile carries full visual spec:

| Emotion | Eye modifier | Particle | Extra |
|---------|-------------|---------|-------|
| MIRTH | micro-tilt rotation (2┬░ sin wave), sclera 0.8x | ΓÇö | ΓÇö |
| ANGER | angry brows 20┬░, squint 0.5x | red comet trail (`drift_x=-0.5`) | ΓÇö |
| FEAR | tiny pupils 0.3x, wide sclera 1.2x | ΓÇö | ΓåÆ FALLING macro |
| DISGUST | eye roll (pupil_offset_x=2.0) | ΓÇö | hue shift -30┬░ |
| PATHOS | sad brows -15┬░ | ΓÇö | opacity pulse 0.6ΓåÆ0.9 |
| DEVOTION | heart-shaped pupils | pink floating hearts | ΓÇö |
| HEROISM | gold pupils (full sclera) | ΓÇö | golden aura pulse 80ΓåÆ20 |
| WONDER | ΓÇö | white screen flash | elastic pop 1.5ΓåÆ1.0, 1-frame glitch |
| TRANQUILITY | zen squint 0.1x | ΓÇö | 80% alpha, slow breathe |

**Boundary:** EmotionAnimator is purely system-driven. The LLM controls **physical animations** (`change_visual_state`) only ΓÇö it cannot set emotions, colors, or eye states via JSON or MCP.

---

## Engagement Tracker & Backoff

**Engagement tracking:**
- `_consecutive_silent` / `_consecutive_engaged` counters
- ΓëÑ SILENCE_THRESHOLD (5) silent outputs ΓåÆ `_current_interval *= BACKOFF_MULTIPLIER (1.5x)` (max 120s)
- ΓëÑ ENGAGED_THRESHOLD (2) engaged outputs ΓåÆ reset to BASE_INTERVAL_SEC (15s)

**Boredom backoff (context stability):**
- Context signature: `(active_window, apm, typing_len, screen_hash)`
- If context unchanged: `_idle_backoff_seconds` doubles after each boredom fire (max 300s)
- If context changes: reset backoff to 0, take new snapshot

**Reset triggers:** APM > 0, mouse activity, user input submission, SLEEP exit

---

## MCP Server (30 Tools on port 4097)

In-process JSON-RPC 2.0 HTTP server. SSE init at GET /sse, messages at POST /message.
Also serves HTTP endpoints: `/health`, `/metrics`, `/log`.

| # | Tool | Consent Key | Params |
|---|------|-------------|--------|
| 1 | `change_visual_state` | allow_intrusive_animations | action (enum), target_x, target_y |
| 2 | `read_clipboard` | allow_clipboard_hijacking | ΓÇö |
| 3 | `capture_blackmail_evidence` | allow_window_management | ΓÇö |
| 4 | `send_system_toast` | allow_audio_disruptions | title, message |
| 5 | `list_directory` | ΓÇö (always allowed) | relative_path |
| 6 | `read_file` | ΓÇö (always allowed) | file_path, start_line, end_line |
| 7 | `search_codebase` | ΓÇö (always allowed) | search_term (regex) |
| 8 | `get_memory` | ΓÇö (always allowed) | ΓÇö |
| 9 | `get_diary` | ΓÇö (always allowed) | limit (1-50) |
| 10 | `simulate_keystroke` | allow_keyboard_injection | keys (max 50 chars) |
| 11 | `move_mouse` | allow_mouse_interference | x, y, click |
| 12 | `browser_navigation` | allow_browser_redirection | url (http/https only) |
| 13 | `set_log_level` | ΓÇö (always allowed) | level (DEBUG/INFO/WARNING/ERROR/CRITICAL) |
| 14 | `get_screen_time` | ΓÇö (always allowed) | ΓÇö |
| 15 | `get_recent_git_diff` | ΓÇö (always allowed) | ΓÇö |
| 16 | `set_reminder` | ΓÇö (always allowed) | message, time_minutes |
| 17 | `get_reminders` | ΓÇö (always allowed) | ΓÇö |
| 18 | `dismiss_reminder` | ΓÇö (always allowed) | id |
| 19 | `query_memory` | ΓÇö (always allowed) | type, keyword, limit |
| 20 | `get_screen_context` | allow_window_management | ΓÇö |
| 21 | `get_browser_context` | allow_browser_redirection | ΓÇö |
| 22 | `execute_os_action` | allow_window_management | action, x, y, text, use_clipboard |
| 23 | `trigger_pet_animation` | allow_intrusive_animations | state |
| 24 | `uia_get_window_tree` | ΓÇö (always allowed) | window_handle, max_depth |
| 25 | `uia_interact_element` | allow_window_management | query, action, text, window_handle |
| 26 | `vision_capture_screen` | allow_window_management | region, add_grid, add_som |
| 27 | `vision_click_coordinate` | allow_mouse_interference | x, y, click_type, smooth, duration |
| 28 | `query_semantic_memory` | feature `memory_sync` (`FEATURE_TOOL_MAP`) | query, limit |
| 29 | `lsp_get_diagnostics` | feature `code_intelligence` (`FEATURE_TOOL_MAP`) | path (optional) |
| 30 | `lsp_get_symbol_info` | feature `code_intelligence` (`FEATURE_TOOL_MAP`) | path, line, column |

**HTTP Endpoints:**
| Endpoint | Method | Description |
|----------|--------|-------------|
| `/sse` | GET | SSE event stream for real-time MCP updates |
| `/health` | GET | Returns `{"status": "ok"}` |
| `/metrics` | GET | Prometheus `generate_latest()` text format (JSON fallback) |
| `/log` | POST | External log ingestion ΓÇö `{service, level, message, extra?}` |

**Consent Matrix (3 Tiers in Settings ΓåÆ Capabilities):**
- Tier 1 (Low Risk): allow_intrusive_animations (default: True)
- Tier 2 (Medium Risk): allow_audio_disruptions, allow_browser_redirection (default: False)
- Tier 3 (High Risk): allow_clipboard_hijacking, allow_mouse_interference, allow_window_management, allow_keyboard_injection (default: False)

**Note:** Tools `list_directory`, `read_file`, `search_codebase`, `get_memory`, and `get_diary` are read-only operations that do not require consent and are always allowed.

---

## Memory Architecture (local-only)

```
ΓöîΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÉ
Γöé Local JSON stores (source of truth)      Γöé
Γöé Memory: data/.daemon_memory.json (50 max)Γöé
Γöé History: data/.daemon_history.json (100)  Γöé
Γöé DiaryStore: data/.daemon_diary.json (200) Γöé
Γöé Brain schema: data/brain_schema.json     Γöé
Γöé All: atomic .tmp+.bak writes             Γöé
ΓööΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓö¼ΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÿ
                   Γöé WriteCoalescer (8s QTimer)
ΓöîΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓö┤ΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÉ
Γöé In-memory: Memory / History / DiaryStore Γöé
Γöé RAG index rebuilt from local records     Γöé
Γöé Brain defaults seeded at boot for        Γöé
Γöé fields not yet set (no accounts/cloud)   Γöé
ΓööΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÇΓöÿ
```

**Brain Schema (22 fields in 4 tiers):**
- Tier 1 (User Context, 6): user_name≡ƒöÆ, user_profession≡ƒöÆ, user_habits, user_preferences, user_long_term_goals, user_imposed_rules
- Tier 2 (Pet Identity, 6): pet_name≡ƒöÆ, pet_personality≡ƒöÆ, pet_role≡ƒöÆ, pet_origin≡ƒöÆ, pet_appearance≡ƒöÆ, pet_system_awareness≡ƒöÆ
- Tier 3 (Pet Behavior, 5): pet_likes, pet_quirks, pet_habits, pet_fears, pet_catchphrases
- Tier 4 (Mission/State, 5+): mission_directive≡ƒöÆ, mission_goals, intel_archive, intel_insider_knowledge, pet_affinity_score, pet_current_mood, progression_flags

≡ƒöÆ = locked (LLM cannot modify via brain_update)

---

## ThoughtPool & Response Cache

Single unified `ThoughtPool` with 4 item types:
- `typing_reaction` ΓÇö drawn by active chat timer
- `observation` ΓÇö drawn by boredom timer
- `intel_roast` ΓÇö drawn randomly
- `idle_thought` ΓÇö drawn by boredom timer

**Pool config:** size=20, threshold=5, refill_count=5
**Priority decay:** every 120s, all priorities decrement by 1 (min 1)
**Spatial TTL:** items with mismatched `context_hash` discarded after 3 stale draws
**Persistence:** `data/.daemon_response_cache.json` with 7-day TTL cleanup on load
**Seeds:** 15 hardcoded Kenny typing reactions from `src/system_dialogs.json`

---

## File Map

### Source (`src/` ΓÇö 85 .py files)

| File | Class/Module | Responsibility |
|------|-------------|----------------|
| `constants.py` | ΓÇö | All tunable values; patched by config at runtime |
| `config.py` | `load_config`, `save_config` | Nested JSON config with flatΓåönested conversion |
| `pet_fsm.py` | `PetState`, `FSMContext`, `PetFSM` | 15-state FSM, zero Qt imports |
| `pet_renderer.py` | `RenderContext`, `PetRenderer` | Stateless QPainter: body, eyes, overlays, bubble |
| `animator.py` | `Emotion`, `EmotionAnimator`, `ParticleSystem` | 9 emotions, transforms, particles (200 cap) |
| `click_through.py` | `ClickThroughManager` | Win32 WS_EX_TRANSPARENT, 50ms poll, 15px hysteresis |
| `apm_worker.py` | `APMWorker(QThread)` | pynput keyboard+mouse, rolling 60s APM, Ctrl+Alt+D hotkey |
| `typing_buffer.py` | `TypingBuffer(QObject)` | pynput keystroke capture, 500-char deque ring buffer |
| `opencode_worker.py` | `OpencodeWorker(QThread)` | HTTP POST to opencode serve, structured JSON schema, abort flag |
| `opencode_serve_manager.py` | `ensure_opencode_serve_running` | Kill-respawn opencode serve, PID tracking, health check |
| `context_manager.py` | `ContextManager` | Prompt builder: user/autonomous/mixed-bag triggers |
| `context_menu.py` | `PetContextMenu(QMenu)` | 6 actions: memory, history, restart, brain scan, pin, quit |
| `screen_reader.py` | `ScreenReader` | UIA text extraction via comtypes, WM_GETTEXT fallback, SHA-256 delta |
| `active_window.py` | `get_active_window_title` | Win32 GetForegroundWindow + GetWindowTextW |
| `pet_window.py` | `PetWindow(QWidget)` | ~1756 lines ΓÇö owns everything: FSM, renderer, all wiring |
| `response_pool.py` | `ThoughtPool(QObject)` | Priority-weighted draw, type filtering, spatial TTL, decay |
| `response_manager.py` | `AutonomousResponseManager` | Single ThoughtPool, Mixed-Bag refill, persistence, seed data |
| `memory.py` | `Memory` | Local JSON key-value facts, 50 max, .bak recovery |
| `history.py` | `History` | Local JSON conversation log, 100 max, .bak recovery |
| `diary_store.py` | `DiaryStore` | Atomic diary I/O, SHA-256 dedup, 200 cap, .bak backup |
| `behavior_controller.py` | `BehaviorController` | Pure-logic autonomous behavior: timers, engagement, emotion, backoff, EventBus dispatch. Zero Qt imports |
| `brain_schema.py` | `BRAIN_SCHEMA`, `apply_brain_update` | 22-field schema, locked fields, type validation |
| `write_coalescer.py` | `WriteCoalescer(QObject)` | 8s QTimer batched flush for 4 dirty flags (memory/history/diary/response_cache) |
| `persistence.py` | `save_state`, `load_state` | Atomic JSON state to data/.daemon_state.json |
| `tts_worker.py` | `TTSWorker(QThread)` | edge_tts/pyttsx3 ΓåÆ pydub pitch shift ΓåÆ winsound playback |
| `settings_dialog.py` | `SettingsDialog(QDialog)` | 5 tabs: Mode, Appearance, Voice, Capabilities (merged feature toggles + consent tiers), Connections. Provider switch (opencodeΓåöOllama) offloads all Ollama HTTP probes to a background thread; model validation is debounced; "Restart Ollama" re-probes |
| `mode_manager.py` | `ModeManager`, `PetMode` | Single source of truth for DESKTOP_PET vs CODING_ASSISTANT mode; persisted to data/.daemon_mode.json |
| `llm/ollama_manager.py` | `OllamaManager(QObject)` | Manages `ollama serve` lifecycle via QProcess + health timer; warms the model on a daemon thread (non-blocking) |
| `llm/ollama_worker.py` | `OllamaWorker(QThread)` | Stateless Ollama HTTP bridge; maps MCP tools to Ollama native `tools`; falls back to opencode on parse failure |
| `thought_log_dialog.py` | `ThoughtLogDialog(QDialog)` | Matrix-style green-on-black log viewer, 1s refresh |
| `fsm_bridge.py` | `FSMActionBridge(QObject)` | pyqtSignal relay: MCP thread ΓåÆ Qt main thread |
| `mcp_server.py` | `MCPServer`, `MCPHandler` | JSON-RPC 2.0 HTTP on :4097, 30 MCP tools, consent gating |
| `logging_setup.py` | `setup_logging` | RotatingFileHandler, 7-day cleanup, per-module levels |
| `system_dialogs.json` | ΓÇö | 21 pre-baked Kenny system event responses |
| `utils/security.py` | `is_safe_write_path` | Write sandbox: all writes restricted to data/ |

### Scripts & Config

| File | Responsibility |
|------|----------------|
| `daemon.py` | Entry point: argparse, PID lock, crash hook, shutdown |

| `scripts/generate_ast_map.py` | AST parser ΓåÆ data/codebase_map.json (29 classes, 33 functions) |
| `.opencode/skills/kenny/SKILL.md` | Kenny persona, MCP tool arsenal (18 documented of 30 server tools), profanity param (`full`/`moderate`/`sfw`), two-stage output contract (investigation = natural language, generation = strict JSON), locked brain fields, Mixed-Bag item types, spatial TTL guidance (loaded natively by opencode serve) |
| `daemon.spec` | PyInstaller --onefile spec (ΓÜá∩╕Å references deleted assets/) |

### Tests (`tests/` ΓÇö 98 files)

| File | Coverage |
|------|----------|
| `test_fsm.py` | 35 FSM state transition tests |
| `test_pet_window.py` | ~45KB, integration + session + dispatch tests |
| `test_mcp_server.py` | ~23KB, 49+ MCP tool + consent tests |
| `test_opencode_worker.py` | Structured schema, session reuse, fallback tests |
| `test_animator.py` | 54 emotion/particle/transform tests |
| `test_response_pool.py` | ThoughtPool type filtering, spatial TTL, priority |
| `test_response_manager.py` | Single pool + Mixed-Bag + persistence |
| `test_write_coalescer.py` | Flush + dirty flags + diary integration |
| `test_diary_store.py` | Atomic I/O, backup, cap, dedup |
| `test_typing_buffer.py` | 13 keystroke capture tests |
| `test_tts_worker.py` | 9 TTS pipeline tests |
| `test_settings_dialog.py` | 5 settings UI tests |
| `test_brain_schema.py` | Schema validation + apply_brain_update |
| `test_config.py` | Config loading + flatΓåönested |
| `test_screen_reader.py` | UIA/WM_GETTEXT extraction |
| `test_master_tick.py` | Behavioral priority tree tests |
| `test_behavior_integration.py` | Cross-module behavioral tests |
| `test_security.py` | Write sandbox tests |
| `test_codebase_awareness_e2e.py` | E2E MCP codebase tools |
| + 27 more test files | Various module tests |

---

## Local Storage Paths

All files stored in project `data/` directory (gitignored):

| File | Class | Content |
|------|-------|---------|
| `data/.daemon_memory.json` | `Memory` | User-taught key-value facts (max 50); brain defaults seeded locally on boot |
| `data/.daemon_history.json` | `History` | Conversation log (max 100 entries) |
| `data/.daemon_response_cache.json` | `AutonomousResponseManager` | ThoughtPool items (max 20), 7-day TTL |
| `data/.daemon_diary.json` | `DiaryStore` | Diary entries, SHA-256 dedup (max 200) |
| `data/.daemon_state.json` | `persistence` | Runtime state: mood, interactions, runtime_seconds, first_run_done |
| `data/daemon_config.json` | `config` | Nested config: llm, pet, tts, consent sections |
| `data/codebase_map.json` | AST mapper | Auto-generated architecture map (29 classes, 33 functions) |
| `data/.daemon_{pet_id}.lock` | PID lock | Single-instance guard (pet_id-scoped) |
| `data/.daemon_thoughts.log` | PetWindow | Internal monologue log (1000 line cap, rotate to 500) |
| `data/blackmail/` | MCP screenshot tool | Screenshots from capture_blackmail_evidence |

---

## Configuration (`data/daemon_config.json`)

Nested JSON with 5 sections:

```json
{
  "llm": {
    "model_id": "",
    "provider": "",
    "server_url": "http://127.0.0.1:4096",
    "timeout_sec": 180
  },
  "pet": {
    "id": "kenny",
    "scale": 1.0,
    "opacity": 0.85,
    "speed_multiplier": 1.0,
    "chattiness": 1.0
  },
  "tts": {
    "enabled": true,
    "rate": 220,
    "volume": 1.0,
    "voice_id": "en-US-GuyNeural",
    "pitch": 1.15
  },
  "consent": {
    "allow_intrusive_animations": true,
    "allow_audio_disruptions": false,
    "allow_browser_redirection": false,
    "allow_clipboard_hijacking": false,
    "allow_mouse_interference": false,
    "allow_window_management": false,
    "allow_keyboard_injection": false
  }
}
```

Config values override constants.py at startup via `setattr(constants, key, val)`.

---

## Key Pitfalls

| Pitfall | Fix |
|---------|------|
| HWND unavailable at `__init__` | Get `int(self.winId())` in `showEvent` after `show()` |
| Ground includes taskbar | `primaryScreen().availableGeometry().bottom()` |
| HiDPI coords | `availableGeometry()` and `geometry()` return LOGICAL pixels on Win11/PyQt6 1.25x ΓÇö do NOT divide by `devicePixelRatio()`. Mouse events and `QCursor::pos()` are also logical |
| Tool window type missing | `FramelessWindowHint | WindowStaysOnTopHint | Tool` |
| pynput errors | `try/except` around import and listener start |
| QThread reuse | Reinstantiate `OpencodeWorker` per query ΓÇö never reuse after `run()` completes |
| Black console on subprocess | `creationflags=subprocess.CREATE_NO_WINDOW` |
| Emoji rendering | `font.setFamilies` with `"Segoe UI Emoji"` fallback in QPainter |
| AUTONOMOUS_THINKING never exits | All callbacks must clear `_autonomous_query_pending` |
| Eye pupil drift in rotated states | Screen-space atan2 ΓÇö max 15┬░ mismatch, intentional tradeoff |
| WriteCoalescer ignores unknown flags | Add new flag to `_dirty` dict before calling `mark_dirty()` |
| OpencodeWorker as local var GC'd | Store in `self._refill_workers[pool_type]` before `start()` |
| Auto-serve port TIME_WAIT | Previous serve exit puts port in TIME_WAIT ~60s; daemon falls back |
| PyQt6 signal + list.append | Can't be a Qt slot; use `lambda: emitted.append(None)` in tests |
| Zombie worker on shutdown | `_abort` flag checked before each `requests.post()` in worker |
| Click-through thrashing | Hysteresis deadzone: 15px margin for entry/exit detection |
| COM UIA should be singleton | `_get_uia_automation()` lazy singleton, `_cleanup_uia()` on shutdown |
| `worker.wait()` blocks GUI | Use signal `disconnect()` + `worker.quit()` instead of `wait()` |
| Path traversal in MCP | `os.path.normpath(os.path.abspath(path))` and verify prefix |
| SLEEP timers tick unconditionally | Add `if state == SLEEP: return` at top of `_master_tick` |
| Clipboard global lock | `CloseClipboard()` must be in `finally` block |
| opencode serve kill-respawn | Always kills existing and respawns fresh so SKILL.md updates take effect |
| SKILL.md Stage 1 / Stage 2 confusion | Stage 1 (INVESTIGATION) = natural language + MCP tools, NO JSON. Stage 2 (Generate N items) = strict JSON array only. Never mix them. |
| LLM writes locked brain field | `apply_brain_update()` silently drops locked fields (`user_name`, `pet_personality`, etc.). Confirm brain schema before adding new fields. |
| Spatial TTL kills observation items | `context_hash` mismatch discards after 3 stale draws. Observation items must be intensely screen-specific; generic ones waste API calls. |
| consent gate -32001 not handled | SKILL.md instructs LLM to roast user for being a control freak in `dialogue`; log in `thought`. Never surface JSON error to UI. |
| EmotionProfile Juice breaks old tests | `EMOTION_PROFILES` registry is source of truth. Legacy dicts (`_SINGLE_FIRE_DECAY`, `_EMOTION_OVERRIDE_COLOR`, `_PARTICLE_EMIT`) are derived properties ΓÇö do NOT edit them directly. |

## Γ£à CRITICAL BUGS FOUND (Architecture Review 2026-06-14)

| Bug | Location | Severity | Status | Fix Applied |
|-----|----------|----------|--------|-------------|
| **Hardcoded PROJECT_ROOT** | `mcp_server.py:15` | CRITICAL | Γ£à Fixed | `Path(__file__).parent.parent.resolve()` |
| **ClickThrough hysteresis inverted** | `click_through.py:64-88` | HIGH | Γ£à Verified | Logic is correct: transparent expands, opaque shrinks |
| **Refill worker race condition** | `pet_window.py:1961-1973` | HIGH | Γ£à Fixed | Lock added at line 1976 |
| **Missing `pool_refilled` signal** | `pet_window.py:222` + `response_pool.py:13` | MEDIUM | Γ£à Fixed | Connected at line 224 |
| **OpencodeWorker session leak** | `opencode_worker.py:41-56` | HIGH | Γ£à Fixed | DELETE in `abort()` method |
| **TTS temp file leak** | `tts_worker.py:243-298` | MEDIUM | Γ£à Fixed | Track temp files, cleanup in finally (Phase 51) |
| **Double window title call** | `pet_window.py:538, 567` | LOW | Γ£à False alarm | Already cached via `get_active_window_title()` (Phase 51) |
| **TypingBuffer signal spam** | `typing_buffer.py:54-70` | MEDIUM | Γ£à Fixed | 50ms debounce timer (Phase 51) |
| **`_dispatch_multiplexed` session reuse** | `pet_window.py:1587-1605` | MEDIUM | Γ£à Fixed | Reuse `_opencode_session_id` (Phase 51) |

## ≡ƒÅù∩╕Å ARCHITECTURAL ISSUES (Priority Order)

| Issue | Impact | Recommendation | Status |
|-------|--------|----------------|--------|
| **God Object: PetWindow (2,118ΓåÆ1,997 lines)** | Maintainability, testing, coupling | Split into: PetController, AutonomyEngine, LLMInterface, PersistenceLayer, SystemIntegration | Γ£à Ongoing | Initial BehaviorController extraction done in Phase 52 |
| **Two-timer drift risk** | Idle tracking inaccuracy | Use `time.monotonic()` deltas instead of tick counting | Γ£à Fixed |
| **OpencodeWorker fragile JSON parse** | Silent failures, hard to debug | Enforce schema at LLM level; single strict parse | Γ£à Fixed | Enhanced diagnostics (Phase 51) |
| **Consent matrix tier inconsistency** | UX confusion | Remap tools: toastΓåÆnotifications, screenshotΓåÆmedia_access | Γ¥î Pending |
| **No structured logging/observability** | Production debugging impossible | Add `structlog`, Prometheus metrics, OpenTelemetry tracing | Γ£à Fixed (structlog + Prometheus in `src/observability.py` / `src/logging_setup.py`, exposed on `/metrics`+`/health`; OTEL tracing still absent) |
| **No MCP server health check** | Silent tool failures | Add port 4097 check to `_on_health_check` | Γ£à Fixed | `/health` endpoint + boot timing instrumentation (Phase 51) |

## ≡ƒöº MEDIUM-PRIORITY FIXES

- `screen_reader.py`: UIA COM init on MCP thread ΓåÆ thread-local or main-thread only
- `particle.py`: O(n) list rebuild ΓåÆ in-place compaction (Γ£à Fixed ΓÇö Phase 53)
- `ThoughtPool.draw_by_type`: O(n) remove ΓåÆ single-pass O(n) (Γ£à Fixed ΓÇö Phase 53)
- `APMWorker`: Unbounded deque ΓåÆ maxlen=600 safety cap (Γ£à Fixed ΓÇö Phase 53)
- `EventStreamWorker`: No 401/403 handling ΓåÆ trigger token refresh
- `DiaryStore`: Case-insensitive dedup ΓåÆ NFKC + casefold normalization
- `physics`: Extract `GroundContactResolver` class
- `constants.py`: Split into domain-specific modules

## ≡ƒÜÇ STRATEGIC IMPROVEMENTS (Roadmap)

| Feature | Description |
|---------|-------------|
| **Plugin Architecture** | Dynamic emotion/behavior loading via entry points |
| **Event Bus** | Decouple modules: FSMStateChanged, EmotionShifted, UserInputReceived, etc. |
| **Persistent LLM Sessions** | Resume opencode session on restart |
| **Local LLM Fallback** | llama.cpp / Ollama integration for offline mode |
| **Trigger Rules Engine** | YAML-based behavioral rules (replace hardcoded priority tree) |
| **Observability Stack** | Prometheus /metrics, Grafana dashboard, OpenTelemetry tracing |
| **Multi-Pet Support** | PetManager spawning multiple PetWindow instances |
| **Voice Interaction (STT)** | Whisper.cpp wake word + speech recognition |
| **Personality Evolution** | Affinity score unlocks emotions, seasonal overlays |
| **Rich Screen Understanding** | OCR + accessibility tree + VLM for visual context |

## ≡ƒôï TEST PLAN FOR CRITICAL FIXES

```bash
# 1. MCP PROJECT_ROOT fix
pytest tests/test_mcp_server.py::test_list_directory -xvs
pytest tests/test_mcp_server.py::test_read_file -xvs
pytest tests/test_mcp_server.py::test_search_codebase -xvs

# 2. ClickThrough hysteresis (needs new test)
# pytest tests/test_click_through_hysteresis.py -xvs

# 3. Refill race condition
pytest tests/test_response_pool.py -k "refill" -xvs

# 4. OpencodeWorker abort cleanup
pytest tests/test_opencode_worker.py -k "abort" -xvs

# 5. Full regression
pytest tests/test_fsm.py tests/test_animator.py tests/test_pet_window.py -xvs
pytest tests/test_memory.py tests/test_memory_manager.py -xvs
```

---
## Threading Model

```
Main Thread (Qt Event Loop)
  Γö£ΓöÇΓöÇ PetWindow (all UI, FSM, timers, painting)
  Γö£ΓöÇΓöÇ ClickThroughManager (50ms QTimer poll)
  Γö£ΓöÇΓöÇ WriteCoalescer (8s QTimer)
  Γö£ΓöÇΓöÇ All signal slots
  ΓööΓöÇΓöÇ CorrelationIdDefault ΓÇö contextvars-based ΓÇö thread-safe, no mutex

Worker Threads:
  Γö£ΓöÇΓöÇ APMWorker (QThread) ΓÇö pynput keyboard+mouse listeners ΓåÆ triggers update_apm()
  Γö£ΓöÇΓöÇ TypingBuffer (pynput thread via listener) ΓÇö keystroke capture
  Γö£ΓöÇΓöÇ TTSWorker (QThread) ΓÇö TTS generation + playback
  Γö£ΓöÇΓöÇ OpencodeWorker (QThread) ΓÇö one-shot per query, HTTP to :4096
  ΓööΓöÇΓöÇ Refill Workers (QThread) ΓÇö stored in _refill_workers dict

Daemon Threads:
  Γö£ΓöÇΓöÇ MCPServer HTTPServer (daemon thread on :4097) ΓÇö also serves /metrics, /health, /log
  ΓööΓöÇΓöÇ opencode serve (detached process on :4096)
```

**Thread safety:** All cross-thread communication via Qt signals with QueuedConnection.
FSMActionBridge relays MCP handler thread ΓåÆ main Qt thread. No mutexes needed.
- `contextvars.ContextVar` (correlation IDs) are thread-safe by default ΓÇö each thread has its own copy.
- Prometheus metric functions (`record_fsm_transition`, `update_apm`, etc.) use thread-safe counters from `prometheus_client`.

---

## Common Failures & Troubleshooting

| Symptom | Likely Cause | Fix |
|---------|-------------|-----|
| Qt timers/threads hang during test teardown | `PetWindow` manually instantiated without proper cleanup | Use `safe_pet_window` fixture from `conftest.py` ΓÇö it mocks UI deps and performs strict teardown |
| Port 4097 binding error on test run | Zombie Python process from previous test holds MCP port | Kill orphaned Python processes: `taskkill /F /IM python.exe` and retry |
| `ImportError` / circular import | Violation of `ui ΓåÆ autonomy ΓåÆ {llm, system}` import boundary | Run `graphify path "<module>" "<module>"` to analyze import chains; ensure no reverse imports |
| AttributeError: `_force_quit` not set | Test mock creates PetWindow without calling `__init__` | Use `self.__dict__.get('_force_quit', False)` instead of `self._force_quit` |
| `Brain disconnected` on startup | opencode serve process not running or port 4096 in TIME_WAIT | Wait 60s for TIME_WAIT to expire, or manually run `opencode serve` from terminal |
| JSON parse failure floods logs | LLM returns unexpected output format | Check parse-failure logging in `src/llm/opencode_worker.py`; reduce model stutter in `context_manager.py` |
| Config KeyError on boot | New config key added without updating `data/daemon_config.json` | Add the key to the config file or provide a migration script ΓÇö there is NO `DEFAULT_CONFIG` |

---

## Running

```powershell
pip install PyQt6 pynput pytest requests pyttsx3 comtypes Pillow
py -m pytest tests/ -v
py daemon.py
py daemon.py --debug       # run the application with DEBUG logging
py daemon.py --verbose     # enable DEBUG diagnostic logging
py daemon.py --no-opencode # disable opencode integration
py daemon.py --pet-id foo  # use pet_id "foo" instead of "kenny"
```

Progress is tracked in `memory/project-dev-memory.md` and `docs/PROGRESS_LEDGER.md`.

**`docs/PROGRESS_LEDGER.md`** is the global project progress ledger ΓÇö used for all tasks in the project, survives compaction and task re-dispatch.

`memory/project-dev-memory.md` contains the authoritative project state: what's built, what's next, known issues.

After completing any task, update `docs/PROGRESS_LEDGER.md` with the task result.

## Strict Configuration Validation
**CRITICAL CONFIG WARNING:** The application operates on strict configuration validation. There is NO `DEFAULT_CONFIG` dictionary in the codebase. If you add a new feature that requires a new configuration key (e.g., `"chase_speed"`), you **must** instruct the user to update their `data/daemon_config.json`, or you must explicitly provide a migration script to inject it. Otherwise, the app will instantly crash with a KeyError on boot.

## graphify

This project has a knowledge graph at graphify-out/ with god nodes, community structure, and cross-file relationships.

When the user types `/graphify`, use the installed graphify skill or instructions before doing anything else.

Rules:
- For codebase questions, first run `graphify query "<question>"` when graphify-out/graph.json exists. Use `graphify path "<A>" "<B>"` for relationships and `graphify explain "<concept>"` for focused concepts. These return a scoped subgraph, usually much smaller than GRAPH_REPORT.md or raw grep output.
- Dirty graphify-out/ files are expected after hooks or incremental updates; dirty graph files are not a reason to skip graphify. Only skip graphify if the task is about stale or incorrect graph output, or the user explicitly says not to use it.
- If graphify-out/wiki/index.md exists, use it for broad navigation instead of raw source browsing.
- Read graphify-out/GRAPH_REPORT.md only for broad architecture review or when query/path/explain do not surface enough context.
- After modifying code, run `graphify update .` to keep the graph current (AST-only, no API cost).

---

## Reusable Agent Skills

Procedural knowledge shared across all AI agents (Hermes, OpenCode, Claude Code, Aider) lives in `agent-skills/<name>/SKILL.md`. This is the single source of truth. After editing any skill, run `bash scripts/sync-agent-skills.sh` to fan it out to `.claude/skills/`, `.opencode/skills/`, the Hermes profile skill dirs, and regenerate `CONVENTIONS.md` (Aider).

| Skill | Purpose |
|-------|--------|
| `run-tests` | Strict pre-commit test gate (green + <50s) and the `safe_pet_window` / `mock_background_workers` fixtures |
| `git-workflow` | Squash-merge feature-branch flow; never commit to master; no AI assistant names in commits |
| `add-mcp-tool` | Add an MCP tool: FastMCP `@app.tool()` + `CONSENT_TOOL_MAP` gating + `config.py` key |
| `add-emotion` | Add an emotion: `Emotion` enum + `EMOTION_PROFILES` registry + system-driven trigger boundary |

Load the relevant skill before performing the corresponding task.
