#!/usr/bin/env python3
"""Test that BlockItems of vanilla blocks keep their placed block in generated content."""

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

FIXTURE = ROOT / "tests" / "fixtures" / "vanilla-blockitem"
MOD_ID = "ferroloom_vanilla_item"


def build_fixture(tmp: Path, game_classpath: str) -> Path:
    classes = tmp / "classes"
    classes.mkdir()
    sources = sorted(str(p) for p in (FIXTURE / "src").rglob("*.java"))
    cp = os.pathsep.join(
        str(p)
        for p in [
            *minecraft_classpath(),
            *fabric_api_modules(),
            *[Path(x) for x in classpath().split(os.pathsep) if x],
        ]
    )
    run([tool("javac"), "-cp", cp, "-d", str(classes), *sources])
    shutil.copy2(FIXTURE / "fabric.mod.json", classes / "fabric.mod.json")
    jar_path = tmp / "vanilla-blockitem.jar"
    run([tool("jar"), "--create", "--file", str(jar_path), "-C", str(classes), "."])
    return jar_path


def main() -> None:
    build_bridge()
    game_classpath = prepare_generator()
    with tempfile.TemporaryDirectory(prefix="ferroloom-vanilla-bi-") as tmp_name:
        tmp = Path(tmp_name)
        jar = build_fixture(tmp, game_classpath)
        hmod = generate_content_mod(jar, tmp / "out", game_classpath=game_classpath)
        assert hmod is not None and hmod.is_file(), hmod
        with zipfile.ZipFile(hmod) as archive:
            names = set(archive.namelist())
            declaration_name = f"data/{MOD_ID}/horizon/item/nether_portal.json"
            assert declaration_name in names, names
            declaration = json.loads(archive.read(declaration_name))
            assert declaration == {
                "template": "minecraft:stick",
                "rarity": "epic",
                "block": "minecraft:nether_portal",
            }, declaration
            tab = json.loads(
                archive.read(f"data/{MOD_ID}/horizon/creative_tab/items.json")
            )
            assert tab["items"] == [f"{MOD_ID}:nether_portal"], tab
            assert tab["icon"] == f"{MOD_ID}:nether_portal", tab

        analysis = analyze_jar(jar)
        assert analysis.verdict == "compatible", (
            analysis.blockers,
            analysis.partial,
            analysis.supported,
        )

    print("Vanilla BlockItem generation test passed.")


if __name__ == "__main__":
    main()
