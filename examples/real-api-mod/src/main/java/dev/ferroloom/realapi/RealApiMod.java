package dev.ferroloom.realapi;

import com.mojang.brigadier.Command;

import net.fabricmc.api.ModInitializer;
import net.fabricmc.fabric.api.command.v2.CommandRegistrationCallback;

import net.minecraft.commands.Commands;
import net.minecraft.network.chat.Component;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

/**
 * Feasibility example using standard Fabric API / Brigadier / Component APIs, with no
 * FerroLoom-specific API imports.
 */
public final class RealApiMod implements ModInitializer {
    private static final Logger LOGGER = LoggerFactory.getLogger("ferroloom-realapi");

    @Override
    public void onInitialize() {
        CommandRegistrationCallback.EVENT.register((dispatcher, buildContext, selection) -> {
            dispatcher.register(Commands.literal("saludo").executes(context -> {
                context.getSource().sendSuccess(
                        () -> Component.literal("¡Hola desde Fabric real!"), false);
                return Command.SINGLE_SUCCESS;
            }));
        });
        LOGGER.info("Real API example initialized (onInitialize)");
    }
}
