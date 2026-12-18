# tests/test_tts_worker.py
from __future__ import annotations
import io
import os
import tempfile
import wave
import struct
from pathlib import Path
from unittest.mock import patch, MagicMock
from src.system.tts_worker import TTSWorker


def _make_wav_bytes(nframes: int = 1000, rate: int = 22050) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(struct.pack(f"<{nframes}h", *([300] * nframes)))
    return buf.getvalue()


def _daemon_tts_temps() -> set[Path]:
    return set(Path(tempfile.gettempdir()).glob("daemon_tts_*.wav"))


class TestTTSWorker:
    def test_enqueue_adds_to_queue(self):
        worker = TTSWorker()
        worker.enqueue("hello")
        assert worker._queue.get_nowait() == ("hello", 1.0, 1.0)

    def test_enqueue_beyond_capacity_drops_oldest(self):
        worker = TTSWorker()
        assert worker._queue.maxsize == 3
        for i in range(1, 6):
            worker.enqueue(f"utt-{i}")
        assert worker._queue.qsize() == 3
        drained = [worker._queue.get_nowait() for _ in range(3)]
        assert [item[0] for item in drained] == ["utt-3", "utt-4", "utt-5"]

    def test_enqueue_ignores_empty_text(self):
        worker = TTSWorker()
        worker.enqueue("")
        worker.enqueue("   ")
        assert worker._queue.empty()

    def test_set_enabled_disables_enqueue(self):
        worker = TTSWorker()
        worker.set_enabled(False)
        worker.enqueue("hello")
        assert worker._queue.empty()
        worker.set_enabled(True)
        worker.enqueue("world")
        assert worker._queue.get_nowait() == ("world", 1.0, 1.0)

    def test_stop_clears_queue_and_shuts_down(self):
        worker = TTSWorker()
        worker.enqueue("hello")
        worker.enqueue("world")
        worker.stop()
        assert worker._shutdown.is_set()
        assert worker._queue.empty()

    def test_speaking_signals_are_pyqt_signals(self, app):
        worker = TTSWorker()
        emitted_started = []
        emitted_finished = []
        worker.speaking_started.connect(lambda: emitted_started.append(None))
        worker.speaking_finished.connect(lambda: emitted_finished.append(None))
        worker.speaking_started.emit()
        worker.speaking_finished.emit()
        assert len(emitted_started) == 1
        assert len(emitted_finished) == 1

    def test_rate_volume_properties(self):
        worker = TTSWorker(rate=220, volume=0.8)
        assert worker.rate == 220
        assert worker.volume == 0.8
        worker.rate = 180
        worker.volume = 0.5
        assert worker.rate == 180
        assert worker.volume == 0.5

    def test_voice_id_property(self):
        worker = TTSWorker(voice_id="en-US-GuyNeural")
        assert worker.voice_id == "en-US-GuyNeural"

    def test_apply_pitch_filter_wave_pitch_shifts(self):
        worker = TTSWorker()
        tmp = os.path.join(tempfile.gettempdir(), "tts_test_in.wav")
        nch, sw, rate, nframes = 1, 2, 22050, 1000
        frames = struct.pack(f"<{nframes}h", *([500] * nframes))
        with wave.open(tmp, "wb") as w:
            w.setnchannels(nch)
            w.setsampwidth(sw)
            w.setframerate(rate)
            w.writeframes(frames)
        try:
            result = worker._apply_pitch_filter_wave(tmp)
            assert result is not None
            raw, play_rate, r_nch, r_sw = result
            # audit 23: playback rate must be the pitched rate, or the
            # "shift" is an identity no-op.
            assert play_rate == int(rate * worker._pitch)
            assert r_nch == nch
            assert r_sw == sw
            assert len(raw) > 0
        finally:
            try:
                os.remove(tmp)
            except OSError:
                pass

    def test_apply_pitch_filter_accepts_bytesio(self):
        worker = TTSWorker(pitch=1.15)
        # Produce minimal valid MP3 frame bytes (raw frames, no headers)
        # A valid MP3 frame sync word is 0xFF 0xFB (MPEG1, layer 3, no CRC)
        mp3_frame = b"\xff\xfb\x90\x00" + b"\x00" * 413  # 417-byte MP3 frame
        mp3_data = mp3_frame * 5  # 5 frames = ~0.12s audio
        bio = io.BytesIO(mp3_data)

        result = worker._apply_pitch_filter(bio)
        # ffmpeg decode path: returns None or (raw_pcm, rate, ch, sw)
        if result is not None:
            raw, play_rate, nch, sw = result
            assert len(raw) > 0
            assert play_rate > 0

    def test_apply_pitch_filter_str_wav_uses_wave_pitch(self, tmp_path):
        worker = TTSWorker(pitch=1.5)
        wav = tmp_path / "in.wav"
        wav.write_bytes(_make_wav_bytes(nframes=100, rate=22050))
        result = worker._apply_pitch_filter(str(wav))
        assert result is not None
        _raw, play_rate, _nch, _sw = result
        assert play_rate == int(22050 * 1.5)

    def test_apply_pitch_filter_decodes_mp3_with_ffmpeg(self):
        worker = TTSWorker()
        wav_bytes = _make_wav_bytes(nframes=100)
        completed = MagicMock(stdout=wav_bytes)
        source = io.BytesIO(b"mp3")

        with patch("src.system.tts_worker.subprocess.run", return_value=completed) as run:
            result = worker._apply_pitch_filter(source)

        assert result is not None
        raw, rate, nch, sw = result
        assert len(raw) > 0
        assert (rate, nch, sw) == (22050, 1, 2)
        assert run.call_args.kwargs["check"] is True
        assert run.call_args.kwargs["timeout"] == 30

    def test_pyttsx3_engine_reused_across_calls(self):
        worker = TTSWorker(rate=220)
        engine = MagicMock()
        engine.getProperty.return_value = []

        with patch("pyttsx3.init", return_value=engine) as mock_init:
            worker._generate_pyttsx3("hello")
            worker._generate_pyttsx3("world")
            assert mock_init.call_count == 1

    def test_pyttsx3_fallback_generates_wav(self):
        worker = TTSWorker(rate=220)
        engine = MagicMock()
        with patch("pyttsx3.init", return_value=engine):
            engine.getProperty.return_value = []
            result = worker._generate_pyttsx3("test")
            assert result is not None
            assert result.endswith(".wav")

    def test_pyttsx3_failure_removes_temp_file(self):
        worker = TTSWorker(rate=220)
        before = _daemon_tts_temps()
        with patch("pyttsx3.init", side_effect=RuntimeError("boom")):
            assert worker._generate_pyttsx3("hello") is None
        assert _daemon_tts_temps() == before

    def test_pitch_filter_wave_exception_removes_temp_file(self, tmp_path):
        worker = TTSWorker()
        bad = tmp_path / "bad.wav"
        bad.write_bytes(b"not a wav")
        before = _daemon_tts_temps()
        assert worker._apply_pitch_filter_wave(str(bad)) is None
        assert _daemon_tts_temps() == before

    def test_process_utterance_cancel_removes_str_temp_source(self):
        worker = TTSWorker()
        fd, src = tempfile.mkstemp(suffix=".wav", prefix="daemon_tts_cancel_")
        os.close(fd)
        worker._generate_voice = lambda t, *a: src
        worker._cancel.set()
        try:
            worker._process_utterance("hello")
            assert not os.path.exists(src)
        finally:
            if os.path.exists(src):
                os.remove(src)

    def test_clear_empties_queue(self):
        worker = TTSWorker()
        worker.enqueue("hello")
        worker.enqueue("world")
        worker.clear()
        assert worker._queue.empty()

    def test_cancel_flag_set_by_clear(self):
        worker = TTSWorker()
        assert not worker._cancel.is_set()
        worker.clear()
        assert worker._cancel.is_set()

    def test_enqueue_clears_cancel_flag(self):
        worker = TTSWorker()
        worker.clear()
        assert worker._cancel.is_set()
        worker.enqueue("hello")
        assert not worker._cancel.is_set()

    def test_process_utterance_aborts_after_cancel(self):
        worker = TTSWorker()
        pitch_called = []

        original_pitch = worker._apply_pitch_filter

        def _recording_pitch(src):
            pitch_called.append(True)
            return original_pitch(src)

        worker._apply_pitch_filter = _recording_pitch
        worker._generate_voice = lambda t, *a: io.BytesIO(b"fake")
        worker._cancel.set()

        worker._process_utterance("hello")
        assert len(pitch_called) == 0

    def test_process_utterance_uses_fallback_when_winsound_returns_false(self):
        worker = TTSWorker()
        played = []
        worker._generate_voice = lambda text, *a: "input.wav"
        worker._apply_pitch_filter = lambda source, *a: (b"\x00\x00", 22050, 1, 2)
        worker._play_via_winsound = lambda path, rate: False

        class FakePlayObject:
            def is_playing(self):
                return False

        with patch.dict("sys.modules", {"simpleaudio": MagicMock(
                play_buffer=lambda raw, nch, sw, rate: played.append(
                    (raw, nch, sw, rate)
                ) or FakePlayObject()
        )}):
            worker._process_utterance("hello")

        assert played == [(b"\x00\x00", 1, 2, 22050)]
        worker.stop()

    def test_asyncio_loop_reused_across_calls(self):
        worker = TTSWorker(pitch=1.20)
        loops_seen = []

        def _capturing_run(coro):
            loops_seen.append(id(worker._loop))
            coro.close()

        worker._loop.run_until_complete = _capturing_run

        engine = MagicMock()
        with patch("pyttsx3.init", return_value=engine):
            engine.getProperty.return_value = []
            try:
                worker._generate_voice("hello")
            except Exception:
                pass
            try:
                worker._generate_voice("world")
            except Exception:
                pass

        assert len(loops_seen) == 2
        assert loops_seen[0] == loops_seen[1]

    def test_pitch_string_derived_from_self_pitch(self):
        worker = TTSWorker(pitch=1.20)
        captured = {}

        class FakeComm:
            def __init__(self, text, voice, rate, pitch):
                captured["pitch"] = pitch

            async def stream(self):
                return
                yield

        import edge_tts as _et
        with patch.object(_et, "Communicate", FakeComm):
            try:
                worker._generate_voice("test")
            except Exception:
                pass

        assert captured.get("pitch") != "+15Hz"

    def test_stop_closes_asyncio_loop(self):
        worker = TTSWorker()
        assert not worker._loop.is_closed()
        worker.stop()
        assert worker._loop.is_closed()

    def test_stop_does_not_close_loop_while_worker_running(self):
        # audit 23: closing a loop that run_until_complete is using raises.
        worker = TTSWorker()
        with patch.object(worker, "isRunning", return_value=True), \
             patch.object(worker, "wait", return_value=True):
            worker.stop()
        assert not worker._loop.is_closed()
        worker._loop.close()
