import time
import pytest
from src.action_layer import ActionLayer, ActiveAction, EXPRESSION_ACTIONS


def test_trigger_adds_to_stack():
    layer = ActionLayer()
    layer.trigger("float", 2000)
    assert len(layer.get_active()) == 1
    assert layer.get_active()[0].name == "float"


def test_tick_removes_expired_action():
    layer = ActionLayer()
    layer.trigger("shake", 500)
    layer.tick(600)
    assert len(layer.get_active()) == 0


def test_tick_keeps_unexpired_action():
    layer = ActionLayer()
    layer.trigger("grow", 1200)
    layer.tick(400)
    assert len(layer.get_active()) == 1


def test_multiple_actions_stack():
    layer = ActionLayer()
    layer.trigger("float", 2000)
    layer.trigger("rainbow", 2000)
    assert len(layer.get_active()) == 2


def test_stack_cap_evicts_oldest():
    from src.constants import ACTION_STACK_MAX
    layer = ActionLayer()
    names = [f"action_{i}" for i in range(ACTION_STACK_MAX + 1)]
    for i, n in enumerate(names):
        layer.trigger(n, 9999)
    active_names = [a.name for a in layer.get_active()]
    assert len(active_names) == ACTION_STACK_MAX
    assert names[0] not in active_names   # oldest evicted


def test_clear_empties_stack():
    layer = ActionLayer()
    layer.trigger("float", 2000)
    layer.trigger("rainbow", 2000)
    layer.clear()
    assert len(layer.get_active()) == 0


def test_get_active_returns_snapshot():
    layer = ActionLayer()
    layer.trigger("nod", 800)
    snapshot = layer.get_active()
    layer.clear()
    assert len(snapshot) == 1  # snapshot is independent


def test_params_stored_on_action():
    layer = ActionLayer()
    layer.trigger("teleport", 1100, params={"target_x": 100, "target_y": 200})
    assert layer.get_active()[0].params["target_x"] == 100


def test_elapsed_ms_advances_with_tick():
    layer = ActionLayer()
    layer.trigger("grow", 1200)
    layer.tick(300)
    assert layer.get_active()[0].elapsed_ms == pytest.approx(300, abs=1)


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
    peak = _tr("dance", d // 8, d)  # sin(pi/2)=1: full bounce + full rock
    assert peak.oy == pytest.approx(-10)
    assert peak.rot == pytest.approx(12)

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
