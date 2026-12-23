package dev.ferroloom.api;

/** Handles a player join/leave event and optionally returns one chat line. */
@FunctionalInterface
public interface PlayerEventHandler {
    String handle(PlayerEvent event) throws Exception;
}
