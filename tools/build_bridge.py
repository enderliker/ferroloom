#!/usr/bin/env python3
"""Compile the FerroLoom JVM bridge into build/bridge/ferroloom-bridge.jar."""

from __future__ import annotations

import shutil

from common import BRIDGE_JAR, BRIDGE_SOURCE, BUILD, classpath, run, tool


def build_bridge():
    source_root = BRIDGE_SOURCE / "java"
    resources = BRIDGE_SOURCE / "resources"
    classes = BUILD / "bridge" / "classes"
    shutil.rmtree(classes, ignore_errors=True)
    classes.mkdir(parents=True, exist_ok=True)

    sources = sorted(str(path) for path in source_root.rglob("*.java"))
    if not sources:
        raise SystemExit(f"no Java sources found under {source_root}")

    run([tool("javac"), "-cp", classpath(), "-d", str(classes), *sources])
    shutil.copytree(resources, classes, dirs_exist_ok=True)

    BRIDGE_JAR.parent.mkdir(parents=True, exist_ok=True)
    BRIDGE_JAR.unlink(missing_ok=True)
    run([tool("jar"), "--create", "--file", str(BRIDGE_JAR), "-C", str(classes), "."])
    print(f"built {BRIDGE_JAR}")
    return BRIDGE_JAR


if __name__ == "__main__":
    build_bridge()
