package dev.ferroloom.bridge;

import java.util.List;

/**
 * Bridge-side contract implemented by the optional Fabric API command adapter. The
 * adapter lives in the child game class loader (so it can use the user's local
 * Minecraft/Brigadier classes) and is loaded reflectively by name.
 */
public interface FabricCommandBridge {
    /** One-time game bootstrap that must run before mod entrypoints touch Minecraft classes. */
    void bootstrap() throws Exception;

    /** Emits the Fabric command registration callbacks and returns the root literals. */
    List<String> initializeCommands() throws Exception;

    /** Returns whether {@code command} starts with a literal registered by a Fabric mod. */
    boolean hasCommand(String command);

    /**
     * Executes a command line and returns the chat messages captured from the source.
     * {@code player} is null when the command source has no player (console, command
     * block, ...); the adapter must not invent a player in that case.
     */
    List<String> execute(
            String command, int sourcePermissionLevel, CommandPlayerContext player)
            throws Exception;
}
