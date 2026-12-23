#!/usr/bin/env python3
"""Download pinned Fabric mod jars into build/mods/ (gitignored) with SHA-256 checks."""

from __future__ import annotations

import hashlib
import urllib.request
from pathlib import Path

from common import BUILD

MOD_ARTIFACTS = [
    (
        "logcleaner-1.0.0.jar",
        "https://cdn.modrinth.com/data/hwRo6mwQ/versions/wrFyE1h4/logcleaner-1.0.0.jar",
        "ddd524aa21ed0053f149f45b8cc6212c1be718c65aef96db88a4f0354c61e798",
    ),
]


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def ensure_mods(target: Path | None = None) -> dict[str, Path]:
    mods_dir = target if target is not None else BUILD / "mods"
    mods_dir.mkdir(parents=True, exist_ok=True)
    result: dict[str, Path] = {}
    for filename, url, expected in MOD_ARTIFACTS:
        destination = mods_dir / filename
        result[filename] = destination
        if destination.is_file() and sha256(destination) == expected:
            print(f"ok       {filename}")
            continue

        print(f"fetching {filename}")
        partial = destination.with_name(destination.name + ".part")
        try:
            urllib.request.urlretrieve(url, partial)
            actual = sha256(partial)
            if actual != expected:
                raise SystemExit(
                    f"sha256 mismatch for {filename}: expected {expected}, got {actual}"
                )
            partial.replace(destination)
        finally:
            partial.unlink(missing_ok=True)
        print(f"verified {filename}")
    return result


if __name__ == "__main__":
    ensure_mods()
