"""Offscreen pet preview screenshots (dev tool, not shipped).

Usage:
  py scripts/render_pet_previews.py [OUTDIR]   # default OUTDIR=previews/

Renders every kept emotion, every expression action at 25/50/75% of its
duration, and every FSM state through the real PetRenderer onto a
transparent 200x200 canvas (pet at 80,80, scale=2.0), writing
``emotion_<name>.png``, ``action_<name>_f<1|2|3>.png`` (the positioned
five: ``action_<name>_positioned_f<N>.png``), and ``state_<NAME>.png``.

Positioned actions (jump, float, dash, strut, teleport) are moved
PetWindow-side via ``_apply_action_positions``, not by the renderer — so
their frames here are identity/static (motion is covered by PetWindow
tests, not screenshots).
"""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PyQt6.QtCore import QRect
from PyQt6.QtGui import QImage, QPainter, QPixmap

from src.action_layer import ActiveAction, ActionLayer
from src.animator import Emotion, EmotionAnimator
from src.mcp_server import EXPRESSION_ACTIONS
from src.pet_fsm import PetState
from src.ui.pet_renderer import PetRenderer, RenderContext

CANVAS = 200
POSITIONED = {"jump", "float", "dash", "strut", "teleport"}
_FRACTIONS = (0.25, 0.5, 0.75)
_renderer = PetRenderer()


_APP = None


def _ensure_app():
    # Keep a module-global ref: a discarded QApplication is GC'd and
    # later QPixmap use crashes natively.
    global _APP
    from PyQt6.QtWidgets import QApplication

    if _APP is None:
        _APP = QApplication.instance() or QApplication([])
    return _APP


def _ctx(**over):
    kw = dict(
        state=PetState.IDLE,
        pet_x=80,
        pet_y=80,
        scale=2.0,
        bubble_text="",
        cursor_x=100,
        cursor_y=100,
        anim_tick=30,
        hyper_color_index=0,
        fall_velocity=0.0,
        wander_direction=1,
        drag_velocity_x=0.0,
        edge="bottom",
        facing="right",
        screen_rect=QRect(0, 0, CANVAS, CANVAS),
    )
    kw.update(over)
    return RenderContext(**kw)


def render_pixmap(ctx) -> QPixmap:
    _ensure_app()
    img = QImage(CANVAS, CANVAS, QImage.Format.Format_ARGB32)
    img.fill(0)
    painter = QPainter(img)
    _renderer.render(painter, ctx)
    painter.end()
    return QPixmap.fromImage(img)


def _emotion(name) -> Emotion:
    if isinstance(name, Emotion):
        return name
    try:
        return Emotion(str(name).lower())
    except ValueError:
        return Emotion[str(name).upper()]


def _state(name) -> PetState:
    if isinstance(name, PetState):
        return name
    return PetState[str(name).upper()]


def _primed(emotion: Emotion, ticks: int) -> EmotionAnimator:
    anim = EmotionAnimator()
    anim.set_emotion(emotion)
    for _ in range(ticks):
        anim.update(16, 100, 100)
    return anim


def render_case(outdir, kind, name, frame=0) -> Path:
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)

    if kind == "emotion":
        emo = _emotion(name)
        anim = _primed(emo, 25)  # ~400ms so particles exist
        pix = render_pixmap(_ctx(animator=anim, emotion=emo))
        fname = f"emotion_{emo.value}.png"
    elif kind == "action":
        if name not in EXPRESSION_ACTIONS:
            raise ValueError(f"unknown action: {name!r}")
        idx = frame - 1 if frame >= 1 else 0
        idx = max(0, min(2, idx))
        dur = ActionLayer()._defaults.get(name, 1000)
        action = ActiveAction(name, dur, elapsed_ms=int(dur * _FRACTIONS[idx]))
        anim = _primed(Emotion.MIRTH, 5)
        pix = render_pixmap(_ctx(animator=anim, emotion=Emotion.MIRTH,
                                 action_stack=[action]))
        suffix = "_positioned" if name in POSITIONED else ""
        fname = f"action_{name}{suffix}_f{idx + 1}.png"
    elif kind == "state":
        st = _state(name)
        pix = render_pixmap(_ctx(state=st))
        fname = f"state_{st.name}.png"
    else:
        raise ValueError(f"unknown kind: {kind!r}")

    out = outdir / fname
    if not pix.save(str(out), "PNG"):
        raise OSError(f"failed to save {out}")
    return out


def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    outdir = Path(args[0]) if args else Path("previews")
    count = 0
    for emo in Emotion:
        render_case(outdir, "emotion", emo.value)
        count += 1
    for name in sorted(EXPRESSION_ACTIONS):
        for frame in (1, 2, 3):
            render_case(outdir, "action", name, frame=frame)
            count += 1
    for st in PetState:
        render_case(outdir, "state", st.name)
        count += 1
    print(f"Wrote {count} PNGs to {outdir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
