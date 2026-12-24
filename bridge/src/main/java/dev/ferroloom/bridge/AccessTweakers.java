package dev.ferroloom.bridge;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import java.io.ByteArrayInputStream;
import java.io.File;
import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.zip.ZipEntry;
import java.util.zip.ZipFile;
import java.util.zip.ZipInputStream;

import net.fabricmc.loader.api.ModContainer;
import net.fabricmc.loader.impl.FabricLoaderImpl;
import net.fabricmc.loader.impl.lib.classtweaker.api.ClassTweaker;
import net.fabricmc.loader.impl.lib.classtweaker.api.ClassTweakerReader;
import net.fabricmc.loader.impl.lib.classtweaker.api.visitor.AccessWidenerVisitor;
import net.fabricmc.loader.impl.lib.classtweaker.api.visitor.ClassTweakerVisitor;
import net.fabricmc.loader.impl.metadata.LoaderModMetadata;

/**
 * Loads access wideners / access class tweakers for user mods and the bundled
 * Fabric API modules into Fabric Loader's class tweaker, before any Minecraft
 * class is defined. Only access entries are applied; Mixin, interface injection
 * and enum extensions are deliberately out of scope.
 */
final class AccessTweakers {
    private AccessTweakers() {
    }

    record Result(int files, int targets) {
    }

    static Result load(FabricLoaderImpl loader, String runtimeNamespace) throws IOException {
        ClassTweaker classTweaker = loader.getClassTweaker();
        // ClassTweakerReader accepts a visitor; this wrapper forwards only header and
        // access entries to Fabric Loader's ClassTweaker and ignores injected interfaces
        // and enum extensions.
        ClassTweakerReader reader = ClassTweakerReader.create(new AccessOnlyVisitor(classTweaker));
        int files = 0;

        for (ModContainer mod : loader.getAllMods()) {
            if (!(mod.getMetadata() instanceof LoaderModMetadata metadata)) {
                continue;
            }
            String location = metadata.getClassTweaker();
            if (location == null) {
                continue;
            }
            Path path = mod.findPath(location).orElseThrow(() -> new IOException(
                    "Missing classTweaker file " + location + " from mod " + metadata.getId()));
            reader.read(Files.readAllBytes(path), runtimeNamespace);
            files++;
        }

        files += loadFabricApiTweakers(reader, runtimeNamespace);
        return new Result(files, classTweaker.getTargets().size());
    }

    private static int loadFabricApiTweakers(ClassTweakerReader reader, String runtimeNamespace)
            throws IOException {
        Set<String> seenMods = new HashSet<>();
        int files = 0;

        // The regular bridge classpath contains the Fabric API wrapper jar with its
        // module jars nested in META-INF/jars. These modules are not Fabric Loader
        // ModContainers in FerroLoom, so read their metadata and class tweakers here.
        for (Path jar : classpathJars(System.getProperty("java.class.path", ""))) {
            files += readFabricApiWrapperJar(jar, reader, runtimeNamespace, seenMods);
        }

        // Fallback for layouts that put the extracted Fabric API module jars directly
        // on the game classpath instead of the wrapper jar on the bridge classpath.
        for (Path jar : classpathJars(System.getenv(Bridge.GAME_CLASSPATH_ENV))) {
            files += readFabricApiModuleJar(jar, reader, runtimeNamespace, seenMods);
        }
        return files;
    }

    private static List<Path> classpathJars(String classpath) {
        List<Path> jars = new ArrayList<>();
        if (classpath == null || classpath.isBlank()) {
            return jars;
        }
        Set<Path> seen = new LinkedHashSet<>();
        for (String entry : classpath.split(File.pathSeparator)) {
            if (entry.isBlank()) {
                continue;
            }
            Path path = Paths.get(entry).toAbsolutePath().normalize();
            if (Files.isRegularFile(path) && path.getFileName().toString().endsWith(".jar")
                    && seen.add(path)) {
                jars.add(path);
            }
        }
        return jars;
    }

    private static int readFabricApiWrapperJar(
            Path jarPath, ClassTweakerReader reader, String namespace, Set<String> seenMods)
            throws IOException {
        try (ZipFile jar = new ZipFile(jarPath.toFile())) {
            ZipEntry metadataEntry = jar.getEntry("fabric.mod.json");
            if (metadataEntry == null) {
                return 0;
            }
            JsonObject metadata = readJson(jar.getInputStream(metadataEntry));
            if (metadata == null || !"fabric-api".equals(string(metadata, "id"))) {
                return 0;
            }
            int files = readTweakerEntry(jar, metadata, reader, namespace, "fabric-api", seenMods);
            JsonArray nestedJars = array(metadata, "jars");
            if (nestedJars == null) {
                return files;
            }
            for (JsonElement element : nestedJars) {
                if (!element.isJsonObject()) {
                    continue;
                }
                String file = string(element.getAsJsonObject(), "file");
                if (file == null || file.isBlank() || !file.startsWith("META-INF/jars/")) {
                    continue;
                }
                ZipEntry nestedEntry = jar.getEntry(file);
                if (nestedEntry == null) {
                    continue;
                }
                byte[] nestedBytes;
                try (InputStream in = jar.getInputStream(nestedEntry)) {
                    nestedBytes = in.readAllBytes();
                }
                files += readNestedModuleJar(nestedBytes, reader, namespace, seenMods);
            }
            return files;
        }
    }

    private static int readNestedModuleJar(
            byte[] bytes, ClassTweakerReader reader, String namespace, Set<String> seenMods)
            throws IOException {
        Map<String, byte[]> entries = new HashMap<>();
        try (ZipInputStream zip = new ZipInputStream(new ByteArrayInputStream(bytes))) {
            ZipEntry entry;
            while ((entry = zip.getNextEntry()) != null) {
                if (!entry.isDirectory()) {
                    entries.put(entry.getName(), zip.readAllBytes());
                }
            }
        }
        byte[] metadataBytes = entries.get("fabric.mod.json");
        if (metadataBytes == null) {
            return 0;
        }
        JsonObject metadata = parseJson(metadataBytes);
        if (metadata == null) {
            return 0;
        }
        String tweaker = string(metadata, "accessWidener");
        if (tweaker == null) {
            return 0;
        }
        String modId = string(metadata, "id");
        if (modId == null || !seenMods.add(modId)) {
            return 0;
        }
        byte[] tweakerBytes = entries.get(tweaker);
        if (tweakerBytes == null) {
            throw new IOException("Missing classTweaker file " + tweaker + " from Fabric API module " + modId);
        }
        reader.read(tweakerBytes, namespace);
        return 1;
    }

    private static int readFabricApiModuleJar(
            Path jarPath, ClassTweakerReader reader, String namespace, Set<String> seenMods)
            throws IOException {
        try (ZipFile jar = new ZipFile(jarPath.toFile())) {
            ZipEntry metadataEntry = jar.getEntry("fabric.mod.json");
            if (metadataEntry == null) {
                return 0;
            }
            JsonObject metadata;
            try (InputStream in = jar.getInputStream(metadataEntry)) {
                metadata = readJson(in);
            }
            if (metadata == null) {
                return 0;
            }
            return readTweakerEntry(jar, metadata, reader, namespace, null, seenMods);
        }
    }

    private static int readTweakerEntry(
            ZipFile jar,
            JsonObject metadata,
            ClassTweakerReader reader,
            String namespace,
            String requiredId,
            Set<String> seenMods)
            throws IOException {
        String modId = string(metadata, "id");
        if (modId == null) {
            return 0;
        }
        if (requiredId != null && !requiredId.equals(modId)) {
            return 0;
        }
        // Only Fabric API modules are picked up from the game classpath fallback.
        if (requiredId == null && !modId.startsWith("fabric-")) {
            return 0;
        }
        String tweaker = string(metadata, "accessWidener");
        if (tweaker == null || !seenMods.add(modId)) {
            return 0;
        }
        ZipEntry tweakerEntry = jar.getEntry(tweaker);
        if (tweakerEntry == null) {
            throw new IOException("Missing classTweaker file " + tweaker + " from mod " + modId);
        }
        byte[] bytes;
        try (InputStream in = jar.getInputStream(tweakerEntry)) {
            bytes = in.readAllBytes();
        }
        reader.read(bytes, namespace);
        return 1;
    }

    private static JsonObject readJson(InputStream in) throws IOException {
        try (in) {
            return parseJson(in.readAllBytes());
        }
    }

    private static JsonObject parseJson(byte[] bytes) {
        try {
            JsonElement element = JsonParser.parseString(new String(bytes, StandardCharsets.UTF_8));
            return element.isJsonObject() ? element.getAsJsonObject() : null;
        } catch (RuntimeException e) {
            return null;
        }
    }

    private static String string(JsonObject object, String key) {
        JsonElement element = object.get(key);
        return element != null && element.isJsonPrimitive() && element.getAsJsonPrimitive().isString()
                ? element.getAsString()
                : null;
    }

    private static JsonArray array(JsonObject object, String key) {
        JsonElement element = object.get(key);
        return element != null && element.isJsonArray() ? element.getAsJsonArray() : null;
    }

    private static final class AccessOnlyVisitor implements ClassTweakerVisitor {
        private final ClassTweaker delegate;

        AccessOnlyVisitor(ClassTweaker delegate) {
            this.delegate = delegate;
        }

        @Override
        public void visitHeader(String namespace) {
            delegate.visitHeader(namespace);
        }

        @Override
        public AccessWidenerVisitor visitAccessWidener(String namespace) {
            return delegate.visitAccessWidener(namespace);
        }
    }
}
