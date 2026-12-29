#!/usr/bin/env python3
"""Generate, validate, install and enable Horizon content from fabric-mods/ jars.

Run this before opening the game:

    python3 tools/sync_content_mods.py --instance-dir <game-dir>

For each Fabric jar in <instance-dir>/fabric-mods/ it runs the mod's onInitialize in
the bridge, generates a content .hmod from the jar + registered content, validates it
with `cargo horizon-mod check`, installs it into <instance-dir>/horizon-mods/ and sets
`mod.<id>:true` in <instance-dir>/horizon-mods.txt.

State lives in <instance-dir>/ferroloom/content-state.json. A jar is regenerated only
when its bytes or version change. Removing a jar removes only its generated .hmod and
enable line; other mods' files/lines are preserved. A failed mod prints a clear warning
and is skipped while the remaining mods continue.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from build_real_api_mod import GAME_CLASSPATH_FILE
from fabric_json import loads_fabric_json
from generate_content_mod import generate_content_mod, prepare_generator

STATE_SCHEMA = 1
# Bump whenever generation compatibility/normalization rules change: intact
# .hmod files from older rules must be regenerated before they are trusted.
# v2: legacy block_state_property conditions are emitted as 26.3 match_block.
# v3: forceSolidOn accepted when the chosen vanilla template already enables it.
# v4: Minecraft 26.4.1 block sound-set mapping and content target.
GENERATION_VERSION = 4
DEFAULT_OUT = sys.stdout


@dataclass
class SyncReport:
    generated: list[str] = field(default_factory=list)
    unchanged: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    failed: list[tuple[str, str]] = field(default_factory=list)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_mod_metadata(jar_path: Path) -> dict:
    try:
        with zipfile.ZipFile(jar_path) as archive:
            raw = archive.read("fabric.mod.json")
        metadata = loads_fabric_json(raw)
    except (OSError, KeyError, zipfile.BadZipFile, UnicodeDecodeError, ValueError) as exc:
        raise RuntimeError(f"cannot read fabric.mod.json: {exc}") from exc
    if not isinstance(metadata, dict):
        raise RuntimeError("fabric.mod.json is not a JSON object")
    mod_id = metadata.get("id")
    version = metadata.get("version")
    if not isinstance(mod_id, str) or not mod_id:
        raise RuntimeError("fabric.mod.json has no valid id")
    if version is None:
        raise RuntimeError("fabric.mod.json has no version")
    metadata["version"] = str(version)
    return metadata


def read_state(path: Path) -> dict:
    if not path.is_file():
        return {"schema": STATE_SCHEMA, "mods": {}}
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"cannot read state file {path}: {exc}") from exc
    if (
        not isinstance(state, dict)
        or state.get("schema") != STATE_SCHEMA
        or not isinstance(state.get("mods"), dict)
    ):
        raise RuntimeError(f"unsupported or corrupt state file: {path}")
    return state


def write_text_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp-{os.getpid()}")
    try:
        temporary.write_text(text, encoding="utf-8")
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def write_hmod_atomic(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f".{target.name}.tmp-{os.getpid()}")
    try:
        shutil.copy2(source, temporary)
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)


def update_enabled_text(text: str, mod_id: str, enabled: bool | None) -> tuple[str, bool]:
    """Set/clear mod.<id>:true without changing any other line."""
    lines = text.splitlines()
    pattern = re.compile(r"^\s*mod\." + re.escape(mod_id) + r"\s*:")
    full = re.compile(
        r"^(\s*)mod\."
        + re.escape(mod_id)
        + r"\s*:\s*(?:true|false)(\s*(?:#.*)?)$"
    )
    kept: list[str] = []
    found = False
    changed = False
    for line in lines:
        if pattern.match(line):
            if enabled is None:
                changed = True
                continue
            if found:
                changed = True
                continue
            found = True
            match = full.match(line)
            if match:
                new_line = (
                    f"{match.group(1)}mod.{mod_id}:"
                    f"{'true' if enabled else 'false'}{match.group(2)}"
                )
            else:
                new_line = f"mod.{mod_id}:{'true' if enabled else 'false'}"
            if new_line != line:
                changed = True
            kept.append(new_line)
        else:
            kept.append(line)
    if enabled is not None and not found:
        kept.append(f"mod.{mod_id}:{'true' if enabled else 'false'}")
        changed = True
    if not changed:
        return text, False
    new_text = "\n".join(kept)
    if kept:
        new_text += "\n"
    return new_text, True


def sync_content_mods(
    instance_dir: Path,
    *,
    mods_dir: Path | None = None,
    horizon_mods_dir: Path | None = None,
    enabled_file: Path | None = None,
    state_file: Path | None = None,
) -> SyncReport:
    instance_dir = instance_dir.resolve()
    if not instance_dir.is_dir():
        raise RuntimeError(f"instance directory not found: {instance_dir}")
    mods_dir = (mods_dir or instance_dir / "fabric-mods").resolve()
    horizon_mods_dir = (horizon_mods_dir or instance_dir / "horizon-mods").resolve()
    enabled_file = (enabled_file or instance_dir / "horizon-mods.txt").resolve()
    state_file = (state_file or instance_dir / "ferroloom" / "content-state.json").resolve()

    state = read_state(state_file)
    mods_state: dict[str, dict] = state["mods"]
    state_changed = False
    enabled_text = enabled_file.read_text(encoding="utf-8") if enabled_file.is_file() else ""
    enabled_changed = False
    game_classpath: str | None = None

    def prepared_classpath() -> str:
        nonlocal game_classpath
        if game_classpath is None:
            game_classpath = prepare_generator()
        return game_classpath

    report = SyncReport()
    jars = sorted(path for path in mods_dir.glob("*.jar") if path.is_file()) if mods_dir.is_dir() else []
    present_files = {path.name for path in jars}
    parsed_by_file: dict[str, str | None] = {}
    seen_ids: set[str] = set()

    for jar_path in jars:
        jar_name = jar_path.name
        try:
            metadata = read_mod_metadata(jar_path)
        except Exception as exc:
            parsed_by_file[jar_name] = None
            message = f"{jar_name}: {exc}; skipped"
            print(f"[ferroloom] WARNING: {message}", file=sys.stderr)
            report.failed.append((jar_name, message))
            continue

        mod_id = metadata["id"]
        version = metadata["version"]
        parsed_by_file[jar_name] = mod_id
        if mod_id in seen_ids:
            message = f"{jar_name}: duplicate mod id {mod_id!r}; skipped"
            print(f"[ferroloom] WARNING: {message}", file=sys.stderr)
            report.failed.append((jar_name, message))
            continue
        seen_ids.add(mod_id)

        jar_sha = sha256_file(jar_path)
        existing = mods_state.get(mod_id)
        target = horizon_mods_dir / f"{mod_id}.hmod"
        stale_generation = bool(
            existing
            and existing.get("kind") == "generated"
            and existing.get("generator_version") != GENERATION_VERSION
        )

        if (
            existing
            and existing.get("jar_sha256") == jar_sha
            and existing.get("version") == version
            and not stale_generation
        ):
            if existing.get("kind") == "skipped":
                if existing.get("jar") != jar_name:
                    existing["jar"] = jar_name
                    state_changed = True
                report.skipped.append(mod_id)
                continue
            if existing.get("kind") == "generated":
                hmod_name = existing.get("hmod")
                current = horizon_mods_dir / hmod_name if isinstance(hmod_name, str) else target
                if (
                    current.is_file()
                    and existing.get("hmod_sha256") == sha256_file(current)
                ):
                    if existing.get("jar") != jar_name or current.name != existing.get("hmod"):
                        existing["jar"] = jar_name
                        state_changed = True
                    enabled_text, changed = update_enabled_text(enabled_text, mod_id, True)
                    enabled_changed |= changed
                    report.unchanged.append(mod_id)
                    continue

        # A file with this id exists but was not installed by this tool: do not touch it.
        managed = (
            existing
            and existing.get("kind") == "generated"
            and existing.get("hmod") == target.name
        )
        if target.exists() and not managed:
            message = (
                f"{jar_name}: horizon-mods/{target.name} already exists and is not managed "
                "by FerroLoom; skipped"
            )
            print(f"[ferroloom] WARNING: {message}", file=sys.stderr)
            report.failed.append((mod_id, message))
            continue

        try:
            classpath = prepared_classpath()
            with tempfile.TemporaryDirectory(prefix="ferroloom-sync-") as tmp_name:
                staging = Path(tmp_name)
                generated = generate_content_mod(
                    jar_path, staging, game_classpath=classpath
                )
                if generated is None:
                    # The jar has no registered content and no assets/data.
                    if existing and existing.get("kind") == "generated":
                        old_hmod = horizon_mods_dir / existing["hmod"]
                        if old_hmod.is_file() and existing.get("hmod_sha256") == sha256_file(old_hmod):
                            old_hmod.unlink()
                            enabled_text, changed = update_enabled_text(enabled_text, mod_id, None)
                            enabled_changed |= changed
                            print(f"[ferroloom] removed content for {mod_id} (jar now has no content)")
                    mods_state[mod_id] = {
                        "jar": jar_name,
                        "jar_sha256": jar_sha,
                        "version": version,
                        "kind": "skipped",
                    }
                    state_changed = True
                    report.skipped.append(mod_id)
                    print(f"[ferroloom] skipped {jar_name}: no Horizon content found")
                    continue
                new_sha = sha256_file(generated)
                write_hmod_atomic(generated, target)
        except Exception as exc:
            message = f"{jar_name} ({mod_id} {version}): generation failed: {exc}"
            print(f"[ferroloom] ERROR: {message}", file=sys.stderr)
            report.failed.append((mod_id, message))
            if stale_generation:
                # The existing artifact was generated under older rules and was
                # not validated by the current compatibility checks; keep it on
                # disk for inspection/rollback, but never leave it enabled.
                enabled_text, changed = update_enabled_text(
                    enabled_text, mod_id, None
                )
                enabled_changed |= changed
            # Keep any previous working .hmod/state/enable line untouched.
            continue

        mods_state[mod_id] = {
            "jar": jar_name,
            "jar_sha256": jar_sha,
            "version": version,
            "kind": "generated",
            "generator_version": GENERATION_VERSION,
            "hmod": target.name,
            "hmod_sha256": new_sha,
        }
        state_changed = True
        enabled_text, changed = update_enabled_text(enabled_text, mod_id, True)
        enabled_changed |= changed
        report.generated.append(mod_id)
        print(f"[ferroloom] generated and installed {mod_id} {version} -> horizon-mods/{target.name}")

    # Remove content for jars that disappeared (or whose filename now belongs to another id).
    for mod_id in list(mods_state):
        entry = mods_state[mod_id]
        if mod_id in seen_ids:
            # A present jar with this id failed generation/replacement; never
            # mistake that for a removed mod and delete its fallback package.
            continue
        jar_name = entry.get("jar")
        owner = parsed_by_file.get(jar_name, "missing") if isinstance(jar_name, str) else "missing"
        if jar_name in present_files and owner == mod_id:
            continue
        if jar_name in present_files and owner is None:
            # The jar is still there but could not be read; preserve its previous content.
            continue
        if entry.get("kind") == "generated":
            hmod_name = entry.get("hmod")
            if not isinstance(hmod_name, str) or Path(hmod_name).name != hmod_name:
                print(
                    f"[ferroloom] WARNING: invalid hmod name in state for {mod_id}; not removing",
                    file=sys.stderr,
                )
                continue
            target = horizon_mods_dir / hmod_name
            if target.exists():
                if entry.get("hmod_sha256") != sha256_file(target):
                    message = (
                        f"{mod_id}: horizon-mods/{hmod_name} changed outside FerroLoom; "
                        "not removing"
                    )
                    print(f"[ferroloom] WARNING: {message}", file=sys.stderr)
                    report.failed.append((mod_id, message))
                    continue
                target.unlink()
            enabled_text, changed = update_enabled_text(enabled_text, mod_id, None)
            enabled_changed |= changed
            report.removed.append(mod_id)
            print(f"[ferroloom] removed generated content for {mod_id} (jar removed)")
        del mods_state[mod_id]
        state_changed = True

    # Keep the game classpath manifest available for the bridge runtime when there is
    # generated content, even if this run only saw unchanged jars.
    if any(entry.get("kind") == "generated" for entry in mods_state.values()):
        classpath_ready = False
        if GAME_CLASSPATH_FILE.is_file():
            entries = GAME_CLASSPATH_FILE.read_text(encoding="utf-8").strip().split(os.pathsep)
            classpath_ready = bool(entries) and all(entry and Path(entry).exists() for entry in entries)
        if not classpath_ready:
            try:
                prepared_classpath()
            except Exception as exc:
                print(
                    f"[ferroloom] WARNING: could not prepare the bridge game classpath: {exc}",
                    file=sys.stderr,
                )

    if enabled_changed:
        write_text_atomic(enabled_file, enabled_text)
    if state_changed:
        state_text = json.dumps(state, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        write_text_atomic(state_file, state_text)

    print(
        f"[ferroloom] sync: {len(report.generated)} generated, "
        f"{len(report.unchanged)} unchanged, {len(report.skipped)} skipped, "
        f"{len(report.removed)} removed, {len(report.failed)} failed"
    )
    if report.failed:
        print(
            "[ferroloom] WARNING: some mods failed or were skipped; other mods were still processed",
            file=sys.stderr,
        )
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--instance-dir",
        required=True,
        type=Path,
        help="Horizon game/instance directory (contains fabric-mods/ and horizon-mods/)",
    )
    parser.add_argument("--mods-dir", type=Path, default=None)
    parser.add_argument("--horizon-mods-dir", type=Path, default=None)
    parser.add_argument("--enabled-file", type=Path, default=None)
    parser.add_argument("--state-file", type=Path, default=None)
    parser.add_argument(
        "--fail-on-error",
        action="store_true",
        help="return exit status 1 if any mod failed (all mods are still processed)",
    )
    args = parser.parse_args()
    try:
        report = sync_content_mods(
            args.instance_dir,
            mods_dir=args.mods_dir,
            horizon_mods_dir=args.horizon_mods_dir,
            enabled_file=args.enabled_file,
            state_file=args.state_file,
        )
    except Exception as exc:
        print(f"[ferroloom] ERROR: {exc}", file=sys.stderr)
        return 1
    if args.fail_on_error and report.failed:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
