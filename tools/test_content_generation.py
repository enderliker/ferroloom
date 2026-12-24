#!/usr/bin/env python3
"""End-to-end check: Fabric mod onInitialize -> generated Horizon content .hmod."""

from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import tempfile
import zipfile
from pathlib import Path

from build_content_mod import build_content_mod
from build_real_api_mod import fabric_api_modules, minecraft_classpath
from common import ROOT, classpath, run, tool
from generate_content_mod import generate_content_mod

EXPECTED_ENTRIES = {
    "horizon-mod.toml",
    "assets/ferroloom_content/blockstates/ruby_ore.json",
    "assets/ferroloom_content/items/ruby.json",
    "assets/ferroloom_content/items/ruby_wand.json",
    "assets/ferroloom_content/items/ruby_ore.json",
    "assets/ferroloom_content/models/block/ruby_ore.json",
    "assets/ferroloom_content/models/item/ruby.json",
    "assets/ferroloom_content/models/item/ruby_wand.json",
    "assets/ferroloom_content/textures/block/ruby_ore.png",
    "assets/ferroloom_content/textures/item/ruby.png",
    "assets/ferroloom_content/textures/item/ruby_wand.png",
    "assets/ferroloom_content/lang/en_us.json",
    "data/ferroloom_content/horizon/block/ruby_ore.json",
    "data/ferroloom_content/horizon/item/ruby.json",
    "data/ferroloom_content/horizon/item/ruby_wand.json",
    "data/ferroloom_content/horizon/creative_tab/items.json",
    "data/ferroloom_content/loot_table/blocks/ruby_ore.json",
    "data/ferroloom_content/recipe/ruby.json",
    "data/minecraft/tags/block/mineable/pickaxe.json",
    "data/minecraft/tags/block/needs_stone_tool.json",
}


def main() -> None:
    mod_jar = build_content_mod()
    with tempfile.TemporaryDirectory(prefix="ferroloom-content-test-") as tmp_name:
        out_dir = Path(tmp_name)
        hmod = generate_content_mod(mod_jar, out_dir)
        assert hmod.is_file(), hmod
        with zipfile.ZipFile(hmod) as archive:
            names = set(archive.namelist())
            assert names == EXPECTED_ENTRIES, (names, EXPECTED_ENTRIES)
            assert all(".class" not in name and not name.endswith(".jar") for name in names)
            assert "id = \"ferroloom_content\"" in archive.read("horizon-mod.toml").decode()
            item = json.loads(
                archive.read("data/ferroloom_content/horizon/item/ruby.json")
            )
            assert item == {"template": "minecraft:stick"}, item
            wand = json.loads(
                archive.read("data/ferroloom_content/horizon/item/ruby_wand.json")
            )
            assert wand == {"template": "minecraft:stick"}, wand
            block = json.loads(
                archive.read("data/ferroloom_content/horizon/block/ruby_ore.json")
            )
            assert block["template"] == "minecraft:stone", block
            props = block["properties"]
            assert props["hardness"] == 3.0, block
            assert props["explosion_resistance"] == 3.0, block
            assert props["requires_tool"] is True, block
            assert props["sounds"] == "minecraft:stone", block
            assert block.get("item", True) is True, block
            assert "data/ferroloom_content/horizon/item/ruby_ore.json" not in names
            tab = json.loads(
                archive.read("data/ferroloom_content/horizon/creative_tab/items.json")
            )
            assert sorted(tab["items"]) == sorted([
                "ferroloom_content:ruby",
                "ferroloom_content:ruby_wand",
                "ferroloom_content:ruby_ore",
            ]), tab
            assert tab["icon"] in tab["items"], tab
            recipe = json.loads(archive.read("data/ferroloom_content/recipe/ruby.json"))
            assert recipe["result"]["id"] == "ferroloom_content:ruby", recipe
            loot = json.loads(
                archive.read("data/ferroloom_content/loot_table/blocks/ruby_ore.json")
            )
            assert loot["pools"][0]["entries"][0]["name"] == "ferroloom_content:ruby", loot
            lang = json.loads(
                archive.read("assets/ferroloom_content/lang/en_us.json")
            )
            assert lang["item.ferroloom_content.ruby"] == "Ruby", lang
            assert lang["item.ferroloom_content.ruby_wand"] == "Ruby Wand", lang
            assert lang["block.ferroloom_content.ruby_ore"] == "Ruby Ore", lang
            for texture in (
                "assets/ferroloom_content/textures/item/ruby.png",
                "assets/ferroloom_content/textures/item/ruby_wand.png",
                "assets/ferroloom_content/textures/block/ruby_ore.png",
            ):
                png = archive.read(texture)
                assert png.startswith(b"\x89PNG\r\n\x1a\n"), f"{texture} is not a PNG"
            pickaxe_tag = json.loads(
                archive.read("data/minecraft/tags/block/mineable/pickaxe.json")
            )
            assert pickaxe_tag["values"] == ["ferroloom_content:ruby_ore"], pickaxe_tag
            stone_tag = json.loads(
                archive.read("data/minecraft/tags/block/needs_stone_tool.json")
            )
            assert stone_tag["values"] == ["ferroloom_content:ruby_ore"], stone_tag

    with tempfile.TemporaryDirectory(prefix="ferroloom-unsupported-test-") as tmp_name:
        tmp = Path(tmp_name)
        fixture = ROOT / "tests" / "fixtures" / "unsupported-block"
        classes = tmp / "classes"
        classes.mkdir()
        cp = [*minecraft_classpath(), *fabric_api_modules(), classpath()]
        sources = sorted(str(p) for p in (fixture / "src").rglob("*.java"))
        run(
            [
                tool("javac"),
                "-cp",
                os.pathsep.join(str(p) for p in cp),
                "-d",
                str(classes),
                *sources,
            ]
        )
        shutil.copy2(fixture / "fabric.mod.json", classes / "fabric.mod.json")
        bad_jar = tmp / "unsupported.jar"
        run([tool("jar"), "--create", "--file", str(bad_jar), "-C", str(classes), "."])
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                generate_content_mod(bad_jar, tmp / "out")
            except RuntimeError as exc:
                message = str(exc)
            else:
                raise AssertionError("unrepresentable block fixture unexpectedly generated content")
        assert "registers content Horizon cannot represent" in message, message
        assert "ferroloom_unsupported:custom_block" in message, message
        assert "WARNING" in err.getvalue(), err.getvalue()
        assert "CustomBlock" in err.getvalue(), err.getvalue()
        assert "not representable" in err.getvalue(), err.getvalue()
        assert "block skipped" in err.getvalue(), err.getvalue()
        assert not (tmp / "out" / "ferroloom_unsupported.hmod").exists()
    print("Content generation test passed.")


if __name__ == "__main__":
    main()
