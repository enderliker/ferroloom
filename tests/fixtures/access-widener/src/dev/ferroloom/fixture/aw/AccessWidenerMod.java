package dev.ferroloom.fixture.aw;

import net.fabricmc.api.ModInitializer;
import net.minecraft.resources.ResourceKey;
import net.minecraft.world.entity.player.Inventory;
import net.minecraft.world.flag.FeatureFlags;
import net.minecraft.world.inventory.AbstractContainerMenu;
import net.minecraft.world.inventory.MenuType;
import net.minecraft.world.item.CreativeModeTab;
import net.minecraft.world.item.CreativeModeTabs;

/**
 * Fixture: direct bytecode access to a field widened by this mod's access widener
 * and to a class/constructor widened by Fabric API's menu class tweaker.
 */
public final class AccessWidenerMod implements ModInitializer {
    @Override
    public void onInitialize() {
        ResourceKey<CreativeModeTab> tab = CreativeModeTabs.FOOD_AND_DRINKS;
        Object comparator = CreativeModeTabs.PAINTING_COMPARATOR;
        MenuType<AbstractContainerMenu> menu = new MenuType<>(
                (MenuType.MenuSupplier<AbstractContainerMenu>) AccessWidenerMod::createMenu,
                FeatureFlags.VANILLA_SET);
        if (tab == null || comparator == null || menu == null) {
            throw new IllegalStateException("widened members returned null");
        }
        System.err.println("FERROLOOM_ACCESS_WIDENER_OK " + tab.identifier());
    }

    private static AbstractContainerMenu createMenu(int id, Inventory inventory) {
        return null;
    }
}
