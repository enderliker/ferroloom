#!/usr/bin/env python3
"""Test rejecting packages that reference content omitted by the generator."""

from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import tempfile
import zipfile
from pathlib import Path

from build_bridge import build_bridge
from common import ROOT, classpath, run, tool
from generate_content_mod import generate_content_mod, prepare_generator
from sync_content_mods import sync_content_mods

MOD_ID = "ferroloom_omitted"
OMITTED_ID = f"{MOD_ID}:custom_block"
FIXTURE = ROOT / "tests" / "fixtures" / "omitted-reference"


def _add_tree(source: Path, target: Path) -> None:
    shutil.copytree(source, target, dirs_exist_ok=True)


def build_fixture_jars(tmp: Path) -> tuple[Path, Path]:
    build_bridge()
    game_classpath = prepare_generator()
    classes = tmp / "classes"
    classes.mkdir()
    sources = sorted(str(p) for p in (FIXTURE / "src").rglob("*.java"))
    compile_cp = game_classpath + os.pathsep + classpath()
    run(
        [
            tool("javac"),
            "-cp",
            compile_cp,
            "-d",
            str(classes),
            *sources,
        ]
    )
    shutil.copy2(FIXTURE / "fabric.mod.json", classes / "fabric.mod.json")
    _add_tree(FIXTURE / "assets", classes / "assets")
    _add_tree(FIXTURE / "data", classes / "data")
    working_jar = tmp / "omitted-working.jar"
    run([tool("jar"), "--create", "--file", str(working_jar), "-C", str(classes), "."])

    broken_classes = tmp / "broken-classes"
    shutil.copytree(classes, broken_classes)
    _add_tree(FIXTURE / "broken", broken_classes)
    metadata = json.loads((broken_classes / "fabric.mod.json").read_text(encoding="utf-8"))
    metadata["version"] = "1.1.0"
    (broken_classes / "fabric.mod.json").write_text(
        json.dumps(metadata, indent=2) + "\n", encoding="utf-8"
    )
    broken_jar = tmp / "omitted-broken.jar"
    run([tool("jar"), "--create", "--file", str(broken_jar), "-C", str(broken_classes), "."])
    return working_jar, broken_jar


def run_sync(instance: Path):
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        report = sync_content_mods(instance)
    return report, out.getvalue(), err.getvalue()


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="ferroloom-omitted-") as tmp_name:
        tmp = Path(tmp_name)
        working_jar, broken_jar = build_fixture_jars(tmp)

        # A representable fixture generates normally.
        out_dir = tmp / "working-out"
        hmod = generate_content_mod(working_jar, out_dir)
        assert hmod is not None and hmod.is_file(), hmod
        with zipfile.ZipFile(hmod) as archive:
            names = set(archive.namelist())
            assert "data/ferroloom_omitted/horizon/block/simple_block.json" in names
            assert "data/ferroloom_omitted/recipe/simple_block.json" in names
            block_decl = json.loads(
                archive.read("data/ferroloom_omitted/horizon/block/simple_block.json")
            )
            assert block_decl.get("item", True) is True, block_decl

        # The broken version references an omitted custom block in every supported
        # reference kind and must be rejected before any tree/hmod is written.
        bad_out = tmp / "broken-out"
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            try:
                generate_content_mod(broken_jar, bad_out)
            except RuntimeError as exc:
                message = str(exc)
            else:
                raise AssertionError("broken fixture unexpectedly generated content")
        assert "depends on omitted content" in message, message
        assert "refusing partial package" in message, message
        expected_refs = [
            f"recipe data/{MOD_ID}/recipe/custom_block.json references omitted item/block {OMITTED_ID}",
            f"loot table data/{MOD_ID}/loot_table/blocks/custom_block.json references omitted item/block {OMITTED_ID}",
            f"tag data/{MOD_ID}/tags/block/custom_blocks.json references omitted item/block {OMITTED_ID}",
            f"creative tab minecraft:building_blocks references omitted item/block {OMITTED_ID}",
        ]
        for expected in expected_refs:
            assert expected in message, (expected, message)
        assert not (bad_out / f"{MOD_ID}.hmod").exists()
        assert not (bad_out / MOD_ID).exists()
        assert "block skipped" in err.getvalue(), err.getvalue()

        # Sync preserves a previously working generated version when the replacement
        # jar is rejected.
        instance = tmp / "instance"
        mods_dir = instance / "fabric-mods"
        mods_dir.mkdir(parents=True)
        jar_path = mods_dir / "omitted-reference.jar"
        shutil.copy2(working_jar, jar_path)
        report, _, err = run_sync(instance)
        assert report.generated == [MOD_ID], (report, err)
        hmod_path = instance / "horizon-mods" / f"{MOD_ID}.hmod"
        state_path = instance / "ferroloom" / "content-state.json"
        enabled_path = instance / "horizon-mods.txt"
        old_hmod = hmod_path.read_bytes()
        old_state = state_path.read_bytes()
        old_enabled = enabled_path.read_bytes()

        shutil.copy2(broken_jar, jar_path)
        report, _, err = run_sync(instance)
        assert MOD_ID not in report.generated, report
        assert any(MOD_ID in failed for failed, _ in report.failed), report
        assert "depends on omitted content" in err, err
        assert any(expected in err for expected in expected_refs), err
        assert hmod_path.read_bytes() == old_hmod
        assert state_path.read_bytes() == old_state
        assert enabled_path.read_bytes() == old_enabled
        assert sorted(path.name for path in (instance / "horizon-mods").iterdir()) == [
            f"{MOD_ID}.hmod"
        ]

    print("Omitted reference validation test passed.")


if __name__ == "__main__":
    main()
