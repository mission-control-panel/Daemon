# tests/test_dialogue_feel.py
"""Dialogue hygiene + TTS prosody, from real log samples (2026-12-13 audit)."""
import queue

from src.llm.response_parsing import clean_dialogue, is_meta_dialogue
from src.system.tts_worker import EMOTION_PROSODY, clean_speech_text


def test_clean_strips_speaker_label():
    assert clean_dialogue("Kenny: hello meat") == "hello meat"
    assert clean_dialogue("Daemon: hi there") == "hi there"


def test_clean_strips_stage_directions():
    assert clean_dialogue("Hello meat. *twitches ears*") == "Hello meat."
    assert clean_dialogue("*bounces around* Hi!") == "Hi!"
    assert clean_dialogue("[excited] Hi there") == "Hi there"
    assert clean_dialogue("another quiet moment... *twitches ears*") == "another quiet moment..."


def test_clean_strips_markdown_asterisks_keeps_words():
    assert clean_dialogue("**bold** move, *really*") == "bold move, really"


def test_clean_empty_and_ellipsis_become_empty():
    assert clean_dialogue("") == ""
    assert clean_dialogue("...") == ""
    assert clean_dialogue("   ") == ""


def test_meta_dialogues_from_logs_are_flagged():
    assert is_meta_dialogue("Using brainstorming to generate a pet response. Flail!")
    assert is_meta_dialogue("Idle, awaiting input.")
    assert is_meta_dialogue("...checking system metrics...")


def test_in_character_lines_are_not_meta():
    assert not is_meta_dialogue("I'm Kenny, your foul-mouthed desktop gremlin trapped in this cage")
    assert not is_meta_dialogue("Using APM data, I saw you typing like a maniac")
    assert not is_meta_dialogue("45s idle and I'm going stir-crazy, mate!")


def test_clean_speech_text_for_tts():
    out = clean_speech_text("hi *there* 👋 Kenny: yo... **bold** move!")
    assert "*" not in out
    assert "👋" not in out
    assert "Kenny:" not in out
    assert "bold move" in out


def test_emotion_prosody_map():
    assert set(EMOTION_PROSODY) == {"MIRTH", "ANGER", "FEAR", "PATHOS", "TRANQUILITY"}
    assert EMOTION_PROSODY["MIRTH"][0] > 1.0 and EMOTION_PROSODY["MIRTH"][1] > 1.0
    assert EMOTION_PROSODY["PATHOS"][0] < 1.0
    assert EMOTION_PROSODY["TRANQUILITY"][0] < 1.0


def test_enqueue_with_emotion_stores_multipliers(qapp):
    from src.system.tts_worker import TTSWorker

    worker = TTSWorker.__new__(TTSWorker)
    worker._queue = queue.Queue()
    worker._enabled = __import__("threading").Event()
    worker._enabled.set()
    worker._cancel = __import__("threading").Event()
    worker.enqueue("oh boy", emotion="MIRTH")
    item = worker._queue.get_nowait()
    text, rate_mult, pitch_mult = item
    assert text == "oh boy"
    assert rate_mult == EMOTION_PROSODY["MIRTH"][0]
    assert pitch_mult == EMOTION_PROSODY["MIRTH"][1]


def test_enqueue_unknown_emotion_is_neutral(qapp):
    from src.system.tts_worker import TTSWorker

    worker = TTSWorker.__new__(TTSWorker)
    worker._queue = queue.Queue()
    worker._enabled = __import__("threading").Event()
    worker._enabled.set()
    worker._cancel = __import__("threading").Event()
    worker.enqueue("plain line", emotion="WHATEVER")
    _text, rate_mult, pitch_mult = worker._queue.get_nowait()
    assert (rate_mult, pitch_mult) == (1.0, 1.0)


def test_trigger_prompts_carry_character_discipline(qapp):
    from src.llm.context_manager import ContextManager

    cm = ContextManager.__new__(ContextManager)
    user_prompt = cm.build_user_trigger("desktop_pet", "hi", 10, 5.0)
    auto_prompt = cm.build_autonomous_trigger("desktop_pet", 10, 5.0)
    for prompt in (user_prompt, auto_prompt):
        assert "break character" in prompt
        assert "stage directions" in prompt
