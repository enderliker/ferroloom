package dev.ferroloom.fixture.vanilla;

import net.fabricmc.api.ModInitializer;

import net.minecraft.core.Registry;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.core.registries.Registries;
import net.minecraft.resources.Identifier;
import net.minecraft.resources.ResourceKey;
import net.minecraft.world.item.BlockItem;
import net.minecraft.world.item.Item;
import net.minecraft.world.item.Rarity;
import net.minecraft.world.level.block.Blocks;

/** Fixture: a plain item that places a vanilla block (like unobtainable blocks mods). */
public final class VanillaBlockItemMod implements ModInitializer {
    @Override
    public void onInitialize() {
        ResourceKey<Item> key = ResourceKey.create(
                Registries.ITEM,
                Identifier.fromNamespaceAndPath("ferroloom_vanilla_item", "nether_portal"));
        Item item = new BlockItem(
                Blocks.NETHER_PORTAL,
                new Item.Properties().setId(key).rarity(Rarity.EPIC));
        Registry.register(BuiltInRegistries.ITEM, key, item);
    }
}
