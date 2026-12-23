"""Shared helpers for the FerroLoom developer scripts."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RUNTIME = ROOT / "runtime"
BUILD = ROOT / "build"
BRIDGE_SOURCE = ROOT / "bridge" / "src" / "main"
BRIDGE_JAR = BUILD / "bridge" / "ferroloom-bridge.jar"
EXAMPLE_DIR = ROOT / "examples" / "fabric-mod"
EXAMPLE_JAR = EXAMPLE_DIR / "build" / "ferroloom-example.jar"


def tool(name: str) -> str:
    java_home = os.environ.get("JAVA_HOME")
    if java_home:
        candidate = Path(java_home) / "bin" / name
        if candidate.is_file():
            return str(candidate)
    found = shutil.which(name)
    if found:
        return found
    raise SystemExit(f"missing required tool: {name}")


def run(cmd: list[str]) -> None:
    printable = " ".join(str(part) for part in cmd)
    print(f"+ {printable}")
    subprocess.run(cmd, check=True)


def runtime_jars() -> list[Path]:
    if not RUNTIME.is_dir():
        raise SystemExit(
            f"missing {RUNTIME}; run `python3 tools/fetch_jvm_libs.py` first"
        )
    jars = sorted(RUNTIME.glob("*.jar"))
    if not jars:
        raise SystemExit(
            f"no jars in {RUNTIME}; run `python3 tools/fetch_jvm_libs.py` first"
        )
    return jars


def classpath(*extra: Path) -> str:
    entries = [str(path) for path in extra if path is not None]
    entries.extend(str(path) for path in runtime_jars())
    return os.pathsep.join(entries)
