package dev.ferroloom.bridge;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;
import com.google.gson.JsonSyntaxException;

import dev.ferroloom.api.CommandHandler;
import dev.ferroloom.api.CommandRequest;
import dev.ferroloom.api.internal.Registry;

import java.io.BufferedInputStream;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.PrintStream;
import java.math.BigInteger;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.List;
import java.util.Map;
import java.util.TreeMap;
import java.util.concurrent.ArrayBlockingQueue;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.RejectedExecutionException;
import java.util.concurrent.ThreadPoolExecutor;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;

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
    static final int PROTOCOL_VERSION = 2;
    private static final String ENTRYPOINT_STAGE = "main";
    private static final int MAX_PROTOCOL_LINE_BYTES = 16 * 1024;
    private static final int MAX_ARGS_BYTES = 1024;
    private static final int MAX_ARGS_COUNT = 32;
    private static final int MAX_REPLY_BYTES = 4096;
    private static final int MAX_ERROR_BYTES = 512;
    private static final int COMMAND_POOL_THREADS = 2;
    private static final int COMMAND_QUEUE_CAPACITY = 16;

    private final BridgeOptions options;
    private final Protocol protocol;
    private final Logger logger;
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
            Registry.freeze();
            ready.set(true);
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
        } catch (IllegalArgumentException e) {
            String message = e.getMessage() == null ? "invalid command_request" : e.getMessage();
            protocol.commandResponseError(id, "BAD_REQUEST", normalize(message, MAX_ERROR_BYTES).text());
            return;
        }

        if (!ready.get()) {
            protocol.commandResponseError(id, "NOT_READY", "bridge is not ready");
            return;
        }
        CommandHandler handler = Registry.lookup(command);
        if (handler == null) {
            protocol.commandResponseError(id, "UNKNOWN_COMMAND", "no handler registered for " + command);
            return;
        }
        CommandRequest request = new CommandRequest(id, command, args);
        try {
            commandPool.execute(() -> executeCommand(handler, request));
        } catch (RejectedExecutionException e) {
            protocol.commandResponseError(id, "BUSY", "handler pool and queue are full");
        }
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
