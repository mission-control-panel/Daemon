# Stabilize, Audit, Observe (S-A-O) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Stabilize Daemon's idle loops, prune dead features, and instrument operational health.

**Architecture:** Consolidation of autonomous triggers into a single controller with activity-reset backoff; persistent event-stream retries; quota-aware provider health gating; and Prometheus instrumentation of the new stability signals.

**Tech Stack:** Python 3.14, PyQt6, Prometheus (client), opencode MCP.

**Spec:** `docs/superpowers/specs/2026-12-19-stabilize-audit-observe-design.md`

## Global Constraints

- `ui → autonomy → {llm, system}` boundaries enforced by `tests/test_package_layout.py`.
- No `DEFAULT_CONFIG` — new keys require config-file + `src/config.py` mapping updates.
- Python invoked as `py`; pre-commit gate `py -m pytest tests/ -v` green and < 50s.
- Branch `task-82-stabilize-audit-observe` (already created).
- Squash-merge to `master`, no AI names in commits.

## Review Focus

- **User activity mid-trigger:** APM spikes exactly as a boredom trigger fires; behavior must prioritize user activity over the autonomous query.
- **Provider oscillation:** Provider goes offline then online mid-backoff; boredom cadence should pause while offline and resume backoff from the last interval (not reset) when online.
- **Config KeyError:** Cleanup of "unused" keys must verify no dynamic `getattr` or template references (e.g. `assets/daemon_config_template.json`) still rely on them.
- **Event stream log flood:** Milestone logging must effectively suppress noise during long (hours) outages without losing "first failure" and "recovery" events.
- **Metrics endpoint reliability:** Prometheus registry must survive the MCP server transport fixes (A3) without losing the metrics server mount on 4097.

---

### Task 1: Boredom Consolidation (A1)

**Files:**
- Modify: `src/ui/pet_window.py`
- Modify: `src/autonomy/behavior_controller.py`
- Test: `tests/test_behavior_controller.py`

**Interfaces:**
- Consumes: `src.system.observability.record_autonomous_trigger`
- Produces: Single authority for boredom queries in `BehaviorController.tick()`

- [ ] **Step 1: Write failing test for backoff reset behavior**
Test that `BehaviorController` resets `_idle_backoff_seconds` only on `APM > 0` or typing, not on window-title change (`_is_context_stable` failure).

- [ ] **Step 2: Run test to verify failure**
Run: `py -m pytest tests/test_behavior_controller.py -v`

- [ ] **Step 3: Refactor `BehaviorController.tick()` and `PetWindow`**
(i) Update `BehaviorController.tick()` to preserve `_idle_backoff_seconds` across context changes; only reset on activity.
(ii) Remove the `_boredom_timer` and `_trigger_boredom_query` from `PetWindow`.
(iii) Wire `BehaviorController`'s trigger to a new signal that `PetWindow` handles for the animation/fallback logic.

- [ ] **Step 4: Verify single-path boredom**
Ensure "Boredom query triggered" logs still fire but only from the controller's logic.

- [ ] **Step 5: Commit**
```bash
git add src/ui/pet_window.py src/autonomy/behavior_controller.py tests/test_behavior_controller.py
git commit -m "autonomy: consolidate boredom logic into behavior controller (#82)"
```

---

### Task 2: Persistent Event Stream (A2)

**Files:**
- Modify: `src/system/event_worker.py`
- Test: `tests/test_event_worker.py`

**Interfaces:**
- Produces: `stream_offline` and `stream_recovered` signals.

- [ ] **Step 1: Write failing test for recovery after 10+ failures**
Test that `EventStreamWorker` continues retrying after 10 failures and recovers when the source returns.

- [ ] **Step 2: Run test to verify failure**
Run: `py -m pytest tests/test_event_worker.py -v`

- [ ] **Step 3: Remove permanent self-disable and implement milestone logging**
Update `EventStreamWorker.run()` to capped backoff (15s) and remove the `self._running = False` exit on `MAX_CONSECUTIVE_FAILURES`.

- [ ] **Step 4: Run tests**
Run: `py -m pytest tests/test_event_worker.py -v`

- [ ] **Step 5: Commit**
```bash
git add src/system/event_worker.py tests/test_event_worker.py
git commit -m "system: enable persistent event stream retries (#82)"
```

---

### Task 3: MCP 405 Fix & Handshake (A3)

**Files:**
- Modify: `src/mcp_server.py`
- Test: `tests/test_mcp_handshake.py` (or extend #76 tests)

- [ ] **Step 1: Write/Run live handshake test for `daemon_fsm`**
Verify the 405 error exists when opencode tries to connect to the FSM server on 4097.

- [ ] **Step 2: Fix transport registration**
Investigate `src/mcp_server.py` for route collisions between Prometheus metrics (`/metrics`) and the MCP JSON-RPC endpoint. Align with `mcp` library's expected ASGI/SSE mount patterns.

- [ ] **Step 3: Verify handshake passes**

- [ ] **Step 4: Commit**
```bash
git add src/mcp_server.py
git commit -m "mcp: fix 405 transport error on port 4097 (#82)"
```

---

### Task 4: Quota-Aware Cooldown (A4)

**Files:**
- Modify: `src/llm/worker.py` (OpencodeWorker/OllamaWorker)
- Modify: `src/autonomy/behavior_controller.py`
- Modify: `src/observability.py`
- Test: `tests/test_provider_health.py`

- [ ] **Step 1: Write failing test for quota-driven cooldown**
Mock LLM worker to return a quota error; verify `provider_health` gauge drops and `BehaviorController` switches to local fallback (extending the next boredom trigger).

- [ ] **Step 2: Run test to verify failure**

- [ ] **Step 3: Implement health update and cooldown logic**
(i) LLM workers catch quota/499 and call `update_provider_health(False)`.
(ii) `BehaviorController` checks `provider_health` before dispatching.

- [ ] **Step 4: Verify local fallback jokes**
Ensure `PetWindow._BOREDOM_FALLBACK_JOKES` are served when unhealthy.

- [ ] **Step 5: Commit**
```bash
git add src/llm/ src/autonomy/ src/observability.py
git commit -m "autonomy: implement quota-aware provider health cooldown (#82)"
```

---

### Task 5: Audit & Cleanup (B)

**Files:**
- Modify: `src/system/event_worker.py`
- Modify: `src/ui/pet_window.py`
- Modify: `data/daemon_config.json`
- Modify: `src/config.py`

- [ ] **Step 1: Remove dead LSP signals**
Remove `lsp_error_detected`/`lsp_error_cleared` from `EventStreamWorker` and `PetWindow`.

- [ ] **Step 2: Prune unused config keys**
Inventory keys in `data/daemon_config.json` and `src/config.py`. Remove any not referenced in `src/`.

- [ ] **Step 3: Verify boot stability**
Ensure no `KeyError` on startup.

- [ ] **Step 4: Commit**
```bash
git add data/daemon_config.json src/config.py src/system/event_worker.py src/ui/pet_window.py
git commit -m "chore: prune dead LSP signals and unused config keys (#82)"
```

---

### Task 6: Animator Action Alignment (B)

**Files:**
- Modify: `src/animator.py`
- Test: `tests/test_animator.py`

- [ ] **Step 1: Inventory actions and emotion profiles**
Compare `EMOTION_PROFILES` against available animation actions.

- [ ] **Step 2: Remove orphan actions and align 9-emotion set**
Remove actions not used by any emotion or system path.

- [ ] **Step 3: Run full test suite gate**
Run: `py -m pytest tests/ -v`
Expected: Green, < 50s.

- [ ] **Step 4: Commit**
```bash
git add src/animator.py
git commit -m "animator: align actions with emotion profiles (#82)"
```

---

### Task 7: Observability Gaps (C)

**Files:**
- Modify: `src/observability.py`
- Modify: `src/system/event_worker.py`
- Modify: `src/autonomy/behavior_controller.py`

**Interfaces:**
- Produces: New Prometheus metrics: `event_stream_state`, `event_stream_retries_total`, `boredom_fires_total`, `llm_quota_errors_total`.

- [ ] **Step 1: Add new metrics to `DaemonMetrics`**

- [ ] **Step 2: Instrument triggers and retries**
(i) Increment `boredom_fires_total` in `BehaviorController`.
(ii) Update `event_stream_state` and increment retries in `EventStreamWorker`.
(iii) Increment `llm_quota_errors_total` in LLM workers.

- [ ] **Step 3: Demote boredom log volume**
Change "Boredom query triggered" log level to `DEBUG` for fallbacks.

- [ ] **Step 4: Final verification**
Check `http://localhost:4097` (metrics endpoint) for the new series.

- [ ] **Step 5: Commit**
```bash
git add src/observability.py src/system/event_worker.py src/autonomy/behavior_controller.py
git commit -m "observability: instrument event stream and boredom gaps (#82)"
```
