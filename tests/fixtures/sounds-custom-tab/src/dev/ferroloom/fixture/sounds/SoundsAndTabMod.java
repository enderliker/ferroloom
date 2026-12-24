package dev.ferroloom.fixture.sounds;

import net.fabricmc.api.ModInitializer;
import net.fabricmc.fabric.api.creativetab.v1.FabricCreativeModeTab;

import net.minecraft.core.Registry;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.core.registries.Registries;
import net.minecraft.network.chat.Component;
import net.minecraft.resources.Identifier;
import net.minecraft.resources.ResourceKey;
import net.minecraft.world.item.BlockItem;
import net.minecraft.world.item.CreativeModeTab;
import net.minecraft.world.item.Item;
import net.minecraft.world.item.ItemStack;
import net.minecraft.world.level.block.Block;
import net.minecraft.world.level.block.Blocks;
import net.minecraft.world.level.block.state.BlockBehaviour;

import java.util.ArrayList;
import java.util.List;

/** Fixture: blocks using the newer block sounds and a mod-registered creative tab. */
public final class SoundsAndTabMod implements ModInitializer {
    public static final String MOD_ID = "ferroloom_sounds";

    private static ResourceKey<Block> blockKey(String path) {
        return ResourceKey.create(
                Registries.BLOCK, Identifier.fromNamespaceAndPath(MOD_ID, path));
    }

    private static ResourceKey<Item> itemKey(String path) {
        return ResourceKey.create(
                Registries.ITEM, Identifier.fromNamespaceAndPath(MOD_ID, path));
    }

    private static Item registerFrom(String path, Block source) {
        ResourceKey<Block> key = blockKey(path);
        Block block = Registry.register(
                BuiltInRegistries.BLOCK,
                key,
                new Block(BlockBehaviour.Properties.ofFullCopy(source).setId(key)));
        ResourceKey<Item> itemKey = itemKey(path);
        return Registry.register(
                BuiltInRegistries.ITEM,
                itemKey,
                new BlockItem(block, new Item.Properties().setId(itemKey)));
    }

    @Override
    public void onInitialize() {
        List<Item> items = new ArrayList<>();
        items.add(registerFrom("cherry_block", Blocks.CHERRY_PLANKS));
        items.add(registerFrom("bamboo_block", Blocks.BAMBOO_PLANKS));
        items.add(registerFrom("nether_block", Blocks.CRIMSON_PLANKS));
        items.add(registerFrom("netherite_block", Blocks.NETHERITE_BLOCK));
        items.add(registerFrom("resin_block", Blocks.RESIN_BLOCK));
        items.add(registerFrom("resin_bricks", Blocks.RESIN_BRICKS));

        CreativeModeTab tab = FabricCreativeModeTab.builder()
                .title(Component.translatable("itemGroup.ferroloom_sounds"))
                .icon(() -> new ItemStack(items.get(0)))
                .displayItems((parameters, output) -> items.forEach(output::accept))
                .build();
        ResourceKey<CreativeModeTab> tabKey = ResourceKey.create(
                Registries.CREATIVE_MODE_TAB,
                Identifier.fromNamespaceAndPath(MOD_ID, "custom_tab"));
        Registry.register(BuiltInRegistries.CREATIVE_MODE_TAB, tabKey, tab);
    }
}
