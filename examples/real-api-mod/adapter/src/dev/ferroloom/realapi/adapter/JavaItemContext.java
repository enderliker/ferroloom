package dev.ferroloom.realapi.adapter;

import com.mojang.authlib.GameProfile;

import dev.ferroloom.bridge.ItemUseOutcome;
import dev.ferroloom.bridge.ItemUseUnsupportedException;

import net.minecraft.core.BlockPos;
import net.minecraft.network.chat.Component;
import net.minecraft.resources.ResourceKey;
import net.minecraft.server.MinecraftServer;
import net.minecraft.server.level.ClientInformation;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.util.RandomSource;
import net.minecraft.world.InteractionHand;
import net.minecraft.world.InteractionResult;
import net.minecraft.world.entity.player.Abilities;
import net.minecraft.world.entity.player.Inventory;
import net.minecraft.world.item.Item;
import net.minecraft.world.item.ItemStack;
import net.minecraft.world.level.CustomSpawner;
import net.minecraft.world.level.Level;
import net.minecraft.world.level.block.entity.BlockEntity;
import net.minecraft.world.level.block.state.BlockState;
import net.minecraft.world.level.dimension.LevelStem;
import net.minecraft.world.level.levelgen.Heightmap;
import net.minecraft.world.level.material.FluidState;
import net.minecraft.world.level.storage.LevelData;
import net.minecraft.world.level.storage.LevelStorageSource;
import net.minecraft.world.level.storage.ServerLevelData;

import java.lang.reflect.Field;
import java.lang.reflect.Method;
import java.util.ArrayList;
import java.util.List;
import java.util.UUID;
import java.util.concurrent.Executor;

/**
 * Minimal player/world context for running a Fabric item's real Item.use without a
 * real Minecraft world or player. The stand-ins are allocated without running their
 * constructors and only model messages, identity, and level side/dimension. Any
 * other player/world API throws an explicit unsupported-context error.
 */
final class JavaItemContext {
    private static final Object UNSAFE;
    private static final Method ALLOCATE_INSTANCE;
    private static final ThreadLocal<Capture> CURRENT = new ThreadLocal<>();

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

    private JavaItemContext() {
    }

    private static final class Capture {
        final UUID uuid;
        final String name;
        final GameProfile profile;
        final List<String> messages = new ArrayList<>();
        ContextLevel level;

        Capture(UUID uuid, String name) {
            this.uuid = uuid;
            this.name = name;
            this.profile = new GameProfile(uuid, name);
        }
    }

    private static Capture capture() {
        Capture capture = CURRENT.get();
        if (capture == null) {
            throw new IllegalStateException("no active FerroLoom item-use context");
        }
        return capture;
    }

    private static UnsupportedOperationException unsupported(String method) {
        return new UnsupportedOperationException(
                method + " is not supported by FerroLoom's Java item-use context "
                        + "(supported: player messages/identity, level.isClientSide/dimension)");
    }

    private static Object allocate(Class<?> type) throws Exception {
        return ALLOCATE_INSTANCE.invoke(UNSAFE, type);
    }

    static ItemUseOutcome invoke(
            Item item, InteractionHand hand, UUID playerUuid, String playerName)
            throws Exception {
        Capture capture = new Capture(playerUuid, playerName);
        ContextLevel level = (ContextLevel) allocate(ContextLevel.class);
        capture.level = level;
        ContextPlayer player = (ContextPlayer) allocate(ContextPlayer.class);
        CURRENT.set(capture);
        try {
            InteractionResult result;
            try {
                result = item.use(level, player, hand);
            } catch (Throwable t) {
                throw wrapFailure(item, t);
            }
            if (result == null) {
                throw new IllegalStateException("Item.use returned null");
            }
            return new ItemUseOutcome(resultName(result), capture.messages);
        } finally {
            CURRENT.remove();
        }
    }

    private static Exception wrapFailure(Item item, Throwable t) {
        String detail = t.getClass().getName();
        if (t.getMessage() != null && !t.getMessage().isEmpty()) {
            detail += ": " + t.getMessage();
        }
        if (t instanceof UnsupportedOperationException || t instanceof NullPointerException) {
            return new ItemUseUnsupportedException(
                    "item " + item + " touched unsupported player/world state: " + detail
                            + "; supported context: player messages/identity, "
                            + "level.isClientSide/dimension",
                    t);
        }
        return new Exception("item " + item + " failed in Item.use: " + detail, t);
    }

    private static String resultName(InteractionResult result) {
        if (result == InteractionResult.SUCCESS) {
            return "success";
        }
        if (result == InteractionResult.SUCCESS_SERVER) {
            return "success_server";
        }
        if (result == InteractionResult.CONSUME) {
            return "consume";
        }
        if (result == InteractionResult.FAIL) {
            return "fail";
        }
        if (result == InteractionResult.PASS) {
            return "pass";
        }
        if (result == InteractionResult.TRY_WITH_EMPTY_HAND) {
            return "try_with_empty_hand";
        }
        return "unknown";
    }

    /** Concrete ServerLevel subclass that is never constructed normally. */
    static final class ContextLevel extends ServerLevel {
        ContextLevel(
                MinecraftServer server,
                Executor executor,
                LevelStorageSource.LevelStorageAccess access,
                ServerLevelData data,
                ResourceKey<Level> dimension,
                LevelStem stem,
                boolean isClientSide,
                long seed,
                List<CustomSpawner> spawners,
                boolean shouldTick) {
            super(server, executor, access, data, dimension, stem, isClientSide, seed,
                    spawners, shouldTick);
        }

        @Override
        public boolean isClientSide() {
            return false;
        }

        @Override
        public ResourceKey<Level> dimension() {
            return Level.OVERWORLD;
        }

        @Override
        public MinecraftServer getServer() {
            throw unsupported("level.getServer()");
        }

        @Override
        public BlockState getBlockState(BlockPos pos) {
            throw unsupported("level.getBlockState()");
        }

        @Override
        public FluidState getFluidState(BlockPos pos) {
            throw unsupported("level.getFluidState()");
        }

        @Override
        public BlockEntity getBlockEntity(BlockPos pos) {
            throw unsupported("level.getBlockEntity()");
        }

        @Override
        public boolean setBlock(BlockPos pos, BlockState state, int flags, int recursionLeft) {
            throw unsupported("level.setBlock()");
        }

        @Override
        public boolean removeBlock(BlockPos pos, boolean moving) {
            throw unsupported("level.removeBlock()");
        }

        @Override
        public boolean destroyBlock(
                BlockPos pos, boolean dropBlock, net.minecraft.world.entity.Entity entity, int flags) {
            throw unsupported("level.destroyBlock()");
        }

        @Override
        public int getHeight(Heightmap.Types type, int x, int z) {
            throw unsupported("level.getHeight()");
        }

        @Override
        public LevelData getLevelData() {
            throw unsupported("level.getLevelData()");
        }

        @Override
        public RandomSource getRandom() {
            throw unsupported("level.getRandom()");
        }
    }

    /** Concrete ServerPlayer subclass that is never constructed normally. */
    static final class ContextPlayer extends ServerPlayer {
        ContextPlayer(
                MinecraftServer server,
                ServerLevel level,
                GameProfile profile,
                ClientInformation information) {
            super(server, level, profile, information);
        }

        @Override
        public void sendSystemMessage(Component component) {
            if (component != null) {
                String text = component.getString();
                if (text != null && !text.isBlank()) {
                    capture().messages.add(text);
                }
            }
        }

        @Override
        public void sendSystemMessage(Component component, boolean actionBar) {
            sendSystemMessage(component);
        }

        @Override
        public UUID getUUID() {
            return capture().uuid;
        }

        @Override
        public GameProfile getGameProfile() {
            return capture().profile;
        }

        @Override
        public Component getName() {
            return Component.literal(capture().name);
        }

        @Override
        public String getScoreboardName() {
            return capture().name;
        }

        @Override
        public ServerLevel level() {
            return capture().level;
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
        public ItemStack getItemInHand(InteractionHand hand) {
            throw unsupported("player.getItemInHand()");
        }

        @Override
        public ItemStack getMainHandItem() {
            throw unsupported("player.getMainHandItem()");
        }

        @Override
        public ItemStack getOffhandItem() {
            throw unsupported("player.getOffhandItem()");
        }

        @Override
        public ItemStack getUseItem() {
            throw unsupported("player.getUseItem()");
        }

        @Override
        public boolean isCreative() {
            throw unsupported("player.isCreative()");
        }

        @Override
        public boolean isSpectator() {
            throw unsupported("player.isSpectator()");
        }

        @Override
        public boolean isShiftKeyDown() {
            throw unsupported("player.isShiftKeyDown()");
        }

        @Override
        public boolean isLocalPlayer() {
            throw unsupported("player.isLocalPlayer()");
        }
    }
}
