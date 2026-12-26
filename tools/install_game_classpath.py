#!/usr/bin/env python3
"""Copy build-owned game classpath artifacts into an instance.

The bridge runtime reads FERROLOOM_GAME_CLASSPATH at launch. The shared checkout
writes build/real-api-mod/game-classpath.txt, fabric-adapter.jar and the
extracted Fabric API modules under build/, and a later rebuild can replace all
of them. For a deferred launch (--no-launch) we preserve an instance-specific
classpath file and copies of those artifacts under <instance>/ferroloom/.
"""

from __future__ import annotations

import argparse
import os
import shutil
from pathlib import Path

from build_real_api_mod import GAME_CLASSPATH_FILE

ROOT = Path(__file__).resolve().parent.parent
BUILD_REAL_API_DIR = ROOT / "build" / "real-api-mod"


def install_game_classpath(
    instance_dir: Path,
    *,
    source_file: Path = GAME_CLASSPATH_FILE,
    build_real_api_dir: Path = BUILD_REAL_API_DIR,
) -> Path:
    instance_dir = instance_dir.resolve()
    if not instance_dir.is_dir():
        raise RuntimeError(f"instance directory not found: {instance_dir}")
    source_file = source_file.resolve()
    if not source_file.is_file():
        raise RuntimeError(f"game classpath file not found: {source_file}")
    entries = [
        entry
        for entry in source_file.read_text(encoding="utf-8").strip().split(os.pathsep)
        if entry
    ]
    if not entries:
        raise RuntimeError(f"empty game classpath file: {source_file}")

    build_real_api_dir = build_real_api_dir.resolve()
    runtime_dir = instance_dir / "ferroloom" / "game-runtime"
    staging = runtime_dir.with_name(f".game-runtime.tmp-{os.getpid()}")
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True)
    rewritten: list[str] = []
    try:
        for entry in entries:
            path = Path(entry).expanduser().resolve()
            try:
                relative = path.relative_to(build_real_api_dir)
            except ValueError:
                if not path.exists():
                    raise RuntimeError(f"game classpath entry does not exist: {path}") from None
                rewritten.append(str(path))
                continue
            if not path.is_file():
                raise RuntimeError(f"build classpath entry does not exist: {path}")
            destination = staging / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, destination)
            rewritten.append(str(runtime_dir / relative))
        shutil.rmtree(runtime_dir, ignore_errors=True)
        staging.rename(runtime_dir)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise

    target_file = instance_dir / "ferroloom" / "game-classpath.txt"
    target_file.parent.mkdir(parents=True, exist_ok=True)
    temporary = target_file.with_name(f".{target_file.name}.tmp-{os.getpid()}")
    try:
        temporary.write_text(os.pathsep.join(rewritten) + "\n", encoding="utf-8")
        os.replace(temporary, target_file)
    finally:
        temporary.unlink(missing_ok=True)
    print(f"game classpath -> {target_file}")
    return target_file


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--instance-dir", required=True, type=Path)
    parser.add_argument("--source", type=Path, default=GAME_CLASSPATH_FILE)
    args = parser.parse_args()
    try:
        install_game_classpath(args.instance_dir, source_file=args.source)
    except Exception as exc:
        raise SystemExit(f"error: {exc}") from exc


if __name__ == "__main__":
    main()
