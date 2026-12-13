# tests/test_auto_updater.py
import hashlib

import pytest

from src.system.auto_updater import check_for_update, download_update, parse_version


def test_parse_version():
    assert parse_version("v1.2.3") == (1, 2, 3)
    assert parse_version("1.2") == (1, 2, 0)
    assert parse_version("v0.10.0") > parse_version("v0.9.9")


class _Resp:
    def __init__(self, payload, status=200):
        self._payload = payload
        self.status_code = status

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code != 200:
            raise RuntimeError(self.status_code)

    def iter_content(self, chunk_size=8192):
        yield b"chunk1"
        yield b"chunk2"


def _release(assets):
    return {"tag_name": "v9.9.9", "assets": [
        {"name": n, "browser_download_url": f"https://example.test/{n}"} for n in assets
    ]}


def test_check_prefers_installer_asset():
    upd = check_for_update(current="0.1.0", fetcher=lambda url, timeout: _Resp(
        _release(["Daemon-v9.9.9-windows.zip", "DaemonSetup-v9.9.9.exe"])))
    assert upd is not None
    assert upd["version"] == "9.9.9"
    assert upd["url"].endswith(".exe")


def test_check_zip_fallback_and_up_to_date():
    upd = check_for_update(current="0.1.0", fetcher=lambda url, timeout: _Resp(
        _release(["Daemon-v9.9.9-windows.zip"])))
    assert upd["url"].endswith(".zip")
    assert check_for_update(current="9.9.9", fetcher=lambda url, timeout: _Resp(
        _release(["DaemonSetup-v9.9.9.exe"]))) is None


def test_check_fail_soft():
    def boom(url, timeout):
        raise ConnectionError("offline")

    assert check_for_update(current="0.1.0", fetcher=boom) is None
    assert check_for_update(current="0.1.0", fetcher=lambda u, timeout: _Resp({}, 404)) is None


def test_check_skips_assets_without_daemon_prefix():
    upd = check_for_update(current="0.1.0", fetcher=lambda url, timeout: _Resp(
        _release(["OtherSetup-v9.9.9.exe", "random-v9.9.9.zip"])))
    assert upd is None


def test_check_malformed_payload_assets_string_returns_none():
    upd = check_for_update(current="0.1.0", fetcher=lambda url, timeout: _Resp(
        {"tag_name": "v9.9.9", "assets": "nope"}))
    assert upd is None


def test_check_includes_digest_when_asset_provides_it():
    payload = {"tag_name": "v9.9.9", "assets": [{
        "name": "DaemonSetup-v9.9.9.exe",
        "browser_download_url": "https://example.test/DaemonSetup-v9.9.9.exe",
        "digest": "sha256:abc123",
    }]}
    upd = check_for_update(current="0.1.0", fetcher=lambda url, timeout: _Resp(payload))
    assert upd["digest"] == "sha256:abc123"


def test_download_oversize_aborts_and_deletes(tmp_path):
    dest = tmp_path / "DaemonSetup.exe"
    with pytest.raises(ValueError):
        download_update("https://example.test/x.exe", dest,
                        fetcher=lambda url, timeout=10, stream=True: _Resp(None),
                        max_bytes=5)
    assert not dest.exists()


def test_download_digest_mismatch_raises_and_deletes(tmp_path):
    dest = tmp_path / "DaemonSetup.exe"
    with pytest.raises(ValueError):
        download_update("https://example.test/x.exe", dest,
                        fetcher=lambda url, timeout=10, stream=True: _Resp(None),
                        digest="sha256:" + "0" * 64)
    assert not dest.exists()


def test_download_digest_match_returns_path(tmp_path):
    dest = tmp_path / "DaemonSetup.exe"
    good = "sha256:" + hashlib.sha256(b"chunk1chunk2").hexdigest()
    out = download_update("https://example.test/x.exe", dest,
                          fetcher=lambda url, timeout=10, stream=True: _Resp(None),
                          digest=good)
    assert out == dest
    assert dest.read_bytes() == b"chunk1chunk2"


def test_download_writes_bytes(tmp_path):
    dest = tmp_path / "DaemonSetup.exe"
    download_update("https://example.test/x.exe", dest, fetcher=lambda url, timeout=10, stream=True: _Resp(None))
    assert dest.read_bytes() == b"chunk1chunk2"
