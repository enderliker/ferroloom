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
import sys
import tempfile
import zipfile
from pathlib import Path

from build_real_api_mod import GAME_CLASSPATH_FILE, build_real_api_mod
from common import BUILD, ROOT
from fabric_json import loads_fabric_json
from loot_tables import LootTableError, normalize_copied_loot_tables
from test_bridge import BridgeProcess

HORIZON_ID = re.compile(r"^[a-z0-9_]{1,64}$")
DEFAULT_OUT = BUILD / "generated-content"
BLOCK_PROPERTY_KEYS = {
    "hardness",
    "explosion_resistance",
    "requires_tool",
    "light",
    "friction",
    "map_color",
    "sounds",
    "push_reaction",
    "occludes",
    "replaceable",
    "ignited_by_lava",
    "random_ticks",
    "render_shape",
    "dynamic_light",
    "destroy_overlay",
    "instrument",
    "skip_same_block_faces",
    "redstone_conductor",
}


def _reference_kind(name: str) -> str | None:
    parts = name.split("/")
    if len(parts) < 4 or parts[0] != "data":
        return None
    kind = parts[2]
    if kind in ("recipe", "recipes"):
        return "recipe"
    if kind in ("loot_table", "loot_tables"):
        return "loot table"
    if kind == "tags":
        return "tag"
    if kind == "horizon" and len(parts) >= 5 and parts[3] == "creative_tab":
        return "creative tab"
    return None


def _json_strings(value: object) -> list[str]:
    strings: list[str] = []
    if isinstance(value, str):
        strings.append(value)
    elif isinstance(value, list):
        for item in value:
            strings.extend(_json_strings(item))
    elif isinstance(value, dict):
        for key, item in value.items():
            strings.extend(_json_strings(key))
            strings.extend(_json_strings(item))
    return strings


def _validate_omitted_references(
    metadata: dict,
    files: dict[str, bytes],
    content_report: dict,
    omitted_ids: set[str],
) -> None:
    if not omitted_ids:
        return
    problems: list[str] = []
    seen: set[str] = set()

    def add(problem: str) -> None:
        if problem not in seen:
            seen.add(problem)
            problems.append(problem)

    for name in sorted(files):
        kind = _reference_kind(name)
        if kind is None:
            continue
        try:
            parsed = json.loads(files[name].decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise RuntimeError(f"cannot validate {kind} {name}: invalid JSON: {exc}") from exc
        for value in _json_strings(parsed):
            if value in omitted_ids:
                add(f"{kind} {name} references omitted item/block {value}")

    creative_tabs = content_report.get("creativeTabItems") or {}
    if isinstance(creative_tabs, dict):
        for tab, ids in sorted(creative_tabs.items()):
            if not isinstance(ids, list):
                continue
            for item_id in ids:
                if isinstance(item_id, str) and item_id in omitted_ids:
                    add(f"creative tab {tab} references omitted item/block {item_id}")

    if problems:
        raise RuntimeError(
            f"mod {metadata['id']} depends on omitted content; refusing partial package: "
            + "; ".join(problems)
        )


def _copy_mod_files(jar: zipfile.ZipFile, namespaces: set[str], files: dict[str, bytes]) -> None:
    for name in sorted(jar.namelist()):
        if name.endswith("/"):
            continue
        if not (name.startswith("assets/") or name.startswith("data/")):
            continue
        parts = name.split("/", 2)
        if len(parts) < 3:
            continue
        namespace, rest = parts[1], parts[2]
        if namespace == "c":
            if name.startswith("data/") and rest.startswith("tags/"):
                files[name] = jar.read(name)
            else:
                raise RuntimeError(
                    f"resource {name} uses reserved namespace c; Horizon only allows "
                    "convention tags under data/c/tags/"
                )
        elif namespace in namespaces:
            files[name] = jar.read(name)
        elif (
            name.startswith("data/")
            and namespace == "minecraft"
            and rest.startswith("tags/")
        ):
            files[name] = jar.read(name)


def _item_declaration(item: dict) -> dict:
    declaration: dict = {"template": item["template"]}
    max_stack = item.get("maxStackSize")
    if max_stack is not None and max_stack != 64:
        declaration["max_stack_size"] = max_stack
    rarity = item.get("rarity")
    if rarity and rarity != "common":
        declaration["rarity"] = rarity
    block = item.get("block")
    if block:
        declaration["block"] = block
    return declaration


def _block_declaration(block: dict) -> dict:
    block_id = block.get("id", "?")
    declaration: dict = {"template": block["template"]}
    properties = block.get("properties") or {}
    if not isinstance(properties, dict):
        raise RuntimeError(f"block {block_id}: properties must be an object")
    unknown = sorted(set(properties) - BLOCK_PROPERTY_KEYS)
    if unknown:
        raise RuntimeError(
            f"block {block_id}: unrepresentable Horizon block propert"
            f"{'y' if len(unknown) == 1 else 'ies'} {unknown}; refusing to substitute"
        )
    if properties:
        declaration["properties"] = properties
    if block.get("hasBlockItem") is False:
        declaration["item"] = False
    else:
        if block.get("useBlockDescriptionPrefix") is False:
            declaration["use_block_description_prefix"] = False
        components: dict = {}
        max_stack = block.get("maxStackSize")
        if max_stack is not None and max_stack != 64:
            components["minecraft:max_stack_size"] = max_stack
        rarity = block.get("rarity")
        if rarity and rarity != "common":
            components["minecraft:rarity"] = rarity
        if components:
            declaration["components"] = components
    warnings = block.get("warnings") or []
    if warnings:
        raise RuntimeError(
            f"block {block_id}: bridge reported unrepresentable block: {'; '.join(warnings)}"
        )
    return declaration


def _collect_translations(files: dict[str, bytes]) -> dict[str, str]:
    translations: dict[str, str] = {}
    for name, data in sorted(files.items()):
        if not (name.startswith("assets/") and name.endswith("/lang/en_us.json")):
            continue
        try:
            parsed = json.loads(data.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            continue
        if isinstance(parsed, dict):
            for key, value in parsed.items():
                if isinstance(key, str) and isinstance(value, str):
                    translations.setdefault(key, value)
    return translations


def _horizon_version(value: object) -> str:
    """Map Fabric versions like 26.09.15-26.3-fabric to a valid Horizon semver."""
    text = str(value).strip()
    match = re.match(r"^(\d+(?:\.\d+)*)(.*)$", text)
    if not match:
        return text
    core = [str(int(part)) for part in match.group(1).split(".")]
    while len(core) < 3:
        core.append("0")
    return ".".join(core) + match.group(2)


def _manifest_text(meta: dict, extra_namespaces: list[str]) -> str:
    lines = [
        f"id = {json.dumps(meta['id'])}",
        f"name = {json.dumps(meta.get('name', meta['id']))}",
        f"version = {json.dumps(_horizon_version(meta.get('version', '0.1.0')))}",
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
    try:
        build_real_api_mod()
    except SystemExit as exc:
        detail = str(exc).strip() or "generator setup failed"
        raise RuntimeError(detail) from exc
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
        metadata = loads_fabric_json(jar.read("fabric.mod.json"))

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
    # "c" is used for content collection/validation (including unsupported
    # registrations) but must never be claimed as an owned manifest namespace.
    extra_namespaces = sorted(
        ns for ns in namespaces if ns not in (metadata["id"], "c")
    )

    content_report = mod_report.get("content", {})
    reserved_content: list[str] = []
    for kind in ("items", "blocks"):
        for entry in content_report.get(kind) or []:
            entry_id = entry.get("id") if isinstance(entry, dict) else None
            if isinstance(entry_id, str) and entry_id.startswith("c:"):
                reserved_content.append(entry_id)
    for tab in content_report.get("creativeTabs") or []:
        tab_id = tab.get("id") if isinstance(tab, dict) else None
        if isinstance(tab_id, str) and tab_id.startswith("c:"):
            reserved_content.append(tab_id)
    if reserved_content:
        raise RuntimeError(
            f"mod {metadata['id']} registers content in reserved namespace c "
            f"({', '.join(sorted(reserved_content))}); Horizon only allows c tags"
        )
    content_warnings = list(content_report.get("warnings") or [])
    for block in content_report.get("blocks", []):
        for warning in block.get("warnings") or []:
            content_warnings.append(str(warning))
    for warning in content_warnings:
        print(f"[ferroloom] WARNING: {metadata['id']}: {warning}", file=sys.stderr)

    files: dict[str, bytes] = {}
    with zipfile.ZipFile(mod_jar) as jar:
        _copy_mod_files(jar, namespaces, files)
    try:
        loot_changes = normalize_copied_loot_tables(files, mod_id=metadata["id"])
    except LootTableError as exc:
        raise RuntimeError(
            f"mod {metadata['id']} has a loot table Horizon cannot evaluate correctly: "
            f"{exc}; refusing to install content whose drops would be lost or changed"
        ) from exc
    if loot_changes:
        print(
            f"[ferroloom] normalized {len(loot_changes)} legacy loot-table construct(s) "
            f"in {metadata['id']}",
            file=sys.stderr,
        )

    blocks = content_report.get("blocks", [])
    declared_blocks: list[dict] = []
    for block in blocks:
        if block.get("kind") != "block":
            continue
        namespace, path = block["id"].split(":", 1)
        if namespace not in namespaces:
            continue
        declaration = _block_declaration(block)
        declared_blocks.append({**block, "declaration": declaration})
        files[f"data/{namespace}/horizon/block/{path}.json"] = (
            json.dumps(declaration, ensure_ascii=False, indent=2) + "\n"
        ).encode("utf-8")

    block_ids = {block["id"] for block in declared_blocks}
    items = []
    for item in content_report.get("items", []):
        if item.get("kind") != "item":
            continue
        namespace, path = item["id"].split(":", 1)
        if namespace not in namespaces:
            continue
        if item["id"] in block_ids:
            raise RuntimeError(
                f"item {item['id']}: also declared as a block's item; refusing duplicate"
            )
        items.append(item)
        declaration = _item_declaration(item)
        files[f"data/{namespace}/horizon/item/{path}.json"] = (
            json.dumps(declaration, ensure_ascii=False, indent=2) + "\n"
        ).encode("utf-8")

    created_ids = [item["id"] for item in items]
    created_ids.extend(
        block["id"] for block in declared_blocks if block.get("hasBlockItem") is not False
    )
    translations = _collect_translations(files)
    covered_ids: set[str] = set()
    custom_tab_count = 0
    custom_tabs = content_report.get("creativeTabs") or []
    if isinstance(custom_tabs, list):
        for tab in custom_tabs:
            if not isinstance(tab, dict):
                continue
            tab_id = tab.get("id")
            if not isinstance(tab_id, str) or ":" not in tab_id:
                continue
            tab_namespace, tab_path = tab_id.split(":", 1)
            if tab_namespace not in namespaces:
                continue
            if not HORIZON_ID.match(tab_namespace) or not re.fullmatch(
                r"[a-z0-9_./-]+", tab_path
            ):
                continue
            if any(part in ("", ".", "..") for part in tab_path.split("/")):
                continue
            tab_items = [
                item_id
                for item_id in (tab.get("items") or [])
                if isinstance(item_id, str) and item_id
            ]
            title = tab.get("title")
            if not isinstance(title, str) or not title:
                title = metadata.get("name", metadata["id"])
            title = translations.get(title, title)
            icon = tab.get("icon")
            if not isinstance(icon, str) or not icon:
                icon = tab_items[0] if tab_items else (created_ids[0] if created_ids else None)
            if not icon:
                continue
            declaration = {"title": title, "icon": icon, "items": tab_items}
            files[f"data/{tab_namespace}/horizon/creative_tab/{tab_path}.json"] = (
                json.dumps(declaration, ensure_ascii=False, indent=2) + "\n"
            ).encode("utf-8")
            covered_ids.update(tab_items)
            custom_tab_count += 1

    leftover_ids = [item_id for item_id in created_ids if item_id not in covered_ids]
    if created_ids and (custom_tab_count == 0 or leftover_ids):
        tab_items = created_ids if custom_tab_count == 0 else leftover_ids
        tab_path = "items"
        if f"data/{metadata['id']}/horizon/creative_tab/{tab_path}.json" in files:
            tab_path = "_items"
        creative_tab = {
            "title": metadata.get("name", metadata["id"]),
            "icon": tab_items[0],
            "items": tab_items,
        }
        files[f"data/{metadata['id']}/horizon/creative_tab/{tab_path}.json"] = (
            json.dumps(creative_tab, ensure_ascii=False, indent=2) + "\n"
        ).encode("utf-8")

    omitted_blocks = sorted(set(content_report.get("omittedBlocks") or []))
    omitted_items = sorted(set(content_report.get("omittedItems") or []))
    omitted_ids = set(omitted_blocks) | set(omitted_items)
    _validate_omitted_references(metadata, files, content_report, omitted_ids)
    if omitted_ids:
        details = [f"block {block_id}" for block_id in omitted_blocks]
        details.extend(f"item {item_id}" for item_id in omitted_items)
        raise RuntimeError(
            f"mod {metadata['id']} registers content Horizon cannot represent; "
            "refusing partial package: " + "; ".join(details)
        )

    unsupported = content_report.get("unsupportedRegistries") or {}
    if isinstance(unsupported, dict):
        unsupported_details = []
        for registry_id, ids in sorted(unsupported.items()):
            if not isinstance(ids, list):
                continue
            clean_ids = sorted(str(item_id) for item_id in ids)
            if clean_ids:
                unsupported_details.append(
                    f"{registry_id} [{', '.join(clean_ids)}]"
                )
        if unsupported_details:
            raise RuntimeError(
                f"mod {metadata['id']} registers content Horizon cannot represent; "
                "refusing partial package: " + "; ".join(unsupported_details)
            )

    if not items and not declared_blocks and not files:
        return None

    if not HORIZON_ID.match(metadata["id"]):
        raise RuntimeError(
            f"Fabric mod id {metadata['id']!r} is not a valid Horizon id ([a-z0-9_]); "
            "id/namespace mapping is not implemented yet"
        )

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
    print(
        f"generated {hmod} ({len(items)} item(s), {len(declared_blocks)} block(s), "
        f"{len(files)} content file(s))"
    )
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
