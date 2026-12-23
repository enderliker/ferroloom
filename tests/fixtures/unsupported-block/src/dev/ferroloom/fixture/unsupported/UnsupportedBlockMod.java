package dev.ferroloom.fixture.unsupported;

import net.fabricmc.api.ModInitializer;

import net.minecraft.core.Registry;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.core.registries.Registries;
import net.minecraft.resources.Identifier;
import net.minecraft.resources.ResourceKey;
import net.minecraft.world.level.block.Block;
import net.minecraft.world.level.block.state.BlockBehaviour;

/** Fixture: a block subclass that the content bridge must refuse with a warning. */
public final class UnsupportedBlockMod implements ModInitializer {
    public static final String MOD_ID = "ferroloom_unsupported";
    public static final ResourceKey<Block> CUSTOM_KEY = ResourceKey.create(
            Registries.BLOCK, Identifier.fromNamespaceAndPath(MOD_ID, "custom_block"));

    private static final class CustomBlock extends Block {
        CustomBlock(BlockBehaviour.Properties properties) {
            super(properties);
        }
    }

    @Override
    public void onInitialize() {
        Registry.register(
                BuiltInRegistries.BLOCK,
                CUSTOM_KEY,
                new CustomBlock(BlockBehaviour.Properties.of()
                        .setId(CUSTOM_KEY)
                        .strength(2.0F)));
    }
}
