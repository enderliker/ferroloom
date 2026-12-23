package dev.ferroloom.fixture.throwing;

import net.fabricmc.api.ModInitializer;

/** Throws from onInitialize to test entrypoint error reporting. */
public final class ThrowingMod implements ModInitializer {
    @Override
    public void onInitialize() {
        throw new IllegalStateException("boom from throwing mod");
    }
}
