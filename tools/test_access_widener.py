#!/usr/bin/env python3
"""Bridge-level test: Fabric Loader access wideners/class tweakers reach Minecraft classes."""

from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

from build_bridge import build_bridge
from build_real_api_mod import build_real_api_mod
from common import ROOT, classpath, run, tool
from test_bridge import BridgeProcess

MOD_ID = "ferroloom-awtest"
MARKER = "FERROLOOM_ACCESS_WIDENER_OK minecraft:food_and_drinks"

CREATIVE_MODE_TABS_STUB = """\
package net.minecraft.world.item;

import net.minecraft.resources.ResourceKey;

public class CreativeModeTabs {
    public static final ResourceKey<CreativeModeTab> FOOD_AND_DRINKS = null;
    public static final java.util.Comparator<Object> PAINTING_COMPARATOR = null;
}
"""

MENU_TYPE_STUB = """\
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
"""


def build_fixture(tmp: Path, game_classpath: str) -> Path:
    fixture = ROOT / "tests" / "fixtures" / "access-widener"
    stub_src = tmp / "stub-src"
    (stub_src / "net" / "minecraft" / "world" / "item").mkdir(parents=True)
    (stub_src / "net" / "minecraft" / "world" / "inventory").mkdir(parents=True)
    (stub_src / "net" / "minecraft" / "world" / "item" / "CreativeModeTabs.java").write_text(
        CREATIVE_MODE_TABS_STUB, encoding="utf-8"
    )
    (stub_src / "net" / "minecraft" / "world" / "inventory" / "MenuType.java").write_text(
        MENU_TYPE_STUB, encoding="utf-8"
    )
    compile_cp = game_classpath + os.pathsep + classpath()
    stub_classes = tmp / "stub-classes"
    stub_classes.mkdir()
    stub_sources = sorted(str(p) for p in stub_src.rglob("*.java"))
    # javac needs the real Minecraft types referenced by the stubs; the stubs override
    # only the two classes whose members we widen, without touching the Minecraft jar.
    run([tool("javac"), "-cp", compile_cp, "-d", str(stub_classes), *stub_sources])

    classes = tmp / "classes"
    classes.mkdir()
    sources = sorted(str(p) for p in (fixture / "src").rglob("*.java"))
    cp = os.pathsep.join([str(stub_classes), compile_cp])
    run([tool("javac"), "-cp", cp, "-d", str(classes), *sources])
    shutil.copy2(fixture / "fabric.mod.json", classes / "fabric.mod.json")
    shutil.copy2(fixture / "ferroloom.accesswidener", classes / "ferroloom.accesswidener")
    jar_path = tmp / "access-widener.jar"
    run([tool("jar"), "--create", "--file", str(jar_path), "-C", str(classes), "."])
    return jar_path


def main() -> None:
    build_bridge()
    _, _, classpath_file = build_real_api_mod()
    game_classpath = classpath_file.read_text(encoding="utf-8").strip()
    assert game_classpath, game_classpath

    with tempfile.TemporaryDirectory(prefix="ferroloom-aw-") as tmp_name:
        tmp = Path(tmp_name)
        jar = build_fixture(tmp, game_classpath)
        mods_dir = tmp / "mods"
        mods_dir.mkdir()
        shutil.copy2(jar, mods_dir / jar.name)
        process = BridgeProcess(
            mods_dir,
            tmp / "game",
            env={"FERROLOOM_GAME_CLASSPATH": game_classpath},
        )
        try:
            error = None
            process.wait_for(lambda event: event.get("type") in ("ready", "error"), timeout=30.0)
            for event in process.events:
                if event.get("type") == "error":
                    error = event
                    break
            if error is not None:
                raise AssertionError(f"access-widener fixture failed: {error}\n{process.stderr_text()}")
            assert any(
                event.get("type") == "entrypoint_ok" and event.get("mod") == MOD_ID
                for event in process.events
            ), process.events
            stderr = process.stderr_text()
            assert "Access class tweakers loaded:" in stderr, stderr
            assert MARKER in stderr, stderr
            process.send('{"type":"shutdown"}\n')
            code, stderr = process.finish(timeout=10.0)
        finally:
            process.abort()

        assert code == 0, f"expected exit 0, got {code}; stderr:\n{stderr}"
        assert MARKER in stderr, stderr

    print("Access widener/class tweaker bridge test passed.")


if __name__ == "__main__":
    main()
