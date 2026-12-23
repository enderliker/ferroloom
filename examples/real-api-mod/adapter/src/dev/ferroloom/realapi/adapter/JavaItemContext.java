package dev.ferroloom.realapi.adapter;

import com.mojang.authlib.GameProfile;

import dev.ferroloom.bridge.ItemAction;
import dev.ferroloom.bridge.ItemUseOutcome;
import dev.ferroloom.bridge.ItemUseUnsupportedException;

import net.minecraft.core.BlockPos;
import net.minecraft.core.Registry;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.network.chat.Component;
import net.minecraft.resources.Identifier;
import net.minecraft.resources.ResourceKey;
import net.minecraft.server.MinecraftServer;
import net.minecraft.server.level.ClientInformation;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.tags.TagKey;
import net.minecraft.util.Prediction;
import net.minecraft.util.RandomSource;
import net.minecraft.world.InteractionHand;
import net.minecraft.world.InteractionResult;
import net.minecraft.world.entity.EntityEquipment;
import net.minecraft.world.entity.player.Abilities;
import net.minecraft.world.entity.player.Inventory;
import net.minecraft.world.item.Item;
import net.minecraft.world.item.ItemCooldowns;
import net.minecraft.world.item.ItemStack;
import net.minecraft.world.level.CustomSpawner;
import net.minecraft.world.level.Level;
import net.minecraft.world.level.block.Block;
import net.minecraft.world.level.block.entity.BlockEntity;
import net.minecraft.world.level.block.state.BlockState;
import net.minecraft.world.level.block.state.properties.Property;
import net.minecraft.world.level.dimension.LevelStem;
import net.minecraft.world.level.levelgen.Heightmap;
import net.minecraft.world.level.material.FluidState;
import net.minecraft.world.level.storage.LevelData;
import net.minecraft.world.level.storage.LevelStorageSource;
import net.minecraft.world.level.storage.ServerLevelData;

import java.lang.reflect.Field;
import java.lang.reflect.Method;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.List;
import java.util.UUID;
import java.util.concurrent.Executor;
import java.util.function.Predicate;

/**
 * Minimal player/world context for running a Fabric item's real Item.use without a
 * real Minecraft world or player. The stand-ins are allocated without running their
 * constructors and model messages, identity, level side/dimension and the player's
 * feet block position plus a small set of deferred write actions. Any read of real
 * world or inventory state fails with an explicit unsupported-context error.
 */
final class JavaItemContext {
    private static final int MAX_ACTIONS = 16;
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
        final BlockPos playerPos;
        final List<String> messages = new ArrayList<>();
        final List<ItemAction> actions = new ArrayList<>();
        ContextLevel level;
        ContextInventory inventory;
        ContextCooldowns cooldowns;

        Capture(UUID uuid, String name, int[] pos) {
            this.uuid = uuid;
            this.name = name;
            this.profile = new GameProfile(uuid, name);
            this.playerPos = new BlockPos(pos[0], pos[1], pos[2]);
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
                        + "(supported: player messages/identity/blockPosition, "
                        + "level.isClientSide/dimension, plain-stack give/remove, "
                        + "default-state block placement, item cooldown)");
    }

    private static Object allocate(Class<?> type) throws Exception {
        return ALLOCATE_INSTANCE.invoke(UNSAFE, type);
    }

    static ItemUseOutcome invoke(
            Item item, InteractionHand hand, UUID playerUuid, String playerName, int[] playerPos)
            throws Exception {
        if (playerPos == null || playerPos.length != 3) {
            throw new IllegalArgumentException("player position must contain 3 coordinates");
        }
        Capture capture = new Capture(playerUuid, playerName, playerPos);
        ContextLevel level = (ContextLevel) allocate(ContextLevel.class);
        capture.level = level;
        capture.inventory = (ContextInventory) allocate(ContextInventory.class);
        capture.cooldowns = (ContextCooldowns) allocate(ContextCooldowns.class);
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
            return new ItemUseOutcome(resultName(result), capture.messages, capture.actions);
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
                            + "; supported context: player messages/identity/blockPosition, "
                            + "level.isClientSide/dimension, plain-stack give/remove, "
                            + "block placement, item cooldown",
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

    private static String itemId(Item item) {
        if (item == null) {
            throw new UnsupportedOperationException("null item is not supported");
        }
        Identifier id = BuiltInRegistries.ITEM.getKey(item);
        if (id == null) {
            throw new UnsupportedOperationException("unregistered item is not supported");
        }
        return id.toString();
    }

    private static ItemStack plainStack(ItemStack stack, String method) {
        if (stack == null || stack.isEmpty()) {
            throw new UnsupportedOperationException(
                    method + ": an empty item stack is not supported by FerroLoom's item-use context");
        }
        if (!stack.getComponentsPatch().isEmpty()) {
            throw new UnsupportedOperationException(
                    method + ": item stacks with damage or custom components are not supported "
                            + "by FerroLoom's item-use context");
        }
        return stack;
    }

    private static void queueAction(ItemAction action) {
        Capture capture = capture();
        if (capture.actions.size() >= MAX_ACTIONS) {
            throw new IllegalStateException(
                    "Item.use proposed more than " + MAX_ACTIONS + " actions in one request");
        }
        capture.actions.add(action);
    }

    private static String blockStateString(BlockState state) {
        Block block = state.getBlock();
        Identifier id = BuiltInRegistries.BLOCK.getKey(block);
        if (id == null) {
            throw new UnsupportedOperationException("unregistered block is not supported");
        }
        List<Property.Value<?>> values = new ArrayList<>();
        state.getValues().forEach(values::add);
        if (values.isEmpty()) {
            return id.toString();
        }
        values.sort(Comparator.comparing(value -> value.property().getName()));
        StringBuilder text = new StringBuilder(id.toString()).append('[');
        boolean first = true;
        for (Property.Value<?> value : values) {
            if (!first) {
                text.append(',');
            }
            first = false;
            text.append(value.property().getName()).append('=').append(value.valueName());
        }
        return text.append(']').toString();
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
        public boolean isLoaded(BlockPos pos) {
            throw unsupported("level.isLoaded()");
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
            if (pos == null || state == null) {
                throw new UnsupportedOperationException(
                        "level.setBlock() with a null position or state is not supported");
            }
            String serialized = blockStateString(state);
            queueAction(ItemAction.placeBlock(
                    serialized, pos.getX(), pos.getY(), pos.getZ(), flags));
            // The boolean only reports that the write was queued for Horizon to validate.
            return true;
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

    /** Concrete Inventory subclass that is never constructed normally. */
    static final class ContextInventory extends Inventory {
        ContextInventory(ServerPlayer player, EntityEquipment equipment) {
            super(player, equipment);
        }

        @Override
        public boolean add(ItemStack stack) {
            plainStack(stack, "inventory.add()");
            queueAction(ItemAction.giveItem(itemId(stack.getItem()), stack.getCount()));
            return true;
        }

        @Override
        public boolean add(int slot, ItemStack stack) {
            throw unsupported("inventory.add(slot, stack)");
        }

        @Override
        public void placeItemBackInInventory(ItemStack stack, Prediction prediction) {
            plainStack(stack, "inventory.placeItemBackInInventory()");
            queueAction(ItemAction.giveItem(itemId(stack.getItem()), stack.getCount()));
        }

        @Override
        public void placeItemBackInInventory(
                ItemStack stack, boolean sendPacket, Prediction prediction) {
            plainStack(stack, "inventory.placeItemBackInInventory()");
            queueAction(ItemAction.giveItem(itemId(stack.getItem()), stack.getCount()));
        }

        @Override
        public void removeItem(ItemStack stack) {
            plainStack(stack, "inventory.removeItem()");
            queueAction(ItemAction.removeItem(itemId(stack.getItem()), stack.getCount()));
        }

        @Override
        public ItemStack getItem(int slot) {
            throw unsupported("inventory.getItem()");
        }

        @Override
        public ItemStack removeItem(int slot, int count) {
            throw unsupported("inventory.removeItem(slot, count)");
        }

        @Override
        public ItemStack removeItemNoUpdate(int slot) {
            throw unsupported("inventory.removeItemNoUpdate()");
        }

        @Override
        public void setItem(int slot, ItemStack stack) {
            throw unsupported("inventory.setItem()");
        }

        @Override
        public int getContainerSize() {
            throw unsupported("inventory.getContainerSize()");
        }

        @Override
        public boolean isEmpty() {
            throw unsupported("inventory.isEmpty()");
        }

        @Override
        public boolean contains(ItemStack stack) {
            throw unsupported("inventory.contains()");
        }

        @Override
        public boolean contains(TagKey<Item> tag) {
            throw unsupported("inventory.contains()");
        }

        @Override
        public boolean contains(Predicate<ItemStack> predicate) {
            throw unsupported("inventory.contains()");
        }

        @Override
        public int countItem(Item item) {
            throw unsupported("inventory.countItem()");
        }

        @Override
        public int clearOrCountMatchingItems(
                Predicate<ItemStack> predicate,
                boolean count,
                int maxCount,
                net.minecraft.world.Container source) {
            throw unsupported("inventory.clearOrCountMatchingItems()");
        }

        @Override
        public ItemStack getSelectedItem() {
            throw unsupported("inventory.getSelectedItem()");
        }

        @Override
        public int getSelectedSlot() {
            throw unsupported("inventory.getSelectedSlot()");
        }

        @Override
        public void setSelectedSlot(int slot) {
            throw unsupported("inventory.setSelectedSlot()");
        }
    }

    /** Concrete ItemCooldowns subclass that is never constructed normally. */
    static final class ContextCooldowns extends ItemCooldowns {
        ContextCooldowns() {
            super();
        }

        @Override
        public void addCooldown(ItemStack stack, int ticks) {
            plainStack(stack, "player.getCooldowns().addCooldown()");
            queueAction(ItemAction.cooldownItem(itemId(stack.getItem()), ticks));
        }

        @Override
        public void addCooldown(Identifier group, int ticks) {
            if (group == null) {
                throw new UnsupportedOperationException("null cooldown group is not supported");
            }
            queueAction(ItemAction.cooldownGroup(group.toString(), ticks));
        }

        @Override
        public boolean isOnCooldown(ItemStack stack) {
            throw unsupported("player.getCooldowns().isOnCooldown()");
        }

        @Override
        public float getCooldownPercent(ItemStack stack, float partialTicks) {
            throw unsupported("player.getCooldowns().getCooldownPercent()");
        }

        @Override
        public Identifier getCooldownGroup(ItemStack stack) {
            throw unsupported("player.getCooldowns().getCooldownGroup()");
        }

        @Override
        public void removeCooldown(Identifier group) {
            throw unsupported("player.getCooldowns().removeCooldown()");
        }

        @Override
        public void tick() {
            throw unsupported("player.getCooldowns().tick()");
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
        public BlockPos blockPosition() {
            return capture().playerPos;
        }

        @Override
        public Inventory getInventory() {
            return capture().inventory;
        }

        @Override
        public ItemCooldowns getCooldowns() {
            return capture().cooldowns;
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
