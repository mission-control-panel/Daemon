# Daemon — Stabilize, Audit, Observe (S-A-O) Design

Date: 2026-12-19
Author: chief agent session (Opus)
Status: pending approval

## Intent and why

Daemon's live logs show three operational pathologies that dominate log volume and
LLM spend: boredom triggers firing every ~30s while idle (541 in the 2026-12-16 log),
the event stream dying permanently after 10 connection failures, and 228
"Free usage limit reached" opencode quota errors feeding into ~1089 HTTP 499s.
The user asked for the full pipeline: fix what's broken (A), prune what's dead and
add what's missing (B), and make it measurable (C) — in that order, single branch,
PR + squash-merge to `master`.

## Goals

- A1: Idle-period boredom cadence follows exponential backoff; backoff resets only
  on actual user activity (APM > 0 / typing), not on passive window-title changes.
  Boredom-driven LLM calls pause while the provider is unhealthy or quota-exhausted;
  local fallback jokes (`pet_window._BOREDOM_FALLBACK_JOKES`) carry the idle period.
- A2: `EventStreamWorker` survives long provider outages (boot race, respawn,
  restart) instead of permanently self-disabling after 10 failures; log noise drops
  to milestone lines.
- A3: opencode's MCP client connects to our MCP server (port 4097) without the
  "Method Not Allowed (HTTP 405)" transport error (`daemon_fsm` server).
- A4: Quota-exhausted / failed LLM responses set the existing `provider_health`
  gauge unhealthy and engage a bounded autonomous-trigger cooldown; 499 churn
  caused by boredom preemption stops once A1 lands (verify, don't over-fix).
- B: Prune dead code (candidates below) and align animations/actions/emotions;
  add at most one small new feature (owner decision, see open questions).
- C: Close observability gaps — add the few missing metrics, demote spammed INFO
  lines to DEBUG, verify the metrics endpoint actually serves.

## Non-goals

- No new art assets, new emotions, or new MCP tool surface beyond what B requires.
- No changes to package boundaries, brain schema, or consent maps.
- No rework of the opencode serve side (external); only Daemon-side handling.
- No release/packaging changes.

## Anti-goals (failures)

- Boredom still firing < 1/min after 10 minutes idle with no user activity.
- Event stream permanently dead after a provider restart without a config round-trip.
- New config keys added without updating `data/daemon_config.json` (boot KeyError).
- Test suite > 50s or any `PetWindow()` raw instantiation in new tests.

## Constraints

- `ui → autonomy → {llm, system}` boundaries enforced by `tests/test_package_layout.py`.
- No `DEFAULT_CONFIG` — new keys require config-file + `src/config.py` mapping updates.
- Emotions stay system-driven (animator `EMOTION_PROFILES` is the source of truth).
- Python invoked as `py`; pre-commit gate `py -m pytest tests/ -v` green and < 50s.
- Branch `task-<N>-<slug>` → squash-merge to `master`, no AI names in commits.

## Findings that shaped the design

- `src/ui/pet_window.py:2914 _trigger_boredom_query` — the spam source. A 30s
  QTimer (`_boredom_timer_ms = BOREDOM_TIMEOUT_SEC * 1000`, config value 30)
  re-fires itself on every trigger; it is separate from the backoff logic in
  `src/autonomy/behavior_controller.py:394-423` (P4, idle >= 60s, exponential
  backoff that resets on `_is_context_stable` failure — i.e. any window-title
  change). Two overlapping boredom paths exist.
- `src/system/event_worker.py:77` — `MAX_CONSECUTIVE_FAILURES = 10` then
  `self._running = False` forever; restarts only happen on provider/config
  changes (`pet_window.py:1597-1619`). Boot races past ~120s of failed retries
  kill the stream for the session.
- `src/observability.py` — a full Prometheus suite **already exists and is live**:
  `init_observability()` called at `daemon.py:231`, metrics + health served on
  the MCP port (`src/mcp_server.py:318-350`), `record_autonomous_trigger` wired
  into `behavior_controller.py`. Phase C is gap-filling, not a new stack.
- opencode serve log: 405 on `daemon_fsm` MCP connect (our server), 228 quota
  errors, 1089 HTTP 499s.
- `event_worker.py:100-102` — `lsp_error_detected` / `lsp_error_cleared`
  signals are declared but can never fire in opencode v2 (documented in-file);
  prime dead-code candidates.

## Approach options considered

- **A-only** (stabilize): highest value-per-line but leaves dead code and
  unmeasured systems; user rejected by asking for all three.
- **B-first** (audit/cleanup before fixes): risk — pruning while the system is
  still unstable mixes behavioral changes with bug fixes in one diff, and
  cleanup verdicts are harder to justify without stable metrics. Rejected.
- **C-first** (observability first): metrics exist already; measuring the same
  broken behavior just gives nicer numbers before the fix. Rejected.
- **Chosen: A → B → C in one branch, ordered commits.** Fixes stabilize the
  system, pruning happens against stable behavior, and new metrics instrument
  the final state so future regressions are visible. Each phase is a
  separately reviewable commit group.

## Phase A — stabilize (commit group 1)

- A1 Boredom: make `behavior_controller` P4 the single boredom authority.
  (i) Reset `_idle_backoff_seconds` to base only when user activity occurs
  (APM > 0 or recent typing event), not on passive context-signature change;
  context change still refreshes the context snapshot but must not defeat
  backoff. (ii) Remove or delegate the duplicate `pet_window` 30s QTimer
  boredom path so one mechanism exists — builder to confirm which path the
  logs prove is live (the "Boredom query triggered" line is the pet_window
  one) and delete the dead path rather than the live one. (iii) Before any
  boredom LLM dispatch, check `update_provider_health` state; when unhealthy,
  serve local fallback jokes and extend the interval (no LLM spend).
- A2 Event stream: remove permanent self-disable. Keep the retry loop alive
  with capped backoff (15s), log at milestones (failures 1, 5, 20, 50), and
  emit a `stream_offline`/`stream_recovered` signal pair so `pet_window` can
  surface state if needed. Existing config-change restart hooks stay.
- A3 MCP 405: investigate the transport path/registration mismatch between
  opencode's MCP client config and our server mount on 4097
  (`src/mcp_server.py:318-350` serves metrics + MCP on one port). Fix so the
  live handshake test (added in #76) passes with the daemon_fsm server
  registered in opencode.
- A4 Quota/499: on quota-exhausted or repeated LLM failure, mark the provider
  unhealthy (existing gauge) and engage a bounded cooldown on autonomous LLM
  triggers (local content only until healthy again). Verify 499 volume drops
  after A1; only add cancel-path fixes if the residual is still material.

## Phase B — audit & prune (commit group 2)

Inventory, then delete-or-consolidate with evidence in the PR:
- Dead code: `lsp_error_detected`/`lsp_error_cleared` signals + their
  `pet_window` handlers; the duplicate boredom path (whichever A1 kills);
  unused config keys (diff `data/daemon_config.json` against `src/config.py`
  mappings and live reads); unused MCP tools in
  `CONSENT_TOOL_MAP`/`FEATURE_TOOL_MAP` that no opencode agent calls;
  unused `animator` actions not referenced by any emotion/action path.
- Feature audit: list every response-manager pool, TTS line, joke list, and
  autonomous mode; flag what is unreachable in practice (e.g. coding-mode
  paths the owner never enables) — deletion requires owner confirmation,
  demotion to dormant (config flag, off) does not.
- Animations/actions: align `animator.py` actions with the 9-emotion
  `EMOTION_PROFILES` set (remove orphans, keep the 9). No new art assets.
- New feature (max one, owner decision): suggested default — a
  "do-not-disturb while provider unhealthy" indicator state, implemented as
  an FSM/emotion expression of the A4 cooldown, not a new subsystem.

## Phase C — observability gaps (commit group 3)

- Add metrics: `event_stream_state` gauge (online/offline/disabled),
  `event_stream_retries_total`, `boredom_fires_total`,
  `llm_quota_errors_total`; wire into `DaemonMetrics` and the existing
  record_* helpers. No new config keys.
- Demote `Boredom query triggered` (pet_window:2916) to DEBUG when the local
  fallback path is taken; keep INFO when an LLM dispatch actually happens.
- Verify `http://localhost:4097` metrics endpoint serves the new series
  (extend the live-handshake test from #76, not a new test file if possible).
- New tests follow the suite's existing patterns (no raw `PetWindow()`;
  use `safe_pet_window`); keep the gate < 50s.

## Test plan (summary — details in the plan)

- A1: unit test for backoff-never-resets-on-context-change + resets-on-APM;
  boredom timer single-path check.
- A2: `EventStreamWorker` against a fake flaky server: survives >10 failures,
  logs at milestones, recovers when the server returns.
- A3: MCP handshake test covering the daemon_fsm registration.
- A4: provider-unhealthy path serves local jokes, no LLM call (mock LLM
  worker, `streaming=False` per #81 test pattern).
- Full gate: `py -m pytest tests/ -v` green < 50s before commit.

## Rollback

One branch, ordered commits per phase; revert per commit group. No config
schema changes, no data migrations.

## Left to the builder

- Exact deletion list for B (from the inventory), with owner sign-off on
  anything user-visible.
- Which boredom path A1 keeps (log evidence decides).
- Milestone/label naming for new metrics (must stay consistent with the
  existing `daemon_*` prefix in `DaemonMetrics`).
- Branch number for `task-<N>-<slug>`.
