# Daemon — Agent Instructions (router)

Transparent always-on-top Windows desktop companion (PyQt6) named **Daemon**:
reacts to APM / active window / typing, floats an interface to the `opencode`
multi-agent CLI, local-only memory (no accounts, no cloud sync).

**This file is the always-loaded core.** Deep detail lives in
`docs/archive/AGENTS-full-2026-12-11.md` (load only the section you need) and
`docs/GITHUB_AGENT_GOVERNANCE.md` (GitHub chief/worker protocol).
Machine-readable commands: `.agent/manifest.yaml`.

## Session defaults

- **Always use these skills, every session and every task — do not wait to be
  asked:** invoke **Superpowers** process skills first (the
  `using-superpowers` rule: load the relevant skill before any response or
  action, brainstorming/systematic-debugging before building/fixing), work in
  **Ponytail** mode (smallest complete change, deletion over addition), and
  respond in **Caveman Full** (terse, technical substance kept). Only an
  explicit user instruction ("stop ponytail", "normal mode", …) overrides this.
- **Before anything:** read `memory/project-dev-memory.md` (built work, next
  steps, pitfalls) — the single canonical ledger (`docs/PROGRESS_LEDGER.md` is
  now a stub pointing there). After a task, append the result there.
- **Codebase questions / cross-module changes:** Graphify first —
  `graphify query "<q>"`, `graphify path "<A>" "<B>"`, `graphify explain "<c>"`;
  `graphify-out/GRAPH_REPORT.md` only for broad review. Skip only for stale-graph
  tasks. After code changes: `graphify update .`
- Working dir / git root: `C:\Users\ponna\Project\Daemon`. Python: `py` (never
  `python`/`python3`). Stack: Python 3.14, PyQt6, pynput, ctypes, requests,
  comtypes, Pillow, pyttsx3. Test count is drift-prone — trust the last full run
  in `memory/project-dev-memory.md`, not a number copied here.

## Hard invariants (always loaded, never optional)

- **Package boundaries:** `ui → autonomy → {llm, system}`. `system` must not
  import `ui`/`llm`; `llm` must not import `ui`; `autonomy` must not import `ui`.
  Enforced by `tests/test_package_layout.py`. Prefer `src.ui.X`/`src.system.X`
  over legacy root wrappers.
- **Tests:** never instantiate `PetWindow()` raw in tests (Qt timer/thread
  pollution, port-4097 clashes, 15s+ hangs). Use `safe_pet_window`
  from `tests/conftest.py`. Pre-commit gate:
  `py -m pytest tests/ -v` green **and < 50s**; fix failures locally first.
  Inner loop: affected tests only (see manifest), full suite before commit.
- **Git:** branch `task-<N>-<slug>`, squash-merge to `master`, delete branch.
  Never commit directly to `master`; no AI assistant names in commits.
- **Strict config:** there is **no `DEFAULT_CONFIG`**. A new config key requires
  updating `data/daemon_config.json` (or a migration) or boot crashes with
  `KeyError`. Config values patch `src/constants.py` at startup via `setattr`.
- **Emotions are system-driven only.** LLM may drive physical animations
  (`change_visual_state`) but never set emotions, colors, or eye states.
  `EMOTION_PROFILES` in `src/animator.py` is the emotion source of truth.
- **MCP consent:** intrusive tools are gated (`CONSENT_TOOL_MAP` /
  `FEATURE_TOOL_MAP` in `src/mcp_server.py`, port 4097); blocked calls return
  `-32001` and must never surface raw JSON errors to the UI. Writes are
  sandboxed to `data/` (`src/utils/security.py`).
- **Brain:** `src/brain_schema.py` locked fields (🔒) silently drop LLM updates;
  check the schema before adding fields.
- **Threads:** reinstantiate `OpencodeWorker` per query (worker per query,
  but chat + autonomous triggers share one OpenCode session per run via
  `OpenCodeSessionManager`, on by default; `DAEMON_REUSE_OPENCODE_SESSIONS=0`
  restores per-message sessions; refill/summary/code-scan stay ephemeral via
  `ephemeral=True`); store refill workers in
  `self._refill_workers[...]` before `start()`; never reuse a finished `QThread`;
  cross-thread via Qt signals only.

## GitHub governance (summary — full protocol in `docs/GITHUB_AGENT_GOVERNANCE.md`)

- GitHub Issues + Projects v2 are the intended queue; Project
  membership/Status/Priority are **NOT VERIFIED** until read back live — never
  infer `Ready`/`In Progress`/`Done` from labels or files.
- Exactly one primary route per issue: `chief` XOR `worker`; `human` only with
  `chief`; `metadata-bootstrap` only with `worker` (metadata setup only, never
  implementation).
- No automatic agent dispatch: no label/Project/Action/comment triggers a model.
  The human starts/schedules sessions manually.
- Chief does research/design/review and certifies Definition of Ready; Chief does
  not implement product code. Worker implements, tests, opens draft PRs, escalates
  via `REQUEST FOR CHIEF`. Default branch: `master`.

## Task contract

One issue = one outcome. Before implementing, pin down: goal + user impact,
in-scope / out-of-scope files, verify command(s) from `.agent/manifest.yaml`,
done criteria, NOT-RUN items. Branch name is the claim. Handoff evidence goes in
the PR/issue: exact SHA, commands + exits, failures, risks, rollback — a claim
without evidence does not count.

## Commands

Canonical list: `.agent/manifest.yaml` (test-fast, test-full, run, build,
graphify, sync-skills, status, handoff, smoke). Packaging: `build.ps1`
delegates to `daemon.spec` (`assets/` + `src/` datas;
`assets/daemon_config_template.json` is required at runtime by
`src/config.py`); smoke-test the exe with `scripts/smoke_packed.ps1`.
Generated MCP/count tables: `docs/generated/agent-tables.md` (regenerate with
`py scripts/generate_agent_docs.py`; drift-checked by `tests/test_agent_docs.py`).
Structured handoff block: `.agent/handoff-template.yaml`.

## Deep reference index → `docs/archive/AGENTS-full-2026-12-11.md`

Load the matching section only; code is truth when counts/examples drift:

| Need | Archive section |
|---|---|
| Boot/shutdown sequence, two timers | End-to-End Architecture, Core Loop |
| User / autonomous / refill pipelines, TTS | Data Flow Pipelines |
| 15 FSM states, 9 emotions, backoff | FSM States, Emotion Engine, Engagement Tracker |
| MCP tools, consent tiers, endpoints | MCP Server, Memory Architecture, ThoughtPool |
| File map, storage paths, config example | File Map, Local Storage Paths, Configuration |
| Pitfalls, past bugs, roadmap, threading | Key Pitfalls, Critical Bugs, Threading Model, Troubleshooting |

## Reusable skills (`agent-skills/<name>/SKILL.md`)

Load the relevant one before the task: `run-tests` (pre-commit gate),
`git-workflow` (squash flow), `add-mcp-tool` (`@app.tool()` + consent map +
config key), `add-emotion` (enum + `EMOTION_PROFILES`). After editing a skill,
fan out with `bash scripts/sync-agent-skills.sh` (also regenerates
`CONVENTIONS.md`).

<!-- generated-stubs: GEMINI.md, .opencode.md, .hermes.md and
     .github/copilot-instructions.md are thin discovery stubs pointing here.
     Edit this file, not the stubs. -->
