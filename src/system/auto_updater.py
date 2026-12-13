# src/system/auto_updater.py
"""Check GitHub Releases for a newer Daemon and download the update asset.

Manual-only (menu -> Check for updates): no network surprise at boot.
All failures are fail-soft (returns None) -- an update check must never
break the pet.
"""
from __future__ import annotations

import logging
from pathlib import Path

import requests

logger = logging.getLogger(__name__)

APP_VERSION = "0.1.0"
REPO = "mission-control-panel/Daemon"
RELEASES_LATEST_URL = f"https://api.github.com/repos/{REPO}/releases/latest"


def parse_version(tag: str) -> tuple[int, ...]:
    parts = []
    for piece in str(tag).strip().lstrip("vV").split("."):
        digits = "".join(ch for ch in piece if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts[:3])


def _pick_asset_url(assets: list[dict]) -> str | None:
    named = [(a.get("name", ""), a.get("browser_download_url", "")) for a in assets]
    for suffix in (".exe", ".zip"):
        for name, url in named:
            if name.lower().endswith(suffix) and url:
                return url
    return None


def check_for_update(current: str = APP_VERSION, fetcher=requests.get) -> dict | None:
    """Return {version, url} if a newer release exists, else None."""
    try:
        resp = fetcher(RELEASES_LATEST_URL, timeout=10)
        resp.raise_for_status()
        payload = resp.json()
    except Exception as exc:
        logger.debug("Update check failed: %s", type(exc).__name__)
        return None
    tag = payload.get("tag_name", "")
    if parse_version(tag) <= parse_version(current):
        return None
    url = _pick_asset_url(payload.get("assets", []))
    if not url:
        return None
    return {"version": tag.lstrip("vV"), "url": url}


def download_update(url: str, dest: Path, fetcher=requests.get) -> Path:
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    resp = fetcher(url, timeout=60, stream=True)
    resp.raise_for_status()
    with open(dest, "wb") as fh:
        for chunk in resp.iter_content(chunk_size=8192):
            if chunk:
                fh.write(chunk)
    return dest
