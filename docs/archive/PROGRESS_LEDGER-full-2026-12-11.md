# Global Project Progress Ledger

**Location**: `docs/PROGRESS_LEDGER.md` — used for all tasks in the project
**Purpose**: Track TODO item completion across all development work, surviving compaction and task re-dispatch
**Pattern**: Each todo item tracked with status, plan doc reference, and commit range

---

## Task Tracking Format

```markdown
### Task N: <task description>
- **Plan doc**: `<path-to-plan-file.md>`
- **Status**: `<complete|pending|cancelled>`
- **SDD ledger updated**: `<Yes|No>`
- **Tests**: `<passing/total> passing`
- **Commits**: `<sha-range>`
- **Rulings**: `<one-line ruling summary if any>`
- **Findings parked**: `<count>` (if any)
```

---

## Current Task Status

### Task 8: Agents P0 optimization (slim AGENTS.md, manifest, stubs, build)
- **Plan doc**: approved proposal in session 2026-12-11 ("what would you do to optimize…")
- **Status**: **complete**
- **SDD ledger updated**: Yes
- **Tests**: docs/manifest change — manifest `test_fast` subset + YAML/spec syntax verified (see memory entry)
- **Commits**: branch `task-agents-slim-p0` (uncommitted at time of writing)
- **Rulings**: Full AGENTS archived at `docs/archive/AGENTS-full-2026-12-11.md`; `build.ps1` delegates to `daemon.spec`; parent `Project\AGENTS.md` scope-guarded, not deleted

### Task 1: Fix 8 test failures (schema validation + tier merging logic)
- **Plan doc**: `docs/superpowers/plans/2026-09-05-architecture-fixes.md`
- **Status**: **complete**
- **SDD ledger updated**: Yes
- **Tests**: 29/29 passing (test_brain_load, test_brain_schema_dynamic, test_memory_manager_vectors, test_plugin_system)
- **Commits**: f1b9dc94756e34d9073bf13d271e210812474193
- **Rulings**:
  - Task 1 changes to memory_manager.py will be refactored into PersistenceLayer in Task 2
  - Task 2 MUST complete before Task 3 (PetWindow decomposition affects PyInstaller spec)
  - Task 2 creates plugin integration points; Task 4 implements the plugin system
  - Task 3 spec updated to include STT dependencies from Task 4

### Task 2: Complete PetWindow decomposition
- **Plan doc**: `docs/superpowers/plans/2026-09-05-architecture-fixes.md`
- **Status**: pending
- **Dependencies**: Task 1 (memory_manager fixes preserved in PersistenceLayer)
- **Target**: Reduce PetWindow from ~2300 lines to ~500 lines

### Task 3: Implement Packaging & Distribution pipeline
- **Plan doc**: `docs/superpowers/specs/2026-08-22-packaging-and-distribution-design.md`
- **Status**: pending
- **Dependencies**: Task 2 (PetWindow decomposition complete first)
- **Target**: PyInstaller build + Onboarding Wizard + Inno Setup installer + Auto-Updater CI/CD

### Task 4: Plugin Architecture + Multi-Pet + Voice Interaction
- **Plan doc**: `docs/superpowers/specs/2026-08-22-multi-layer-interaction-architecture-design.md`
- **Status**: pending
- **Dependencies**: Task 2 (provides plugin integration points in pet_window.py)
- **Target**: Dynamic plugin loading, multi-pet support, STT wake word

### Task 5: Remove Firebase — fully offline memory/brain, no sign-in
- **Plan doc**: none (directive-driven; Google sign-in plan superseded and deleted)
- **Status**: complete (via PR #40 squash merge, branch `task-5-offline-no-firebase`)
- **SDD ledger updated**: Yes
- **Tests**: 905 passed, 2 skipped in 34.6s (gate: green + <50s)
- **Commits**: PR #40 (single squash commit on master)
- **Rulings**:
  - Memory/brain/diary are local JSON only; LLM provider is the only network peer
  - Brain defaults seeded locally at boot (`_seed_local_brain`); no accounts, no login dialog
  - Diary-compaction tests made time-of-day invariant (noon-anchored timestamps)
  - `test_history_cap_enforced` 18.5s → 0.03s (pass coalescer like production)
  - Historical dated docs (dev-memory log, `memory/archive/*`, dated superpowers plans/specs, `ARCHITECTURE_REVIEW.md` body) retained as history with superseded banners where present-tense

---

### Task 6: opencode v2 migration + local observability routes
- **Plan doc**: none (directive-driven from user bug report 2026-12-11)
- **Status**: complete (via PR squash merge, branch `task-6-opencode-v2-observability`)
- **SDD ledger updated**: Yes
- **Tests**: 912 passed, 2 skipped in 22.3s (gate: green + <50s)
- **Commits**: PR squash merge (single commit on master)
- **Rulings**:
  - opencode v2 API only (`/api/*`, async prompt + wait + poll, Basic auth via pinned server password); v1 endpoints removed
  - Observability is local-only on port 4097 (`/metrics`, `/health`); no external Prometheus/Grafana
  - LangChain/LangGraph rejected: existing `src/llm` gateway/orchestrator/contracts already cover it, opencode is the agent harness
  - `save_config` serialized (lock + snapshot) after a concurrent-save race truncated `daemon_config.json`

### Task 7: Settings audit — fix broken wiring, remove dead toggles
- **Plan doc**: none (directive-driven audit 2026-12-11; consumer map via subagent + manual trace)
- **Status**: complete (via PR squash merge, branch `task-7-settings-audit-fixes`)
- **SDD ledger updated**: Yes
- **Tests**: 916 passed, 2 skipped in 27.5s (gate: green + <50s)
- **Commits**: PR squash merge (single commit on master)
- **Rulings**:
  - Removed dead toggles `feature_activity_tracking` + `feature_autonomous_behavior` (no runtime consumer anywhere)
  - `feature_*` save path repaired (NESTED_TO_FLAT mappings added); gates enforced in handlers that bypassed `_is_tool_allowed` (`query_semantic_memory`, `lsp_*`, `uia_get_window_tree`)
  - Mode tab wired to ModeManager (`current_mode` passed in, `pet_mode` applied on save); opacity slider now live-applies via `setWindowOpacity`; chattiness propagates to BehaviorController live
  - Cancel-restore covers tts_enabled/tts_voice_id; voice checkbox + Ollama URL emit live preview; provider switch starts/stops EventStreamWorker; Ollama URL/model edits recreate its manager
  - `OPENCODE_SERVER_URL` wired through worker/EventStreamWorker/daemon spawn (was saved-but-dead)
  - `test_config_cache` isolation fixed: unpatched `config_set` async saves were truncating the real `daemon_config.json` during test runs (root cause of two truncations; restored from template)

### Task 8: Legacy cleanup — braced paths, v1 migration, dead code
- **Plan doc**: none (directive-driven; audit backlog in `TODO.md` for later work)
- **Status**: complete (via PR squash merge, branch `task-8-legacy-cleanup`)
- **SDD ledger updated**: Yes
- **Tests**: 917 passed, 2 skipped in 40.5s (gate: green + <50s)
- **Commits**: PR squash merge (single commit on master)
- **Rulings**:
  - `{pet_id}` path templates now formatted at PetWindow call sites; live data copied braced→unbraced and restart-proofed (counts unchanged) before braced originals deleted
  - `BrainStore._migrate_v1_data` + legacy `.daemon_memory*.json` + stale `.daemon_thoughts.log` deleted after proof; dead `metrics_handler` removed
  - Risky-keyword typing branch no longer transitions to removed `PetState.SHAKING` (crashed on every risky keyword; regression test added)
  - Full audit findings recorded in `TODO.md` (18 items) for post-goal work

## Global Constraints (binding authority)

- **Test Gate**: All tests must pass (`py -m pytest tests/ -v`) and complete in < 50 seconds
- **No DEFAULT_CONFIG**: New config keys require `data/daemon_config.json` update or migration script
- **PetWindow in tests**: Use `safe_pet_window` fixture; manual init leaks timers/threads
- **Import Boundaries**: `ui → autonomy → {llm, system}` — no reverse imports
- **RAG System**: Already complete — do not modify embedding engine or retriever. Memory/brain are local-only (Firebase removed 2026-12-11); no sign-in, no cloud sync
- **God Object**: PetWindow decomposition in progress — BehaviorController extracted (Phase 52)

---

## Rulings Record

| Finding | Ruling | Why |
|---------|--------|-----|
| Task 1 memory_manager changes → PersistenceLayer | Preserve logic in current location, Task 2 refactors | Task 2 needs the sync_to_local logic for its PersistenceLayer |
| Task 2 before Task 3 | Task 2 completes first | PetWindow decomposition affects PyInstaller spec configuration |
| Plugin integration points | Task 2 creates; Task 4 implements | Task 2 defines hooks in pet_window.py; Task 4 builds plugin system |
| Task 3 spec STT deps | Include from Task 4 | Auto-updater and build pipeline need STT dependency knowledge |

---

## Usage

1. **Before starting any task**: Check `docs/PROGRESS_LEDGER.md` for current status
2. **After completing a task**: Update this ledger with:
   - Task status (complete/pending/cancelled)
   - Plan doc reference
   - Test results
   - Commit range (if applicable)
   - Any rulings made
3. **Before committing**: Verify no open Critical/Important findings
4. **Cross-session**: Trust the ledger and `git log` over recollection

---

**This file replaces per-plan SDD workspaces for global tracking.**
Per-plan directories at `.superpowers\sdd\` may still exist for individual plan artifacts,
but all TODO item tracking for the project goes through this global ledger.

**Update protocol**: Append new task sections above; never remove existing entries.
Record rulings immediately — they are the binding authority for dependent tasks.