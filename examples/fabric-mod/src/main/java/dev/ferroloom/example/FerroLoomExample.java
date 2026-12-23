package dev.ferroloom.example;

import dev.ferroloom.api.FerroLoomCommands;
import dev.ferroloom.api.FerroLoomEvents;

import net.fabricmc.api.ModInitializer;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

/** Minimal Fabric mod used to validate the FerroLoom bridge end to end. */
public final class FerroLoomExample implements ModInitializer {
    private static final Logger LOGGER = LoggerFactory.getLogger("ferroloom-example");

    @Override
    public void onInitialize() {
        FerroLoomCommands.register("floom hello", request -> {
            String name = request.arguments().isEmpty() ? "" : request.arguments().get(0);
            LOGGER.info("Handling floom hello request {} for '{}'", request.id(), name);
            if (name.isEmpty()) {
                return "Hello!";
            }
            return "Hello, " + name + "!";
        });
        FerroLoomEvents.onPlayerJoin(event -> {
            LOGGER.info("Player {} joined (session {})", event.playerName(), event.playerSessionId());
            return "Welcome, " + event.playerName() + "!";
        });
        LOGGER.info("FerroLoom example mod initialized (onInitialize)");
    }
}
