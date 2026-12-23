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


def _write_png(path: Path, size: int, pixels: list[tuple[int, int, int, int]]) -> None:
    rows = []
    for y in range(size):
        row = bytearray([0])  # PNG filter type: None
        for x in range(size):
            row.extend(pixels[y * size + x])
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


def make_texture(path: Path, size: int = 16) -> None:
    """Write a small deterministic own 16x16 RGBA item texture (no third-party art)."""
    pixels = []
    for y in range(size):
        for x in range(size):
            dx = x - (size - 1) / 2
            dy = y - (size - 1) / 2
            inside = dx * dx + dy * dy <= (size * 0.42) ** 2
            if inside:
                highlight = (x + y) < size - 4
                pixels.append((255, 70, 95, 255) if highlight else (170, 20, 55, 255))
            else:
                pixels.append((0, 0, 0, 0))
    _write_png(path, size, pixels)


def make_block_texture(path: Path, size: int = 16) -> None:
    """Write a deterministic own 16x16 stone-and-ruby ore texture."""
    pixels = []
    for y in range(size):
        for x in range(size):
            stone = (118, 118, 122, 255) if (x + y) % 3 else (108, 108, 114, 255)
            if (x + y * 3) % 5 == 0:
                stone = (128, 128, 132, 255)
            pixels.append(stone)
    for cx, cy in ((3, 4), (10, 3), (6, 10), (11, 11), (13, 6), (2, 12)):
        for dy in range(-1, 2):
            for dx in range(-1, 2):
                if abs(dx) + abs(dy) <= 1 and 0 <= cx + dx < size and 0 <= cy + dy < size:
                    pixels[(cy + dy) * size + cx + dx] = (
                        (255, 90, 110, 255) if dx + dy < 0 else (176, 24, 58, 255)
                    )
    _write_png(path, size, pixels)


def make_wand_texture(path: Path, size: int = 16) -> None:
    """Write a deterministic own 16x16 ruby wand texture (brown stick, ruby tip)."""
    pixels = [(0, 0, 0, 0)] * (size * size)
    for index in range(3, 13):
        for dx in (0, 1):
            if 0 <= index + dx < size and 0 <= index < size:
                pixels[index * size + index + dx] = (122, 74, 38, 255)
    for cy in range(1, 5):
        for cx in range(11, 15):
            if 0 <= cx < size and 0 <= cy < size and (abs(cx - 13) + abs(cy - 2)) <= 2:
                pixels[cy * size + cx] = (
                    (255, 100, 125, 255) if cx + cy < 15 else (176, 24, 58, 255)
                )
    _write_png(path, size, pixels)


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
    make_wand_texture(classes / "assets" / "ferroloom_content" / "textures" / "item" / "ruby_wand.png")
    make_block_texture(classes / "assets" / "ferroloom_content" / "textures" / "block" / "ruby_ore.png")
    CONTENT_JAR.parent.mkdir(parents=True, exist_ok=True)
    CONTENT_JAR.unlink(missing_ok=True)
    run([tool("jar"), "--create", "--file", str(CONTENT_JAR), "-C", str(classes), "."])
    print(f"built {CONTENT_JAR}")
    return CONTENT_JAR


if __name__ == "__main__":
    build_content_mod()
