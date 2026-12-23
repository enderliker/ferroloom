package dev.ferroloom.api;

import dev.ferroloom.api.internal.Registry;

/** Minimal player-event API exposed to Fabric mods running in the FerroLoom bridge. */
public final class FerroLoomEvents {
    private FerroLoomEvents() {
    }

    /** Registers a join handler during {@code onInitialize()}, before bridge ready. */
    public static void onPlayerJoin(PlayerEventHandler handler) {
        Registry.registerPlayerEvent(PlayerEvent.Kind.JOIN, handler);
    }

    /** Registers a leave handler during {@code onInitialize()}, before bridge ready. */
    public static void onPlayerLeave(PlayerEventHandler handler) {
        Registry.registerPlayerEvent(PlayerEvent.Kind.LEAVE, handler);
    }
}
