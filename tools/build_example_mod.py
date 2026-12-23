#!/usr/bin/env python3
"""Compile the FerroLoom example Fabric mod into examples/fabric-mod/build/."""

from __future__ import annotations

import shutil

from common import BRIDGE_JAR, BUILD, EXAMPLE_DIR, EXAMPLE_JAR, classpath, run, tool


def build_example_mod():
    if not BRIDGE_JAR.is_file():
        raise SystemExit(
            f"missing {BRIDGE_JAR}; run `python3 tools/build_bridge.py` first"
        )
    source_root = EXAMPLE_DIR / "src" / "main" / "java"
    resources = EXAMPLE_DIR / "src" / "main" / "resources"
    classes = BUILD / "example-mod" / "classes"
    shutil.rmtree(classes, ignore_errors=True)
    classes.mkdir(parents=True, exist_ok=True)

    sources = sorted(str(path) for path in source_root.rglob("*.java"))
    if not sources:
        raise SystemExit(f"no Java sources found under {source_root}")

    run([tool("javac"), "-cp", classpath(BRIDGE_JAR), "-d", str(classes), *sources])
    shutil.copytree(resources, classes, dirs_exist_ok=True)

    EXAMPLE_JAR.parent.mkdir(parents=True, exist_ok=True)
    EXAMPLE_JAR.unlink(missing_ok=True)
    run([tool("jar"), "--create", "--file", str(EXAMPLE_JAR), "-C", str(classes), "."])
    print(f"built {EXAMPLE_JAR}")
    return EXAMPLE_JAR


if __name__ == "__main__":
    build_example_mod()
