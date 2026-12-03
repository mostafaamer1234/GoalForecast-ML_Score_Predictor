"""A minimal file-system model registry with versioning and integrity checks.

Layout::

    models/registry/<sport>/<version>/model.joblib
    models/registry/<sport>/<version>/metadata.json
    models/registry/<sport>/LATEST            (text file: the promoted version)

A version id is ``<sport>-<UTC timestamp>-<first 8 hex of the artifact SHA-256>``,
so it sorts by time and identifies the exact bytes. ``metadata.json`` records
the training data range, feature names, library versions, git commit and the
backtest headline, so any prediction can be traced back to how it was made.

Why not MLflow: one less service to run for a single-developer project; the
layout maps one-to-one onto an MLflow/S3 registry if it ever needs to.

Security note: joblib/pickle executes code on load. Only load artifacts this
pipeline wrote; the SHA-256 check detects corruption or tampering after write.
"""

from __future__ import annotations

import hashlib
import json
import logging
import platform
import subprocess
from datetime import UTC, datetime
from pathlib import Path

import joblib

from goalforecast import __version__, config

log = logging.getLogger(__name__)

TRACKED_LIBS = ("numpy", "pandas", "scipy", "sklearn", "xgboost", "joblib")


class ModelNotFound(LookupError):
    pass


def library_versions() -> dict[str, str]:
    import importlib

    out = {"python": platform.python_version(), "goalforecast": __version__}
    for lib in TRACKED_LIBS:
        try:
            out[lib] = importlib.import_module(lib).__version__
        except Exception:  # pragma: no cover - optional
            out[lib] = "missing"
    return out


def git_commit() -> str | None:
    try:
        return subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"], cwd=config.REPO_ROOT, capture_output=True, text=True, timeout=5
        ).stdout.strip() or None
    except Exception:
        return None


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


class ModelRegistry:
    def __init__(self, root: Path | None = None) -> None:
        self.root = Path(root) if root else config.MODEL_DIR / "registry"

    def _sport_dir(self, sport: str) -> Path:
        return self.root / sport

    def save(self, sport: str, artifact: dict, metadata: dict, promote: bool = True) -> str:
        sport_dir = self._sport_dir(sport)
        tmp = sport_dir / f".tmp-{datetime.now(UTC).strftime('%Y%m%d%H%M%S%f')}"
        tmp.mkdir(parents=True)
        joblib.dump(artifact, tmp / "model.joblib", compress=3)
        digest = _sha256(tmp / "model.joblib")
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        version = f"{sport}-{stamp}-{digest[:8]}"
        meta = {
            "version": version,
            "sport": sport,
            "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "sha256": digest,
            "git_commit": git_commit(),
            "libraries": library_versions(),
            **metadata,
        }
        (tmp / "metadata.json").write_text(json.dumps(meta, indent=2, default=str))
        final = sport_dir / version
        tmp.rename(final)
        if promote:
            self.promote(sport, version)
        log.info("Saved %s to %s", version, final)
        return version

    def promote(self, sport: str, version: str) -> None:
        if not (self._sport_dir(sport) / version / "model.joblib").exists():
            raise ModelNotFound(f"{sport}/{version}")
        latest = self._sport_dir(sport) / "LATEST"
        tmp = latest.with_suffix(".tmp")
        tmp.write_text(version)
        tmp.replace(latest)

    def latest_version(self, sport: str) -> str | None:
        latest = self._sport_dir(sport) / "LATEST"
        return latest.read_text().strip() if latest.exists() else None

    def list(self, sport: str | None = None) -> list[dict]:
        sports = [sport] if sport else sorted(p.name for p in self.root.glob("*") if p.is_dir())
        out = []
        for s in sports:
            latest = self.latest_version(s)
            for meta_path in sorted(self._sport_dir(s).glob("*/metadata.json")):
                meta = json.loads(meta_path.read_text())
                meta["is_latest"] = meta["version"] == latest
                out.append(meta)
        return out

    def load(self, sport: str, version: str = "latest") -> tuple[dict, dict]:
        version = self.latest_version(sport) if version == "latest" else version
        if not version:
            raise ModelNotFound(f"no promoted model for {sport} in {self.root}; run `python -m goalforecast train`")
        vdir = self._sport_dir(sport) / version
        if not (vdir / "model.joblib").exists():
            raise ModelNotFound(f"{sport}/{version}")
        meta = json.loads((vdir / "metadata.json").read_text())
        if _sha256(vdir / "model.joblib") != meta["sha256"]:
            raise RuntimeError(f"checksum mismatch for {sport}/{version}: artifact changed after it was written")
        current = library_versions()
        for lib in ("sklearn", "xgboost"):
            if meta["libraries"].get(lib) != current.get(lib):
                log.warning(
                    "%s was trained with %s %s but %s is installed; retrain if predictions look off",
                    version, lib, meta["libraries"].get(lib), current.get(lib),
                )
        return joblib.load(vdir / "model.joblib"), meta
