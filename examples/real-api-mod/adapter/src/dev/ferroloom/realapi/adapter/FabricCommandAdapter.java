package dev.ferroloom.realapi.adapter;

import com.mojang.brigadier.CommandDispatcher;
import com.mojang.brigadier.exceptions.CommandSyntaxException;
import com.mojang.brigadier.tree.CommandNode;

import dev.ferroloom.bridge.BlockRegistration;
import dev.ferroloom.bridge.ContentCollection;
import dev.ferroloom.bridge.ContentRegistration;
import dev.ferroloom.bridge.FabricCommandBridge;
import dev.ferroloom.bridge.FabricContentBridge;
import dev.ferroloom.bridge.ItemUseOutcome;

import net.fabricmc.fabric.api.command.v2.CommandRegistrationCallback;
import net.fabricmc.fabric.api.creativetab.v1.CreativeModeTabEvents;
import net.fabricmc.fabric.api.creativetab.v1.FabricCreativeModeTabOutput;
import net.fabricmc.fabric.api.event.Event;
import net.fabricmc.fabric.impl.creativetab.CreativeModeTabEventsImpl;

import net.minecraft.SharedConstants;
import net.minecraft.commands.CommandSource;
import net.minecraft.commands.CommandSourceStack;
import net.minecraft.commands.Commands;
import net.minecraft.core.HolderGetter;
import net.minecraft.core.HolderLookup;
import net.minecraft.core.HolderOwner;
import net.minecraft.core.HolderSet;
import net.minecraft.core.MappedRegistry;
import net.minecraft.core.Registry;
import net.minecraft.core.RegistryAccess;
import net.minecraft.core.component.DataComponentInitializers;
import net.minecraft.tags.TagKey;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.core.registries.Registries;
import net.minecraft.network.chat.Component;
import net.minecraft.resources.Identifier;
import net.minecraft.resources.ResourceKey;
import net.minecraft.server.Bootstrap;
import net.minecraft.world.InteractionHand;
import net.minecraft.world.entity.player.Player;
import net.minecraft.world.flag.FeatureFlagSet;
import net.minecraft.world.flag.FeatureFlags;
import net.minecraft.world.item.BlockItem;
import net.minecraft.world.item.CreativeModeTab;
import net.minecraft.world.item.Item;
import net.minecraft.world.item.ItemStack;
import net.minecraft.world.level.Level;
import net.minecraft.world.level.block.Block;
import net.minecraft.world.level.block.EntityBlock;
import net.minecraft.world.level.block.SoundType;
import net.minecraft.world.level.block.state.BlockState;
import net.minecraft.world.level.block.state.properties.Property;

import java.lang.reflect.Field;
import java.lang.reflect.InvocationTargetException;
import java.lang.reflect.Proxy;
import java.util.ArrayList;
import java.util.Collection;
import java.util.IdentityHashMap;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Optional;
import java.util.Set;
import java.util.UUID;

/**
 * Adapts real Minecraft/Brigadier/Fabric API classes (loaded from the user's local
 * jars) to the FerroLoom bridge.
 */
public final class FabricCommandAdapter implements FabricCommandBridge, FabricContentBridge {
    private static final List<String> STANDARD_TAB_PATHS = List.of(
            "building_blocks", "colored_blocks", "natural_blocks", "functional_blocks",
            "redstone_blocks", "hotbar", "search", "tools_and_utilities", "combat",
            "food_and_drinks", "ingredients", "spawn_eggs", "op_blocks", "inventory");

    private final List<String> capturedMessages = new ArrayList<>();
    private CommandDispatcher<CommandSourceStack> dispatcher;
    private final Set<String> boundComponentNamespaces = new LinkedHashSet<>();

    @Override
    public void bootstrap() {
        SharedConstants.tryDetectVersion();
        Bootstrap.bootStrap();
        // Fabric API's registry-sync Mixin delays freezing built-in registries until
        // after mod initialization. Without Mixin, reopen them explicitly so mods can
        // register items/blocks as they normally do in onInitialize. Only registries
        // originally created with intrusive holders get a fresh holder map; for normal
        // registries (potions, menus, ...) the field must stay null so register() takes
        // the normal byKey holder path.
        for (Registry<?> registry : BuiltInRegistries.REGISTRY) {
            if (registry instanceof MappedRegistry<?> mapped) {
                setIntrusiveField(mapped, "frozen", false);
                if (usesIntrusiveHolders(registry)) {
                    setIntrusiveField(mapped, "unregisteredIntrusiveHolders", new IdentityHashMap<>());
                }
            }
        }
    }

    private static boolean usesIntrusiveHolders(Registry<?> registry) {
        return registry == BuiltInRegistries.FLUID
                || registry == BuiltInRegistries.BLOCK
                || registry == BuiltInRegistries.ENTITY_TYPE
                || registry == BuiltInRegistries.ITEM
                || registry == BuiltInRegistries.BLOCK_ENTITY_TYPE;
    }

    private static void setIntrusiveField(MappedRegistry<?> registry, String name, Object value) {
        try {
            Field field = MappedRegistry.class.getDeclaredField(name);
            field.setAccessible(true);
            field.set(registry, value);
        } catch (ReflectiveOperationException e) {
            throw new IllegalStateException("Cannot unfreeze Minecraft registry field " + name, e);
        }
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

    private void bindComponents(Collection<String> namespaces) throws Exception {
        Set<String> missing = new LinkedHashSet<>(namespaces);
        missing.removeAll(boundComponentNamespaces);
        if (missing.isEmpty()) {
            return;
        }
        DataComponentInitializers all = BuiltInRegistries.DATA_COMPONENT_INITIALIZERS;
        Field listField = DataComponentInitializers.class.getDeclaredField("initializers");
        listField.setAccessible(true);
        List<?> entries = (List<?>) listField.get(all);
        List<Object> selected = new ArrayList<>();
        Field keyField = null;
        for (Object entry : entries) {
            if (keyField == null) {
                keyField = entry.getClass().getDeclaredField("key");
                keyField.setAccessible(true);
            }
            ResourceKey<?> key = (ResourceKey<?>) keyField.get(entry);
            if (key != null && missing.contains(key.identifier().getNamespace())) {
                selected.add(entry);
            }
        }
        DataComponentInitializers subset = new DataComponentInitializers();
        Field subsetField = DataComponentInitializers.class.getDeclaredField("initializers");
        subsetField.setAccessible(true);
        subsetField.set(subset, selected);

        RegistryAccess.Frozen access = RegistryAccess.fromRegistryOfRegistries(BuiltInRegistries.REGISTRY);
        List<DataComponentInitializers.PendingComponents<?>> pending =
                subset.build(tagSafeProvider(access));
        for (DataComponentInitializers.PendingComponents<?> components : pending) {
            components.apply();
        }
        boundComponentNamespaces.addAll(missing);
    }

    @SuppressWarnings({"unchecked", "rawtypes"})
    private static HolderLookup.Provider tagSafeProvider(HolderLookup.Provider delegate) {
        return (HolderLookup.Provider) Proxy.newProxyInstance(
                HolderLookup.Provider.class.getClassLoader(),
                new Class<?>[] {HolderLookup.Provider.class},
                (proxy, method, args) -> {
                    if (args != null && args.length == 1
                            && args[0] instanceof net.minecraft.resources.ResourceKey<?> key
                            && "lookup".equals(method.getName())) {
                        HolderLookup.Provider raw = delegate;
                        Optional<? extends HolderLookup.RegistryLookup<?>> found =
                                raw.lookup((net.minecraft.resources.ResourceKey) key);
                        if (found.isEmpty()) {
                            return Optional.empty();
                        }
                        return Optional.of(tagSafeLookup(found.get()));
                    }
                    if (args != null && args.length == 1 && args[0] instanceof TagKey<?> tag
                            && ("get".equals(method.getName()) || "getOrThrow".equals(method.getName()))) {
                        HolderLookup.Provider raw = delegate;
                        @SuppressWarnings("rawtypes")
                        Optional<? extends HolderLookup.RegistryLookup<?>> found =
                                raw.lookup((net.minecraft.resources.ResourceKey) tag.registry());
                        HolderOwner owner = found.isPresent()
                                ? (HolderOwner) found.get()
                                : (HolderOwner) BuiltInRegistries.ITEM;
                        HolderSet.Named<?> empty = HolderSet.emptyNamed(owner, (TagKey) tag);
                        return "get".equals(method.getName()) ? Optional.of(empty) : empty;
                    }
                    try {
                        return method.invoke(delegate, args);
                    } catch (InvocationTargetException e) {
                        throw e.getCause();
                    }
                });
    }

    @SuppressWarnings({"unchecked", "rawtypes"})
    private static HolderLookup.RegistryLookup<?> tagSafeLookup(
            HolderLookup.RegistryLookup<?> delegate) {
        return (HolderLookup.RegistryLookup<?>) Proxy.newProxyInstance(
                HolderLookup.RegistryLookup.class.getClassLoader(),
                new Class<?>[] {HolderLookup.RegistryLookup.class},
                (proxy, method, args) -> {
                    if ("get".equals(method.getName()) && args != null && args.length == 1
                            && args[0] instanceof TagKey<?> tag) {
                        return Optional.of(HolderSet.emptyNamed(
                                (HolderOwner) delegate, (TagKey) tag));
                    }
                    if ("getOrThrow".equals(method.getName()) && args != null && args.length == 1
                            && args[0] instanceof TagKey<?> tag) {
                        return HolderSet.emptyNamed((HolderOwner) delegate, (TagKey) tag);
                    }
                    try {
                        return method.invoke(delegate, args);
                    } catch (InvocationTargetException e) {
                        throw e.getCause();
                    }
                });
    }

    private static String soundBlockId(SoundType sound) {
        if (sound == SoundType.STONE) {
            return "minecraft:stone";
        }
        if (sound == SoundType.WOOD) {
            return "minecraft:oak_planks";
        }
        if (sound == SoundType.GRAVEL) {
            return "minecraft:gravel";
        }
        if (sound == SoundType.GRASS) {
            return "minecraft:grass_block";
        }
        if (sound == SoundType.SAND) {
            return "minecraft:sand";
        }
        if (sound == SoundType.METAL) {
            return "minecraft:iron_block";
        }
        if (sound == SoundType.GLASS) {
            return "minecraft:glass";
        }
        if (sound == SoundType.WOOL) {
            return "minecraft:white_wool";
        }
        if (sound == SoundType.SNOW) {
            return "minecraft:snow_block";
        }
        if (sound == SoundType.DEEPSLATE) {
            return "minecraft:deepslate";
        }
        if (sound == SoundType.NETHERRACK) {
            return "minecraft:netherrack";
        }
        if (sound == SoundType.NETHER_BRICKS) {
            return "minecraft:nether_bricks";
        }
        if (sound == SoundType.TUFF) {
            return "minecraft:tuff";
        }
        if (sound == SoundType.CALCITE) {
            return "minecraft:calcite";
        }
        if (sound == SoundType.COPPER) {
            return "minecraft:copper_block";
        }
        return null;
    }

    private static void collectBlocks(
            Collection<String> namespaces,
            Map<Block, Item> blockItems,
            ContentCollection result) {
        for (Map.Entry<ResourceKey<Block>, Block> entry : BuiltInRegistries.BLOCK.entrySet()) {
            Identifier id = entry.getKey().identifier();
            if (!namespaces.contains(id.getNamespace())) {
                continue;
            }
            Block block = entry.getValue();
            String className = block.getClass().getName();
            BlockState state = block.defaultBlockState();
            List<String> problems = new ArrayList<>();
            if (!"net.minecraft.world.level.block.Block".equals(className)) {
                problems.add("block class " + className
                        + " is not representable yet (only simple net.minecraft.world.level.block.Block)");
            }
            if (block instanceof EntityBlock || state.hasBlockEntity()) {
                problems.add("block entity is not representable yet");
            }
            Collection<Property<?>> stateProperties = block.getStateDefinition().getProperties();
            if (!stateProperties.isEmpty()) {
                List<String> names = new ArrayList<>();
                for (Property<?> property : stateProperties) {
                    names.add(property.getName());
                }
                problems.add("block state properties " + names + " are not representable yet");
            }
            String sound = soundBlockId(state.getSoundType());
            if (sound == null) {
                problems.add("sound type " + state.getSoundType()
                        + " is not mapped to a vanilla block sound");
            }
            int mapColor = block.defaultMapColor().id;
            if (mapColor < 0 || mapColor > 61) {
                problems.add("map color id " + mapColor + " is outside Horizon's 0..61 range");
            }
            if (!problems.isEmpty()) {
                result.omittedBlocks.add(id.toString());
                for (String problem : problems) {
                    result.warnings.add("block " + id + ": " + problem + "; block skipped");
                }
                continue;
            }

            BlockRegistration registration = new BlockRegistration();
            registration.id = id.toString();
            registration.javaClass = className;
            registration.template = "minecraft:stone";
            registration.properties.put("hardness", block.defaultDestroyTime());
            registration.properties.put("explosion_resistance", block.getExplosionResistance());
            registration.properties.put("requires_tool", state.requiresCorrectToolForDrops());
            int light = state.getLightEmission();
            if (light != 0) {
                registration.properties.put("light", light);
            }
            registration.properties.put("friction", block.getFriction());
            registration.properties.put("map_color", mapColor);
            registration.properties.put("sounds", sound);
            registration.properties
                    .put("push_reaction", state.getPistonPushReaction().name());
            registration.properties.put("occludes", state.canOcclude());
            registration.properties.put("replaceable", state.canBeReplaced());
            registration.properties.put("ignited_by_lava", state.ignitedByLava());
            if (state.isRandomlyTicking()) {
                registration.properties.put("random_ticks", true);
            }
            String renderShape = state.getRenderShape().name();
            if (!"MODEL".equals(renderShape)) {
                registration.properties.put("render_shape", renderShape);
            }

            Item blockItem = blockItems.get(block);
            if (blockItem == null) {
                registration.hasBlockItem = false;
                result.blocks.add(registration);
                continue;
            }
            Identifier itemId = BuiltInRegistries.ITEM.getKey(blockItem);
            registration.blockItemId = itemId == null ? null : itemId.toString();
            if (itemId == null || !itemId.equals(id)) {
                result.omittedBlocks.add(id.toString());
                result.warnings.add("block " + id + ": block item id " + registration.blockItemId
                        + " differs from the block id; block skipped (not substituted)");
                continue;
            }
            if (!"net.minecraft.world.item.BlockItem".equals(blockItem.getClass().getName())) {
                result.omittedBlocks.add(id.toString());
                result.warnings.add("block " + id + ": block item class "
                        + blockItem.getClass().getName()
                        + " is not representable yet; block skipped");
                continue;
            }
            String descriptionId = blockItem.getDescriptionId();
            String blockDescription = "block." + id.getNamespace() + "." + id.getPath();
            String itemDescription = "item." + id.getNamespace() + "." + id.getPath();
            if (blockDescription.equals(descriptionId)) {
                registration.useBlockDescriptionPrefix = true;
            } else if (itemDescription.equals(descriptionId)) {
                registration.useBlockDescriptionPrefix = false;
            } else {
                result.omittedBlocks.add(id.toString());
                result.warnings.add("block " + id + ": block item description id "
                        + descriptionId + " is not representable yet; block skipped");
                continue;
            }
            registration.maxStackSize = blockItem.getDefaultMaxStackSize();
            registration.rarity = new ItemStack(blockItem)
                    .getRarity().name().toLowerCase(Locale.ROOT);
            result.blocks.add(registration);
        }
    }

    @Override
    public ContentCollection collectContent(Collection<String> namespaces) throws Exception {
        bindComponents(namespaces);
        ContentCollection result = new ContentCollection();
        Map<Block, Item> blockItems = new IdentityHashMap<>();
        for (Map.Entry<ResourceKey<Item>, Item> entry : BuiltInRegistries.ITEM.entrySet()) {
            if (entry.getValue() instanceof BlockItem blockItem) {
                blockItems.put(blockItem.getBlock(), entry.getValue());
            }
        }
        collectBlocks(namespaces, blockItems, result);
        Set<String> blockIds = new LinkedHashSet<>();
        Set<String> skippedBlockIds = new LinkedHashSet<>();
        for (BlockRegistration block : result.blocks) {
            blockIds.add(block.id);
        }
        for (Map.Entry<ResourceKey<Block>, Block> entry : BuiltInRegistries.BLOCK.entrySet()) {
            Identifier id = entry.getKey().identifier();
            if (!namespaces.contains(id.getNamespace())) {
                continue;
            }
            if (!blockIds.contains(id.toString())) {
                skippedBlockIds.add(id.toString());
            }
        }
        for (Map.Entry<ResourceKey<Item>, Item> entry : BuiltInRegistries.ITEM.entrySet()) {
            Identifier id = entry.getKey().identifier();
            if (!namespaces.contains(id.getNamespace())) {
                continue;
            }
            Item item = entry.getValue();
            String block = null;
            if (item instanceof BlockItem blockItem) {
                Identifier blockId = BuiltInRegistries.BLOCK.getKey(blockItem.getBlock());
                if (blockId != null && namespaces.contains(blockId.getNamespace())) {
                    // The block declaration generates its own block item; skipped blocks
                    // already have a warning and must not silently become a plain item.
                    if (!blockIds.contains(blockId.toString())) {
                        result.omittedItems.add(id.toString());
                    }
                    if (!blockIds.contains(blockId.toString())
                            && !skippedBlockIds.contains(blockId.toString())) {
                        result.warnings.add("item " + id + ": BlockItem for block " + blockId
                                + " has no block declaration");
                    }
                    continue;
                }
                if (!"net.minecraft.world.item.BlockItem".equals(item.getClass().getName())) {
                    result.omittedItems.add(id.toString());
                    result.warnings.add("item " + id + ": BlockItem class "
                            + item.getClass().getName()
                            + " is not representable yet; item skipped");
                    continue;
                }
                if (blockId != null) {
                    block = blockId.toString();
                }
            }
            ItemStack stack = new ItemStack(item);
            ContentRegistration registration = new ContentRegistration(
                    "item",
                    id.toString(),
                    item.getClass().getName(),
                    templateForItem(item),
                    item.getDefaultMaxStackSize(),
                    stack.getRarity().name().toLowerCase(Locale.ROOT));
            registration.block = block;
            result.items.add(registration);
        }
        captureCreativeTabs(namespaces, result);
        collectUnsupportedRegistries(namespaces, result);
        return result;
    }

    private static void collectUnsupportedRegistries(
            Collection<String> namespaces, ContentCollection result) {
        for (Registry<?> registry : BuiltInRegistries.REGISTRY) {
            if (registry == BuiltInRegistries.ITEM || registry == BuiltInRegistries.BLOCK) {
                continue;
            }
            String registryId = registry.key().identifier().toString();
            for (ResourceKey<?> key : registry.registryKeySet()) {
                Identifier id = key.identifier();
                if (!namespaces.contains(id.getNamespace())) {
                    continue;
                }
                result.unsupportedRegistries
                        .computeIfAbsent(registryId, ignored -> new ArrayList<>())
                        .add(id.toString());
            }
        }
    }

    @Override
    public List<String> collectItemBehaviors(Collection<String> namespaces) throws Exception {
        bindComponents(namespaces);
        List<String> result = new ArrayList<>();
        for (Map.Entry<ResourceKey<Item>, Item> entry : BuiltInRegistries.ITEM.entrySet()) {
            Identifier id = entry.getKey().identifier();
            if (!namespaces.contains(id.getNamespace())) {
                continue;
            }
            if (overridesItemUse(entry.getValue())) {
                result.add(id.toString());
            }
        }
        return result;
    }

    private static boolean overridesItemUse(Item item) {
        try {
            return item.getClass()
                    .getMethod("use", Level.class, Player.class, InteractionHand.class)
                    .getDeclaringClass() != Item.class;
        } catch (NoSuchMethodException e) {
            return false;
        }
    }

    @Override
    public ItemUseOutcome useItem(
            String itemId, String hand, UUID playerUuid, String playerName, int[] playerPos)
            throws Exception {
        Item item = null;
        for (Map.Entry<ResourceKey<Item>, Item> entry : BuiltInRegistries.ITEM.entrySet()) {
            if (entry.getKey().identifier().toString().equals(itemId)) {
                item = entry.getValue();
                break;
            }
        }
        if (item == null) {
            throw new IllegalArgumentException("item is not registered in the Java bridge: " + itemId);
        }
        int colon = itemId.indexOf(':');
        if (colon > 0) {
            bindComponents(Set.of(itemId.substring(0, colon)));
        }
        InteractionHand interactionHand =
                "off".equals(hand) ? InteractionHand.OFF_HAND : InteractionHand.MAIN_HAND;
        return JavaItemContext.invoke(item, interactionHand, playerUuid, playerName, playerPos);
    }

    private static String templateForItem(Item item) {
        String className = item.getClass().getName();
        return switch (className) {
            case "net.minecraft.world.item.Item" -> "minecraft:stick";
            case "net.minecraft.world.item.SwordItem" -> "minecraft:iron_sword";
            case "net.minecraft.world.item.PickaxeItem" -> "minecraft:iron_pickaxe";
            case "net.minecraft.world.item.AxeItem" -> "minecraft:iron_axe";
            case "net.minecraft.world.item.ShovelItem" -> "minecraft:iron_shovel";
            case "net.minecraft.world.item.HoeItem" -> "minecraft:iron_hoe";
            case "net.minecraft.world.item.ShearsItem" -> "minecraft:shears";
            case "net.minecraft.world.item.FishingRodItem" -> "minecraft:fishing_rod";
            case "net.minecraft.world.item.BowItem" -> "minecraft:bow";
            default -> "minecraft:stick";
        };
    }

    private static void captureCreativeTabs(Collection<String> namespaces, ContentCollection result) {
        Set<ResourceKey<CreativeModeTab>> keys = new LinkedHashSet<>();
        keys.addAll(BuiltInRegistries.CREATIVE_MODE_TAB.registryKeySet());
        for (String path : STANDARD_TAB_PATHS) {
            keys.add(ResourceKey.create(
                    Registries.CREATIVE_MODE_TAB,
                    Identifier.fromNamespaceAndPath("minecraft", path)));
        }
        CreativeModeTab.ItemDisplayParameters parameters = new CreativeModeTab.ItemDisplayParameters(
                FeatureFlags.VANILLA_SET, true, null);
        for (ResourceKey<CreativeModeTab> key : keys) {
            Event<CreativeModeTabEvents.ModifyOutput> event =
                    CreativeModeTabEventsImpl.getModifyOutputEvent(key);
            if (event == null) {
                continue;
            }
            FabricCreativeModeTabOutput output = new FabricCreativeModeTabOutput(
                    parameters, new ArrayList<>(), new ArrayList<>());
            event.invoker().modifyOutput(output);
            Set<String> ids = new LinkedHashSet<>();
            for (ItemStack stack : output.getDisplayStacks()) {
                Identifier id = BuiltInRegistries.ITEM.getKey(stack.getItem());
                if (id != null && namespaces.contains(id.getNamespace())) {
                    ids.add(id.toString());
                }
            }
            if (!ids.isEmpty()) {
                result.creativeTabItems.put(key.identifier().toString(), new ArrayList<>(ids));
            }
        }
    }
}
