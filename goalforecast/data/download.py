"""HTTP download with an on-disk cache and a manifest.

Design choices:
* Completed seasons never change, so once cached they are never re-downloaded.
* Files that can still change (current season, upcoming fixtures) are refreshed
  when older than ``max_age_hours``.
* If the network fails and a cached copy exists, we fall back to it and log a
  warning instead of crashing (graceful degradation).
* A manifest records URL, SHA-256, size and timestamp for every file, so a
  backtest can be tied to the exact bytes it ran on.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

from goalforecast import config

log = logging.getLogger(__name__)

USER_AGENT = "goalforecast-data/2.0 (+research; non-commercial)"


class DownloadError(RuntimeError):
    pass


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _manifest_path(dest: Path) -> Path:
    return dest.parent / "manifest.json"


def _read_manifest(dest: Path) -> dict:
    path = _manifest_path(dest)
    if path.exists():
        try:
            return json.loads(path.read_text())
        except json.JSONDecodeError:
            log.warning("Corrupt manifest %s, starting a new one", path)
    return {}


def _write_manifest_entry(dest: Path, url: str) -> None:
    manifest = _read_manifest(dest)
    manifest[dest.name] = {
        "url": url,
        "sha256": _sha256(dest),
        "bytes": dest.stat().st_size,
        "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    _manifest_path(dest).write_text(json.dumps(manifest, indent=2, sort_keys=True))


def is_fresh(dest: Path, max_age_hours: float | None) -> bool:
    if not dest.exists() or dest.stat().st_size == 0:
        return False
    if max_age_hours is None:  # immutable file
        return True
    age_hours = (time.time() - dest.stat().st_mtime) / 3600
    return age_hours < max_age_hours


def fetch(
    url: str,
    dest: Path,
    *,
    max_age_hours: float | None = None,
    timeout: float = 30.0,
    retries: int = 3,
    offline: bool | None = None,
) -> Path:
    """Return a local path for ``url``, downloading it only if the cache is stale."""
    offline = config.OFFLINE if offline is None else offline
    dest.parent.mkdir(parents=True, exist_ok=True)
    if is_fresh(dest, max_age_hours):
        return dest
    if offline:
        if dest.exists():
            return dest
        raise DownloadError(f"Offline mode and no cached copy of {url} at {dest}")

    last_err: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            resp = requests.get(url, timeout=timeout, headers={"User-Agent": USER_AGENT})
            if resp.status_code == 404:
                raise DownloadError(f"404 for {url}")
            resp.raise_for_status()
            if not resp.content.strip():
                raise DownloadError(f"Empty response for {url}")
            tmp = dest.with_suffix(dest.suffix + ".part")
            tmp.write_bytes(resp.content)
            tmp.replace(dest)  # atomic: readers never see a half-written file
            _write_manifest_entry(dest, url)
            log.info("Downloaded %s -> %s (%d bytes)", url, dest, len(resp.content))
            return dest
        except DownloadError:
            raise
        except requests.RequestException as err:  # network-level failure, retry
            last_err = err
            log.warning("Attempt %d/%d failed for %s: %s", attempt, retries, url, err)
            time.sleep(min(2**attempt, 8))
    if dest.exists():
        log.warning("Using stale cached copy of %s after download failure", url)
        return dest
    raise DownloadError(f"Could not download {url}: {last_err}")
