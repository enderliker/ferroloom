package dev.ferroloom.api;

import java.util.UUID;

/** Immutable player join/leave event delivered to Java mod handlers. */
public final class PlayerEvent {
    /** Kind of player lifecycle event. */
    public enum Kind {
        JOIN,
        LEAVE
    }

    private final long id;
    private final Kind kind;
    private final long playerSessionId;
    private final UUID playerUuid;
    private final String playerName;

    public PlayerEvent(long id, Kind kind, long playerSessionId, UUID playerUuid, String playerName) {
        this.id = id;
        this.kind = kind;
        this.playerSessionId = playerSessionId;
        this.playerUuid = playerUuid;
        this.playerName = playerName;
    }

    /** Correlation id assigned by the native mod; never reused across worlds. */
    public long id() {
        return id;
    }

    /** Whether the player joined or left. */
    public Kind kind() {
        return kind;
    }

    /**
     * Session id assigned to this player entry by the native mod. A new join gets a new
     * id; late responses for an older session are discarded even for the same UUID.
     */
    public long playerSessionId() {
        return playerSessionId;
    }

    /** Player UUID. */
    public UUID playerUuid() {
        return playerUuid;
    }

    /** Player account name. */
    public String playerName() {
        return playerName;
    }
}
