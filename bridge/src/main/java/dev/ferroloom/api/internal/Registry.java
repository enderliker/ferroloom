package dev.ferroloom.api.internal;

import dev.ferroloom.api.CommandHandler;
import java.nio.charset.StandardCharsets;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.regex.Pattern;

/** Bridge-owned registry behind {@code FerroLoomCommands}; frozen before ready. */
public final class Registry {
    public static final int MAX_COMMAND_BYTES = 128;
    private static final Pattern COMMAND_PATH = Pattern.compile("[a-z0-9_-]+( [a-z0-9_-]+)*");

    private static final Map<String, CommandHandler> HANDLERS = new LinkedHashMap<>();
    private static boolean frozen;

    private Registry() {
    }

    public static synchronized void register(String command, CommandHandler handler) {
        if (frozen) {
            throw new IllegalStateException("Commands must be registered during onInitialize, before bridge ready");
        }
        if (handler == null) {
            throw new NullPointerException("handler");
        }
        validateCommand(command);
        if (HANDLERS.containsKey(command)) {
            throw new IllegalArgumentException("Command already registered: " + command);
        }
        HANDLERS.put(command, handler);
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
}
