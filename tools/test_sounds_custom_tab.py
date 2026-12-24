#!/usr/bin/env python3
"""Test newer vanilla block sound mapping and mod-registered creative tabs."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import zipfile
from pathlib import Path

from analyze_mod import analyze_jar
from build_bridge import build_bridge
from build_real_api_mod import fabric_api_modules, minecraft_classpath
from common import ROOT, classpath, run, tool
from generate_content_mod import generate_content_mod, prepare_generator

FIXTURE = ROOT / "tests" / "fixtures" / "sounds-custom-tab"
MOD_ID = "ferroloom_sounds"
EXPECTED_SOUNDS = {
    "cherry_block": "minecraft:cherry_planks",
    "bamboo_block": "minecraft:bamboo_planks",
    "nether_block": "minecraft:crimson_planks",
    "netherite_block": "minecraft:netherite_block",
    "resin_block": "minecraft:resin_block",
    "resin_bricks": "minecraft:resin_bricks",
}


def build_fixture(tmp: Path) -> Path:
    # CreativeModeTab.Output/DisplayItemsGenerator are widened by Fabric API's class
    # tweaker for mods; compile the fixture against a temporary public stub like mods do.
    stub_src = tmp / "stub-src" / "net" / "minecraft" / "world" / "item"
    stub_src.mkdir(parents=True)
    (stub_src / "CreativeModeTab.java").write_text(
        """\
package net.minecraft.world.item;

import java.util.function.Supplier;
import net.minecraft.network.chat.Component;
import net.minecraft.world.level.ItemLike;

public class CreativeModeTab {
    public interface Output {
        void accept(ItemLike item);
        void accept(ItemStack stack);
    }

    public interface DisplayItemsGenerator {
        void accept(ItemDisplayParameters parameters, Output output);
    }

    public static final class ItemDisplayParameters {
    }

    public static class Builder {
        public Builder title(Component component) { return this; }
        public Builder icon(Supplier<ItemStack> icon) { return this; }
        public Builder displayItems(DisplayItemsGenerator generator) { return this; }
        public CreativeModeTab build() { return new CreativeModeTab(); }
    }
}
""",
        encoding="utf-8",
    )
    game_cp = os.pathsep.join(
        str(p)
        for p in [
            *minecraft_classpath(),
            *fabric_api_modules(),
            *[Path(x) for x in classpath().split(os.pathsep) if x],
        ]
    )
    stub_classes = tmp / "stub-classes"
    stub_classes.mkdir()
    run(
        [
            tool("javac"),
            "-cp",
            game_cp,
            "-d",
            str(stub_classes),
            str(stub_src / "CreativeModeTab.java"),
        ]
    )
    classes = tmp / "classes"
    classes.mkdir()
    sources = sorted(str(p) for p in (FIXTURE / "src").rglob("*.java"))
    cp = os.pathsep.join([str(stub_classes), game_cp])
    run([tool("javac"), "-cp", cp, "-d", str(classes), *sources])
    shutil.copy2(FIXTURE / "fabric.mod.json", classes / "fabric.mod.json")
    shutil.copytree(FIXTURE / "assets", classes / "assets", dirs_exist_ok=True)
    jar_path = tmp / "sounds-custom-tab.jar"
    run([tool("jar"), "--create", "--file", str(jar_path), "-C", str(classes), "."])
    return jar_path


def main() -> None:
    build_bridge()
    game_classpath = prepare_generator()
    with tempfile.TemporaryDirectory(prefix="ferroloom-sounds-tab-") as tmp_name:
        tmp = Path(tmp_name)
        jar = build_fixture(tmp)
        hmod = generate_content_mod(jar, tmp / "out", game_classpath=game_classpath)
        assert hmod is not None and hmod.is_file(), hmod
        expected_items = [f"{MOD_ID}:{name}" for name in EXPECTED_SOUNDS]
        with zipfile.ZipFile(hmod) as archive:
            names = set(archive.namelist())
            for path, sound in EXPECTED_SOUNDS.items():
                block = json.loads(
                    archive.read(f"data/{MOD_ID}/horizon/block/{path}.json")
                )
                assert block["properties"]["sounds"] == sound, (path, block)
            tab_file = f"data/{MOD_ID}/horizon/creative_tab/custom_tab.json"
            assert tab_file in names, names
            assert f"data/{MOD_ID}/horizon/creative_tab/items.json" not in names, names
            tab = json.loads(archive.read(tab_file))
            assert tab == {
                "title": "Custom Sounds Tab",
                "icon": expected_items[0],
                "items": expected_items,
            }, tab

        analysis = analyze_jar(jar)
        assert analysis.verdict == "compatible", (
            analysis.blockers,
            analysis.partial,
            analysis.supported,
        )
        assert any("CREATIVE_MODE_TAB" in item for item in analysis.supported), analysis.supported

    print("Block sounds and custom creative tab test passed.")


if __name__ == "__main__":
    main()
