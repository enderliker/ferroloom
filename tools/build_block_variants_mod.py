#!/usr/bin/env python3
"""Compile the vanilla block-variant fixture mod and generate its own resources."""

from __future__ import annotations

import json
import os
import shutil
import struct
import zipfile
import zlib
from pathlib import Path

from build_real_api_mod import fabric_api_modules, minecraft_classpath
from common import BUILD, ROOT, classpath, run, tool

FIXTURE = ROOT / "tests" / "fixtures" / "block-variants"
MOD_ID = "ferroloom_variants"
DEFAULT_JAR = BUILD / "block-variants" / "ferroloom-variants.jar"

BLOCKS = {
    "test_door": "Test Door",
    "test_fence": "Test Fence",
    "test_fence_gate": "Test Fence Gate",
    "test_stairs": "Test Stairs",
    "test_slab": "Test Slab",
    "test_wall": "Test Wall",
}


def _write_png(path: Path, size: int = 16) -> None:
    rows = []
    for y in range(size):
        row = bytearray([0])
        for x in range(size):
            shade = 112 + ((x // 4) * 9) + ((y // 4) * 5)
            row.extend((min(shade + 22, 255), shade, max(shade - 18, 0), 255))
        rows.append(bytes(row))
    raw = b"".join(rows)

    def chunk(kind: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + kind
            + data
            + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
        )

    png = b"\x89PNG\r\n\x1a\n"
    png += chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(raw, 9))
    png += chunk(b"IEND", b"")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(png)


def _loot_table(block_id: str) -> dict:
    entry: dict = {"type": "minecraft:item", "name": f"{MOD_ID}:{block_id}"}
    if block_id == "test_door":
        entry["condition"] = {
            "type": "minecraft:match_block",
            "blocks": f"{MOD_ID}:{block_id}",
            "state": {"half": "lower"},
        }
    return {
        "type": "minecraft:block",
        "pools": [
            {
                "condition": {"type": "minecraft:survives_explosion"},
                "entries": [entry],
                "rolls": 1,
            }
        ],
        "random_sequence": f"{MOD_ID}:blocks/{block_id}",
    }


def _write_resources(classes: Path) -> None:
    assets = classes / "assets" / MOD_ID
    data = classes / "data" / MOD_ID
    lang = {}
    for block_id, title in BLOCKS.items():
        files = {
            f"blockstates/{block_id}.json": {
                "variants": {"": {"model": f"{MOD_ID}:block/{block_id}"}}
            },
            f"models/block/{block_id}.json": {
                "parent": "minecraft:block/cube_all",
                "textures": {"all": f"{MOD_ID}:block/test_planks"},
            },
            f"items/{block_id}.json": {
                "model": {"type": "minecraft:model", "model": f"{MOD_ID}:block/{block_id}"}
            },
        }
        for relative, document in files.items():
            path = assets / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
        loot = data / "loot_table" / "blocks" / f"{block_id}.json"
        loot.parent.mkdir(parents=True, exist_ok=True)
        loot.write_text(json.dumps(_loot_table(block_id), indent=2) + "\n", encoding="utf-8")
        lang[f"block.{MOD_ID}.{block_id}"] = title

    lang_path = assets / "lang" / "en_us.json"
    lang_path.parent.mkdir(parents=True, exist_ok=True)
    lang_path.write_text(json.dumps(lang, indent=2) + "\n", encoding="utf-8")
    _write_png(assets / "textures" / "block" / "test_planks.png")

    tags = {
        "fences.json": ["test_fence"],
        "wooden_fences.json": ["test_fence"],
        "fence_gates.json": ["test_fence_gate"],
        "walls.json": ["test_wall"],
        "doors.json": ["test_door"],
        "wooden_doors.json": ["test_door"],
    }
    for relative, blocks in tags.items():
        path = classes / "data" / "minecraft" / "tags" / "block" / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(
                {"replace": False, "values": [f"{MOD_ID}:{name}" for name in blocks]},
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )


def build_block_variants_mod(output: Path | None = None) -> Path:
    destination = output or DEFAULT_JAR
    classes = BUILD / "block-variants" / "classes"
    shutil.rmtree(classes, ignore_errors=True)
    classes.mkdir(parents=True)
    cp = [
        *minecraft_classpath(),
        *fabric_api_modules(),
        *[Path(entry) for entry in classpath().split(os.pathsep) if entry],
    ]
    sources = sorted(str(path) for path in (FIXTURE / "src").rglob("*.java"))
    run(
        [
            tool("javac"),
            "-cp",
            __import__("os").pathsep.join(str(path) for path in cp),
            "-d",
            str(classes),
            *sources,
        ]
    )
    shutil.copy2(FIXTURE / "fabric.mod.json", classes / "fabric.mod.json")
    _write_resources(classes)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.unlink(missing_ok=True)
    with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(classes.rglob("*")):
            if path.is_file():
                archive.write(path, path.relative_to(classes).as_posix())
    print(f"built {destination}")
    return destination


if __name__ == "__main__":
    build_block_variants_mod()
