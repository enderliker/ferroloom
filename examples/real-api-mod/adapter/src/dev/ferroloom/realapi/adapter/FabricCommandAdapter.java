package dev.ferroloom.realapi.adapter;

import com.mojang.brigadier.CommandDispatcher;
import com.mojang.brigadier.exceptions.CommandSyntaxException;
import com.mojang.brigadier.tree.CommandNode;

import dev.ferroloom.bridge.BlockRegistration;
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
import net.minecraft.commands.CommandSource;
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
import java.util.Objects;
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

    private static Map<SoundType, String> soundBlockIds;

    private static Map<SoundType, String> soundBlockIds() {
        Map<SoundType, String> map = soundBlockIds;
        if (map != null) {
            return map;
        }
        map = new LinkedHashMap<>();
        map.put(SoundType.EMPTY, "minecraft:water");
        map.put(SoundType.WOOD, "minecraft:oak_planks");
        map.put(SoundType.GRAVEL, "minecraft:gravel");
        map.put(SoundType.GRASS, "minecraft:grass_block");
        map.put(SoundType.LILY_PAD, "minecraft:lily_pad");
        map.put(SoundType.STONE, "minecraft:stone");
        map.put(SoundType.METAL, "minecraft:gold_block");
        map.put(SoundType.GLASS, "minecraft:glass");
        map.put(SoundType.WOOL, "minecraft:white_wool");
        map.put(SoundType.SAND, "minecraft:sand");
        map.put(SoundType.SNOW, "minecraft:snow_block");
        map.put(SoundType.POWDER_SNOW, "minecraft:powder_snow");
        map.put(SoundType.LADDER, "minecraft:ladder");
        map.put(SoundType.ANVIL, "minecraft:anvil");
        map.put(SoundType.SLIME_BLOCK, "minecraft:slime_block");
        map.put(SoundType.HONEY_BLOCK, "minecraft:honey_block");
        map.put(SoundType.WET_GRASS, "minecraft:seagrass");
        map.put(SoundType.CORAL_BLOCK, "minecraft:tube_coral_block");
        map.put(SoundType.BAMBOO, "minecraft:bamboo");
        map.put(SoundType.BAMBOO_SAPLING, "minecraft:bamboo_sapling");
        map.put(SoundType.SCAFFOLDING, "minecraft:scaffolding");
        map.put(SoundType.SWEET_BERRY_BUSH, "minecraft:sweet_berry_bush");
        map.put(SoundType.CROP, "minecraft:wheat");
        map.put(SoundType.HARD_CROP, "minecraft:melon_stem");
        map.put(SoundType.VINE, "minecraft:vine");
        map.put(SoundType.NETHER_WART, "minecraft:nether_wart");
        map.put(SoundType.LANTERN, "minecraft:lantern");
        map.put(SoundType.STEM, "minecraft:crimson_stem");
        map.put(SoundType.NYLIUM, "minecraft:crimson_nylium");
        map.put(SoundType.FUNGUS, "minecraft:crimson_fungus");
        map.put(SoundType.ROOTS, "minecraft:crimson_roots");
        map.put(SoundType.SHROOMLIGHT, "minecraft:shroomlight");
        map.put(SoundType.WEEPING_VINES, "minecraft:weeping_vines");
        map.put(SoundType.TWISTING_VINES, "minecraft:twisting_vines");
        map.put(SoundType.SOUL_SAND, "minecraft:soul_sand");
        map.put(SoundType.SOUL_SOIL, "minecraft:soul_soil");
        map.put(SoundType.BASALT, "minecraft:basalt");
        map.put(SoundType.WART_BLOCK, "minecraft:nether_wart_block");
        map.put(SoundType.NETHERRACK, "minecraft:netherrack");
        map.put(SoundType.NETHER_BRICKS, "minecraft:nether_bricks");
        map.put(SoundType.NETHER_SPROUTS, "minecraft:nether_sprouts");
        map.put(SoundType.NETHER_ORE, "minecraft:nether_quartz_ore");
        map.put(SoundType.BONE_BLOCK, "minecraft:bone_block");
        map.put(SoundType.NETHERITE_BLOCK, "minecraft:netherite_block");
        map.put(SoundType.ANCIENT_DEBRIS, "minecraft:ancient_debris");
        map.put(SoundType.LODESTONE, "minecraft:lodestone");
        map.put(SoundType.CHAIN, "minecraft:iron_chain");
        map.put(SoundType.NETHER_GOLD_ORE, "minecraft:nether_gold_ore");
        map.put(SoundType.GILDED_BLACKSTONE, "minecraft:gilded_blackstone");
        map.put(SoundType.CANDLE, "minecraft:candle");
        map.put(SoundType.AMETHYST, "minecraft:amethyst_block");
        map.put(SoundType.AMETHYST_CLUSTER, "minecraft:amethyst_cluster");
        map.put(SoundType.SMALL_AMETHYST_BUD, "minecraft:small_amethyst_bud");
        map.put(SoundType.MEDIUM_AMETHYST_BUD, "minecraft:large_amethyst_bud");
        map.put(SoundType.LARGE_AMETHYST_BUD, "minecraft:medium_amethyst_bud");
        map.put(SoundType.TUFF, "minecraft:tuff");
        map.put(SoundType.TUFF_BRICKS, "minecraft:tuff_bricks");
        map.put(SoundType.POLISHED_TUFF, "minecraft:polished_tuff");
        map.put(SoundType.CALCITE, "minecraft:calcite");
        map.put(SoundType.DRIPSTONE_BLOCK, "minecraft:dripstone_block");
        map.put(SoundType.POINTED_DRIPSTONE, "minecraft:pointed_dripstone");
        map.put(SoundType.COPPER, "minecraft:copper_block");
        map.put(SoundType.COPPER_BULB, "minecraft:copper_bulb");
        map.put(SoundType.COPPER_GRATE, "minecraft:copper_grate");
        map.put(SoundType.COPPER_GOLEM_STATUE, "minecraft:copper_golem_statue");
        map.put(SoundType.CAVE_VINES, "minecraft:cave_vines");
        map.put(SoundType.SPORE_BLOSSOM, "minecraft:spore_blossom");
        map.put(SoundType.CACTUS_FLOWER, "minecraft:cactus_flower");
        map.put(SoundType.AZALEA, "minecraft:azalea");
        map.put(SoundType.FLOWERING_AZALEA, "minecraft:flowering_azalea");
        map.put(SoundType.MOSS_CARPET, "minecraft:moss_carpet");
        map.put(SoundType.PINK_PETALS, "minecraft:pink_petals");
        map.put(SoundType.LEAF_LITTER, "minecraft:leaf_litter");
        map.put(SoundType.MOSS, "minecraft:moss_block");
        map.put(SoundType.BIG_DRIPLEAF, "minecraft:big_dripleaf");
        map.put(SoundType.SMALL_DRIPLEAF, "minecraft:small_dripleaf");
        map.put(SoundType.ROOTED_DIRT, "minecraft:rooted_dirt");
        map.put(SoundType.HANGING_ROOTS, "minecraft:hanging_roots");
        map.put(SoundType.AZALEA_LEAVES, "minecraft:azalea_leaves");
        map.put(SoundType.SCULK_SENSOR, "minecraft:sculk_sensor");
        map.put(SoundType.SCULK_CATALYST, "minecraft:sculk_catalyst");
        map.put(SoundType.SCULK, "minecraft:sculk");
        map.put(SoundType.SCULK_VEIN, "minecraft:sculk_vein");
        map.put(SoundType.SCULK_SHRIEKER, "minecraft:sculk_shrieker");
        map.put(SoundType.GLOW_LICHEN, "minecraft:glow_lichen");
        map.put(SoundType.DEEPSLATE, "minecraft:deepslate");
        map.put(SoundType.DEEPSLATE_BRICKS, "minecraft:deepslate_bricks");
        map.put(SoundType.DEEPSLATE_TILES, "minecraft:deepslate_tiles");
        map.put(SoundType.POLISHED_DEEPSLATE, "minecraft:polished_deepslate");
        map.put(SoundType.FROGLIGHT, "minecraft:ochre_froglight");
        map.put(SoundType.FROGSPAWN, "minecraft:frogspawn");
        map.put(SoundType.MANGROVE_ROOTS, "minecraft:mangrove_roots");
        map.put(SoundType.MUDDY_MANGROVE_ROOTS, "minecraft:muddy_mangrove_roots");
        map.put(SoundType.MUD, "minecraft:mud");
        map.put(SoundType.MUD_BRICKS, "minecraft:mud_bricks");
        map.put(SoundType.PACKED_MUD, "minecraft:packed_mud");
        map.put(SoundType.HANGING_SIGN, "minecraft:oak_hanging_sign");
        map.put(SoundType.NETHER_WOOD_HANGING_SIGN, "minecraft:crimson_hanging_sign");
        map.put(SoundType.BAMBOO_WOOD_HANGING_SIGN, "minecraft:bamboo_hanging_sign");
        map.put(SoundType.BAMBOO_WOOD, "minecraft:bamboo_planks");
        map.put(SoundType.NETHER_WOOD, "minecraft:crimson_planks");
        map.put(SoundType.CHERRY_WOOD, "minecraft:cherry_planks");
        map.put(SoundType.CHERRY_SAPLING, "minecraft:cherry_sapling");
        map.put(SoundType.CHERRY_LEAVES, "minecraft:cherry_leaves");
        map.put(SoundType.CHERRY_WOOD_HANGING_SIGN, "minecraft:cherry_hanging_sign");
        map.put(SoundType.CHISELED_BOOKSHELF, "minecraft:chiseled_bookshelf");
        map.put(SoundType.SHELF, "minecraft:oak_shelf");
        map.put(SoundType.SUSPICIOUS_SAND, "minecraft:suspicious_sand");
        map.put(SoundType.SUSPICIOUS_GRAVEL, "minecraft:suspicious_gravel");
        map.put(SoundType.DECORATED_POT, "minecraft:decorated_pot");
        map.put(SoundType.DECORATED_POT_CRACKED, "minecraft:decorated_pot");
        map.put(SoundType.TRIAL_SPAWNER, "minecraft:trial_spawner");
        map.put(SoundType.SPONGE, "minecraft:sponge");
        map.put(SoundType.WET_SPONGE, "minecraft:wet_sponge");
        map.put(SoundType.VAULT, "minecraft:vault");
        map.put(SoundType.CREAKING_HEART, "minecraft:creaking_heart");
        map.put(SoundType.HEAVY_CORE, "minecraft:heavy_core");
        map.put(SoundType.COBWEB, "minecraft:cobweb");
        map.put(SoundType.SPAWNER, "minecraft:spawner");
        map.put(SoundType.RESIN, "minecraft:resin_block");
        map.put(SoundType.RESIN_BRICKS, "minecraft:resin_bricks");
        map.put(SoundType.IRON, "minecraft:iron_block");
        map.put(SoundType.DRIED_GHAST, "minecraft:dried_ghast");
        map.put(SoundType.SULFUR, "minecraft:sulfur");
        map.put(SoundType.POTENT_SULFUR, "minecraft:potent_sulfur");
        map.put(SoundType.SULFUR_SPIKE, "minecraft:sulfur_spike");
        map.put(SoundType.CINNABAR, "minecraft:cinnabar");
        map.put(SoundType.SHELF_MUSHROOM, "minecraft:shelf_mushroom");
        map.put(SoundType.POPLAR_LEAVES, "minecraft:red_poplar_leaves");
        map.put(SoundType.STRAW_BED, "minecraft:straw_bed");
        map.put(SoundType.RED_SHRUB, "minecraft:red_shrub");

        soundBlockIds = map;
        return map;
    }

    private static boolean sameSound(SoundType a, SoundType b) {
        return a.getVolume() == b.getVolume()
                && a.getPitch() == b.getPitch()
                && Objects.equals(a.getBreakSound(), b.getBreakSound())
                && Objects.equals(a.getStepSound(), b.getStepSound())
                && Objects.equals(a.getPlaceSound(), b.getPlaceSound())
                && Objects.equals(a.getHitSound(), b.getHitSound())
                && Objects.equals(a.getFallSound(), b.getFallSound());
    }

    private static String soundBlockId(SoundType sound) {
        Map<SoundType, String> ids = soundBlockIds();
        String mapped = ids.get(sound);
        if (mapped != null) {
            return mapped;
        }
        // Custom SoundType instances built from the same events as a vanilla sound
        // are represented by that vanilla block's sound too.
        for (Map.Entry<SoundType, String> entry : ids.entrySet()) {
            if (sameSound(entry.getKey(), sound)) {
                return entry.getValue();
            }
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
