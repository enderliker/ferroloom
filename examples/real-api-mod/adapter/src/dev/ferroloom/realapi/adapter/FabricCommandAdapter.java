package dev.ferroloom.realapi.adapter;

import com.mojang.brigadier.CommandDispatcher;
import com.mojang.brigadier.tree.CommandNode;

import dev.ferroloom.bridge.BlockRegistration;
import dev.ferroloom.bridge.CommandPlayerContext;
import dev.ferroloom.bridge.ContentCollection;
import dev.ferroloom.bridge.ContentRegistration;
import dev.ferroloom.bridge.CreativeTabRegistration;
import dev.ferroloom.bridge.FabricCommandBridge;
import dev.ferroloom.bridge.FabricContentBridge;
import dev.ferroloom.bridge.ItemUseOutcome;

import net.fabricmc.fabric.api.command.v2.CommandRegistrationCallback;
import net.fabricmc.fabric.api.creativetab.v1.CreativeModeTabEvents;
import net.fabricmc.fabric.api.creativetab.v1.FabricCreativeModeTabOutput;
import net.fabricmc.fabric.api.event.Event;
import net.fabricmc.fabric.impl.creativetab.CreativeModeTabEventsImpl;

import net.minecraft.SharedConstants;
import net.minecraft.commands.CommandSourceStack;
import net.minecraft.commands.Commands;
import net.minecraft.core.Holder;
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
import net.minecraft.world.level.block.DoorBlock;
import net.minecraft.world.level.block.EntityBlock;
import net.minecraft.world.level.block.FenceBlock;
import net.minecraft.world.level.block.FenceGateBlock;
import net.minecraft.world.level.block.SlabBlock;
import net.minecraft.world.level.block.sounds.BlockSoundSet;
import net.minecraft.world.level.block.StairBlock;
import net.minecraft.world.level.block.WallBlock;
import net.minecraft.world.level.block.state.BlockBehaviour;
import net.minecraft.world.level.block.state.BlockState;
import net.minecraft.world.level.block.state.properties.BlockSetType;
import net.minecraft.world.level.block.state.properties.Property;
import net.minecraft.world.level.block.state.properties.WoodType;

import java.lang.reflect.Field;
import java.lang.reflect.InvocationTargetException;
import java.lang.reflect.Method;
import java.lang.reflect.Modifier;
import java.lang.reflect.Proxy;
import java.util.ArrayList;
import java.util.Collection;
import java.util.Comparator;
import java.util.IdentityHashMap;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Objects;
import java.util.Optional;
import java.util.Set;
import java.util.UUID;
import java.util.stream.Stream;

/**
 * Adapts real Minecraft/Brigadier/Fabric API classes (loaded from the user's local
 * jars) to the FerroLoom bridge.
 */
public final class FabricCommandAdapter implements FabricCommandBridge, FabricContentBridge {
    private static final List<String> STANDARD_TAB_PATHS = List.of(
            "building_blocks", "colored_blocks", "natural_blocks", "functional_blocks",
            "redstone_blocks", "hotbar", "search", "tools_and_utilities", "combat",
            "food_and_drinks", "ingredients", "spawn_eggs", "op_blocks", "inventory");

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
    public List<String> execute(
            String command, int sourcePermissionLevel, CommandPlayerContext player)
            throws Exception {
        return JavaCommandContext.execute(dispatcher, command, sourcePermissionLevel, player);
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
                            if (Registries.DISPENSE_BEHAVIOR.equals(key)) {
                                // 26.4.1 adds data-driven dispense behaviors; the bridge loads no
                                // data packs, and item default components only need a bound holder.
                                return Optional.of(dataRegistryFallback());
                            }
                            return Optional.empty();
                        }
                        return Optional.of(tagSafeLookup(found.get()));
                    }
                    if (args != null && args.length == 1
                            && args[0] instanceof ResourceKey<?> resourceKey
                            && ("get".equals(method.getName()) || "getOrThrow".equals(method.getName()))) {
                        HolderLookup.Provider raw = delegate;
                        Optional<? extends HolderLookup.RegistryLookup<?>> found =
                                raw.lookup((net.minecraft.resources.ResourceKey) resourceKey.registryKey());
                        HolderLookup.RegistryLookup<?> lookup;
                        if (found.isPresent()) {
                            lookup = tagSafeLookup(found.get());
                        } else if (Registries.DISPENSE_BEHAVIOR.equals(resourceKey.registryKey())) {
                            // 26.4.1 adds data-driven dispense behaviors; the bridge loads no
                            // data packs, and item default components only need a bound holder.
                            lookup = dataRegistryFallback();
                        } else if ("get".equals(method.getName())) {
                            return Optional.empty();
                        } else {
                            throw new IllegalStateException("Missing element " + resourceKey);
                        }
                        if ("get".equals(method.getName())) {
                            return lookup.get((net.minecraft.resources.ResourceKey) resourceKey);
                        }
                        return lookup.getOrThrow((net.minecraft.resources.ResourceKey) resourceKey);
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
    private static HolderLookup.RegistryLookup<?> dataRegistryFallback() {
        return (HolderLookup.RegistryLookup<?>) Proxy.newProxyInstance(
                HolderLookup.RegistryLookup.class.getClassLoader(),
                new Class<?>[] {HolderLookup.RegistryLookup.class},
                (proxy, method, args) -> {
                    String name = method.getName();
                    if ((name.equals("get") || name.equals("getOrThrow"))
                            && args != null
                            && args.length == 1
                            && args[0] instanceof ResourceKey<?> key) {
                        Holder.Reference<Object> holder = Holder.Reference.createStandAlone(
                                new HolderOwner<Object>() {}, (ResourceKey<Object>) key);
                        Method bindValue = Holder.Reference.class.getDeclaredMethod(
                                "bindValue", Object.class);
                        bindValue.setAccessible(true);
                        bindValue.invoke(holder, List.of());
                        return name.equals("get") ? Optional.of(holder) : holder;
                    }
                    if (name.equals("get") || name.equals("getOrThrow")) {
                        return Optional.empty();
                    }
                    if (name.equals("listElements")
                            || name.equals("listElementIds")
                            || name.equals("listTags")
                            || name.equals("listTagIds")) {
                        return Stream.empty();
                    }
                    if (name.equals("canSerialize")) {
                        return true;
                    }
                    if (name.equals("toString")) {
                        return "FerroLoomDataRegistryFallback";
                    }
                    if (name.equals("hashCode")) {
                        return System.identityHashCode(proxy);
                    }
                    if (name.equals("equals")) {
                        return args != null && args.length == 1 && proxy == args[0];
                    }
                    return null;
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

        private static final List<String> PREFERRED_SOUND_BLOCKS = List.of(
            "oak_planks", "gravel", "grass_block", "lily_pad", "stone",
            "gold_block", "glass", "white_wool", "sand", "snow_block",
            "powder_snow", "ladder", "anvil", "slime_block", "honey_block",
            "seagrass", "tube_coral_block", "bamboo", "bamboo_sapling", "scaffolding",
            "sweet_berry_bush", "wheat", "melon_stem", "vine", "nether_wart",
            "lantern", "crimson_stem", "crimson_nylium", "crimson_fungus", "crimson_roots",
            "shroomlight", "weeping_vines", "twisting_vines", "soul_sand", "soul_soil",
            "basalt", "nether_wart_block", "netherrack", "nether_bricks", "nether_sprouts",
            "nether_quartz_ore", "bone_block", "netherite_block", "ancient_debris", "lodestone",
            "iron_chain", "nether_gold_ore", "gilded_blackstone", "candle", "amethyst_block",
            "amethyst_cluster", "small_amethyst_bud", "large_amethyst_bud", "medium_amethyst_bud", "tuff",
            "tuff_bricks", "polished_tuff", "calcite", "dripstone_block", "pointed_dripstone",
            "copper_block", "copper_bulb", "copper_grate", "copper_golem_statue", "cave_vines",
            "spore_blossom", "cactus_flower", "azalea", "flowering_azalea", "moss_carpet",
            "pink_petals", "leaf_litter", "moss_block", "big_dripleaf", "small_dripleaf",
            "rooted_dirt", "hanging_roots", "azalea_leaves", "sculk_sensor", "sculk_catalyst",
            "sculk", "sculk_vein", "sculk_shrieker", "glow_lichen", "deepslate",
            "deepslate_bricks", "deepslate_tiles", "polished_deepslate", "ochre_froglight", "frogspawn",
            "mangrove_roots", "muddy_mangrove_roots", "mud", "mud_bricks", "packed_mud",
            "oak_hanging_sign", "crimson_hanging_sign", "bamboo_hanging_sign", "bamboo_planks", "crimson_planks",
            "cherry_planks", "cherry_sapling", "cherry_leaves", "cherry_hanging_sign", "chiseled_bookshelf",
            "oak_shelf", "suspicious_sand", "suspicious_gravel", "decorated_pot", "trial_spawner",
            "sponge", "wet_sponge", "vault", "creaking_heart", "heavy_core",
            "cobweb", "spawner", "resin_block", "resin_bricks", "iron_block",
            "dried_ghast", "sulfur", "potent_sulfur", "sulfur_spike", "cinnabar",
            "shelf_mushroom", "red_poplar_leaves", "straw_bed", "red_shrub");
    private static Map<Identifier, String> soundBlockIds;

    private static Map<Identifier, String> soundBlockIds() {
        Map<Identifier, String> map = soundBlockIds;
        if (map != null) {
            return map;
        }
        map = new LinkedHashMap<>();
        // Keep the same representative vanilla blocks as older FerroLoom versions where
        // they still have the sound set; each entry is checked against its real sound set.
        for (String path : PREFERRED_SOUND_BLOCKS) {
            Block candidate = BuiltInRegistries.BLOCK.getValue(
                    Identifier.fromNamespaceAndPath("minecraft", path));
            if (candidate == null) {
                continue;
            }
            Optional<ResourceKey<BlockSoundSet>> sound =
                    candidate.defaultBlockState().getSounds();
            if (sound.isPresent()) {
                map.putIfAbsent(sound.get().identifier(), "minecraft:" + path);
            }
        }
        // Every other vanilla sound set gets a real vanilla block with that exact set;
        // a different sound is never substituted silently.
        List<Map.Entry<ResourceKey<Block>, Block>> blocks =
                new ArrayList<>(BuiltInRegistries.BLOCK.entrySet());
        blocks.sort(Comparator.comparing(entry -> entry.getKey().identifier().toString()));
        for (Map.Entry<ResourceKey<Block>, Block> entry : blocks) {
            Identifier id = entry.getKey().identifier();
            if (!"minecraft".equals(id.getNamespace())) {
                continue;
            }
            Optional<ResourceKey<BlockSoundSet>> sound =
                    entry.getValue().defaultBlockState().getSounds();
            if (sound.isPresent()) {
                map.putIfAbsent(sound.get().identifier(), id.toString());
            }
        }
        soundBlockIds = map;
        return map;
    }

    private static String soundBlockId(BlockState state) {
        Optional<ResourceKey<BlockSoundSet>> sound = state.getSounds();
        if (sound.isEmpty()) {
            return null;
        }
        return soundBlockIds().get(sound.get().identifier());
    }

    private static Map<BlockSetType, String> vanillaDoorTemplates;

    private static Map<BlockSetType, String> vanillaDoorTemplates() {
        Map<BlockSetType, String> map = vanillaDoorTemplates;
        if (map != null) {
            return map;
        }
        map = new LinkedHashMap<>();
        for (String path : List.of(
                "oak_door", "iron_door", "cherry_door", "crimson_door", "warped_door",
                "bamboo_door", "copper_door")) {
            Block candidate = BuiltInRegistries.BLOCK.getValue(
                    Identifier.fromNamespaceAndPath("minecraft", path));
            if (candidate != null && candidate.getClass() == DoorBlock.class) {
                map.putIfAbsent(((DoorBlock) candidate).type(), "minecraft:" + path);
            }
        }
        List<Map.Entry<ResourceKey<Block>, Block>> blocks =
                new ArrayList<>(BuiltInRegistries.BLOCK.entrySet());
        blocks.sort(Comparator.comparing(entry -> entry.getKey().identifier().toString()));
        for (Map.Entry<ResourceKey<Block>, Block> entry : blocks) {
            Identifier id = entry.getKey().identifier();
            if (!"minecraft".equals(id.getNamespace())
                    || entry.getValue().getClass() != DoorBlock.class) {
                continue;
            }
            map.putIfAbsent(((DoorBlock) entry.getValue()).type(), id.toString());
        }
        vanillaDoorTemplates = map;
        return map;
    }

    private static final Set<Class<?>> VARIANT_BLOCK_TEMPLATES = Set.of(
            DoorBlock.class, FenceBlock.class, FenceGateBlock.class,
            StairBlock.class, SlabBlock.class, WallBlock.class);

    private static Map<Block, String> vanillaStairTemplates;

    private static Class<?> variantTemplateBase(Class<?> blockClass) {
        for (Class<?> current = blockClass; current != null && current != Object.class; current = current.getSuperclass()) {
            if (VARIANT_BLOCK_TEMPLATES.contains(current)) {
                return current;
            }
            if (current == Block.class) {
                break;
            }
        }
        return null;
    }

    private static List<String> classBehaviorProblems(Class<?> clazz, Class<?> base, boolean allowItemUse) {
        List<String> problems = new ArrayList<>();
        for (Class<?> current = clazz; current != null && current != base && current != Object.class; current = current.getSuperclass()) {
            List<String> methods = new ArrayList<>();
            for (Method method : current.getDeclaredMethods()) {
                if (allowItemUse
                        && method.getName().equals("use")
                        && method.getParameterCount() == 3
                        && method.getParameterTypes()[0] == Level.class
                        && method.getParameterTypes()[1] == Player.class
                        && method.getParameterTypes()[2] == InteractionHand.class) {
                    continue;
                }
                if (allowItemUse && isItemHelper(method)) {
                    continue;
                }
                methods.add(method.getName());
            }
            if (!methods.isEmpty()) {
                methods = new ArrayList<>(new LinkedHashSet<>(methods));
                methods.sort(String::compareTo);
                problems.add("class " + current.getName() + " declares methods " + methods);
            }
            if (current.getInterfaces().length > 0) {
                List<String> interfaces = new ArrayList<>();
                for (Class<?> iface : current.getInterfaces()) {
                    interfaces.add(iface.getName());
                }
                interfaces.sort(String::compareTo);
                problems.add("class " + current.getName() + " declares interfaces " + interfaces);
            }
        }
        return problems;
    }

    private static boolean isItemHelper(Method method) {
        int modifiers = method.getModifiers();
        return Modifier.isPrivate(modifiers)
                || Modifier.isStatic(modifiers)
                || method.isSynthetic()
                || method.isBridge();
    }

    private static boolean isNeutralSubclass(Class<?> clazz, Class<?> base) {
        return clazz == base || classBehaviorProblems(clazz, base, false).isEmpty();
    }

    private static Object privateField(Class<?> owner, Object target, String name) throws ReflectiveOperationException {
        Field field = owner.getDeclaredField(name);
        field.setAccessible(true);
        return field.get(target);
    }

    private static boolean booleanProperty(BlockBehaviour.Properties properties, String name) {
        try {
            Field field = BlockBehaviour.Properties.class.getDeclaredField(name);
            field.setAccessible(true);
            return field.getBoolean(properties);
        } catch (ReflectiveOperationException e) {
            throw new IllegalStateException("Cannot read BlockBehaviour.Properties." + name, e);
        }
    }

    private static String vanillaTemplate(
            String path, Class<?> expectedClass, List<String> problems, String source) {
        Identifier templateId = Identifier.fromNamespaceAndPath("minecraft", path);
        if (!BuiltInRegistries.BLOCK.containsKey(templateId)) {
            problems.add("no vanilla template minecraft:" + path + " for " + source);
            return null;
        }
        Block template = BuiltInRegistries.BLOCK.getValue(templateId);
        if (template.getClass() != expectedClass) {
            problems.add("template minecraft:" + path + " is "
                    + template.getClass().getName() + ", expected " + expectedClass.getName());
            return null;
        }
        return templateId.toString();
    }

    private static Block vanillaBlock(String templateId) {
        int colon = templateId.indexOf(':');
        Identifier id = colon < 0
                ? Identifier.withDefaultNamespace(templateId)
                : Identifier.fromNamespaceAndPath(
                        templateId.substring(0, colon), templateId.substring(colon + 1));
        return BuiltInRegistries.BLOCK.getValue(id);
    }

    private static String stairTemplate(Block base) {
        if (vanillaStairTemplates == null) {
            Map<Block, String> templates = new LinkedHashMap<>();
            for (Map.Entry<ResourceKey<Block>, Block> entry : BuiltInRegistries.BLOCK.entrySet()) {
                Identifier templateId = entry.getKey().identifier();
                if (!"minecraft".equals(templateId.getNamespace())) {
                    continue;
                }
                Block candidate = entry.getValue();
                if (candidate.getClass() != StairBlock.class) {
                    continue;
                }
                try {
                    Block candidateBase = (Block) privateField(StairBlock.class, candidate, "base");
                    if (candidateBase != null) {
                        templates.putIfAbsent(candidateBase, entry.getKey().identifier().toString());
                    }
                } catch (ReflectiveOperationException e) {
                    throw new IllegalStateException("Cannot read StairBlock.base", e);
                }
            }
            vanillaStairTemplates = templates;
        }
        return vanillaStairTemplates.get(base);
    }

    private static String blockTemplate(Block block, Class<?> baseClass, List<String> problems) {
        switch (baseClass.getName()) {
            case "net.minecraft.world.level.block.Block":
                return "minecraft:stone";
            case "net.minecraft.world.level.block.DoorBlock": {
                BlockSetType type = ((DoorBlock) block).type();
                if (type == null) {
                    problems.add("door has no BlockSetType");
                    return null;
                }
                String template = vanillaDoorTemplates().get(type);
                if (template == null) {
                    problems.add("no vanilla DoorBlock template for " + type);
                    return null;
                }
                return template;
            }
            case "net.minecraft.world.level.block.FenceBlock":
                return vanillaTemplate("oak_fence", FenceBlock.class, problems, "FenceBlock");
            case "net.minecraft.world.level.block.FenceGateBlock": {
                WoodType type;
                try {
                    type = (WoodType) privateField(FenceGateBlock.class, block, "type");
                } catch (ReflectiveOperationException e) {
                    problems.add("cannot read FenceGateBlock type: " + e.getMessage());
                    return null;
                }
                if (type == null) {
                    problems.add("fence gate has no WoodType");
                    return null;
                }
                return vanillaTemplate(type.name() + "_fence_gate", FenceGateBlock.class,
                        problems, "WoodType." + type.name());
            }
            case "net.minecraft.world.level.block.StairBlock": {
                Block base;
                try {
                    base = (Block) privateField(StairBlock.class, block, "base");
                } catch (ReflectiveOperationException e) {
                    problems.add("cannot read StairBlock base: " + e.getMessage());
                    return null;
                }
                String matched = base == null ? null : stairTemplate(base);
                if (matched != null) {
                    return matched;
                }
                return vanillaTemplate("oak_stairs", StairBlock.class, problems, "StairBlock");
            }
            case "net.minecraft.world.level.block.SlabBlock":
                return vanillaTemplate("oak_slab", SlabBlock.class, problems, "SlabBlock");
            case "net.minecraft.world.level.block.WallBlock":
                return vanillaTemplate("cobblestone_wall", WallBlock.class, problems, "WallBlock");
            default:
                problems.add("block class " + block.getClass().getName()
                        + " is not representable yet (only simple Block and vanilla block variants)");
                return null;
        }
    }

    private static List<String> blockClassProblems(Block block) {
        Class<?> cls = block.getClass();
        if (cls == Block.class) {
            return new ArrayList<>();
        }
        Class<?> base = variantTemplateBase(cls);
        if (base == null) {
            return List.of("block class " + cls.getName()
                    + " is not representable yet (only simple Block and vanilla block variants)");
        }
        return classBehaviorProblems(block.getClass(), base, false);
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
            List<String> problems = new ArrayList<>(blockClassProblems(block));
            Class<?> templateBaseClass = block.getClass() == Block.class
                    ? Block.class
                    : variantTemplateBase(block.getClass());
            String template = templateBaseClass == null
                    ? null
                    : blockTemplate(block, templateBaseClass, problems);
            if (block instanceof EntityBlock || state.hasBlockEntity()) {
                problems.add("block entity is not representable yet");
            }
            Collection<Property<?>> stateProperties = block.getStateDefinition().getProperties();
            if (templateBaseClass == Block.class && !stateProperties.isEmpty()) {
                List<String> names = new ArrayList<>();
                for (Property<?> property : stateProperties) {
                    names.add(property.getName());
                }
                problems.add("block state properties " + names + " are not representable yet");
            }
            boolean forceSolidOn = booleanProperty(block.properties(), "forceSolidOn");
            boolean forceSolidOff = booleanProperty(block.properties(), "forceSolidOff");
            if (forceSolidOff) {
                problems.add("forceSolidOff is not representable");
            } else if (forceSolidOn) {
                Block templateBlock = template == null ? null : vanillaBlock(template);
                if (templateBlock == null
                        || !booleanProperty(templateBlock.properties(), "forceSolidOn")) {
                    problems.add("forceSolidOn is not representable: chosen vanilla template "
                            + (template == null ? "(none)" : template)
                            + " does not enable it");
                }
            }
            String sound = soundBlockId(state);
            if (sound == null) {
                String soundSet = state.getSounds()
                        .map(key -> key.identifier().toString())
                        .orElse("<none>");
                problems.add("block sound set " + soundSet
                        + " is not mapped to a vanilla block sound");
            }
            int mapColor = block.defaultMapColor().id;
            if (mapColor < 0 || mapColor > 61) {
                problems.add("map color id " + mapColor + " is outside Horizon's 0..61 range");
            }
            int light = state.getLightEmission();
            for (BlockState possible : block.getStateDefinition().getPossibleStates()) {
                if (possible.getLightEmission() != light) {
                    problems.add("light emission varies by block state; not representable");
                    break;
                }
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
            registration.template = template;
            registration.properties.put("hardness", block.defaultDestroyTime());
            registration.properties.put("explosion_resistance", block.getExplosionResistance());
            registration.properties.put("requires_tool", state.requiresCorrectToolForDrops());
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
            if (!isNeutralSubclass(blockItem.getClass(), BlockItem.class)) {
                result.omittedBlocks.add(id.toString());
                result.warnings.add("block " + id + ": block item class "
                        + blockItem.getClass().getName()
                        + " overrides behavior and is not representable; block skipped");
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

    private static void populateBlockItemByBlock() {
        // Vanilla fills Item.BY_BLOCK from BlockItem.registerBlocks during registry
        // bootstrap. Mods' BlockItems registered after that are missing from the map,
        // so Block.asItem() (used by CreativeModeTab.Output.accept(Block)) would yield air.
        for (Map.Entry<ResourceKey<Item>, Item> entry : BuiltInRegistries.ITEM.entrySet()) {
            if (entry.getValue() instanceof BlockItem blockItem) {
                blockItem.registerBlocks(Item.BY_BLOCK, blockItem);
            }
        }
    }

    @Override
    public ContentCollection collectContent(Collection<String> namespaces) throws Exception {
        bindComponents(namespaces);
        populateBlockItemByBlock();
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
                if (!isNeutralSubclass(item.getClass(), BlockItem.class)) {
                    result.omittedItems.add(id.toString());
                    result.warnings.add("item " + id + ": BlockItem class "
                            + item.getClass().getName()
                            + " overrides behavior and is not representable; item skipped");
                    continue;
                }
                if (blockId != null) {
                    block = blockId.toString();
                }
            } else if (!itemClassSupported(item.getClass())) {
                List<String> problems = itemClassProblems(item.getClass());
                result.omittedItems.add(id.toString());
                result.warnings.add("item " + id + ": item class "
                        + item.getClass().getName()
                        + " has unrepresentable behavior: " + problems + "; item skipped");
                continue;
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
            if (registry == BuiltInRegistries.ITEM
                    || registry == BuiltInRegistries.BLOCK
                    || registry == BuiltInRegistries.CREATIVE_MODE_TAB) {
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

    private static final Map<String, String> ITEM_TEMPLATES = Map.of(
            "net.minecraft.world.item.Item", "minecraft:stick",
            "net.minecraft.world.item.SwordItem", "minecraft:iron_sword",
            "net.minecraft.world.item.PickaxeItem", "minecraft:iron_pickaxe",
            "net.minecraft.world.item.AxeItem", "minecraft:iron_axe",
            "net.minecraft.world.item.ShovelItem", "minecraft:iron_shovel",
            "net.minecraft.world.item.HoeItem", "minecraft:iron_hoe",
            "net.minecraft.world.item.ShearsItem", "minecraft:shears",
            "net.minecraft.world.item.FishingRodItem", "minecraft:fishing_rod",
            "net.minecraft.world.item.BowItem", "minecraft:bow");

    private static Class<?> itemBaseClass(Class<?> itemClass) {
        for (Class<?> current = itemClass; current != null && current != Object.class; current = current.getSuperclass()) {
            if (ITEM_TEMPLATES.containsKey(current.getName())
                    || current == BlockItem.class) {
                return current;
            }
        }
        return null;
    }

    private static boolean itemClassSupported(Class<?> itemClass) {
        Class<?> base = itemBaseClass(itemClass);
        if (base == null) {
            return false;
        }
        if (base == BlockItem.class) {
            return isNeutralSubclass(itemClass, BlockItem.class);
        }
        return classBehaviorProblems(itemClass, base, true).isEmpty();
    }

    private static List<String> itemClassProblems(Class<?> itemClass) {
        Class<?> base = itemBaseClass(itemClass);
        if (base == null) {
            return List.of("item class " + itemClass.getName()
                    + " is not a supported vanilla item or BlockItem");
        }
        if (base == BlockItem.class) {
            return classBehaviorProblems(itemClass, BlockItem.class, false);
        }
        return classBehaviorProblems(itemClass, base, true);
    }

    private static String templateForItem(Item item) {
        for (Class<?> current = item.getClass(); current != null && current != Object.class; current = current.getSuperclass()) {
            String template = ITEM_TEMPLATES.get(current.getName());
            if (template != null) {
                return template;
            }
            if (current == BlockItem.class) {
                return "minecraft:stick";
            }
        }
        return "minecraft:stick";
    }

    @SuppressWarnings("unchecked")
    private static List<Map.Entry<ResourceKey<CreativeModeTab>, CreativeModeTab>> registeredTabs() {
        List<Map.Entry<ResourceKey<CreativeModeTab>, CreativeModeTab>> tabs = new ArrayList<>();
        if (BuiltInRegistries.CREATIVE_MODE_TAB instanceof MappedRegistry<?> mapped) {
            try {
                Field byValueField = MappedRegistry.class.getDeclaredField("byValue");
                byValueField.setAccessible(true);
                Map<Object, Object> byValue = (Map<Object, Object>) byValueField.get(mapped);
                for (Map.Entry<Object, Object> entry : byValue.entrySet()) {
                    if (!(entry.getKey() instanceof CreativeModeTab tab)
                            || !(entry.getValue() instanceof Holder.Reference<?> holder)) {
                        continue;
                    }
                    ResourceKey<?> key = holder.key();
                    if (key != null) {
                        tabs.add(Map.entry((ResourceKey<CreativeModeTab>) key, tab));
                    }
                }
            } catch (ReflectiveOperationException e) {
                throw new IllegalStateException("Cannot read creative mode tab registry values", e);
            }
        } else {
            for (Map.Entry<ResourceKey<CreativeModeTab>, CreativeModeTab> entry
                    : BuiltInRegistries.CREATIVE_MODE_TAB.entrySet()) {
                tabs.add(entry);
            }
        }
        tabs.sort((a, b) -> a.getKey().identifier().toString()
                .compareTo(b.getKey().identifier().toString()));
        return tabs;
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
        for (Map.Entry<ResourceKey<CreativeModeTab>, CreativeModeTab> entry : registeredTabs()) {
            Identifier id = entry.getKey().identifier();
            if (!namespaces.contains(id.getNamespace())) {
                continue;
            }
            CreativeModeTab tab = entry.getValue();
            tab.buildContents(parameters);
            List<String> tabItems = new ArrayList<>();
            for (ItemStack stack : tab.getDisplayItems()) {
                if (stack == null || stack.isEmpty()) {
                    continue;
                }
                Identifier itemId = BuiltInRegistries.ITEM.getKey(stack.getItem());
                if (itemId != null) {
                    tabItems.add(itemId.toString());
                }
            }
            CreativeTabRegistration registration = new CreativeTabRegistration();
            registration.id = id.toString();
            registration.title = tab.getDisplayName().getString();
            ItemStack icon = tab.getIconItem();
            Identifier iconId = icon == null || icon.isEmpty()
                    ? null
                    : BuiltInRegistries.ITEM.getKey(icon.getItem());
            if (iconId != null) {
                registration.icon = iconId.toString();
            }
            registration.items = tabItems;
            result.creativeTabs.add(registration);
        }
    }
}
