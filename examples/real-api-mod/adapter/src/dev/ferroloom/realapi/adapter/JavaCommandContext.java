package dev.ferroloom.realapi.adapter;

import com.mojang.authlib.GameProfile;
import com.mojang.brigadier.CommandDispatcher;
import com.mojang.brigadier.exceptions.CommandSyntaxException;

import dev.ferroloom.bridge.CommandPlayerContext;
import dev.ferroloom.bridge.CommandUnsupportedContextException;

import net.minecraft.commands.CommandSource;
import net.minecraft.commands.CommandSourceStack;
import net.minecraft.network.chat.Component;
import net.minecraft.server.MinecraftServer;
import net.minecraft.server.level.ClientInformation;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.server.permissions.LevelBasedPermissionSet;
import net.minecraft.server.permissions.PermissionLevel;
import net.minecraft.server.permissions.PermissionSet;
import net.minecraft.stats.ServerStatsCounter;
import net.minecraft.stats.Stat;
import net.minecraft.stats.StatType;
import net.minecraft.stats.Stats;
import net.minecraft.world.entity.player.Abilities;
import net.minecraft.world.entity.player.Inventory;
import net.minecraft.world.entity.player.Player;

import java.lang.reflect.Field;
import java.lang.reflect.Method;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.UUID;

/**
 * Minimal command context for running Fabric/Brigadier commands with the identity,
 * source permission level and play_time statistic read by the native side. The player
 * and stats stand-ins are allocated without running their constructors; any other
 * player, world or statistic read fails as an unsupported context instead of returning
 * invented values.
 */
final class JavaCommandContext {
    private static final Object UNSAFE;
    private static final Method ALLOCATE_INSTANCE;

    static {
        try {
            Class<?> unsafeClass = Class.forName("sun.misc.Unsafe");
            Field field = unsafeClass.getDeclaredField("theUnsafe");
            field.setAccessible(true);
            UNSAFE = field.get(null);
            ALLOCATE_INSTANCE = unsafeClass.getMethod("allocateInstance", Class.class);
        } catch (ReflectiveOperationException e) {
            throw new ExceptionInInitializerError(e);
        }
    }

    private JavaCommandContext() {
    }

    private static final class Capture {
        final UUID uuid;
        final String name;
        final GameProfile profile;
        final int permissionLevel;
        final Integer playTimeTicks;
        final List<String> messages;
        volatile boolean closed;
        ContextStatsCounter stats;
        ContextPlayer player;

        Capture(CommandPlayerContext context, List<String> messages) {
            this.uuid = context.uuid;
            this.name = context.name;
            this.profile = new GameProfile(context.uuid, context.name);
            this.permissionLevel = context.permissionLevel;
            this.playTimeTicks = context.playTimeTicks;
            this.messages = messages;
        }
    }

    private static UnsupportedOperationException unsupported(String method) {
        return new UnsupportedOperationException(
                method + " is not supported by FerroLoom's Java command context "
                        + "(supported: player identity/messages, source and player permissions, "
                        + "minecraft:play_time statistic)");
    }

    private static Object allocate(Class<?> type) throws Exception {
        return ALLOCATE_INSTANCE.invoke(UNSAFE, type);
    }

    private static CommandUnsupportedContextException wrapFailure(Throwable t) {
        String detail = t.getClass().getName();
        if (t.getMessage() != null && !t.getMessage().isEmpty()) {
            detail += ": " + t.getMessage();
        }
        return new CommandUnsupportedContextException(
                "command touched unsupported player/world state: " + detail
                        + "; supported context: player identity/messages, source and player "
                        + "permissions, minecraft:play_time statistic",
                t);
    }

    static List<String> execute(
            CommandDispatcher<CommandSourceStack> dispatcher,
            String command,
            int sourcePermissionLevel,
            CommandPlayerContext playerContext)
            throws Exception {
        if (sourcePermissionLevel < 0 || sourcePermissionLevel > 4) {
            throw new IllegalArgumentException("source permission level must be 0..4");
        }
        if (playerContext != null) {
            if (playerContext.permissionLevel < 0 || playerContext.permissionLevel > 4) {
                throw new IllegalArgumentException("player permission level must be 0..4");
            }
            if (playerContext.playTimeTicks != null && playerContext.playTimeTicks < 0) {
                throw new IllegalArgumentException("playTimeTicks must not be negative");
            }
        }
        List<String> messages = new ArrayList<>();
        CommandSource source = new CommandSource() {
            @Override
            public void sendSystemMessage(Component component) {
                if (component != null) {
                    String text = component.getString();
                    if (text != null && !text.isBlank()) {
                        messages.add(text);
                    }
                }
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
        PermissionSet sourcePermissions = LevelBasedPermissionSet.forLevel(
                PermissionLevel.byId(sourcePermissionLevel));
        Capture capture = null;
        if (playerContext != null) {
            capture = new Capture(playerContext, messages);
            capture.stats = (ContextStatsCounter) allocate(ContextStatsCounter.class);
            capture.stats.bind(capture);
            capture.player = (ContextPlayer) allocate(ContextPlayer.class);
            capture.player.bind(capture);
        }
        try {
            CommandSourceStack stack;
            if (capture == null) {
                stack = new CommandSourceStack(
                        source,
                        null,
                        null,
                        null,
                        sourcePermissions,
                        Component.literal("ferroloom"),
                        null);
            } else {
                stack = new CommandSourceStack(
                        source,
                        null,
                        null,
                        null,
                        sourcePermissions,
                        null,
                        capture.player);
            }
            try {
                dispatcher.execute(command, stack);
            } catch (CommandSyntaxException e) {
                throw new IllegalArgumentException(e.getMessage(), e);
            }
        } catch (CommandUnsupportedContextException e) {
            throw e;
        } catch (UnsupportedOperationException | NullPointerException e) {
            throw wrapFailure(e);
        } finally {
            if (capture != null) {
                capture.closed = true;
            }
        }
        return messages;
    }

    /** Concrete ServerPlayer subclass that is never constructed normally. */
    static final class ContextPlayer extends ServerPlayer {
        private Capture context;

        ContextPlayer(
                MinecraftServer server,
                ServerLevel level,
                GameProfile profile,
                ClientInformation information) {
            super(server, level, profile, information);
        }

        void bind(Capture context) {
            this.context = context;
        }

        private Capture activeContext(String method) {
            Capture current = context;
            if (current == null || current.closed) {
                throw unsupported(method + " (command context is not active)");
            }
            return current;
        }

        @Override
        public int getId() {
            throw unsupported("player.getId()");
        }

        @Override
        public UUID getUUID() {
            return activeContext("player.getUUID()").uuid;
        }

        @Override
        public GameProfile getGameProfile() {
            return activeContext("player.getGameProfile()").profile;
        }

        @Override
        public Component getName() {
            return Component.literal(activeContext("player.getName()").name);
        }

        @Override
        public String getPlainTextName() {
            return activeContext("player.getPlainTextName()").name;
        }

        @Override
        public String getScoreboardName() {
            return activeContext("player.getScoreboardName()").name;
        }

        @Override
        public PermissionSet permissions() {
            Capture current = activeContext("player.permissions()");
            return LevelBasedPermissionSet.forLevel(
                    PermissionLevel.byId(current.permissionLevel));
        }

        @Override
        public ServerStatsCounter getStats() {
            return activeContext("player.getStats()").stats;
        }

        @Override
        public void sendSystemMessage(Component component) {
            Capture current = activeContext("player.sendSystemMessage()");
            if (component != null) {
                String text = component.getString();
                if (text != null && !text.isBlank()) {
                    current.messages.add(text);
                }
            }
        }

        @Override
        public void sendSystemMessage(Component component, boolean actionBar) {
            sendSystemMessage(component);
        }

        @Override
        public ServerLevel level() {
            throw unsupported("player.level()");
        }

        @Override
        public Inventory getInventory() {
            throw unsupported("player.getInventory()");
        }

        @Override
        public Abilities getAbilities() {
            throw unsupported("player.getAbilities()");
        }

        @Override
        public boolean isCreative() {
            throw unsupported("player.isCreative()");
        }

        @Override
        public boolean isSpectator() {
            throw unsupported("player.isSpectator()");
        }
    }

    /** Concrete ServerStatsCounter that is never constructed normally. */
    static final class ContextStatsCounter extends ServerStatsCounter {
        private Capture context;

        ContextStatsCounter(MinecraftServer server, Path file) {
            super(server, file);
        }

        void bind(Capture context) {
            this.context = context;
        }

        private Capture activeContext(String method) {
            Capture current = context;
            if (current == null || current.closed) {
                throw unsupported(method + " (command context is not active)");
            }
            return current;
        }

        @Override
        public int getValue(Stat<?> stat) {
            Capture current = activeContext("stats.getValue()");
            if (stat == null) {
                throw unsupported("stats.getValue(null)");
            }
            if (Stats.CUSTOM.get(Stats.PLAY_TIME).equals(stat)) {
                if (current.playTimeTicks == null) {
                    throw unsupported("stats.getValue(minecraft:play_time) (value unavailable)");
                }
                return current.playTimeTicks;
            }
            throw unsupported("stats.getValue(" + stat + ")");
        }

        @Override
        public <T> int getValue(StatType<T> type, T key) {
            if (type == Stats.CUSTOM && Stats.PLAY_TIME.equals(key)) {
                return getValue(Stats.CUSTOM.get(Stats.PLAY_TIME));
            }
            throw unsupported("stats.getValue(" + type + ", " + key + ")");
        }

        @Override
        public void increment(Player player, Stat<?> stat, int amount) {
            throw unsupported("stats.increment()");
        }

        @Override
        public void setValue(Player player, Stat<?> stat, int value) {
            throw unsupported("stats.setValue()");
        }

        @Override
        public void save() {
            throw unsupported("stats.save()");
        }

        @Override
        public void markAllDirty() {
            throw unsupported("stats.markAllDirty()");
        }

        @Override
        public void sendStats(ServerPlayer player) {
            throw unsupported("stats.sendStats()");
        }
    }
}
