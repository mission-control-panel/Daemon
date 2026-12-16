# Pet Animations (Emotion Prune + 4 Actions + Super Saiyan) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Cut emotions 9→5 basics, add self-triggerable actions `power_up` (Super Saiyan), `dance`, `stretch`, `laugh`, and a dev screenshot script so the look is visually reviewed (agent + owner sign-off) before merge.

**Architecture:** Existing layers untouched in shape: emotions stay `EMOTION_PROFILES` data in `src/animator.py` driven by `BehaviorController._evaluate_emotion`; actions stay `ActionLayer` transforms in `src/action_layer.py` (both duplicated `EXPRESSION_ACTIONS` registries synced); `power_up` gold visuals are renderer-side in `src/ui/pet_renderer.py` keyed by action name (the `look_away` precedent). Screenshots reuse the real `PetRenderer` offscreen from a dev script — no shipped preview UI.

**Tech Stack:** Python 3.14 (`py`), PyQt6 (QPainter/QPixmap, offscreen), pytest. Windows PowerShell.

**Spec:** `docs/superpowers/specs/2026-12-16-pet-animations-design.md`

## Global Constraints

- Branch `task-74-pet-animations` (verify 74 is next free: last ledger entry is `task-73-quota-backoff`; check `git log --oneline -5` + `git branch` first, bump if taken), squash-merge to `master`, never commit to `master`, no AI names in commits.
- Python is always `py` (never `python`/`python3`). Working dir `C:\Users\ponna\Project\Daemon`.
- Pre-commit gate: `py -m pytest tests/ -v` green **and < 50s**; inner loop = affected tests only.
- Never instantiate `PetWindow()` raw in tests — use `safe_pet_window` from `tests/conftest.py`.
- Emotions are system-driven only; LLM may trigger physical actions, never emotions/colors/eyes.
- New actions register in BOTH `src/action_layer.py:EXPRESSION_ACTIONS` and `src/mcp_server.py:EXPRESSION_ACTIONS` (they must stay equal).
- No new config keys (new durations are constants-only, like `jump`/`flip`). No `DEFAULT_CONFIG` exists.
- Package boundaries `ui → autonomy → {llm, system}` (`tests/test_package_layout.py`).
- `previews/` output is gitignored and never committed. Owner PNG sign-off is a merge gate (Task 4 stop point).
- After code changes: `graphify update .`; append result to `memory/project-dev-memory.md`.

## Review Focus

- `power_up` active during SLEEP / DEVASTATED / rotated PERIMETER: hair+aura follow pet transform, early-return eyes unchanged, no crash — pinned in Task 3 renderer tests.
- LLM/MCP triggers a new action with the hard-default 2000ms duration (not its constant): transform must stay bounded at t=0 and t≈duration — pinned in Task 2 boundary asserts.
- Plugin emotion profile/rules referencing a cut emotion: loader isolation, no boot crash — pinned by running `tests/test_plugin_system.py` in Task 1.
- Boredom pool firing `power_up` too often in live feel: NOT RUN live; Task 3 pins membership only, owner gate (Task 4) judges look, frequency judged post-merge.
- Offscreen screenshot rendering differs subtly from live GUI (fonts): owner sign-off on PNGs (Task 4) is the catch, not a test.

---

### Task 0: Branch setup

**Files:**
- None modified.

**Interfaces:**
- Consumes: `master` HEAD.
- Produces: branch `task-74-pet-animations` used by all later tasks.

- [ ] **Step 1: Verify clean base and create branch**

Run: `git status --porcelain` (only pre-existing `data/daemon_config.json` dirt allowed — leave it uncommitted), `git log --oneline -3`, then `git checkout -b task-74-pet-animations` (bump N if 74 taken).

- [ ] **Step 2: Confirm**

Run: `git branch --show-current` → `task-74-pet-animations`.

---

### Task 1: Prune emotions 9 → 5 (mirth, anger, fear, pathos, tranquility)

**Files:**
- Modify: `src/animator.py` (enum ~L86-95, profiles ~L160-211)
- Modify: `src/autonomy/behavior_controller.py` (`_evaluate_emotion` ~L587-624)
- Modify: `src/system/tts_worker.py` (`EMOTION_PROSODY` L23-33)
- Test: `tests/test_animator.py`, `tests/test_behavior_controller.py`, `tests/test_dialogue_feel.py`

**Interfaces:**
- Consumes: `Emotion(Enum)`, `EMOTION_PROFILES: dict[Emotion, EmotionProfile]`, `BehaviorController._evaluate_emotion(current_window=None) -> Emotion`, `EMOTION_PROSODY: dict[str, tuple[float,float]]`.
- Produces: `Emotion` ∈ {MIRTH, ANGER, FEAR, PATHOS, TRANQUILITY}; procrastination-domain windows → `ANGER`; `_window_switch_count` chain untouched (counter, `RAPID_WINDOW_SWITCH_THRESHOLD`, config mapping, plugin context field all stay).

- [ ] **Step 1: Write/update failing tests**

In `tests/test_animator.py`: `test_enum_len` → `assert len(Emotion) == 5`; `test_enum_values` expected set → `{"MIRTH","ANGER","FEAR","PATHOS","TRANQUILITY"}`; delete heroism/disgust/devotion/wonder cases and remove their rows from the parametrized tables (~L320, L344, L389, L405, L597-619, L718, L785 — executor greps `HEROISM|DISGUST|DEVOTION|WONDER` in the file and removes/replaces each; single-fire decay cases remaining: none of the kept 5 decay except none — keep decay test only if a kept profile uses it, else delete that test).

In `tests/test_behavior_controller.py` (`TestBehaviorControllerEmotionEvaluation`):
- `test_devotion_high_apm` → rename `test_high_apm_falls_through_to_mirth`: APM 80, window `""` → `Emotion.MIRTH`.
- `test_wonder_rapid_switches` → rename `test_rapid_switches_fall_through_to_mirth`: `_window_switch_count=5`, window `""` → `Emotion.MIRTH`.
- Add `test_procrastination_is_anger`: read first entry of `PROCRASTINATION_DOMAINS` from `src/autonomy/behavior_controller.py` constants, pass it as window title → `Emotion.ANGER`.
- Lines ~340/355 patch `_evaluate_emotion` returning `Emotion.DEVOTION`: read those tests first, replace with a kept emotion preserving the assertion's intent (MIRTH unless the test is emotion-specific).

In `tests/test_dialogue_feel.py`: add exact-set assert `set(EMOTION_PROSODY) == {"MIRTH","ANGER","FEAR","PATHOS","TRANQUILITY"}`.

- [ ] **Step 2: Run tests to verify they fail**

Run: `py -m pytest tests/test_animator.py tests/test_behavior_controller.py tests/test_dialogue_feel.py -q`
Expected: FAIL (enum len/set, DEVOTION/WONDER behavior expectations, extra prosody keys).

- [ ] **Step 3: Implement prune**

`src/animator.py`: delete `DISGUST, DEVOTION, HEROISM, WONDER` enum members + their `EMOTION_PROFILES` entries. Do not touch `pupil_shape`/heart renderer code.

`src/autonomy/behavior_controller.py`: in `_evaluate_emotion`, delete the WONDER branch (rapid-switch check) and DEVOTION branch (APM>60); change procrastination branch `return Emotion.DISGUST` → `return Emotion.ANGER`. Keep `_window_switch_count` increment/reset and plugin context field exactly as-is.

`src/system/tts_worker.py`: delete `"DISGUST"`, `"DEVOTION"`, `"HEROISM"`, `"WONDER"` from `EMOTION_PROSODY`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `py -m pytest tests/test_animator.py tests/test_behavior_controller.py tests/test_dialogue_feel.py tests/test_plugin_system.py -q`
Expected: PASS (plugin isolation pinned here per Review Focus).

- [ ] **Step 5: Commit**

```bash
git add src/animator.py src/autonomy/behavior_controller.py src/system/tts_worker.py tests/test_animator.py tests/test_behavior_controller.py tests/test_dialogue_feel.py
git commit -m "refactor: prune emotions to 5 basics, procrastination maps to anger"
```

---

### Task 2: New actions `power_up`, `dance`, `stretch`, `laugh` (transforms + registration)

**Files:**
- Modify: `src/constants.py` (action durations ~L87-111)
- Modify: `src/action_layer.py` (`_load_defaults`, `EXPRESSION_ACTIONS`, `_get_action_transform`)
- Modify: `src/mcp_server.py` (`EXPRESSION_ACTIONS` L118-123)
- Test: `tests/test_action_layer.py` (existing style: module-level `def test_*`, `ActionLayer().trigger(...)`, `ActionLayer.get_transform(action)`)

**Interfaces:**
- Consumes: `ActionTransform(sx, sy, rot, ox, oy, opacity, hue_shift)`, `ActiveAction(name, duration_ms, elapsed_ms)`, `_get_action_transform(name, t_ms, dur_ms) -> ActionTransform`.
- Produces: durations `ACTION_POWER_UP_DURATION_MS=2200`, `ACTION_DANCE_DURATION_MS=1800`, `ACTION_STRETCH_DURATION_MS=1200`, `ACTION_LAUGH_DURATION_MS=1400`; both `EXPRESSION_ACTIONS` frozensets gain the 4 names and stay equal; `VALID_ACTIONS` (derived) includes them automatically.

- [ ] **Step 1: Write failing tests** (append to `tests/test_action_layer.py`)

```python
def _tr(name, t, dur):
    a = ActiveAction(name=name, duration_ms=dur, elapsed_ms=t)
    return ActionLayer.get_transform(a)

def test_new_actions_registered_and_synced():
    from src.mcp_server import EXPRESSION_ACTIONS as MCP_EXPR, VALID_ACTIONS
    layer = ActionLayer()
    for n in ("power_up", "dance", "stretch", "laugh"):
        assert n in EXPRESSION_ACTIONS and n in MCP_EXPR and n in VALID_ACTIONS
        layer.trigger(n)  # must not raise / must use constants default
    assert EXPRESSION_ACTIONS == MCP_EXPR

def test_dance_bounces_and_rocks():
    d = 1800
    assert _tr("dance", d // 8, d).oy < 0
    assert _tr("dance", d // 4, d).rot != 0

def test_stretch_elongates_at_midpoint():
    d = 1200
    mid = _tr("stretch", d // 2, d)
    assert mid.sy > 1.15 and mid.sx < 0.9

def test_laugh_fast_small_bounce():
    d = 1400
    assert _tr("laugh", d // 12, d).oy < 0

def test_power_up_buildup_then_burst():
    d = 2200
    early = _tr("power_up", 100, d)          # tremble phase: jitter, near-unity scale
    burst = _tr("power_up", int(d * 0.45), d)  # burst: grown
    assert burst.sx > 1.05 and burst.sy > 1.05
    assert abs(early.sx - 1.0) < 0.06

def test_new_action_transforms_bounded_at_extremes():
    for name, d in (("power_up", 2200), ("dance", 1800), ("stretch", 1200), ("laugh", 1400)):
        for t in (0, d - 1):
            tr = _tr(name, t, d)
            assert 0.5 < tr.sx < 1.6 and 0.5 < tr.sy < 1.6 and abs(tr.rot) < 60
```

(Import `EXPRESSION_ACTIONS, ActiveAction` at test top following file's existing imports.)

- [ ] **Step 2: Run to verify fail**

Run: `py -m pytest tests/test_action_layer.py -q`
Expected: FAIL (`power_up` etc. not in registries; identity transforms).

- [ ] **Step 3: Implement**

`src/constants.py`: add the 4 constants with spec values (constants-only — no `src/config.py`/template changes).

`src/action_layer.py`: add 4 entries to `_load_defaults()`; add 4 names to `EXPRESSION_ACTIONS`; add cases in `_get_action_transform` before the final identity return:

- `"dance"`: `ActionTransform(oy=-abs(sin(t*pi*4/dur))*10, rot=sin(t*pi*4/dur)*12)`
- `"stretch"`: `s=sin(p*pi)` → `ActionTransform(sx=1-0.25*s, sy=1+0.3*s)` (p = `_p(t, dur)`)
- `"laugh"`: `ActionTransform(oy=-abs(sin(t*pi*6/dur))*6, rot=10*exp(-t/600)*sin(t*pi*6/dur))`
- `"power_up"`: if `t < dur*0.35`: bucketed jitter like `"tremble"` (100ms buckets, `random.Random(bucket)`, ox∈[-2,2], oy∈[-1,1], rot∈[-3,3]); else scale follows `1.0 + 0.18*sin((t-dur*0.35)/(dur*0.65)*pi)` for sx/sy.

`src/mcp_server.py`: add `"power_up", "dance", "stretch", "laugh"` to `EXPRESSION_ACTIONS`.

- [ ] **Step 4: Run to verify pass**

Run: `py -m pytest tests/test_action_layer.py tests/test_mcp_action_routing.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/constants.py src/action_layer.py src/mcp_server.py tests/test_action_layer.py
git commit -m "feat: add power_up, dance, stretch, laugh actions"
```

---

### Task 3: `power_up` renderer visuals + boredom pool

**Files:**
- Modify: `src/ui/pet_renderer.py` (`_draw_pet` L58-109, `_draw_eyes` L211-301)
- Modify: `src/ui/pet_window.py` (boredom pool ~L2863)
- Test: `tests/test_pet_renderer.py` (follow its existing offscreen-render harness), `tests/test_pet_window_unit.py`

**Interfaces:**
- Consumes: Task 2's `power_up` action; `RenderContext(state, pet_x, pet_y, anim_tick, hyper_color_index, fall_velocity, wander_direction, bubble_text, drag_velocity_x, scale, action_stack=[ActiveAction...], animator=...)`; `PetState`.
- Produces: while a `power_up` action is in `ctx.action_stack`: gold aura ellipse + 5 gold hair spikes drawn inside the pet transform; teal circle pupils in the normal eye path; boredom pool includes the 4 new actions.

- [ ] **Step 1: Write failing renderer tests** (in `tests/test_pet_renderer.py`, using its existing pixmap-render helper pattern — read the file first and mirror it)

```python
def test_power_up_draws_gold_hair_above_body():
    # render IDLE + power_up at 50% elapsed onto transparent pixmap
    # count pixels in top region (above body rect) close to #FFD700 -> assert > 0

def test_power_up_no_gold_without_action():
    # same render without power_up -> gold-pixel count == 0 in top region

def test_power_up_teal_pupils_and_sleep_eyes_unchanged():
    # IDLE+power_up: at least one teal-ish pupil pixel near eye positions
    # SLEEP+power_up: renders without error (early-return eye path)
```

Pixel checks: convert pixmap to `QImage`, scan regions; gold = r>200,g>170,b<90 (approx `#FFD700`); teal = g>170,b>170,r<80 approx `#00CED1` region near eyes. Keep thresholds loose — antialiasing exists.

- [ ] **Step 2: Run to verify fail**

Run: `py -m pytest tests/test_pet_renderer.py -q -k power_up`
Expected: FAIL (no gold/teal pixels).

- [ ] **Step 3: Implement renderer visuals**

In `_draw_pet`, inside the transformed block (after `painter.scale(...)`, before/around `_draw_body`):

- Detect `pu = next((a for a in ctx.action_stack if a.name == "power_up"), None)`; if present compute `p = min(1.0, a.elapsed_ms / max(a.duration_ms,1))`.
- Aura (before body): gold `QColor("#FFD700")` alpha `int(140*sin(p*pi))`, brush ellipse centered `(0,0)` radii `(hw*1.4, hh*1.5)` where `hw,hh = PET_WIDTH//2, PET_HEIGHT//2` (local coords, matching `_draw_body`).
- Hair (after body+eyes+mouth, still inside transform): 5 triangles along top edge `y=-hh`: spike i spans x from `-hw + i*(PET_WIDTH/5)` … centers evenly spaced, base half-width ~`PET_WIDTH/10`, heights varied `[10, 15, 18, 13, 9]` px upward (`-hh-h`). Fill `#FFD700`, alternate spikes `#E6A817`; no pen. Draw with `QPainterPath` polygons.
- Body color: unchanged (no gold body).

In `_draw_eyes` normal path only: if any `power_up` active, override `pupil_color = QColor("#00CED1")` and force `pupil_shape = "circle"` (SLEEP/DEVASTATED early returns untouched).

- [ ] **Step 4: Boredom pool + test**

`src/ui/pet_window.py` ~L2863: pool becomes
`["PERIMETER", "shake", "spin", "look_away", "bounce", "wave", "nod", "stretch", "dance", "laugh", "power_up"]`.

Test in `tests/test_pet_window_unit.py` using `safe_pet_window` (never raw `PetWindow()`): stub `_should_fire_autonomous` → True, call `_on_autonomous_trigger_fired` with a fake event `SimpleNamespace(data={"mode": "boredom"})` 200 times with `random.seed(0)`, collect names from `window._action_layer.get_active()` plus PERIMETER transitions (clear stack between calls); assert `{"stretch","dance","laugh","power_up"}` ⊆ seen. Mirror existing fixtures/stubs in that file — read it first; if `_on_output_displayed` needs stubbing, stub it on the instance.

- [ ] **Step 5: Run to verify pass**

Run: `py -m pytest tests/test_pet_renderer.py tests/test_pet_window_unit.py -q`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add src/ui/pet_renderer.py src/ui/pet_window.py tests/test_pet_renderer.py tests/test_pet_window_unit.py
git commit -m "feat: Super Saiyan power_up visuals and wider boredom pool"
```

---

### Task 4: Dev screenshot script + visual iteration + OWNER GATE

**Files:**
- Create: `scripts/render_pet_previews.py`
- Modify: `.gitignore` (add `previews/`)
- Test: `tests/test_render_pet_previews.py`

**Interfaces:**
- Consumes: `PetRenderer.render(QPainter, RenderContext)`, `EmotionAnimator.set_emotion/update(dt_ms, pet_x, pet_y)`, `ActiveAction`, `PetState` (11 members), kept `Emotion` (5).
- Produces: CLI `py scripts/render_pet_previews.py [OUTDIR]` (default `previews/`), exit 0; module functions `render_pixmap(ctx) -> QPixmap` and `main(argv=None) -> int`; files `emotion_<name>.png`, `action_<name>_f<1|2|3>.png` (positioned actions suffixed `_positioned`), `state_<name>.png`.

- [ ] **Step 1: Write failing test** (`tests/test_render_pet_previews.py`)

```python
def test_render_one_emotion_png(tmp_path):
    import importlib.util, pathlib
    spec = importlib.util.spec_from_file_location("render_pet_previews", pathlib.Path("scripts/render_pet_previews.py"))
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    out = mod.render_case(tmp_path, "emotion", "anger")  # exact helper name/shape is executor's, keep this contract
    assert out.exists() and out.stat().st_size > 0
```

Contract to implement in Step 3: `render_case(outdir, kind, name, frame=0) -> Path` writing one PNG. Test must pass headless (follow `tests/conftest.py` Qt/offscreen setup — read it first; script sets `QT_QPA_PLATFORM=offscreen` before creating `QApplication` when run standalone).

- [ ] **Step 2: Run to verify fail**

Run: `py -m pytest tests/test_render_pet_previews.py -q`
Expected: FAIL (script missing).

- [ ] **Step 3: Implement script**

Structure (single file, dev tool):

- `os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")` before PyQt6 app creation; create one `QApplication([])` lazily in `render_pixmap`.
- Canvas: `QPixmap(200, 200)` filled transparent via `QImage(200,200,QImage.Format.Format_ARGB32)` + `QPainter`; `RenderContext(pet_x=80, pet_y=80, scale=2.0, bubble_text="", cursor_x=100, cursor_y=100, anim_tick=30, hyper_color_index=0, fall_velocity=0.0, wander_direction=1, drag_velocity_x=0.0, edge="bottom", facing="right", screen_rect=QRect(0,0,200,200), ...)` — fill remaining fields from the dataclass defaults; read `RenderContext` definition in `pet_renderer.py` for exact fields.
- Emotion cases: fresh `EmotionAnimator`, `set_emotion(<each kept>)`, prime `update(16, 100, 100)` ×25 (≈400ms) so particles exist; pass as `ctx.animator` and `ctx.emotion`.
- Action cases: all names from `src/mcp_server.py:EXPRESSION_ACTIONS` sorted; frames at 25/50/75% of each constants duration (`ActiveAction(name, dur, elapsed_ms=int(dur*f))`); animator = fresh at MIRTH primed a few ticks. Positioned five (`jump, float, dash, strut, teleport`) still rendered but files named `action_<name>_positioned_f<N>.png` (identity transform — motion is PetWindow-side; say so in module docstring).
- State cases: each `PetState` member, `anim_tick=30`.
- `render_case(outdir, kind, name, frame=0) -> Path`; `main(argv)` loops all cases, prints count, returns 0.

- [ ] **Step 4: Run test + script, inspect PNGs (agent visual pass)**

Run: `py -m pytest tests/test_render_pet_previews.py -q` → PASS.
Run: `py scripts/render_pet_previews.py` → exit 0, PNGs in `previews/`.
Then view (read tool) at minimum: all 5 `emotion_*.png`, `action_power_up_f*.png`, `action_dance_f2.png`, `action_stretch_f2.png`, `action_laugh_f2.png`, and one PERIMETER state frame. Judge: hair spikes visible above body and gold (not clipped by canvas), aura visible, teal pupils at burst frame, no stray shapes. If look is off, adjust spike heights/aura alpha in `pet_renderer.py` (Task 3 file) and re-run script — at least one iteration round or explicit "first pass good because …" note in commit/PR.

- [ ] **Step 5: STOP — owner sign-off gate**

Present `previews/` path to owner. Do not proceed to Task 5 merge steps until owner opens PNGs and approves (or requests tweaks → loop back to Step 4 adjustments). Record owner's approval in PR description.

- [ ] **Step 6: Commit**

```bash
git add scripts/render_pet_previews.py tests/test_render_pet_previews.py .gitignore
git commit -m "tools: offscreen pet preview screenshot script"
```
(Plus a follow-up commit if Step 4 changed renderer constants: `git add src/ui/pet_renderer.py && git commit -m "polish: tune power_up spikes/aura from previews"`.)

---

### Task 5: Full gate, docs/ledger, PR

**Files:**
- Modify: `memory/project-dev-memory.md` (ledger entry)
- Modify (only if drift): `docs/generated/agent-tables.md` via `py scripts/generate_agent_docs.py`

**Interfaces:**
- Consumes: Tasks 1-4 on branch; owner's PNG sign-off (Task 4 Step 5).
- Produces: squash-merged `master`; evidence block per `.agent/handoff-template.yaml`.

- [ ] **Step 1: Full suite gate**

Run: `py -m pytest tests/ -v`
Expected: PASS and < 50s under normal load (report actual count/time honestly if load-inflated, per ledger precedent).

- [ ] **Step 2: Docs drift + graphify + ledger**

Run: `py scripts/generate_agent_docs.py --check` (regen if exit 1, then re-run gate tests for docs). Run: `graphify update .`. Append ledger entry to `memory/project-dev-memory.md` (date, branch, what changed, verification numbers, NOT RUN: live GUI feel/packaged smoke, owner sign-off recorded).

- [ ] **Step 3: Commit ledger/docs**

```bash
git add memory/project-dev-memory.md docs/generated/agent-tables.md
git commit -m "docs: ledger entry for pet animations"
```

- [ ] **Step 4: PR + squash-merge per git-workflow**

Follow the `git-workflow` skill (branch flow, no AI names in commits): push, open PR with handoff evidence (exact SHA, commands+exits, owner PNG sign-off, NOT RUN items, rollback = revert squash commit), squash-merge to `master`, delete branch. Verify `master` HEAD after merge.

---

## Self-review notes (author)

- Spec coverage: prune→T1, 4 actions+registration→T2, power_up visuals+boredom→T3, screenshots+owner gate→T4, gate/ledger/merge→T5. No spec section unowned.
- Constants-only durations, window-switch chain kept, 2000ms LLM default kept, positioned-action annotation, body-color precedence — all spec builder-check resolutions are in Global Constraints / task steps.
- Proportion: plan ≈ 1.5× spec length; code blocks only where spec pins formulas/assertions.
