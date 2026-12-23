package dev.ferroloom.realapi.adapter;

import com.mojang.brigadier.CommandDispatcher;
import com.mojang.brigadier.exceptions.CommandSyntaxException;
import com.mojang.brigadier.tree.CommandNode;

import dev.ferroloom.bridge.ContentCollection;
import dev.ferroloom.bridge.ContentRegistration;
import dev.ferroloom.bridge.FabricCommandBridge;
import dev.ferroloom.bridge.FabricContentBridge;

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
import net.minecraft.world.flag.FeatureFlagSet;
import net.minecraft.world.item.CreativeModeTab;
import net.minecraft.world.item.Item;
import net.minecraft.world.item.ItemStack;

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
    private boolean componentsBound;

    @Override
    public void bootstrap() {
        SharedConstants.tryDetectVersion();
        Bootstrap.bootStrap();
        // Fabric API's registry-sync Mixin delays freezing built-in registries until
        // after mod initialization. Without Mixin, reopen them explicitly so mods can
        // register items/blocks as they normally do in onInitialize.
        for (Registry<?> registry : BuiltInRegistries.REGISTRY) {
            if (registry instanceof MappedRegistry<?> mapped) {
                setIntrusiveField(mapped, "frozen", false);
                setIntrusiveField(mapped, "unregisteredIntrusiveHolders", new IdentityHashMap<>());
            }
        }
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
        if (componentsBound) {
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
            if (key != null && namespaces.contains(key.identifier().getNamespace())) {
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
        componentsBound = true;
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

    @Override
    public ContentCollection collectContent(Collection<String> namespaces) throws Exception {
        bindComponents(namespaces);
        ContentCollection result = new ContentCollection();
        for (Map.Entry<ResourceKey<Item>, Item> entry : BuiltInRegistries.ITEM.entrySet()) {
            Identifier id = entry.getKey().identifier();
            if (!namespaces.contains(id.getNamespace())) {
                continue;
            }
            Item item = entry.getValue();
            ItemStack stack = new ItemStack(item);
            result.items.add(new ContentRegistration(
                    "item",
                    id.toString(),
                    item.getClass().getName(),
                    templateForItem(item),
                    item.getDefaultMaxStackSize(),
                    stack.getRarity().name().toLowerCase(Locale.ROOT)));
        }
        captureCreativeTabs(namespaces, result);
        return result;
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
                FeatureFlagSet.of(), true, null);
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
