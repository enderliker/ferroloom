#!/usr/bin/env python3
"""Install the Java bridge runtime and example mod into a scratch instance dir."""

from __future__ import annotations

import argparse
import shutil
from pathlib import Path

from common import BRIDGE_JAR, EXAMPLE_JAR, RUNTIME


def install(instance_dir: Path, *, include_example: bool = True) -> tuple[Path, Path]:
    if not BRIDGE_JAR.is_file():
        raise SystemExit(
            f"missing {BRIDGE_JAR}; run `python3 tools/build_bridge.py` first"
        )
    jars = sorted(RUNTIME.glob("*.jar")) if RUNTIME.is_dir() else []
    if not jars:
        raise SystemExit(
            f"no jars in {RUNTIME}; run `python3 tools/fetch_jvm_libs.py` first"
        )
    if include_example and not EXAMPLE_JAR.is_file():
        raise SystemExit(
            f"missing {EXAMPLE_JAR}; run `python3 tools/build_example_mod.py` first"
        )

    instance_dir = instance_dir.resolve()
    bridge_dir = instance_dir / "ferroloom" / "bridge"
    mods_dir = instance_dir / "fabric-mods"

    shutil.rmtree(bridge_dir, ignore_errors=True)
    bridge_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(BRIDGE_JAR, bridge_dir / "ferroloom-bridge.jar")
    for jar in jars:
        shutil.copy2(jar, bridge_dir / jar.name)

    mods_dir.mkdir(parents=True, exist_ok=True)
    if include_example:
        shutil.copy2(EXAMPLE_JAR, mods_dir / EXAMPLE_JAR.name)

    print(f"bridge runtime -> {bridge_dir}")
    print(f"fabric mods    -> {mods_dir}")
    return bridge_dir, mods_dir


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--instance-dir",
        required=True,
        type=Path,
        help="scratch instance/game directory (--game-dir for horizon-client)",
    )
    parser.add_argument(
        "--skip-example",
        action="store_true",
        help="do not copy the example Fabric mod jar",
    )
    args = parser.parse_args()
    install(args.instance_dir, include_example=not args.skip_example)


if __name__ == "__main__":
    main()
