# tests/test_build_script.py
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUILD = (ROOT / "build.ps1").read_text(encoding="utf-8")
RELEASE = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")


def test_ffmpeg_sha256_mismatch_throws_outside_download_try():
    # The hash verify must sit AFTER the download try/catch: inside the try,
    # the mismatch throw would be swallowed by the catch and fall through to
    # PATH staging, silently shipping an unpinned ffmpeg.
    catch_at = BUILD.index("} catch {")
    verify_at = BUILD.index("$actualSha -ne $ffmpegSha256")
    assert verify_at > catch_at
    assert "SHA256 mismatch" in BUILD
    # PATH fallback stays for download failures only.
    assert "trying PATH copy" in BUILD


def test_release_publish_job_sets_gh_repo():
    # The publish job has no checkout/git remote, so gh needs GH_REPO to
    # determine the target repository.
    assert "GH_REPO: ${{ github.repository }}" in RELEASE
