package dev.ferroloom.fixture.commands;

import dev.ferroloom.api.FerroLoomCommands;

import net.fabricmc.api.ModInitializer;

/** Command handlers used by the bridge protocol tests. */
public final class CommandsMod implements ModInitializer {
    @Override
    public void onInitialize() {
        FerroLoomCommands.register("floom hello", request -> {
            String name = request.arguments().isEmpty() ? "" : request.arguments().get(0);
            return name.isEmpty() ? "Hello!" : "Hello, " + name + "!";
        });
        FerroLoomCommands.register("floom fail", request -> {
            throw new IllegalStateException("boom from handler");
        });
        FerroLoomCommands.register("floom empty", request -> "");
        FerroLoomCommands.register("floom long", request -> "x".repeat(5000));
        FerroLoomCommands.register("floom sleep", request -> {
            Thread.sleep(60_000L);
            return "late";
        });
    }
}
