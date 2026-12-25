package dev.ferroloom.bridge;

import java.util.UUID;

/** Validated player context attached to a command request. */
public final class CommandPlayerContext {
    public final UUID uuid;
    public final String name;
    public final int permissionLevel;
    public final Integer playTimeTicks;

    public CommandPlayerContext(
            UUID uuid, String name, int permissionLevel, Integer playTimeTicks) {
        this.uuid = uuid;
        this.name = name;
        this.permissionLevel = permissionLevel;
        this.playTimeTicks = playTimeTicks;
    }
}
