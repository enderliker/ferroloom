package dev.ferroloom.api;

import java.util.List;

/** Immutable command request delivered to a Java mod handler. */
public final class CommandRequest {
    private final long id;
    private final String command;
    private final List<String> arguments;

    public CommandRequest(long id, String command, List<String> arguments) {
        this.id = id;
        this.command = command;
        this.arguments = List.copyOf(arguments);
    }

    /** Correlation id assigned by the native mod; never reused across worlds. */
    public long id() {
        return id;
    }

    /** Canonical command path, for example {@code "floom hello"}. */
    public String command() {
        return command;
    }

    /** Validated string arguments in parse order. */
    public List<String> arguments() {
        return arguments;
    }
}
