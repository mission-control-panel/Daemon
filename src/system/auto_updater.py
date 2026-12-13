# src/system/auto_updater.py
"""Check GitHub Releases for a newer Daemon and download the update asset.

Manual-only (menu -> Check for updates): no network surprise at boot.
All failures are fail-soft (returns None) -- an update check must never
break the pet.
"""
from __future__ import annotations

import hashlib
import logging
from pathlib import Path

import requests

logger = logging.getLogger(__name__)

APP_VERSION = "0.1.0"
REPO = "mission-control-panel/Daemon"
RELEASES_LATEST_URL = f"https://api.github.com/repos/{REPO}/releases/latest"
ASSET_PREFIX = "Daemon"
MAX_DOWNLOAD_BYTES = 500 * 1024 * 1024


def parse_version(tag: str) -> tuple[int, ...]:
    parts = []
    for piece in str(tag).strip().lstrip("vV").split("."):
        digits = "".join(ch for ch in piece if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts[:3])


def _pick_asset(assets) -> dict | None:
    """Preferred asset dict: Daemon-prefixed name, .exe before .zip."""
    if not isinstance(assets, list):
        return None
    named = [
        a for a in assets
        if isinstance(a, dict)
        and str(a.get("name", "")).startswith(ASSET_PREFIX)
        and a.get("browser_download_url")
    ]
    for suffix in (".exe", ".zip"):
        for asset in named:
            if str(asset.get("name", "")).lower().endswith(suffix):
                return asset
    return None


def _pick_asset_url(assets: list[dict]) -> str | None:
    asset = _pick_asset(assets)
    return asset.get("browser_download_url") if asset else None


def check_for_update(current: str = APP_VERSION, fetcher=requests.get) -> dict | None:
    """Return {version, url[, digest]} if a newer release exists, else None."""
    try:
        resp = fetcher(RELEASES_LATEST_URL, timeout=10)
        resp.raise_for_status()
        payload = resp.json()
        tag = payload.get("tag_name", "")
        if parse_version(tag) <= parse_version(current):
            return None
        asset = _pick_asset(payload.get("assets", []))
        if not asset:
            return None
    except Exception as exc:
        logger.debug("Update check failed: %s", type(exc).__name__)
        return None
    result = {"version": tag.lstrip("vV"), "url": asset["browser_download_url"]}
    digest = asset.get("digest")
    if digest:
        result["digest"] = digest
    return result


def _expected_sha256(digest: str) -> str | None:
    """Expected hex digest, or None for a non-sha256 digest (never matches)."""
    text = str(digest).strip()
    if ":" in text:
        algo, _, hexpart = text.partition(":")
        if algo.casefold() != "sha256":
            return None
        text = hexpart.strip()
    return text.casefold()


def download_update(url: str, dest: Path, fetcher=requests.get,
                    digest: str | None = None, expected_digest: str | None = None,
                    max_bytes: int = MAX_DOWNLOAD_BYTES) -> Path:
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    resp = fetcher(url, timeout=60, stream=True)
    resp.raise_for_status()
    hasher = hashlib.sha256()
    total = 0
    try:
        with open(dest, "wb") as fh:
            for chunk in resp.iter_content(chunk_size=8192):
                if chunk:
                    total += len(chunk)
                    if total > max_bytes:
                        raise ValueError(f"update download exceeds {max_bytes} bytes")
                    hasher.update(chunk)
                    fh.write(chunk)
        effective = digest or expected_digest or ""
        if effective and _expected_sha256(effective) != hasher.hexdigest().casefold():
            raise ValueError("update download digest mismatch")
    except BaseException:
        # Never leave a partial/mismatched installer behind.
        try:
            dest.unlink()
        except OSError:
            pass
        raise
    return dest
