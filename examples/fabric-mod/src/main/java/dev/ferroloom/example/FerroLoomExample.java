package dev.ferroloom.example;

import net.fabricmc.api.ModInitializer;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

/** Minimal Fabric mod used to validate the FerroLoom bridge end to end. */
public final class FerroLoomExample implements ModInitializer {
    private static final Logger LOGGER = LoggerFactory.getLogger("ferroloom-example");

    @Override
    public void onInitialize() {
        LOGGER.info("FerroLoom example mod initialized (onInitialize)");
    }
}
