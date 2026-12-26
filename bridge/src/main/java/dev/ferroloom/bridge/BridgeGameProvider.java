package dev.ferroloom.bridge;

import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Collection;
import java.util.Collections;
import java.util.EnumSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;

import net.fabricmc.loader.api.metadata.ModMetadata;
import net.fabricmc.loader.impl.game.GameProvider;
import net.fabricmc.loader.impl.game.patch.GameTransformer;
import net.fabricmc.loader.impl.launch.FabricLauncher;
import net.fabricmc.loader.impl.metadata.BuiltinModMetadata;
import net.fabricmc.loader.impl.util.Arguments;

/**
 * Minimal game provider for the bridge: enough for Fabric Loader to discover and
 * validate mods and invoke their entrypoints without Minecraft classes.
 */
final class BridgeGameProvider implements GameProvider {
    static final String GAME_ID = "minecraft";
    static final String GAME_NAME = "Minecraft";
    static final String GAME_VERSION = "26.4.1";

    private final Path gameDir;
    private final boolean fabricApiAdapter;
    private final Arguments arguments = new Arguments();

    BridgeGameProvider(Path gameDir) {
        this(gameDir, false);
    }

    BridgeGameProvider(Path gameDir, boolean fabricApiAdapter) {
        this.gameDir = gameDir;
        this.fabricApiAdapter = fabricApiAdapter;
    }

    @Override
    public String getGameId() {
        return GAME_ID;
    }

    @Override
    public String getGameName() {
        return GAME_NAME;
    }

    @Override
    public String getRawGameVersion() {
        return GAME_VERSION;
    }

    @Override
    public String getNormalizedGameVersion() {
        return GAME_VERSION;
    }

    @Override
    public Collection<BuiltinMod> getBuiltinMods() {
        List<BuiltinMod> mods = new ArrayList<>();
        ModMetadata metadata = new BuiltinModMetadata.Builder(GAME_ID, GAME_VERSION)
                .setName(GAME_NAME)
                .build();
        mods.add(new BuiltinMod(Collections.singletonList(gameDir), metadata));
        if (fabricApiAdapter) {
            ModMetadata fabricApi = new BuiltinModMetadata.Builder("fabric-api", "0.0.0-ferroloom-adapter")
                    .setName("Fabric API (FerroLoom adapter)")
                    .build();
            mods.add(new BuiltinMod(Collections.singletonList(gameDir), fabricApi));
            // Resource loading is represented by copying the mod's own assets/ and data/
            // into the generated Horizon content package. Expose the matching Fabric API
            // module ids so mods declaring them resolve in Loader instead of failing
            // with MOD_RESOLUTION.
            Map<String, String> resourceModules = new LinkedHashMap<>();
            resourceModules.put("fabric-resource-loader-v0", "3.3.37+4fc5413fed");
            resourceModules.put("fabric-resource-loader-v1", "3.1.9+d014d2f6ed");
            for (Map.Entry<String, String> module : resourceModules.entrySet()) {
                ModMetadata moduleMetadata = new BuiltinModMetadata.Builder(
                                module.getKey(), module.getValue())
                        .setName("Fabric Resource Loader (FerroLoom adapter)")
                        .build();
                mods.add(new BuiltinMod(Collections.singletonList(gameDir), moduleMetadata));
            }
        }
        return mods;
    }

    @Override
    public String getEntrypoint() {
        return Main.class.getName();
    }

    @Override
    public Path getLaunchDirectory() {
        return gameDir;
    }

    @Override
    public boolean requiresUrlClassLoader() {
        return false;
    }

    @Override
    public Set<BuiltinTransform> getBuiltinTransforms(String className) {
        return EnumSet.of(BuiltinTransform.CLASS_TWEAKS);
    }

    @Override
    public boolean isEnabled() {
        return true;
    }

    @Override
    public boolean locateGame(FabricLauncher launcher, String[] args) {
        return true;
    }

    @Override
    public void initialize(FabricLauncher launcher) {
    }

    @Override
    public GameTransformer getEntrypointTransformer() {
        return null;
    }

    @Override
    public void unlockClassPath(FabricLauncher launcher) {
    }

    @Override
    public void launch(ClassLoader loader) {
    }

    @Override
    public Arguments getArguments() {
        return arguments;
    }

    @Override
    public String[] getLaunchArguments(boolean sanitize) {
        return new String[0];
    }

    @Override
    public boolean canOpenErrorGui() {
        return false;
    }
}
