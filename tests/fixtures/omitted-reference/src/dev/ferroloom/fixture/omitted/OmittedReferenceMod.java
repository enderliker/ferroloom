package dev.ferroloom.fixture.omitted;

import net.fabricmc.api.ModInitializer;
import net.fabricmc.fabric.api.creativetab.v1.CreativeModeTabEvents;
import net.minecraft.core.Registry;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.core.registries.Registries;
import net.minecraft.resources.Identifier;
import net.minecraft.resources.ResourceKey;
import net.minecraft.world.item.BlockItem;
import net.minecraft.world.item.CreativeModeTab;
import net.minecraft.world.item.Item;
import net.minecraft.world.level.block.Block;
import net.minecraft.world.level.block.sounds.BlockSoundSets;
import net.minecraft.world.level.block.state.BlockBehaviour;
import net.minecraft.world.level.material.MapColor;

/**
 * Fixture: registers one representable simple block and, when the broken.mode
 * resource is present, one custom block that the generator omits.
 */
public final class OmittedReferenceMod implements ModInitializer {
    public static final String MOD_ID = "ferroloom_omitted";

    private static ResourceKey<Block> blockKey(String path) {
        return ResourceKey.create(
                Registries.BLOCK, Identifier.fromNamespaceAndPath(MOD_ID, path));
    }

    private static ResourceKey<Item> itemKey(String path) {
        return ResourceKey.create(
                Registries.ITEM, Identifier.fromNamespaceAndPath(MOD_ID, path));
    }

    private static final ResourceKey<CreativeModeTab> BUILDING_BLOCKS = ResourceKey.create(
            Registries.CREATIVE_MODE_TAB,
            Identifier.fromNamespaceAndPath("minecraft", "building_blocks"));

    private static final class CustomBlock extends Block {
        CustomBlock(BlockBehaviour.Properties properties) {
            super(properties);
        }
    }

    private static Item registerSimpleBlock() {
        ResourceKey<Block> blockKey = blockKey("simple_block");
        Block block = Registry.register(
                BuiltInRegistries.BLOCK,
                blockKey,
                new Block(BlockBehaviour.Properties.of()
                        .setId(blockKey)
                        .strength(2.0F)
                        .mapColor(MapColor.STONE)
                        .sound(BlockSoundSets.STONE)));
        ResourceKey<Item> itemKey = itemKey("simple_block");
        return Registry.register(
                BuiltInRegistries.ITEM,
                itemKey,
                new BlockItem(block, new Item.Properties()
                        .setId(itemKey)
                        .useBlockDescriptionPrefix()));
    }

    private static Item registerOmittedBlock() {
        ResourceKey<Block> blockKey = blockKey("custom_block");
        Block block = Registry.register(
                BuiltInRegistries.BLOCK,
                blockKey,
                new CustomBlock(BlockBehaviour.Properties.of()
                        .setId(blockKey)
                        .strength(2.0F)
                        .mapColor(MapColor.STONE)
                        .sound(BlockSoundSets.STONE)));
        ResourceKey<Item> itemKey = itemKey("custom_block");
        return Registry.register(
                BuiltInRegistries.ITEM,
                itemKey,
                new BlockItem(block, new Item.Properties()
                        .setId(itemKey)
                        .useBlockDescriptionPrefix()));
    }

    @Override
    public void onInitialize() {
        Item simpleItem = registerSimpleBlock();
        CreativeModeTabEvents.modifyOutputEvent(BUILDING_BLOCKS)
                .register(output -> output.accept(simpleItem));
        if (OmittedReferenceMod.class.getResource("/broken.mode") != null) {
            Item omittedItem = registerOmittedBlock();
            CreativeModeTabEvents.modifyOutputEvent(BUILDING_BLOCKS)
                    .register(output -> output.accept(omittedItem));
        }
    }
}
