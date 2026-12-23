package dev.ferroloom.content;

import net.fabricmc.api.ModInitializer;
import net.fabricmc.fabric.api.creativetab.v1.CreativeModeTabEvents;

import net.minecraft.core.Registry;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.core.registries.Registries;
import net.minecraft.resources.Identifier;
import net.minecraft.resources.ResourceKey;
import net.minecraft.world.item.Item;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

/** Content experiment: one item registered through Minecraft/Fabric APIs. */
public final class ContentMod implements ModInitializer {
    public static final String MOD_ID = "ferroloom_content";
    private static final Logger LOGGER = LoggerFactory.getLogger("ferroloom-content");
    public static final ResourceKey<Item> RUBY_KEY = ResourceKey.create(
            Registries.ITEM, Identifier.fromNamespaceAndPath(MOD_ID, "ruby"));
    public static final Item RUBY = new Item(new Item.Properties().setId(RUBY_KEY));

    @Override
    public void onInitialize() {
        Registry.register(BuiltInRegistries.ITEM, RUBY_KEY, RUBY);
        ResourceKey<net.minecraft.world.item.CreativeModeTab> ingredientsKey =
                ResourceKey.create(
                        Registries.CREATIVE_MODE_TAB,
                        Identifier.fromNamespaceAndPath("minecraft", "ingredients"));
        CreativeModeTabEvents.modifyOutputEvent(ingredientsKey)
                .register(output -> output.accept(RUBY));
        LOGGER.info("Content mod initialized: registered {}", RUBY_KEY.identifier());
    }
}
