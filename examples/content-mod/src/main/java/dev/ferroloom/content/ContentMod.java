package dev.ferroloom.content;

import net.fabricmc.api.ModInitializer;
import net.fabricmc.fabric.api.creativetab.v1.CreativeModeTabEvents;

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
import net.minecraft.world.item.BlockItem;
import net.minecraft.world.item.Item;
import net.minecraft.world.item.ItemStack;
import net.minecraft.world.level.Level;
import net.minecraft.world.level.block.Block;
import net.minecraft.world.level.block.sounds.BlockSoundSets;
import net.minecraft.world.level.block.state.BlockBehaviour;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

/** Content experiment: one item and a simple ruby ore block through Minecraft/Fabric APIs. */
public final class ContentMod implements ModInitializer {
    public static final String MOD_ID = "ferroloom_content";
    private static final Logger LOGGER = LoggerFactory.getLogger("ferroloom-content");
    public static final ResourceKey<Item> RUBY_KEY = ResourceKey.create(
            Registries.ITEM, Identifier.fromNamespaceAndPath(MOD_ID, "ruby"));
    public static final Item RUBY = new Item(new Item.Properties().setId(RUBY_KEY));
    public static final ResourceKey<Item> RUBY_WAND_KEY = ResourceKey.create(
            Registries.ITEM, Identifier.fromNamespaceAndPath(MOD_ID, "ruby_wand"));
    public static final Item RUBY_WAND = new RubyWandItem(
            new Item.Properties().setId(RUBY_WAND_KEY));

    public static final class RubyWandItem extends Item {
        RubyWandItem(Item.Properties properties) {
            super(properties);
        }

        @Override
        public InteractionResult use(Level level, Player player, InteractionHand hand) {
            if (level.isClientSide()) {
                return InteractionResult.SUCCESS;
            }
            player.getInventory().placeItemBackInInventory(
                    new ItemStack(RUBY, 1), Prediction.SERVER_ONLY);
            BlockPos target = player.blockPosition().above();
            level.setBlock(target, RUBY_ORE.defaultBlockState(), 3);
            player.getCooldowns().addCooldown(new ItemStack(this), 40);
            player.sendSystemMessage(Component.literal(
                    "La varita de rubí brilla para " + player.getScoreboardName()));
            return InteractionResult.SUCCESS;
        }
    }
    public static final ResourceKey<Block> RUBY_ORE_BLOCK_KEY = ResourceKey.create(
            Registries.BLOCK, Identifier.fromNamespaceAndPath(MOD_ID, "ruby_ore"));
    public static final Block RUBY_ORE = new Block(
            BlockBehaviour.Properties.of()
                    .setId(RUBY_ORE_BLOCK_KEY)
                    .strength(3.0F, 3.0F)
                    .requiresCorrectToolForDrops()
                    .sound(BlockSoundSets.STONE));
    public static final ResourceKey<Item> RUBY_ORE_ITEM_KEY = ResourceKey.create(
            Registries.ITEM, Identifier.fromNamespaceAndPath(MOD_ID, "ruby_ore"));
    public static final Item RUBY_ORE_ITEM = new BlockItem(
            RUBY_ORE,
            new Item.Properties().setId(RUBY_ORE_ITEM_KEY).useBlockDescriptionPrefix());

    @Override
    public void onInitialize() {
        Registry.register(BuiltInRegistries.ITEM, RUBY_KEY, RUBY);
        Registry.register(BuiltInRegistries.ITEM, RUBY_WAND_KEY, RUBY_WAND);
        Registry.register(BuiltInRegistries.BLOCK, RUBY_ORE_BLOCK_KEY, RUBY_ORE);
        Registry.register(BuiltInRegistries.ITEM, RUBY_ORE_ITEM_KEY, RUBY_ORE_ITEM);
        ResourceKey<net.minecraft.world.item.CreativeModeTab> ingredientsKey =
                ResourceKey.create(
                        Registries.CREATIVE_MODE_TAB,
                        Identifier.fromNamespaceAndPath("minecraft", "ingredients"));
        CreativeModeTabEvents.modifyOutputEvent(ingredientsKey)
                .register(output -> {
                    output.accept(RUBY);
                    output.accept(RUBY_WAND);
                    output.accept(RUBY_ORE_ITEM);
                });
        LOGGER.info(
                "Content mod initialized: registered {}, {} and {}",
                RUBY_KEY.identifier(),
                RUBY_WAND_KEY.identifier(),
                RUBY_ORE_BLOCK_KEY.identifier());
    }
}
