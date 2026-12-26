#!/usr/bin/env python3
"""Tests for the static pre-install jar analyzer (no mod code is executed)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

from analyze_mod import AnalysisError, analyze_jar
from build_real_api_mod import fabric_api_modules, minecraft_classpath
from common import ROOT, classpath, run, tool

SIMPLE_SOURCE = """\
package dev.ferroloom.fixture.analysis;

import net.fabricmc.api.ModInitializer;
import net.fabricmc.fabric.api.creativetab.v1.CreativeModeTabEvents;
import net.minecraft.core.Registry;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.core.registries.Registries;
import net.minecraft.resources.Identifier;
import net.minecraft.resources.ResourceKey;
import net.minecraft.world.item.CreativeModeTab;
import net.minecraft.world.item.Item;

public final class SimpleAnalysisMod implements ModInitializer {
    static {
        try {
            java.nio.file.Files.writeString(
                    java.nio.file.Path.of("__MARKER__"), "mod code executed");
        } catch (Exception ignored) {
        }
    }

    @Override
    public void onInitialize() {
        ResourceKey<Item> key = ResourceKey.create(
                Registries.ITEM,
                Identifier.fromNamespaceAndPath("ferroloom_analysis", "simple_item"));
        Item item = new Item(new Item.Properties().setId(key));
        Registry.register(BuiltInRegistries.ITEM, key, item);
        ResourceKey<CreativeModeTab> tab = ResourceKey.create(
                Registries.CREATIVE_MODE_TAB,
                Identifier.withDefaultNamespace("ingredients"));
        CreativeModeTabEvents.modifyOutputEvent(tab).register(output -> output.accept(item));
    }
}
"""

COMMAND_CONTEXT_SOURCE = """\
package dev.ferroloom.fixture.analysis;

import net.fabricmc.api.ModInitializer;
import net.fabricmc.fabric.api.command.v2.CommandRegistrationCallback;
import net.minecraft.commands.Commands;
import net.minecraft.network.chat.Component;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.stats.Stats;

public final class CommandContextAnalysisMod implements ModInitializer {
    @Override
    public void onInitialize() {
        CommandRegistrationCallback.EVENT.register((dispatcher, access, selection) ->
                dispatcher.register(Commands.literal("playtime").executes(ctx -> {
                    ServerPlayer player = ctx.getSource().getPlayerOrException();
                    int ticks = player.getStats().getValue(Stats.CUSTOM.get(Stats.PLAY_TIME));
                    ctx.getSource().sendSuccess(
                            () -> Component.literal("Playtime: " + ticks), false);
                    return 1;
                })));
    }
}
"""

UNSUPPORTED_COMMAND_CONTEXT_SOURCE = """\
package dev.ferroloom.fixture.analysis;

import net.fabricmc.api.ModInitializer;
import net.fabricmc.fabric.api.command.v2.CommandRegistrationCallback;
import net.minecraft.commands.Commands;
import net.minecraft.network.chat.Component;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.stats.Stats;

public final class UnsupportedCommandContextAnalysisMod implements ModInitializer {
    @Override
    public void onInitialize() {
        CommandRegistrationCallback.EVENT.register((dispatcher, access, selection) ->
                dispatcher.register(Commands.literal("unsupportedctx").executes(ctx -> {
                    ServerPlayer player = ctx.getSource().getPlayerOrException();
                    boolean creative = player.isCreative();
                    int jumps = player.getStats().getValue(Stats.CUSTOM.get(Stats.JUMP));
                    int id = player.getId();
                    ctx.getSource().sendSuccess(
                            () -> Component.literal(creative + ":" + jumps + ":" + id), false);
                    return 1;
                })));
    }
}
"""


API_REFS_SOURCE = """\
package dev.ferroloom.fixture.analysis;

import net.fabricmc.api.ModInitializer;
import net.minecraft.world.entity.player.Abilities;
import net.minecraft.world.item.crafting.Ingredient;

public final class AnalysisApiRefsMod implements ModInitializer {
    private static final Class<?>[] REFS = { Abilities.class, Ingredient.class };

    @Override
    public void onInitialize() {
        if (REFS.length != 2) {
            throw new IllegalStateException();
        }
    }
}
"""

POTION_SOURCE = """\
package dev.ferroloom.fixture.analysis;

import net.fabricmc.api.ModInitializer;
import net.minecraft.core.registries.BuiltInRegistries;

public final class PotionAnalysisMod implements ModInitializer {
    @Override
    public void onInitialize() {
        Object registry = BuiltInRegistries.POTION;
        if (registry == null) {
            throw new IllegalStateException();
        }
    }
}
"""


def compile_jar(tmp: Path, sources: dict[str, str], metadata: dict, resources: dict[str, str] | None = None) -> Path:
    src_dir = tmp / "src"
    for relative, content in sources.items():
        path = src_dir / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    classes = tmp / "classes"
    classes.mkdir(parents=True, exist_ok=True)
    cp = os.pathsep.join(
        str(p)
        for p in [*minecraft_classpath(), *fabric_api_modules(), *[Path(x) for x in classpath().split(os.pathsep) if x]]
    )
    run(
        [
            tool("javac"),
            "-cp",
            cp,
            "-d",
            str(classes),
            *[str(p) for p in sorted(src_dir.rglob("*.java"))],
        ]
    )
    (classes / "fabric.mod.json").write_text(json.dumps(metadata), encoding="utf-8")
    for relative, content in (resources or {}).items():
        path = classes / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    jar_path = tmp / "fixture.jar"
    run([tool("jar"), "--create", "--file", str(jar_path), "-C", str(classes), "."])
    return jar_path


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="ferroloom-analysis-") as tmp_name:
        tmp = Path(tmp_name)
        marker = tmp / "must-not-exist.txt"
        metadata = {
            "schemaVersion": 1,
            "id": "ferroloom_analysis",
            "version": "1.0.0",
            "name": "FerroLoom Analysis Fixture",
            "environment": "client",
            "entrypoints": {"main": ["dev.ferroloom.fixture.analysis.SimpleAnalysisMod"]},
            "depends": {
                "fabricloader": ">=0.20.1",
                "minecraft": "~26.3",
                "java": ">=21",
                "fabric-api": "*",
            },
        }
        resources = {
            "assets/ferroloom_analysis/items/simple_item.json": json.dumps(
                {"model": {"type": "minecraft:model", "model": "ferroloom_analysis:item/simple_item"}}
            ),
            "data/ferroloom_analysis/recipe/simple_item.json": json.dumps(
                {
                    "type": "minecraft:crafting_shapeless",
                    "ingredients": ["minecraft:stone"],
                    "result": {"id": "ferroloom_analysis:simple_item", "count": 1},
                }
            ),
        }
        simple_jar = compile_jar(
            tmp / "simple",
            {"dev/ferroloom/fixture/analysis/SimpleAnalysisMod.java": SIMPLE_SOURCE.replace("__MARKER__", str(marker))},
            metadata,
            resources,
        )
        analysis = analyze_jar(simple_jar)
        assert analysis.verdict == "compatible", (analysis.blockers, analysis.partial, analysis.supported)
        assert not marker.exists(), "analyzer executed mod code!"
        result = subprocess.run(
            [sys.executable, str(ROOT / "tools" / "analyze_mod.py"), str(simple_jar)],
            text=True,
            capture_output=True,
        )
        assert result.returncode == 0, (result.returncode, result.stdout, result.stderr)
        assert "Veredicto: compatible" in result.stdout, result.stdout
        assert not marker.exists(), "CLI analyzer executed mod code!"

        # Supported command player context and play_time statistic.
        context_metadata = dict(metadata)
        context_metadata["id"] = "ferroloom_analysis_ctx"
        context_metadata["entrypoints"] = {
            "main": ["dev.ferroloom.fixture.analysis.CommandContextAnalysisMod"]
        }
        context_jar = compile_jar(
            tmp / "context",
            {"dev/ferroloom/fixture/analysis/CommandContextAnalysisMod.java": COMMAND_CONTEXT_SOURCE},
            context_metadata,
        )
        context = analyze_jar(context_jar)
        assert context.verdict == "compatible", (context.blockers, context.partial)
        assert any("contexto de jugador" in reason for reason in context.supported), context.supported

        # Unsupported player/statistic members must not be reported as compatible.
        unsupported_context_metadata = dict(metadata)
        unsupported_context_metadata["id"] = "ferroloom_analysis_badctx"
        unsupported_context_metadata["entrypoints"] = {
            "main": ["dev.ferroloom.fixture.analysis.UnsupportedCommandContextAnalysisMod"]
        }
        unsupported_context_jar = compile_jar(
            tmp / "unsupported-context",
            {
                "dev/ferroloom/fixture/analysis/UnsupportedCommandContextAnalysisMod.java":
                    UNSUPPORTED_COMMAND_CONTEXT_SOURCE
            },
            unsupported_context_metadata,
        )
        unsupported_context = analyze_jar(unsupported_context_jar)
        assert unsupported_context.verdict == "parcial", (
            unsupported_context.blockers,
            unsupported_context.partial,
        )
        partial_text = " ".join(unsupported_context.partial)
        assert "Stats.JUMP" in partial_text, unsupported_context.partial
        assert "ServerPlayer.isCreative" in partial_text, unsupported_context.partial
        assert "ServerPlayer.getId" in partial_text, unsupported_context.partial

        # Player abilities and datagen Ingredient are API references, not
        # entity/recipe registrations: they must not block a mod.
        api_refs_metadata = dict(metadata)
        api_refs_metadata["id"] = "ferroloom_analysis_api_refs"
        api_refs_metadata["entrypoints"] = {
            "main": ["dev.ferroloom.fixture.analysis.AnalysisApiRefsMod"]
        }
        api_refs_jar = compile_jar(
            tmp / "api-refs",
            {"dev/ferroloom/fixture/analysis/AnalysisApiRefsMod.java": API_REFS_SOURCE},
            api_refs_metadata,
        )
        api_refs = analyze_jar(api_refs_jar)
        assert api_refs.verdict != "no compatible", (api_refs.blockers, api_refs.partial)
        assert not any("Abilities" in reason for reason in api_refs.blockers), api_refs.blockers
        assert not any("Ingredient" in reason for reason in api_refs.blockers), api_refs.blockers

        # Legacy loot-table spellings are translated by the generator, so the
        # analyzer must accept them; unsupported conditions must block in both.
        legacy_loot = {
            "type": "minecraft:block",
            "pools": [
                {
                    "conditions": [{"condition": "minecraft:survives_explosion"}],
                    "entries": [
                        {
                            "type": "minecraft:item",
                            "functions": [
                                {
                                    "function": "minecraft:set_count",
                                    "condition": {
                                        "condition": "minecraft:block_state_property",
                                        "block": "ferroloom_analysis:simple_item",
                                        "properties": {"type": "double"},
                                    },
                                    "count": 2,
                                },
                                {"function": "minecraft:explosion_decay"},
                            ],
                            "name": "ferroloom_analysis:simple_item",
                        }
                    ],
                    "rolls": 1,
                }
            ],
        }
        loot_metadata = dict(metadata)
        loot_metadata["id"] = "ferroloom_analysis_loot"
        loot_metadata["entrypoints"] = {
            "main": ["dev.ferroloom.fixture.analysis.SimpleAnalysisMod"]
        }
        loot_jar = compile_jar(
            tmp / "loot-legacy",
            {
                "dev/ferroloom/fixture/analysis/SimpleAnalysisMod.java": SIMPLE_SOURCE.replace(
                    "__MARKER__", str(tmp / "loot-marker.txt")
                )
            },
            loot_metadata,
            {
                "data/ferroloom_analysis/loot_tables/blocks/simple_item.json": json.dumps(
                    legacy_loot
                )
            },
        )
        loot_analysis = analyze_jar(loot_jar)
        assert loot_analysis.verdict == "compatible", (
            loot_analysis.blockers,
            loot_analysis.partial,
        )
        assert any("legacy traducidas" in reason for reason in loot_analysis.supported), (
            loot_analysis.supported
        )

        bad_loot = {
            "type": "minecraft:block",
            "pools": [
                {
                    "conditions": [{"condition": "minecraft:unknown_loot_condition"}],
                    "entries": [{"type": "minecraft:item", "name": "minecraft:stone"}],
                    "rolls": 1,
                }
            ],
        }
        bad_loot_jar = compile_jar(
            tmp / "loot-bad",
            {
                "dev/ferroloom/fixture/analysis/SimpleAnalysisMod.java": SIMPLE_SOURCE.replace(
                    "__MARKER__", str(tmp / "bad-loot-marker.txt")
                )
            },
            loot_metadata,
            {
                "data/ferroloom_analysis/loot_table/blocks/simple_item.json": json.dumps(
                    bad_loot
                )
            },
        )
        bad_loot_analysis = analyze_jar(bad_loot_jar)
        assert bad_loot_analysis.verdict == "no compatible", (
            bad_loot_analysis.blockers,
            bad_loot_analysis.partial,
        )
        assert any(
            "unknown_loot_condition" in reason and "loot table incompatible" in reason
            for reason in bad_loot_analysis.blockers
        ), bad_loot_analysis.blockers

        # Unsupported registry: definite blocker (no compatible, exit 2).
        potion_metadata = dict(metadata)
        potion_metadata["id"] = "ferroloom_analysis_potion"
        potion_metadata["entrypoints"] = {
            "main": ["dev.ferroloom.fixture.analysis.PotionAnalysisMod"]
        }
        potion_jar = compile_jar(
            tmp / "potion",
            {"dev/ferroloom/fixture/analysis/PotionAnalysisMod.java": POTION_SOURCE},
            potion_metadata,
        )
        potion = analyze_jar(potion_jar)
        assert potion.verdict == "no compatible", (potion.blockers, potion.partial)
        assert any("BuiltInRegistries.POTION" in reason for reason in potion.blockers), potion.blockers
        result = subprocess.run(
            [sys.executable, str(ROOT / "tools" / "analyze_mod.py"), str(potion_jar)],
            text=True,
            capture_output=True,
        )
        assert result.returncode == 2, (result.returncode, result.stdout, result.stderr)
        assert "Veredicto: no compatible" in result.stdout, result.stdout

        # Custom block subclass fixture: blocker.
        unsupported = ROOT / "tests" / "fixtures" / "unsupported-block"
        classes = tmp / "unsupported-classes"
        classes.mkdir()
        cp = os.pathsep.join(str(p) for p in [*minecraft_classpath(), *fabric_api_modules(), *[Path(x) for x in classpath().split(os.pathsep) if x]])
        run(
            [
                tool("javac"),
                "-cp",
                cp,
                "-d",
                str(classes),
                *[str(p) for p in sorted((unsupported / "src").rglob("*.java"))],
            ]
        )
        shutil.copy2(unsupported / "fabric.mod.json", classes / "fabric.mod.json")
        bad_jar = tmp / "unsupported.jar"
        run([tool("jar"), "--create", "--file", str(bad_jar), "-C", str(classes), "."])
        bad = analyze_jar(bad_jar)
        assert bad.verdict == "no compatible", (bad.blockers, bad.partial)
        assert any("clase de bloque propia" in reason for reason in bad.blockers), bad.blockers


        # fabric-resource-loader-v0 is exposed and its representable resources work.
        submodule_jar = tmp / "submodule.jar"
        with zipfile.ZipFile(simple_jar) as source, zipfile.ZipFile(submodule_jar, "w") as target:
            for item in source.infolist():
                data = source.read(item.filename)
                if item.filename == "fabric.mod.json":
                    meta = json.loads(data)
                    meta["depends"]["fabric-resource-loader-v0"] = "*"
                    data = json.dumps(meta).encode()
                target.writestr(item, data)
        submodule = analyze_jar(submodule_jar)
        assert submodule.verdict == "compatible", (submodule.blockers, submodule.partial)
        assert any("fabric-resource-loader-v0" in reason for reason in submodule.supported), submodule.supported

        # Other Fabric API submodules are still not exposed by the bridge: blocker.
        other_jar = tmp / "other-submodule.jar"
        with zipfile.ZipFile(simple_jar) as source, zipfile.ZipFile(other_jar, "w") as target:
            for item in source.infolist():
                data = source.read(item.filename)
                if item.filename == "fabric.mod.json":
                    meta = json.loads(data)
                    meta["depends"]["fabric-networking-api-v1"] = "*"
                    data = json.dumps(meta).encode()
                target.writestr(item, data)
        other = analyze_jar(other_jar)
        assert other.verdict == "no compatible", (other.blockers, other.partial)
        assert any("fabric-networking-api-v1" in reason for reason in other.blockers), other.blockers

        # A behavior-neutral Item subclass (only a constructor) is accepted.
        neutral_item_source = """\
package dev.ferroloom.fixture.analysis;

import net.minecraft.world.item.Item;

public final class ExtraItem extends Item {
    public ExtraItem(Item.Properties properties) {
        super(properties);
    }
}
"""
        neutral_jar = compile_jar(
            tmp / "neutral-item",
            {
                "dev/ferroloom/fixture/analysis/SimpleAnalysisMod.java": SIMPLE_SOURCE.replace(
                    "__MARKER__", str(tmp / "neutral-marker.txt")
                ),
                "dev/ferroloom/fixture/analysis/ExtraItem.java": neutral_item_source,
            },
            metadata,
            resources,
        )
        neutral = analyze_jar(neutral_jar)
        assert neutral.verdict == "compatible", (neutral.blockers, neutral.partial)
        assert any("subclase sin comportamiento propio" in reason for reason in neutral.supported), neutral.supported

        # Any overridden non-representable Item method rejects the mod.
        bad_item_source = """\
package dev.ferroloom.fixture.analysis;

import net.minecraft.world.item.Item;
import net.minecraft.world.item.ItemStack;
import net.minecraft.world.item.crafting.RecipeType;

public final class ExtraItem extends Item {
    public ExtraItem(Item.Properties properties) {
        super(properties);
    }

    public int getBurnTime(ItemStack stack, RecipeType<?> recipeType) {
        return 120;
    }
}
"""
        bad_item_jar = compile_jar(
            tmp / "bad-item",
            {
                "dev/ferroloom/fixture/analysis/SimpleAnalysisMod.java": SIMPLE_SOURCE.replace(
                    "__MARKER__", str(tmp / "bad-item-marker.txt")
                ),
                "dev/ferroloom/fixture/analysis/ExtraItem.java": bad_item_source,
            },
            metadata,
            resources,
        )
        bad_item = analyze_jar(bad_item_jar)
        assert bad_item.verdict == "no compatible", (bad_item.blockers, bad_item.partial)
        assert any("métodos no representables" in reason and "getBurnTime" in reason for reason in bad_item.blockers), bad_item.blockers

        # A supported use override may use private/static helpers and lambda
        # bodies; only real Item hook overrides are rejected.
        helper_item_source = """\
package dev.ferroloom.fixture.analysis;

import net.minecraft.world.InteractionHand;
import net.minecraft.world.InteractionResult;
import net.minecraft.world.entity.player.Player;
import net.minecraft.world.item.Item;
import net.minecraft.world.level.Level;

public final class HelperItem extends Item {
    public HelperItem(Item.Properties properties) {
        super(properties);
    }

    @Override
    public InteractionResult use(Level level, Player player, InteractionHand hand) {
        String message = helper();
        java.util.function.Supplier<String> suffix = () -> message + staticHelper();
        return suffix.get().isEmpty() ? InteractionResult.PASS : InteractionResult.SUCCESS;
    }

    private String helper() {
        return "ok";
    }

    private static String staticHelper() {
        return "";
    }
}
"""
        helper_jar = compile_jar(
            tmp / "helper-item",
            {
                "dev/ferroloom/fixture/analysis/SimpleAnalysisMod.java": SIMPLE_SOURCE.replace(
                    "__MARKER__", str(tmp / "helper-marker.txt")
                ),
                "dev/ferroloom/fixture/analysis/HelperItem.java": helper_item_source,
            },
            metadata,
            resources,
        )
        helper_analysis = analyze_jar(helper_jar)
        assert helper_analysis.verdict == "compatible", (
            helper_analysis.blockers,
            helper_analysis.partial,
        )

        # Truncated class bodies become invalid-class blockers, not tracebacks.
        truncated_jar = tmp / "truncated-class.jar"
        raw_header = bytes.fromhex("cafebabe0000003d00010000000000000000")
        with zipfile.ZipFile(simple_jar) as source, zipfile.ZipFile(
            truncated_jar, "w"
        ) as target:
            for item in source.infolist():
                data = source.read(item.filename)
                if item.filename == "dev/ferroloom/fixture/analysis/SimpleAnalysisMod.class":
                    data = raw_header
                target.writestr(item, data)
        truncated_analysis = analyze_jar(truncated_jar)
        assert truncated_analysis.verdict == "no compatible", (
            truncated_analysis.blockers,
            truncated_analysis.partial,
        )
        assert any(
            "clase inválida" in reason and "truncated" in reason
            for reason in truncated_analysis.blockers
        ), truncated_analysis.blockers

        # Convention tags under data/c/tags are accepted; other resources in
        # the reserved c namespace are rejected clearly.
        c_tag_metadata = dict(metadata)
        c_tag_metadata["id"] = "ferroloom_analysis_ctag"
        c_tag_jar = compile_jar(
            tmp / "ctag",
            {
                "dev/ferroloom/fixture/analysis/SimpleAnalysisMod.java": SIMPLE_SOURCE.replace(
                    "__MARKER__", str(tmp / "ctag-marker.txt")
                )
            },
            c_tag_metadata,
            {
                "data/c/tags/block/fences.json": json.dumps(
                    {"replace": False, "values": ["minecraft:oak_fence"]}
                )
            },
        )
        c_tag_analysis = analyze_jar(c_tag_jar)
        assert c_tag_analysis.verdict == "compatible", (
            c_tag_analysis.blockers,
            c_tag_analysis.partial,
        )
        c_bad_metadata = dict(c_tag_metadata)
        c_bad_metadata["id"] = "ferroloom_analysis_cbad"
        c_bad_jar = compile_jar(
            tmp / "cbad",
            {
                "dev/ferroloom/fixture/analysis/SimpleAnalysisMod.java": SIMPLE_SOURCE.replace(
                    "__MARKER__", str(tmp / "cbad-marker.txt")
                )
            },
            c_bad_metadata,
            {"data/c/recipe/example.json": json.dumps({"type": "minecraft:crafting_shapeless"})},
        )
        c_bad_analysis = analyze_jar(c_bad_jar)
        assert c_bad_analysis.verdict == "no compatible", (
            c_bad_analysis.blockers,
            c_bad_analysis.partial,
        )
        assert any(
            "reservado c" in reason for reason in c_bad_analysis.blockers
        ), c_bad_analysis.blockers

        # Colliding legacy/current loot-table paths are blockers just like in
        # the generator.
        collision_metadata = dict(metadata)
        collision_metadata["id"] = "ferroloom_analysis_loot_collision"
        collision_jar = compile_jar(
            tmp / "loot-collision",
            {
                "dev/ferroloom/fixture/analysis/SimpleAnalysisMod.java": SIMPLE_SOURCE.replace(
                    "__MARKER__", str(tmp / "collision-marker.txt")
                )
            },
            collision_metadata,
            {
                "data/ferroloom_analysis/loot_table/blocks/simple.json": '{"pools":[]}',
                "data/ferroloom_analysis/loot_tables/blocks/simple.json": '{"pools":[]}',
            },
        )
        collision_analysis = analyze_jar(collision_jar)
        assert collision_analysis.verdict == "no compatible", (
            collision_analysis.blockers,
            collision_analysis.partial,
        )
        assert any(
            "collides" in reason for reason in collision_analysis.blockers
        ), collision_analysis.blockers

        # Named item_modifier references are resolved from copied data files.
        named_modifier_resources = {
            "data/ferroloom_analysis/item_modifier/double.json": json.dumps(
                {"type": "minecraft:set_count", "count": 2}
            ),
            "data/ferroloom_analysis/loot_table/blocks/simple_item.json": json.dumps(
                {
                    "type": "minecraft:block",
                    "pools": [
                        {
                            "entries": [
                                {
                                    "type": "minecraft:item",
                                    "name": "ferroloom_analysis:simple_item",
                                    "modifier": "ferroloom_analysis:double",
                                }
                            ]
                        }
                    ],
                }
            ),
        }
        named_modifier_jar = compile_jar(
            tmp / "named-modifier",
            {
                "dev/ferroloom/fixture/analysis/SimpleAnalysisMod.java": SIMPLE_SOURCE.replace(
                    "__MARKER__", str(tmp / "named-modifier-marker.txt")
                )
            },
            metadata,
            named_modifier_resources,
        )
        named_modifier_analysis = analyze_jar(named_modifier_jar)
        assert named_modifier_analysis.verdict == "compatible", (
            named_modifier_analysis.blockers,
            named_modifier_analysis.partial,
        )

        # Fabric Loader accepts literal newlines in fabric.mod.json strings; the
        # analyzer must accept the same metadata instead of rejecting it.
        newline_jar = tmp / "newline-metadata.jar"
        raw_metadata = json.dumps({**metadata, "description": "line one\nline two"}).replace(
            "\\n", "\n"
        )
        with zipfile.ZipFile(simple_jar) as source, zipfile.ZipFile(newline_jar, "w") as target:
            for item in source.infolist():
                data = source.read(item.filename)
                if item.filename == "fabric.mod.json":
                    data = raw_metadata.encode("utf-8")
                target.writestr(item, data)
        newline = analyze_jar(newline_jar)
        assert newline.verdict == "compatible", (newline.blockers, newline.partial)

        # Comment/trailing-comma JSON is still rejected, like Fabric Loader.
        for label, raw in [
            ("comment", json.dumps(metadata) + "// not json"),
            ("trailing-comma", json.dumps(metadata)[:-1] + ",}"),
        ]:
            bad_meta_jar = tmp / f"bad-metadata-{label}.jar"
            with zipfile.ZipFile(simple_jar) as source, zipfile.ZipFile(bad_meta_jar, "w") as target:
                for item in source.infolist():
                    data = source.read(item.filename)
                    if item.filename == "fabric.mod.json":
                        data = raw.encode("utf-8")
                    target.writestr(item, data)
            bad_meta = analyze_jar(bad_meta_jar)
            assert bad_meta.verdict == "no compatible", (label, bad_meta.blockers)
            assert any("fabric.mod.json inválido" in reason for reason in bad_meta.blockers), bad_meta.blockers

        # Mixin declaration: blocker; missing main class: blocker; invalid jar: error.
        mixin_jar = tmp / "mixin.jar"
        with zipfile.ZipFile(simple_jar) as source, zipfile.ZipFile(mixin_jar, "w") as target:
            for item in source.infolist():
                data = source.read(item.filename)
                if item.filename == "fabric.mod.json":
                    meta = json.loads(data)
                    meta["mixins"] = ["fixture.mixins.json"]
                    data = json.dumps(meta).encode()
                target.writestr(item, data)
            target.writestr("fixture.mixins.json", json.dumps({"mixins": ["DummyMixin"]}))
        mixed = analyze_jar(mixin_jar)
        assert mixed.verdict == "no compatible", (mixed.blockers, mixed.partial)
        assert any("Mixin" in reason for reason in mixed.blockers), mixed.blockers

        broken = tmp / "broken.jar"
        broken.write_bytes(b"not a zip")
        try:
            analyze_jar(broken)
        except AnalysisError:
            pass
        else:
            raise AssertionError("broken jar should raise AnalysisError")

    print("Mod analysis test passed.")


if __name__ == "__main__":
    main()
