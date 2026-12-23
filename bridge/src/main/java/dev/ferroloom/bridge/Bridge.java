package dev.ferroloom.bridge;

import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.io.PrintStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.List;
import java.util.Map;
import java.util.TreeMap;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import net.fabricmc.api.ModInitializer;
import net.fabricmc.loader.api.ModContainer;
import net.fabricmc.loader.api.entrypoint.EntrypointContainer;
import net.fabricmc.loader.api.metadata.ModMetadata;
import net.fabricmc.loader.api.metadata.ModOrigin;
import net.fabricmc.loader.impl.FabricLoaderImpl;
import net.fabricmc.loader.impl.FormattedException;
import net.fabricmc.loader.impl.metadata.EntrypointMetadata;
import net.fabricmc.loader.impl.metadata.LoaderModMetadata;
import net.fabricmc.loader.impl.util.log.Log;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

/**
 * Runs Fabric Loader (without Knot or Mixin) inside the bridge JVM and speaks the
 * FerroLoom NDJSON protocol on stdout.
 */
final class Bridge {
    static final String BRIDGE_VERSION = "0.1.0";
    private static final String ENTRYPOINT_STAGE = "main";
    private static final Pattern TYPE_FIELD = Pattern.compile("\"type\"\\s*:\\s*\"((?:[^\"\\\\]|\\\\.)*)\"");

    private final BridgeOptions options;
    private final Protocol protocol;
    private final Logger logger;
    private final AtomicBoolean shuttingDown = new AtomicBoolean(false);

    Bridge(BridgeOptions options, PrintStream protocolOut) {
        this.options = options;
        this.protocol = new Protocol(protocolOut);
        this.logger = LoggerFactory.getLogger("ferroloom-bridge");
    }

    void run() {
        Log.init(new BridgeLogHandler(System.err));
        Log.configureBuiltin(false, false);

        BridgeGameProvider provider = new BridgeGameProvider(options.gameDir);
        BridgeLauncher launcher = new BridgeLauncher(options.envType, provider);
        Thread.currentThread().setContextClassLoader(launcher.getTargetClassLoader());
        FabricLoaderImpl loader = FabricLoaderImpl.INSTANCE;

        protocol.hello(BRIDGE_VERSION, System.getProperty("java.version"), FabricLoaderImpl.VERSION);
        startStdinListener();

        try {
            Files.createDirectories(options.gameDir);
            System.setProperty("fabric.modsFolder", options.modsDir.toString());
            loader.setGameProvider(provider);
            provider.initialize(launcher);
            loader.load();
            loader.freeze();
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

        if (!failed) {
            protocol.ready(userMods.size());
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

    private void readStdin() {
        try (BufferedReader reader = new BufferedReader(new InputStreamReader(System.in, StandardCharsets.UTF_8))) {
            String line;
            while ((line = reader.readLine()) != null) {
                String trimmed = line.trim();
                if (trimmed.isEmpty()) {
                    continue;
                }

                String type = parseType(trimmed);
                if ("shutdown".equals(type)) {
                    shutdown("requested", 0);
                    return;
                }

                String preview = trimmed.length() > 200 ? trimmed.substring(0, 200) + "..." : trimmed;
                protocol.error("PROTOCOL", "unknown command: " + preview, null, null, null);
            }
            shutdown("stdin_eof", 0);
        } catch (Throwable t) {
            logger.error("Stdin reader failed", t);
            shutdown("stdin_error", 1);
        }
    }

    private static String parseType(String jsonLine) {
        Matcher matcher = TYPE_FIELD.matcher(jsonLine);
        return matcher.find() ? matcher.group(1) : null;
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
