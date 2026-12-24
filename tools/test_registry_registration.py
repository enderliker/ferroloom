#!/usr/bin/env python3
"""Test potion/menu registration plus item/block registration and clear rejection."""

from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import tempfile
from pathlib import Path

from build_bridge import build_bridge
from common import ROOT, classpath, run, tool
from generate_content_mod import generate_content_mod, prepare_generator
from test_bridge import BridgeProcess

MOD_ID = "ferroloom_regtest"
MARKER = "FERROLOOM_REGISTRY_OK ferroloom_regtest:reg_item ferroloom_regtest:reg_block"


def build_fixture(tmp: Path, game_classpath: str) -> Path:
    fixture = ROOT / "tests" / "fixtures" / "registry-kinds"
    stub_src = tmp / "stub-src" / "net" / "minecraft" / "world" / "inventory"
    stub_src.mkdir(parents=True)
    (stub_src / "MenuType.java").write_text(
        """\
package net.minecraft.world.inventory;

import net.minecraft.world.entity.player.Inventory;
import net.minecraft.world.flag.FeatureFlagSet;

public class MenuType<T extends AbstractContainerMenu> {
    public interface MenuSupplier<T extends AbstractContainerMenu> {
        T create(int id, Inventory inventory);
    }

    public MenuType(MenuSupplier<T> supplier, FeatureFlagSet requiredFeatures) {
    }
}
""",
        encoding="utf-8",
    )
    compile_cp = game_classpath + os.pathsep + classpath()
    stub_classes = tmp / "stub-classes"
    stub_classes.mkdir()
    run(
        [
            tool("javac"),
            "-cp",
            compile_cp,
            "-d",
            str(stub_classes),
            str(stub_src / "MenuType.java"),
        ]
    )
    classes = tmp / "classes"
    classes.mkdir()
    sources = sorted(str(p) for p in (fixture / "src").rglob("*.java"))
    cp = os.pathsep.join([str(stub_classes), compile_cp])
    run([tool("javac"), "-cp", cp, "-d", str(classes), *sources])
    shutil.copy2(fixture / "fabric.mod.json", classes / "fabric.mod.json")
    jar_path = tmp / "registry-kinds.jar"
    run([tool("jar"), "--create", "--file", str(jar_path), "-C", str(classes), "."])
    return jar_path


def main() -> None:
    build_bridge()
    game_classpath = prepare_generator()
    with tempfile.TemporaryDirectory(prefix="ferroloom-regtest-") as tmp_name:
        tmp = Path(tmp_name)
        jar = build_fixture(tmp, game_classpath)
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
                raise AssertionError(f"registry fixture failed: {event}\n{process.stderr_text()}")
            assert any(
                item.get("type") == "entrypoint_ok" and item.get("mod") == MOD_ID
                for item in process.events
            ), process.events
            stderr = process.stderr_text()
            assert MARKER in stderr, stderr
            process.send('{"type":"shutdown"}\n')
            code, stderr = process.finish(timeout=10.0)
        finally:
            process.abort()
        assert code == 0, f"expected exit 0, got {code}; stderr:\n{stderr}"
        assert MARKER in stderr, stderr
        report = json.loads(report_path.read_text(encoding="utf-8"))
        mod_report = next(item for item in report["mods"] if item["id"] == MOD_ID)
        content = mod_report["content"]
        assert [item["id"] for item in content["items"]] == [f"{MOD_ID}:reg_item"], content
        assert [block["id"] for block in content["blocks"]] == [f"{MOD_ID}:reg_block"], content
        assert content.get("omittedItems") == [], content
        assert content.get("omittedBlocks") == [], content
        unsupported = content.get("unsupportedRegistries") or {}
        assert f"{MOD_ID}:reg_potion" in unsupported.get("minecraft:potion", []), unsupported
        assert f"{MOD_ID}:reg_menu" in unsupported.get("minecraft:menu", []), unsupported

        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            try:
                generate_content_mod(jar, tmp / "out")
            except RuntimeError as exc:
                message = str(exc)
            else:
                raise AssertionError("fixture with potion/menu unexpectedly generated content")
        assert "registers content Horizon cannot represent" in message, message
        assert f"minecraft:potion [{MOD_ID}:reg_potion]" in message, message
        assert f"minecraft:menu [{MOD_ID}:reg_menu]" in message, message
        assert not (tmp / "out" / f"{MOD_ID}.hmod").exists()

    print("Registry kind registration test passed.")


if __name__ == "__main__":
    main()
