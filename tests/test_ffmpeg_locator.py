# tests/test_ffmpeg_locator.py
import os

from src.system.ffmpeg_locator import find_ffmpeg


def test_env_override_wins(tmp_path, monkeypatch):
    fake = tmp_path / "ffmpeg.exe"
    fake.write_bytes(b"x")
    monkeypatch.setenv("DAEMON_FFMPEG", str(fake))
    assert find_ffmpeg() == str(fake)


def test_bundled_beats_path(tmp_path, monkeypatch):
    monkeypatch.delenv("DAEMON_FFMPEG", raising=False)
    bundled = tmp_path / "bin" / "ffmpeg.exe"
    bundled.parent.mkdir()
    bundled.write_bytes(b"x")
    monkeypatch.setattr("src.system.ffmpeg_locator.shutil.which",
                        lambda _: "C:/system/ffmpeg.exe")
    assert find_ffmpeg(search_dirs=[str(bundled.parent)]) == str(bundled)


def test_falls_back_to_path(tmp_path, monkeypatch):
    monkeypatch.delenv("DAEMON_FFMPEG", raising=False)
    monkeypatch.setattr("src.system.ffmpeg_locator.shutil.which",
                        lambda _: "C:/system/ffmpeg.exe")
    assert find_ffmpeg(search_dirs=[str(tmp_path / "nope")]) == "C:/system/ffmpeg.exe"


def test_none_when_nowhere(tmp_path, monkeypatch):
    monkeypatch.delenv("DAEMON_FFMPEG", raising=False)
    monkeypatch.setattr("src.system.ffmpeg_locator.shutil.which", lambda _: None)
    assert find_ffmpeg(search_dirs=[str(tmp_path / "nope")]) is None


def test_decode_result_uses_locator(monkeypatch):
    # _decode_mp3_with_ffmpeg must pass the located path, not bare "ffmpeg".
    import io
    from src.system import tts_worker as tw

    seen = {}

    class Done:
        stdout = b""

    def fake_run(argv, **kw):
        seen["argv0"] = argv[0]
        raise RuntimeError("stop after capture")

    monkeypatch.setattr(tw, "find_ffmpeg", lambda: "C:/bundled/ffmpeg.exe")
    monkeypatch.setattr(tw.subprocess, "run", fake_run)
    worker = tw.TTSWorker.__new__(tw.TTSWorker)
    worker._decode_mp3_with_ffmpeg(io.BytesIO(b"mp3"))
    assert seen["argv0"] == "C:/bundled/ffmpeg.exe"


def test_decode_falls_back_to_bare_ffmpeg_name(monkeypatch):
    # CI runners have no ffmpeg on PATH and mock subprocess.run; the decode
    # must still attempt the bare name (old behavior) instead of bailing out.
    import io
    from src.system import tts_worker as tw

    seen = {}

    def fake_run(argv, **kw):
        seen["argv0"] = argv[0]
        raise RuntimeError("stop after capture")

    monkeypatch.setattr(tw, "find_ffmpeg", lambda: None)
    monkeypatch.setattr(tw.subprocess, "run", fake_run)
    worker = tw.TTSWorker.__new__(tw.TTSWorker)
    worker._decode_mp3_with_ffmpeg(io.BytesIO(b"mp3"))
    assert seen["argv0"] == "ffmpeg"
