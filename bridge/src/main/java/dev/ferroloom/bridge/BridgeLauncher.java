package dev.ferroloom.bridge;

import java.io.IOException;
import java.io.InputStream;
import java.net.URL;
import java.net.URLClassLoader;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.util.ArrayList;
import java.util.Collection;
import java.util.HashMap;
import java.util.List;
import java.util.jar.JarFile;
import java.util.jar.Manifest;

import net.fabricmc.api.EnvType;
import net.fabricmc.loader.impl.game.GameProvider;
import net.fabricmc.loader.impl.launch.FabricLauncherBase;

/**
 * Minimal Fabric Launcher for the bridge: no Knot, no Mixin.
 *
 * <p>Fabric Loader calls {@link #addToClassPath(Path, String...)} while loading and
 * freezing mods; mod jars are added to a child {@link URLClassLoader} instead of the
 * bridge's own class loader.
 */
final class BridgeLauncher extends FabricLauncherBase {
    private final EnvType envType;
    private final GameProvider provider;
    private final ModClassLoader modClassLoader;
    private final List<Path> classPath;

    BridgeLauncher(EnvType envType, GameProvider provider) {
        this(envType, provider, BridgeLauncher.class.getClassLoader());
    }

    BridgeLauncher(EnvType envType, GameProvider provider, ClassLoader parent) {
        setProperties(new HashMap<>());
        this.envType = envType;
        this.provider = provider;
        this.modClassLoader = new ModClassLoader(new URL[0], parent);
        this.classPath = new ArrayList<>();

        String cp = System.getProperty("java.class.path", "");
        for (String entry : cp.split(java.io.File.pathSeparator)) {
            if (!entry.isEmpty()) {
                classPath.add(Paths.get(entry).toAbsolutePath().normalize());
            }
        }
    }

    @Override
    public void addToClassPath(Path path, String... allowedPrefixes) {
        try {
            modClassLoader.addUrl(path.toUri().toURL());
        } catch (IOException e) {
            throw new RuntimeException("Failed to add " + path + " to the mod class loader", e);
        }
    }

    @Override
    public void setAllowedPrefixes(Path path, String... prefixes) {
    }

    @Override
    public void setValidParentClassPath(Collection<Path> paths) {
    }

    @Override
    public EnvType getEnvironmentType() {
        return envType;
    }

    @Override
    public boolean isClassLoaded(String name) {
        try {
            Class.forName(name, false, modClassLoader);
            return true;
        } catch (Throwable t) {
            return false;
        }
    }

    @Override
    public Class<?> loadIntoTarget(String name) throws ClassNotFoundException {
        return Class.forName(name, true, modClassLoader);
    }

    @Override
    public InputStream getResourceAsStream(String name) {
        return modClassLoader.getResourceAsStream(name);
    }

    @Override
    public ClassLoader getTargetClassLoader() {
        return modClassLoader;
    }

    @Override
    public byte[] getClassByteArray(String name, boolean runTransformers) throws IOException {
        String resource = name.replace('.', '/') + ".class";
        try (InputStream in = modClassLoader.getResourceAsStream(resource)) {
            if (in == null) {
                return null;
            }
            return in.readAllBytes();
        }
    }

    @Override
    public Manifest getManifest(Path originPath) {
        try (JarFile jar = new JarFile(originPath.toFile())) {
            return jar.getManifest();
        } catch (IOException e) {
            return null;
        }
    }

    @Override
    public String getEntrypoint() {
        return provider.getEntrypoint();
    }

    @Override
    public List<Path> getClassPath() {
        return classPath;
    }

    private static final class ModClassLoader extends URLClassLoader {
        ModClassLoader(URL[] urls, ClassLoader parent) {
            super(urls, parent);
        }

        public void addUrl(URL url) {
            super.addURL(url);
        }
    }
}
