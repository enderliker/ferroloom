package dev.ferroloom.api.internal;

import dev.ferroloom.api.CommandHandler;
import dev.ferroloom.api.PlayerEvent;
import dev.ferroloom.api.PlayerEventHandler;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.EnumMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.regex.Pattern;

/** Bridge-owned registry behind the public command/event APIs; frozen before ready. */
public final class Registry {
    public static final int MAX_COMMAND_BYTES = 128;
    private static final Pattern COMMAND_PATH = Pattern.compile("[a-z0-9_-]+( [a-z0-9_-]+)*");

    private static final Map<String, CommandHandler> HANDLERS = new LinkedHashMap<>();
    private static final Map<PlayerEvent.Kind, List<PlayerEventHandler>> EVENT_HANDLERS =
            new EnumMap<>(PlayerEvent.Kind.class);
    private static boolean frozen;

    static {
        EVENT_HANDLERS.put(PlayerEvent.Kind.JOIN, new ArrayList<>());
        EVENT_HANDLERS.put(PlayerEvent.Kind.LEAVE, new ArrayList<>());
    }

    private Registry() {
    }

    public static synchronized void register(String command, CommandHandler handler) {
        requireUnfrozen("Commands");
        if (handler == null) {
            throw new NullPointerException("handler");
        }
        validateCommand(command);
        if (HANDLERS.containsKey(command)) {
            throw new IllegalArgumentException("Command already registered: " + command);
        }
        HANDLERS.put(command, handler);
    }

    public static synchronized void registerPlayerEvent(PlayerEvent.Kind kind, PlayerEventHandler handler) {
        requireUnfrozen("Player events");
        if (kind == null) {
            throw new NullPointerException("kind");
        }
        if (handler == null) {
            throw new NullPointerException("handler");
        }
        if (EVENT_HANDLERS.get(kind).contains(handler)) {
            throw new IllegalArgumentException("Player event handler already registered for " + kind);
        }
        EVENT_HANDLERS.get(kind).add(handler);
    }

    private static void requireUnfrozen(String what) {
        if (frozen) {
            throw new IllegalStateException(
                    what + " must be registered during onInitialize, before bridge ready");
        }
    }

    public static void validateCommand(String command) {
        if (command == null || command.isEmpty()) {
            throw new IllegalArgumentException("Command path is required");
        }
        if (command.getBytes(StandardCharsets.UTF_8).length > MAX_COMMAND_BYTES) {
            throw new IllegalArgumentException("Command path is too long");
        }
        if (!COMMAND_PATH.matcher(command).matches()) {
            throw new IllegalArgumentException("Command path must be lowercase words separated by spaces");
        }
    }

    public static synchronized void freeze() {
        frozen = true;
    }

    public static synchronized CommandHandler lookup(String command) {
        return HANDLERS.get(command);
    }

    public static synchronized List<PlayerEventHandler> playerEventHandlers(PlayerEvent.Kind kind) {
        List<PlayerEventHandler> handlers = EVENT_HANDLERS.get(kind);
        return handlers == null ? List.of() : List.copyOf(handlers);
    }
}
