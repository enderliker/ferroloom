package dev.ferroloom.realapi.adapter;

import com.mojang.brigadier.CommandDispatcher;
import com.mojang.brigadier.exceptions.CommandSyntaxException;
import com.mojang.brigadier.tree.CommandNode;

import dev.ferroloom.bridge.FabricCommandBridge;

import net.fabricmc.fabric.api.command.v2.CommandRegistrationCallback;

import net.minecraft.SharedConstants;
import net.minecraft.commands.CommandSource;
import net.minecraft.commands.CommandSourceStack;
import net.minecraft.commands.Commands;
import net.minecraft.network.chat.Component;
import net.minecraft.server.Bootstrap;

import java.util.ArrayList;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Set;

/**
 * Adapts real Minecraft/Brigadier classes (loaded from the user's local jar) and a
 * minimal Fabric API command event to the FerroLoom bridge.
 */
public final class FabricCommandAdapter implements FabricCommandBridge {
    private final List<String> capturedMessages = new ArrayList<>();
    private CommandDispatcher<CommandSourceStack> dispatcher;

    @Override
    public void bootstrap() {
        SharedConstants.tryDetectVersion();
        Bootstrap.bootStrap();
    }

    @Override
    public List<String> initializeCommands() {
        dispatcher = new CommandDispatcher<>();
        CommandRegistrationCallback.EVENT
                .invoker()
                .register(dispatcher, null, Commands.CommandSelection.INTEGRATED);
        Set<String> roots = new LinkedHashSet<>();
        for (CommandNode<CommandSourceStack> child : dispatcher.getRoot().getChildren()) {
            if (child.getName() != null) {
                roots.add(child.getName());
            }
        }
        return new ArrayList<>(roots);
    }

    @Override
    public boolean hasCommand(String command) {
        if (dispatcher == null || command == null || command.isEmpty()) {
            return false;
        }
        String root = command.split(" ", 2)[0];
        return dispatcher.getRoot().getChild(root) != null;
    }

    @Override
    public List<String> execute(String command) throws Exception {
        capturedMessages.clear();
        CommandSource source = new CommandSource() {
            @Override
            public void sendSystemMessage(Component component) {
                capturedMessages.add(component.getString());
            }

            @Override
            public boolean acceptsSuccess() {
                return true;
            }

            @Override
            public boolean acceptsFailure() {
                return true;
            }

            @Override
            public boolean shouldInformAdmins() {
                return false;
            }
        };
        CommandSourceStack stack = new CommandSourceStack(
                source,
                null,
                null,
                null,
                null,
                Component.literal("ferroloom"),
                null);
        try {
            dispatcher.execute(command, stack);
        } catch (CommandSyntaxException e) {
            throw new IllegalArgumentException(e.getMessage(), e);
        }
        return new ArrayList<>(capturedMessages);
    }
}
