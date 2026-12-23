package dev.ferroloom.bridge;

import java.nio.file.Path;
import java.util.Collection;
import java.util.Collections;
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
    static final String GAME_VERSION = "26.3";

    private final Path gameDir;
    private final Arguments arguments = new Arguments();

    BridgeGameProvider(Path gameDir) {
        this.gameDir = gameDir;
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
        ModMetadata metadata = new BuiltinModMetadata.Builder(GAME_ID, GAME_VERSION)
                .setName(GAME_NAME)
                .build();
        return Collections.singletonList(new BuiltinMod(Collections.singletonList(gameDir), metadata));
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
        return Collections.emptySet();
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
