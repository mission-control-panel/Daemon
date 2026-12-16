# Pet animations: emotion prune to basics, 4 new actions (incl. Super Saiyan), dev screenshots

Date: 2026-12-16. Status: design, awaiting approval.

## Intent

Owner wants (1) more pet animations, some self-triggered, (2) a way for the
developing agent to easily see how pet/animations look — screenshots preferred,
preview window only if screenshots insufficient, (3) Super Saiyan Goku in it,
(4) emotions trimmed to basic required only.

## Goals

- Emotions cut 9 → 5 basics: `mirth, anger, fear, pathos, tranquility`.
- New actions: `power_up` (Super Saiyan), `dance`, `stretch`, `laugh`, all
  self-triggerable from the boredom pool.
- Dev-only screenshot script renders every emotion/action/state to PNGs for
  agent (and owner) visual review. No new in-app UI.

## Non-goals

- No preview/editor window in the shipped app.
- No config-key durations for new actions (constants-only, majority precedent:
  only shake/bounce/spin/look_away are config-mapped).
- No FSM changes. No LLM emotion control (hard invariant: system-driven only).
- No edits to `docs/archive/…` or fine-tuning JSON (historical).

## Constraints (existing invariants)

- Package boundaries `ui → autonomy → {llm, system}`.
- Emotions system-driven; LLM drives only physical actions via
  `change_visual_state` / response JSON `action`.
- New action must register in BOTH duplicated registries:
  `src/action_layer.py:EXPRESSION_ACTIONS` and `src/mcp_server.py:EXPRESSION_ACTIONS`
  (VALID_ACTIONS, context prompts, Ollama tool enum derive from the MCP one).
- Strict config: no new config keys → no template change needed.
- Tests: never raw `PetWindow()`; full suite gate green and <50s before commit.

## Approaches considered

1. **Screenshots via dev script (chosen)** — offscreen `PetRenderer` renders
   PNGs; agent views images, iterates. Zero shipped code, see-and-fix loop.
   Rejected: in-app preview window (owner said: only if agent requires it;
   bigger, ships dev tool to users). Rejected: screenshots of live pet
   (timing unreliable, needs running daemon + :4097).
2. **Super Saiyan as `power_up` action (chosen)** — transform (tremble
   buildup → scale burst) + renderer draws spiky gold hair, gold aura, teal
   pupils while active (precedent: renderer special-cases `look_away` by
   name). Action can self-trigger and LLM-trigger. Rejected: new emotion
   (system-only; gold look already in dead `heroism` profile but wiring it
   as emotion fights the prune); rejected: FSM state (heavy, 15-state machine
   doesn't need a costume mode).
3. **Emotion prune to 5 (chosen by owner over 6/4 options)** — cut
   `heroism` (dead: no trigger), `wonder` (glitch-flash gimmick on rapid
   window switching), `disgust` (sneer folds into anger), `devotion` (heart
   eyes at APM>60; HYPER FSM state already covers high-APM excitement).

## Design

### Emotion prune (9 → 5)

Keep: mirth (default), anger (risky keyword; now also procrastination
domains), fear (task-manager window), pathos (idle ≥120s), tranquility
(steady coding in IDE).

- `src/animator.py`: remove `DISGUST, DEVOTION, HEROISM, WONDER` enum members
  and their `EMOTION_PROFILES` entries.
- `src/autonomy/behavior_controller.py` (`_evaluate_emotion`): delete
  WONDER (rapid-switch) and DEVOTION (APM>60) branches; procrastination
  branch returns `ANGER` instead of `DISGUST`. Fall-through for APM>60 /
  rapid switching lands on existing later branches / MIRTH. The
  `_window_switch_count` chain (counter, `RAPID_WINDOW_SWITCH_THRESHOLD`,
  config mapping + template key, plugin context field) stays — plugins
  receive `window_switch_count`; only the WONDER branch consuming it goes.
  Hard break for out-of-repo plugins referencing cut `Emotion` members is
  accepted (none in-repo; loader isolates failures).
- `src/system/tts_worker.py`: remove `DISGUST, DEVOTION, HEROISM, WONDER`
  from `EMOTION_PROSODY` (keep 5; missing keys already default `(1.0, 1.0)`).
- Renderer heart-pupil code (`pupil_shape`) stays — plugin profiles may use
  it; deleting is out of scope.
- Tests: update `tests/test_animator.py` (set assertion, heroism/wonder/
  disgust/devotion cases and parametrized tables), emotion-evaluator tests,
  TTS prosody tests. Grep-driven at build time: no remaining prod references
  to cut emotions in `src/`.

### New actions

Constants (`src/constants.py`, constants-only pattern):
`ACTION_POWER_UP_DURATION_MS=2200`, `ACTION_DANCE_DURATION_MS=1800`,
`ACTION_STRETCH_DURATION_MS=1200`, `ACTION_LAUGH_DURATION_MS=1400`.

`src/action_layer.py`: defaults map + `EXPRESSION_ACTIONS` += 4;
`_get_action_transform` cases:

- `dance`: `oy=-|sin(t·pi·4/dur)|·10`, `rot=sin(t·pi·4/dur)·12`.
- `stretch`: inverse-squash elongate `sy=1+0.3·sin(p·pi)`, `sx=1−0.25·sin(p·pi)`
  (distinct silhouette from uniform `grow`).
- `laugh`: fast small bounce `oy=-|sin(t·pi·6/dur)|·6` + decaying rot jitter
  (wobble-style `exp` decay).
- `power_up`: 0–35% tremble buildup (bucketed-rng jitter like `tremble`),
  then scale burst to ~1.18 settling by end. Gold visuals in renderer.

`src/mcp_server.py`: `EXPRESSION_ACTIONS` += 4 (sync the duplicate).

`src/ui/pet_renderer.py` — `power_up` visuals while active (by action name in
`ctx.action_stack`, `look_away` precedent):

- Aura: gold ellipse behind body, radii ~1.4×/1.5× body, alpha `sin(p·pi)·140`.
- Hair: 5 spiky triangles along top body edge in local coords, gold `#FFD700`
  (alt darker shade per spike), drawn after body so tips clear the rect.
  Goku likeness = spikes + gold + aura only; body stays rounded-rect pet.
- Eyes: teal pupils while active (emotion brow/mouth still apply).

Precedence/orientation (builder-check resolution, owner-approved): body color
precedence unchanged (IDE teal → HYPER flash → emotion tint) — body does NOT
turn gold; gold signal is hair + aura + teal pupils only. Hair and aura are
drawn inside the pet transform, so they follow rotated/flipped states
(PERIMETER edges) exactly like eyes/mouth. Teal pupils apply only in the
normal eye path and force circle shape while active; SLEEP/DEVASTATED
early-return eyes are unchanged.

`src/ui/pet_window.py` boredom pool (line ~2863):
`["PERIMETER", "shake", "spin", "look_away", "bounce", "wave", "nod",
"stretch", "dance", "laugh", "power_up"]` — equal weight, existing 5s GCD
unchanged. Teleport/vanish/glitch excluded from random pool (disruptive).

### Dev screenshot script

New `scripts/render_pet_previews.py` (dev tool; not in PyInstaller datas):

- Offscreen `QApplication` (`QT_QPA_PLATFORM=offscreen`), transparent
  `QPixmap` canvas (200×200, pet centered ~80,80, `ctx.scale=2.0`),
  `PetRenderer.render` with hand-built `RenderContext` (no bubble).
- Cases: 5 emotions (animator primed ~400ms so particles exist), 28 actions
  × frames at 25/50/75% of duration (`ActiveAction.elapsed_ms` set directly),
  11 FSM states. Output: `previews/<kind>_<name>[_fN].png` (dir arg, default
  `previews/`; gitignored, not committed).
- Positioned actions (`jump, float, dash, strut, teleport`) move via
  `PetWindow._apply_action_positions`, not the renderer — their PNGs are
  named `..._positioned.png` and are static identity frames (motion covered
  by existing PetWindow tests, not screenshots). No formula replication or
  helper extraction (drift/live-path risk).
- Agent runs it, views PNGs, iterates on `power_up` hair/aura at least one
  round before calling the look done. **Owner sign-off gate:** owner opens
  `previews/*.png` on this machine and approves the look before merge.

## Builder's calls (not owner's)

Exact spike coordinates/heights, aura alpha curve constants, dance/laugh
amplitudes, boredom-pool membership beyond the 4 new actions.

## Builder-check resolutions (2026-12-16)

From independent builder-check review; owner answered the two owner-only
items, the rest settled as builder's calls recorded in sections above:

1. `power_up` precedence/orientation — owner: body keeps color (no gold
   body). Builder's call: hair/aura inside transform; teal pupils
   normal-path only, force circle.
2. Screenshot scope for positioned actions — builder's call: annotate
   `_positioned`, do not replicate PetWindow formulas.
3. Emotion-prune compatibility — builder's call: hard plugin break
   accepted; `_window_switch_count` chain kept, only WONDER branch deleted.
4. Duration precedence — builder's call: keep existing 2000ms hard-default
   on MCP/JSON trigger paths (`pet_window.py` ~954, ~2808); unifying to the
   defaults map is separate scope. Screenshots use constants durations.
5. Screenshot approval — owner: yes, owner sign-off on local PNGs is a
   merge gate.

## Verification

- Focused: animator/action-layer/behavior-emotion/TTS-prosody tests.
- `py -m pytest tests/ -v` green and <50s (pre-commit gate; report actuals).
- Screenshot script runs exit 0; agent visually inspected PNGs (state which);
  owner sign-off on `previews/*.png` recorded before merge (merge gate).
- `graphify update .` after code changes; ledger entry appended to
  `memory/project-dev-memory.md`.
- NOT RUN unless done: live GUI feel (boredom frequency of `power_up`),
  packaged build/smoke.

## Risks

- Offscreen rendering may differ subtly from live (fonts) — acceptable for
  look iteration; live GUI check stays NOT RUN.
- Equal-weight `power_up` in boredom pool may fire often; GCD bounds it.
  Tune only if live feel complains.
- Emotion deletion is a plugin-visible break if an installed plugin
  registered a cut profile — grep found none in-repo.
