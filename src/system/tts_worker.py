# src/system/tts_worker.py
from __future__ import annotations
import asyncio
import io
import logging
import math
import os
import queue
import re
import subprocess
import tempfile
import threading
import wave
from PyQt6.QtCore import QThread, pyqtSignal

from src.system.ffmpeg_locator import find_ffmpeg

logger = logging.getLogger(__name__)

# Per-emotion delivery multipliers (rate, pitch) relative to configured base.
# Kenny should *sound* the emotion the animator already computed — a flat
# fixed rate/pitch for every line is what makes speech feel like a script read.
EMOTION_PROSODY: dict[str, tuple[float, float]] = {
    "MIRTH": (1.12, 1.10),
    "ANGER": (1.08, 0.92),
    "FEAR": (1.18, 1.18),
    "DISGUST": (0.92, 0.95),
    "PATHOS": (0.88, 0.94),
    "DEVOTION": (0.98, 1.02),
    "HEROISM": (1.05, 0.98),
    "WONDER": (1.00, 1.08),
    "TRANQUILITY": (0.90, 0.97),
}

_EMOJI_RE = re.compile(
    "[\U0001F000-\U0001FAFF☀-➿←-⇿⌀-⏿⬀-⬿]"
)
_SPEAKER_RE = re.compile(r"(kenny|daemon|assistant|pet)\s*:\s*", re.IGNORECASE)


def clean_speech_text(text: str) -> str:
    """Strip markup/emoji/labels so TTS speaks words, not stage brackets."""
    if not isinstance(text, str):
        return ""
    out = _SPEAKER_RE.sub("", text.strip(), count=1)
    out = _EMOJI_RE.sub("", out)
    out = re.sub(r"\*[^*\n]*\*", " ", out)
    out = out.replace("#", " ").replace("`", " ")
    out = re.sub(r"\s+", " ", out).strip()
    return "" if out in ("", "...", "…") else out


class TTSWorker(QThread):
    speaking_started = pyqtSignal()
    speaking_finished = pyqtSignal()

    def __init__(self, rate: int = 220, volume: float = 1.0,
                 voice_id: str | None = None, pitch: float = 1.15,
                 parent=None, config: dict | None = None):
        super().__init__(parent)
        # Bounded: replies arrive faster than speech; stale utterances
        # must be dropped, never queued unboundedly.
        self._queue: queue.Queue[str] = queue.Queue(maxsize=3)
        self._shutdown = threading.Event()
        self._enabled = threading.Event()
        self._enabled.set()
        
        if config is not None:
            tts_cfg = config.get("tts", {})
            self._rate = tts_cfg.get("rate", rate)
            self._volume = tts_cfg.get("volume", volume)
            self._voice_id = tts_cfg.get("voice_id", voice_id)
            self._pitch = tts_cfg.get("pitch", pitch)
        else:
            self._rate = rate
            self._volume = volume
            self._voice_id = voice_id
            self._pitch = pitch

        self._loop = asyncio.new_event_loop()
        self._pyttsx3_engine = None
        self._cancel = threading.Event()

    @property
    def pitch(self) -> float:
        return self._pitch

    @pitch.setter
    def pitch(self, value: float) -> None:
        self._pitch = value

    @property
    def rate(self) -> int:
        return self._rate

    @rate.setter
    def rate(self, value: int) -> None:
        self._rate = value

    @property
    def volume(self) -> float:
        return self._volume

    @volume.setter
    def volume(self, value: float) -> None:
        self._volume = value

    @property
    def voice_id(self) -> str | None:
        return self._voice_id

    @voice_id.setter
    def voice_id(self, value: str | None) -> None:
        self._voice_id = value

    def enqueue(self, text: str, emotion=None) -> None:
        if not self._enabled.is_set():
            logger.debug("TTS enqueue skipped: disabled")
            return
        stripped = clean_speech_text(text)
        if not stripped:
            return
        name = getattr(emotion, "name", emotion)
        rate_mult, pitch_mult = EMOTION_PROSODY.get(name, (1.0, 1.0)) if isinstance(name, str) else (1.0, 1.0)
        item = (stripped, rate_mult, pitch_mult)
        self._cancel.clear()
        try:
            self._queue.put_nowait(item)
        except queue.Full:
            # Drop the oldest queued utterance to make room.
            try:
                self._queue.get_nowait()
            except queue.Empty:
                pass
            try:
                self._queue.put_nowait(item)
            except queue.Full:
                logger.debug("TTS enqueue dropped: queue still full")
        logger.debug("TTS queued (chars=%d, queue=%d)", len(stripped), self._queue.qsize())

    def set_enabled(self, state: bool) -> None:
        if state:
            self._enabled.set()
        else:
            self._enabled.clear()
            self.clear()

    def clear(self) -> None:
        self._cancel.set()
        while not self._queue.empty():
            try:
                self._queue.get_nowait()
            except queue.Empty:
                break

    def stop(self) -> None:
        self._shutdown.set()
        self.clear()
        if self.isRunning():
            self.wait(2000)
        # Never close a loop the worker thread may still be running
        # (run_until_complete) — that raises and aborts shutdown.
        if self.isRunning() or self._loop.is_running():
            logger.warning("TTS loop left open: worker still running after stop wait")
            return
        if not self._loop.is_closed():
            self._loop.close()

    def _generate_voice(self, text: str, rate_mult: float = 1.0, pitch_mult: float = 1.0) -> str | io.BytesIO | None:
        try:
            import edge_tts
            voice = self._voice_id or "en-US-GuyNeural"
            eff_rate = max(50, round(self._rate * rate_mult))
            rate_pct = int((eff_rate - 150) / 150 * 100)
            rate_str = f"{rate_pct:+d}%"
            eff_pitch = self._pitch * pitch_mult
            semitones = 12 * math.log2(eff_pitch) if eff_pitch > 0 else 0
            hz_offset = int(semitones * 8.33)
            pitch_str = f"{hz_offset:+d}Hz"

            mp3_buf = io.BytesIO()

            async def _gen() -> None:
                comm = edge_tts.Communicate(text, voice, rate=rate_str, pitch=pitch_str)
                async for chunk in comm.stream():
                    if chunk["type"] == "audio":
                        mp3_buf.write(chunk["data"])

            self._loop.run_until_complete(_gen())
            mp3_buf.seek(0)
            if mp3_buf.getbuffer().nbytes == 0:
                raise RuntimeError("edge-tts returned empty audio")
            return mp3_buf

        except Exception:
            logger.debug("edge-tts failed, falling back to pyttsx3")
        return self._generate_pyttsx3(text, rate_mult)

    def _generate_pyttsx3(self, text: str, rate_mult: float = 1.0) -> str | None:
        fd, tmp = tempfile.mkstemp(suffix=".wav", prefix="daemon_tts_")
        os.close(fd)
        try:
            import pyttsx3
            if self._pyttsx3_engine is None:
                self._pyttsx3_engine = pyttsx3.init()
            engine = self._pyttsx3_engine
            voices = engine.getProperty("voices")
            if voices:
                if self._voice_id:
                    matching = [v for v in voices if v.id == self._voice_id]
                    vid = matching[0].id if matching else voices[0].id
                else:
                    vid = voices[1].id if len(voices) > 1 else voices[0].id
                engine.setProperty("voice", vid)
            engine.setProperty("rate", max(50, round(self._rate * rate_mult)))
            engine.setProperty("volume", self._volume)
            engine.save_to_file(text, tmp)
            engine.runAndWait()
            return tmp
        except Exception as e:
            logger.warning("pyttsx3 fallback failed: %s", e)
            self._pyttsx3_engine = None
            try:
                os.remove(tmp)
            except OSError:
                pass
            return None

    def _apply_pitch_filter(
        self, audio_source: str | io.BytesIO, pitch_mult: float = 1.0
    ) -> tuple[bytes, int, int, int] | None:
        if isinstance(audio_source, io.BytesIO):
            return self._decode_mp3_with_ffmpeg(audio_source)
        return self._apply_pitch_filter_wave(audio_source, pitch_mult)

    def _decode_mp3_with_ffmpeg(
        self, audio_source: io.BytesIO
    ) -> tuple[bytes, int, int, int] | None:
        """Decode edge-tts MP3 via ffmpeg into raw WAV frames."""
        try:
            audio_source.seek(0)
            # Fall back to bare name: keeps mocked/PATH-only environments working
            # (subprocess raises OSError -> caught below -> None) when no
            # bundled ffmpeg was staged at build time.
            ffmpeg = find_ffmpeg() or "ffmpeg"
            completed = subprocess.run(
                [
                    ffmpeg,
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-i",
                    "pipe:0",
                    "-f",
                    "wav",
                    "pipe:1",
                ],
                input=audio_source.read(),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=True,
                timeout=30,
            )
            with wave.open(io.BytesIO(completed.stdout), "rb") as wav_file:
                orig_rate = wav_file.getframerate()
                nch = wav_file.getnchannels()
                sw = wav_file.getsampwidth()
                frames = wav_file.readframes(wav_file.getnframes())
            if not frames:
                raise RuntimeError("ffmpeg returned empty WAV audio")
            return frames, orig_rate, nch, sw
        except (OSError, subprocess.SubprocessError, wave.Error, RuntimeError) as e:
            logger.warning("FFmpeg MP3 decode failed: %s", e)
            return None

    def _apply_pitch_filter_wave(self, audio_path: str, pitch_mult: float = 1.0) -> tuple[bytes, int, int, int] | None:
        """Fallback pitch shift using only stdlib wave module.

        Returns the raw frames with the *pitched* playback rate; returning
        the original rate (previous behavior) made the shift inaudible.
        """
        if not audio_path.lower().endswith(".wav"):
            return None
        try:
            with wave.open(audio_path, "rb") as w:
                nch = w.getnchannels()
                sw = w.getsampwidth()
                orig_rate = w.getframerate()
                frames = w.readframes(w.getnframes())
            return frames, int(orig_rate * self._pitch * pitch_mult), nch, sw
        except Exception as e:
            logger.warning("wave pitch shift failed: %s", e)
            return None

    def _play_via_winsound(self, audio_path: str, _framerate: int) -> bool:
        """Play a WAV file via winsound (blocks worker thread, safe to delete after)."""
        import winsound
        try:
            winsound.PlaySound(
                audio_path,
                winsound.SND_FILENAME | winsound.SND_SYNC,
            )
            return True
        except Exception as e:
            logger.warning("winsound playback failed: %s", e)
            return False

    def run(self) -> None:
        self._shutdown.clear()
        logger.info("TTS worker started")

        while not self._shutdown.is_set():
            try:
                item = self._queue.get(timeout=1)
            except queue.Empty:
                continue
            if isinstance(item, tuple):
                text, rate_mult, pitch_mult = item
            else:  # legacy plain-string items (tests/direct puts)
                text, rate_mult, pitch_mult = item, 1.0, 1.0

            self.speaking_started.emit()
            logger.debug("TTS processing utterance (chars=%d)", len(text))

            try:
                self._process_utterance(text, rate_mult, pitch_mult)
            except Exception as e:
                logger.warning("TTS utterance failed: %s", e)

            self.speaking_finished.emit()

    def _process_utterance(self, text: str, rate_mult: float = 1.0, pitch_mult: float = 1.0) -> None:
        temp_files: list[str] = []
        audio_source = self._generate_voice(text, rate_mult, pitch_mult)
        if audio_source is None:
            logger.warning("TTS generated no audio")
            return
        if isinstance(audio_source, str):
            temp_files.append(audio_source)

        if self._cancel.is_set():
            for p in temp_files:
                try:
                    os.remove(p)
                except OSError:
                    pass
            return

        result = self._apply_pitch_filter(audio_source, pitch_mult)

        if result is None and isinstance(audio_source, io.BytesIO):
            audio_source = self._generate_pyttsx3(text, rate_mult)
            if audio_source:
                temp_files.append(audio_source)
                result = self._apply_pitch_filter(audio_source, pitch_mult)
        elif result is None and isinstance(audio_source, str) and audio_source.endswith(".mp3"):
            audio_source = self._generate_pyttsx3(text, rate_mult)
            if audio_source:
                temp_files.append(audio_source)
                result = self._apply_pitch_filter(audio_source, pitch_mult)
        # else: str source stays in temp_files; tracked cleanup below removes it.

        if result is None:
            logger.warning("TTS audio conversion failed")
            for p in temp_files:
                try:
                    os.remove(p)
                except OSError:
                    pass
            return

        raw, play_rate, nch, sw = result

        if self._cancel.is_set():
            for p in temp_files:
                try:
                    os.remove(p)
                except OSError:
                    pass
            return

        fb_fd, fallback_path = tempfile.mkstemp(suffix=".wav", prefix="daemon_tts_playback_")
        os.close(fb_fd)
        temp_files.append(fallback_path)
        try:
            with wave.open(fallback_path, "wb") as w:
                w.setnchannels(nch)
                w.setsampwidth(sw)
                w.setframerate(play_rate)
                w.writeframes(raw)
            if not self._play_via_winsound(fallback_path, play_rate):
                raise RuntimeError("winsound did not play audio")
            logger.debug("TTS playback completed")
        except Exception as e:
            logger.warning("winsound playback failed: %s", e)
            try:
                import simpleaudio
                play_obj = simpleaudio.play_buffer(raw, nch, sw, play_rate)
                while play_obj.is_playing():
                    if self._shutdown.is_set():
                        play_obj.stop()
                        break
                    self.msleep(50)
            except ImportError:
                logger.warning("simpleaudio not available")
            except Exception as e2:
                logger.warning("simpleaudio fallback failed: %s", e2)
        finally:
            for p in temp_files:
                try:
                    os.remove(p)
                except OSError:
                    pass