package dev.ferroloom.fixture.itembehavior;

import net.fabricmc.api.ModInitializer;

import net.minecraft.core.BlockPos;
import net.minecraft.core.Registry;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.core.registries.Registries;
import net.minecraft.network.chat.Component;
import net.minecraft.resources.Identifier;
import net.minecraft.resources.ResourceKey;
import net.minecraft.util.Prediction;
import net.minecraft.world.InteractionHand;
import net.minecraft.world.InteractionResult;
import net.minecraft.world.entity.player.Player;
import net.minecraft.world.item.Item;
import net.minecraft.world.item.ItemStack;
import net.minecraft.world.level.Level;
import net.minecraft.world.level.block.Blocks;

/** Fixture with custom Item.use overrides, including unsupported context accesses. */
public final class ItemBehaviorMod implements ModInitializer {
    private static final String MOD_ID = "ferroloom_itemtest";

    private static final ResourceKey<Item> PLAIN_KEY = key("plain_ruby");
    private static final Item PLAIN = new Item(new Item.Properties().setId(PLAIN_KEY));

    private static final ResourceKey<Item> GIVE_KEY = key("give_item");
    private static final Item GIVE = new Item(new Item.Properties().setId(GIVE_KEY));

    private static final ResourceKey<Item> CONSUME_KEY = key("consume_item");
    private static final Item CONSUME = new Item(new Item.Properties().setId(CONSUME_KEY));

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
            player.getInventory().placeItemBackInInventory(
                    new ItemStack(GIVE, 2), Prediction.SERVER_ONLY);
            player.getInventory().removeItem(new ItemStack(CONSUME, 1));
            level.setBlock(
                    player.blockPosition().offset(1, 0, 0),
                    Blocks.GOLD_BLOCK.defaultBlockState(),
                    3);
            player.getCooldowns().addCooldown(new ItemStack(this), 40);
            java.util.function.Supplier<String> message =
                    () -> formatMessage(handName, player);
            player.sendSystemMessage(Component.literal(message.get()));
            return InteractionResult.SUCCESS;
        }

        private String formatMessage(String handName, Player player) {
            return "Ruby wand (" + handName + ") used by "
                    + player.getScoreboardName() + " " + player.getUUID();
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
            player.getInventory().getItem(0);
            return InteractionResult.SUCCESS;
        }
    }

    @Override
    public void onInitialize() {
        Registry.register(BuiltInRegistries.ITEM, PLAIN_KEY, PLAIN);
        Registry.register(BuiltInRegistries.ITEM, GIVE_KEY, GIVE);
        Registry.register(BuiltInRegistries.ITEM, CONSUME_KEY, CONSUME);
        Registry.register(BuiltInRegistries.ITEM, WAND_KEY, WAND);
        Registry.register(BuiltInRegistries.ITEM, BAD_WORLD_KEY, BAD_WORLD);
        Registry.register(BuiltInRegistries.ITEM, BAD_PLAYER_KEY, BAD_PLAYER);
    }
}
