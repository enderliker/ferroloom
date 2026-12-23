package dev.ferroloom.api;

/** Handles one FerroLoom command request and returns the line to show in chat. */
@FunctionalInterface
public interface CommandHandler {
    String handle(CommandRequest request) throws Exception;
}
