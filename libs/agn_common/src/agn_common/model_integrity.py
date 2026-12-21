"""Model files are checked against their SHA-256 values before loading (AGN-DOC-20 §10, NFR-PLT-SEC-007).

tools/download_models.py fetches each model at a pinned revision, checks the source files against ml/manifests, and
writes the SHA-256 of every installed file into the install's MANIFEST.json (`installed_sha256`). Installed files can
differ from the source files because some are converted (ONNX quantisation, CTranslate2, GGUF), and conversion is not
always bit-reproducible, so the installed hashes belong to the install. A missing, changed or unlisted file means
the model is not loaded. Unlisted files are refused too, because models loaded with trust_remote_code import Python
from their own directory.
"""
from __future__ import annotations

import hashlib
import json
import threading
from pathlib import Path
from typing import Any

IGNORED_DIRS = {"__pycache__", ".cache"}  # written by Python or the Hub client while loading, never loaded as weights
_verified: dict[tuple[str, int], dict[str, Any]] = {}
_lock = threading.Lock()


class ModelIntegrityError(RuntimeError):
    """The installed files do not match the manifest; the model must not be loaded."""


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(8 << 20):
            h.update(chunk)
    return h.hexdigest()


def installed_files(path: Path) -> list[str]:
    return sorted(str(p.relative_to(path)) for p in path.rglob("*")
                  if p.is_file() and p.name != "MANIFEST.json" and not IGNORED_DIRS & set(p.relative_to(path).parts))


def record(path: Path) -> dict[str, str]:
    """SHA-256 of every installed file, as download_models.py stores it."""
    return {f: file_sha256(path / f) for f in installed_files(path)}


def verify_model(path: Path) -> dict[str, Any]:
    """Check an installed model directory against its MANIFEST.json and return the manifest. Each directory is hashed
    once per process; a reinstall goes to a new revision directory, so the result cannot go stale."""
    path = Path(path).resolve()
    manifest_path = path / "MANIFEST.json"
    key = (str(path), manifest_path.stat().st_mtime_ns if manifest_path.exists() else 0)
    with _lock:
        if key in _verified:
            return _verified[key]
    if not manifest_path.exists():
        raise ModelIntegrityError(f"{path}: no MANIFEST.json; install the model with tools/download_models.py")
    manifest = json.loads(manifest_path.read_text())
    expected: dict[str, str] | None = manifest.get("installed_sha256")
    if not expected:
        raise ModelIntegrityError(f"{path}: MANIFEST.json has no installed_sha256; run "
                                  f"tools/download_models.py --record-hashes {manifest.get('model_id', '')}".rstrip())
    on_disk = set(installed_files(path))
    problems = [f"missing {f}" for f in sorted(set(expected) - on_disk)]
    problems += [f"unlisted {f}" for f in sorted(on_disk - set(expected))]
    problems += [f"changed {f}" for f in sorted(on_disk & set(expected)) if file_sha256(path / f) != expected[f]]
    if problems:
        raise ModelIntegrityError(f"{manifest.get('model_id', path.name)}: " + "; ".join(problems[:5])
                                  + (f" and {len(problems) - 5} more" if len(problems) > 5 else ""))
    with _lock:
        _verified[key] = manifest
    return manifest


def verify_file(path: Path, sha256: str) -> None:
    """A single file with a recorded checksum, such as a trained classifier and the checksum in its card."""
    if not sha256:
        raise ModelIntegrityError(f"{path}: no checksum recorded")
    if file_sha256(Path(path)) != sha256:
        raise ModelIntegrityError(f"{path}: SHA-256 does not match the recorded checksum")
