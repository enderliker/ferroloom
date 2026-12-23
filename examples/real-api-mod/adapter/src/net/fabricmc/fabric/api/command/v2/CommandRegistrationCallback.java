package net.fabricmc.fabric.api.command.v2;

import com.mojang.brigadier.CommandDispatcher;

import net.fabricmc.fabric.api.event.Event;
import net.fabricmc.fabric.api.event.EventFactory;

import net.minecraft.commands.CommandBuildContext;
import net.minecraft.commands.CommandSourceStack;
import net.minecraft.commands.Commands;

/**
 * Adapter matching the public Fabric API interface. Fabric API normally fires this
 * event from a Mixin on {@code Commands}; FerroLoom fires it from the bridge adapter.
 */
public interface CommandRegistrationCallback {
    Event<CommandRegistrationCallback> EVENT = EventFactory.create(CommandRegistrationCallback.class);

    void register(
            CommandDispatcher<CommandSourceStack> dispatcher,
            CommandBuildContext buildContext,
            Commands.CommandSelection selection);
}
