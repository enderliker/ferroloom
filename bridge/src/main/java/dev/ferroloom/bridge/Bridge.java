package dev.ferroloom.bridge;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;
import com.google.gson.JsonSyntaxException;

import dev.ferroloom.api.CommandHandler;
import dev.ferroloom.api.CommandRequest;
import dev.ferroloom.api.PlayerEvent;
import dev.ferroloom.api.PlayerEventHandler;
import dev.ferroloom.api.internal.Registry;

import java.io.BufferedInputStream;
import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.IOException;
import java.io.InputStream;
import java.io.PrintStream;
import java.math.BigInteger;
import java.net.URL;
import java.net.URLClassLoader;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.TreeMap;
import java.util.UUID;
import java.util.zip.ZipFile;
import java.util.concurrent.ArrayBlockingQueue;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.RejectedExecutionException;
import java.util.concurrent.ThreadPoolExecutor;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;

import net.fabricmc.api.EnvType;
import net.fabricmc.api.ModInitializer;
import net.fabricmc.loader.api.ModContainer;
import net.fabricmc.loader.api.entrypoint.EntrypointContainer;
import net.fabricmc.loader.api.metadata.ModMetadata;
import net.fabricmc.loader.api.metadata.ModOrigin;
import net.fabricmc.loader.impl.FabricLoaderImpl;
import net.fabricmc.loader.impl.launch.FabricLauncherBase;
import net.fabricmc.loader.impl.FormattedException;
import net.fabricmc.loader.impl.metadata.EntrypointMetadata;
import net.fabricmc.loader.impl.metadata.LoaderModMetadata;
import net.fabricmc.loader.impl.transformer.FabricTransformer;
import net.fabricmc.loader.impl.util.log.Log;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

/**
 * Runs Fabric Loader (without Knot or Mixin) inside the bridge JVM and speaks the
 * FerroLoom NDJSON protocol on stdout.
 */
final class Bridge {
    static final String BRIDGE_VERSION = "0.2.0";
    static final int PROTOCOL_VERSION = 6;
    static final String GAME_CLASSPATH_ENV = "FERROLOOM_GAME_CLASSPATH";
    static final String CONTENT_REPORT_ENV = "FERROLOOM_CONTENT_REPORT";
    static final String FABRIC_ADAPTER_CLASS = "dev.ferroloom.realapi.adapter.FabricCommandAdapter";
    private static final String ENTRYPOINT_STAGE = "main";
    private static final int MAX_PROTOCOL_LINE_BYTES = 16 * 1024;
    private static final int MAX_ARGS_BYTES = 1024;
    private static final int MAX_ARGS_COUNT = 32;
    private static final int MAX_REPLY_BYTES = 4096;
    private static final int MAX_ERROR_BYTES = 512;
    private static final int COMMAND_POOL_THREADS = 2;
    private static final int COMMAND_QUEUE_CAPACITY = 16;
    private static final int EVENT_POOL_THREADS = 1;
    private static final int EVENT_QUEUE_CAPACITY = 32;
    private static final int ITEM_USE_POOL_THREADS = 1;
    private static final int ITEM_USE_QUEUE_CAPACITY = 16;
    private static final int MAX_PLAYER_NAME_BYTES = 64;
    private static final int MAX_EVENT_MESSAGES = 16;
    private static final int MAX_ITEM_ID_BYTES = 128;
    private static final int MAX_ITEM_USE_MESSAGES = 16;
    private static final int MAX_ITEM_ACTIONS = 16;

    private final BridgeOptions options;
    private final Protocol protocol;
    private final Logger logger;
    private FabricCommandBridge fabricCommandBridge;
    private FabricContentBridge fabricContentBridge;
    private final AtomicBoolean shuttingDown = new AtomicBoolean(false);
    private final AtomicBoolean ready = new AtomicBoolean(false);
    private final ThreadPoolExecutor commandPool = new ThreadPoolExecutor(
            COMMAND_POOL_THREADS,
            COMMAND_POOL_THREADS,
            0L,
            TimeUnit.MILLISECONDS,
            new ArrayBlockingQueue<>(COMMAND_QUEUE_CAPACITY),
            runnable -> {
                Thread thread = new Thread(runnable, "ferroloom-command");
                thread.setDaemon(true);
                return thread;
            },
            new ThreadPoolExecutor.AbortPolicy());
    private final ThreadPoolExecutor eventPool = new ThreadPoolExecutor(
            EVENT_POOL_THREADS,
            EVENT_POOL_THREADS,
            0L,
            TimeUnit.MILLISECONDS,
            new ArrayBlockingQueue<>(EVENT_QUEUE_CAPACITY),
            runnable -> {
                Thread thread = new Thread(runnable, "ferroloom-event");
                thread.setDaemon(true);
                return thread;
            },
            new ThreadPoolExecutor.AbortPolicy());
    private final ThreadPoolExecutor itemUsePool = new ThreadPoolExecutor(
            ITEM_USE_POOL_THREADS,
            ITEM_USE_POOL_THREADS,
            0L,
            TimeUnit.MILLISECONDS,
            new ArrayBlockingQueue<>(ITEM_USE_QUEUE_CAPACITY),
            runnable -> {
                Thread thread = new Thread(runnable, "ferroloom-item-use");
                thread.setDaemon(true);
                return thread;
            },
            new ThreadPoolExecutor.AbortPolicy());

    Bridge(BridgeOptions options, PrintStream protocolOut) {
        this.options = options;
        this.protocol = new Protocol(protocolOut);
        this.logger = LoggerFactory.getLogger("ferroloom-bridge");
    }

    void run() {
        Log.init(new BridgeLogHandler(System.err));
        Log.configureBuiltin(false, false);

        protocol.hello(BRIDGE_VERSION, System.getProperty("java.version"), FabricLoaderImpl.VERSION);
        startStdinListener();

        try {
            Files.createDirectories(options.gameDir);
            System.setProperty("fabric.modsFolder", options.modsDir.toString());
            ClassLoader gameClassLoader = createGameClassLoader(options.envType);
            boolean fabricAdapter = gameClassLoader != null;
            BridgeGameProvider provider = new BridgeGameProvider(options.gameDir, fabricAdapter);
            BridgeLauncher launcher = new BridgeLauncher(
                    options.envType,
                    provider,
                    gameClassLoader != null ? gameClassLoader : Bridge.class.getClassLoader());
            Thread.currentThread().setContextClassLoader(launcher.getTargetClassLoader());
            FabricLoaderImpl loader = FabricLoaderImpl.INSTANCE;
            loader.setGameProvider(provider);
            provider.initialize(launcher);
            loader.load();
            loader.freeze();
            AccessTweakers.Result tweakers = AccessTweakers.load(
                    loader,
                    FabricLauncherBase.getLauncher().getMappingConfiguration().getRuntimeNamespace());
            logger.info("Access class tweakers loaded: {} file(s), {} target class(es)",
                    tweakers.files(), tweakers.targets());
            if (fabricAdapter) {
                Class<?> adapterClass = Class.forName(FABRIC_ADAPTER_CLASS, true, gameClassLoader);
                fabricCommandBridge = (FabricCommandBridge) adapterClass.getDeclaredConstructor().newInstance();
                if (fabricCommandBridge instanceof FabricContentBridge contentBridge) {
                    fabricContentBridge = contentBridge;
                }
                fabricCommandBridge.bootstrap();
                logger.info("Fabric command adapter active ({})", FABRIC_ADAPTER_CLASS);
            }
            discoverAndRunEntrypoints(loader);
        } catch (FormattedException e) {
            String message = describe(e);
            logger.error("Fabric Loader failed to load mods: {}", message, e);
            protocol.error("MOD_RESOLUTION", message, null, null, null);
        } catch (Throwable t) {
            String message = describe(t);
            logger.error("Bridge failed during startup: {}", message, t);
            protocol.error("BRIDGE_FAILURE", message, null, null, null);
        }

        awaitForever();
    }

    private void discoverAndRunEntrypoints(FabricLoaderImpl loader) {
        List<ModContainer> userMods = new ArrayList<>();
        for (ModContainer mod : loader.getAllMods()) {
            if (isUserMod(mod)) {
                userMods.add(mod);
            }
        }
        userMods.sort(Comparator.comparing(mod -> mod.getMetadata().getId()));

        for (ModContainer mod : userMods) {
            ModMetadata metadata = mod.getMetadata();
            Map<String, List<String>> entrypoints = collectEntrypoints(metadata);
            protocol.modDiscovered(
                    metadata.getId(),
                    metadata.getVersion().getFriendlyString(),
                    metadata.getName(),
                    entrypoints);
        }

        boolean failed = false;
        for (EntrypointContainer<ModInitializer> container
                : loader.getEntrypointContainers(ENTRYPOINT_STAGE, ModInitializer.class)) {
            String modId = container.getProvider().getMetadata().getId();
            String definition = container.getDefinition();
            protocol.entrypointBegin(modId, ENTRYPOINT_STAGE, definition);
            try {
                ModInitializer entrypoint = container.getEntrypoint();
                entrypoint.onInitialize();
                protocol.entrypointOk(modId, ENTRYPOINT_STAGE, definition);
            } catch (Throwable t) {
                failed = true;
                String message = describe(t);
                logger.error("Entrypoint '{}' failed for mod {} at {}: {}",
                        ENTRYPOINT_STAGE, modId, definition, message, t);
                protocol.error("ENTRYPOINT_FAILED", message, modId, ENTRYPOINT_STAGE, definition);
            }
        }

        if (!failed && fabricCommandBridge != null) {
            try {
                List<String> commands = fabricCommandBridge.initializeCommands();
                protocol.fabricCommands(commands);
                logger.info("Fabric command registration callbacks registered {} root command(s)", commands.size());
            } catch (Throwable t) {
                failed = true;
                String message = describe(t);
                logger.error("Fabric command registration callbacks failed: {}", message, t);
                protocol.error("FABRIC_API_FAILED", message, null, null, null);
            }
        }

        if (!failed && fabricContentBridge != null) {
            try {
                Set<String> namespaces = new LinkedHashSet<>();
                for (ModContainer mod : userMods) {
                    namespaces.addAll(modNamespaces(mod));
                }
                List<String> items = fabricContentBridge.collectItemBehaviors(namespaces);
                List<String> normalized = new ArrayList<>();
                for (String item : items) {
                    String id = normalize(item, MAX_ITEM_ID_BYTES).text();
                    if (isValidItemId(id) && !normalized.contains(id)) {
                        normalized.add(id);
                    } else if (!id.isEmpty()) {
                        logger.warn("Ignoring invalid item behavior id: {}", id);
                    }
                }
                protocol.fabricItemBehaviors(normalized);
                logger.info("Fabric item behaviors collected: {} item(s)", normalized.size());
            } catch (Throwable t) {
                failed = true;
                String message = describe(t);
                logger.error("Item behavior collection failed: {}", message, t);
                protocol.error("FABRIC_API_FAILED", message, null, null, null);
            }
        }

        if (!failed && fabricContentBridge != null) {
            try {
                writeContentReport(userMods);
            } catch (Throwable t) {
                failed = true;
                String message = describe(t);
                logger.error("Content report collection failed: {}", message, t);
                protocol.error("CONTENT_REPORT_FAILED", message, null, null, null);
            }
        }

        if (!failed) {
            Registry.freeze();
            ready.set(true);
            protocol.ready(userMods.size());
        }
    }

    private void writeContentReport(List<ModContainer> userMods) throws Exception {
        String reportPath = System.getenv(CONTENT_REPORT_ENV);
        if (reportPath == null || reportPath.isBlank()) {
            return;
        }
        JsonArray modsArray = new JsonArray();
        for (ModContainer mod : userMods) {
            ModMetadata metadata = mod.getMetadata();
            Set<String> namespaces = modNamespaces(mod);
            ContentCollection collection = fabricContentBridge.collectContent(namespaces);

            JsonObject content = new JsonObject();
            JsonArray items = new JsonArray();
            for (ContentRegistration registration : collection.items) {
                JsonObject item = new JsonObject();
                item.addProperty("kind", registration.kind);
                item.addProperty("id", registration.id);
                item.addProperty("javaClass", registration.javaClass);
                item.addProperty("template", registration.template);
                if (registration.maxStackSize != null) {
                    item.addProperty("maxStackSize", registration.maxStackSize);
                }
                if (registration.rarity != null) {
                    item.addProperty("rarity", registration.rarity);
                }
                if (registration.block != null) {
                    item.addProperty("block", registration.block);
                }
                items.add(item);
            }
            content.add("items", items);
            JsonArray blocks = new JsonArray();
            for (BlockRegistration registration : collection.blocks) {
                JsonObject block = new JsonObject();
                block.addProperty("kind", registration.kind);
                block.addProperty("id", registration.id);
                block.addProperty("javaClass", registration.javaClass);
                block.addProperty("template", registration.template);
                JsonObject properties = new JsonObject();
                for (Map.Entry<String, Object> property : registration.properties.entrySet()) {
                    Object value = property.getValue();
                    if (value instanceof Number number) {
                        properties.addProperty(property.getKey(), number);
                    } else if (value instanceof Boolean bool) {
                        properties.addProperty(property.getKey(), bool);
                    } else if (value != null) {
                        properties.addProperty(property.getKey(), value.toString());
                    }
                }
                block.add("properties", properties);
                block.addProperty("hasBlockItem", registration.hasBlockItem);
                if (registration.blockItemId != null) {
                    block.addProperty("blockItemId", registration.blockItemId);
                }
                block.addProperty(
                        "useBlockDescriptionPrefix", registration.useBlockDescriptionPrefix);
                if (registration.maxStackSize != null) {
                    block.addProperty("maxStackSize", registration.maxStackSize);
                }
                if (registration.rarity != null) {
                    block.addProperty("rarity", registration.rarity);
                }
                JsonArray warnings = new JsonArray();
                for (String warning : registration.warnings) {
                    warnings.add(warning);
                }
                block.add("warnings", warnings);
                blocks.add(block);
            }
            content.add("blocks", blocks);
            JsonArray warnings = new JsonArray();
            for (String warning : collection.warnings) {
                warnings.add(warning);
                logger.warn("content warning: {}", warning);
            }
            content.add("warnings", warnings);
            JsonArray omittedItems = new JsonArray();
            for (String id : collection.omittedItems) {
                omittedItems.add(id);
            }
            content.add("omittedItems", omittedItems);
            JsonArray omittedBlocks = new JsonArray();
            for (String id : collection.omittedBlocks) {
                omittedBlocks.add(id);
            }
            content.add("omittedBlocks", omittedBlocks);
            JsonObject unsupportedRegistries = new JsonObject();
            for (Map.Entry<String, List<String>> entry
                    : collection.unsupportedRegistries.entrySet()) {
                JsonArray ids = new JsonArray();
                for (String id : entry.getValue()) {
                    ids.add(id);
                }
                unsupportedRegistries.add(entry.getKey(), ids);
            }
            content.add("unsupportedRegistries", unsupportedRegistries);
            JsonObject creativeTabs = new JsonObject();
            for (Map.Entry<String, List<String>> entry : collection.creativeTabItems.entrySet()) {
                JsonArray tabItems = new JsonArray();
                for (String id : entry.getValue()) {
                    tabItems.add(id);
                }
                creativeTabs.add(entry.getKey(), tabItems);
            }
            content.add("creativeTabItems", creativeTabs);
            JsonArray customCreativeTabs = new JsonArray();
            for (CreativeTabRegistration registration : collection.creativeTabs) {
                JsonObject tab = new JsonObject();
                tab.addProperty("id", registration.id);
                tab.addProperty("title", registration.title);
                if (registration.icon != null) {
                    tab.addProperty("icon", registration.icon);
                }
                JsonArray tabItems = new JsonArray();
                for (String itemId : registration.items) {
                    tabItems.add(itemId);
                }
                tab.add("items", tabItems);
                customCreativeTabs.add(tab);
            }
            content.add("creativeTabs", customCreativeTabs);

            JsonObject modObject = new JsonObject();
            modObject.addProperty("id", metadata.getId());
            modObject.addProperty("version", metadata.getVersion().getFriendlyString());
            modObject.addProperty("name", metadata.getName());
            JsonArray namespaceArray = new JsonArray();
            for (String namespace : namespaces) {
                namespaceArray.add(namespace);
            }
            modObject.add("namespaces", namespaceArray);
            modObject.add("content", content);
            modsArray.add(modObject);
        }
        JsonObject root = new JsonObject();
        root.add("mods", modsArray);

        Path path = Paths.get(reportPath).toAbsolutePath().normalize();
        if (path.getParent() != null) {
            Files.createDirectories(path.getParent());
        }
        Files.writeString(path, root.toString(), StandardCharsets.UTF_8);
        logger.info("content report written: {} ({} mod(s))", path, userMods.size());
    }

    private static Set<String> modNamespaces(ModContainer mod) {
        Set<String> namespaces = new LinkedHashSet<>();
        namespaces.add(mod.getMetadata().getId());
        for (Path origin : mod.getOrigin().getPaths()) {
            if (!Files.isRegularFile(origin)) {
                continue;
            }
            try (ZipFile jar = new ZipFile(origin.toFile())) {
                jar.stream().forEach(entry -> {
                    String name = entry.getName();
                    if (!entry.isDirectory()
                            && (name.startsWith("assets/") || name.startsWith("data/"))) {
                        String[] parts = name.split("/", 3);
                        // "c" stays visible so content/unsupported registries and
                        // convention tags are validated; the content generator keeps
                        // it out of the manifest's claimed namespaces.
                        if (parts.length == 3 && !parts[1].isEmpty()
                                && !"minecraft".equals(parts[1])) {
                            namespaces.add(parts[1]);
                        }
                    }
                });
            } catch (IOException ignored) {
                // Non-jar origins fall back to the mod id.
            }
        }
        return namespaces;
    }

    private static ClassLoader createGameClassLoader(EnvType envType) {
        String classpath = System.getenv(GAME_CLASSPATH_ENV);
        if (classpath == null || classpath.isBlank()) {
            return null;
        }
        List<URL> urls = new ArrayList<>();
        for (String entry : classpath.split(File.pathSeparator)) {
            if (entry.isBlank()) {
                continue;
            }
            Path path = Paths.get(entry).toAbsolutePath().normalize();
            if (!Files.exists(path)) {
                throw new IllegalArgumentException(
                        GAME_CLASSPATH_ENV + " entry does not exist: " + path);
            }
            try {
                urls.add(path.toUri().toURL());
            } catch (IOException e) {
                throw new RuntimeException("Invalid classpath entry " + path, e);
            }
        }
        if (urls.isEmpty()) {
            return null;
        }
        return new GameClassLoader(urls.toArray(URL[]::new), Bridge.class.getClassLoader(), envType);
    }

    /** Game class loader that applies Fabric Loader's access class tweaks before defining. */
    private static final class GameClassLoader extends URLClassLoader {
        private final EnvType envType;

        GameClassLoader(URL[] urls, ClassLoader parent, EnvType envType) {
            super(urls, parent);
            this.envType = envType;
        }

        @Override
        protected Class<?> findClass(String name) throws ClassNotFoundException {
            URL resource = findResource(name.replace('.', '/') + ".class");
            if (resource == null) {
                throw new ClassNotFoundException(name);
            }
            byte[] bytes;
            try (InputStream in = resource.openStream()) {
                bytes = in.readAllBytes();
            } catch (IOException e) {
                throw new ClassNotFoundException(name, e);
            }
            try {
                bytes = FabricTransformer.transform(false, envType, name, bytes);
            } catch (RuntimeException e) {
                throw new ClassNotFoundException("Failed to transform class " + name, e);
            }
            definePackageIfNeeded(name);
            return defineClass(name, bytes, 0, bytes.length);
        }

        private void definePackageIfNeeded(String name) {
            int dot = name.lastIndexOf('.');
            if (dot <= 0) {
                return;
            }
            String packageName = name.substring(0, dot);
            if (getDefinedPackage(packageName) != null) {
                return;
            }
            try {
                definePackage(packageName, null, null, null, null, null, null, null);
            } catch (IllegalArgumentException ignored) {
                // Another class in the same package defined it concurrently.
            }
        }
    }

    private static boolean isUserMod(ModContainer mod) {
        ModMetadata metadata = mod.getMetadata();
        if (!"fabric".equals(metadata.getType())) {
            return false;
        }
        if (FabricLoaderImpl.MOD_ID.equals(metadata.getId())) {
            return false;
        }
        ModOrigin origin = mod.getOrigin();
        return origin.getKind() == ModOrigin.Kind.PATH;
    }

    private static Map<String, List<String>> collectEntrypoints(ModMetadata metadata) {
        Map<String, List<String>> result = new TreeMap<>();
        if (metadata instanceof LoaderModMetadata loaderMetadata) {
            for (String key : loaderMetadata.getEntrypointKeys()) {
                List<String> values = new ArrayList<>();
                for (EntrypointMetadata entrypoint : loaderMetadata.getEntrypoints(key)) {
                    values.add(entrypoint.getValue());
                }
                if (!values.isEmpty()) {
                    result.put(key, values);
                }
            }
        }
        return result;
    }

    private void startStdinListener() {
        Thread thread = new Thread(this::readStdin, "ferroloom-stdin");
        thread.setDaemon(true);
        thread.start();
    }

    private record StdinLine(String text, boolean tooLong) {
    }

    private static StdinLine readLineBounded(InputStream in, int maxBytes) throws IOException {
        ByteArrayOutputStream bytes = new ByteArrayOutputStream();
        boolean tooLong = false;
        boolean any = false;
        int next;
        while ((next = in.read()) != -1) {
            any = true;
            if (next == '\n') {
                break;
            }
            if (next == '\r') {
                continue;
            }
            if (!tooLong) {
                if (bytes.size() >= maxBytes) {
                    tooLong = true;
                    bytes.reset();
                } else {
                    bytes.write(next);
                }
            }
        }
        if (!any) {
            return null;
        }
        String text = tooLong ? "" : bytes.toString(StandardCharsets.UTF_8);
        return new StdinLine(text, tooLong);
    }

    private static String stringValue(JsonElement element) {
        if (element == null || !element.isJsonPrimitive() || !element.getAsJsonPrimitive().isString()) {
            return null;
        }
        return element.getAsString();
    }

    private void readStdin() {
        try (InputStream in = new BufferedInputStream(System.in)) {
            while (true) {
                StdinLine line = readLineBounded(in, MAX_PROTOCOL_LINE_BYTES);
                if (line == null) {
                    shutdown("stdin_eof", 0);
                    return;
                }
                if (line.tooLong()) {
                    protocol.error(
                            "PROTOCOL",
                            "stdin line exceeds " + MAX_PROTOCOL_LINE_BYTES + " bytes",
                            null,
                            null,
                            null);
                    continue;
                }
                String trimmed = line.text().trim();
                if (trimmed.isEmpty()) {
                    continue;
                }

                JsonElement parsed;
                try {
                    parsed = JsonParser.parseString(trimmed);
                } catch (JsonSyntaxException e) {
                    protocol.error("PROTOCOL", "invalid JSON on stdin", null, null, null);
                    continue;
                }
                if (!parsed.isJsonObject()) {
                    protocol.error("PROTOCOL", "top-level JSON value is not an object", null, null, null);
                    continue;
                }
                JsonObject object = parsed.getAsJsonObject();
                String type = stringValue(object.get("type"));
                if ("shutdown".equals(type)) {
                    shutdown("requested", 0);
                    return;
                }
                if ("command_request".equals(type)) {
                    handleCommandRequest(object);
                    continue;
                }
                if ("event_request".equals(type)) {
                    handleEventRequest(object);
                    continue;
                }
                if ("item_use_request".equals(type)) {
                    handleItemUseRequest(object);
                    continue;
                }

                String preview = trimmed.length() > 200 ? trimmed.substring(0, 200) + "..." : trimmed;
                protocol.error("PROTOCOL", "unknown command: " + preview, null, null, null);
            }
        } catch (Throwable t) {
            logger.error("Stdin reader failed", t);
            shutdown("stdin_error", 1);
        }
    }

    private void handleCommandRequest(JsonObject object) {
        Long id = parseRequestId(object.get("id"));
        if (id == null) {
            logger.warn("Ignoring command_request without a valid positive id");
            return;
        }

        String command = stringValue(object.get("command"));
        List<String> args = new ArrayList<>();
        int sourcePermissionLevel = 0;
        CommandPlayerContext playerContext = null;
        try {
            if (command == null) {
                throw new IllegalArgumentException("command must be a string");
            }
            Registry.validateCommand(command);
            JsonElement argsElement = object.get("args");
            if (argsElement == null || !argsElement.isJsonArray()) {
                throw new IllegalArgumentException("args must be an array");
            }
            JsonArray array = argsElement.getAsJsonArray();
            if (array.size() > MAX_ARGS_COUNT) {
                throw new IllegalArgumentException("too many arguments");
            }
            int totalBytes = 0;
            for (JsonElement element : array) {
                String arg = stringValue(element);
                if (arg == null) {
                    throw new IllegalArgumentException("args must contain only strings");
                }
                if (arg.codePoints().anyMatch(Character::isISOControl)) {
                    throw new IllegalArgumentException("argument contains control characters");
                }
                totalBytes += arg.getBytes(StandardCharsets.UTF_8).length;
                if (totalBytes > MAX_ARGS_BYTES) {
                    throw new IllegalArgumentException("arguments are too long");
                }
                args.add(arg);
            }
            JsonElement sourcePermissionElement = object.get("sourcePermissionLevel");
            if (sourcePermissionElement != null && !sourcePermissionElement.isJsonNull()) {
                sourcePermissionLevel = parseBoundedInt(
                        sourcePermissionElement, "sourcePermissionLevel", 0, 4);
            }
            playerContext = parseCommandPlayerContext(object.get("player"));
        } catch (IllegalArgumentException e) {
            String message = e.getMessage() == null ? "invalid command_request" : e.getMessage();
            protocol.commandResponseError(id, "BAD_REQUEST", normalize(message, MAX_ERROR_BYTES).text());
            return;
        }

        if (!ready.get()) {
            protocol.commandResponseError(id, "NOT_READY", "bridge is not ready");
            return;
        }
        boolean fabricCommand = fabricCommandBridge != null
                && fabricCommandBridge.hasCommand(command);
        CommandHandler handler = fabricCommand ? null : Registry.lookup(command);
        if (!fabricCommand && handler == null) {
            protocol.commandResponseError(id, "UNKNOWN_COMMAND", "no handler registered for " + command);
            return;
        }
        if (fabricCommand) {
            final int sourceLevel = sourcePermissionLevel;
            final CommandPlayerContext player = playerContext;
            try {
                commandPool.execute(() -> executeFabricCommand(id, command, args, sourceLevel, player));
            } catch (RejectedExecutionException e) {
                protocol.commandResponseError(id, "BUSY", "handler pool and queue are full");
            }
            return;
        }
        CommandRequest request = new CommandRequest(id, command, args);
        try {
            commandPool.execute(() -> executeCommand(handler, request));
        } catch (RejectedExecutionException e) {
            protocol.commandResponseError(id, "BUSY", "handler pool and queue are full");
        }
    }

    private void executeFabricCommand(
            long id,
            String command,
            List<String> args,
            int sourcePermissionLevel,
            CommandPlayerContext playerContext) {
        try {
            String line = args.isEmpty() ? command : command + " " + String.join(" ", args);
            List<String> messages = fabricCommandBridge.execute(
                    line, sourcePermissionLevel, playerContext);
            List<String> nonEmpty = new ArrayList<>();
            for (String message : messages) {
                if (message != null && !message.isBlank()) {
                    nonEmpty.add(message);
                }
            }
            String combined = String.join("\n", nonEmpty);
            NormalizedText normalized = normalize(combined, MAX_REPLY_BYTES);
            if (normalized.text().isEmpty()) {
                protocol.commandResponseError(id, "EMPTY_REPLY", "Fabric command produced no chat message");
                return;
            }
            protocol.commandResponseOk(id, normalized.text(), normalized.truncated());
        } catch (CommandUnsupportedContextException e) {
            logger.warn("Fabric command '{}' touched unsupported context (request id={}): {}",
                    command, id, e.getMessage());
            protocol.commandResponseError(
                    id, "UNSUPPORTED_CONTEXT", normalize(e.getMessage(), MAX_ERROR_BYTES).text());
        } catch (Throwable t) {
            logger.error("Fabric command '{}' failed (request id={})", command, id, t);
            String detail = t.getClass().getName();
            if (t.getMessage() != null && !t.getMessage().isEmpty()) {
                detail += ": " + t.getMessage();
            }
            protocol.commandResponseError(id, "HANDLER_FAILED", normalize(detail, MAX_ERROR_BYTES).text());
        }
    }

    private void handleEventRequest(JsonObject object) {
        Long id = parseRequestId(object.get("id"));
        if (id == null) {
            logger.warn("Ignoring event_request without a valid positive id");
            return;
        }

        PlayerEvent.Kind kind;
        long playerSession;
        UUID playerUuid;
        String playerName;
        try {
            String eventName = stringValue(object.get("event"));
            if ("player_join".equals(eventName)) {
                kind = PlayerEvent.Kind.JOIN;
            } else if ("player_leave".equals(eventName)) {
                kind = PlayerEvent.Kind.LEAVE;
            } else {
                throw new IllegalArgumentException("event must be player_join or player_leave");
            }
            Long parsedSession = parseRequestId(object.get("playerSession"));
            if (parsedSession == null) {
                throw new IllegalArgumentException("playerSession must be a positive integer");
            }
            playerSession = parsedSession;
            JsonElement playerElement = object.get("player");
            if (playerElement == null || !playerElement.isJsonObject()) {
                throw new IllegalArgumentException("player must be an object");
            }
            JsonObject player = playerElement.getAsJsonObject();
            String uuidText = stringValue(player.get("uuid"));
            if (uuidText == null) {
                throw new IllegalArgumentException("player.uuid must be a string");
            }
            try {
                playerUuid = UUID.fromString(uuidText);
            } catch (IllegalArgumentException e) {
                throw new IllegalArgumentException("player.uuid is not a valid UUID");
            }
            playerName = stringValue(player.get("name"));
            if (playerName == null || playerName.isEmpty()) {
                throw new IllegalArgumentException("player.name must be a non-empty string");
            }
            if (playerName.getBytes(StandardCharsets.UTF_8).length > MAX_PLAYER_NAME_BYTES) {
                throw new IllegalArgumentException("player.name is too long");
            }
            if (playerName.codePoints().anyMatch(Character::isISOControl)) {
                throw new IllegalArgumentException("player.name contains control characters");
            }
        } catch (IllegalArgumentException e) {
            String message = e.getMessage() == null ? "invalid event_request" : e.getMessage();
            protocol.eventResponseError(id, "BAD_REQUEST", normalize(message, MAX_ERROR_BYTES).text());
            return;
        }

        if (!ready.get()) {
            protocol.eventResponseError(id, "NOT_READY", "bridge is not ready");
            return;
        }
        List<PlayerEventHandler> handlers = Registry.playerEventHandlers(kind);
        if (handlers.isEmpty()) {
            protocol.eventResponseOk(id, List.of());
            return;
        }
        PlayerEvent event = new PlayerEvent(id, kind, playerSession, playerUuid, playerName);
        try {
            eventPool.execute(() -> executePlayerEvent(handlers, event));
        } catch (RejectedExecutionException e) {
            protocol.eventResponseError(id, "BUSY", "event handler pool and queue are full");
        }
    }

    private void executePlayerEvent(List<PlayerEventHandler> handlers, PlayerEvent event) {
        List<String> messages = new ArrayList<>();
        int budget = MAX_PROTOCOL_LINE_BYTES - 512;
        int used = 0;
        for (PlayerEventHandler handler : handlers) {
            try {
                String raw = handler.handle(event);
                if (raw == null) {
                    continue;
                }
                NormalizedText normalized = normalize(raw, MAX_REPLY_BYTES);
                if (normalized.text().isEmpty()) {
                    continue;
                }
                if (messages.size() >= MAX_EVENT_MESSAGES) {
                    logger.warn("Player event handler messages exceeded the per-event limit; ignoring extra messages");
                    break;
                }
                int size = Json.quote(normalized.text()).getBytes(StandardCharsets.UTF_8).length + 1;
                if (used + size > budget) {
                    logger.warn("Player event handler messages exceeded the response size limit; ignoring extra messages");
                    break;
                }
                messages.add(normalized.text());
                used += size;
            } catch (Throwable t) {
                logger.error("Player event handler failed (event={} id={} player={} session={})",
                        event.kind(), event.id(), event.playerName(), event.playerSessionId(), t);
            }
        }
        protocol.eventResponseOk(event.id(), messages);
    }

    private static boolean isValidItemId(String id) {
        if (id == null || id.isEmpty()) {
            return false;
        }
        if (id.getBytes(StandardCharsets.UTF_8).length > MAX_ITEM_ID_BYTES) {
            return false;
        }
        int colon = id.indexOf(':');
        if (colon <= 0 || colon != id.lastIndexOf(':') || colon == id.length() - 1) {
            return false;
        }
        String namespace = id.substring(0, colon);
        String path = id.substring(colon + 1);
        for (int i = 0; i < namespace.length(); i++) {
            char ch = namespace.charAt(i);
            if (!((ch >= 'a' && ch <= 'z') || (ch >= '0' && ch <= '9')
                    || ch == '_' || ch == '-' || ch == '.')) {
                return false;
            }
        }
        for (int i = 0; i < path.length(); i++) {
            char ch = path.charAt(i);
            if (!((ch >= 'a' && ch <= 'z') || (ch >= '0' && ch <= '9')
                    || ch == '_' || ch == '-' || ch == '.' || ch == '/')) {
                return false;
            }
        }
        return true;
    }

    private record ItemUseRequest(
            long id, String item, String hand, UUID playerUuid, String playerName, int[] playerPos) {
    }

    private void handleItemUseRequest(JsonObject object) {
        Long id = parseRequestId(object.get("id"));
        if (id == null) {
            logger.warn("Ignoring item_use_request without a valid positive id");
            return;
        }

        ItemUseRequest request;
        try {
            String item = stringValue(object.get("item"));
            if (!isValidItemId(item)) {
                throw new IllegalArgumentException("item must be a valid namespaced item id");
            }
            String hand = stringValue(object.get("hand"));
            if (!"main".equals(hand) && !"off".equals(hand)) {
                throw new IllegalArgumentException("hand must be main or off");
            }
            JsonElement playerElement = object.get("player");
            if (playerElement == null || !playerElement.isJsonObject()) {
                throw new IllegalArgumentException("player must be an object");
            }
            JsonObject player = playerElement.getAsJsonObject();
            String uuidText = stringValue(player.get("uuid"));
            if (uuidText == null) {
                throw new IllegalArgumentException("player.uuid must be a string");
            }
            UUID playerUuid;
            try {
                playerUuid = UUID.fromString(uuidText);
            } catch (IllegalArgumentException e) {
                throw new IllegalArgumentException("player.uuid is not a valid UUID");
            }
            String playerName = stringValue(player.get("name"));
            if (playerName == null || playerName.isEmpty()) {
                playerName = playerUuid.toString();
            }
            if (playerName.getBytes(StandardCharsets.UTF_8).length > MAX_PLAYER_NAME_BYTES
                    || playerName.codePoints().anyMatch(Character::isISOControl)) {
                throw new IllegalArgumentException("player.name is invalid");
            }
            JsonElement posElement = object.get("pos");
            if (posElement == null || !posElement.isJsonArray()) {
                throw new IllegalArgumentException("pos must be an array of 3 integers");
            }
            JsonArray posArray = posElement.getAsJsonArray();
            if (posArray.size() != 3) {
                throw new IllegalArgumentException("pos must be an array of 3 integers");
            }
            int[] playerPos = new int[3];
            for (int index = 0; index < 3; index++) {
                JsonElement coordinate = posArray.get(index);
                if (coordinate == null || !coordinate.isJsonPrimitive()
                        || !coordinate.getAsJsonPrimitive().isNumber()) {
                    throw new IllegalArgumentException("pos must be an array of 3 integers");
                }
                try {
                    BigInteger value = coordinate.getAsBigInteger();
                    playerPos[index] = value.intValueExact();
                } catch (ArithmeticException | NumberFormatException e) {
                    throw new IllegalArgumentException("pos coordinate is outside int range");
                }
            }
            request = new ItemUseRequest(id, item, hand, playerUuid, playerName, playerPos);
        } catch (IllegalArgumentException e) {
            String message = e.getMessage() == null ? "invalid item_use_request" : e.getMessage();
            protocol.itemUseResponseError(id, "BAD_REQUEST", normalize(message, MAX_ERROR_BYTES).text());
            return;
        }

        if (!ready.get()) {
            protocol.itemUseResponseError(id, "NOT_READY", "bridge is not ready");
            return;
        }
        if (fabricContentBridge == null) {
            protocol.itemUseResponseError(
                    id, "UNSUPPORTED_CONTEXT", "Fabric item-use adapter is not active");
            return;
        }
        try {
            itemUsePool.execute(() -> executeItemUse(request));
        } catch (RejectedExecutionException e) {
            protocol.itemUseResponseError(id, "BUSY", "item-use pool and queue are full");
        }
    }

    private void executeItemUse(ItemUseRequest request) {
        try {
            ItemUseOutcome outcome = fabricContentBridge.useItem(
                    request.item(),
                    request.hand(),
                    request.playerUuid(),
                    request.playerName(),
                    request.playerPos());
            String result = normalize(outcome.result == null ? "unknown" : outcome.result, 64).text();
            List<ItemAction> actions = new ArrayList<>();
            if (outcome.actions != null) {
                for (ItemAction action : outcome.actions) {
                    if (action == null) {
                        continue;
                    }
                    if (actions.size() >= MAX_ITEM_ACTIONS) {
                        throw new IllegalArgumentException(
                                "Item.use proposed more than " + MAX_ITEM_ACTIONS + " actions");
                    }
                    actions.add(action);
                }
            }
            List<String> messages = new ArrayList<>();
            int used = 0;
            // Reserve room for the envelope and up to 512 encoded bytes per action.
            int budget = MAX_PROTOCOL_LINE_BYTES - 1024 - actions.size() * 512;
            for (String raw : outcome.messages) {
                if (raw == null) {
                    continue;
                }
                NormalizedText normalized = normalize(raw, MAX_REPLY_BYTES);
                if (normalized.text().isEmpty()) {
                    continue;
                }
                if (messages.size() >= MAX_ITEM_USE_MESSAGES) {
                    logger.warn("Item.use messages exceeded the per-use limit; ignoring extra messages");
                    break;
                }
                int size = Json.quote(normalized.text()).getBytes(StandardCharsets.UTF_8).length + 1;
                if (used + size > budget) {
                    logger.warn("Item.use messages exceeded the response size limit; ignoring extra messages");
                    break;
                }
                messages.add(normalized.text());
                used += size;
            }
            protocol.itemUseResponseOk(request.id(), result, messages, actions);
        } catch (ItemUseUnsupportedException e) {
            String detail = e.getMessage() == null
                    ? "Item.use used unsupported player/world state"
                    : e.getMessage();
            detail = normalize(detail, MAX_ERROR_BYTES).text();
            logger.warn("Item.use for {} failed: unsupported context: {}", request.item(), detail);
            protocol.itemUseResponseError(request.id(), "UNSUPPORTED_CONTEXT", detail);
        } catch (Throwable t) {
            String detail = describe(t);
            logger.error("Item.use for {} failed (request id={})", request.item(), request.id(), t);
            protocol.itemUseResponseError(
                    request.id(), "ITEM_USE_FAILED", normalize(detail, MAX_ERROR_BYTES).text());
        }
    }

    private static int parseBoundedInt(JsonElement element, String label, int min, int max) {
        if (element == null || !element.isJsonPrimitive()
                || !element.getAsJsonPrimitive().isNumber()) {
            throw new IllegalArgumentException(label + " must be an integer");
        }
        try {
            BigInteger value = element.getAsBigInteger();
            if (value.compareTo(BigInteger.valueOf(min)) < 0
                    || value.compareTo(BigInteger.valueOf(max)) > 0) {
                throw new IllegalArgumentException(
                        label + " must be between " + min + " and " + max);
            }
            return value.intValue();
        } catch (ArithmeticException | NumberFormatException e) {
            throw new IllegalArgumentException(label + " must be an integer");
        }
    }

    private static CommandPlayerContext parseCommandPlayerContext(JsonElement element) {
        if (element == null || element.isJsonNull()) {
            return null;
        }
        if (!element.isJsonObject()) {
            throw new IllegalArgumentException("player must be an object");
        }
        JsonObject player = element.getAsJsonObject();
        String uuidText = stringValue(player.get("uuid"));
        if (uuidText == null) {
            throw new IllegalArgumentException("player.uuid must be a string");
        }
        UUID uuid;
        try {
            uuid = UUID.fromString(uuidText);
        } catch (IllegalArgumentException e) {
            throw new IllegalArgumentException("player.uuid is not a valid UUID");
        }
        String name = stringValue(player.get("name"));
        if (name == null || name.isEmpty()) {
            throw new IllegalArgumentException("player.name must be a non-empty string");
        }
        if (name.getBytes(StandardCharsets.UTF_8).length > MAX_PLAYER_NAME_BYTES) {
            throw new IllegalArgumentException("player.name is too long");
        }
        if (name.codePoints().anyMatch(Character::isISOControl)) {
            throw new IllegalArgumentException("player.name contains control characters");
        }
        int permissionLevel = parseBoundedInt(
                player.get("permissionLevel"), "player.permissionLevel", 0, 4);
        Integer playTimeTicks = null;
        JsonElement playTimeElement = player.get("playTimeTicks");
        if (playTimeElement != null && !playTimeElement.isJsonNull()) {
            playTimeTicks = parseBoundedInt(
                    playTimeElement, "player.playTimeTicks", 0, Integer.MAX_VALUE);
        }
        return new CommandPlayerContext(uuid, name, permissionLevel, playTimeTicks);
    }

    private static Long parseRequestId(JsonElement element) {
        if (element == null || !element.isJsonPrimitive() || !element.getAsJsonPrimitive().isNumber()) {
            return null;
        }
        try {
            BigInteger value = element.getAsBigInteger();
            if (value.signum() <= 0 || value.compareTo(BigInteger.valueOf(Long.MAX_VALUE)) > 0) {
                return null;
            }
            return value.longValue();
        } catch (RuntimeException e) {
            return null;
        }
    }

    private void executeCommand(CommandHandler handler, CommandRequest request) {
        try {
            String raw = handler.handle(request);
            if (raw == null) {
                protocol.commandResponseError(request.id(), "EMPTY_REPLY", "handler returned null");
                return;
            }
            NormalizedText normalized = normalize(raw, MAX_REPLY_BYTES);
            if (normalized.text().isEmpty()) {
                protocol.commandResponseError(request.id(), "EMPTY_REPLY", "handler returned an empty reply");
                return;
            }
            protocol.commandResponseOk(request.id(), normalized.text(), normalized.truncated());
        } catch (Throwable t) {
            logger.error("Command handler '{}' failed (request id={})", request.command(), request.id(), t);
            String detail = t.getClass().getName();
            if (t.getMessage() != null && !t.getMessage().isEmpty()) {
                detail += ": " + t.getMessage();
            }
            NormalizedText normalized = normalize(detail, MAX_ERROR_BYTES);
            protocol.commandResponseError(request.id(), "HANDLER_FAILED", normalized.text());
        }
    }

    private record NormalizedText(String text, boolean truncated) {
    }

    private static NormalizedText normalize(String raw, int maxBytes) {
        StringBuilder cleaned = new StringBuilder(raw.length());
        for (int index = 0; index < raw.length(); ) {
            int codePoint = raw.codePointAt(index);
            index += Character.charCount(codePoint);
            cleaned.appendCodePoint(Character.isISOControl(codePoint) ? ' ' : codePoint);
        }
        String text = cleaned.toString().strip();
        if (text.getBytes(StandardCharsets.UTF_8).length <= maxBytes) {
            return new NormalizedText(text, false);
        }
        int budget = Math.max(0, maxBytes - 3);
        StringBuilder out = new StringBuilder();
        int used = 0;
        for (int index = 0; index < text.length(); ) {
            int codePoint = text.codePointAt(index);
            index += Character.charCount(codePoint);
            int bytes = new String(Character.toChars(codePoint)).getBytes(StandardCharsets.UTF_8).length;
            if (used + bytes > budget) {
                break;
            }
            out.appendCodePoint(codePoint);
            used += bytes;
        }
        out.append("...");
        return new NormalizedText(out.toString(), true);
    }

    private void shutdown(String reason, int exitCode) {
        if (!shuttingDown.compareAndSet(false, true)) {
            return;
        }
        System.err.println("ferroloom-bridge: shutting down (" + reason + ")");
        System.err.flush();
        protocol.flush();
        System.exit(exitCode);
    }

    private static String describe(Throwable throwable) {
        StringBuilder sb = new StringBuilder();
        Throwable current = throwable;
        int depth = 0;
        while (current != null && depth < 8) {
            if (depth > 0) {
                sb.append("; caused by ");
            }
            sb.append(current.getClass().getName());
            if (current.getMessage() != null && !current.getMessage().isEmpty()) {
                sb.append(": ").append(current.getMessage());
            }
            Throwable cause = current.getCause();
            if (cause == current) {
                break;
            }
            current = cause;
            depth++;
        }
        return sb.toString();
    }

    private static void awaitForever() {
        while (true) {
            try {
                new CountDownLatch(1).await();
            } catch (InterruptedException ignored) {
                Thread.currentThread().interrupt();
                return;
            }
        }
    }
}
