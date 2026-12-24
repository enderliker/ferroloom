#!/usr/bin/env python3
"""Test exposing fabric-resource-loader-v0 and loading its mod resources."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import zipfile
from pathlib import Path

from analyze_mod import analyze_jar
from build_bridge import build_bridge
from common import ROOT, classpath, run, tool
from generate_content_mod import generate_content_mod, prepare_generator
from test_bridge import BridgeProcess

FIXTURE = ROOT / "tests" / "fixtures" / "resource-loader"
MOD_ID = "ferroloom_resourceloader"


def build_fixture(tmp: Path) -> Path:
    classes = tmp / "classes"
    shutil.copytree(FIXTURE, classes)
    jar_path = tmp / "resource-loader.jar"
    run([tool("jar"), "--create", "--file", str(jar_path), "-C", str(classes), "."])
    return jar_path


def build_api_using_mod(tmp: Path, game_classpath: str) -> Path:
    src = tmp / "api-src" / "dev" / "ferroloom" / "fixture" / "rl"
    src.mkdir(parents=True)
    (src / "ResourceLoadListenerMod.java").write_text(
        """\
package dev.ferroloom.fixture.rl;

import net.fabricmc.api.ModInitializer;
import net.fabricmc.fabric.api.resource.ResourceManagerHelper;

public final class ResourceLoadListenerMod implements ModInitializer {
    @Override
    public void onInitialize() {
        Class<?> helperClass = ResourceManagerHelper.class;
        if (helperClass == null) {
            throw new IllegalStateException();
        }
    }
}
""",
        encoding="utf-8",
    )
    metadata = {
        "schemaVersion": 1,
        "id": "ferroloom_rl_listener",
        "version": "1.0.0",
        "environment": "*",
        "entrypoints": {"main": ["dev.ferroloom.fixture.rl.ResourceLoadListenerMod"]},
        "depends": {
            "fabricloader": ">=0.20.1",
            "minecraft": "*",
            "fabric-resource-loader-v0": "*",
        },
    }
    classes = tmp / "api-classes"
    classes.mkdir()
    run(
        [
            tool("javac"),
            "-cp",
            game_classpath + os.pathsep + classpath(),
            "-d",
            str(classes),
            str(src / "ResourceLoadListenerMod.java"),
        ]
    )
    (classes / "fabric.mod.json").write_text(json.dumps(metadata), encoding="utf-8")
    jar_path = tmp / "resource-loader-listener.jar"
    run([tool("jar"), "--create", "--file", str(jar_path), "-C", str(classes), "."])
    return jar_path


def main() -> None:
    build_bridge()
    game_classpath = prepare_generator()
    with tempfile.TemporaryDirectory(prefix="ferroloom-rl-") as tmp_name:
        tmp = Path(tmp_name)
        jar = build_fixture(tmp)
        mods_dir = tmp / "mods"
        mods_dir.mkdir()
        shutil.copy2(jar, mods_dir / jar.name)
        report_path = tmp / "report.json"
        process = BridgeProcess(
            mods_dir,
            tmp / "game",
            env={
                "FERROLOOM_GAME_CLASSPATH": game_classpath,
                "FERROLOOM_CONTENT_REPORT": str(report_path),
            },
        )
        try:
            event = process.wait_for(
                lambda item: item.get("type") in ("ready", "error"), timeout=30.0
            )
            if event.get("type") == "error":
                raise AssertionError(f"resource-loader fixture failed: {event}\n{process.stderr_text()}")
            process.send('{"type":"shutdown"}\n')
            code, stderr = process.finish(timeout=10.0)
        finally:
            process.abort()
        assert code == 0, f"expected exit 0, got {code}; stderr:\n{stderr}"
        report = json.loads(report_path.read_text(encoding="utf-8"))
        mod_report = next(item for item in report["mods"] if item["id"] == MOD_ID)
        assert MOD_ID in mod_report["namespaces"], mod_report

        hmod = generate_content_mod(jar, tmp / "out", game_classpath=game_classpath)
        assert hmod is not None and hmod.is_file(), hmod
        with zipfile.ZipFile(hmod) as archive:
            names = set(archive.namelist())
            assert f"data/{MOD_ID}/recipe/stone_to_sticks.json" in names, names
            assert f"assets/{MOD_ID}/lang/en_us.json" in names, names
            recipe = json.loads(
                archive.read(f"data/{MOD_ID}/recipe/stone_to_sticks.json")
            )
            assert recipe["result"]["id"] == "minecraft:stick", recipe

        analysis = analyze_jar(jar)
        assert analysis.verdict == "compatible", (
            analysis.blockers,
            analysis.partial,
            analysis.supported,
        )
        assert any("fabric-resource-loader-v0" in item for item in analysis.supported), analysis.supported

        listener_jar = build_api_using_mod(tmp, game_classpath)
        listener = analyze_jar(listener_jar)
        assert listener.verdict == "parcial", (listener.blockers, listener.partial)
        assert any("resource reload" in reason for reason in listener.partial), listener.partial

    print("Resource loader bridge test passed.")


if __name__ == "__main__":
    main()
