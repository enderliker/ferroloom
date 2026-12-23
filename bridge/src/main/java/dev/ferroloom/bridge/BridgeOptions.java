package dev.ferroloom.bridge;

import java.nio.file.Path;
import java.nio.file.Paths;
import java.util.Locale;

import net.fabricmc.api.EnvType;

final class BridgeOptions {
    final Path gameDir;
    final Path modsDir;
    final EnvType envType;
    final String side;

    private BridgeOptions(Path gameDir, Path modsDir, EnvType envType, String side) {
        this.gameDir = gameDir;
        this.modsDir = modsDir;
        this.envType = envType;
        this.side = side;
    }

    static String usage() {
        return "usage: dev.ferroloom.bridge.Main [--game-dir <dir>] [--mods <dir>] [--side client|server]";
    }

    static BridgeOptions parse(String[] args) {
        String gameDirArg = ".";
        String modsDirArg = null;
        String sideArg = "client";

        for (int i = 0; i < args.length; i++) {
            String arg = args[i];
            switch (arg) {
                case "--game-dir" -> {
                    gameDirArg = requireValue(args, ++i, arg);
                }
                case "--mods" -> {
                    modsDirArg = requireValue(args, ++i, arg);
                }
                case "--side" -> {
                    sideArg = requireValue(args, ++i, arg).toLowerCase(Locale.ROOT);
                }
                case "--help", "-h" -> throw new IllegalArgumentException("help requested");
                default -> throw new IllegalArgumentException("unknown argument: " + arg);
            }
        }

        Path gameDir = Paths.get(gameDirArg).toAbsolutePath().normalize();
        Path modsDir = modsDirArg != null
                ? Paths.get(modsDirArg).toAbsolutePath().normalize()
                : gameDir.resolve("mods");

        EnvType envType;
        switch (sideArg) {
            case "client" -> envType = EnvType.CLIENT;
            case "server" -> envType = EnvType.SERVER;
            default -> throw new IllegalArgumentException("invalid --side value: " + sideArg + " (expected client or server)");
        }

        return new BridgeOptions(gameDir, modsDir, envType, sideArg);
    }

    private static String requireValue(String[] args, int index, String option) {
        if (index >= args.length) {
            throw new IllegalArgumentException("missing value for " + option);
        }
        return args[index];
    }
}
