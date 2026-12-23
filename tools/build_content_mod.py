#!/usr/bin/env python3
"""Compile the content experiment Fabric mod into examples/content-mod/build/."""

from __future__ import annotations

import shutil
import struct
import zlib
from pathlib import Path

from build_real_api_mod import minecraft_classpath, fabric_api_modules
from common import BUILD, classpath, run, tool

ROOT = Path(__file__).resolve().parent.parent
CONTENT_DIR = ROOT / "examples" / "content-mod"
CONTENT_JAR = CONTENT_DIR / "build" / "ferroloom-content.jar"


def make_texture(path: Path, size: int = 16) -> None:
    """Write a small deterministic own 16x16 RGBA item texture (no third-party art)."""
    rows = []
    for y in range(size):
        row = bytearray([0])  # PNG filter type: None
        for x in range(size):
            dx = x - (size - 1) / 2
            dy = y - (size - 1) / 2
            inside = dx * dx + dy * dy <= (size * 0.42) ** 2
            if inside:
                highlight = (x + y) < size - 4
                row.extend((255, 70, 95, 255) if highlight else (170, 20, 55, 255))
            else:
                row.extend((0, 0, 0, 0))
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


def build_content_mod() -> Path:
    mc_cp = minecraft_classpath()
    modules = fabric_api_modules()
    cp = [*mc_cp, *modules]

    classes = BUILD / "content-mod" / "classes"
    shutil.rmtree(classes, ignore_errors=True)
    classes.mkdir(parents=True)
    sources = sorted(
        str(path) for path in (CONTENT_DIR / "src" / "main" / "java").rglob("*.java")
    )
    if not sources:
        raise SystemExit("no content mod Java sources found")
    # No bridge jar here: the mod only uses Minecraft and real Fabric API classes.
    run(
        [
            tool("javac"),
            "-cp",
            __import__("os").pathsep.join([*(str(p) for p in cp), classpath()]),
            "-d",
            str(classes),
            *sources,
        ]
    )
    resources = CONTENT_DIR / "src" / "main" / "resources"
    shutil.copytree(resources, classes, dirs_exist_ok=True)
    make_texture(classes / "assets" / "ferroloom_content" / "textures" / "item" / "ruby.png")
    CONTENT_JAR.parent.mkdir(parents=True, exist_ok=True)
    CONTENT_JAR.unlink(missing_ok=True)
    run([tool("jar"), "--create", "--file", str(CONTENT_JAR), "-C", str(classes), "."])
    print(f"built {CONTENT_JAR}")
    return CONTENT_JAR


if __name__ == "__main__":
    build_content_mod()
