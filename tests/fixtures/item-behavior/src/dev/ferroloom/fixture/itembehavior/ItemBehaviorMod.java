package dev.ferroloom.fixture.itembehavior;

import net.fabricmc.api.ModInitializer;

import net.minecraft.core.BlockPos;
import net.minecraft.core.Registry;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.core.registries.Registries;
import net.minecraft.network.chat.Component;
import net.minecraft.resources.Identifier;
import net.minecraft.resources.ResourceKey;
import net.minecraft.world.InteractionHand;
import net.minecraft.world.InteractionResult;
import net.minecraft.world.entity.player.Player;
import net.minecraft.world.item.Item;
import net.minecraft.world.level.Level;

/** Fixture with custom Item.use overrides, including unsupported context accesses. */
public final class ItemBehaviorMod implements ModInitializer {
    private static final String MOD_ID = "ferroloom_itemtest";

    private static final ResourceKey<Item> PLAIN_KEY = key("plain_ruby");
    private static final Item PLAIN = new Item(new Item.Properties().setId(PLAIN_KEY));

    private static final ResourceKey<Item> WAND_KEY = key("ruby_wand");
    private static final Item WAND = new WandItem(new Item.Properties().setId(WAND_KEY));

    private static final ResourceKey<Item> BAD_WORLD_KEY = key("bad_world_wand");
    private static final Item BAD_WORLD = new BadWorldItem(
            new Item.Properties().setId(BAD_WORLD_KEY));

    private static final ResourceKey<Item> BAD_PLAYER_KEY = key("bad_player_wand");
    private static final Item BAD_PLAYER = new BadPlayerItem(
            new Item.Properties().setId(BAD_PLAYER_KEY));

    private static ResourceKey<Item> key(String path) {
        return ResourceKey.create(Registries.ITEM, Identifier.fromNamespaceAndPath(MOD_ID, path));
    }

    public static final class WandItem extends Item {
        WandItem(Item.Properties properties) {
            super(properties);
        }

        @Override
        public InteractionResult use(Level level, Player player, InteractionHand hand) {
            if (level.isClientSide()) {
                return InteractionResult.PASS;
            }
            String handName = hand == InteractionHand.MAIN_HAND ? "main" : "off";
            player.sendSystemMessage(Component.literal(
                    "Ruby wand (" + handName + ") used by "
                            + player.getScoreboardName() + " " + player.getUUID()));
            return InteractionResult.SUCCESS;
        }
    }

    public static final class BadWorldItem extends Item {
        BadWorldItem(Item.Properties properties) {
            super(properties);
        }

        @Override
        public InteractionResult use(Level level, Player player, InteractionHand hand) {
            level.getBlockState(BlockPos.ZERO);
            return InteractionResult.SUCCESS;
        }
    }

    public static final class BadPlayerItem extends Item {
        BadPlayerItem(Item.Properties properties) {
            super(properties);
        }

        @Override
        public InteractionResult use(Level level, Player player, InteractionHand hand) {
            player.getInventory();
            return InteractionResult.SUCCESS;
        }
    }

    @Override
    public void onInitialize() {
        Registry.register(BuiltInRegistries.ITEM, PLAIN_KEY, PLAIN);
        Registry.register(BuiltInRegistries.ITEM, WAND_KEY, WAND);
        Registry.register(BuiltInRegistries.ITEM, BAD_WORLD_KEY, BAD_WORLD);
        Registry.register(BuiltInRegistries.ITEM, BAD_PLAYER_KEY, BAD_PLAYER);
    }
}
