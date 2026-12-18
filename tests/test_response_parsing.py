"""Shared LLM response parser (audit 19): one implementation, two policies."""
import pytest

from src.llm.response_parsing import parse_llm_response, pop_brain_update


def test_direct_array_raw_mode_preserves_items():
    raw = '[{"dialogue": "hi", "type": "observation"}]'
    assert parse_llm_response(raw) == [{"dialogue": "hi", "type": "observation"}]


def test_direct_array_normalize_mode_fills_defaults():
    raw = '[{"dialogue": "hi", "type": "observation"}]'
    out = parse_llm_response(raw, normalize=True)
    assert out[0]["dialogue"] == "hi"
    assert out[0]["action"] == "idle"
    assert out[0]["priority"] == 3


def test_code_fence_and_trailing_commas():
    raw = '```json\n[{"dialogue": "hi", "type": "observation",},]\n```'
    out = parse_llm_response(raw)
    assert out == [{"dialogue": "hi", "type": "observation"}]


def test_single_object_and_jsonl():
    assert parse_llm_response('{"dialogue": "one"}') == [{"dialogue": "one"}]
    raw = '{"dialogue": "a"}\n{"dialogue": "b"}'
    assert parse_llm_response(raw) == [{"dialogue": "a"}, {"dialogue": "b"}]


def test_numbered_list_recovery():
    raw = '1. **typing_reaction**: "nice typing!"\n2. **idle_thought**: "hmm"'
    out = parse_llm_response(raw)
    assert out[0]["type"] == "typing_reaction"
    assert out[0]["dialogue"] == "nice typing!"
    assert out[1]["type"] == "idle_thought"


def test_garbage_strict_mode_returns_none():
    assert parse_llm_response("total garbage no json") is None


def test_garbage_freeform_mode_wraps_text():
    out = parse_llm_response("some free form text", freeform_fallback=True, normalize=True)
    assert out[0]["dialogue"] == "some free form text"


def test_empty_returns_none():
    assert parse_llm_response("") is None
    assert parse_llm_response("   ") is None
    assert parse_llm_response("", freeform_fallback=True, normalize=True) is None


def test_pop_brain_update_returns_first_and_removes_all():
    items = [
        {"dialogue": "a", "brain_update": {"user_habits": ["x"]}},
        {"dialogue": "b", "brain_update": {"pet_quirks": ["y"]}},
    ]
    assert pop_brain_update(items) == {"user_habits": ["x"]}
    assert all("brain_update" not in i for i in items)
    assert pop_brain_update([{"dialogue": "c"}]) is None
