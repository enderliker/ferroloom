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

BAD_LIGHT_SOURCE = """\
package dev.ferroloom.fixture.badlight;

import net.fabricmc.api.ModInitializer;
import net.minecraft.core.Registry;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.core.registries.Registries;
import net.minecraft.resources.Identifier;
import net.minecraft.resources.ResourceKey;
import net.minecraft.world.level.block.SlabBlock;
import net.minecraft.world.level.block.state.BlockBehaviour;
import net.minecraft.world.level.block.state.properties.SlabType;

public final class BadLightMod implements ModInitializer {
    @Override
    public void onInitialize() {
        ResourceKey<net.minecraft.world.level.block.Block> key = ResourceKey.create(
                Registries.BLOCK,
                Identifier.fromNamespaceAndPath("ferroloom_badlight", "glowing_slab"));
        Registry.register(
                BuiltInRegistries.BLOCK,
                key,
                new SlabBlock(BlockBehaviour.Properties.of()
                        .setId(key)
                        .strength(2.0F)
                        .lightLevel(state -> state.getValue(SlabBlock.TYPE) == SlabType.DOUBLE
                                ? 15
                                : 0)));
    }
}
"""

BAD_LIGHT_METADATA = {
    "schemaVersion": 1,
    "id": "ferroloom_badlight",
    "version": "1.0.0",
    "name": "Bad Light Fixture",
    "environment": "client",
    "entrypoints": {"main": ["dev.ferroloom.fixture.badlight.BadLightMod"]},
    "depends": {"fabricloader": ">=0.20.1", "minecraft": "*", "java": ">=25"},
}

BAD_C_SOUND_SOURCE = """\
package dev.ferroloom.fixture.badcsound;

import net.fabricmc.api.ModInitializer;
import net.minecraft.core.Registry;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.core.registries.Registries;
import net.minecraft.resources.Identifier;
import net.minecraft.resources.ResourceKey;
import net.minecraft.sounds.SoundEvent;

public final class BadCSoundMod implements ModInitializer {
    @Override
    public void onInitialize() {
        Identifier id = Identifier.fromNamespaceAndPath("c", "bad_sound");
        ResourceKey<SoundEvent> key = ResourceKey.create(Registries.SOUND_EVENT, id);
        Registry.register(
                BuiltInRegistries.SOUND_EVENT,
                key,
                SoundEvent.createVariableRangeEvent(id));
    }
}
"""

BAD_C_SOUND_METADATA = {
    "schemaVersion": 1,
    "id": "ferroloom_badcsound",
    "version": "1.0.0",
    "name": "Bad c Registry Fixture",
    "environment": "client",
    "entrypoints": {"main": ["dev.ferroloom.fixture.badcsound.BadCSoundMod"]},
    "depends": {"fabricloader": ">=0.20.1", "minecraft": "*", "java": ">=25"},
}


def compile_source_jar(
    tmp: Path,
    label: str,
    package_path: str,
    source_name: str,
    source: str,
    metadata: dict,
) -> Path:
    src = tmp / f"{label}-src" / package_path
    src.mkdir(parents=True)
    (src / source_name).write_text(source, encoding="utf-8")
    classes = tmp / f"{label}-classes"
    classes.mkdir()
    cp = os.pathsep.join(
        str(path)
        for path in [
            *minecraft_classpath(),
            *fabric_api_modules(),
            *[Path(x) for x in classpath().split(os.pathsep) if x],
        ]
    )
    run([tool("javac"), "-cp", cp, "-d", str(classes), str(src / source_name)])
    (classes / "fabric.mod.json").write_text(json.dumps(metadata), encoding="utf-8")
    jar_path = tmp / f"{label}.jar"
    run([tool("jar"), "--create", "--file", str(jar_path), "-C", str(classes), "."])
    return jar_path


def compile_bad_variant(tmp: Path) -> Path:
    return compile_source_jar(
        tmp,
        "bad-variant",
        "dev/ferroloom/fixture/badvariant",
        "BadVariantMod.java",
        BAD_VARIANT_SOURCE,
        BAD_VARIANT_METADATA,
    )


def compile_bad_light(tmp: Path) -> Path:
    return compile_source_jar(
        tmp,
        "bad-light",
        "dev/ferroloom/fixture/badlight",
        "BadLightMod.java",
        BAD_LIGHT_SOURCE,
        BAD_LIGHT_METADATA,
    )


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

        # A variant block whose light emission differs between states cannot
        # carry that per-state behavior through the scalar block property.
        bad_light_jar = compile_bad_light(tmp)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            try:
                generate_content_mod(
                    bad_light_jar, tmp / "bad-light-out", game_classpath=game_classpath
                )
            except RuntimeError as exc:
                light_message = str(exc)
            else:
                raise AssertionError("state-varying light block unexpectedly generated content")
        assert "light emission varies by block state" in err.getvalue(), err.getvalue()
        assert "registers content Horizon cannot represent" in light_message, light_message
        assert not (tmp / "bad-light-out" / "ferroloom_badlight.hmod").exists()
        bad_light_analysis = analyze_jar(bad_light_jar)
        assert bad_light_analysis.verdict != "no compatible", (
            bad_light_analysis.blockers,
            bad_light_analysis.partial,
        )

        def rewrite_jar(source: Path, target: Path, replace: dict[str, bytes]) -> None:
            with zipfile.ZipFile(source) as source_zip, zipfile.ZipFile(
                target, "w", compression=zipfile.ZIP_DEFLATED
            ) as target_zip:
                written = set()
                for name in source_zip.namelist():
                    target_zip.writestr(name, replace.get(name, source_zip.read(name)))
                    written.add(name)
                for name, data in replace.items():
                    if name not in written:
                        target_zip.writestr(name, data)

        legacy_loot = {
            "type": "minecraft:block",
            "pools": [
                {
                    "rolls": 1,
                    "conditions": [{"condition": "minecraft:survives_explosion"}],
                    "entries": [
                        {
                            "type": "minecraft:item",
                            "functions": [
                                {
                                    "function": "minecraft:set_count",
                                    "conditions": [
                                        {
                                            "condition": "minecraft:block_state_property",
                                            "block": f"{MOD_ID}:test_slab",
                                            "properties": {"type": "double"},
                                        }
                                    ],
                                    "count": 2.0,
                                    "add": False,
                                },
                                {"function": "minecraft:explosion_decay"},
                            ],
                            "name": f"{MOD_ID}:test_slab",
                        }
                    ],
                }
            ],
        }
        legacy_jar = tmp / "legacy-loot.jar"
        rewrite_jar(
            jar,
            legacy_jar,
            {
                f"data/{MOD_ID}/loot_table/blocks/test_slab.json": json.dumps(
                    legacy_loot
                ).encode("utf-8"),
            },
        )
        legacy_hmod = generate_content_mod(
            legacy_jar, tmp / "legacy-out", game_classpath=game_classpath
        )
        with zipfile.ZipFile(legacy_hmod) as archive:
            slab_loot = json.loads(
                archive.read(f"data/{MOD_ID}/loot_table/blocks/test_slab.json")
            )
        slab_entry = slab_loot["pools"][0]["entries"][0]
        assert "functions" not in slab_entry, slab_entry
        assert slab_entry["modifier"][0]["type"] == "minecraft:set_count", slab_entry
        assert slab_entry["modifier"][0]["condition"]["type"] == (
            "minecraft:block_state_property"
        ), slab_entry
        assert slab_entry["modifier"][1] == {"type": "minecraft:explosion_decay"}
        assert slab_loot["pools"][0]["condition"] == {
            "type": "minecraft:survives_explosion"
        }
        legacy_analysis = analyze_jar(legacy_jar)
        assert legacy_analysis.verdict == "compatible", (
            legacy_analysis.blockers,
            legacy_analysis.partial,
        )
        assert any(
            "legacy traducidas" in reason for reason in legacy_analysis.supported
        ), legacy_analysis.supported

        bad_loot_jar = tmp / "bad-loot.jar"
        rewrite_jar(
            jar,
            bad_loot_jar,
            {
                f"data/{MOD_ID}/loot_table/blocks/test_stairs.json": json.dumps(
                    {
                        "type": "minecraft:block",
                        "pools": [
                            {
                                "conditions": [
                                    {"condition": "minecraft:unknown_loot_condition"}
                                ],
                                "entries": [
                                    {
                                        "type": "minecraft:item",
                                        "name": f"{MOD_ID}:test_stairs",
                                    }
                                ],
                                "rolls": 1,
                            }
                        ],
                    }
                ).encode("utf-8"),
            },
        )
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            try:
                generate_content_mod(
                    bad_loot_jar, tmp / "bad-loot-out", game_classpath=game_classpath
                )
            except RuntimeError as exc:
                loot_message = str(exc)
            else:
                raise AssertionError("unsupported loot condition unexpectedly generated content")
        assert "unknown_loot_condition" in loot_message, loot_message
        assert "refusing to install content whose drops would be lost" in loot_message, (
            loot_message
        )
        assert not (tmp / "bad-loot-out" / f"{MOD_ID}.hmod").exists()
        bad_loot_analysis = analyze_jar(bad_loot_jar)
        assert bad_loot_analysis.verdict == "no compatible", (
            bad_loot_analysis.blockers,
            bad_loot_analysis.partial,
        )
        assert any(
            "unknown_loot_condition" in reason for reason in bad_loot_analysis.blockers
        ), bad_loot_analysis.blockers

        # Convention tags under c are copied without claiming the namespace;
        # non-tag resources under c are rejected by generator and analyzer.
        c_tag_jar = tmp / "c-tag.jar"
        rewrite_jar(
            jar,
            c_tag_jar,
            {
                "data/c/tags/block/extra_c_fences.json": json.dumps(
                    {"replace": False, "values": [f"{MOD_ID}:test_fence"]}
                ).encode("utf-8")
            },
        )
        c_tag_hmod = generate_content_mod(
            c_tag_jar, tmp / "c-tag-out", game_classpath=game_classpath
        )
        with zipfile.ZipFile(c_tag_hmod) as archive:
            c_names = set(archive.namelist())
            assert "data/c/tags/block/extra_c_fences.json" in c_names, c_names
            manifest = archive.read("horizon-mod.toml").decode()
            assert '"c"' not in manifest and "namespaces" not in manifest, manifest
        c_tag_analysis = analyze_jar(c_tag_jar)
        assert c_tag_analysis.verdict == "compatible", (
            c_tag_analysis.blockers,
            c_tag_analysis.partial,
        )

        c_recipe_jar = tmp / "c-recipe.jar"
        rewrite_jar(
            jar,
            c_recipe_jar,
            {
                "data/c/recipe/example.json": json.dumps(
                    {"type": "minecraft:crafting_shapeless"}
                ).encode("utf-8")
            },
        )
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            try:
                generate_content_mod(
                    c_recipe_jar, tmp / "c-recipe-out", game_classpath=game_classpath
                )
            except RuntimeError as exc:
                c_message = str(exc)
            else:
                raise AssertionError("reserved c non-tag resource unexpectedly generated content")
        assert "reserved namespace c" in c_message, c_message
        assert not (tmp / "c-recipe-out" / f"{MOD_ID}.hmod").exists()
        c_recipe_analysis = analyze_jar(c_recipe_jar)
        assert c_recipe_analysis.verdict == "no compatible", (
            c_recipe_analysis.blockers,
            c_recipe_analysis.partial,
        )
        assert any(
            "namespace reservado c" in reason for reason in c_recipe_analysis.blockers
        ), c_recipe_analysis.blockers

        # Unsupported registries in c remain visible to the bridge when the mod
        # ships a c convention tag, so generation cannot drop the validation.
        bad_c_sound = compile_source_jar(
            tmp,
            "bad-c-sound",
            "dev/ferroloom/fixture/badcsound",
            "BadCSoundMod.java",
            BAD_C_SOUND_SOURCE,
            BAD_C_SOUND_METADATA,
        )
        bad_c_sound_tagged = tmp / "bad-c-sound-tagged.jar"
        rewrite_jar(
            bad_c_sound,
            bad_c_sound_tagged,
            {
                "data/c/tags/block/example.json": json.dumps(
                    {"replace": False, "values": []}
                ).encode("utf-8")
            },
        )
        try:
            generate_content_mod(
                bad_c_sound_tagged,
                tmp / "bad-c-sound-out",
                game_classpath=game_classpath,
            )
        except RuntimeError as exc:
            c_sound_message = str(exc)
        else:
            raise AssertionError("unsupported c-namespace registry unexpectedly generated content")
        assert "c:bad_sound" in c_sound_message, c_sound_message
        assert "sound_event" in c_sound_message, c_sound_message

    print("Block variants content test passed.")


if __name__ == "__main__":
    main()
