package dev.ferroloom.fixture.registrykinds;

import net.fabricmc.api.ModInitializer;
import net.minecraft.core.Holder;
import net.minecraft.core.Registry;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.core.registries.Registries;
import net.minecraft.resources.Identifier;
import net.minecraft.resources.ResourceKey;
import net.minecraft.world.effect.MobEffectInstance;
import net.minecraft.world.effect.MobEffects;
import net.minecraft.world.flag.FeatureFlags;
import net.minecraft.world.inventory.AbstractContainerMenu;
import net.minecraft.world.inventory.MenuType;
import net.minecraft.world.item.BlockItem;
import net.minecraft.world.item.Item;
import net.minecraft.world.item.alchemy.Potion;
import net.minecraft.world.level.block.Block;
import net.minecraft.world.level.block.sounds.BlockSoundSets;
import net.minecraft.world.level.block.state.BlockBehaviour;
import net.minecraft.world.level.material.MapColor;

/** Fixture: registers items/blocks plus a non-intrusive potion and menu. */
public final class RegistryKindsMod implements ModInitializer {
    public static final String MOD_ID = "ferroloom_regtest";

    private static Identifier id(String path) {
        return Identifier.fromNamespaceAndPath(MOD_ID, path);
    }

    @Override
    public void onInitialize() {
        ResourceKey<Item> itemKey = ResourceKey.create(Registries.ITEM, id("reg_item"));
        Registry.register(
                BuiltInRegistries.ITEM,
                itemKey,
                new Item(new Item.Properties().setId(itemKey)));

        ResourceKey<Block> blockKey = ResourceKey.create(Registries.BLOCK, id("reg_block"));
        Block block = Registry.register(
                BuiltInRegistries.BLOCK,
                blockKey,
                new Block(BlockBehaviour.Properties.of()
                        .setId(blockKey)
                        .strength(2.0F)
                        .mapColor(MapColor.STONE)
                        .sound(BlockSoundSets.STONE)));
        ResourceKey<Item> blockItemKey = ResourceKey.create(Registries.ITEM, id("reg_block"));
        Registry.register(
                BuiltInRegistries.ITEM,
                blockItemKey,
                new BlockItem(block, new Item.Properties()
                        .setId(blockItemKey)
                        .useBlockDescriptionPrefix()));

        Holder.Reference<Potion> potion = Registry.registerForHolder(
                BuiltInRegistries.POTION,
                id("reg_potion"),
                new Potion("reg_potion", new MobEffectInstance(MobEffects.HEALTH_BOOST, 200, 0)));

        Identifier menuId = id("reg_menu");
        MenuType<AbstractContainerMenu> menu = Registry.register(
                BuiltInRegistries.MENU,
                menuId,
                new MenuType<>((id, inventory) -> null, FeatureFlags.VANILLA_SET));

        System.err.println("FERROLOOM_REGISTRY_OK "
                + itemKey.identifier()
                + " " + blockKey.identifier()
                + " " + potion.key().identifier()
                + " " + menuId
                + " " + (menu != null));
    }
}
