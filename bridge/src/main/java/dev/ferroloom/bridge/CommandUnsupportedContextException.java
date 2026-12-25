package dev.ferroloom.bridge;

/** A Fabric command read player/world state that FerroLoom does not model. */
public final class CommandUnsupportedContextException extends RuntimeException {
    public CommandUnsupportedContextException(String message) {
        super(message);
    }

    public CommandUnsupportedContextException(String message, Throwable cause) {
        super(message, cause);
    }
}
