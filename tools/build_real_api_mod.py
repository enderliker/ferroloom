#!/usr/bin/env python3
"""Build the real-API experiment adapter and Fabric mod.

Minecraft classes are only read from the user's local installation (never copied into
the repository). The adapter jar contains only our own bridge/Fabric-event adapter
classes; the mod jar contains only the example mod.
"""

from __future__ import annotations

import json
import os
import shutil
import zipfile
from pathlib import Path

from common import BRIDGE_JAR, BUILD, RUNTIME, classpath, run, tool

EXPERIMENT_DIR = Path(__file__).resolve().parent.parent / "examples" / "real-api-mod"
ADAPTER_JAR = BUILD / "real-api-mod" / "fabric-adapter.jar"
REAL_API_JAR = EXPERIMENT_DIR / "build" / "ferroloom-realapi.jar"
GAME_CLASSPATH_FILE = BUILD / "real-api-mod" / "game-classpath.txt"
FABRIC_API_JAR = RUNTIME / "fabric-api-0.170.1+26.4.1.jar"
FABRIC_API_MODULES_DIR = BUILD / "real-api-mod" / "fabric-api-modules"
MC_VERSION = os.environ.get("FERROLOOM_MINECRAFT_VERSION", "26.4.1")


def fabric_api_modules() -> list[Path]:
    if not FABRIC_API_JAR.is_file():
        raise SystemExit(
            f"missing {FABRIC_API_JAR}; run `python3 tools/fetch_jvm_libs.py` first"
        )
    FABRIC_API_MODULES_DIR.mkdir(parents=True, exist_ok=True)
    modules: list[Path] = []
    with zipfile.ZipFile(FABRIC_API_JAR) as outer:
        for name in sorted(outer.namelist()):
            if not (name.startswith("META-INF/jars/") and name.endswith(".jar")):
                continue
            data = outer.read(name)
            destination = FABRIC_API_MODULES_DIR / Path(name).name
            if not destination.is_file() or destination.stat().st_size != len(data):
                destination.write_bytes(data)
            modules.append(destination)
    if not modules:
        raise SystemExit(f"no nested module jars in {FABRIC_API_JAR}")
    return modules


def _prism_paths(version: str) -> tuple[Path, Path, Path]:
    base = Path(os.path.expanduser("~/.local/share/PrismLauncher"))
    version_json = Path(
        os.environ.get(
            "FERROLOOM_MINECRAFT_VERSION_JSON",
            str(base / "meta" / "net.minecraft" / f"{version}.json"),
        )
    )
    libraries = Path(
        os.environ.get("FERROLOOM_MINECRAFT_LIBRARIES", str(base / "libraries"))
    )
    client_jar = Path(
        os.environ.get(
            "FERROLOOM_MINECRAFT_JAR",
            str(libraries / "com" / "mojang" / "minecraft" / version / f"minecraft-{version}-client.jar"),
        )
    )
    return version_json, libraries, client_jar


def minecraft_classpath() -> list[Path]:
    explicit = os.environ.get("FERROLOOM_MINECRAFT_CLASSPATH")
    if explicit:
        entries = [Path(entry).expanduser() for entry in explicit.split(os.pathsep) if entry]
        missing = [str(path) for path in entries if not path.is_file()]
        if missing:
            raise SystemExit(f"FERROLOOM_MINECRAFT_CLASSPATH entries missing: {missing}")
        return entries

    version_json, libraries, client_jar = _prism_paths(MC_VERSION)
    if not version_json.is_file():
        raise SystemExit(
            f"local Minecraft {MC_VERSION} metadata not found: {version_json}\n"
            "Set FERROLOOM_MINECRAFT_VERSION_JSON / FERROLOOM_MINECRAFT_LIBRARIES / "
            "FERROLOOM_MINECRAFT_JAR, or FERROLOOM_MINECRAFT_CLASSPATH."
        )
    if not client_jar.is_file():
        raise SystemExit(f"local Minecraft client jar not found: {client_jar}")

    metadata = json.loads(version_json.read_text(encoding="utf-8"))
    jars: list[Path] = []
    for library in metadata.get("libraries", []):
        parts = library["name"].split(":")
        if len(parts) < 3:
            continue
        group, artifact, version = parts[:3]
        classifier = parts[3] if len(parts) > 3 else None
        filename = f"{artifact}-{version}"
        if classifier:
            filename += f"-{classifier}"
        filename += ".jar"
        candidate = libraries.joinpath(*group.split("."), artifact, version, filename)
        if candidate.is_file():
            jars.append(candidate)
    jars.append(client_jar)
    return jars


def build_real_api_mod() -> tuple[Path, Path, Path]:
    if not BRIDGE_JAR.is_file():
        raise SystemExit(
            f"missing {BRIDGE_JAR}; run `python3 tools/build_bridge.py` first"
        )

    mc_cp = minecraft_classpath()
    fabric_modules = fabric_api_modules()
    cp_text = os.pathsep.join(str(path) for path in [*mc_cp, *fabric_modules])

    adapter_classes = BUILD / "real-api-mod" / "adapter-classes"
    shutil.rmtree(adapter_classes, ignore_errors=True)
    adapter_classes.mkdir(parents=True)
    adapter_sources = sorted(
        str(path) for path in (EXPERIMENT_DIR / "adapter" / "src").rglob("*.java")
    )
    if not adapter_sources:
        raise SystemExit("no adapter sources found")
    run(
        [
            tool("javac"),
            "-cp",
            os.pathsep.join([cp_text, str(BRIDGE_JAR)]),
            "-d",
            str(adapter_classes),
            *adapter_sources,
        ]
    )
    ADAPTER_JAR.parent.mkdir(parents=True, exist_ok=True)
    ADAPTER_JAR.unlink(missing_ok=True)
    run([tool("jar"), "--create", "--file", str(ADAPTER_JAR), "-C", str(adapter_classes), "."])

    mod_classes = BUILD / "real-api-mod" / "mod-classes"
    shutil.rmtree(mod_classes, ignore_errors=True)
    mod_classes.mkdir(parents=True)
    mod_sources = sorted(
        str(path) for path in (EXPERIMENT_DIR / "src" / "main" / "java").rglob("*.java")
    )
    # Intentionally no bridge jar on the mod compile classpath: the mod must only use
    # standard Fabric API / Brigadier / Minecraft APIs.
    mod_cp = os.pathsep.join([cp_text, str(ADAPTER_JAR), classpath()])
    run([tool("javac"), "-cp", mod_cp, "-d", str(mod_classes), *mod_sources])
    resources = EXPERIMENT_DIR / "src" / "main" / "resources"
    shutil.copytree(resources, mod_classes, dirs_exist_ok=True)
    REAL_API_JAR.parent.mkdir(parents=True, exist_ok=True)
    REAL_API_JAR.unlink(missing_ok=True)
    run([tool("jar"), "--create", "--file", str(REAL_API_JAR), "-C", str(mod_classes), "."])

    runtime_game_cp = os.pathsep.join([cp_text, str(ADAPTER_JAR)])
    GAME_CLASSPATH_FILE.parent.mkdir(parents=True, exist_ok=True)
    GAME_CLASSPATH_FILE.write_text(runtime_game_cp + "\n", encoding="utf-8")
    print(f"built {ADAPTER_JAR}")
    print(f"built {REAL_API_JAR}")
    print(f"game classpath -> {GAME_CLASSPATH_FILE}")
    return ADAPTER_JAR, REAL_API_JAR, GAME_CLASSPATH_FILE


if __name__ == "__main__":
    build_real_api_mod()
