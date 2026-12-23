#!/usr/bin/env python3
"""Generate a Horizon content .hmod from a Fabric mod jar and its onInitialize registrations.

The Fabric mod runs in the bridge JVM against the local Minecraft/Fabric API jars. The
bridge writes what appeared in the registries; this script combines that with the jar's
assets/data and writes a content-only .hmod under build/ (never committed).
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path

from build_real_api_mod import GAME_CLASSPATH_FILE, build_real_api_mod
from common import BUILD, ROOT
from test_bridge import BridgeProcess

HORIZON_ID = re.compile(r"^[a-z0-9_]{1,64}$")
DEFAULT_OUT = BUILD / "generated-content"


def _copy_mod_files(jar: zipfile.ZipFile, namespaces: set[str], files: dict[str, bytes]) -> None:
    for name in sorted(jar.namelist()):
        if name.endswith("/"):
            continue
        if not (name.startswith("assets/") or name.startswith("data/")):
            continue
        parts = name.split("/", 2)
        if len(parts) < 3 or parts[1] not in namespaces:
            continue
        files[name] = jar.read(name)


def _item_declaration(item: dict) -> dict:
    declaration: dict = {"template": item["template"]}
    max_stack = item.get("maxStackSize")
    if max_stack is not None and max_stack != 64:
        declaration["max_stack_size"] = max_stack
    rarity = item.get("rarity")
    if rarity and rarity != "common":
        declaration["rarity"] = rarity
    return declaration


def _manifest_text(meta: dict, extra_namespaces: list[str]) -> str:
    lines = [
        f"id = {json.dumps(meta['id'])}",
        f"name = {json.dumps(meta.get('name', meta['id']))}",
        f"version = {json.dumps(str(meta.get('version', '0.1.0')))}",
        f"description = {json.dumps(meta.get('description', ''))}",
        'api = "0.2"',
        'side = "both"',
        'capabilities = ["registries"]',
    ]
    authors = meta.get("authors")
    if isinstance(authors, list) and authors:
        lines.append("authors = " + json.dumps([str(a) for a in authors]))
    if extra_namespaces:
        lines.append("namespaces = " + json.dumps(extra_namespaces))
    return "\n".join(lines) + "\n"


def prepare_generator() -> str:
    """Build the adapter/game classpath once and return it for mod inspections."""
    build_real_api_mod()
    game_classpath = GAME_CLASSPATH_FILE.read_text(encoding="utf-8").strip()
    if not game_classpath:
        raise RuntimeError(f"empty {GAME_CLASSPATH_FILE}")
    return game_classpath


def validate_hmod(hmod: Path) -> None:
    cargo = shutil.which("cargo")
    if not cargo:
        raise RuntimeError("cargo not found; cannot run cargo horizon-mod check")
    result = subprocess.run(
        [cargo, "horizon-mod", "check", str(hmod)],
        cwd=ROOT,
        text=True,
        capture_output=True,
    )
    if result.returncode != 0:
        raise RuntimeError(
            "generated package failed cargo horizon-mod check:\n"
            + result.stdout
            + result.stderr
        )


def generate_content_mod(
    mod_jar: Path,
    out_dir: Path = DEFAULT_OUT,
    *,
    game_classpath: str | None = None,
) -> Path | None:
    mod_jar = mod_jar.resolve()
    if not mod_jar.is_file():
        raise RuntimeError(f"mod jar not found: {mod_jar}")
    with zipfile.ZipFile(mod_jar) as jar:
        metadata = json.loads(jar.read("fabric.mod.json"))

    if game_classpath is None:
        game_classpath = prepare_generator()

    with tempfile.TemporaryDirectory(prefix="ferroloom-contentgen-") as tmp_name:
        tmp = Path(tmp_name)
        mods_dir = tmp / "mods"
        mods_dir.mkdir()
        shutil.copy2(mod_jar, mods_dir / mod_jar.name)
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
            process.send('{"type":"shutdown"}\n')
            code, stderr = process.finish(timeout=10.0)
        finally:
            process.abort()
        if event.get("type") == "error":
            raise RuntimeError(
                f"Fabric mod failed during initialization: {event.get('code')}: "
                f"{event.get('message')}\n{stderr}"
            )
        if code != 0:
            raise RuntimeError(f"bridge failed while inspecting {mod_jar}:\n{stderr}")
        if not report_path.is_file():
            raise RuntimeError(f"bridge did not write content report for {mod_jar}:\n{stderr}")
        report = json.loads(report_path.read_text(encoding="utf-8"))

    mod_report = next(
        (entry for entry in report.get("mods", []) if entry.get("id") == metadata["id"]),
        None,
    )
    if mod_report is None:
        raise RuntimeError(f"bridge report has no entry for {metadata['id']}")

    namespaces = set(mod_report.get("namespaces", [metadata["id"]]))
    namespaces.add(metadata["id"])
    extra_namespaces = sorted(ns for ns in namespaces if ns != metadata["id"])

    files: dict[str, bytes] = {}
    with zipfile.ZipFile(mod_jar) as jar:
        _copy_mod_files(jar, namespaces, files)

    items = mod_report.get("content", {}).get("items", [])
    for item in items:
        if item.get("kind") != "item":
            continue
        namespace, path = item["id"].split(":", 1)
        if namespace not in namespaces:
            continue
        declaration = _item_declaration(item)
        files[f"data/{namespace}/horizon/item/{path}.json"] = (
            json.dumps(declaration, ensure_ascii=False, indent=2) + "\n"
        ).encode("utf-8")

    if not items and not files:
        return None

    if not HORIZON_ID.match(metadata["id"]):
        raise RuntimeError(
            f"Fabric mod id {metadata['id']!r} is not a valid Horizon id ([a-z0-9_]); "
            "id/namespace mapping is not implemented yet"
        )

    if items:
        item_ids = [item["id"] for item in items]
        creative_tab = {
            "title": metadata.get("name", metadata["id"]),
            "icon": item_ids[0],
            "items": item_ids,
        }
        files[f"data/{metadata['id']}/horizon/creative_tab/items.json"] = (
            json.dumps(creative_tab, ensure_ascii=False, indent=2) + "\n"
        ).encode("utf-8")

    manifest = _manifest_text(metadata, extra_namespaces)
    out_dir = out_dir.resolve()
    tree_dir = out_dir / metadata["id"]
    shutil.rmtree(tree_dir, ignore_errors=True)
    (tree_dir / "horizon-mod.toml").parent.mkdir(parents=True, exist_ok=True)
    (tree_dir / "horizon-mod.toml").write_text(manifest, encoding="utf-8")
    for name, data in files.items():
        destination = tree_dir / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(data)

    hmod = out_dir / f"{metadata['id']}.hmod"
    hmod.parent.mkdir(parents=True, exist_ok=True)
    hmod.unlink(missing_ok=True)
    with zipfile.ZipFile(hmod, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("horizon-mod.toml", manifest)
        for name in sorted(files):
            archive.writestr(name, files[name])

    validate_hmod(hmod)
    print(f"generated {hmod} ({len(items)} item(s), {len(files)} content file(s))")
    print(f"tree -> {tree_dir}")
    return hmod


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("jar", type=Path, help="Fabric mod jar to inspect")
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    generate_content_mod(args.jar, args.out_dir)


if __name__ == "__main__":
    main()
