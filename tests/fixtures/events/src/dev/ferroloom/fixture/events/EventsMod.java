package dev.ferroloom.fixture.events;

import dev.ferroloom.api.FerroLoomCommands;
import dev.ferroloom.api.FerroLoomEvents;

import net.fabricmc.api.ModInitializer;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

/** Player-event handlers used by the bridge protocol tests. */
public final class EventsMod implements ModInitializer {
    private static final Logger LOGGER = LoggerFactory.getLogger("ferroloom-events");

    @Override
    public void onInitialize() {
        FerroLoomEvents.onPlayerJoin(event -> {
            LOGGER.info("Handling player_join event {} for {} (session {})",
                    event.id(), event.playerName(), event.playerSessionId());
            if ("boom".equals(event.playerName())) {
                throw new IllegalStateException("boom from event handler");
            }
            if ("hang".equals(event.playerName())) {
                Thread.sleep(60_000L);
            }
            return "Welcome, " + event.playerName() + "!";
        });
        FerroLoomEvents.onPlayerJoin(event -> "Second line for " + event.playerName());
        FerroLoomEvents.onPlayerLeave(event -> "Bye, " + event.playerName() + "!");
        FerroLoomCommands.register("floom ping", request -> "pong");
    }
}
