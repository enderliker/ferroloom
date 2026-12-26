#!/usr/bin/env python3
"""Test generation of vanilla door/fence/gate/stairs/slab/wall block variants."""

from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path

from analyze_mod import analyze_jar
from build_block_variants_mod import BLOCKS, MOD_ID, build_block_variants_mod
from build_bridge import build_bridge
from build_real_api_mod import fabric_api_modules, minecraft_classpath
from common import BUILD, ROOT, classpath, run, tool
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

BAD_SOLID_ON_SOURCE = """\
package dev.ferroloom.fixture.badsolidon;

import net.fabricmc.api.ModInitializer;
import net.minecraft.core.Registry;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.core.registries.Registries;
import net.minecraft.resources.Identifier;
import net.minecraft.resources.ResourceKey;
import net.minecraft.world.level.block.SlabBlock;
import net.minecraft.world.level.block.state.BlockBehaviour;

public final class BadSolidOnMod implements ModInitializer {
    @Override
    public void onInitialize() {
        ResourceKey<net.minecraft.world.level.block.Block> key = ResourceKey.create(
                Registries.BLOCK,
                Identifier.fromNamespaceAndPath("ferroloom_badsolidon", "solid_slab"));
        Registry.register(
                BuiltInRegistries.BLOCK,
                key,
                new SlabBlock(BlockBehaviour.Properties.of()
                        .setId(key)
                        .strength(2.0F)
                        .forceSolidOn()));
    }
}
"""

BAD_SOLID_ON_METADATA = {
    "schemaVersion": 1,
    "id": "ferroloom_badsolidon",
    "version": "1.0.0",
    "name": "Bad forceSolidOn Fixture",
    "environment": "client",
    "entrypoints": {"main": ["dev.ferroloom.fixture.badsolidon.BadSolidOnMod"]},
    "depends": {"fabricloader": ">=0.20.1", "minecraft": "*", "java": ">=25"},
}

BAD_SOLID_OFF_SOURCE = """\
package dev.ferroloom.fixture.badsolidoff;

import net.fabricmc.api.ModInitializer;
import net.minecraft.core.Registry;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.core.registries.Registries;
import net.minecraft.resources.Identifier;
import net.minecraft.resources.ResourceKey;
import net.minecraft.world.level.block.WallBlock;
import net.minecraft.world.level.block.state.BlockBehaviour;

public final class BadSolidOffMod implements ModInitializer {
    @Override
    public void onInitialize() {
        ResourceKey<net.minecraft.world.level.block.Block> key = ResourceKey.create(
                Registries.BLOCK,
                Identifier.fromNamespaceAndPath("ferroloom_badsolidoff", "non_solid_wall"));
        Registry.register(
                BuiltInRegistries.BLOCK,
                key,
                new WallBlock(BlockBehaviour.Properties.of()
                        .setId(key)
                        .strength(2.0F)
                        .forceSolidOff()));
    }
}
"""

BAD_SOLID_OFF_METADATA = {
    "schemaVersion": 1,
    "id": "ferroloom_badsolidoff",
    "version": "1.0.0",
    "name": "Bad forceSolidOff Fixture",
    "environment": "client",
    "entrypoints": {"main": ["dev.ferroloom.fixture.badsolidoff.BadSolidOffMod"]},
    "depends": {"fabricloader": ">=0.20.1", "minecraft": "*", "java": ">=25"},
}

BAD_SOLID_SIMPLE_SOURCE = """\
package dev.ferroloom.fixture.badsolidsimple;

import net.fabricmc.api.ModInitializer;
import net.minecraft.core.Registry;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.core.registries.Registries;
import net.minecraft.resources.Identifier;
import net.minecraft.resources.ResourceKey;
import net.minecraft.world.level.block.Block;
import net.minecraft.world.level.block.state.BlockBehaviour;

public final class BadSolidSimpleMod implements ModInitializer {
    @Override
    public void onInitialize() {
        ResourceKey<Block> key = ResourceKey.create(
                Registries.BLOCK,
                Identifier.fromNamespaceAndPath("ferroloom_badsolidsimple", "solid_block"));
        Registry.register(
                BuiltInRegistries.BLOCK,
                key,
                new Block(BlockBehaviour.Properties.of()
                        .setId(key)
                        .strength(2.0F)
                        .forceSolidOn()));
    }
}
"""

BAD_SOLID_SIMPLE_METADATA = {
    "schemaVersion": 1,
    "id": "ferroloom_badsolidsimple",
    "version": "1.0.0",
    "name": "Bad forceSolidOn Simple Block Fixture",
    "environment": "client",
    "entrypoints": {"main": ["dev.ferroloom.fixture.badsolidsimple.BadSolidSimpleMod"]},
    "depends": {"fabricloader": ">=0.20.1", "minecraft": "*", "java": ">=25"},
}



BAD_NO_SOUND_SOURCE = """\
package dev.ferroloom.fixture.badnosound;

import net.fabricmc.api.ModInitializer;
import net.minecraft.core.Registry;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.core.registries.Registries;
import net.minecraft.resources.Identifier;
import net.minecraft.resources.ResourceKey;
import net.minecraft.world.level.block.Block;
import net.minecraft.world.level.block.state.BlockBehaviour;

public final class BadNoSoundMod implements ModInitializer {
    @Override
    public void onInitialize() {
        ResourceKey<Block> key = ResourceKey.create(
                Registries.BLOCK,
                Identifier.fromNamespaceAndPath("ferroloom_badnosound", "silent_block"));
        Registry.register(
                BuiltInRegistries.BLOCK,
                key,
                new Block(BlockBehaviour.Properties.of()
                        .setId(key)
                        .strength(2.0F)
                        .noSound()));
    }
}
"""

BAD_NO_SOUND_METADATA = {
    "schemaVersion": 1,
    "id": "ferroloom_badnosound",
    "version": "1.0.0",
    "name": "Bad noSound Fixture",
    "environment": "client",
    "entrypoints": {"main": ["dev.ferroloom.fixture.badnosound.BadNoSoundMod"]},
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


def compile_bad_no_sound(tmp: Path) -> Path:
    return compile_source_jar(
        tmp,
        "bad-no-sound",
        "dev/ferroloom/fixture/badnosound",
        "BadNoSoundMod.java",
        BAD_NO_SOUND_SOURCE,
        BAD_NO_SOUND_METADATA,
    )


def compile_bad_solid(tmp: Path) -> list[tuple[str, Path, str]]:
    return [
        (
            "forceSolidOn",
            compile_source_jar(
                tmp,
                "bad-solid-on",
                "dev/ferroloom/fixture/badsolidon",
                "BadSolidOnMod.java",
                BAD_SOLID_ON_SOURCE,
                BAD_SOLID_ON_METADATA,
            ),
            "forceSolidOn",
        ),
        (
            "forceSolidOff",
            compile_source_jar(
                tmp,
                "bad-solid-off",
                "dev/ferroloom/fixture/badsolidoff",
                "BadSolidOffMod.java",
                BAD_SOLID_OFF_SOURCE,
                BAD_SOLID_OFF_METADATA,
            ),
            "forceSolidOff",
        ),
        (
            "simple-block-forceSolidOn",
            compile_source_jar(
                tmp,
                "bad-solid-simple",
                "dev/ferroloom/fixture/badsolidsimple",
                "BadSolidSimpleMod.java",
                BAD_SOLID_SIMPLE_SOURCE,
                BAD_SOLID_SIMPLE_METADATA,
            ),
            "forceSolidOn",
        ),
    ]


HORIZON_PIN = "nightly-2026-12-25-0342a42"


def _launcher_data_dir() -> Path | None:
    explicit = os.environ.get("HORIZON_LAUNCHER_HOME")
    if explicit:
        candidate = Path(explicit).expanduser()
        if candidate.is_dir():
            return candidate
    config_home = Path(
        os.environ.get("XDG_CONFIG_HOME", str(Path.home() / ".config"))
    )
    location = config_home / "horizon-launcher-location" / "location.json"
    if location.is_file():
        try:
            roots = json.loads(location.read_text(encoding="utf-8")).get("roots", {})
            launcher_root = roots.get("launcher")
            if isinstance(launcher_root, str) and Path(launcher_root).is_dir():
                return Path(launcher_root)
        except (OSError, json.JSONDecodeError, AttributeError):
            pass
    data_home = Path(
        os.environ.get("XDG_DATA_HOME", str(Path.home() / ".local" / "share"))
    )
    candidate = data_home / "horizon-launcher"
    return candidate if candidate.is_dir() else None


def _horizon_client_and_resources() -> tuple[Path, Path]:
    client_override = os.environ.get("FERROLOOM_HORIZON_CLIENT")
    resources_override = os.environ.get("FERROLOOM_HORIZON_RESOURCES")
    launcher = _launcher_data_dir()
    if client_override:
        client = Path(client_override).expanduser()
    else:
        if launcher is None:
            raise RuntimeError(
                "Horizon launcher installation not found; set HORIZON_LAUNCHER_HOME "
                "or FERROLOOM_HORIZON_CLIENT/FERROLOOM_HORIZON_RESOURCES"
            )
        versions = launcher / "versions"
        client = versions / HORIZON_PIN / "horizon-client"
        if not client.is_file():
            candidates = sorted(versions.glob("nightly-*-0342a42/horizon-client"))
            if candidates:
                client = candidates[-1]
    if not client.is_file():
        raise RuntimeError(f"Horizon 0342a42 client not found: {client}")

    if resources_override:
        resources = Path(resources_override).expanduser()
    else:
        candidates = [
            client.parent / ".local" / "horizon-client" / "26.4.1",
        ]
        if launcher is not None:
            candidates.extend(
                sorted(
                    (launcher / "versions").glob(
                        "nightly-*-0342a42/.local/horizon-client/26.4.1"
                    )
                )
            )
        resources = next(
            (
                candidate
                for candidate in candidates
                if (candidate / "horizon-resources.json").is_file()
            ),
            candidates[0],
        )
    if not (resources / "horizon-resources.json").is_file():
        raise RuntimeError(
            f"prepared Horizon 26.4.1 resources not found: {resources}; "
            "set FERROLOOM_HORIZON_RESOURCES"
        )
    return client, resources


def verify_generated_world_load(hmod: Path) -> None:
    """Open a world with the generated content and check simple/double drops."""
    client, resources = _horizon_client_and_resources()
    BUILD.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="ferroloom-world-", dir=BUILD) as root_name:
        root = Path(root_name)
        game = root / "game"
        horizon_mods = game / "horizon-mods"
        horizon_mods.mkdir(parents=True)
        shutil.copy2(hmod, horizon_mods / f"{MOD_ID}.hmod")
        (game / "horizon-mods.txt").write_text(
            f"mod.{MOD_ID}:true\n", encoding="utf-8"
        )
        home = root / "home"
        player = root / "player"
        home.mkdir()
        player.mkdir()
        for name in ("xdg-cache", "xdg-config", "xdg-data"):
            (root / name).mkdir()
        executable = root / "horizon-client"
        try:
            os.link(client, executable)
        except OSError:
            shutil.copy2(client, executable)

        slab = f"{MOD_ID}:test_slab"
        ops: list[dict] = [
            {"op": "settle"},
            {"op": "tick", "n": 10},
            {"op": "cmd", "cmd": "/gamemode survival"},
            {"op": "cmd", "cmd": "/tp @s 0.5 100 0.5 0 0"},
            {"op": "tick", "n": 2},
            {"op": "settle"},
            {"op": "cmd", "cmd": "/fill -2 99 -2 4 103 2 minecraft:stone"},
            {"op": "cmd", "cmd": "/fill -2 100 -2 4 103 2 minecraft:air"},
            {"op": "settle"},
        ]

        def place_and_check(sequence: int, expected_state: str) -> None:
            ops.extend(
                [
                    {"op": "cmd", "cmd": "/tp @s 2.5 100 0.5 0 0"},
                    {"op": "tick", "n": 2},
                    {
                        "op": "cmd",
                        "cmd": f"/item replace entity @s hotbar.0 with {slab} 1",
                    },
                ]
            )
            pos = [0, 99, 0] if expected_state == "bottom" else [0, 100, 0]
            ops.extend(
                [
                    {
                        "op": "use_block",
                        "pos": pos,
                        "face": 1,
                        "sequence": sequence,
                    },
                    {"op": "tick", "n": 5},
                    {
                        "op": "cmd",
                        "cmd": f"/execute if block 0 100 0 {slab}[type={expected_state}]",
                    },
                ]
            )

        def break_and_clear() -> None:
            ops.extend(
                [
                    {
                        "op": "cmd",
                        "cmd": "/item replace entity @s hotbar.0 with "
                        "minecraft:diamond_pickaxe 1",
                    },
                    {"op": "break", "pos": [0, 100, 0]},
                    {"op": "tick", "n": 2},
                    {
                        "op": "cmd",
                        "cmd": "/execute if block 0 100 0 minecraft:air",
                    },
                    {"op": "cmd", "cmd": "/tp @s 0.5 100 0.5 0 0"},
                    {"op": "tick", "n": 2},
                    {"op": "tick", "n": 30},
                    {"op": "cmd", "cmd": f"/clear @s {slab}"},
                ]
            )

        # Simple slab: one bottom slab, broken with a diamond pickaxe -> 1 drop.
        place_and_check(1, "bottom")
        break_and_clear()

        # Double slab: two placements form type=double -> 2 drops.
        place_and_check(2, "bottom")
        place_and_check(3, "double")
        break_and_clear()

        script = root / "script.jsonl"
        script.write_text(
            "".join(json.dumps(op) + "\n" for op in ops), encoding="utf-8"
        )
        output = root / "command-output.jsonl"
        client_out = root / "client.out"
        env = dict(os.environ)
        env.update(
            {
                "HORIZON_HOME": str(home),
                "HORIZON_COMMAND_SCRIPT": str(script),
                "HORIZON_COMMAND_OUTPUT": str(output),
                "HORIZON_HARNESS_TIMEOUT": "120",
                "HORIZON_NO_AUDIO": "1",
                "XDG_CACHE_HOME": str(root / "xdg-cache"),
                "XDG_CONFIG_HOME": str(root / "xdg-config"),
                "XDG_DATA_HOME": str(root / "xdg-data"),
            }
        )
        result = subprocess.run(
            [
                str(executable),
                "--resources",
                str(resources),
                "--home",
                str(home),
                "--player-dir",
                str(player),
                "--game-dir",
                str(game),
                "--headless",
                "--world",
                "GeneratedContentLoad",
                "--seed",
                "1",
                "--creative",
            ],
            cwd=game,
            env=env,
            text=True,
            capture_output=True,
            timeout=180,
        )
        combined = result.stdout + result.stderr
        client_out.write_text(combined, encoding="utf-8")
        assert result.returncode == 0, (
            "world failed to open with generated content:\n" + combined[-4000:]
        )
        assert "Unknown minecraft:loot_condition_type" not in combined, combined[-4000:]
        assert "Couldn't parse data file" not in combined, combined[-4000:]
        assert output.is_file(), combined[-4000:]
        records = [
            json.loads(line)
            for line in output.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        check_results = [
            record["results"]
            for record in records
            if record.get("cmd", "").startswith("/execute if block 0 100 0 ")
        ]
        assert check_results and all(
            results == [[True, 1]] for results in check_results
        ), check_results
        clear_results = [
            record["results"]
            for record in records
            if record.get("cmd") == f"/clear @s {slab}"
        ]
        assert clear_results == [[[True, 1]], [[True, 2]]], (
            clear_results,
            combined[-2000:],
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
                assert declaration["properties"]["sounds"] == "minecraft:oak_planks", (
                    block_id,
                    declaration,
                )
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
        assert any("forceSolidOn coincide" in reason for reason in analysis.supported), (
            analysis.supported
        )
        assert not any("forceSolidOn" in reason for reason in analysis.partial), (
            analysis.partial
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

        # A block with no sound set must be omitted with an explicit warning,
        # never replaced with a different sound.
        bad_no_sound_jar = compile_bad_no_sound(tmp)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            try:
                generate_content_mod(
                    bad_no_sound_jar,
                    tmp / "bad-no-sound-out",
                    game_classpath=game_classpath,
                )
            except RuntimeError as exc:
                no_sound_message = str(exc)
            else:
                raise AssertionError("noSound block unexpectedly generated content")
        assert "block sound set <none>" in err.getvalue(), err.getvalue()
        assert "not mapped to a vanilla block sound" in err.getvalue(), err.getvalue()
        assert "registers content Horizon cannot represent" in no_sound_message, no_sound_message
        assert not (tmp / "bad-no-sound-out" / "ferroloom_badnosound.hmod").exists()

        # forceSolidOn is accepted only when the chosen vanilla template already
        # enables it (walls/fences/gates in pin 0342a42), while forceSolidOff and
        # unsupported templates must be rejected by both generator and analyzer.
        for label, bad_solid_jar, expected_flag in compile_bad_solid(tmp):
            analyzer = analyze_jar(bad_solid_jar)
            assert analyzer.verdict == "no compatible", (
                label,
                analyzer.blockers,
                analyzer.partial,
            )
            assert any(
                expected_flag in reason for reason in analyzer.blockers
            ), (label, analyzer.blockers)
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                try:
                    generate_content_mod(
                        bad_solid_jar,
                        tmp / f"bad-solid-{label}-out",
                        game_classpath=game_classpath,
                    )
                except RuntimeError as exc:
                    solid_message = str(exc)
                else:
                    raise AssertionError(
                        f"{label} unexpectedly generated content"
                    )
            assert expected_flag in err.getvalue(), (label, err.getvalue())
            assert "registers content Horizon cannot represent" in solid_message, (
                label,
                solid_message,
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
        assert slab_entry["modifier"][0]["condition"] == {
            "type": "minecraft:match_block",
            "blocks": f"{MOD_ID}:test_slab",
            "state": {"type": "double"},
        }, slab_entry
        assert "block_state_property" not in json.dumps(slab_loot)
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

        # The generated package (from the legacy loot-table jar above) must
        # actually open a world in the pinned client, and the normalized
        # match_block condition must still give 1 drop for a simple slab and 2
        # for a double slab.
        verify_generated_world_load(legacy_hmod)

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
