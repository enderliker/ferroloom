package dev.ferroloom.api;

import dev.ferroloom.api.internal.Registry;

/** Minimal command API exposed to Fabric mods running in the FerroLoom bridge. */
public final class FerroLoomCommands {
    private FerroLoomCommands() {
    }

    /**
     * Registers a handler for a command path such as {@code "floom hello"}. Must be
     * called from the mod's {@code onInitialize()}, before the bridge reports ready.
     */
    public static void register(String command, CommandHandler handler) {
        Registry.register(command, handler);
    }
}
