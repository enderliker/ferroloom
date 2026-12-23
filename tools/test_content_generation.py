#!/usr/bin/env python3
"""End-to-end check: Fabric mod onInitialize -> generated Horizon content .hmod."""

from __future__ import annotations

import json
import tempfile
import zipfile
from pathlib import Path

from build_content_mod import build_content_mod
from generate_content_mod import generate_content_mod

EXPECTED_ENTRIES = {
    "horizon-mod.toml",
    "assets/ferroloom_content/items/ruby.json",
    "assets/ferroloom_content/models/item/ruby.json",
    "assets/ferroloom_content/textures/item/ruby.png",
    "assets/ferroloom_content/lang/en_us.json",
    "data/ferroloom_content/horizon/item/ruby.json",
    "data/ferroloom_content/horizon/creative_tab/items.json",
    "data/ferroloom_content/recipe/ruby.json",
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
            tab = json.loads(
                archive.read("data/ferroloom_content/horizon/creative_tab/items.json")
            )
            assert tab["items"] == ["ferroloom_content:ruby"], tab
            recipe = json.loads(archive.read("data/ferroloom_content/recipe/ruby.json"))
            assert recipe["result"]["id"] == "ferroloom_content:ruby", recipe
            lang = json.loads(
                archive.read("assets/ferroloom_content/lang/en_us.json")
            )
            assert lang["item.ferroloom_content.ruby"] == "Ruby", lang
            png = archive.read("assets/ferroloom_content/textures/item/ruby.png")
            assert png.startswith(b"\x89PNG\r\n\x1a\n"), "texture is not a PNG"
    print("Content generation test passed.")


if __name__ == "__main__":
    main()
