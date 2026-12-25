#!/usr/bin/env python3
"""Test generation of vanilla door/fence/gate/stairs/slab/wall block variants."""

from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import tempfile
import zipfile
from pathlib import Path

from analyze_mod import analyze_jar
from build_block_variants_mod import BLOCKS, MOD_ID, build_block_variants_mod
from build_bridge import build_bridge
from build_real_api_mod import fabric_api_modules, minecraft_classpath
from common import ROOT, classpath, run, tool
from generate_content_mod import generate_content_mod, prepare_generator

EXPECTED_TEMPLATES = {
    "test_door": "minecraft:oak_door",
    "test_fence": "minecraft:oak_fence",
    "test_fence_gate": "minecraft:oak_fence_gate",
    "test_stairs": "minecraft:oak_stairs",
    "test_slab": "minecraft:oak_slab",
    "test_wall": "minecraft:cobblestone_wall",
}

BAD_VARIANT_SOURCE = """\
package dev.ferroloom.fixture.badvariant;

import net.fabricmc.api.ModInitializer;
import net.minecraft.core.BlockPos;
import net.minecraft.core.Registry;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.core.registries.Registries;
import net.minecraft.resources.Identifier;
import net.minecraft.resources.ResourceKey;
import net.minecraft.world.level.BlockGetter;
import net.minecraft.world.level.block.FenceBlock;
import net.minecraft.world.level.block.state.BlockBehaviour;
import net.minecraft.world.level.block.state.BlockState;
import net.minecraft.world.phys.shapes.CollisionContext;
import net.minecraft.world.phys.shapes.VoxelShape;

public final class BadVariantMod implements ModInitializer {
    private static final class CustomFence extends FenceBlock {
        CustomFence(BlockBehaviour.Properties properties) {
            super(properties);
        }

        @Override
        protected VoxelShape getShape(
                BlockState state, BlockGetter level, BlockPos pos, CollisionContext context) {
            return super.getShape(state, level, pos, context);
        }
    }

    @Override
    public void onInitialize() {
        ResourceKey<net.minecraft.world.level.block.Block> key = ResourceKey.create(
                Registries.BLOCK,
                Identifier.fromNamespaceAndPath("ferroloom_badvariant", "custom_fence"));
        Registry.register(
                BuiltInRegistries.BLOCK,
                key,
                new CustomFence(BlockBehaviour.Properties.of().setId(key).strength(2.0F)));
    }
}
"""

BAD_VARIANT_METADATA = {
    "schemaVersion": 1,
    "id": "ferroloom_badvariant",
    "version": "1.0.0",
    "name": "Bad Variant Fixture",
    "environment": "client",
    "entrypoints": {"main": ["dev.ferroloom.fixture.badvariant.BadVariantMod"]},
    "depends": {"fabricloader": ">=0.20.1", "minecraft": "*", "java": ">=25"},
}


def compile_bad_variant(tmp: Path) -> Path:
    src = tmp / "bad-src" / "dev" / "ferroloom" / "fixture" / "badvariant"
    src.mkdir(parents=True)
    (src / "BadVariantMod.java").write_text(BAD_VARIANT_SOURCE, encoding="utf-8")
    classes = tmp / "bad-classes"
    classes.mkdir()
    cp = os.pathsep.join(
        str(path)
        for path in [
            *minecraft_classpath(),
            *fabric_api_modules(),
            *[Path(x) for x in classpath().split(os.pathsep) if x],
        ]
    )
    run([tool("javac"), "-cp", cp, "-d", str(classes), str(src / "BadVariantMod.java")])
    (classes / "fabric.mod.json").write_text(
        json.dumps(BAD_VARIANT_METADATA), encoding="utf-8"
    )
    jar_path = tmp / "bad-variant.jar"
    run([tool("jar"), "--create", "--file", str(jar_path), "-C", str(classes), "."])
    return jar_path


def main() -> None:
    build_bridge()
    game_classpath = prepare_generator()
    jar = build_block_variants_mod()
    with tempfile.TemporaryDirectory(prefix="ferroloom-variants-") as tmp_name:
        tmp = Path(tmp_name)
        hmod = generate_content_mod(jar, tmp / "out", game_classpath=game_classpath)
        assert hmod is not None and hmod.is_file(), hmod
        with zipfile.ZipFile(hmod) as archive:
            names = set(archive.namelist())
            for block_id in BLOCKS:
                declaration_name = f"data/{MOD_ID}/horizon/block/{block_id}.json"
                assert declaration_name in names, names
                declaration = json.loads(archive.read(declaration_name))
                assert declaration["template"] == EXPECTED_TEMPLATES[block_id], (
                    block_id,
                    declaration,
                )
                assert declaration.get("item", True) is True, declaration
                assert f"data/{MOD_ID}/horizon/item/{block_id}.json" not in names
                assert f"assets/{MOD_ID}/blockstates/{block_id}.json" in names
                assert f"assets/{MOD_ID}/items/{block_id}.json" in names
                assert f"data/{MOD_ID}/loot_table/blocks/{block_id}.json" in names
            assert "data/minecraft/tags/block/fences.json" in names
            assert "data/minecraft/tags/block/walls.json" in names
            assert "data/minecraft/tags/block/doors.json" in names
            assert all(not name.endswith((".class", ".jar")) for name in names)

        analysis = analyze_jar(jar)
        assert analysis.verdict == "compatible", (
            analysis.blockers,
            analysis.partial,
            analysis.supported,
        )
        assert any("plantillas de bloque variante" in reason for reason in analysis.supported), (
            analysis.supported
        )
        assert any("sin comportamiento propio" in reason for reason in analysis.supported), (
            analysis.supported
        )

        bad_jar = compile_bad_variant(tmp)
        bad_analysis = analyze_jar(bad_jar)
        assert bad_analysis.verdict == "no compatible", (
            bad_analysis.blockers,
            bad_analysis.partial,
        )
        assert any(
            "sobrescribe métodos no representables" in reason
            and "getShape" in reason
            for reason in bad_analysis.blockers
        ), bad_analysis.blockers

        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            try:
                generate_content_mod(bad_jar, tmp / "bad-out", game_classpath=game_classpath)
            except RuntimeError as exc:
                message = str(exc)
            else:
                raise AssertionError("overridden block subclass unexpectedly generated content")
        assert "registers content Horizon cannot represent" in message, message
        assert "overrides behavior" in err.getvalue() or "declares methods" in err.getvalue(), (
            err.getvalue()
        )
        assert "getShape" in err.getvalue(), err.getvalue()

    print("Block variants content test passed.")


if __name__ == "__main__":
    main()
