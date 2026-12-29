package dev.ferroloom.fixture.variants;

import net.fabricmc.api.ModInitializer;

import net.minecraft.core.Registry;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.core.registries.Registries;
import net.minecraft.resources.Identifier;
import net.minecraft.resources.ResourceKey;
import net.minecraft.world.item.BlockItem;
import net.minecraft.world.item.Item;
import net.minecraft.world.level.block.Blocks;
import net.minecraft.world.level.block.DoorBlock;
import net.minecraft.world.level.block.FenceBlock;
import net.minecraft.world.level.block.FenceGateBlock;
import net.minecraft.world.level.block.SlabBlock;
import net.minecraft.world.level.block.StairBlock;
import net.minecraft.world.level.block.WallBlock;
import net.minecraft.world.level.block.state.BlockBehaviour;
import net.minecraft.world.level.block.sounds.BlockSoundSets;
import net.minecraft.world.level.block.state.BlockState;
import net.minecraft.world.level.block.state.properties.BlockSetType;
import net.minecraft.world.level.block.state.properties.WoodType;
import net.minecraft.world.level.material.MapColor;

/** Fixture using only vanilla block variant classes (plus behavior-neutral subclasses). */
public final class BlockVariantsMod implements ModInitializer {
    public static final String MOD_ID = "ferroloom_variants";

    /** DoorBlock has a protected constructor, so mods normally need a constructor-only subclass. */
    public static final class TestDoor extends DoorBlock {
        public TestDoor(BlockSetType type, BlockBehaviour.Properties properties) {
            super(type, properties);
        }
    }

    /** StairBlock also has a protected constructor; this subclass adds no behavior. */
    public static final class TestStairs extends StairBlock {
        public TestStairs(BlockState baseState, BlockBehaviour.Properties properties) {
            super(baseState, properties);
        }
    }

    private static ResourceKey<net.minecraft.world.level.block.Block> blockKey(String path) {
        return ResourceKey.create(
                Registries.BLOCK, Identifier.fromNamespaceAndPath(MOD_ID, path));
    }

    private static ResourceKey<Item> itemKey(String path) {
        return ResourceKey.create(
                Registries.ITEM, Identifier.fromNamespaceAndPath(MOD_ID, path));
    }

    private static BlockBehaviour.Properties properties(
            ResourceKey<net.minecraft.world.level.block.Block> key, boolean forceSolidOn) {
        BlockBehaviour.Properties properties = BlockBehaviour.Properties.of()
                .setId(key)
                .strength(2.0F)
                .sound(BlockSoundSets.WOOD)
                .mapColor(MapColor.WOOD)
                .noOcclusion();
        return forceSolidOn ? properties.forceSolidOn() : properties;
    }

    private static BlockBehaviour.Properties properties(
            ResourceKey<net.minecraft.world.level.block.Block> key) {
        return properties(key, false);
    }

    private static void register(String path, net.minecraft.world.level.block.Block block) {
        ResourceKey<net.minecraft.world.level.block.Block> key = blockKey(path);
        Registry.register(BuiltInRegistries.BLOCK, key, block);
        ResourceKey<Item> itemKey = itemKey(path);
        Registry.register(
                BuiltInRegistries.ITEM,
                itemKey,
                new BlockItem(block, new Item.Properties().setId(itemKey).useBlockDescriptionPrefix()));
    }

    @Override
    public void onInitialize() {
        ResourceKey<net.minecraft.world.level.block.Block> doorKey = blockKey("test_door");
        register("test_door", new TestDoor(BlockSetType.DEFAULT_WOOD, properties(doorKey)));

        ResourceKey<net.minecraft.world.level.block.Block> fenceKey = blockKey("test_fence");
        register("test_fence", new FenceBlock(properties(fenceKey, true)));

        ResourceKey<net.minecraft.world.level.block.Block> gateKey = blockKey("test_fence_gate");
        register("test_fence_gate", new FenceGateBlock(WoodType.OAK, properties(gateKey, true)));

        ResourceKey<net.minecraft.world.level.block.Block> stairsKey = blockKey("test_stairs");
        register("test_stairs", new TestStairs(
                Blocks.OAK_PLANKS.defaultBlockState(), properties(stairsKey)));

        ResourceKey<net.minecraft.world.level.block.Block> slabKey = blockKey("test_slab");
        register("test_slab", new SlabBlock(properties(slabKey)));

        ResourceKey<net.minecraft.world.level.block.Block> wallKey = blockKey("test_wall");
        register("test_wall", new WallBlock(properties(wallKey, true)));
    }
}
